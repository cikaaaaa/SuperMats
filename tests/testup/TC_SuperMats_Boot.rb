# frozen_string_literal: true

# Run inside SketchUp with TestUp 2 (https://github.com/SketchUp/testup-2).
# Add this folder to TestUp's test paths, then run the SuperMats suite.

require 'testup/testcase'

module SuperMats
  module Tests
    class TC_SuperMats_Boot < TestUp::TestCase
      def setup; end

      def teardown; end

      def test_extension_registered
        ext = Sketchup.extensions[SuperMats::PLUGIN_NAME]
        refute_nil(ext, 'SuperMats extension is not registered')
        assert(ext.loaded?, 'SuperMats extension is registered but not loaded')
      end

      def test_app_booted
        refute_nil(SuperMats::App.settings)
        refute_nil(SuperMats::App.logger)
        refute_nil(SuperMats::App.engine)
      end

      def test_supported_sketchup_version
        assert(SuperMats::Core::VersionInfo.supported?,
               "SketchUp #{Sketchup.version} is older than 2024")
      end

      def test_pbr_flag_matches_api
        has_api = Sketchup::Material.method_defined?(:normal_texture=)
        assert_equal(has_api, SuperMats::Core::VersionInfo.supports?(:pbr_materials))
      end

      def test_engine_ping
        result = SuperMats::App.engine.request_sync('ping', {}, timeout: 20)
        assert_equal(true, result['pong'])
      end
    end
  end
end
