# frozen_string_literal: true

require_relative 'test_helper'

# Loads the real loader and main.rb against a minimal fake SketchUp API to
# check the boot path (registration, settings, menus) without SketchUp.
module FakeSketchUp
  MENU_ITEMS = []
  REGISTERED = []

  class Menu
    def add_submenu(_name) = self
    def add_item(name, &) = MENU_ITEMS << name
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
  def self.version = '25.0.571'
  def self.register_extension(ext, _load) = FakeSketchUp::REGISTERED << ext
end

module UI
  def self.menu(_name) = FakeSketchUp::Menu.new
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
      refute_nil SuperMats::App.settings
      assert SuperMats::Core::VersionInfo.supports?(:pbr_materials)
      assert_includes File.read(SuperMats::App.logger.path), 'SuperMats 0.1.0 on SketchUp 2025'
    ensure
      ENV.delete('SUPERMATS_HOME')
    end
  end
end
