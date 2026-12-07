# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Materials
    # Small preview images of materials, written by SketchUp into the cache
    # folder and shown in the panel as file:// URLs. Rewritten only when a
    # material changes.
    class Thumbnails
      SIZE = 64

      def initialize(cache_dir)
        @dir = File.join(cache_dir, 'thumbs')
        FileUtils.mkdir_p(@dir)
        @paths = {}
        @version = 0
      end

      def url_for(material)
        key = key_for(material)
        path = @paths[key] ||= write(material, key)
        path && "file:///#{path.tr('\\', '/')}?v=#{@version}"
      end

      # Forget one material (it changed) or all of them.
      def invalidate(material = nil)
        @version += 1
        material ? @paths.delete(key_for(material)) : @paths.clear
      end

      private

      def key_for(material)
        id = material.respond_to?(:persistent_id) ? material.persistent_id : material.object_id
        "#{id}-#{material.name}"
      end

      def write(material, key)
        return nil unless material.respond_to?(:write_thumbnail)

        path = File.join(@dir, "#{key.gsub(/[^\w-]/, '_')}.png")
        material.write_thumbnail(path, SIZE) ? path : nil
      rescue StandardError
        nil
      end
    end
  end
end
