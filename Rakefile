# frozen_string_literal: true

require 'rake/testtask'
require 'fileutils'

PYTHON = ENV['PYTHON'] || (Gem.win_platform? ? 'python' : 'python3')

Rake::TestTask.new(:test) do |t|
  t.libs << 'tests/unit'
  t.test_files = FileList['tests/unit/test_*.rb']
  t.warning = false
end

namespace :engine do
  desc 'Run engine tests (pytest)'
  task :test do
    Dir.chdir('engine') { sh PYTHON, '-m', 'pytest', '-q' }
  end

  desc 'Build the engine executable with PyInstaller and copy it into the extension'
  task :build do
    Dir.chdir('engine') { sh PYTHON, '-m', 'PyInstaller', '--noconfirm', 'supermats-engine.spec' }
    target = File.join('extension', 'supermats', 'bin', 'supermats-engine')
    FileUtils.rm_rf(target)
    FileUtils.cp_r(File.join('engine', 'dist', 'supermats-engine'), target)
  end
end

namespace :ui do
  desc 'Build the dialog UI into extension/supermats/html'
  task :build do
    Dir.chdir('ui-src') do
      sh 'npm', 'ci' unless Dir.exist?('node_modules')
      sh 'npm', 'run', 'build'
    end
  end
end

desc 'Lint Ruby (RuboCop with the SketchUp rules) and Python (Ruff)'
task :lint do
  sh 'bundle', 'exec', 'rubocop', 'extension'
  Dir.chdir('engine') { sh PYTHON, '-m', 'ruff', 'check', '.' }
end

desc 'Build a development .rbz without the engine executable'
task package_dev: 'ui:build' do
  sh PYTHON, 'tools/package.py', '--allow-missing-engine'
end

desc 'Build the release .rbz (UI + engine)'
task package: ['ui:build', 'engine:build'] do
  sh PYTHON, 'tools/package.py'
end

task default: [:test, 'engine:test']
