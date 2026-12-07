# frozen_string_literal: true

require 'json'

module SuperMats
  module UI
    # Handles messages from the dialog. Kept free of HtmlDialog so it can be
    # unit-tested outside SketchUp: `send_to_ui` is any callable that takes
    # (type, payload).
    class Router
      # Settings the panel may change, with their allowed values.
      EDITABLE_SETTINGS = {
        'processing.max_texture_px' => [1024, 2048, 4096, 8192],
        'processing.keep_originals' => [true, false],
        'processing.quality' => %w[best basic local],
        'ai.device' => %w[auto gpu cpu],
        'log_level' => %w[debug info warn error],
        'ui.theme' => %w[system light dark]
      }.freeze

      # controllers: { 'process:' => controller, ... } for other message
      # groups; each controller responds to #handle(type, payload).
      def initialize(settings:, logger:, engine:, send_to_ui:, materials: nil, controllers: {})
        @materials = materials
        @controllers = controllers
        @settings = settings
        @logger = logger
        @engine = engine
        @send = send_to_ui
      end

      # Entry point for raw JSON from the dialog.
      def handle_json(json)
        msg = JSON.parse(json)
        handle(msg['type'].to_s, msg['payload'] || {})
      rescue JSON::ParserError => e
        @logger.warn("Dialog sent invalid JSON: #{e.message}")
      end

      HANDLERS = {
        'app:ready' => ->(r, _p) { r.send(:app_ready) },
        'settings:get' => ->(r, _p) { r.send(:send_settings) },
        'settings:set' => ->(r, p) { r.send(:set_setting, p['key'], p['value']) },
        'ai:test' => ->(r, _p) { r.send(:test_local_ai) },
        'engine:check' => ->(r, _p) { r.send(:check_engine) },
        'engine:restart' => ->(r, _p) { r.send(:restart_engine) }
      }.freeze

      def handle(type, payload)
        return @materials.handle(type, payload) if @materials && type.start_with?('materials:')

        prefix, controller = @controllers.find { |p, _| type.start_with?(p) }
        return controller.handle(type, payload) if prefix

        handler = HANDLERS[type]
        if handler
          handler.call(self, payload)
        else
          @logger.warn("Unknown dialog message: #{type}")
          @send.call('app:error', { message: "Unknown request: #{type}" })
        end
      rescue StandardError => e
        @logger.error("Dialog message '#{type}' failed: #{e.class}: #{e.message}")
        @send.call('app:error', { message: e.message })
      end

      private

      def app_ready
        @send.call('app:info', {
                     version: SuperMats::VERSION,
                     sketchup: Core::VersionInfo.sketchup_year,
                     ruby: RUBY_VERSION,
                     pbr: Core::VersionInfo.supports?(:pbr_materials)
                   })
        send_settings
        check_engine # first: the engine starts while the list is built
        @materials&.do_list
      end

      def send_settings
        values = EDITABLE_SETTINGS.keys.to_h { |k| [k, @settings.get(k)] }
        options = EDITABLE_SETTINGS
        @send.call('settings:data', { values: values, options: options })
      end

      def set_setting(key, value)
        allowed = EDITABLE_SETTINGS[key]
        raise ArgumentError, "Setting '#{key}' cannot be changed here" unless allowed
        raise ArgumentError, "Invalid value for #{key}: #{value.inspect}" unless allowed.include?(value)

        @settings.set(key, value)
        @logger.level = value.to_sym if key == 'log_level'
        raise 'Could not save settings' unless @settings.save

        @send.call('settings:saved', { key: key, value: value })
      end

      def check_engine
        @send.call('engine:status', { state: 'starting' })
        @engine.request('ping', {}, timeout: 30) do |result, error|
          if error
            @send.call('engine:status', { state: 'error', message: error })
          else
            @send.call('engine:status', running_status(result))
            send_ai_status
          end
        end
      rescue Engine::Bridge::EngineError => e
        @send.call('engine:status', { state: 'error', message: e.message })
      end

      # Whether Local AI can run here (cheap: the model is not loaded).
      def send_ai_status
        @engine.request('capabilities', {}) do |result, error|
          status = error ? { available: false, reason: error } : (result['local_ai'] || { available: false })
          @send.call('ai:status', status)
        end
      end

      # Loads the AI model and times a small upscale (Settings > Test).
      def test_local_ai
        device = @settings.get('ai.device') || 'auto'
        @send.call('ai:status', { testing: true })
        @engine.request('ai.test', { device: device }, timeout: 120) do |result, error|
          status = error ? { available: false, ok: false, reason: error } : result
          @logger.info("Local AI test: #{status.inspect}")
          @send.call('ai:status', status.merge('tested' => true))
        end
      end

      # An engine from an older install can still be running (or its files
      # could not be replaced); say so instead of silently using it.
      def running_status(result)
        version = result['engine_version']
        status = { state: 'running', version: version, python: result['python'] }
        return status if version == SuperMats::VERSION

        status.merge(state: 'outdated', expected: SuperMats::VERSION)
      end

      def restart_engine
        @logger.info('Engine restart requested from the panel')
        @send.call('engine:status', { state: 'starting', message: 'Restarting…' })
        @engine.stop
        @engine.reset_restarts
        check_engine
      end
    end
  end
end
