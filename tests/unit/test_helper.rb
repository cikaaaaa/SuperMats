# frozen_string_literal: true

# Unit tests that run with plain Ruby, outside SketchUp.
# Code that needs the live SketchUp API is tested with TestUp in tests/testup.

require 'minitest/autorun'
require 'tmpdir'

ROOT = File.expand_path('../..', __dir__)
PLUGIN_ROOT_DIR = File.join(ROOT, 'extension', 'supermats')

module SuperMats
  PLUGIN_ROOT = PLUGIN_ROOT_DIR unless const_defined?(:PLUGIN_ROOT)
  VERSION = File.read(File.join(PLUGIN_ROOT_DIR, '..', 'supermats.rb'))[/VERSION\s*=\s*'([^']+)'/, 1] unless const_defined?(:VERSION)
end

%w[core/platform core/logger core/settings core/version_info
   licensing/licensing engine/bridge].each do |f|
  require File.join(PLUGIN_ROOT_DIR, f)
end

ENGINE_DIR = File.join(ROOT, 'engine')

def python_cmd
  ENV['PYTHON'] || (SuperMats::Core::Platform.windows? ? 'python' : 'python3')
end
