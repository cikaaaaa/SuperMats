# frozen_string_literal: true

require 'json'
require_relative 'test_helper'
require_relative 'fakes'
%w[scanner manager texture_io library_io processing setting_out grout_applier].each do |f|
  require File.join(PLUGIN_ROOT_DIR, 'materials', f)
end
require File.join(PLUGIN_ROOT_DIR, 'ui', 'grout_controller')

class TestSettingOut < Minitest::Test
  SO = SuperMats::Materials::SettingOut
  SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]].freeze

  def test_floor_axes_follow_red_and_green
    x, y = SO.axes([0, 0, 1])
    assert_equal [1.0, 0.0, 0.0], x
    assert_in_delta 1.0, y[1]
    x, y = SO.axes([0, 0, -1]) # a ceiling, seen from below
    assert_equal [1.0, 0.0, 0.0], x
    assert_in_delta 1.0, y[1]
  end

  def test_wall_axes_are_horizontal_and_up
    x, y = SO.axes([0, -1, 0])
    assert_in_delta 0.0, x[2]
    assert_in_delta 1.0, y[2]
  end

  def test_origins
    assert_equal [0, 0], SO.origin(SQUARE, 'corner', [4, 4])
    assert_equal [3.0, 3.0], SO.origin(SQUARE, 'centre', [4, 4])
    assert_equal [2, 7], SO.origin(SQUARE, 'point', [4, 4], [2, 7])
  end

  def test_clip_to_polygon_with_a_hole
    hole = [[4, 4], [6, 4], [6, 6], [4, 6]]
    parts = SO.clip([-5, 5], [15, 5], SQUARE, [hole])
    assert_equal [[[0.0, 5.0], [4.0, 5.0]], [[6.0, 5.0], [10.0, 5.0]]], parts
    assert_empty SO.clip([20, 0], [30, 0], SQUARE)
  end

  def test_grid_lines_cover_the_face_once
    cells = [[[0, 0], [5, 0], [5, 5], [0, 5]]] # one 5x5 tile per 5x5 repeat
    segs = SO.segments(cells, [5, 5], [0, 0], SQUARE)
    total = segs.sum { |a, b| Math.hypot(b[0] - a[0], b[1] - a[1]) }
    # the middle vertical and horizontal joints (the face's own edges are left out)
    assert_in_delta 20.0, total, 1e-6
    keys = segs.map { |s| s.map { |p| p.map { |c| c.round(3) } }.sort }
    assert_equal keys.uniq.size, keys.size
  end
end

class TestGroutController < Minitest::Test
  class Engine
    attr_reader :requests

    def initialize = @requests = []

    def request(method, params = {}, timeout: nil, on_progress: nil, &block)
      @requests << { method: method, params: params, timeout: timeout, callback: block, progress: on_progress }
      @requests.size
    end

    def reply(result, error = nil) = @requests.last[:callback].call(result, error)
    def last = @requests.last
  end

  Vertex = Struct.new(:position)

  class Loop
    attr_reader :vertices

    def initialize(points) = @vertices = points.map { |p| Vertex.new(p) }
  end

  class FloorFace
    attr_accessor :material
    attr_reader :positioned, :outer_loop, :loops

    def initialize(size)
      @outer_loop = Loop.new([[0, 0, 0], [size, 0, 0], [size, size, 0], [0, size, 0]])
      @loops = [@outer_loop]
    end

    def normal = [0, 0, 1]
    def position_material(material, points, front) = @positioned = [material, points, front]
  end

  class Group
    attr_accessor :name, :layer
    attr_reader :entities

    def initialize = @entities = Lines.new
  end

  class Lines
    attr_reader :lines

    def initialize = @lines = []
    def add_line(a, b) = @lines << [a, b]
  end

  class Entities < Array
    def add_group = Group.new.tap { |g| self << g }
  end

  class Layers < Hash
    def add(name) = self[name] = name
  end

  def setup
    @dir = Dir.mktmpdir
    texture = Fakes::Texture.new('tiles.png', 512, 512, 1200 / 25.4)
    @model = Fakes::Model.new(materials: [Fakes::Material.new('Tiles', texture: texture)], entities: Entities.new)
    @model.define_singleton_method(:layers) { @layers ||= Layers.new }
    @engine = Engine.new
    @sent = []
    @picks = []
    @controller = SuperMats::UI::GroutController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine,
      settings: SuperMats::Core::Settings.new(File.join(@dir, 's.json')), cache_dir: @dir,
      library_dir: File.join(@dir, 'library'), work_dir: File.join(@dir, 'work'),
      pick_point: ->(&blk) { @picks << blk }
    )
    @out = File.join(@dir, 'grouted.png')
    File.write(@out, 'x')
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_open_detects_existing_grout_and_reports_width
    @controller.handle('grout:open', { 'name' => 'Tiles' })
    assert_equal 'grout.detect', @engine.last[:method]
    @engine.reply({ 'found' => true, 'tile_px' => [233, 232] })
    reply = last('grout:detected')
    assert_equal 'Tiles', reply['name']
    assert_in_delta 1200.0, reply['width_mm']
    assert reply['found']
    assert_nil reply['saved']
  end

  def test_preview_passes_settings
    @controller.handle('grout:preview', { 'name' => 'Tiles', 'params' => { 'pattern' => 'half' }, 'req' => 3 })
    assert_equal({ 'pattern' => 'half' }, @engine.last[:params][:params])
    @engine.reply({ 'color' => 'data:' })
    assert_equal 3, last('grout:preview')[:req]
  end

  def test_apply_creates_material_paints_faces_and_draws_lines
    face = FloorFace.new(1200 / 25.4)
    @model.selection.add(face)
    params = { 'pattern' => 'stack', 'tile_w' => 600, 'tile_h' => 600, 'joint' => 0 }
    @controller.handle('grout:apply', { 'name' => 'Tiles', 'new_name' => 'Tiles + grout', 'params' => params,
                                        'origin' => 'corner', 'lines' => true })
    assert_equal 'grout.create', @engine.last[:method]
    @engine.reply({ 'texture' => @out, 'maps' => {}, 'width_mm' => 1200.0, 'height_mm' => 1200.0,
                    'cells' => [[[0, 0], [600, 0], [600, 600], [0, 600]], [[600, 0], [1200, 0], [1200, 600], [600, 600]],
                                [[0, 600], [600, 600], [600, 1200], [0, 1200]],
                                [[600, 600], [1200, 600], [1200, 1200], [600, 1200]]] })
    material = @model.materials['Tiles + grout']
    refute_nil material
    assert_same material, face.material
    _, points, front = face.positioned
    assert front
    assert_equal [0, 0, 0], points[1]
    assert_in_delta 1200 / 25.4, points[2][0]
    group = @model.entities.first
    assert_equal 'SuperMats setting out', group.layer
    assert_equal 4, group.entities.lines.size # the middle joints, in two pieces each
    saved = JSON.parse(material.get_attribute('SuperMats', 'grout'))
    assert_equal 'Tiles', saved['source']
    assert_equal 'done', last('grout:job')[:state]
    assert_match(/on 1 face, 4 joint lines/, last('grout:job')[:message])
  end

  def test_point_start_needs_a_pick
    @controller.handle('grout:apply', { 'name' => 'Tiles', 'new_name' => 'X', 'origin' => 'point' })
    assert_match(/Click a start point/, last('grout:job')[:message])
    @controller.handle('grout:pick_point', {})
    @picks.last.call([1, 2, 0])
    assert_equal({ ok: true }, last('grout:picked'))
    @controller.handle('grout:apply', { 'name' => 'Tiles', 'new_name' => 'X', 'origin' => 'point' })
    assert_equal 'grout.create', @engine.last[:method]
  end

  def test_name_is_required
    @controller.handle('grout:apply', { 'name' => 'Tiles', 'new_name' => ' ' })
    assert_equal 'error', last('grout:job')[:state]
    assert_empty @engine.requests
  end
end
