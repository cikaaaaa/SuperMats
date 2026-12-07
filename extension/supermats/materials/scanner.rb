# frozen_string_literal: true

module SuperMats
  module Materials
    # Reads the materials of a model and how often each one is used.
    #
    # Works on duck-typed objects (anything that responds to #material and,
    # for faces, #back_material) so it can be unit-tested with fakes.
    class Scanner
      def initialize(model, thumbnails: nil, length_format: nil)
        @model = model
        @thumbnails = thumbnails
        @length_format = length_format || method(:default_length)
      end

      # Array of hashes, one per material, sorted by name.
      def scan
        usage = usage_counts
        @model.materials.map { |m| describe(m, usage[m] || 0) }
              .sort_by { |h| h[:name].downcase }
      end

      # Material => number of entities that use it (faces count front and
      # back separately; entities inside a component definition count once,
      # however many copies of the component there are).
      def usage_counts
        counts = Hash.new(0)
        each_entity do |e|
          counts[e.material] += 1 if e.respond_to?(:material) && e.material
          counts[e.back_material] += 1 if e.respond_to?(:back_material) && e.back_material
        end
        counts
      end

      # Yields every entity in the model and in every (non-image) definition.
      def each_entity(&block)
        @model.entities.each(&block) # rubocop:disable SketchupSuggestions/ModelEntities -- whole model on purpose
        @model.definitions.each do |definition|
          next if definition.respond_to?(:image?) && definition.image?

          definition.entities.each(&block)
        end
      end

      def describe(material, uses)
        info = {
          name: material.name,
          display_name: material.display_name,
          color: hex_color(material.color),
          alpha: material.alpha.round(3),
          uses: uses,
          textured: !material.texture.nil?,
          texture: texture_info(material.texture),
          pbr: pbr?(material),
          revertable: revertable?(material),
          thumb: nil
        }
        info[:thumb] = @thumbnails.url_for(material) if @thumbnails
        info
      end

      # Signature used to find duplicate materials: same texture (file name
      # and pixel size), colour and opacity. Colour-only materials are never
      # suggested: two parts that share a colour (hair, watch strap) are
      # usually meant to stay separate. Returns nil when not comparable.
      def self.signature(info)
        tex = info[:texture]
        return nil unless tex

        [tex[:file].downcase, tex[:px], info[:color], info[:alpha]]
      end

      # Materials used by these entities: their own materials (faces: front
      # and back) and, for groups and components, everything inside them.
      # Order follows the selection; each material once.
      def self.materials_of(entities, limit: 200)
        found = []
        seen_defs = {}
        stack = entities.to_a.reverse
        until stack.empty? || found.size >= limit
          entity = stack.pop
          own_materials(entity).each { |m| found << m unless found.include?(m) }
          definition = entity.respond_to?(:definition) ? entity.definition : nil
          next if definition.nil? || seen_defs[definition]

          seen_defs[definition] = true
          stack.concat(definition.entities.to_a.reverse)
        end
        found
      end

      def self.own_materials(entity)
        %i[material back_material].filter_map do |getter|
          entity.public_send(getter) if entity.respond_to?(getter)
        end
      end

      # "1000.0000 mm" -> "1000 mm", "12.5000 mm" -> "12.5 mm". SketchUp
      # pads lengths to the model's display precision; the panel does not
      # need the padding. Decimal commas are handled too.
      def self.tidy_length(text)
        text.to_s.gsub(/(\d)([.,])(\d*?)0+(?!\d)/) do
          digit, separator, kept = Regexp.last_match.captures
          kept.empty? ? digit : "#{digit}#{separator}#{kept}"
        end
      end

      # Groups of names (2+ each) that look like duplicates.
      def self.duplicate_groups(infos)
        infos.group_by { |i| signature(i) }
             .reject { |sig, group| sig.nil? || group.size < 2 }
             .values.map { |g| g.map { |i| i[:name] } }
      end

      private

      def texture_info(texture)
        return nil unless texture

        {
          file: File.basename(texture.filename.to_s.tr('\\', '/')),
          px: [texture.image_width, texture.image_height],
          size: [texture.width.to_f, texture.height.to_f],
          size_text: "#{@length_format.call(texture.width)} × #{@length_format.call(texture.height)}"
        }
      end

      # Processed by SuperMats, with the original image still in the cache.
      def revertable?(material)
        return false unless material.respond_to?(:get_attribute)

        path = material.get_attribute('SuperMats', 'original_file')
        path ? File.file?(path) : false
      end

      def pbr?(material)
        %i[normal_texture roughness_texture metallic_texture ao_texture].any? do |m|
          material.respond_to?(m) && !material.public_send(m).nil?
        end
      end

      def hex_color(color)
        format('#%<r>02x%<g>02x%<b>02x', r: color.red, g: color.green, b: color.blue)
      end

      # Inside SketchUp lengths format in the model's units ("1000mm").
      def default_length(value)
        text = value.respond_to?(:to_l) ? value.to_l.to_s : "#{value.to_f.round(2)}\""
        self.class.tidy_length(text)
      end
    end
  end
end
