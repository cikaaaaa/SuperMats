# frozen_string_literal: true

require 'testup/testcase'

module SuperMats
  module Tests
    class TC_SuperMats_Panel < TestUp::TestCase
      def teardown
        SuperMats::UI::Panel.toggle if SuperMats::UI::Panel.visible?
      end

      def test_panel_opens_and_closes
        SuperMats::UI::Panel.show
        assert(SuperMats::UI::Panel.visible?)
        SuperMats::UI::Panel.toggle
        refute(SuperMats::UI::Panel.visible?)
      end

      def test_panel_html_is_bundled
        assert(File.exist?(File.join(SuperMats::PLUGIN_ROOT, 'html', 'index.html')))
      end
    end
  end
end
