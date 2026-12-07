# frozen_string_literal: true

require_relative 'test_helper'

class TestVersionInfo < Minitest::Test
  V = SuperMats::Core::VersionInfo

  def teardown
    V.override_major(nil)
  end

  def test_pbr_only_from_2025
    V.override_major(24)
    refute V.supports?(:pbr_materials)
    assert V.supported?
    V.override_major(25)
    assert V.supports?(:pbr_materials)
  end

  def test_older_versions_unsupported
    V.override_major(23)
    refute V.supported?
  end

  def test_unknown_feature_raises
    assert_raises(ArgumentError) { V.supports?(:time_travel) }
  end
end

class TestLogger < Minitest::Test
  def test_writes_and_filters_levels
    Dir.mktmpdir do |dir|
      log = SuperMats::Core::Logger.new(dir, level: :info)
      log.debug('hidden')
      log.info('visible')
      text = File.read(log.path)
      assert_includes text, '[INFO] visible'
      refute_includes text, 'hidden'
    end
  end

  def test_rotates_large_files
    Dir.mktmpdir do |dir|
      log = SuperMats::Core::Logger.new(dir)
      File.write(log.path, 'x' * (SuperMats::Core::Logger::MAX_BYTES + 1))
      log.info('after rotate')
      assert File.exist?("#{log.path}.1")
      assert_operator File.size(log.path), :<, 1000
    end
  end
end

class TestLicensing < Minitest::Test
  def test_mvp_allows_known_features
    assert SuperMats::Licensing.allowed?(:cloud_ai)
    assert_equal :pro, SuperMats::Licensing.tier_of(:pbr_generation)
    assert_raises(ArgumentError) { SuperMats::Licensing.allowed?(:unknown) }
  end
end

class TestPlatform < Minitest::Test
  def test_data_dir_override
    Dir.mktmpdir do |dir|
      ENV['SUPERMATS_HOME'] = dir
      assert_equal File.join(dir, 'settings.json'), SuperMats::Core::Platform.settings_file
      assert Dir.exist?(SuperMats::Core::Platform.log_dir)
    ensure
      ENV.delete('SUPERMATS_HOME')
    end
  end
end
