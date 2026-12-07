# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Materials
    # Moves materials between a model and the SuperMats library. The
    # library itself (database and files) lives in the image engine; this
    # class prepares what SketchUp has to export and creates materials from
    # library items.
    class LibraryIO
      DICT = 'SuperMats'
      MM_PER_INCH = 25.4
      MAP_KINDS = %w[normal roughness metallic ao].freeze
      PBR_FACTORS = %w[roughness_factor metallic_factor normal_scale ao_strength].freeze

      def initialize(model, manager, work_dir:)
        @model = model
        @manager = manager
        @work_dir = work_dir
      end

      # Hash for the engine's library.add: everything about the material,
      # with its images written to a temporary folder (:work_dir, which the
      # caller removes once the library has copied the files).
      def export_item(name)
        material = @manager.find!(name)
        dir = fresh_dir
        item = { name: material.display_name, color: hex(material.color), alpha: material.alpha.to_f,
                 source: 'model', maps: {}, pbr: {}, work_dir: dir }
        add_texture(item, material, dir)
        add_pbr(item, material, dir)
        thumb = File.join(dir, 'thumb.png')
        item[:thumb] = thumb if material.respond_to?(:write_thumbnail) && material.write_thumbnail(thumb, 192)
        item
      end

      # Creates (or reuses) the model material for a library item. Returns it.
      def import_item(item, paint_selection: false)
        @manager.operation('Add Library Material') do
          material = existing_for(item) || create_material(item)
          paint(material) if paint_selection
          @model.materials.current = material if @model.materials.respond_to?(:current=)
          material
        end
      end

      private

      def existing_for(item)
        return nil unless item['id'] # without an id every untagged material would match

        @model.materials.find do |m|
          m.respond_to?(:get_attribute) && m.get_attribute(DICT, 'library_id') == item['id']
        end
      end

      def create_material(item)
        material = @model.materials.add(@manager.unique_name(item['name'].to_s))
        material.color = rgb(item['color']) if item['color']
        material.alpha = item['alpha'].to_f if item['alpha']
        apply_texture(material, item) if item['texture']
        apply_pbr(material, item)
        material.set_attribute(DICT, 'library_id', item['id']) if material.respond_to?(:set_attribute)
        material
      end

      def apply_texture(material, item)
        material.texture = item['texture']
        raise OperationError, "SketchUp could not read the image of '#{item['name']}'" unless material.texture

        set_size(material.texture, item)
      end

      def set_size(texture, item)
        width = item['width_mm'].to_f / MM_PER_INCH
        return unless width.positive?

        height = item['height_mm'].to_f / MM_PER_INCH
        height = width * texture.image_height / texture.image_width.to_f unless height.positive?
        texture.size = [width, height]
      end

      # PBR maps need SketchUp 2025 or newer; older versions just get the
      # colour texture.
      def apply_pbr(material, item)
        (item['maps'] || {}).each { |kind, path| apply_map(material, kind, path) }
        (item['pbr'] || {}).each do |key, value|
          setter = :"#{key}="
          material.public_send(setter, value.to_f) if PBR_FACTORS.include?(key) && material.respond_to?(setter)
        end
      rescue ArgumentError => e
        raise OperationError, "Could not set the PBR maps: #{e.message}"
      end

      def apply_map(material, kind, path)
        setter = :"#{kind}_texture="
        return unless MAP_KINDS.include?(kind) && material.respond_to?(setter) && File.file?(path.to_s)

        material.public_send(setter, path)
        enable = :"#{kind == 'metallic' ? 'metalness' : kind}_enabled="
        material.public_send(enable, true) if material.respond_to?(enable)
      end

      # Paints the selected faces, groups and components.
      def paint(material)
        count = 0
        @model.selection.each do |entity|
          next unless entity.respond_to?(:material=)

          entity.material = material
          count += 1
        end
        raise OperationError, 'Select faces, groups or components to paint first' if count.zero?
      end

      def add_texture(item, material, dir)
        texture = material.texture
        return unless texture

        path = File.join(dir, "texture#{image_ext(texture)}")
        raise OperationError, "Could not read the texture of '#{material.name}'" unless texture.write(path)

        item[:texture] = path
        item[:width_mm] = texture.width.to_f * MM_PER_INCH
        item[:height_mm] = texture.height.to_f * MM_PER_INCH
      end

      def add_pbr(item, material, dir)
        MAP_KINDS.each do |kind|
          map = map_texture(material, kind)
          path = map && File.join(dir, "#{kind}#{image_ext(map)}")
          item[:maps][kind] = path if path && map.write(path)
        end
        return if item[:maps].empty? # classic material: leave PBR settings alone

        PBR_FACTORS.each do |key|
          item[:pbr][key] = material.public_send(key).to_f if material.respond_to?(key)
        end
      end

      def map_texture(material, kind)
        getter = :"#{kind}_texture"
        material.respond_to?(getter) ? material.public_send(getter) : nil
      end

      def image_ext(texture)
        ext = File.extname(texture.filename.to_s).downcase
        %w[.png .jpg .jpeg .tif .tiff .bmp .tga].include?(ext) ? ext : '.png'
      end

      def fresh_dir
        dir = File.join(@work_dir, "lib-#{Random.urandom(4).unpack1('H*')}")
        FileUtils.mkdir_p(dir)
        dir
      end

      def hex(color)
        format('#%<r>02x%<g>02x%<b>02x', r: color.red, g: color.green, b: color.blue)
      end

      def rgb(hex)
        values = hex.to_s.delete('#').scan(/../).map { |h| h.to_i(16) }
        defined?(Sketchup::Color) ? Sketchup::Color.new(*values) : values
      end
    end
  end
end
