# frozen_string_literal: true

require_relative 'test_helper'

# Loads the real loader and main.rb against a minimal fake SketchUp API to
# check the boot path (registration, settings, menus) without SketchUp.
module FakeSketchUp
  MENU_ITEMS = []
  REGISTERED = []

  class Menu
    def add_submenu(_name) = self
    def add_item(item, &) = MENU_ITEMS << (item.respond_to?(:menu_text) ? item.menu_text : item)
    def add_separator; end
  end
end

LOADED_FILES = []
def file_loaded?(file) = LOADED_FILES.include?(file)
def file_loaded(file) = LOADED_FILES << file

class SketchupExtension
  attr_accessor :description, :version, :creator, :copyright
  attr_reader :name, :path

  def initialize(name, path)
    @name = name
    @path = path
  end
end

module Sketchup
  class MaterialsObserver; end
  class SelectionObserver; end
  class AppObserver; end

  class FakeObservable
    attr_reader :observers

    def initialize = @observers = []
    def add_observer(obs) = @observers << obs
    def remove_observer(obs) = @observers.delete(obs)
  end

  FakeModel = Struct.new(:materials)
  OBSERVERS = []

  def self.version = '25.0.571'
  def self.register_extension(ext, _load) = FakeSketchUp::REGISTERED << ext
  def self.add_observer(obs) = OBSERVERS << obs
  def self.active_model = (@active_model ||= FakeModel.new(FakeObservable.new))
end

MF_CHECKED = 8
MF_UNCHECKED = 0

module UI
  def self.menu(_name) = FakeSketchUp::Menu.new

  class Command
    attr_accessor :small_icon, :large_icon, :tooltip, :status_bar_text
    attr_reader :menu_text

    def initialize(text, &block)
      @menu_text = text
      @block = block
    end

    def set_validation_proc(&) = nil
  end

  class Toolbar
    ITEMS = []
    def initialize(_name); end
    def add_item(cmd) = ITEMS << cmd
    def restore; end
  end
end

class TestBoot < Minitest::Test
  def test_loader_registers_and_main_boots
    Dir.mktmpdir do |dir|
      ENV['SUPERMATS_HOME'] = dir
      $LOAD_PATH.unshift(File.join(__dir__, 'stubs'))
      SuperMats::Core::VersionInfo.override_major(nil)
      load File.join(ROOT, 'extension', 'supermats.rb')
      ext = FakeSketchUp::REGISTERED.last
      assert_equal 'SuperMats', ext.name
      require "#{ext.path}.rb"
      assert_includes FakeSketchUp::MENU_ITEMS, 'Check Image Engine'
      assert_includes FakeSketchUp::MENU_ITEMS, 'SuperMats Panel'
      assert_equal 'SuperMats Panel', UI::Toolbar::ITEMS.last.menu_text
      assert File.exist?(UI::Toolbar::ITEMS.last.small_icon)
      assert_equal 1, Sketchup.active_model.materials.observers.size
      assert_kind_of Sketchup::AppObserver, Sketchup::OBSERVERS.last
      refute_nil SuperMats::App.settings
      assert SuperMats::Core::VersionInfo.supports?(:pbr_materials)
      assert_includes File.read(SuperMats::App.logger.path), 'SuperMats 0.10.3 on SketchUp 2025'
    ensure
      ENV.delete('SUPERMATS_HOME')
    end
  end
end
