# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Materials
    # PBR maps on materials (SketchUp 2025+): applying generated maps,
    # removing them, and exporting a material's maps as a file set.
    class PbrMaps
      DICT = 'SuperMats'
      KINDS = %w[normal roughness metallic ao].freeze

      # File name endings used by common renderers.
      PRESETS = {
        'standard' => { color: 'BaseColor', normal: 'Normal', roughness: 'Roughness', metallic: 'Metallic',
                        ao: 'AO' },
        'vray' => { color: 'Diffuse', normal: 'Normal', roughness: 'Roughness', metallic: 'Metalness',
                    ao: 'AO' },
        'short' => { color: 'col', normal: 'nrm', roughness: 'rgh', metallic: 'mtl', ao: 'ao' }
      }.freeze

      def self.supported?(material)
        material.respond_to?(:normal_texture=)
      end

      def initialize(model, manager)
        @model = model
        @manager = manager
      end

      # maps: { 'normal' => path, 'roughness' => path, 'ao' => path }.
      # metallic: 0..1 (metal look) set as a factor; no map needed.
      def apply(name, maps, metallic: nil)
        material = @manager.find!(name)
        raise OperationError, 'PBR maps need SketchUp 2025 or newer' unless self.class.supported?(material)

        @manager.operation('Generate PBR Maps') do
          maps.each { |kind, path| set_map(material, kind.to_s, path) }
          if maps.key?('roughness') && material.respond_to?(:roughness_factor=)
            material.public_send(:roughness_factor=,
                                 1.0)
          end
          set_metallic(material, metallic) unless metallic.nil?
          material.set_attribute(DICT, 'pbr_generated', true)
          material
        end
      end

      def remove(name)
        material = @manager.find!(name)
        raise OperationError, 'PBR maps need SketchUp 2025 or newer' unless self.class.supported?(material)

        @manager.operation('Remove PBR Maps') do
          KINDS.each { |kind| clear_map(material, kind) }
          material.delete_attribute(DICT, 'pbr_generated')
          material
        end
      end

      # Writes colour texture and maps into folder. Returns the paths.
      def export(name, folder, preset: 'standard')
        material = @manager.find!(name)
        names = PRESETS[preset] || PRESETS['standard']
        FileUtils.mkdir_p(folder)
        base = safe(material.display_name)
        textures = { color: material.texture }
        KINDS.each { |kind| textures[kind.to_sym] = map_of(material, kind) }
        textures.compact.filter_map do |kind, texture|
          path = unique_path(File.join(folder, "#{base}_#{names[kind]}#{ext(texture)}"))
          path if texture.write(path)
        end
      end

      private

      def set_map(material, kind, path)
        raise OperationError, "Unknown map: #{kind}" unless KINDS.include?(kind)

        material.public_send(:"#{kind}_texture=", path)
        enable = :"#{kind == 'metallic' ? 'metalness' : kind}_enabled="
        material.public_send(enable, true) if material.respond_to?(enable)
      rescue ArgumentError => e
        raise OperationError, "SketchUp refused the #{kind} map: #{e.message}"
      end

      def clear_map(material, kind)
        setter = :"#{kind}_texture="
        material.public_send(setter, nil) if material.respond_to?(setter)
      rescue ArgumentError, TypeError => e
        raise OperationError, "SketchUp could not remove the #{kind} map: #{e.message}"
      end

      def set_metallic(material, value)
        value = value.to_f.clamp(0.0, 1.0)
        material.public_send(:metallic_factor=, value) if material.respond_to?(:metallic_factor=)
        material.public_send(:metalness_enabled=, value.positive?) if material.respond_to?(:metalness_enabled=)
      end

      def map_of(material, kind)
        getter = :"#{kind}_texture"
        material.respond_to?(getter) ? material.public_send(getter) : nil
      end

      def ext(texture)
        e = File.extname(texture.filename.to_s).downcase
        %w[.png .jpg .jpeg .tif .tiff .bmp .tga].include?(e) ? e : '.png'
      end

      def safe(name)
        cleaned = name.to_s.gsub(%r{[<>:"/\\|?*\x00-\x1F]}, '_').strip
        cleaned.empty? ? 'material' : cleaned
      end

      def unique_path(path)
        return path unless File.exist?(path)

        stem = path.delete_suffix(File.extname(path))
        i = 2
        i += 1 while File.exist?("#{stem} (#{i})#{File.extname(path)}")
        "#{stem} (#{i})#{File.extname(path)}"
      end
    end
  end
end
