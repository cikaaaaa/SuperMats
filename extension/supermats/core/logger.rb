# frozen_string_literal: true

require 'fileutils'

module SuperMats
  module Core
    # Small file logger with size-based rotation. Thread-safe so the engine
    # reader thread can log too.
    class Logger
      LEVELS = { debug: 0, info: 1, warn: 2, error: 3 }.freeze
      MAX_BYTES = 2 * 1024 * 1024
      KEEP_FILES = 3

      attr_accessor :level
      attr_reader :path

      def initialize(dir, level: :info, file_name: 'supermats.log')
        FileUtils.mkdir_p(dir)
        @path = File.join(dir, file_name)
        @level = level
        @mutex = Mutex.new
      end

      LEVELS.each_key do |name|
        define_method(name) { |message| write(name, message) }
      end

      private

      def write(severity, message)
        return if LEVELS[severity] < LEVELS[@level]

        line = "#{Time.now.strftime('%Y-%m-%d %H:%M:%S')} [#{severity.to_s.upcase}] #{message}\n"
        @mutex.synchronize do
          rotate if File.exist?(@path) && File.size(@path) > MAX_BYTES
          File.open(@path, 'a:UTF-8') { |f| f.write(line) }
        end
      rescue StandardError
        # Logging must never raise into the caller.
        nil
      end

      def rotate
        (KEEP_FILES - 1).downto(1) do |i|
          older = "#{@path}.#{i}"
          File.rename(older, "#{@path}.#{i + 1}") if File.exist?(older)
        end
        File.rename(@path, "#{@path}.1")
      end
    end
  end
end
