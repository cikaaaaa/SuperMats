# frozen_string_literal: true

module SuperMats
  # Menu entries and the SuperMats toolbar.
  module Commands
    class << self
      def install_menus
        panel = panel_command
        menu = ::UI.menu('Extensions').add_submenu(PLUGIN_NAME)
        menu.add_item(panel)
        menu.add_separator
        menu.add_item('Check Image Engine') { check_engine }
        menu.add_item('Open Log Folder') { open_folder(Core::Platform.log_dir) }
        menu.add_item('About SuperMats') { about }

        toolbar = ::UI::Toolbar.new(PLUGIN_NAME)
        toolbar.add_item(panel)
        toolbar.restore
      end

      def panel_command
        cmd = ::UI::Command.new('SuperMats Panel') { UI::Panel.toggle }
        icon = File.join(PLUGIN_ROOT, 'images', 'panel.svg')
        cmd.small_icon = icon
        cmd.large_icon = icon
        cmd.tooltip = 'SuperMats Panel'
        cmd.status_bar_text = 'Open the SuperMats material panel.'
        cmd.set_validation_proc { UI::Panel.visible? ? MF_CHECKED : MF_UNCHECKED }
        cmd
      end

      def about
        ::UI.messagebox(<<~TEXT)
          #{PLUGIN_NAME} #{VERSION}
          #{Core::VersionInfo.summary}
          PBR materials: #{Core::VersionInfo.supports?(:pbr_materials) ? 'yes' : 'no (SketchUp 2025+)'}
        TEXT
      end

      def check_engine
        App.engine.request('ping', {}, timeout: 30) do |result, error|
          if error
            ::UI.messagebox("Image engine not available:\n#{error}")
          else
            ::UI.messagebox("Image engine #{result['engine_version']} is running " \
                            "(Python #{result['python']}).")
          end
        end
      rescue Engine::Bridge::EngineError => e
        ::UI.messagebox("Image engine could not start:\n#{e.message}")
      end

      def open_folder(path)
        ::UI.openURL("file:///#{path.tr('\\', '/')}")
      end
    end
  end
end
