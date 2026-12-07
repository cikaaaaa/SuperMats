"""Material library: a SQLite database plus one folder per material.

Layout of the library folder (``%APPDATA%\\SuperMats\\library``)::

    library.db
    items/<id>/texture.<ext>     colour map (optional)
    items/<id>/normal.<ext>      PBR maps (optional)
    items/<id>/thumb.jpg

Everything is plain files so the user can back the folder up.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Any

from PIL import Image

from ..jobs import NO_JOB, Job
from ..ops import imaging

SCHEMA_VERSION = 1
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".tga"}
MAP_KINDS = ("normal", "roughness", "metallic", "ao")
PBR_FACTORS = ("roughness_factor", "metallic_factor", "normal_scale", "ao_strength")
THUMB_PX = 160
MAX_IMPORT_FILES = 2000

# Suffixes used by texture packs (e.g. "Wood049_2K_Color.jpg").
_SUFFIXES = {
    "base": {
        "color",
        "colour",
        "albedo",
        "basecolor",
        "basecolour",
        "diffuse",
        "diff",
        "col",
        "base",
    },
    "normal": {"normal", "normalgl", "nrm", "nor", "normalmap", "nor_gl", "normal_gl"},
    "normal_dx": {"normaldx", "nor_dx", "normal_dx"},
    "roughness": {"roughness", "rough", "rgh"},
    "metallic": {"metallic", "metalness", "metal", "mtl"},
    "ao": {"ao", "ambientocclusion", "occlusion", "ambient_occlusion"},
    "skip": {
        "displacement",
        "disp",
        "height",
        "bump",
        "opacity",
        "mask",
        "spec",
        "specular",
        "gloss",
        "glossiness",
        "emission",
        "emissive",
        "preview",
        "sphere",
        "cube",
    },
}

_COLUMNS = (
    "id",
    "name",
    "category",
    "tags",
    "favorite",
    "color",
    "alpha",
    "texture",
    "width_mm",
    "height_mm",
    "px_w",
    "px_h",
    "maps",
    "pbr",
    "thumb",
    "source",
    "source_path",
    "created",
    "updated",
)


_INSERT_SQL = (
    f"INSERT INTO materials ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' * len(_COLUMNS))})"
)


class LibraryError(ValueError):
    """A library request that cannot be done (reported to the user)."""


class Library:
    def __init__(self, root: str):
        if not root:
            raise LibraryError("No library folder given")
        self.root = os.path.abspath(root)
        self.items_dir = os.path.join(self.root, "items")
        os.makedirs(self.items_dir, exist_ok=True)
        self.db_path = os.path.join(self.root, "library.db")
        self._migrate()

    # ------------------------------------------------------------ database

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _migrate(self) -> None:
        with closing(self._connect()) as conn, conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version < 1:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS materials (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT '',
                        tags TEXT NOT NULL DEFAULT '[]',
                        favorite INTEGER NOT NULL DEFAULT 0,
                        color TEXT NOT NULL DEFAULT '#808080',
                        alpha REAL NOT NULL DEFAULT 1.0,
                        texture TEXT,
                        width_mm REAL,
                        height_mm REAL,
                        px_w INTEGER,
                        px_h INTEGER,
                        maps TEXT NOT NULL DEFAULT '{}',
                        pbr TEXT NOT NULL DEFAULT '{}',
                        thumb TEXT,
                        source TEXT NOT NULL DEFAULT '',
                        source_path TEXT,
                        created REAL NOT NULL,
                        updated REAL NOT NULL
                    )"""
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_materials_name ON materials(name)")
                conn.execute("PRAGMA user_version = 1")

    # ------------------------------------------------------------ reading

    def _row_to_item(self, row: sqlite3.Row) -> dict:
        item = dict(row)
        folder = os.path.join(self.items_dir, item["id"])
        item["tags"] = json.loads(item["tags"] or "[]")
        item["favorite"] = bool(item["favorite"])
        item["maps"] = {
            k: os.path.join(folder, v) for k, v in json.loads(item["maps"] or "{}").items()
        }
        item["pbr"] = json.loads(item["pbr"] or "{}")
        item["texture"] = os.path.join(folder, item["texture"]) if item["texture"] else None
        item["thumb"] = os.path.join(folder, item["thumb"]) if item["thumb"] else None
        item.pop("source_path", None)
        return item

    def get(self, item_id: str) -> dict:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM materials WHERE id = ?", (str(item_id),)).fetchone()
        if row is None:
            raise LibraryError("This library material no longer exists")
        return self._row_to_item(row)

    def list(
        self, query: str = "", category: str = "", favorites: bool = False, sort: str = "name"
    ) -> list[dict]:
        sql = "SELECT * FROM materials WHERE 1=1"
        args: list[Any] = []
        for word in str(query or "").lower().split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            sql += (
                " AND (lower(name) LIKE ? ESCAPE '\\' OR lower(tags) LIKE ? ESCAPE '\\'"
                " OR lower(category) LIKE ? ESCAPE '\\')"
            )
            args += [like, like, like]
        if category:
            sql += " AND category = ?"
            args.append(category)
        if favorites:
            sql += " AND favorite = 1"
        order = {
            "name": "lower(name)",
            "newest": "created DESC",
            "category": "lower(category), lower(name)",
        }
        sql += " ORDER BY " + order.get(sort, "lower(name)")
        with closing(self._connect()) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._row_to_item(r) for r in rows]

    def categories(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT category, COUNT(*) AS n FROM materials WHERE category != '' "
                "GROUP BY category ORDER BY lower(category)"
            ).fetchall()
        return [{"name": r["category"], "count": r["n"]} for r in rows]

    def count(self) -> int:
        with closing(self._connect()) as conn:
            return conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]

    # ------------------------------------------------------------ writing

    def add(self, params: dict) -> dict:
        name = _clean_text(params.get("name"), 120)
        if not name:
            raise LibraryError("A library material needs a name")
        item_id = uuid.uuid4().hex[:12]
        folder = os.path.join(self.items_dir, item_id)
        os.makedirs(folder)
        try:
            row = self._build_row(item_id, folder, name, params)
            with closing(self._connect()) as conn, conn:
                conn.execute(_INSERT_SQL, [row[c] for c in _COLUMNS])
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self.get(item_id)

    def _build_row(self, item_id: str, folder: str, name: str, params: dict) -> dict:
        now = time.time()
        texture_src = params.get("texture")
        texture = px_w = px_h = None
        if texture_src:
            texture = _copy_image(texture_src, folder, "texture")
            with Image.open(os.path.join(folder, texture)) as im:
                px_w, px_h = im.size
        maps = {}
        for kind, path in (params.get("maps") or {}).items():
            if kind in MAP_KINDS and path:
                maps[kind] = _copy_image(path, folder, kind)
        pbr = {
            k: float(v)
            for k, v in (params.get("pbr") or {}).items()
            if k in PBR_FACTORS and isinstance(v, (int, float))
        }
        width_mm = _positive(params.get("width_mm"))
        height_mm = _positive(params.get("height_mm"))
        if width_mm and not height_mm and px_w:
            height_mm = width_mm * px_h / float(px_w)
        color = params.get("color") or "#808080"
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(color)):
            raise LibraryError(f"Invalid colour: {color}")
        alpha = imaging._clamp(params.get("alpha", 1.0), 0, 1)
        thumb = _make_thumb(
            folder,
            params.get("thumb") or (os.path.join(folder, texture) if texture else None),
            color,
            alpha,
        )
        return {
            "id": item_id,
            "name": name,
            "category": _clean_text(params.get("category"), 60),
            "tags": json.dumps(_clean_tags(params.get("tags"))),
            "favorite": 1 if params.get("favorite") else 0,
            "color": color.lower(),
            "alpha": alpha,
            "texture": texture,
            "width_mm": width_mm,
            "height_mm": height_mm,
            "px_w": px_w,
            "px_h": px_h,
            "maps": json.dumps(maps),
            "pbr": json.dumps(pbr),
            "thumb": thumb,
            "source": _clean_text(params.get("source"), 40),
            "source_path": params.get("source_path"),
            "created": now,
            "updated": now,
        }

    def update(self, item_id: str, changes: dict) -> dict:
        self.get(item_id)  # raises when missing
        fields: dict[str, Any] = {}
        if "name" in changes:
            name = _clean_text(changes["name"], 120)
            if not name:
                raise LibraryError("The name is empty")
            fields["name"] = name
        if "category" in changes:
            fields["category"] = _clean_text(changes["category"], 60)
        if "tags" in changes:
            fields["tags"] = json.dumps(_clean_tags(changes["tags"]))
        if "favorite" in changes:
            fields["favorite"] = 1 if changes["favorite"] else 0
        if "width_mm" in changes:
            fields["width_mm"] = _positive(changes["width_mm"])
            item = self.get(item_id)
            if fields["width_mm"] and item["px_w"]:
                fields["height_mm"] = fields["width_mm"] * item["px_h"] / float(item["px_w"])
        if fields:
            fields["updated"] = time.time()
            sets = ", ".join(f"{k} = ?" for k in fields)
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    f"UPDATE materials SET {sets} WHERE id = ?", [*fields.values(), str(item_id)]
                )
        return self.get(item_id)

    def delete(self, item_id: str) -> None:
        self.get(item_id)
        with closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM materials WHERE id = ?", (str(item_id),))
        folder = os.path.join(self.items_dir, os.path.basename(str(item_id)))
        shutil.rmtree(folder, ignore_errors=True)

    def import_folder(
        self,
        folder: str,
        category: str = "",
        tags: Any = None,
        width_mm: float = 1000.0,
        recursive: bool = False,
        job: Job = NO_JOB,
    ) -> dict:
        if not folder or not os.path.isdir(folder):
            raise LibraryError(f"Folder not found: {folder}")
        groups = group_texture_files(_image_files(folder, recursive))
        with closing(self._connect()) as conn:
            known = {
                r[0]
                for r in conn.execute(
                    "SELECT source_path FROM materials WHERE source_path IS NOT NULL"
                )
            }
        added, skipped, failed = [], 0, []
        for index, (name, files) in enumerate(groups.items()):
            job.progress(index / max(1, len(groups)), name)
            base = files["base"]
            key = os.path.normcase(os.path.abspath(base))
            if key in known:
                skipped += 1
                continue
            try:
                item = self.add(
                    {
                        "name": name,
                        "category": category,
                        "tags": tags,
                        "texture": base,
                        "maps": {k: v for k, v in files.items() if k in MAP_KINDS},
                        "width_mm": width_mm,
                        "source": "import",
                        "source_path": key,
                    }
                )
                added.append(item)
            except (OSError, ValueError) as exc:
                failed.append({"file": os.path.basename(base), "error": str(exc)})
        return {"added": len(added), "skipped": skipped, "failed": failed}


# ---------------------------------------------------------------- helpers


def _clean_text(value: Any, limit: int) -> str:
    text = re.sub(r"[\x00-\x1f]", " ", str(value or "")).strip()
    return text[:limit]


def _clean_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    tags: list[str] = []
    for tag in value or []:
        t = _clean_text(tag, 40).lower()
        if t and t not in tags:
            tags.append(t)
    return tags[:30]


def _positive(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _copy_image(src: str, folder: str, stem: str) -> str:
    if not os.path.isfile(src):
        raise LibraryError(f"Image not found: {src}")
    ext = os.path.splitext(src)[1].lower()
    if ext not in IMAGE_EXTENSIONS:
        raise LibraryError(f"Not a supported image: {os.path.basename(src)}")
    name = stem + (".jpg" if ext == ".jpeg" else ext)
    shutil.copyfile(src, os.path.join(folder, name))
    return name


def _make_thumb(folder: str, source: str | None, color: str, alpha: float) -> str:
    path = os.path.join(folder, "thumb.jpg")
    img = None
    if source and os.path.isfile(source):
        try:
            img = imaging.fit_within(imaging.open_image(source), THUMB_PX)
        except (OSError, ValueError):
            img = None
    if img is None:
        rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
        mixed = tuple(round(c * alpha + 255 * (1 - alpha)) for c in rgb)
        img = Image.new("RGB", (THUMB_PX, THUMB_PX), mixed)
    if img.mode == "RGBA":
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel("A"))
        img = background
    img.convert("RGB").save(path, "JPEG", quality=85)
    return "thumb.jpg"


def _image_files(folder: str, recursive: bool) -> list[str]:
    found: list[str] = []
    if recursive:
        for dirpath, _dirs, files in os.walk(folder):
            found += [os.path.join(dirpath, f) for f in files]
    else:
        found = [os.path.join(folder, f) for f in os.listdir(folder)]
    images = sorted(
        f for f in found if os.path.isfile(f) and os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS
    )
    if len(images) > MAX_IMPORT_FILES:
        raise LibraryError(
            f"More than {MAX_IMPORT_FILES} images in this folder; choose a smaller folder"
        )
    return images


def _classify(stem: str) -> tuple[str, str]:
    """('Wood049_2K', 'normal') for 'Wood049_2K_NormalGL'."""
    parts = re.split(r"([_\-\s.]+)", stem)
    for take in (2, 1):  # "ambient_occlusion" (2 tokens) before "ao" (1 token)
        if len(parts) >= take * 2 + 1:
            tail = "".join(parts[-(take * 2 - 1) :]).lower()
            tail_key = re.sub(r"[\-\s.]", "_", tail)
            for kind, names in _SUFFIXES.items():
                if tail_key in names or tail_key.replace("_", "") in names:
                    base = "".join(parts[: -(take * 2)]).strip("_- .")
                    if base:
                        return base, kind
    return stem, "base"


def group_texture_files(files: list[str]) -> dict[str, dict[str, str]]:
    """Groups texture-pack files into materials by name.

    Returns {material name: {"base": path, "normal": path, ...}}. Maps
    without a colour map are dropped (a lone normal map is not a material),
    but a single image whose name merely ends in "metal" is kept.
    """
    groups: dict[str, dict[str, str]] = {}
    stems: dict[str, list[str]] = {}
    for path in files:
        stem = os.path.splitext(os.path.basename(path))[0]
        base, kind = _classify(stem)
        if kind == "skip":
            continue
        stems.setdefault(base, []).append(path)
        group = groups.setdefault(base, {})
        if kind == "normal_dx":
            group.setdefault("normal", path)  # prefer OpenGL normals when both exist
        elif kind == "normal":
            group["normal"] = path
        else:
            group.setdefault(kind, path)
    result: dict[str, dict[str, str]] = {}
    for name, group in groups.items():
        if "base" in group:
            result[name] = group
        elif len(stems[name]) == 1 and "normal" not in group:
            # "brushed_metal.jpg" is a colour image, not a metallic map.
            path = stems[name][0]
            result[os.path.splitext(os.path.basename(path))[0]] = {"base": path}
    return result
