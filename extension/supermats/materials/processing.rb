# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Materials
    # Puts processed images onto materials, keeps the original image so it
    # can be restored, and creates randomized variations.
    #
    # The engine writes every result as a new file in the cache; this class
    # only points the material at it. Each change is one undo step.
    class Processing
      DICT = 'SuperMats'

      def initialize(model, manager, cache_dir:, keep_originals: true)
        @model = model
        @manager = manager
        @cache_dir = cache_dir
        @keep_originals = keep_originals
      end

      # Writes the material's current image to the work folder so the engine
      # can read it (the image may only exist inside the .skp file).
      def export_source(name)
        material = @manager.find!(name)
        texture = material.texture || raise(OperationError, "'#{name}' has no texture")
        # Unique name: a preview and a job (or two jobs) on the same material
        # must never write or delete each other's file.
        path = cache_file('work', "#{safe(material.display_name)}-#{unique_suffix}#{extension(texture)}")
        raise OperationError, "Could not read the texture of '#{name}'" unless texture.write(path)

        path
      end

      # Removes work files left behind (crash, SketchUp closed mid-job).
      def self.prune_work(cache_dir, max_age_s: 86_400)
        cutoff = Time.now - max_age_s
        Dir.glob(File.join(cache_dir, 'work', '*')).each do |f|
          File.delete(f) if File.file?(f) && File.mtime(f) < cutoff
        rescue SystemCallError
          nil
        end
      end

      def processed_dir
        dir = File.join(@cache_dir, 'processed')
        FileUtils.mkdir_p(dir)
        dir
      end

      # Path of the saved original, or nil when there is none (or it was
      # deleted from the cache).
      def original_file(material)
        path = material.respond_to?(:get_attribute) && material.get_attribute(DICT, 'original_file')
        path && File.file?(path) ? path : nil
      end

      # Uses the image at path as the material's texture. The texture keeps
      # its real-world width; height follows the new aspect ratio.
      # world_scale: how much real-world width the new image covers compared
      # with the old one (seamless trims, no-repeat enlarges), so the pattern
      # keeps its real size.
      def apply(name, image_path, title: 'Process Texture', world_scale: 1.0)
        material = @manager.find!(name)
        texture = material.texture || raise(OperationError, "'#{name}' has no texture")
        scale = world_scale.to_f
        width = texture.width * (scale.positive? ? scale : 1.0)
        original = remember_original(material) if @keep_originals && !original_file(material)
        @manager.operation(title) do
          store_original(material, original, texture) if original
          set_texture(material, image_path, width)
          material
        end
      end

      def revert(name)
        material = @manager.find!(name)
        path = original_file(material) || raise(OperationError, "No original texture saved for '#{name}'")
        width = material.get_attribute(DICT, 'original_width')
        height = material.get_attribute(DICT, 'original_height')
        @manager.operation('Revert Texture') do
          material.texture = path
          raise OperationError, 'SketchUp could not read the original image' unless material.texture

          material.texture.size = [width, height] if width && height
          %w[original_file original_width original_height].each { |k| material.delete_attribute(DICT, k) }
          material
        end
      end

      # New materials "<name> var 1..n", each a copy of the source with one
      # of the images. Returns the new materials.
      def create_variations(name, image_paths)
        source = @manager.find!(name)
        width = source.texture&.width
        @manager.operation('Create Variations') do
          image_paths.each_with_index.map do |path, i|
            copy = @model.materials.add(@manager.unique_name("#{source.display_name} var #{i + 1}"))
            @manager.copy_properties(source, copy)
            set_texture(copy, path, width)
            copy
          end
        end
      end

      # Randomize across faces: creates the variation materials and paints
      # each face with the original or one of the variations at random.
      # One undo step. Returns the number of faces painted.
      def scatter(name, image_paths, faces, seed: Random.new_seed)
        source = @manager.find!(name)
        width = source.texture&.width
        rng = Random.new(seed)
        @manager.operation('Randomize Across Faces') do
          variants = image_paths.each_with_index.map do |path, i|
            copy = @model.materials.add(@manager.unique_name("#{source.display_name} var #{i + 1}"))
            @manager.copy_properties(source, copy)
            set_texture(copy, path, width)
            copy
          end
          paint_randomly(faces, source, [source, *variants], rng)
        end
      end

      private

      def paint_randomly(faces, source, choices, rng)
        faces.each do |face|
          pick = choices[rng.rand(choices.size)]
          face.material = pick if face.material == source
          face.back_material = pick if face.respond_to?(:back_material) && face.back_material == source
        end
        faces.size
      end

      def set_texture(material, path, width)
        material.texture = path
        texture = material.texture
        raise OperationError, 'SketchUp could not read the processed image' unless texture
        return unless width.to_f.positive? && texture.image_width.to_i.positive?

        texture.size = [width, width * texture.image_height / texture.image_width.to_f]
      end

      # Copies the current image to cache/originals before the first change.
      def remember_original(material)
        texture = material.texture
        path = cache_file('originals', "#{safe(material.display_name)}-#{unique_suffix}#{extension(texture)}")
        texture.write(path) ? path : nil
      end

      def store_original(material, path, texture)
        material.set_attribute(DICT, 'original_file', path)
        material.set_attribute(DICT, 'original_width', texture.width.to_f)
        material.set_attribute(DICT, 'original_height', texture.height.to_f)
      end

      def cache_file(folder, name)
        dir = File.join(@cache_dir, folder)
        FileUtils.mkdir_p(dir)
        File.join(dir, name)
      end

      def extension(texture)
        ext = File.extname(texture.filename.to_s).downcase
        ext = '.jpg' if ext == '.jpeg'
        TextureIO::IMAGE_EXTENSIONS.include?(ext) && ext != '.psd' ? ext : '.png'
      end

      def safe(name)
        cleaned = name.to_s.gsub(/[^\w\- ]/, '_').strip[0, 60]
        cleaned.empty? ? 'texture' : cleaned
      end

      def unique_suffix
        Random.urandom(4).unpack1('H*')
      end
    end
  end
end
