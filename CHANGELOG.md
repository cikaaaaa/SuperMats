# Changelog

## 0.1.0 – M0 project foundation (unreleased)

- Extension loader, boot sequence and Extensions › SuperMats menu.
- Core: settings (versioned JSON), rotating log file, platform paths, SketchUp version feature flags.
- Licensing interface (everything unlocked in the MVP).
- Python image engine skeleton with JSON-RPC (`ping`, `capabilities`, `shutdown`) and the AI provider interface.
- Engine bridge: starts the engine, talks to it over a private loopback connection (127.0.0.1 + one-time token), restarts it after a crash, never blocks SketchUp.
- Dialog UI scaffold built with Vite for HtmlDialog.
- Unit tests (Ruby + pytest), TestUp tests, packaging script and Windows CI.
