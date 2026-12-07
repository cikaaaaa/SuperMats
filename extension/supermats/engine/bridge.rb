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
    # Requests are asynchronous. #poll, called by a UI timer on SketchUp's
    # main thread, accepts the engine's connection and reads replies without
    # blocking, then runs the callbacks. No Ruby threads are used: SketchUp
    # does not run them while it is busy (for example opening a model).
    class Bridge
      class EngineError < StandardError; end

      MAX_RESTARTS = 3
      POLL_INTERVAL_S = 0.05
      # SketchUp can be busy for a while at startup (opening a model).
      MIN_START_TIMEOUT_S = 30

      Pending = Struct.new(:callback, :deadline, :rpc_method, :on_progress)

      attr_reader :restarts

      def initialize(settings:, logger:, plugin_root:)
        @settings = settings
        @logger = logger
        @plugin_root = plugin_root
        @next_id = 0
        @pending = {}
        @buffer = String.new(encoding: Encoding::BINARY)
        @lock = Mutex.new
        @outbox = []
        @socket = nil
        @conn = nil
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
      # on_progress (optional) receives (fraction, message) for long jobs.
      # Returns the request id (used by #cancel).
      def request(method, params = {}, timeout: nil, on_progress: nil, &callback)
        ensure_started
        timeout ||= @settings.get('engine.request_timeout_s') || 120
        id = (@next_id += 1)
        @pending[id] = Pending.new(callback, monotonic + timeout, method, on_progress)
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
        pump
        check_start_deadline
        expire_timeouts
        handle_exit unless running? || @wait_thread.nil?
        stop_timer if @pending.empty?
      end

      # Asks the engine to stop a running job; its callback then gets the
      # error "Cancelled".
      def cancel(id)
        return unless @pending.key?(id) && running?

        send_line(JSON.generate(jsonrpc: '2.0', id: nil, method: 'job.cancel', params: { id: id }))
      end

      # Starts the engine in the background (if it is not running) and
      # checks it answers, so it is ready before the panel needs it.
      def prestart
        request('ping', {}, timeout: 60) do |result, error|
          if error
            @logger.warn("Engine prestart: #{error}")
          else
            @logger.info("Engine #{result['engine_version']} ready")
          end
        end
      rescue EngineError => e
        @logger.warn("Engine prestart: #{e.message}")
      end

      # Stops the engine. wait: true (SketchUp quitting) waits up to 3 s for
      # it to exit; otherwise SketchUp never waits: the old process is told
      # to shut down and killed a few seconds later if it is still there.
      def stop(wait: false)
        stop_timer
        if running?
          @logger.info('Stopping engine')
          send_line(JSON.generate(jsonrpc: '2.0', id: nil, method: 'shutdown', params: {})) if connected?
          wait ? (@wait_thread.join(3) || kill(@pid)) : kill_later(@pid, @wait_thread)
        end
        close_connection
        @wait_thread = nil
        @start_deadline = nil
        # Requests to the old engine will never be answered; end them now so
        # a late "timed out" cannot overwrite the new engine's status.
        fail_all('Image engine was restarted')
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

      def kill(pid)
        Process.kill('KILL', pid)
      rescue SystemCallError
        nil # already gone
      end

      def kill_later(pid, wait_thread)
        if defined?(::UI) && ::UI.respond_to?(:start_timer)
          ::UI.start_timer(3, false) { kill(pid) if wait_thread.alive? }
        else
          kill(pid) unless wait_thread.join(3)
        end
      end

      def ensure_started
        return if running?
        raise EngineError, 'Image engine keeps crashing; restart SketchUp.' if @restarts > MAX_RESTARTS

        close_connection
        @server = TCPServer.new('127.0.0.1', 0)
        @token = Random.urandom(16).unpack1('H*') # OS randomness, no OpenSSL
        spawn_engine(@server.addr[1])
        @start_deadline = monotonic + [@settings.get('engine.start_timeout_s').to_i, MIN_START_TIMEOUT_S].max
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

      # Accepts the engine's connection and reads whatever it has sent,
      # without blocking.
      def pump
        accept_connection if @server && !@conn
        read_available if @conn
      end

      def accept_connection
        conn = @server.accept_nonblock(exception: false)
        return if conn == :wait_readable

        @server.close
        @server = nil
        @conn = conn
        @buffer = String.new(encoding: Encoding::BINARY)
      end

      def read_available
        loop do
          chunk = @conn.read_nonblock(65_536, exception: false)
          break if chunk == :wait_readable
          return connection_lost('closed') if chunk.nil?

          @buffer << chunk
        end
        while (index = @buffer.index("\n"))
          line = @buffer.slice!(0..index).force_encoding(Encoding::UTF_8)
          @socket ? dispatch(line) : check_hello(line)
        end
      rescue IOError, SystemCallError => e
        connection_lost(e.message)
      end

      # The first line from the engine must carry the token.
      def check_hello(line)
        hello = JSON.parse(line)
        unless hello.is_a?(Hash) && hello['token'] == @token
          @logger.error('Engine sent a wrong token; closing the connection')
          return connection_lost(nil)
        end
        @lock.synchronize do
          @outbox.each { |out| @conn.write(out) }
          @outbox.clear
          @socket = @conn
        end
        @start_deadline = nil
        @logger.info('Engine connected')
      rescue JSON::ParserError
        connection_lost('invalid hello')
      end

      # The engine closed the connection. If it also exited, #handle_exit
      # reports it; a planned stop or restart is not an error.
      def connection_lost(reason)
        @logger.info("Engine connection closed (#{reason})") if reason
        close_connection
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
          close_quietly(@conn)
          @conn = nil
          @socket = nil
          @outbox.clear
        end
        @buffer = String.new(encoding: Encoding::BINARY)
        close_quietly(@server)
        @server = nil
      end

      def close_quietly(io)
        io.close if io && !io.closed?
      rescue IOError, SystemCallError
        nil
      end

      def dispatch(line)
        msg = JSON.parse(line)
        return progress(msg['params'] || {}) if msg['method'] == 'progress'

        pending = @pending.delete(msg['id'])
        return @logger.debug("Engine message without request: #{line.chomp}") unless pending

        error = msg['error'] && (msg['error']['message'] || msg['error'].to_s)
        safe_call(pending, msg['result'], error)
      rescue JSON::ParserError
        @logger.warn("Engine sent invalid JSON: #{line.chomp}")
      end

      def progress(params)
        pending = @pending[params['id']]
        pending&.on_progress&.call(params['fraction'].to_f, params['message'].to_s)
      rescue StandardError => e
        @logger.warn("Progress callback failed: #{e.message}")
      end

      def check_start_deadline
        return if @start_deadline.nil? || connected? || @conn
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
