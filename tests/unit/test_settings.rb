# frozen_string_literal: true

require_relative 'test_helper'

class TestSettings < Minitest::Test
  Settings = SuperMats::Core::Settings

  def setup
    @dir = Dir.mktmpdir
    @path = File.join(@dir, 'settings.json')
  end

  def teardown
    FileUtils.remove_entry(@dir)
  end

  def test_defaults_when_missing
    s = Settings.load(@path)
    assert_equal 8192, s.get('processing.max_texture_px')
    assert_equal Settings::SCHEMA_VERSION, s.get('schema_version')
  end

  def test_save_and_reload_keeps_values_and_unknown_keys
    File.write(@path, '{"custom":{"x":1}}')
    s = Settings.load(@path)
    s.set('ai.provider', 'fal')
    assert s.save
    again = Settings.load(@path)
    assert_equal 'fal', again.get('ai.provider')
    assert_equal 1, again.get('custom.x')
    assert_equal 120, again.get('engine.request_timeout_s')
  end

  def test_corrupt_file_falls_back_and_backs_up
    File.write(@path, '{broken')
    s = Settings.load(@path)
    assert_equal 'info', s.get('log_level')
    assert File.exist?("#{@path}.corrupt")
  end

  def test_defaults_not_mutated
    s = Settings.load(@path)
    s.set('processing.max_texture_px', 1)
    assert_equal 8192, Settings::DEFAULTS['processing']['max_texture_px']
  end

  def test_set_creates_nested_keys
    s = Settings.load(@path)
    s.set('a.b.c', 3)
    assert_equal 3, s.get('a.b.c')
    assert_nil s.get('a.missing.x')
  end
end
