# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Materials
    # Importing images as materials, replacing a material's texture, and
    # exporting textures to files. Original image files are never changed.
    class TextureIO
      IMAGE_EXTENSIONS = %w[.png .jpg .jpeg .tif .tiff .bmp .tga .psd].freeze
      FILE_FILTER = 'Images|*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.tga;*.psd||'

      def initialize(model, manager)
        @model = model
        @manager = manager
      end

      # Creates a new material from an image file. Optional width (inches)
      # sets the real-world size; height follows the image aspect ratio.
      def import(path, width: nil)
        check_image!(path)
        name = @manager.unique_name(File.basename(path, '.*'))
        @manager.operation('Import Texture') do
          material = @model.materials.add(name)
          material.texture = path
          raise OperationError, 'SketchUp could not read this image' unless material.texture

          resize(material.texture, width) if width
          material
        end
      end

      # Swaps the image of a material. The texture keeps its real-world width
      # (so the model's look stays in scale) and the UV mapping on faces is
      # untouched; height follows the new image's aspect ratio.
      def replace(name, path)
        check_image!(path)
        material = @manager.find!(name)
        old_width = material.texture&.width
        @manager.operation('Replace Texture') do
          material.texture = path
          raise OperationError, 'SketchUp could not read this image' unless material.texture

          resize(material.texture, old_width) if old_width
          material
        end
      end

      # Writes the material's texture into a folder. Returns the file path.
      def export(name, folder)
        material = @manager.find!(name)
        texture = material.texture || raise(OperationError, "'#{name}' has no texture")
        FileUtils.mkdir_p(folder)
        ext = File.extname(texture.filename.to_s)
        ext = '.png' unless IMAGE_EXTENSIONS.include?(ext.downcase)
        path = unique_path(File.join(folder, "#{safe_file_name(material.display_name)}#{ext}"))
        raise OperationError, "Could not write #{path}" unless texture.write(path)

        path
      end

      def safe_file_name(name)
        cleaned = name.to_s.gsub(%r{[<>:"/\\|?*\x00-\x1F]}, '_').strip
        cleaned.empty? ? 'texture' : cleaned
      end

      private

      def check_image!(path)
        raise OperationError, "File not found: #{path}" unless path && File.file?(path)
        return if IMAGE_EXTENSIONS.include?(File.extname(path).downcase)

        raise OperationError, "Not a supported image: #{File.basename(path)}"
      end

      def resize(texture, width)
        width = width.to_f
        return unless width.positive? && texture.image_width.to_i.positive?

        texture.size = [width, width * texture.image_height / texture.image_width.to_f]
      end

      def unique_path(path)
        return path unless File.exist?(path)

        base = path.delete_suffix(File.extname(path))
        ext = File.extname(path)
        i = 2
        i += 1 while File.exist?("#{base} (#{i})#{ext}")
        "#{base} (#{i})#{ext}"
      end
    end
  end
end
