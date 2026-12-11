# frozen_string_literal: true

require_relative 'test_helper'
require_relative 'fakes'
%w[scanner manager texture_io processing library_io thumbnails pbr_maps].each do |f|
  require File.join(PLUGIN_ROOT_DIR, 'materials', f)
end
%w[lengths material_jobs pbr_actions processing_controller library_controller].each { |f| require File.join(PLUGIN_ROOT_DIR, 'ui', f) }

# Engine double: records requests; the test answers them with #reply.
class RecordingEngine
  attr_reader :requests, :cancelled

  def initialize
    @requests = []
    @cancelled = []
  end

  def request(method, params = {}, timeout: nil, on_progress: nil, &block)
    @requests << { method: method, params: params, timeout: timeout, callback: block, progress: on_progress }
    @requests.size
  end

  def cancel(id) = @cancelled << id

  def reply(index, result, error = nil) = @requests[index][:callback].call(result, error)
  def last = @requests.last
end

class TestProcessing < Minitest::Test
  def setup
    @dir = Dir.mktmpdir
    @brick = Fakes::Material.new('Brick', texture: Fakes::Texture.new('brick.jpg', 512, 512, 20.0))
    @model = Fakes::Model.new(materials: [@brick, Fakes::Material.new('Glass')])
    @manager = SuperMats::Materials::Manager.new(@model)
    @processing = SuperMats::Materials::Processing.new(@model, @manager, cache_dir: @dir)
    @new_image = File.join(@dir, 'new.png')
    File.write(@new_image, 'x')
  end

  def teardown = FileUtils.remove_entry(@dir)

  def test_export_source_writes_into_work_folder
    path = @processing.export_source('Brick')
    assert File.file?(path)
    assert_equal File.join(@dir, 'work'), File.dirname(path)
    assert_equal '.jpg', File.extname(path)
  end

  def test_export_source_needs_texture
    assert_raises(SuperMats::Materials::OperationError) { @processing.export_source('Glass') }
  end

  def test_apply_keeps_width_and_saves_original_once
    @processing.apply('Brick', @new_image)
    assert_equal @new_image, @brick.texture.filename
    assert_in_delta 20.0, @brick.texture.width
    assert_in_delta 10.0, @brick.texture.height # 1024x512 image
    original = @processing.original_file(@brick)
    assert File.file?(original)
    @processing.apply('Brick', @new_image)
    assert_equal original, @processing.original_file(@brick), 'first original is kept'
    assert_equal [[:start, 'SuperMats: Process Texture'], [:commit]] * 2, @model.operations
  end

  def test_apply_scales_real_size_by_world_scale
    @processing.apply('Brick', @new_image, world_scale: 0.85)
    assert_in_delta 17.0, @brick.texture.width
  end

  def test_apply_without_keeping_originals
    processing = SuperMats::Materials::Processing.new(@model, @manager, cache_dir: @dir, keep_originals: false)
    processing.apply('Brick', @new_image)
    assert_nil processing.original_file(@brick)
  end

  def test_revert_restores_original_size_and_clears_record
    @processing.apply('Brick', @new_image)
    original = @processing.original_file(@brick)
    File.rename(original, original.sub(/\.jpg\z/, '.png')) # fake texture= only reads .png/.jpg
    @brick.set_attribute('SuperMats', 'original_file', original.sub(/\.jpg\z/, '.png'))
    @processing.revert('Brick')
    assert_match(/originals/, @brick.texture.filename)
    assert_in_delta 20.0, @brick.texture.height
    assert_nil @processing.original_file(@brick)
  end

  def test_revert_without_original
    error = assert_raises(SuperMats::Materials::OperationError) { @processing.revert('Brick') }
    assert_match(/No original/, error.message)
  end

  def test_create_variations
    made = @processing.create_variations('Brick', [@new_image, @new_image])
    assert_equal ['Brick var 1', 'Brick var 2'], made.map(&:name)
    assert_in_delta 20.0, made.first.texture.width
    assert_equal 4, @model.materials.length
  end
end

class TestProcessingController < Minitest::Test
  def setup
    @dir = Dir.mktmpdir
    @brick = Fakes::Material.new('Brick', texture: Fakes::Texture.new('brick.jpg', 512, 512, 20.0))
    @model = Fakes::Model.new(materials: [@brick])
    @engine = RecordingEngine.new
    @sent = []
    @changes = 0
    @settings = SuperMats::Core::Settings.new(File.join(@dir, 'settings.json'))
    @controller = SuperMats::UI::ProcessingController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine, settings: @settings,
      cache_dir: @dir, on_change: -> { @changes += 1 }
    )
    @out = File.join(@dir, 'out.png')
    File.write(@out, 'x')
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_preview_sends_result_and_reuses_export
    steps = [{ 'op' => 'adjust', 'brightness' => 10 }]
    @controller.handle('process:preview', { 'name' => 'Brick', 'steps' => steps, 'req' => 3 })
    assert_equal 'image.preview', @engine.last[:method]
    assert_equal steps, @engine.last[:params][:steps]
    @engine.reply(0, { 'before' => 'data:a', 'after' => 'data:b', 'result_size' => [512, 512] })
    assert_equal 3, last('process:preview')[:req]
    assert_equal 'data:b', last('process:preview')[:after]
    @controller.handle('process:preview', { 'name' => 'Brick', 'steps' => steps, 'req' => 4 })
    assert_equal @engine.requests[0][:params][:src], @engine.requests[1][:params][:src]
  end

  def test_apply_runs_job_and_updates_material
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'seamless' }] })
    assert_equal 'running', last('process:job')[:state]
    assert_equal 8192, @engine.last[:params][:max_px]
    @engine.reply(0, { 'path' => @out, 'width' => 1024, 'height' => 512 })
    assert_equal 'done', last('process:job')[:state]
    assert_equal @out, @brick.texture.filename
    assert_equal 1, @changes
  end

  def test_upscale_gets_quality_from_setting_and_device
    @settings.set('ai.device', 'cpu')
    steps = [{ 'op' => 'upscale', 'factor' => 2 }, { 'op' => 'seamless' }]
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => steps })
    sent = @engine.last[:params][:steps]
    assert_equal({ 'op' => 'upscale', 'factor' => 2, 'quality' => 'auto', 'device' => 'cpu' }, sent[0])
    assert_equal({ 'op' => 'seamless' }, sent[1])
  end

  def test_upscale_quality_chosen_in_panel_wins
    @settings.set('processing.quality', 'local')
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'upscale', 'quality' => 'basic' }] })
    assert_equal 'basic', @engine.last[:params][:steps][0]['quality']
  end

  def test_basic_setting_maps_to_basic_upscale
    @settings.set('processing.quality', 'basic')
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'upscale' }] })
    assert_equal 'basic', @engine.last[:params][:steps][0]['quality']
  end

  def test_done_message_mentions_local_ai_and_notes
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'upscale' }] })
    @engine.reply(0, { 'path' => @out, 'width' => 2048, 'height' => 2048, 'ai' => 'gpu', 'notes' => [] })
    assert_match(/2048×2048 px with Local AI \(graphics card\)/, last('process:job')[:message])
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'upscale' }] })
    @engine.reply(1, { 'path' => @out, 'width' => 1024, 'height' => 1024,
                       'notes' => ['AI model file missing. Used Basic upscale instead.'] })
    assert_match(/1024 px\. AI model file missing\. Used Basic upscale instead\./, last('process:job')[:message])
  end

  def test_ai_compare_sends_both_images
    @controller.handle('process:ai_compare', { 'name' => 'Brick' })
    assert_equal 'ai.compare', @engine.last[:method]
    assert_equal 'auto', @engine.last[:params][:device]
    @engine.reply(0, { 'basic' => 'data:a', 'ai' => 'data:b', 'device' => 'gpu' })
    reply = last('process:ai_compare')
    assert_equal ['Brick', 'data:b', 'gpu'], [reply[:name], reply[:ai], reply[:device]]
  end

  def test_apply_passes_world_scale_from_engine
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [{ 'op' => 'norepeat', 'factor' => 2 }] })
    @engine.reply(0, { 'path' => @out, 'width' => 1024, 'height' => 1024, 'world_scale' => [2.0, 2.0] })
    assert_in_delta 2 * 20.0, @brick.texture.width
    assert_match(/real size ×2\.00/, last('process:job')[:message])
  end

  def test_apply_twice_is_refused_while_busy
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [] })
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [] })
    assert_match(/already being processed/, last('app:error')[:message])
  end

  def test_engine_error_ends_job
    @controller.handle('process:apply', { 'name' => 'Brick', 'steps' => [] })
    @engine.reply(0, nil, 'Choose at least one change')
    assert_equal({ name: 'Brick', state: 'error', message: 'Choose at least one change' }, last('process:job'))
    assert_empty @model.operations
  end

  def test_variations_wait_for_all_results
    @controller.handle('process:variations', { 'name' => 'Brick', 'count' => 3, 'strength' => 40 })
    assert_equal 3, @engine.requests.size
    seeds = @engine.requests.map { |r| r[:params][:steps].last['seed'] }
    assert_equal 3, seeds.uniq.size
    2.times { |i| @engine.reply(i, { 'path' => @out }) }
    assert_equal 1, @model.materials.length
    @engine.reply(2, { 'path' => @out })
    assert_equal 4, @model.materials.length
    assert_match(/Created 3 variation/, last('process:job')[:message])
  end

  def test_revert_message
    @controller.handle('process:revert', { 'name' => 'Brick' })
    assert_match(/No original/, last('app:error')[:message])
  end
end

class TestLibraryController < Minitest::Test
  class FakeDialogs
    attr_accessor :folder

    def choose_folder(_title) = folder
  end

  def setup
    @dir = Dir.mktmpdir
    @brick = Fakes::Material.new('Brick', texture: Fakes::Texture.new('brick.jpg', 512, 512, 20.0))
    @model = Fakes::Model.new(materials: [@brick])
    @engine = RecordingEngine.new
    @sent = []
    @painted = 0
    @dialogs = FakeDialogs.new
    @controller = SuperMats::UI::LibraryController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine,
      library_dir: File.join(@dir, 'library'), work_dir: File.join(@dir, 'work'),
      dialogs: @dialogs, paint_tool: -> { @painted += 1 }
    )
    @image = File.join(@dir, 'oak.png')
    File.write(@image, 'x')
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_list_converts_paths_to_urls
    @controller.handle('library:list', { 'query' => 'oak' })
    assert_equal 'oak', @engine.last[:params]['query']
    assert_equal File.join(@dir, 'library'), @engine.last[:params][:root]
    @engine.reply(0, { 'items' => [{ 'id' => 'a', 'name' => 'Oak', 'thumb' => '/x y/t.jpg', 'texture' => '/t',
                                     'maps' => { 'normal' => '/n' } }], 'categories' => [], 'total' => 1 })
    item = last('library:data')[:items].first
    assert_equal 'file:///x%20y/t.jpg', item['thumb']
    assert item['pbr']
    refute item.key?('texture')
  end

  def test_save_exports_texture_and_cleans_up
    @controller.handle('library:save', { 'names' => ['Brick'], 'category' => 'Masonry', 'tags' => 'red' })
    item = @engine.last[:params][:item]
    assert_equal 'Masonry', item[:category]
    assert File.file?(item[:texture])
    assert_in_delta 508.0, item[:width_mm]
    refute item.key?(:work_dir)
    @engine.reply(0, { 'name' => 'Brick' })
    refute File.exist?(File.dirname(item[:texture]))
    assert_match(/Saved 1 material/, last('library:done')[:message])
    assert_equal 'library.list', @engine.last[:method]
  end

  def test_apply_creates_material_once_and_selects_paint_tool
    item = { 'id' => 'abc', 'name' => 'Oak', 'color' => '#aa8844', 'alpha' => 1.0, 'texture' => @image,
             'width_mm' => 1016.0, 'height_mm' => nil, 'maps' => {}, 'pbr' => {} }
    2.times do |i|
      @controller.handle('library:apply', { 'id' => 'abc' })
      @engine.reply(i, item)
    end
    oak = @model.materials['Oak']
    assert_in_delta 40.0, oak.texture.width
    assert_in_delta 20.0, oak.texture.height
    assert_equal 2, @model.materials.length, 'second apply reuses the material'
    assert_same oak, @model.materials.current
    assert_equal 2, @painted
  end

  def test_apply_paint_needs_selection
    @controller.handle('library:apply', { 'id' => 'abc', 'paint' => true })
    @engine.reply(0, { 'id' => 'abc', 'name' => 'Oak' })
    assert_match(/Select faces/, last('app:error')[:message])
    face = Fakes::Face.new
    @model.selection.add(face)
    @controller.handle('library:apply', { 'id' => 'abc', 'paint' => true })
    @engine.reply(1, { 'id' => 'abc', 'name' => 'Oak' })
    assert_equal 'Oak', face.material.name
  end

  def test_update_only_passes_editable_fields
    @controller.handle('library:update', { 'id' => 'a', 'changes' => { 'name' => 'B', 'id' => 'evil' } })
    assert_equal({ 'name' => 'B' }, @engine.last[:params][:changes])
  end

  def test_import_folder
    @dialogs.folder = @dir
    @controller.handle('library:import_folder', { 'width' => '2000', 'category' => 'Wood' })
    params = @engine.last[:params]
    assert_in_delta 2000 * 25.4, params[:width_mm] # plain number = inches outside SketchUp
    @engine.reply(0, { 'added' => 3, 'skipped' => 1, 'failed' => [] })
    assert_equal 'Imported 3 material(s), 1 already in the library', last('library:done')[:message]
  end

  def test_import_folder_cancelled
    @controller.handle('library:import_folder', {})
    assert_empty @engine.requests
  end
end

class TestLengthsAndUrls < Minitest::Test
  def test_tidy_length
    tidy = SuperMats::Materials::Scanner.method(:tidy_length)
    assert_equal '1000 mm', tidy.call('1000.0000 mm')
    assert_equal '12.5 mm', tidy.call('12.5000 mm')
    assert_equal '1000 mm', tidy.call('1000 mm')
    assert_equal '~ 3,25 m', tidy.call('~ 3,2500 m')
  end

  def test_parse_rejects_zero_and_text
    assert_raises(ArgumentError) { SuperMats::UI::Lengths.parse('0') }
    assert_raises(ArgumentError) { SuperMats::UI::Lengths.parse('abc') }
    assert_raises(ArgumentError) { SuperMats::UI::Lengths.parse('') }
  end

  def test_file_url
    url = SuperMats::Materials::Thumbnails.file_url('C:\\Users\\Jo Ann\\#1.png')
    assert_equal 'file:///C:/Users/Jo%20Ann/%231.png', url
  end
end

class TestM4Processing < Minitest::Test
  # Material with the SketchUp 2025 PBR API.
  class PbrMaterial < Fakes::Material
    attr_accessor :roughness_texture, :ao_texture, :metallic_texture, :roughness_factor, :metallic_factor,
                  :normal_enabled, :roughness_enabled, :ao_enabled, :metalness_enabled
  end

  def setup
    @dir = Dir.mktmpdir
    @wood = PbrMaterial.new('Wood', texture: Fakes::Texture.new('wood.jpg', 512, 512, 20.0))
    @faces = Array.new(6) { Fakes::Face.new(@wood) }
    @other = Fakes::Face.new(Fakes::Material.new('Glass'))
    @model = Fakes::Model.new(materials: [@wood], entities: @faces + [@other])
    @engine = RecordingEngine.new
    @sent = []
    settings = SuperMats::Core::Settings.new(File.join(@dir, 's.json'))
    @controller = SuperMats::UI::ProcessingController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine, settings: settings, cache_dir: @dir
    )
    @out = File.join(@dir, 'out.png')
    File.write(@out, 'x')
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_scatter_needs_selected_faces
    @controller.handle('process:scatter', { 'name' => 'Wood', 'count' => 2 })
    assert_match(/Select faces painted with Wood/, last('app:error')[:message])
  end

  def test_scatter_paints_selected_faces_in_one_step
    (@faces + [@other]).each { |f| @model.selection.add(f) }
    @controller.handle('process:scatter', { 'name' => 'Wood', 'count' => 2 })
    2.times { |i| @engine.reply(i, { 'path' => @out }) }
    assert_equal 'done', last('process:job')[:state]
    names = @faces.map { |f| f.material.name }.uniq
    assert(names.all? { |n| ['Wood', 'Wood var 1', 'Wood var 2'].include?(n) })
    assert_equal 'Glass', @other.material.name
    assert_equal [[:start, 'SuperMats: Randomize Across Faces'], [:commit]], @model.operations
  end

  def test_progress_and_cancel
    @controller.handle('process:apply', { 'name' => 'Wood', 'steps' => [{ 'op' => 'seamless' }] })
    @engine.last[:progress].call(0.5, 'seamless')
    assert_equal({ name: 'Wood', fraction: 0.5, message: 'seamless' }, last('process:progress'))
    @controller.handle('process:cancel', { 'name' => 'Wood' })
    assert_equal [1], @engine.cancelled
    assert_equal 'cancelled', last('process:job')[:state]
    @engine.reply(0, nil, 'Cancelled')
    assert_equal 'cancelled', last('process:job')[:state], 'late error after cancel is ignored'
  end

  def test_pbr_apply_sets_maps_and_factors
    SuperMats::Core::VersionInfo.override_major(25)
    @controller.handle('process:pbr_apply', { 'name' => 'Wood', 'maps' => %w[normal roughness ao height],
                                              'metallic' => 0 })
    assert_equal 'pbr.generate', @engine.last[:method]
    maps = { 'normal' => @out, 'roughness' => @out, 'ao' => @out, 'height' => @out }
    @engine.reply(0, { 'maps' => maps })
    assert_equal @out, @wood.normal_texture
    assert_equal @out, @wood.ao_texture
    assert @wood.normal_enabled
    assert_in_delta 1.0, @wood.roughness_factor
    assert_in_delta 0.0, @wood.metallic_factor
    assert_match(/PBR maps added/, last('process:job')[:message])
  ensure
    SuperMats::Core::VersionInfo.override_major(nil)
  end

  def test_pbr_export_uses_preset_names
    @wood.normal_texture = Fakes::Texture.new('n.png', 8, 8)
    pbr = SuperMats::Materials::PbrMaps.new(@model, SuperMats::Materials::Manager.new(@model))
    paths = pbr.export('Wood', File.join(@dir, 'set'), preset: 'vray')
    assert_equal %w[Wood_Diffuse.jpg Wood_Normal.png], paths.map { |p| File.basename(p) }.sort
  end
end

class TestPbrExportMap < Minitest::Test
  class SaveDialogs
    attr_accessor :path
    attr_reader :asked

    def save_file(title, file_name)
      @asked = [title, file_name]
      path
    end
  end

  def setup
    @dir = Dir.mktmpdir
    @wood = Fakes::Material.new('Wood', texture: Fakes::Texture.new('wood.jpg', 64, 32, 20.0))
    @model = Fakes::Model.new(materials: [@wood])
    @engine = RecordingEngine.new
    @sent = []
    @dialogs = SaveDialogs.new
    @controller = SuperMats::UI::ProcessingController.new(
      model_provider: -> { @model }, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine,
      settings: SuperMats::Core::Settings.new(File.join(@dir, 's.json')), cache_dir: @dir, dialogs: @dialogs
    )
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def export(kind, extra = {})
    @controller.handle('process:pbr_export_map', { 'name' => 'Wood', 'kind' => kind, 'preset' => 'vray' }.merge(extra))
  end

  def test_cancelled_dialog_does_nothing
    export('normal')
    assert_equal ['Export the normal map of Wood', 'Wood_Normal.png'], @dialogs.asked
    assert_empty @engine.requests
    assert_empty @sent
  end

  def test_generated_map_uses_panel_settings_and_keeps_sheet_open
    @dialogs.path = File.join(@dir, 'out', 'oak height.jpg')
    export('height', 'params' => { 'normal_strength' => 5 })
    assert_equal 'Wood_Displacement.png', @dialogs.asked.last
    req = @engine.last
    assert_equal 'pbr.generate', req[:method]
    assert_equal ['height'], req[:params][:maps]
    assert_equal({ 'normal_strength' => 5 }, req[:params][:params])
    made = File.join(@dir, 'made.png')
    File.write(made, 'png')
    @engine.reply(0, { 'maps' => { 'height' => made } })
    saved = File.join(@dir, 'out', 'oak height.png')
    assert_equal 'png', File.read(saved)
    refute File.exist?(made)
    assert_equal({ name: 'Wood', state: 'exported', message: 'Exported oak height.png' }, last('process:job'))
  end

  def test_engine_error_fails_the_job
    @dialogs.path = File.join(@dir, 'n.png')
    export('normal')
    @engine.reply(0, nil, 'Out of memory')
    assert_equal 'error', last('process:job')[:state]
  end

  def test_colour_is_the_texture
    @dialogs.path = File.join(@dir, 'c')
    export('color')
    assert_equal 'Wood_Diffuse.jpg', @dialogs.asked.last
    assert File.exist?(File.join(@dir, 'c.jpg'))
    assert_match(/Exported c.jpg/, last('materials:done')[:message])
  end

  def test_metallic_is_a_flat_png_the_texture_size
    @dialogs.path = File.join(@dir, 'm.png')
    export('metallic', 'metallic' => 1.0)
    data = File.binread(File.join(@dir, 'm.png'))
    assert data.start_with?("\x89PNG\r\n\x1A\n".b)
    assert_equal [64, 32], data[16, 8].unpack('NN')
    pixels = Zlib::Inflate.inflate(data[data.index('IDAT') + 4..])
    assert_equal ("\0".b + ("\xFF".b * 64)) * 32, pixels
  end

  def test_unknown_map_is_refused
    export('emission')
    assert_match(/Unknown map/, last('app:error')[:message])
  end
end
