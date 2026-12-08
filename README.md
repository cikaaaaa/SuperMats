# SuperMats

Professional material management and texture enhancement for SketchUp 2024–2027.

Status: **M6 (part 2) – Tile and plank grout**, after M6 part 1 Import from supplier (web pages, PDF catalogues, screenshots). See [docs/plan.md](docs/plan.md) for the full plan and milestones.

## Layout

| Folder | What it holds |
| --- | --- |
| `extension/` | Everything that ships in the `.rbz`: `supermats.rb` loader and the `supermats/` Ruby code |
| `ui-src/` | Dialog UI source (HTML, CSS, JS), built with Vite into `extension/supermats/html` |
| `engine/` | Python image engine, run by the extension as a child process (JSON-RPC over stdin/stdout) |
| `tests/unit` | Ruby tests that run without SketchUp (`rake test`) |
| `tests/testup` | Ruby tests that run inside SketchUp with TestUp 2 |
| `tools/` | Packaging scripts |

## Requirements (development, Windows)

- SketchUp 2024 or newer
- Ruby 3.2+ (`rake`, `minitest`, optional `rubocop` + `rubocop-sketchup`)
- Python 3.12 (`pip install -r engine/requirements-dev.txt`)
- Node.js 20+

## Common tasks

```
rake test           # Ruby unit tests
rake engine:test    # engine tests (pytest)
rake ui:build       # build the dialog UI
rake engine:build   # build supermats-engine.exe with PyInstaller
rake package_dev    # .rbz without the engine exe (for quick tests)
rake package        # full release .rbz in dist/
rake lint           # RuboCop (SketchUp rules) + Ruff
```

## Running in SketchUp during development

Instead of reinstalling the `.rbz` after every change, point SketchUp at the source folder.
Create `%APPDATA%\SketchUp\SketchUp 2025\SketchUp\Plugins\supermats_dev.rb` (adjust the year) with:

```ruby
$LOAD_PATH << 'C:/PLUGINS/SuperMats/extension'
ENV['SUPERMATS_ENGINE_CMD'] ||= 'python -m supermats_engine'
ENV['PYTHONPATH'] = 'C:/PLUGINS/SuperMats/engine'
require 'supermats'
```

Then restart SketchUp and use **Extensions › SuperMats › Check Image Engine**.

## Data locations

Settings, logs, cache and library live in `%APPDATA%\SuperMats` (override with `SUPERMATS_HOME`).
