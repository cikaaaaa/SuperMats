# frozen_string_literal: true

require_relative 'test_helper'

class TestBridge < Minitest::Test
  Bridge = SuperMats::Engine::Bridge

  def setup
    @dir = Dir.mktmpdir
    @logger = SuperMats::Core::Logger.new(@dir, level: :debug)
    @settings = SuperMats::Core::Settings.new(File.join(@dir, 's.json'))
    @old_pp = ENV['PYTHONPATH']
    ENV['PYTHONPATH'] = ENGINE_DIR
    @settings.set('engine.command', [python_cmd, '-m', 'supermats_engine'])
    @bridge = Bridge.new(settings: @settings, logger: @logger, plugin_root: @dir)
  end

  def teardown
    @bridge.stop
    ENV['PYTHONPATH'] = @old_pp
    FileUtils.remove_entry(@dir)
  end

  def test_ping_round_trip
    result = @bridge.request_sync('ping')
    assert_equal true, result['pong']
    assert @bridge.running?
  end

  def test_many_requests_get_matching_replies
    results = {}
    10.times { |i| @bridge.request('ping') { |res, _err| results[i] = res } }
    deadline = Time.now + 20
    @bridge.poll while results.size < 10 && Time.now < deadline
    assert_equal 10, results.size
  end

  def test_engine_error_is_reported
    err = assert_raises(Bridge::EngineError) { @bridge.request_sync('no_such_method') }
    assert_match(/Unknown method/, err.message)
  end

  def test_crash_is_detected_and_engine_restarts
    @bridge.request_sync('ping')
    wait_thread = @bridge.instance_variable_get(:@wait_thread)
    Process.kill("KILL", @bridge.instance_variable_get(:@pid))
    wait_thread.join(5)
    @bridge.poll
    refute @bridge.running?
    assert_equal 1, @bridge.restarts
    # The next request starts a fresh engine.
    assert_equal true, @bridge.request_sync('ping')['pong']
  end

  def test_restart_ends_old_requests_and_starts_new_engine
    @bridge.request_sync('ping')
    old_pid = @bridge.instance_variable_get(:@pid)
    pending_error = nil
    @bridge.request('ping', {}) { |_res, err| pending_error = err }
    @bridge.stop
    assert_equal 'Image engine was restarted', pending_error
    assert_equal true, @bridge.request_sync('ping')['pong']
    refute_equal old_pid, @bridge.instance_variable_get(:@pid)
  end

  def test_progress_notifications_reach_the_caller
    events = []
    outcome = nil
    @bridge.request('library.import_folder', { root: File.join(@dir, 'lib'), folder: @dir },
                    on_progress: ->(f, m) { events << [f, m] }) { |res, err| outcome = [res, err] }
    deadline = Time.now + 20
    @bridge.poll while outcome.nil? && Time.now < deadline
    assert_nil outcome[1]
    assert_equal 0, outcome[0]['added']
  end

  def test_missing_engine_raises_clear_error
    settings = SuperMats::Core::Settings.new(File.join(@dir, 'x.json'))
    old = ENV.delete('SUPERMATS_ENGINE_CMD')
    bridge = Bridge.new(settings: settings, logger: @logger, plugin_root: @dir)
    err = assert_raises(Bridge::EngineError) { bridge.command }
    assert_match(/not found/, err.message)
  ensure
    ENV['SUPERMATS_ENGINE_CMD'] = old if old
  end
end

class TestBridgePathWithSpaces < Minitest::Test
  # The bundled engine lives under ".../SketchUp 2026/..."; a one-element
  # command with a space must not be split by the shell.
  def test_engine_path_with_spaces_starts
    Dir.mktmpdir do |root|
      dir = File.join(root, 'SketchUp 2026', 'bin')
      FileUtils.mkdir_p(dir)
      exe = write_launcher(dir)
      logger = SuperMats::Core::Logger.new(root)
      settings = SuperMats::Core::Settings.new(File.join(root, 's.json'))
      settings.set('engine.command', [exe])
      old = ENV['PYTHONPATH']
      ENV['PYTHONPATH'] = ENGINE_DIR
      bridge = SuperMats::Engine::Bridge.new(settings: settings, logger: logger, plugin_root: root)
      assert_equal true, bridge.request_sync('ping')['pong']
    ensure
      bridge&.stop
      ENV['PYTHONPATH'] = old
    end
  end

  private

  # A launcher program in a folder with a space; a batch file on Windows,
  # a shell script elsewhere.
  def write_launcher(dir)
    if SuperMats::Core::Platform.windows?
      exe = File.join(dir, 'engine launcher.cmd')
      File.write(exe, "@#{python_cmd} -m supermats_engine %*\r\n")
    else
      exe = File.join(dir, 'engine launcher')
      File.write(exe, "#!/bin/sh\nexec #{python_cmd} -m supermats_engine \"$@\"\n")
      File.chmod(0o755, exe)
    end
    exe
  end
end
