# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module UI
    # 'process:pbr_*' actions of the ProcessingController: preview and
    # generate PBR maps, remove them, export a material's maps as files
    # (all of them, or one map made with the panel's current settings).
    module PbrActions
      PBR_MAPS = %w[normal roughness height ao].freeze
      EXPORT_MAPS = %w[color metallic].concat(PBR_MAPS).freeze
      MAP_TITLES = { 'color' => 'colour', 'ao' => 'ambient occlusion' }.freeze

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

      # One map saved where the user chooses. Colour is the texture as it is;
      # metallic is a flat map at the Metallic value; the others are made by
      # the engine at full size with the settings in the panel.
      def do_pbr_export_map(payload)
        raise ArgumentError, 'File dialogs are not available' unless @dialogs

        name = payload['name'].to_s
        kind = payload['kind'].to_s
        raise ArgumentError, "Unknown map: #{kind}" unless EXPORT_MAPS.include?(kind)

        maps_obj = pbr_maps
        default = maps_obj.file_name(name, kind, preset: payload['preset'].to_s)
        path = ask_map_path(name, kind, default)
        return unless path

        case kind
        when 'color' then exported(maps_obj.write_color(name, with_ext(path, File.extname(default))))
        when 'metallic' then exported(maps_obj.write_metallic(name, with_ext(path, '.png'), payload['metallic']))
        else export_generated_map(name, kind, with_ext(path, '.png'), payload)
        end
      end

      def export_generated_map(name, kind, path, payload)
        start_job(name)
        src = processing.export_source(name)
        params = { src: src, out_dir: File.join(@cache_dir, 'pbr'), name: name,
                   params: payload['params'] || {}, maps: [kind], max_px: max_px }
        engine_job(name, 'pbr.generate', params, cleanup: src) do |result|
          made = result.dig('maps', kind) || raise(Materials::OperationError, "The #{kind} map was not made")
          FileUtils.mkdir_p(File.dirname(path))
          FileUtils.mv(made, path, force: true)
          @busy.delete(name)
          @send.call('process:job', { name: name, state: 'exported', message: "Exported #{File.basename(path)}" })
        rescue SystemCallError => e
          raise Materials::OperationError, "Could not save #{File.basename(path)}: #{e.message}"
        end
      end

      def ask_map_path(name, kind, default)
        @dialogs.save_file("Export the #{MAP_TITLES.fetch(kind, kind)} map of #{name}", default)&.to_s
      end

      def exported(path)
        @send.call('materials:done', { message: "Exported #{File.basename(path)}" })
      end

      # Keeps the format the map is made in: adds or replaces the extension.
      def with_ext(path, ext)
        return path if File.extname(path).casecmp?(ext)

        "#{path.delete_suffix(File.extname(path))}#{ext}"
      end

      def wanted_maps(payload)
        maps = Array(payload['maps']).map(&:to_s) & PBR_MAPS
        maps.empty? ? PBR_MAPS : maps
      end
    end
  end
end
