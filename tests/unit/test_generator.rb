# frozen_string_literal: true

require_relative 'test_helper'
require_relative 'fakes'
%w[scanner manager texture_io library_io].each do |f|
  require File.join(PLUGIN_ROOT_DIR, 'materials', f)
end
require File.join(PLUGIN_ROOT_DIR, 'ui', 'generator_controller')
require File.join(PLUGIN_ROOT_DIR, 'engine', 'bridge')

class TestGeneratorController < Minitest::Test
  class Engine
    attr_reader :requests

    def initialize = @requests = []

    def request(method, params = {}, timeout: nil, on_progress: nil, &block)
      @requests << { method: method, params: params, timeout: timeout, callback: block, progress: on_progress }
      @requests.size
    end

    def reply(index, result, error = nil) = @requests[index][:callback].call(result, error)
    def last = @requests.last
  end

  class Dialogs
    attr_accessor :file

    def open_file(_title, _filter) = file
  end

  def setup
    @dir = Dir.mktmpdir
    @model = Fakes::Model.new(materials: [Fakes::Material.new('Existing')])
    @engine = Engine.new
    @sent = []
    @changes = 0
    @dialogs = Dialogs.new
    @controller = SuperMats::UI::GeneratorController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine,
      settings: SuperMats::Core::Settings.new(File.join(@dir, 's.json')), cache_dir: @dir,
      library_dir: File.join(@dir, 'library'), work_dir: File.join(@dir, 'work'),
      dialogs: @dialogs, on_change: -> { @changes += 1 }
    )
    @texture = File.join(@dir, 'gen.png')
    @normal = File.join(@dir, 'gen_normal.png')
    [@texture, @normal].each { |f| File.write(f, 'x') }
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def item
    { 'name' => 'Lobby floor', 'texture' => @texture, 'maps' => { 'normal' => @normal }, 'width_mm' => 600.0,
      'color' => '#c0b0a0', 'pbr' => { 'roughness_factor' => 1.0 } }
  end

  def test_preview_asks_engine_at_preview_size
    @controller.handle('generate:preview', { 'kind' => 'tiles', 'params' => { 'rows' => 3 }, 'req' => 4 })
    assert_equal 'generate.preview', @engine.last[:method]
    assert_equal 384, @engine.last[:params][:size]
    assert_equal({ 'rows' => 3 }, @engine.last[:params][:params])
    @engine.reply(0, { 'color' => 'data:x' })
    assert_equal({ req: 4, color: 'data:x' }, last('generate:preview'))
  end

  def test_create_adds_material_to_model_and_cleans_up
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => 'Lobby floor', 'size' => 4096, 'width_mm' => 600 })
    params = @engine.last[:params]
    assert_equal ['generate.create', 4096, 600.0], [@engine.last[:method], params[:size], params[:width_mm]]
    assert_equal %w[normal roughness ao], params[:maps]
    assert_equal 'running', last('generate:job')[:state]
    @engine.reply(0, item)
    material = @model.materials['Lobby floor']
    assert material, 'material created'
    assert_equal @texture, material.texture.filename
    assert_match(/added to the model/, last('generate:job')[:message])
    assert_equal 1, @changes
    refute File.exist?(@texture), 'work files removed'
  end

  def test_create_can_save_to_library_only
    payload = { 'kind' => 'stone', 'name' => 'Patio', 'to_model' => false, 'to_library' => true, 'category' => 'Stone' }
    @controller.handle('generate:create', payload)
    @engine.reply(0, item)
    add = @engine.last
    assert_equal 'library.add', add[:method]
    assert_equal 'Stone', add[:params][:item]['category']
    refute add[:params][:item].key?('id')
    assert_nil @model.materials['Lobby floor']
    assert File.exist?(@texture), 'kept until the library copied it'
    @engine.reply(1, { 'id' => 'abc' })
    refute File.exist?(@texture)
    assert_match(/saved to the library/, last('library:done')[:message])
  end

  def test_plain_colour_needs_no_engine
    @controller.handle('generate:create', { 'kind' => 'color', 'name' => 'Sage', 'params' => { 'color' => '#9caf88' } })
    assert_empty @engine.requests
    material = @model.materials['Sage']
    assert_equal [0x9c, 0xaf, 0x88], Array(material.color).first(3)
  end

  def test_two_generated_materials_are_not_merged
    @controller.handle('generate:create', { 'kind' => 'color', 'name' => 'A', 'params' => { 'color' => '#111111' } })
    @controller.handle('generate:create', { 'kind' => 'color', 'name' => 'B', 'params' => { 'color' => '#222222' } })
    assert @model.materials['A'] && @model.materials['B']
  end

  def test_validation
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => ' ' })
    assert_match(/name/, last('app:error')[:message])
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => 'X', 'to_model' => false })
    assert_match(/model, library or both/, last('app:error')[:message])
    @controller.handle('generate:create', { 'kind' => 'color', 'name' => 'X', 'params' => { 'color' => 'red' } })
    assert_match(/colour/, last('app:error')[:message])
  end

  def test_one_job_at_a_time_and_engine_errors
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => 'X' })
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => 'Y' })
    assert_match(/already being created/, last('app:error')[:message])
    @engine.reply(0, nil, 'Out of memory')
    assert_equal({ state: 'error', message: 'Out of memory' }, last('generate:job'))
    @controller.handle('generate:create', { 'kind' => 'tiles', 'name' => 'Y' })
    assert_equal 2, @engine.requests.size
  end

  def test_pick_image
    @dialogs.file = '/photos/oak.jpg'
    @controller.handle('generate:pick_image', {})
    assert_equal({ path: '/photos/oak.jpg' }, last('generate:image'))
  end
end
