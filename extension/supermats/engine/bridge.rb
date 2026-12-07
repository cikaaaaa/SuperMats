# frozen_string_literal: true

require 'json'
require 'open3'
require 'shellwords'

module SuperMats
  module Engine
    # Runs the Python image engine as a child process and talks to it with
    # JSON-RPC 2.0, one JSON object per line over stdin/stdout.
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
        @restarts = 0
        @timer = nil
      end

      def running?
        !@wait_thread.nil? && @wait_thread.alive?
      end

      # Sends a request. The block receives (result, error_message).
      def request(method, params = {}, timeout: nil, &callback)
        ensure_started
        timeout ||= @settings.get('engine.request_timeout_s') || 120
        id = (@next_id += 1)
        @pending[id] = Pending.new(callback, monotonic + timeout, method)
        write(jsonrpc: '2.0', id: id, method: method, params: params)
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
        until @queue.empty?
          line = @queue.pop(true)
          dispatch(line)
        end
        expire_timeouts
        handle_exit unless running? || @wait_thread.nil?
        stop_timer if @pending.empty?
      rescue ThreadError
        nil
      end

      def stop
        stop_timer
        return unless running?

        begin
          write(jsonrpc: '2.0', id: nil, method: 'shutdown', params: {})
          @stdin.close
          @wait_thread.join(3) || Process.kill('KILL', @wait_thread.pid)
        rescue StandardError => e
          @logger.warn("Engine stop: #{e.message}")
        end
        @wait_thread = nil
      end

      # Command used to launch the engine, in order of preference:
      # settings engine.command, SUPERMATS_ENGINE_CMD, bundled executable.
      def command
        configured = @settings.get('engine.command')
        return Array(configured) if configured && !Array(configured).empty?

        env = ENV.fetch('SUPERMATS_ENGINE_CMD', nil)
        return Shellwords.split(env) if env && !env.strip.empty?

        exe = File.join(@plugin_root, 'bin', 'supermats-engine', Core::Platform.engine_executable_name)
        return [exe] if File.exist?(exe)

        raise EngineError, "Image engine not found at #{exe}. Reinstall SuperMats."
      end

      private

      def ensure_started
        return if running?
        raise EngineError, 'Image engine keeps crashing; restart SketchUp.' if @restarts > MAX_RESTARTS

        cmd = command
        @logger.info("Starting engine: #{cmd.join(' ')}")
        # [program, argv0] form: run the program directly, never through a
        # shell, so paths with spaces (".../SketchUp 2026/...") work.
        @stdin, stdout, stderr, @wait_thread = Open3.popen3([cmd.first, cmd.first], *cmd.drop(1))
        @stdin.sync = true
        @stdin.set_encoding('UTF-8')
        stdout.set_encoding('UTF-8')
        @reader = Thread.new do
          stdout.each_line { |l| @queue << l }
        rescue StandardError
          nil
        end
        @err_reader = Thread.new do
          stderr.each_line { |l| @logger.info("engine: #{l.chomp}") }
        rescue StandardError
          nil
        end
      rescue SystemCallError => e
        raise EngineError, "Could not start image engine: #{e.message}"
      end

      def write(message)
        @stdin.write("#{JSON.generate(message)}\n")
      rescue IOError, SystemCallError => e
        raise EngineError, "Image engine is not responding: #{e.message}"
      end

      def dispatch(line)
        msg = JSON.parse(line)
        pending = @pending.delete(msg['id'])
        return @logger.debug("Engine message without request: #{line.chomp}") unless pending

        error = msg['error'] && (msg['error']['message'] || msg['error'].to_s)
        safe_call(pending, msg['result'], error)
      rescue JSON::ParserError
        @logger.warn("Engine sent invalid JSON: #{line.chomp}")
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
        @logger.error("Engine exited unexpectedly (#{status.inspect})")
        @wait_thread = nil
        @restarts += 1
        failed = @pending
        @pending = {}
        failed.each_value { |p| safe_call(p, nil, 'Image engine stopped unexpectedly') }
      end

      def safe_call(pending, result, error)
        pending.callback&.call(result, error)
      rescue StandardError => e
        @logger.error("Engine callback for '#{pending.rpc_method}' failed: #{e.message}")
      end

      def start_timer
        return unless @timer.nil? && defined?(UI) && UI.respond_to?(:start_timer)

        @timer = UI.start_timer(POLL_INTERVAL_S, true) { poll }
      end

      def stop_timer
        return if @timer.nil?

        UI.stop_timer(@timer) if defined?(UI) && UI.respond_to?(:stop_timer)
        @timer = nil
      end

      def monotonic
        Process.clock_gettime(Process::CLOCK_MONOTONIC)
      end
    end
  end
end
