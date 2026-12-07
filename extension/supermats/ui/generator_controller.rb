# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module UI
    # Handles 'generate:*' messages: new materials made from settings
    # (tiles, brick, planks, concrete, stone, terrazzo, marble), from the
    # user's own picture, or a plain colour. The engine makes the texture
    # and PBR maps; the material is added to the model and/or the library.
    class GeneratorController
      ACTIONS = %w[preview create pick_image].freeze
      CREATE_TIMEOUT_S = 600
      SIZES = [1024, 2048, 4096].freeze

      def initialize(model_provider:, send_to_ui:, logger:, engine:, settings:, cache_dir:, library_dir:,
                     work_dir:, dialogs: nil, on_change: nil)
        @model_provider = model_provider
        @send = send_to_ui
        @logger = logger
        @engine = engine
        @settings = settings
        @out_dir = File.join(cache_dir, 'generated')
        @library_dir = library_dir
        @work_dir = work_dir
        @dialogs = dialogs
        @on_change = on_change
        @busy = false
      end

      def handle(type, payload)
        action = type.delete_prefix('generate:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload)
      rescue Materials::OperationError, ArgumentError, Engine::Bridge::EngineError => e
        @busy = false
        @send.call('generate:job', { state: 'error', message: e.message })
        @send.call('app:error', { message: e.message })
      end

      private

      def do_preview(payload)
        return if payload['kind'] == 'color'

        params = engine_params(payload).merge(size: 384)
        @engine.request('generate.preview', params) do |result, error|
          reply = { req: payload['req'] }
          reply = error ? reply.merge(error: error) : reply.merge(result.transform_keys(&:to_sym))
          @send.call('generate:preview', reply)
        end
      end

      def do_pick_image(_payload)
        path = @dialogs&.open_file('Choose a picture for the new material', Materials::TextureIO::FILE_FILTER)
        @send.call('generate:image', { path: path }) if path
      end

      def do_create(payload)
        raise ArgumentError, 'A material is already being created' if @busy

        name = validated_name(payload)
        return create_color(payload, name) if payload['kind'] == 'color'

        @busy = true
        @send.call('generate:job', { state: 'running' })
        params = create_params(payload, name)
        @engine.request('generate.create', params, timeout: CREATE_TIMEOUT_S,
                                                   on_progress: method(:progress)) do |result, error|
          @busy = false
          next @send.call('generate:job', { state: 'error', message: error }) if error

          finish(payload, result.merge('id' => new_id))
        rescue Materials::OperationError, ArgumentError => e
          @send.call('generate:job', { state: 'error', message: e.message })
        end
      end

      def validated_name(payload)
        name = payload['name'].to_s.strip
        raise ArgumentError, 'Give the material a name' if name.empty?
        unless to_model?(payload) || to_library?(payload)
          raise ArgumentError, 'Choose where to put it: model, library or both'
        end

        name
      end

      def create_params(payload, name)
        engine_params(payload).merge(name: name, out_dir: @out_dir, size: size(payload),
                                     width_mm: payload['width_mm'].to_f, maps: maps(payload))
      end

      def progress(fraction, message)
        @send.call('generate:progress', { fraction: fraction, message: message })
      end

      # A plain colour needs no engine work.
      def create_color(payload, name)
        color = payload.dig('params', 'color').to_s
        raise ArgumentError, 'Choose a colour' unless color.match?(/\A#\h{6}\z/)

        item = { 'id' => new_id, 'name' => name, 'color' => color }
        finish(payload, item)
      end

      def finish(payload, item)
        where = []
        if to_model?(payload)
          material = library_io.import_item(item)
          @on_change&.call
          where << "the model as #{material.display_name}"
        end
        if to_library?(payload)
          save_to_library(item, payload)
          where << 'the library'
        end
        @logger.info("Created material #{item['name']} (#{payload['kind']}) in #{where.join(' and ')}")
        @send.call('generate:job', { state: 'done', message: "Created #{item['name']}: added to #{where.join(' and ')}",
                                     library: to_library?(payload) })
        cleanup(item) unless to_library?(payload)
      end

      def save_to_library(item, payload)
        entry = item.except('id', 'px').merge('category' => payload['category'].to_s,
                                              'tags' => payload['tags'].to_s, 'source' => payload['source'].to_s)
        @engine.request('library.add', { root: @library_dir, item: entry }) do |_result, error|
          cleanup(item)
          if error
            @send.call('app:error', { message: "Not saved to the library: #{error}" })
          else
            @send.call('library:done', { message: "#{item['name']} saved to the library" })
            @send.call('library:refresh', {})
          end
        end
      end

      # SketchUp and the library both keep their own copies.
      def cleanup(item)
        [item['texture'], *item['maps'].to_h.values].compact.each do |path|
          File.delete(path) if File.file?(path)
        rescue SystemCallError
          nil
        end
      end

      def engine_params(payload)
        { kind: payload['kind'].to_s, params: payload['params'] || {}, pbr: payload['pbr'] || {},
          src: payload['src'], max_px: @settings.get('processing.max_texture_px') || 8192 }.compact
      end

      def size(payload)
        value = payload['size'].to_i
        SIZES.include?(value) ? value : 2048
      end

      def maps(payload)
        list = Array(payload['maps']) & %w[normal roughness ao height]
        list.empty? ? %w[normal roughness ao] : list
      end

      def to_model?(payload) = payload['to_model'] != false
      def to_library?(payload) = payload['to_library'] == true

      def new_id = format('gen-%<t>x%<r>06x', t: Time.now.to_i, r: Random.rand(0xffffff))

      def library_io
        model = @model_provider.call
        raise ArgumentError, 'No model is open' unless model

        Materials::LibraryIO.new(model, Materials::Manager.new(model, logger: @logger), work_dir: @work_dir)
      end
    end
  end
end
