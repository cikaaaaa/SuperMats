# frozen_string_literal: true

require 'sketchup'
require 'fileutils'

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
  require File.join(PLUGIN_ROOT, 'ui', 'generator_controller')
  require File.join(PLUGIN_ROOT, 'ui', 'supplier_controller')
  require File.join(PLUGIN_ROOT, 'materials', 'setting_out')
  require File.join(PLUGIN_ROOT, 'materials', 'grout_applier')
  require File.join(PLUGIN_ROOT, 'ui', 'pick_point_tool')
  require File.join(PLUGIN_ROOT, 'ui', 'grout_controller')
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
        tidy_up
        schedule_engine_start
        @booted = true
      rescue StandardError => e
        # Never let a boot error break SketchUp itself.
        @logger&.error("Boot failed: #{e.class}: #{e.message}\n#{e.backtrace&.first(10)&.join("\n")}")
        warn "SuperMats failed to start: #{e.message}"
      end

      private

      def tidy_up
        prune_old_engines
        Materials::Processing.prune_work(Core::Platform.cache_dir)
      end

      # Start the engine a few seconds after SketchUp has loaded, so the
      # panel finds it ready. Setting engine.start_with_sketchup = false
      # starts it only when the panel needs it.
      def schedule_engine_start
        return if @settings.get('engine.start_with_sketchup') == false
        return unless defined?(::UI) && ::UI.respond_to?(:start_timer)

        ::UI.start_timer(3, false) { @engine.prestart }
      end

      # Engine folders of older versions are left behind by updates (their
      # files may have been in use). Remove them; skip any still locked.
      def prune_old_engines
        current = "engine-#{VERSION}"
        Dir.glob(File.join(PLUGIN_ROOT, 'bin', 'engine-*')).each do |dir|
          next if File.basename(dir) == current || !File.directory?(dir)

          FileUtils.rm_rf(dir)
          @logger.info("Removed old engine folder #{File.basename(dir)}") unless File.exist?(dir)
        rescue SystemCallError => e
          @logger.info("Old engine folder #{File.basename(dir)} not removed yet: #{e.message}")
        end
      end
    end
  end

  unless file_loaded?(__FILE__)
    App.boot
    file_loaded(__FILE__)
  end
end
