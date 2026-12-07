# frozen_string_literal: true

require 'sketchup'

module SuperMats
  require File.join(PLUGIN_ROOT, 'core', 'platform')
  require File.join(PLUGIN_ROOT, 'core', 'logger')
  require File.join(PLUGIN_ROOT, 'core', 'settings')
  require File.join(PLUGIN_ROOT, 'core', 'version_info')
  require File.join(PLUGIN_ROOT, 'licensing', 'licensing')
  require File.join(PLUGIN_ROOT, 'engine', 'bridge')
  require File.join(PLUGIN_ROOT, 'materials', 'scanner')
  require File.join(PLUGIN_ROOT, 'materials', 'manager')
  require File.join(PLUGIN_ROOT, 'materials', 'texture_io')
  require File.join(PLUGIN_ROOT, 'materials', 'thumbnails')
  require File.join(PLUGIN_ROOT, 'materials', 'observers')
  require File.join(PLUGIN_ROOT, 'materials', 'processing')
  require File.join(PLUGIN_ROOT, 'materials', 'library_io')
  require File.join(PLUGIN_ROOT, 'materials', 'pbr_maps')
  require File.join(PLUGIN_ROOT, 'ui', 'lengths')
  require File.join(PLUGIN_ROOT, 'ui', 'materials_controller')
  require File.join(PLUGIN_ROOT, 'ui', 'material_jobs')
  require File.join(PLUGIN_ROOT, 'ui', 'pbr_actions')
  require File.join(PLUGIN_ROOT, 'ui', 'processing_controller')
  require File.join(PLUGIN_ROOT, 'ui', 'library_controller')
  require File.join(PLUGIN_ROOT, 'ui', 'router')
  require File.join(PLUGIN_ROOT, 'ui', 'panel')
  require File.join(PLUGIN_ROOT, 'commands')

  # Boots the extension once per SketchUp session.
  module App
    class << self
      attr_reader :logger, :settings, :engine

      def boot
        return if @booted

        @logger   = Core::Logger.new(Core::Platform.log_dir)
        @settings = Core::Settings.load(Core::Platform.settings_file, logger: @logger)
        @logger.level = (@settings.get('log_level') || 'info').to_sym
        @engine = Engine::Bridge.new(settings: @settings, logger: @logger,
                                     plugin_root: PLUGIN_ROOT)
        @logger.info("SuperMats #{VERSION} on #{Core::VersionInfo.summary}")
        Commands.install_menus
        Materials::Observers.install
        @booted = true
      rescue StandardError => e
        # Never let a boot error break SketchUp itself.
        @logger&.error("Boot failed: #{e.class}: #{e.message}\n#{e.backtrace&.first(10)&.join("\n")}")
        warn "SuperMats failed to start: #{e.message}"
      end
    end
  end

  unless file_loaded?(__FILE__)
    App.boot
    file_loaded(__FILE__)
  end
end
