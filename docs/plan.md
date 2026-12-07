# SuperMats development plan (summary)

Full plan: SuperMats – Technical Development Plan (Claude doc, approved 2026-12-07).

## Architecture

1. **Inside SketchUp** – Ruby extension core + HtmlDialog UI (JSON messages).
2. **Python engine** – separate process, works offline, connected over 127.0.0.1 with a one-time token: image ops, provider registry, SQLite library, cache.
3. **Cloud AI (optional)** – fal.ai first, Replicate as backup, SuperMats relay later. Every AI job has an offline fallback.

## Milestones

| # | Milestone | Exit criteria |
| --- | --- | --- |
| M0 | Project foundation | Empty extension installs from `.rbz` and loads in SketchUp 2024–2027 |
| M1 | Core and UI shell | Dialog opens; engine starts, answers a ping, restarts after a crash |
| M2 | Material detection and management | Every change is one undo step; tests pass on fixture models |
| M3 | Basic processing and library (MVP) | MVP tested on real projects with no open critical bugs |
| — | MVP gate | Owner approves before M4 |
| M4 | Offline feature modules | 8K jobs finish without freezing SketchUp; PBR applied on 2025+ |
| M5 | Cloud AI | Switching provider is a setting; every AI job has an offline fallback |
| M6 | Supplier extraction and commercial release | Platform chosen; signed, documented release candidate |

## Compatibility notes

- SketchUp 2024–2026 use Ruby 3.2; SketchUp 2027 uses Ruby 3.4. Pure Ruby only.
- PBR material maps exist in the Ruby API from SketchUp 2025 (`Core::VersionInfo.supports?(:pbr_materials)`).
