# frozen_string_literal: true

require 'json'
require 'socket'
require 'shellwords'

module SuperMats
  module Engine
    # Runs the image engine as a separate process and talks to it with
    # JSON-RPC 2.0, one JSON object per line.
    #
    # Transport: the extension listens on a random loopback port
    # (127.0.0.1 only) and the engine connects to it, then sends a one-time
    # token. Windows stdio pipes are not used because a windowed engine
    # started from SketchUp does not reliably receive them.
    #
    # Requests are asynchronous: a reader thread queues replies and #poll
    # delivers them to callbacks on the main thread. Inside SketchUp a UI
    # timer calls #poll, so SketchUp never blocks waiting for image work.
    class Bridge
      class EngineError < StandardError; end

      MAX_RESTARTS = 3
      POLL_INTERVAL_S = 0.05

      Pending = Struct.new(:callback, :deadline, :rpc_method)

      attr_reader :restarts

      def initialize(settings:, logger:, plugin_root:)
        @settings = settings
        @logger = logger
        @plugin_root = plugin_root
        @next_id = 0
        @pending = {}
        @queue = Queue.new
        @lock = Mutex.new
        @outbox = []
        @socket = nil
        @restarts = 0
        @timer = nil
        @pid = nil
      end

      # Lets the user try again after repeated crashes (panel "Restart").
      def reset_restarts
        @restarts = 0
      end

      def running?
        !@wait_thread.nil? && @wait_thread.alive?
      end

      def connected?
        @lock.synchronize { !@socket.nil? }
      end

      # Sends a request. The block receives (result, error_message).
      def request(method, params = {}, timeout: nil, &callback)
        ensure_started
        timeout ||= @settings.get('engine.request_timeout_s') || 120
        id = (@next_id += 1)
        @pending[id] = Pending.new(callback, monotonic + timeout, method)
        send_line(JSON.generate(jsonrpc: '2.0', id: id, method: method, params: params))
        start_timer
        id
      end

      # Blocking helper for tests and scripts. Not for use from UI code.
      def request_sync(method, params = {}, timeout: 30)
        outcome = nil
        request(method, params, timeout: timeout) { |res, err| outcome = [res, err] }
        until outcome
          poll
          sleep 0.01 # rubocop:disable SketchupSuggestions/Sleep -- tests and scripts only
        end
        raise EngineError, outcome[1] if outcome[1]

        outcome[0]
      end

      # Delivers queued replies, expires timed-out requests and notices a
      # crashed engine. Safe to call often.
      def poll
        dispatch(@queue.pop(true)) until @queue.empty?
        check_start_deadline
        expire_timeouts
        handle_exit unless running? || @wait_thread.nil?
        stop_timer if @pending.empty?
      rescue ThreadError
        nil
      end

      def stop
        stop_timer
        if running?
          begin
            send_line(JSON.generate(jsonrpc: '2.0', id: nil, method: 'shutdown', params: {}))
            @wait_thread.join(3) || Process.kill('KILL', @pid)
          rescue StandardError => e
            @logger.warn("Engine stop: #{e.message}")
          end
        end
        close_connection
        @wait_thread = nil
      end

      # Command used to launch the engine, in order of preference:
      # settings engine.command, SUPERMATS_ENGINE_CMD, bundled executable.
      def command
        configured = @settings.get('engine.command')
        return Array(configured) if configured && !Array(configured).empty?

        env = ENV.fetch('SUPERMATS_ENGINE_CMD', nil)
        return Shellwords.split(env) if env && !env.strip.empty?

        exe = File.join(@plugin_root, 'bin', "engine-#{SuperMats::VERSION}", Core::Platform.engine_executable_name)
        return [exe] if File.exist?(exe)

        raise EngineError, "Image engine not found at #{exe}. Reinstall SuperMats."
      end

      private

      def ensure_started
        return if running?
        raise EngineError, 'Image engine keeps crashing; restart SketchUp.' if @restarts > MAX_RESTARTS

        close_connection
        @server = TCPServer.new('127.0.0.1', 0)
        @token = Random.urandom(16).unpack1('H*') # OS randomness, no OpenSSL
        spawn_engine(@server.addr[1])
        @start_deadline = monotonic + (@settings.get('engine.start_timeout_s') || 15)
        @reader = Thread.new(@server, @token) { |server, token| accept_and_read(server, token) }
      rescue SystemCallError => e
        close_connection
        raise EngineError, "Could not start image engine: #{e.message}"
      end

      def spawn_engine(port)
        cmd = command
        log_file = File.join(File.dirname(@logger.path), 'engine.log')
        args = cmd.drop(1) + ['--connect', "127.0.0.1:#{port}", '--token', @token, '--log', log_file]
        @logger.info("Starting engine: #{cmd.first}")
        # [program, argv0] form: run the program directly, never through a
        # shell, so paths with spaces (".../SketchUp 2026/...") work.
        @pid = Process.spawn([cmd.first, cmd.first], *args,
                             in: File::NULL, out: File::NULL, err: File::NULL)
        @wait_thread = Process.detach(@pid)
      end

      # Runs on the reader thread: accept the engine's connection, check the
      # token, then queue every line it sends.
      def accept_and_read(server, token)
        socket = server.accept
        server.close
        hello = JSON.parse(socket.gets || '{}')
        unless hello['token'] == token
          socket.close
          @queue << JSON.generate(id: nil, connect_error: 'Engine sent a wrong token')
          return
        end
        flush_outbox(socket)
        socket.each_line { |line| @queue << line }
      rescue StandardError => e
        @queue << JSON.generate(id: nil, connect_error: e.message) unless server.closed? && socket.nil?
      end

      def flush_outbox(socket)
        @lock.synchronize do
          @outbox.each { |line| socket.write(line) }
          @outbox.clear
          @socket = socket
        end
      end

      def send_line(line)
        @lock.synchronize do
          if @socket
            @socket.write("#{line}\n")
          else
            @outbox << "#{line}\n"
          end
        end
      rescue IOError, SystemCallError => e
        raise EngineError, "Image engine is not responding: #{e.message}"
      end

      def close_connection
        @lock.synchronize do
          @socket&.close
          @socket = nil
          @outbox.clear
        end
        @server&.close unless @server&.closed?
        @server = nil
      rescue IOError
        nil
      end

      def dispatch(line)
        msg = JSON.parse(line)
        return @logger.error("Engine connection failed: #{msg['connect_error']}") if msg['connect_error']

        pending = @pending.delete(msg['id'])
        return @logger.debug("Engine message without request: #{line.chomp}") unless pending

        error = msg['error'] && (msg['error']['message'] || msg['error'].to_s)
        safe_call(pending, msg['result'], error)
      rescue JSON::ParserError
        @logger.warn("Engine sent invalid JSON: #{line.chomp}")
      end

      def check_start_deadline
        return if @start_deadline.nil? || connected?
        return if monotonic < @start_deadline

        @start_deadline = nil
        @logger.error('Engine did not connect in time; see engine.log')
        fail_all('Image engine did not start in time. Details are in the SuperMats logs.')
        Process.kill('KILL', @pid) if running?
      rescue SystemCallError
        nil
      end

      def expire_timeouts
        now = monotonic
        @pending.select { |_, p| p.deadline < now }.each do |id, p|
          @pending.delete(id)
          safe_call(p, nil, "Engine timed out on '#{p.rpc_method}'")
        end
      end

      def handle_exit
        status = @wait_thread.value
        @logger.error("Engine exited unexpectedly (#{status.inspect}); see engine.log")
        @wait_thread = nil
        @start_deadline = nil
        @restarts += 1
        close_connection
        fail_all('Image engine stopped unexpectedly. Details are in the SuperMats logs.')
      end

      def fail_all(message)
        failed = @pending
        @pending = {}
        failed.each_value { |p| safe_call(p, nil, message) }
      end

      def safe_call(pending, result, error)
        pending.callback&.call(result, error)
      rescue StandardError => e
        @logger.error("Engine callback for '#{pending.rpc_method}' failed: #{e.message}")
      end

      def start_timer
        return unless @timer.nil? && defined?(::UI) && ::UI.respond_to?(:start_timer)

        @timer = ::UI.start_timer(POLL_INTERVAL_S, true) { poll }
      end

      def stop_timer
        return if @timer.nil?

        ::UI.stop_timer(@timer) if defined?(::UI) && ::UI.respond_to?(:stop_timer)
        @timer = nil
      end

      def monotonic
        Process.clock_gettime(Process::CLOCK_MONOTONIC)
      end
    end
  end
end
