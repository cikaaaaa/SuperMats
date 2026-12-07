# frozen_string_literal: true

require_relative 'test_helper'
require File.join(PLUGIN_ROOT_DIR, 'ui', 'router')

class TestRouter < Minitest::Test
  class FakeEngine
    attr_reader :stopped, :reset
    attr_accessor :reply, :raise_error

    def request(_method, _params = {}, timeout: nil)
      raise SuperMats::Engine::Bridge::EngineError, 'no engine' if raise_error

      yield(*reply)
    end

    def stop = @stopped = true
    def reset_restarts = @reset = true
  end

  def setup
    @dir = Dir.mktmpdir
    @settings = SuperMats::Core::Settings.new(File.join(@dir, 'settings.json'))
    @logger = SuperMats::Core::Logger.new(@dir)
    @engine = FakeEngine.new
    @engine.reply = [{ 'engine_version' => '0.1.0', 'python' => '3.12' }, nil]
    @sent = []
    @router = SuperMats::UI::Router.new(settings: @settings, logger: @logger, engine: @engine,
                                        send_to_ui: ->(type, payload) { @sent << [type, payload] })
    @engine.reply = [{ 'engine_version' => SuperMats::VERSION, 'python' => '3.12' }, nil]
  end

  def teardown
    FileUtils.remove_entry(@dir)
  end

  def types = @sent.map(&:first)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_app_ready_sends_info_settings_and_engine_status
    @router.handle_json('{"type":"app:ready"}')
    assert_equal %w[app:info settings:data engine:status engine:status ai:status], types
    assert_equal 'running', last('engine:status')[:state]
    assert_equal 8192, last('settings:data')[:values]['processing.max_texture_px']
  end

  def test_ai_status_comes_from_capabilities
    @engine.reply = [{ 'engine_version' => SuperMats::VERSION, 'local_ai' => { 'available' => true, 'gpu' => true } }, nil]
    @router.handle_json('{"type":"app:ready"}')
    assert_equal({ 'available' => true, 'gpu' => true }, last('ai:status'))
  end

  def test_local_ai_test_uses_device_setting
    calls = []
    @engine.define_singleton_method(:request) do |method, params = {}, timeout: nil, &blk|
      calls << [method, params]
      blk.call({ 'ok' => true, 'device' => 'gpu' }, nil)
    end
    @settings.set('ai.device', 'gpu')
    @router.handle('ai:test', {})
    assert_equal [['ai.test', { device: 'gpu' }]], calls
    assert_equal({ 'ok' => true, 'device' => 'gpu', 'tested' => true }, last('ai:status'))
  end

  def test_quality_setting_accepts_known_values_only
    @router.handle('settings:set', { 'key' => 'processing.quality', 'value' => 'local' })
    assert_equal 'local', @settings.get('processing.quality')
    @router.handle('settings:set', { 'key' => 'processing.quality', 'value' => 'cloud' })
    assert_equal 'app:error', types.last
    assert_equal 'local', @settings.get('processing.quality')
  end

  def test_setting_is_validated_and_saved
    @router.handle('settings:set', { 'key' => 'processing.max_texture_px', 'value' => 4096 })
    assert_equal 'settings:saved', types.last
    reloaded = SuperMats::Core::Settings.load(@settings.path)
    assert_equal 4096, reloaded.get('processing.max_texture_px')
  end

  def test_invalid_setting_value_is_rejected
    @router.handle('settings:set', { 'key' => 'processing.max_texture_px', 'value' => 123 })
    assert_equal 'app:error', types.last
    assert_equal 8192, @settings.get('processing.max_texture_px')
  end

  def test_non_editable_setting_is_rejected
    @router.handle('settings:set', { 'key' => 'engine.command', 'value' => ['evil.exe'] })
    assert_equal 'app:error', types.last
    assert_nil @settings.get('engine.command')
  end

  def test_outdated_engine_is_flagged
    @engine.reply = [{ 'engine_version' => '0.0.1', 'python' => '3.12' }, nil]
    @router.handle('engine:check', {})
    assert_equal 'outdated', last('engine:status')[:state]
    assert_equal SuperMats::VERSION, last('engine:status')[:expected]
  end

  def test_engine_error_is_reported
    @engine.reply = [nil, 'crashed']
    @router.handle('engine:check', {})
    assert_equal({ state: 'error', message: 'crashed' }, last('engine:status'))
  end

  def test_engine_that_cannot_start_is_reported
    @engine.raise_error = true
    @router.handle('engine:check', {})
    assert_equal 'error', last('engine:status')[:state]
  end

  def test_restart_stops_resets_and_checks
    @router.handle('engine:restart', {})
    assert @engine.stopped
    assert @engine.reset
    assert_equal 'running', last('engine:status')[:state]
  end

  def test_unknown_message_and_bad_json
    @router.handle('nope', {})
    assert_equal 'app:error', types.last
    @router.handle_json('{bad')
    assert_equal 1, @sent.size
  end

  def test_prefixed_messages_go_to_controllers
    handled = []
    controller = Object.new
    controller.define_singleton_method(:handle) { |type, payload| handled << [type, payload] }
    router = SuperMats::UI::Router.new(settings: @settings, logger: @logger, engine: @engine,
                                       send_to_ui: ->(*) {}, controllers: { 'library:' => controller })
    router.handle('library:list', { 'query' => 'x' })
    assert_equal [['library:list', { 'query' => 'x' }]], handled
  end
end
