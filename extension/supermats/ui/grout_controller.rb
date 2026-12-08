# frozen_string_literal: true

require 'json'

module SuperMats
  module UI
    # Handles 'grout:*' messages: a material laid out as tiles or planks
    # with joints. The engine finds any grout already in the texture, makes
    # the live preview and the full-size grouted material; this side puts the
    # new material on the selected faces, lines it up with the chosen start
    # point and draws the setting-out lines if asked. The original material
    # is never changed.
    class GroutController
      ACTIONS = %w[open preview pick_point apply cancel].freeze
      CREATE_TIMEOUT_S = 600
      ORIGINS = Materials::SettingOut::ORIGINS
      DICT = 'SuperMats'

      def initialize(model_provider:, send_to_ui:, logger:, engine:, settings:, cache_dir:, library_dir:,
                     work_dir:, on_change: nil, pick_point: nil, **_rest)
        @model_provider = model_provider
        @send = send_to_ui
        @logger = logger
        @engine = engine
        @settings = settings
        @cache_dir = cache_dir
        @library_dir = library_dir
        @work_dir = work_dir
        @on_change = on_change
        @pick_point = pick_point
        @sources = {}
        @picked = nil
        @busy = nil
      end

      def handle(type, payload)
        action = type.delete_prefix('grout:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload || {})
      rescue Materials::OperationError, ArgumentError, Engine::Bridge::EngineError => e
        @send.call('grout:job', { state: 'error', message: e.message })
      end

      private

      def model
        @model_provider.call || raise(ArgumentError, 'No model is open')
      end

      def manager = Materials::Manager.new(model, logger: @logger)

      def processing
        Materials::Processing.new(model, manager, cache_dir: @cache_dir)
      end

      # The material's picture, written once per material for the engine.
      def source_for(name)
        material = manager.find!(name)
        texture = material.texture || raise(Materials::OperationError, "'#{name}' has no texture")
        key = [texture.filename, texture.image_width, texture.image_height]
        cached = @sources[name]
        return cached[1] if cached && cached[0] == key && File.file?(cached[1])

        @sources[name] = [key, processing.export_source(name)]
        @sources[name][1]
      end

      def width_mm(name)
        texture = manager.find!(name).texture
        (texture.width.to_f * Materials::GroutApplier::MM_PER_INCH).round(1)
      end

      def do_open(payload)
        name = payload['name'].to_s
        material = manager.find!(name)
        saved = material.respond_to?(:get_attribute) && material.get_attribute(DICT, 'grout')
        params = { src: source_for(name), params: { manual: payload['manual'] || {} } }
        @engine.request('grout.detect', params) do |result, error|
          next @send.call('grout:job', { state: 'error', message: error }) if error

          @send.call('grout:detected', result.merge('name' => name, 'width_mm' => width_mm(name),
                                                    'faces' => selected_faces.size,
                                                    'saved' => saved ? JSON.parse(saved) : nil))
        end
      end

      def do_preview(payload)
        name = payload['name'].to_s
        params = { src: source_for(name), width_mm: width_mm(name), params: payload['params'] || {} }
        @engine.request('grout.preview', params) do |result, error|
          reply = { req: payload['req'] }
          @send.call('grout:preview', error ? reply.merge(error: error) : reply.merge(result.transform_keys(&:to_sym)))
        end
      end

      def do_pick_point(_payload)
        raise ArgumentError, 'Picking a point is not available here' unless @pick_point

        @pick_point.call do |point|
          @picked = point&.to_a
          @send.call('grout:picked', { ok: !@picked.nil? })
        end
      end

      def do_cancel(_payload)
        @engine.cancel(@busy) if @busy && @engine.respond_to?(:cancel)
      end

      def do_apply(payload)
        raise ArgumentError, 'Already making a grouted material' if @busy

        name, new_name, origin = validated(payload)
        @send.call('grout:job', { state: 'running' })
        finished = false
        id = @engine.request('grout.create', create_params(name, new_name, payload),
                             timeout: CREATE_TIMEOUT_S, on_progress: method(:progress)) do |result, error|
          finished = true
          @busy = nil
          next @send.call('grout:job', { state: 'error', message: error }) if error

          finish(name, new_name, payload, origin, result)
        rescue Materials::OperationError, ArgumentError => e
          @send.call('grout:job', { state: 'error', message: e.message })
        end
        @busy = id unless finished
      end

      def validated(payload)
        new_name = payload['new_name'].to_s.strip
        raise ArgumentError, 'Give the new material a name' if new_name.empty?

        origin = ORIGINS.include?(payload['origin']) ? payload['origin'] : 'corner'
        raise ArgumentError, 'Click a start point in the model first' if origin == 'point' && @picked.nil?

        [payload['name'].to_s, new_name, origin]
      end

      def create_params(name, new_name, payload)
        { src: source_for(name), width_mm: width_mm(name), params: payload['params'] || {},
          out_dir: File.join(@cache_dir, 'generated'), name: new_name, grout_png: payload['grout_png'] == true,
          max_px: @settings.get('processing.max_texture_px') || 4096 }
      end

      def progress(fraction, message)
        @send.call('grout:progress', { fraction: fraction, message: message })
      end

      def finish(name, new_name, payload, origin, result)
        faces = selected_faces
        item = new_item(new_name, result)
        material = library_io.import_item(item)
        remember(material, name, payload)
        done = paint(material, faces, payload, origin, result)
        @on_change&.call
        save_to_library(item, payload) if payload['to_library'] == true
        @send.call('grout:job', { state: 'done', message: done_message(material, done, faces, result),
                                  grout_png: result['grout_png'] })
        @logger.info("Grout: #{material.display_name} from #{name}, #{done[:faces]} faces, #{done[:lines]} lines")
      end

      def new_item(new_name, result)
        { 'name' => new_name, 'texture' => result['texture'], 'maps' => result['maps'],
          'width_mm' => result['width_mm'], 'height_mm' => result['height_mm'],
          'id' => format('grout-%<t>x%<r>06x', t: Time.now.to_i, r: Random.rand(0xffffff)) }
      end

      def paint(material, faces, payload, origin, result)
        manager.operation('Tile grout') do
          applier(payload, result).apply(material, faces, origin: origin, picked: @picked,
                                                          lines: payload['lines'] == true,
                                                          name: "Setting out – #{material.display_name}")
        end
      end

      def applier(payload, result)
        p = payload['params'] || {}
        joint = p['joint'].to_f
        pitch = [p['tile_w'].to_f + joint, p['tile_h'].to_f + joint]
        Materials::GroutApplier.new(model, module_mm: [result['width_mm'], result['height_mm']],
                                           pitch_mm: pitch, cells: result['cells'] || [])
      end

      # The settings are kept on the new material, so Grout… on it later
      # starts from them.
      def remember(material, source_name, payload)
        return unless material.respond_to?(:set_attribute)

        material.set_attribute(DICT, 'grout', JSON.generate({ 'source' => source_name, 'params' => payload['params'],
                                                              'origin' => payload['origin'] }))
      end

      def done_message(material, done, faces, result)
        text = "Created #{material.display_name}"
        text += if faces.empty?
                  ' (select faces and paint it on)'
                else
                  " on #{done[:faces]} face#{'s' unless done[:faces] == 1}"
                end
        text += ", #{done[:lines]} joint lines drawn" if done[:lines].positive?
        text += ". Grout picture: #{result['grout_png']}" if result['grout_png']
        Array(result['notes']).each { |n| text += ". #{n}" }
        text
      end

      def save_to_library(item, payload)
        entry = item.except('id').merge('category' => payload['category'].to_s, 'tags' => 'grout', 'source' => 'grout')
        @engine.request('library.add', { root: @library_dir, item: entry }) do |_result, error|
          if error
            @send.call('app:error', { message: "Not saved to the library: #{error}" })
          else
            @send.call('library:refresh', {})
          end
        end
      end

      def selected_faces
        model.selection.select { |e| e.respond_to?(:position_material) && e.respond_to?(:outer_loop) }
      end

      def library_io
        Materials::LibraryIO.new(model, manager, work_dir: @work_dir)
      end
    end
  end
end
