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
        path && "#{self.class.file_url(path)}?v=#{@version}"
      end

      # file:/// URL the panel can load (spaces and # escaped).
      def self.file_url(path)
        encoded = path.to_s.tr('\\', '/').gsub('%', '%25').gsub(' ', '%20').gsub('#', '%23')
        encoded.start_with?('/') ? "file://#{encoded}" : "file:///#{encoded}"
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
