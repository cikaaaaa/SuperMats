# frozen_string_literal: true

# Minimal stand-ins for the SketchUp objects the material code uses.
module Fakes
  Color = Struct.new(:red, :green, :blue)

  class Texture
    attr_accessor :filename, :image_width, :image_height, :width, :height, :written

    def initialize(filename, px_w, px_h, width = 39.37, height = nil)
      @filename = filename
      @image_width = px_w
      @image_height = px_h
      @width = width
      @height = height || width * px_h / px_w.to_f
    end

    def size=(pair)
      @width, @height = pair
    end

    def write(path)
      File.write(path, 'fake image')
      true
    end
  end

  class Material
    attr_accessor :name, :color, :alpha, :texture, :colorize_type, :normal_texture

    def initialize(name, color: Color.new(200, 200, 200), texture: nil)
      @name = name
      @color = color
      @alpha = 1.0
      @texture = texture
    end

    def display_name = name

    def attributes = @attributes ||= {}
    def get_attribute(dict, key, default = nil) = attributes.fetch([dict, key], default)
    def set_attribute(dict, key, value) = attributes[[dict, key]] = value
    def delete_attribute(dict, key) = attributes.delete([dict, key])

    def write_thumbnail(path, _size)
      File.write(path, 'thumb')
      true
    end

    # SketchUp reads the image; here we only accept names ending in .png/.jpg.
    def texture=(source)
      @texture = if source.is_a?(Texture)
                   source
                 elsif source.to_s =~ /\.(png|jpg)\z/i
                   Texture.new(source, 1024, 512, 10.0)
                 end
    end
  end

  class Materials
    include Enumerable

    def initialize(list = [])
      @list = list
    end

    attr_accessor :current

    def each(&) = @list.each(&)
    def [](name) = @list.find { |m| m.name == name }
    def length = @list.length
    def remove(material) = @list.delete(material)

    def add(name)
      m = Material.new(name)
      @list << m
      m
    end

    def purge_unused
      used = @used_check.call
      @list.select! { |m| used.include?(m) }
    end

    def used_check=(callable)
      @used_check = callable
    end
  end

  class Face
    attr_accessor :material, :back_material

    def initialize(material = nil, back = nil)
      @material = material
      @back_material = back
    end
  end

  class Definition
    attr_reader :entities

    def initialize(entities = [])
      @entities = entities
    end

    def image? = false
  end

  class Instance
    attr_accessor :material
    attr_reader :definition

    def initialize(definition, material = nil)
      @definition = definition
      @material = material
    end
  end

  class Selection
    include Enumerable

    attr_reader :items

    def initialize = @items = []
    def each(&) = @items.each(&)
    def clear = @items.clear
    def add(entity) = @items << entity
    def length = @items.length
  end

  class Model
    attr_reader :materials, :entities, :definitions, :selection, :operations

    def initialize(materials:, entities: [], definitions: [])
      @materials = Materials.new(materials)
      @entities = entities
      @definitions = definitions
      @selection = Selection.new
      @operations = []
      @materials.used_check = lambda {
        SuperMats::Materials::Scanner.new(self).usage_counts.keys
      }
    end

    def active_entities = @entities
    def start_operation(name, _disable_ui) = @operations << [:start, name]
    def commit_operation = @operations << [:commit]
    def abort_operation = @operations << [:abort]
  end
end
