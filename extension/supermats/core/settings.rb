# frozen_string_literal: true

require 'json'
require 'fileutils'

module SuperMats
  module Core
    # Versioned JSON settings. Unknown keys are kept, missing keys take
    # defaults, and older schema versions are migrated on load.
    class Settings
      SCHEMA_VERSION = 1

      DEFAULTS = {
        'schema_version' => SCHEMA_VERSION,
        'log_level' => 'info',
        'engine' => {
          # Optional override, e.g. ["python", "-m", "supermats_engine"].
          'command' => nil,
          'start_timeout_s' => 30,
          'start_with_sketchup' => true,
          'request_timeout_s' => 120
        },
        'processing' => {
          'max_texture_px' => 8192,
          'keep_originals' => true,
          # best: Local AI when this PC can run it, otherwise Basic.
          # basic | local | cloud (cloud is not available yet).
          'quality' => 'best'
        },
        'ai' => {
          # Local AI hardware: auto (graphics card if usable) | gpu | cpu.
          'device' => 'auto',
          # Cloud AI (optional, later). Never used unless switched on.
          'enabled' => false,
          'provider' => 'none',
          'monthly_budget_usd' => 0
        },
        'ui' => {
          'theme' => 'system'
        }
      }.freeze

      attr_reader :path

      def self.load(path, logger: nil)
        data = {}
        if File.exist?(path)
          begin
            data = JSON.parse(File.read(path, encoding: 'UTF-8'))
            data = {} unless data.is_a?(Hash)
          rescue JSON::ParserError => e
            logger&.warn("Settings file is corrupt, using defaults: #{e.message}")
            backup = "#{path}.corrupt"
            FileUtils.cp(path, backup)
            data = {}
          end
        end
        new(path, migrate(data), logger: logger)
      end

      def self.migrate(data)
        # Future schema upgrades go here, one step per version.
        data['schema_version'] = SCHEMA_VERSION
        data
      end

      def initialize(path, data = {}, logger: nil)
        @path = path
        @logger = logger
        @data = deep_merge(deep_dup(DEFAULTS), data)
      end

      # Read a value by dotted key, e.g. get('engine.request_timeout_s').
      def get(key)
        key.to_s.split('.').reduce(@data) do |node, part|
          node.is_a?(Hash) ? node[part] : nil
        end
      end

      def set(key, value)
        parts = key.to_s.split('.')
        last = parts.pop
        node = parts.reduce(@data) do |n, part|
          n[part] = {} unless n[part].is_a?(Hash)
          n[part]
        end
        node[last] = value
      end

      def to_h
        deep_dup(@data)
      end

      # Atomic write: write to a temp file, then rename.
      def save
        FileUtils.mkdir_p(File.dirname(@path))
        tmp = "#{@path}.tmp"
        File.write(tmp, JSON.pretty_generate(@data), encoding: 'UTF-8')
        File.rename(tmp, @path)
        true
      rescue StandardError => e
        @logger&.error("Could not save settings: #{e.message}")
        false
      end

      private

      def deep_merge(base, other)
        other.each do |k, v|
          base[k] = base[k].is_a?(Hash) && v.is_a?(Hash) ? deep_merge(base[k], v) : v
        end
        base
      end

      def deep_dup(obj)
        Marshal.load(Marshal.dump(obj))
      end
    end
  end
end
