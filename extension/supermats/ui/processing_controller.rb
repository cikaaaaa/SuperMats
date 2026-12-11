# frozen_string_literal: true

module SuperMats
  module UI
    # Handles 'process:*' messages: before/after previews, applying
    # processing to a material, reverting to the original, and creating
    # randomized variations. Image work runs in the engine; SketchUp stays
    # responsive while it runs.
    class ProcessingController
      include MaterialJobs
      include PbrActions

      ACTIONS = %w[preview apply revert variations scatter cancel ai_compare
                   pbr_preview pbr_apply pbr_remove pbr_export pbr_export_map].freeze
      # processing.quality setting -> engine upscale quality.
      UPSCALE_QUALITY = { 'best' => 'auto', 'local' => 'ai', 'basic' => 'basic' }.freeze
      MAX_VARIATIONS = 8
      PROCESS_TIMEOUT_S = 600

      # engine: Engine::Bridge (or a test double with #request).
      # on_change: called after a material changed (refreshes the list).
      def initialize(model_provider:, send_to_ui:, logger:, engine:, settings:, cache_dir:, on_change: nil,
                     dialogs: nil)
        @model_provider = model_provider
        @send = send_to_ui
        @logger = logger
        @engine = engine
        @settings = settings
        @cache_dir = cache_dir
        @on_change = on_change
        @dialogs = dialogs
        @busy = {}
        @sources = {}
      end

      def handle(type, payload)
        action = type.delete_prefix('process:')
        raise ArgumentError, "Unknown request: #{type}" unless ACTIONS.include?(action)

        send(:"do_#{action}", payload)
      rescue Materials::OperationError, ArgumentError, Engine::Bridge::EngineError => e
        @send.call('app:error', { message: e.message })
      end

      private

      def processing
        model = @model_provider.call
        raise ArgumentError, 'No model is open' unless model

        keep = @settings.get('processing.keep_originals') != false
        Materials::Processing.new(model, Materials::Manager.new(model, logger: @logger),
                                  cache_dir: @cache_dir, keep_originals: keep)
      end

      def max_px
        @settings.get('processing.max_texture_px') || 8192
      end

      # The exported image is reused while the texture stays the same, so
      # moving a slider does not export a large image every time.
      def source_for(name, proc_obj)
        texture = @model_provider.call.materials[name]&.texture
        key = texture && [texture.filename, texture.image_width, texture.image_height]
        cached = @sources[name]
        return cached[1] if cached && cached[0] == key && File.file?(cached[1])

        path = proc_obj.export_source(name)
        delete_quietly(cached[1]) if cached
        @sources[name] = [key, path]
        path
      end

      def do_preview(payload)
        name = payload['name'].to_s
        src = source_for(name, processing)
        params = { src: src, steps: payload['steps'], max_px: max_px }
        @engine.request('image.preview', params) do |result, error|
          reply = { name: name, req: payload['req'] }
          reply = error ? reply.merge(error: error) : reply.merge(result.transform_keys(&:to_sym))
          @send.call('process:preview', reply)
        end
      end

      def do_apply(payload)
        name = payload['name'].to_s
        proc_obj = processing
        start_job(name)
        process(proc_obj, name, payload['steps'], payload) do |result|
          proc_obj.apply(name, result['path'], title: payload['title'] || 'Process Texture',
                                               world_scale: Array(result['world_scale']).first || 1.0)
          finish_job(name, applied_message(name, result))
        end
      end

      def do_revert(payload)
        name = payload['name'].to_s
        processing.revert(name)
        @sources.delete(name)
        changed
        @send.call('materials:done', { message: "Original texture restored for #{name}" })
      end

      # Each variation is the material's image with a different random seed.
      def do_variations(payload)
        name = payload['name'].to_s
        count = payload['count'].to_i.clamp(1, MAX_VARIATIONS)
        proc_obj = processing
        start_job(name)
        seed = Random.rand(1_000_000)
        extra = Array(payload['steps'])
        paths = []
        count.times do |i|
          steps = extra + [{ 'op' => 'randomize', 'seed' => seed + i, 'strength' => payload['strength'] || 50 }]
          process(proc_obj, name, steps, payload) do |result|
            paths << result['path']
            next unless paths.size == count

            made = proc_obj.create_variations(name, paths.sort)
            finish_job(name, "Created #{made.size} variation(s) of #{name}")
          end
        end
      end

      # Randomize across faces: variations of the material, spread at random
      # over the selected faces that use it.
      def do_scatter(payload)
        name = payload['name'].to_s
        faces = selected_faces_using(name)
        raise ArgumentError, "Select faces painted with #{name} first" if faces.empty?

        count = payload['count'].to_i.clamp(1, MAX_VARIATIONS)
        proc_obj = processing
        start_job(name)
        seed = Random.rand(1_000_000)
        paths = []
        count.times do |i|
          steps = [{ 'op' => 'randomize', 'seed' => seed + i, 'strength' => payload['strength'] || 50 }]
          process(proc_obj, name, steps, payload) do |result|
            paths << result['path']
            next unless paths.size == count

            painted = proc_obj.scatter(name, paths.sort, faces, seed: seed)
            finish_job(name, "Spread #{count + 1} versions of #{name} over #{painted} face(s)")
          end
        end
      end

      # Basic vs Local AI on a small crop of the texture, side by side.
      def do_ai_compare(payload)
        name = payload['name'].to_s
        params = { src: source_for(name, processing), crop: 128, device: ai_device }
        @engine.request('ai.compare', params, timeout: 120) do |result, error|
          reply = { name: name }
          reply = error ? reply.merge(error: error) : reply.merge(result.transform_keys(&:to_sym))
          @send.call('process:ai_compare', reply)
        end
      end

      def do_cancel(payload)
        cancel_job(payload['name'].to_s)
      end

      def selected_faces_using(name)
        model = @model_provider.call
        material = model&.materials&.[](name)
        return [] unless material

        model.selection.select do |e|
          e.respond_to?(:back_material) && !e.respond_to?(:definition) &&
            (e.material == material || e.back_material == material)
        end
      end

      # Runs image.process on the material's current image; the block gets
      # the result. Errors end the job.
      def process(proc_obj, name, steps, payload, &on_result)
        started = Process.clock_gettime(Process::CLOCK_MONOTONIC)
        params = { src: proc_obj.export_source(name), out_dir: proc_obj.processed_dir, name: name,
                   steps: prepare_steps(steps), format: payload['format'] || 'auto',
                   quality: payload['quality'] || 90, max_px: max_px }
        engine_job(name, 'image.process', params, cleanup: params[:src]) do |result|
          on_result.call(result)
          log_timing(name, started, result)
        end
      end

      def changed
        @on_change&.call
      end

      # Upscale steps get the quality (a choice in the panel, else the
      # setting) and the Local AI device from Settings.
      def prepare_steps(steps)
        return steps unless steps.is_a?(Array)

        steps.map do |step|
          next step unless step.is_a?(Hash) && step['op'] == 'upscale'

          quality = step['quality'] || UPSCALE_QUALITY[@settings.get('processing.quality')] || 'auto'
          step.merge('quality' => quality, 'device' => ai_device)
        end
      end

      def ai_device
        @settings.get('ai.device') || 'auto'
      end

      def applied_message(name, result)
        text = "#{name}: new texture #{result['width']}×#{result['height']} px"
        text += " (limited to #{max_px} px)" if result['limited']
        scale = Array(result['world_scale']).first.to_f
        text += format(', real size ×%.2f', scale) if scale.positive? && (scale - 1).abs > 0.01
        text += result['ai'] == 'gpu' ? ' with Local AI (graphics card)' : ' with Local AI (processor)' if result['ai']
        notes = Array(result['notes'])
        notes.empty? ? text : "#{text}. #{notes.join(' ')}"
      end

      def delete_quietly(path)
        File.delete(path) if path && File.file?(path)
      rescue SystemCallError
        nil # still open somewhere; pruned at next start
      end

      def log_timing(name, started, result)
        total = Process.clock_gettime(Process::CLOCK_MONOTONIC) - started
        @logger.info(format('Processed %<n>s: %<w>sx%<h>s px in %<t>.2fs (engine %<e>ss)',
                            n: name, w: result['width'], h: result['height'], t: total, e: result['seconds']))
      end
    end
  end
end
