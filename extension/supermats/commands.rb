# frozen_string_literal: true

module SuperMats
  # Menu entries and toolbar commands. The full UI panel arrives in M1.
  module Commands
    class << self
      def install_menus
        menu = UI.menu('Extensions').add_submenu(PLUGIN_NAME)
        menu.add_item('About SuperMats') { about }
        menu.add_item('Check Image Engine') { check_engine }
        menu.add_separator
        menu.add_item('Open Log Folder') { open_folder(Core::Platform.log_dir) }
      end

      def about
        UI.messagebox(<<~TEXT)
          #{PLUGIN_NAME} #{VERSION}
          #{Core::VersionInfo.summary}
          PBR materials: #{Core::VersionInfo.supports?(:pbr_materials) ? 'yes' : 'no (SketchUp 2025+)'}
        TEXT
      end

      def check_engine
        App.engine.request('ping', {}, timeout: 10) do |result, error|
          if error
            UI.messagebox("Image engine not available:\n#{error}")
          else
            UI.messagebox("Image engine #{result['engine_version']} is running " \
                          "(Python #{result['python']}).")
          end
        end
      rescue Engine::Bridge::EngineError => e
        UI.messagebox("Image engine could not start:\n#{e.message}")
      end

      def open_folder(path)
        UI.openURL("file:///#{path.tr('\\', '/')}")
      end
    end
  end
end
