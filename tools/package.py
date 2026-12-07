"""Build the installable SuperMats .rbz (a zip of extension/).

Usage: python tools/package.py [--allow-missing-engine]
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"
DIST = ROOT / "dist"
SKIP_NAMES = {".DS_Store", "Thumbs.db", ".gitkeep"}


def version() -> str:
    text = (EXT / "supermats.rb").read_text(encoding="utf-8")
    match = re.search(r"VERSION\s*=\s*'([^']+)'", text)
    if not match:
        sys.exit("VERSION not found in extension/supermats.rb")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-missing-engine", action="store_true",
                        help="Package without the engine executable (development builds).")
    args = parser.parse_args()

    if not (EXT / "supermats" / "html" / "index.html").exists():
        sys.exit("UI not built. Run: cd ui-src && npm ci && npm run build")
    engine = EXT / "supermats" / "bin" / "supermats-engine" / "supermats-engine.exe"
    if not engine.exists() and not args.allow_missing_engine:
        sys.exit("Engine missing. Run: rake engine:build (or pass --allow-missing-engine)")

    DIST.mkdir(exist_ok=True)
    out = DIST / f"supermats-{version()}.rbz"
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(EXT.rglob("*")):
            if path.is_file() and path.name not in SKIP_NAMES:
                zf.write(path, path.relative_to(EXT).as_posix())
                count += 1
    print(f"Wrote {out.relative_to(ROOT)} ({count} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
