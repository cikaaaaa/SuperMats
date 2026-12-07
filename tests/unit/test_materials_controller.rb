# frozen_string_literal: true

require_relative 'test_helper'
require_relative 'fakes'
%w[scanner manager texture_io].each { |f| require File.join(PLUGIN_ROOT_DIR, 'materials', f) }
require File.join(PLUGIN_ROOT_DIR, 'ui', 'materials_controller')

class TestMaterialsController < Minitest::Test
  class FakeDialogs
    attr_accessor :file, :folder

    def open_file(_title, _filter) = file
    def choose_folder(_title) = folder
  end

  def setup
    @dir = Dir.mktmpdir
    @brick = Fakes::Material.new('Brick', texture: Fakes::Texture.new('brick.jpg', 512, 512, 20.0))
    @model = Fakes::Model.new(materials: [@brick, Fakes::Material.new('Glass')],
                              entities: [Fakes::Face.new(@brick)])
    @sent = []
    @dialogs = FakeDialogs.new
    @controller = SuperMats::UI::MaterialsController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), dialogs: @dialogs
    )
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_list
    @controller.handle('materials:list', {})
    items = last('materials:data')[:items]
    assert_equal %w[Brick Glass], items.map { |i| i[:name] }
  end

  def test_rename_sends_done_and_fresh_list
    @controller.handle('materials:rename', { 'name' => 'Brick', 'new_name' => 'Clay' })
    assert_match(/Renamed to Clay/, last('materials:done')[:message])
    assert_includes last('materials:data')[:items].map { |i| i[:name] }, 'Clay'
  end

  def test_errors_become_app_error
    @controller.handle('materials:rename', { 'name' => 'Brick', 'new_name' => 'Glass' })
    assert_match(/already exists/, last('app:error')[:message])
    @controller.handle('materials:hack', {})
    assert_match(/Unknown request/, last('app:error')[:message])
  end

  def test_import_cancelled_does_nothing
    @dialogs.file = nil
    @controller.handle('materials:import', {})
    assert_nil last('materials:done')
  end

  def test_import_from_dialog
    path = File.join(@dir, 'Tiles.png')
    File.write(path, 'x')
    @dialogs.file = path
    @controller.handle('materials:import', {})
    assert_match(/Imported Tiles/, last('materials:done')[:message])
  end

  def test_set_size_parses_numbers_and_rejects_text
    @controller.handle('materials:set_size', { 'name' => 'Brick', 'width' => '30' })
    assert_equal 30.0, @brick.texture.width
    @controller.handle('materials:set_size', { 'name' => 'Brick', 'width' => 'wide' })
    assert_match(/not a valid length/, last('app:error')[:message])
  end

  def test_export_to_folder
    @dialogs.folder = @dir
    @controller.handle('materials:export', { 'names' => %w[Brick Glass] })
    assert_match(/Exported 1 of 2/, last('materials:done')[:message])
  end

  def test_selection_sends_materials_of_selected_entities
    wood = Fakes::Material.new('Wood')
    glass = @model.materials['Glass']
    inner = Fakes::Definition.new([Fakes::Face.new(wood), Fakes::Face.new(glass, wood)])
    @model.selection.add(Fakes::Face.new(@brick))
    @model.selection.add(Fakes::Instance.new(inner))
    @model.selection.add(Fakes::Instance.new(inner)) # same definition twice
    @controller.do_selection
    assert_equal({ names: %w[Brick Wood Glass], source: 'selection' }, last('materials:picked'))
  end

  def test_picked_current_material
    @controller.do_selection(@brick)
    assert_equal({ names: ['Brick'], source: 'current' }, last('materials:picked'))
  end
end
