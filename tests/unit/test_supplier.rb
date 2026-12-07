# frozen_string_literal: true

require_relative 'test_helper'
require_relative 'fakes'
require File.join(PLUGIN_ROOT_DIR, 'materials', 'texture_io')
require File.join(PLUGIN_ROOT_DIR, 'ui', 'supplier_controller')
require File.join(PLUGIN_ROOT_DIR, 'engine', 'bridge')

class TestSupplierController < Minitest::Test
  class Engine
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
    def reply(result, error = nil) = @requests.last[:callback].call(result, error)
    def last = @requests.last
  end

  class Dialogs
    attr_accessor :file

    def open_file(_title, _filter) = file
  end

  def setup
    @dir = Dir.mktmpdir
    @engine = Engine.new
    @sent = []
    @dialogs = Dialogs.new
    @controller = SuperMats::UI::SupplierController.new(
      model_provider: -> {}, send_to_ui: ->(t, p) { @sent << [t, p] },
      logger: SuperMats::Core::Logger.new(@dir), engine: @engine,
      settings: SuperMats::Core::Settings.new(File.join(@dir, 's.json')), cache_dir: @dir, dialogs: @dialogs
    )
  end

  def teardown = FileUtils.remove_entry(@dir)
  def last(type) = @sent.reverse.find { |t, _| t == type }&.last

  def test_web_page_is_read_into_the_work_folder
    @controller.handle('supplier:web', { 'url' => ' https://maica.com.my/maiproduct/8 ' })
    assert_equal 'supplier.web', @engine.last[:method]
    assert_equal 'https://maica.com.my/maiproduct/8', @engine.last[:params][:url]
    assert_equal File.join(@dir, 'work'), @engine.last[:params][:out_dir]
    assert_equal({ state: 'running' }, last('supplier:job'))
    @engine.reply({ 'kind' => 'list', 'products' => [] })
    assert_equal({ 'kind' => 'list', 'products' => [] }, last('supplier:web'))
    assert_equal({ state: 'done' }, last('supplier:job'))
  end

  def test_empty_address_is_refused
    @controller.handle('supplier:web', { 'url' => '  ' })
    assert_empty @engine.requests
    assert_equal 'error', last('supplier:job')[:state]
  end

  def test_one_request_at_a_time_and_cancel
    @controller.handle('supplier:web', { 'url' => 'https://a.my/x' })
    @controller.handle('supplier:web', { 'url' => 'https://a.my/y' })
    assert_equal 1, @engine.requests.size
    assert_match(/Still working/, last('supplier:job')[:message])
    @controller.handle('supplier:cancel', {})
    assert_equal [1], @engine.cancelled
    @engine.reply(nil, 'Cancelled')
    assert_equal({ state: 'error', message: 'Cancelled' }, last('supplier:job'))
    @controller.handle('supplier:web', { 'url' => 'https://a.my/y' })
    assert_equal 2, @engine.requests.size
  end

  def test_pdf_pick_then_scan_a_page
    @dialogs.file = 'C:/cat/vera.pdf'
    @controller.handle('supplier:pick_pdf', {})
    assert_equal 'supplier.pdf', @engine.last[:method]
    @engine.reply({ 'pages' => 51, 'thumbs' => [] })
    assert_equal 'C:/cat/vera.pdf', last('supplier:pdf')['src']
    @controller.handle('supplier:scan', { 'src' => 'C:/cat/vera.pdf', 'page' => 20 })
    assert_equal 20, @engine.last[:params][:page]
    @engine.reply({ 'swatches' => [] })
    assert_equal 20, last('supplier:scan')['page']
  end

  def test_cancelled_file_dialog_does_nothing
    @controller.handle('supplier:pick_pdf', {})
    @controller.handle('supplier:pick_image', {})
    assert_empty @engine.requests
  end

  def test_extract_passes_box_and_enlarge_and_echoes_request_id
    @controller.handle('supplier:extract', { 'page_src' => 'C:/w/page.png', 'box' => [1, 2, 30, 40],
                                             'enlarge' => 'ai', 'req' => 7 })
    params = @engine.last[:params]
    assert_equal [1, 2, 30, 40], params[:box]
    assert_equal 'ai', params[:enlarge]
    refute params.key?(:corners)
    @engine.reply({ 'path' => 'C:/w/swatch.png' })
    assert_equal 7, last('supplier:extracted')['req']
  end

  def test_unknown_enlarge_falls_back_to_none
    @controller.handle('supplier:extract', { 'page_src' => 'p.png', 'box' => [0, 0, 9, 9], 'enlarge' => 'huge' })
    assert_equal 'none', @engine.last[:params][:enlarge]
  end

  def test_many_products_need_at_least_one_link
    @controller.handle('supplier:web_many', { 'links' => [] })
    assert_empty @engine.requests
    @controller.handle('supplier:web_many', { 'links' => %w[https://a.my/1 https://a.my/2] })
    assert_equal %w[https://a.my/1 https://a.my/2], @engine.last[:params][:links]
  end

  def test_progress_is_forwarded
    @controller.handle('supplier:web', { 'url' => 'https://a.my/x' })
    @engine.last[:progress].call(0.5, 'downloading pictures')
    assert_equal({ fraction: 0.5, message: 'downloading pictures' }, last('supplier:progress'))
  end
end
