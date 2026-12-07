# frozen_string_literal: true

module SuperMats
  module Materials
    class OperationError < StandardError; end

    # Changes to materials. Every public method is one undoable operation:
    # it either fully succeeds or is rolled back.
    class Manager
      def initialize(model, logger: nil)
        @model = model
        @logger = logger
        @scanner = Scanner.new(model)
      end

      def find!(name)
        @model.materials[name] || raise(OperationError, "Material '#{name}' was not found")
      end

      def rename(name, new_name)
        new_name = new_name.to_s.strip
        raise OperationError, 'The new name is empty' if new_name.empty?
        return find!(name) if new_name == name
        raise OperationError, "A material named '#{new_name}' already exists" if @model.materials[new_name]

        operation('Rename Material') do
          material = find!(name)
          material.name = new_name
          material
        end
      end

      def duplicate(name)
        operation('Duplicate Material') do
          source = find!(name)
          copy = @model.materials.add(unique_name("#{source.display_name} copy"))
          copy_properties(source, copy)
          copy
        end
      end

      # Replaces every use of the source materials with the target, then
      # deletes the sources.
      def merge(source_names, target_name)
        sources = Array(source_names).uniq - [target_name]
        raise OperationError, 'Choose at least one other material to merge' if sources.empty?

        operation('Merge Materials') do
          target = find!(target_name)
          source_set = sources.map { |n| find!(n) }
          replaced = replace_uses(source_set, target)
          source_set.each { |m| @model.materials.remove(m) }
          { target: target.name, merged: sources.size, replaced: replaced }
        end
      end

      # Groups of material names that look identical (same colour, opacity
      # and texture). Only groups with more than one member.
      def duplicate_groups
        @scanner.scan.group_by { |info| Scanner.signature(info) }
                .values.select { |g| g.size > 1 }.map { |g| g.map { |i| i[:name] } }
      end

      def purge_unused
        operation('Purge Unused Materials') do
          before = @model.materials.length
          @model.materials.purge_unused
          before - @model.materials.length
        end
      end

      # Sets the texture's real-world width; height follows the image aspect
      # ratio unless given.
      def set_texture_size(name, width, height = nil)
        material = find!(name)
        texture = material.texture || raise(OperationError, "'#{name}' has no texture")
        width = width.to_f
        raise OperationError, 'Width must be greater than zero' unless width.positive?

        height = height ? height.to_f : width * texture.image_height / texture.image_width.to_f
        operation('Set Texture Size') do
          material.texture.size = [width, height]
          material
        end
      end

      # Selects the entities in the current editing context that use the
      # material directly, or contain something that uses it.
      def select_users(name)
        material = find!(name)
        containing = definitions_using(material)
        selection = @model.selection
        selection.clear
        @model.active_entities.each do |e|
          nested = e.respond_to?(:definition) && containing.include?(e.definition)
          selection.add(e) if nested || uses?(e, material)
        end
        selection.length
      end

      def unique_name(base)
        return @model.materials.unique_name(base) if @model.materials.respond_to?(:unique_name)

        name = base
        i = 1
        name = "#{base} #{i += 1}" while @model.materials[name]
        name
      end

      # Runs the block as one undo step; rolls back on any error.
      def operation(title)
        @model.start_operation("SuperMats: #{title}", true)
        result = yield
        @model.commit_operation
        result
      rescue StandardError => e
        @model.abort_operation
        @logger&.error("#{title} failed: #{e.class}: #{e.message}")
        raise e.is_a?(OperationError) ? e : OperationError.new("#{title} failed: #{e.message}")
      end

      private

      def replace_uses(sources, target)
        count = 0
        @scanner.each_entity do |e|
          if e.respond_to?(:material) && sources.include?(e.material)
            e.material = target
            count += 1
          end
          if e.respond_to?(:back_material) && sources.include?(e.back_material)
            e.back_material = target
            count += 1
          end
        end
        count
      end

      def copy_properties(source, copy)
        copy.color = source.color
        copy.alpha = source.alpha
        copy.colorize_type = source.colorize_type if copy.respond_to?(:colorize_type=)
        return unless source.texture

        image = source.texture.respond_to?(:image_rep) ? source.texture.image_rep : source.texture.filename
        copy.texture = image
        copy.texture.size = [source.texture.width, source.texture.height]
      end

      # Definitions that use the material anywhere inside (recursively).
      def definitions_using(material)
        memo = {}
        @model.definitions.each { |d| definition_uses?(d, material, memo) }
        memo.select { |_, used| used }.keys
      end

      def definition_uses?(definition, material, memo)
        return memo[definition] if memo.key?(definition)

        memo[definition] = false # guards against cycles
        memo[definition] = definition.entities.any? do |e|
          uses?(e, material) || (e.respond_to?(:definition) && definition_uses?(e.definition, material, memo))
        end
      end

      def uses?(entity, material)
        (entity.respond_to?(:material) && entity.material == material) ||
          (entity.respond_to?(:back_material) && entity.back_material == material)
      end
    end
  end
end
