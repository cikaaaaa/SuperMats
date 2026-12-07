# frozen_string_literal: true

require_relative 'test_helper'
require_relative 'fakes'
%w[scanner manager texture_io].each { |f| require File.join(PLUGIN_ROOT_DIR, 'materials', f) }

class TestMaterials < Minitest::Test
  def setup
    @brick = Fakes::Material.new('Brick', texture: Fakes::Texture.new('C:\\tex\\brick.jpg', 2048, 1024, 40.0))
    @brick2 = Fakes::Material.new('Brick1', texture: Fakes::Texture.new('D:/other/Brick.JPG', 2048, 1024, 40.0))
    @white = Fakes::Material.new('White', color: Fakes::Color.new(255, 255, 255))
    @unused = Fakes::Material.new('Unused')
    @inner = Fakes::Face.new(@brick2)
    @definition = Fakes::Definition.new([@inner, Fakes::Face.new(@white)])
    @group = Fakes::Instance.new(@definition)
    @face = Fakes::Face.new(@brick, @white)
    @model = Fakes::Model.new(materials: [@white, @brick, @brick2, @unused],
                              entities: [@face, @group], definitions: [@definition])
    @manager = SuperMats::Materials::Manager.new(@model)
  end

  def scan = SuperMats::Materials::Scanner.new(@model).scan
  def info(name) = scan.find { |i| i[:name] == name }

  # ----- Scanner -----

  def test_scan_lists_sorted_with_usage_and_texture
    assert_equal %w[Brick Brick1 Unused White], scan.map { |i| i[:name] }
    assert_equal 1, info('Brick')[:uses]
    assert_equal 2, info('White')[:uses] # back face + face inside the group
    assert_equal 0, info('Unused')[:uses]
    tex = info('Brick')[:texture]
    assert_equal 'brick.jpg', tex[:file]
    assert_equal [2048, 1024], tex[:px]
    assert_equal '#ffffff', info('White')[:color]
    refute info('White')[:textured]
  end

  def test_pbr_flag
    @brick.normal_texture = Object.new
    assert info('Brick')[:pbr]
    refute info('White')[:pbr]
  end

  def test_duplicate_groups_match_same_texture_case_insensitive
    assert_equal [%w[Brick Brick1]], @manager.duplicate_groups
  end

  def test_colour_only_materials_are_never_suggested_as_duplicates
    @model.materials.add('White 2').color = Fakes::Color.new(255, 255, 255)
    assert_equal [%w[Brick Brick1]], @manager.duplicate_groups
  end

  # ----- Manager -----

  def test_rename_is_one_operation
    @manager.rename('Brick', 'Red brick')
    assert_equal 'Red brick', @brick.name
    assert_equal [[:start, 'SuperMats: Rename Material'], [:commit]], @model.operations
  end

  def test_rename_rejects_existing_or_empty_names
    assert_raises(SuperMats::Materials::OperationError) { @manager.rename('Brick', 'White') }
    assert_raises(SuperMats::Materials::OperationError) { @manager.rename('Brick', '  ') }
    assert_raises(SuperMats::Materials::OperationError) { @manager.rename('Nope', 'X') }
    assert_equal 'Brick', @brick.name
  end

  def test_merge_replaces_everywhere_and_removes_sources
    result = @manager.merge(%w[Brick1], 'Brick')
    assert_equal @brick, @inner.material
    assert_nil @model.materials['Brick1']
    assert_equal 1, result[:replaced]
    assert_equal [:commit], @model.operations.last
  end

  def test_merge_back_faces
    @manager.merge(%w[White], 'Brick')
    assert_equal @brick, @face.back_material
    assert_nil @model.materials['White']
  end

  def test_merge_failure_rolls_back
    assert_raises(SuperMats::Materials::OperationError) { @manager.merge(%w[Missing], 'Brick') }
    assert_equal [:abort], @model.operations.last
    assert_raises(SuperMats::Materials::OperationError) { @manager.merge(%w[Brick], 'Brick') }
  end

  def test_purge_unused
    assert_equal 1, @manager.purge_unused
    assert_nil @model.materials['Unused']
  end

  def test_duplicate_copies_texture_and_size
    copy = @manager.duplicate('Brick')
    assert_equal 'Brick copy', copy.name
    assert_equal 40.0, copy.texture.width
  end

  def test_set_texture_size_keeps_aspect
    @manager.set_texture_size('Brick', 100)
    assert_equal [100.0, 50.0], [@brick.texture.width, @brick.texture.height]
    assert_raises(SuperMats::Materials::OperationError) { @manager.set_texture_size('White', 10) }
    assert_raises(SuperMats::Materials::OperationError) { @manager.set_texture_size('Brick', 0) }
  end

  def test_select_users_includes_groups_that_contain_it
    assert_equal 1, @manager.select_users('Brick1')
    assert_equal [@group], @model.selection.items
    assert_equal 2, @manager.select_users('White') # face back side + group
  end

  def test_unique_name
    assert_equal 'Brick 2', @manager.unique_name('Brick')
    assert_equal 'Stone', @manager.unique_name('Stone')
  end

  # ----- Texture I/O -----

  def with_image(name)
    Dir.mktmpdir do |dir|
      path = File.join(dir, name)
      File.write(path, 'x')
      yield path, dir
    end
  end

  def test_import_creates_named_material
    io = SuperMats::Materials::TextureIO.new(@model, @manager)
    with_image('Oak Floor.png') do |path|
      material = io.import(path, width: 20.0)
      assert_equal 'Oak Floor', material.name
      assert_equal [20.0, 10.0], [material.texture.width, material.texture.height]
    end
  end

  def test_replace_keeps_real_world_width
    io = SuperMats::Materials::TextureIO.new(@model, @manager)
    with_image('new.jpg') do |path|
      io.replace('Brick', path)
      assert_equal path, @brick.texture.filename
      assert_equal 40.0, @brick.texture.width
      assert_equal 20.0, @brick.texture.height # new image is 2:1
    end
  end

  def test_import_rejects_non_images_and_missing_files
    io = SuperMats::Materials::TextureIO.new(@model, @manager)
    with_image('notes.txt') do |path|
      assert_raises(SuperMats::Materials::OperationError) { io.import(path) }
    end
    assert_raises(SuperMats::Materials::OperationError) { io.import('C:/missing.png') }
  end

  def test_export_writes_unique_safe_files
    io = SuperMats::Materials::TextureIO.new(@model, @manager)
    Dir.mktmpdir do |dir|
      @brick.name = 'Brick: red/old'
      first = io.export('Brick: red/old', dir)
      second = io.export('Brick: red/old', dir)
      assert_equal 'Brick_ red_old.jpg', File.basename(first)
      assert_equal 'Brick_ red_old (2).jpg', File.basename(second)
      assert_raises(SuperMats::Materials::OperationError) { io.export('White', dir) }
    end
  end
end
