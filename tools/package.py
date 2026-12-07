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
# Left over from the old one-file engine build; never ship it.
SKIP_PATHS = {"supermats/bin/supermats-engine.exe"}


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
    engine = EXT / "supermats" / "bin" / f"engine-{version()}" / "supermats-engine.exe"
    if not engine.exists() and not args.allow_missing_engine:
        sys.exit("Engine missing. Run: rake engine:build (or pass --allow-missing-engine)")

    DIST.mkdir(exist_ok=True)
    out = DIST / f"supermats-{version()}.rbz"
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(EXT.rglob("*")):
            rel = path.relative_to(EXT).as_posix()
            stale_engine = rel.startswith("supermats/bin/") and "/" in rel[len("supermats/bin/"):] \
                and not rel.startswith(f"supermats/bin/engine-{version()}/")
            if path.is_file() and path.name not in SKIP_NAMES and rel not in SKIP_PATHS \
                    and not stale_engine:
                zf.write(path, rel)
                count += 1
    print(f"Wrote {out.relative_to(ROOT)} ({count} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
