# frozen_string_literal: true

module SuperMats
  module UI
    # 'process:pbr_*' actions of the ProcessingController: preview and
    # generate PBR maps, remove them, export a material's maps as files.
    module PbrActions
      PBR_MAPS = %w[normal roughness height ao].freeze

      private

      def pbr_maps
        model = @model_provider.call
        raise ArgumentError, 'No model is open' unless model

        Materials::PbrMaps.new(model, Materials::Manager.new(model, logger: @logger))
      end

      def require_pbr!
        return if Core::VersionInfo.supports?(:pbr_materials)

        raise ArgumentError, 'PBR maps need SketchUp 2025 or newer'
      end

      def do_pbr_preview(payload)
        name = payload['name'].to_s
        src = source_for(name, processing)
        params = { src: src, params: payload['params'] || {}, maps: wanted_maps(payload) }
        @engine.request('pbr.preview', params) do |result, error|
          reply = { name: name, req: payload['req'] }
          reply = error ? reply.merge(error: error) : reply.merge(result.transform_keys(&:to_sym))
          @send.call('process:pbr_preview', reply)
        end
      end

      def do_pbr_apply(payload)
        require_pbr!
        name = payload['name'].to_s
        proc_obj = processing
        maps_obj = pbr_maps
        start_job(name)
        params = { src: proc_obj.export_source(name), out_dir: File.join(@cache_dir, 'pbr'), name: name,
                   params: payload['params'] || {}, maps: wanted_maps(payload), max_px: max_px }
        engine_job(name, 'pbr.generate', params, cleanup: params[:src]) do |result|
          maps = result['maps'].except('height') # SketchUp has no height/displacement slot
          maps_obj.apply(name, maps, metallic: payload['metallic'])
          finish_job(name, "PBR maps added to #{name} (#{maps.keys.join(', ')})")
        end
      end

      def do_pbr_remove(payload)
        require_pbr!
        name = payload['name'].to_s
        pbr_maps.remove(name)
        changed
        @send.call('materials:done', { message: "PBR maps removed from #{name}" })
      end

      def do_pbr_export(payload)
        raise ArgumentError, 'Folder dialogs are not available' unless @dialogs

        name = payload['name'].to_s
        folder = @dialogs.choose_folder("Export the maps of #{name}")
        return unless folder

        written = pbr_maps.export(name, folder, preset: payload['preset'].to_s)
        @send.call('materials:done', { message: "Exported #{written.size} file(s) to #{folder}" })
      end

      def wanted_maps(payload)
        maps = Array(payload['maps']).map(&:to_s) & PBR_MAPS
        maps.empty? ? PBR_MAPS : maps
      end
    end
  end
end
