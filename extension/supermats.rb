# frozen_string_literal: true

# SuperMats - material management and texture enhancement for SketchUp.
#
# This root file only registers the extension. All code lives in the
# supermats/ folder and is loaded by SketchUp when the extension is enabled.

require 'sketchup'
require 'extensions'

module SuperMats
  PLUGIN_ID   = 'supermats'
  PLUGIN_NAME = 'SuperMats'
  VERSION     = '0.10.0'
  # Force UTF-8 so paths with non-ASCII characters (for example a Windows
  # user name) load correctly.
  FILE = __FILE__.dup.force_encoding('UTF-8').freeze
  PLUGIN_ROOT = File.join(File.dirname(FILE), 'supermats').freeze

  unless file_loaded?(__FILE__)
    extension = SketchupExtension.new(PLUGIN_NAME, File.join(PLUGIN_ROOT, 'main'))
    extension.description = 'Material management, texture upscaling, seamless ' \
                            'textures and PBR maps for SketchUp.'
    extension.version     = VERSION
    extension.creator     = 'SuperMats'
    extension.copyright   = "#{Time.now.year} SuperMats"
    Sketchup.register_extension(extension, true)
    file_loaded(__FILE__)
  end
end
