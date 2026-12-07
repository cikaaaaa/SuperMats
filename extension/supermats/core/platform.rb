# frozen_string_literal: true

require 'rbconfig'
require 'fileutils'

module SuperMats
  module Core
    # Operating system detection and per-user folders.
    # Windows is the primary target; macOS paths are kept ready for later.
    module Platform
      APP_FOLDER = 'SuperMats'

      class << self
        def windows?
          RbConfig::CONFIG['host_os'] =~ /mswin|mingw|cygwin/ ? true : false
        end

        def mac?
          RbConfig::CONFIG['host_os'] =~ /darwin/ ? true : false
        end

        # Root folder for settings, logs, cache and library.
        # SUPERMATS_HOME overrides it (used by tests and portable setups).
        def data_dir
          dir = ENV['SUPERMATS_HOME'] || default_data_dir
          FileUtils.mkdir_p(dir)
          dir
        end

        def settings_file
          File.join(data_dir, 'settings.json')
        end

        def log_dir
          ensure_dir(File.join(data_dir, 'logs'))
        end

        def cache_dir
          ensure_dir(File.join(data_dir, 'cache'))
        end

        def library_dir
          ensure_dir(File.join(data_dir, 'library'))
        end

        # File name of the bundled engine executable for this platform.
        def engine_executable_name
          windows? ? 'supermats-engine.exe' : 'supermats-engine'
        end

        private

        def default_data_dir
          if windows?
            File.join(ENV['APPDATA'] || File.join(Dir.home, 'AppData', 'Roaming'), APP_FOLDER)
          elsif mac?
            File.join(Dir.home, 'Library', 'Application Support', APP_FOLDER)
          else
            File.join(Dir.home, '.supermats')
          end
        end

        def ensure_dir(dir)
          FileUtils.mkdir_p(dir)
          dir
        end
      end
    end
  end
end
