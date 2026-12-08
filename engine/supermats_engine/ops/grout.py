"""Tile and plank grout: lay a material out as tiles or planks with joints.

Two parts:

* detect / clean: find the grout lines already in a texture (tiles photographed
  or scanned with their joints) and cut out the clean tile faces.
* layout: lay tiles or planks of a real size (mm) in a pattern (stack, half or
  third bond, random-length planks, herringbone, chevron) with joints of a set
  width and colour. Every tile shows a different part of the material, with a
  slight change of tone, so the floor does not look copied. The result is one
  seamless repeat (a few tiles across) at its exact real size, with a height
  map in which the joints sit lower, for the normal and AO maps.

Each pixel of the repeat knows which tile it belongs to and where it lies on
that tile (along its length and across it, in mm), so planks in herringbone and
chevron keep their grain running along their length.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from ..jobs import NO_JOB, Job
from . import pbr

PATTERNS = ("stack", "half", "third", "planks", "herringbone", "chevron")
DEFAULT_MAX_PX = 4096
TARGET_MODULE_MM = 2400.0  # a repeat shows about this much floor, for variety
MAX_TILES_EACH_WAY = 8
MIN_PX_PER_MM = 0.25
MAX_PX_PER_MM = 4.0


class GroutError(ValueError):
    """Bad grout settings; the message is shown to the user."""


# ---------------------------------------------------------------- settings


def _num(p: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(p.get(key, default))
    except (TypeError, ValueError):
        value = default
    if not math.isfinite(value):
        value = default
    return min(hi, max(lo, value))


def _hex(value, default: str) -> np.ndarray:
    text = str(value or default).lstrip("#")
    if len(text) != 6:
        text = default.lstrip("#")
    try:
        return np.array([int(text[i : i + 2], 16) for i in (0, 2, 4)], np.float32)
    except ValueError:
        return _hex(default, default)


@dataclass
class Settings:
    tile_w: float  # mm, along the tile's length (x for stack)
    tile_h: float  # mm
    joint: float  # mm
    pattern: str
    grout_color: np.ndarray
    variation: float  # 0..1
    seed: int
    bevel: float  # mm
    notes: list = field(default_factory=list)


def settings(raw: dict | None) -> Settings:
    p = raw or {}
    pattern = str(p.get("pattern") or "stack")
    if pattern not in PATTERNS:
        raise GroutError(f"Unknown pattern: {pattern}")
    s = Settings(
        tile_w=_num(p, "tile_w", 600, 10, 5000),
        tile_h=_num(p, "tile_h", 600, 10, 5000),
        joint=_num(p, "joint", 2, 0, 50),
        pattern=pattern,
        grout_color=_hex(p.get("grout_color"), "#b9b4aa"),
        variation=_num(p, "variation", 30, 0, 100) / 100,
        seed=int(_num(p, "seed", 1, 0, 2**31 - 1)),
        bevel=_num(p, "bevel", 0.8, 0, 10),
    )
    if pattern in ("herringbone", "chevron", "planks") and s.tile_h > s.tile_w:
        s.tile_w, s.tile_h = s.tile_h, s.tile_w  # planks: length first
    return s


# ---------------------------------------------------------------- layout


@dataclass
class Layout:
    """Per pixel of one repeat: tile id (-1 none), position on the tile along
    its length (u) and across it (v) in mm, distance to the tile cell's edge
    in mm, and the repeat's real size."""

    ids: np.ndarray
    u: np.ndarray
    v: np.ndarray
    edge: np.ndarray
    width_mm: float
    height_mm: float
    tiles: int
    cells: list = field(default_factory=list)  # tile outlines (joint centre lines), mm


def _module_counts(pitch_x: float, pitch_y: float, mult_y: int = 1) -> tuple[int, int]:
    nx = int(min(MAX_TILES_EACH_WAY, max(1, round(TARGET_MODULE_MM / pitch_x))))
    ny = int(min(MAX_TILES_EACH_WAY, max(1, round(TARGET_MODULE_MM / pitch_y))))
    ny = max(mult_y, int(math.ceil(ny / mult_y)) * mult_y)
    return nx, ny


def _scale(width_mm: float, height_mm: float, px_per_mm: float, max_px: int) -> float:
    s = min(px_per_mm, max_px / max(width_mm, height_mm))
    return max(s, 16 / max(width_mm, height_mm))


class _Canvas:
    """Paints axis-aligned cells (wrapping around the repeat's edges)."""

    def __init__(self, width_mm: float, height_mm: float, s: float):
        self.w, self.h = max(1, int(round(width_mm * s))), max(1, int(round(height_mm * s)))
        # Exact scales, so a cell that wraps lands on the same pixel column.
        self.sx, self.sy = self.w / width_mm, self.h / height_mm
        self.ids = np.full((self.h, self.w), -1, np.int32)
        self.u = np.zeros((self.h, self.w), np.float32)
        self.v = np.zeros((self.h, self.w), np.float32)
        self.edge = np.zeros((self.h, self.w), np.float32)
        self.count = 0
        self.cells: list = []

    def cell(self, x_mm: float, y_mm: float, w_mm: float, h_mm: float, vertical: bool = False):
        """A cell (tile plus half a joint all round) at (x, y) mm. vertical:
        the tile's length runs along y (u follows y)."""
        tid = self.count
        self.count += 1
        self.cells.append(
            [(x_mm, y_mm), (x_mm + w_mm, y_mm), (x_mm + w_mm, y_mm + h_mm), (x_mm, y_mm + h_mm)]
        )
        sx, sy = self.sx, self.sy
        x0, y0 = int(round(x_mm * sx)), int(round(y_mm * sy))
        x1, y1 = int(round((x_mm + w_mm) * sx)), int(round((y_mm + h_mm) * sy))
        if x1 <= x0 or y1 <= y0:
            return
        for dy in (-self.h, 0, self.h):
            for dx in (-self.w, 0, self.w):
                ax, ay, bx, by = x0 + dx, y0 + dy, x1 + dx, y1 + dy
                cx0, cy0 = max(0, ax), max(0, ay)
                cx1, cy1 = min(self.w, bx), min(self.h, by)
                if cx1 <= cx0 or cy1 <= cy0:
                    continue
                py = (np.arange(cy0, cy1, dtype=np.float32) + 0.5 - ay) / sy  # mm from cell top
                px = (np.arange(cx0, cx1, dtype=np.float32) + 0.5 - ax) / sx
                ex = np.minimum(px, w_mm - px)
                ey = np.minimum(py, h_mm - py)
                sl = (slice(cy0, cy1), slice(cx0, cx1))
                self.ids[sl] = tid
                self.edge[sl] = np.minimum(ex[None, :], ey[:, None])
                if vertical:
                    self.u[sl] = py[:, None]
                    self.v[sl] = px[None, :]
                else:
                    self.u[sl] = px[None, :]
                    self.v[sl] = py[:, None]

    def layout(self, width_mm: float, height_mm: float) -> Layout:
        return Layout(
            self.ids, self.u, self.v, self.edge, width_mm, height_mm, self.count, self.cells
        )


def layout(st: Settings, px_per_mm: float, max_px: int = DEFAULT_MAX_PX, rng=None) -> Layout:
    rng = rng or np.random.default_rng(st.seed)
    j = st.joint
    pw, ph = st.tile_w + j, st.tile_h + j  # cell pitch
    if st.pattern == "chevron":
        return _chevron(st, px_per_mm, max_px)
    if st.pattern == "herringbone":
        # The length (plus joint) must hold a whole number of widths (plus
        # joints); the width is adjusted slightly, the length kept.
        n = max(1, round(pw / ph))
        width = pw / n - j
        if abs(width - st.tile_h) > 1.0:
            st.notes.append(
                f"Herringbone: planks {st.tile_w:g} × {width:.1f} mm, so the pattern fits."
            )
        ph = width + j
        pl = pw
        size = 2 * pl
        s = _scale(size, size, px_per_mm, max_px)
        c = _Canvas(size, size, s)
        for a in range(2 * n):
            tx = ty = a * ph
            c.cell(tx, ty, pl, ph)  # horizontal
            c.cell(tx + pl, ty + ph - pl, ph, pl, vertical=True)
        return c.layout(size, size)
    if st.pattern == "planks":
        nx, ny = _module_counts(pw, ph)
        nx = max(2, nx)
        width, height = nx * pw, ny * ph
        s = _scale(width, height, px_per_mm, max_px)
        c = _Canvas(width, height, s)
        for row in range(ny):
            x = rng.uniform(0, pw)
            end = x + width
            while x < end - 1e-6:
                length = pw * rng.uniform(0.45, 1.0)
                if end - (x + length) < 0.3 * pw:  # no slivers at the end
                    length = end - x
                c.cell(x, row * ph, length, ph)
                x += length
        return c.layout(width, height)
    shifts = {"stack": (1, 0.0), "half": (2, 0.5), "third": (3, 1 / 3)}
    mult, step = shifts[st.pattern]
    nx, ny = _module_counts(pw, ph, mult)
    width, height = nx * pw, ny * ph
    s = _scale(width, height, px_per_mm, max_px)
    c = _Canvas(width, height, s)
    for row in range(ny):
        offset = ((row % mult) * step % 1.0) * pw
        for col in range(nx):
            c.cell(col * pw + offset, row * ph, pw, ph)
    return c.layout(width, height)


def _chevron(st: Settings, px_per_mm: float, max_px: int) -> Layout:
    """Planks at 45°, meeting in a V along vertical lines."""
    j = st.joint
    cos45 = math.sqrt(0.5)
    col_w = st.tile_w * cos45 + j  # horizontal width of one column
    spacing = (st.tile_h + j) / cos45  # vertical distance between plank edges
    ny = max(2, int(round(TARGET_MODULE_MM / spacing)))
    width, height = 2 * col_w, ny * spacing
    s = _scale(width, height, px_per_mm, max_px)
    w_px, h_px = int(round(width * s)), int(round(height * s))
    spacing = h_px / s / ny  # whole pixels per repeat
    yy, xx = np.mgrid[0:h_px, 0:w_px].astype(np.float32) + 0.5
    x, y = xx / s, yy / s
    col = np.floor(x / col_w).astype(np.int32)
    xl = x - col * col_w
    odd = (col % 2) == 1
    along = np.where(odd, y - (col_w - xl), y - xl)
    k = np.floor(along / spacing)
    frac = along / spacing - k
    across = frac * spacing * cos45  # perpendicular distance from the plank's edge
    v = across
    u = np.where(odd, col_w - xl, xl) / cos45
    edge = np.minimum(np.minimum(xl, col_w - xl), np.minimum(across, spacing * cos45 - across))
    ids = (col % 2) * 4096 + (k.astype(np.int32) % ny)
    cells = []
    for c in (0, 1):
        x0, x1 = c * col_w, (c + 1) * col_w
        for kk in range(ny):
            a, b = kk * spacing, (kk + 1) * spacing
            if c == 0:
                cells.append([(x0, a), (x1, a + col_w), (x1, b + col_w), (x0, b)])
            else:
                cells.append([(x0, a + col_w), (x1, a), (x1, b), (x0, b + col_w)])
    return Layout(
        ids.astype(np.int32),
        u.astype(np.float32),
        v.astype(np.float32),
        edge.astype(np.float32),
        width,
        height,
        2 * ny,
        cells,
    )


# ---------------------------------------------------------------- filling


def _bilinear_wrap(src: np.ndarray, ys: np.ndarray, xs: np.ndarray) -> np.ndarray:
    h, w = src.shape[:2]
    x0 = np.floor(xs).astype(np.int64)
    y0 = np.floor(ys).astype(np.int64)
    fx = (xs - x0)[..., None].astype(np.float32)
    fy = (ys - y0)[..., None].astype(np.float32)
    x0 %= w
    y0 %= h
    x1 = (x0 + 1) % w
    y1 = (y0 + 1) % h
    top = src[y0, x0] * (1 - fx) + src[y0, x1] * fx
    bottom = src[y1, x0] * (1 - fx) + src[y1, x1] * fx
    return top * (1 - fy) + bottom * fy


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


@dataclass
class Result:
    color: Image.Image
    height: np.ndarray
    roughness: np.ndarray
    grout_alpha: np.ndarray  # 1 where grout
    width_mm: float
    height_mm: float
    tiles: int
    notes: list
    cells: list = field(default_factory=list)


def build(
    source: Image.Image,
    source_width_mm: float,
    raw: dict | None,
    tiles: list[Image.Image] | None = None,
    max_px: int = DEFAULT_MAX_PX,
    job: Job = NO_JOB,
) -> Result:
    """Lays the material out as tiles or planks with grout.

    source: the material's texture (seamless), source_width_mm its real width.
    tiles: clean tile faces cut from the texture (see clean_tiles); when given,
    each tile shows one of them, stretched to the tile size, instead of a
    part of the source.
    """
    st = settings(raw)
    rng = np.random.default_rng(st.seed)
    src = np.asarray(source.convert("RGB"), np.float32)
    src_s = src.shape[1] / max(1.0, source_width_mm)  # source px per mm
    px_per_mm = min(MAX_PX_PER_MM, max(MIN_PX_PER_MM, src_s))
    job.progress(0.05, "laying out tiles")
    lay = layout(st, px_per_mm, max_px, rng)
    s = lay.ids.shape[1] / lay.width_mm
    ids = np.where(lay.ids < 0, 0, lay.ids)
    n_ids = int(ids.max()) + 1
    tone = 1 + (rng.random(n_ids).astype(np.float32) - 0.5) * 0.25 * st.variation
    job.progress(0.3, "filling tiles")
    if tiles:
        stack = [np.asarray(t.convert("RGB"), np.float32) for t in tiles]
        pick = rng.integers(0, len(stack), n_ids)
        rgb = np.zeros(ids.shape + (3,), np.float32)
        for k, face in enumerate(stack):
            mask = pick[ids] == k
            if not mask.any():
                continue
            th, tw = face.shape[:2]
            ys = np.clip(lay.v[mask] / st.tile_h, 0, 1) * (th - 1)
            xs = np.clip(lay.u[mask] / st.tile_w, 0, 1) * (tw - 1)
            rgb[mask] = _bilinear_wrap(face, ys, xs)
    else:
        sh, sw = src.shape[:2]
        # Grain: the source's longer side runs along the tile's length.
        along_x = sw >= sh
        ox = rng.random(n_ids).astype(np.float32) * (sw / src_s)
        oy = rng.random(n_ids).astype(np.float32) * (sh / src_s)
        u, v = lay.u, lay.v
        if along_x:
            xs, ys = (ox[ids] + u) * src_s, (oy[ids] + v) * src_s
        else:
            xs, ys = (ox[ids] + v) * src_s, (oy[ids] + u) * src_s
        rgb = _bilinear_wrap(src, ys, xs)
    rgb *= tone[ids][..., None]
    job.progress(0.7, "grout")
    half = st.joint / 2
    bevel = max(st.bevel, 1.0 / s)
    face = _smooth((lay.edge - half) / bevel) if st.joint > 0 else np.ones_like(lay.edge)
    face = np.where(lay.ids < 0, 0.0, face).astype(np.float32)
    grout_noise = (rng.random(face.shape).astype(np.float32) - 0.5) * 10
    grout = st.grout_color[None, None, :] + grout_noise[..., None]
    out = grout * (1 - face[..., None]) + rgb * face[..., None]
    color = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")
    tile_rough = np.asarray(pbr.roughness_map(color, pbr._params(None)), np.float32) / 255
    if tile_rough.ndim == 3:
        tile_rough = tile_rough[..., 0]
    rough = 0.92 * (1 - face) + tile_rough * face
    height = 0.15 + 0.85 * face
    return Result(
        color, height, rough, 1 - face, lay.width_mm, lay.height_mm, lay.tiles, st.notes, lay.cells
    )


def grout_png(result: Result, color_hex: str | None = None) -> Image.Image:
    """The joints alone, on a transparent background (for other programs)."""
    rgb = _hex(color_hex, "#b9b4aa")
    h, w = result.grout_alpha.shape
    arr = np.zeros((h, w, 4), np.uint8)
    arr[..., :3] = rgb.astype(np.uint8)
    arr[..., 3] = np.clip(result.grout_alpha * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------- existing grout


LINE_Z = 4.0  # how far a line must stand out from the texture (robust z-score)
MAX_LINE_FRACTION = 0.08  # a joint is at most this share of the picture's side


def _luma(arr: np.ndarray) -> np.ndarray:
    return arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114


def _moving_median(profile: np.ndarray, window: int) -> np.ndarray:
    window = max(3, window | 1)
    pad = window // 2
    padded = np.pad(profile, pad, mode="wrap")
    view = np.lib.stride_tricks.sliding_window_view(padded, window)
    return np.median(view, axis=1)


def _strength(profile: np.ndarray) -> np.ndarray:
    """Robust z-score of narrow stripes in a 1-D brightness profile."""
    n = len(profile)
    d = profile - _moving_median(profile, max(9, n // 8))
    mad = np.median(np.abs(d - np.median(d))) * 1.4826 + 1e-3
    return d / mad


def _period(*strengths: np.ndarray) -> float | None:
    """The spacing of regularly repeating stripes, from the autocorrelation.

    Several profiles (rows of a bond, each shifted) are combined by adding
    their autocorrelations, which keeps the spacing but not the shift.
    """
    n = len(strengths[0])
    ac = np.zeros(n)
    for strength in strengths:
        x = np.maximum(strength, 0)
        x = x - x.mean()
        if x.any():
            a = np.fft.irfft(np.abs(np.fft.rfft(x, 2 * n)) ** 2)[:n]
            ac += a / (a[0] + 1e-9)
    if not ac[0]:
        return None
    ac /= ac[0]
    lo, hi = max(6, n // 12), int(n / 1.05)
    if hi <= lo:
        return None
    lag = lo + int(np.argmax(ac[lo:hi]))
    if ac[lag] < 0.15:
        return None
    # Prefer the shortest lag that repeats nearly as well (avoid 2x the pitch).
    for div in (4, 3, 2):
        cand = lag / div
        if cand >= lo and ac[int(round(cand))] > 0.6 * ac[lag]:
            return float(cand)
    return float(lag)


def _spread(strength: np.ndarray, centre: int, level: float) -> tuple[int, int]:
    n = len(strength)
    a = b = centre
    while a > 0 and strength[a - 1] > level:
        a -= 1
    while b < n - 1 and strength[b + 1] > level:
        b += 1
    return a, b + 1


def _lines(
    profile: np.ndarray, sign: float | None = None, pitch: float | None = None
) -> tuple[list[tuple[int, int]], float, float | None]:
    """Joints in a 1-D brightness profile: [(start, end)], their sign (-1
    darker, +1 lighter than the tiles) and their spacing.

    Joints repeat at a regular spacing, so stripes that don't fit the
    spacing (a vein in marble, a knot in wood) are ignored.
    """
    n = len(profile)
    if n < 16:
        return [], sign or 0.0, pitch
    z = _strength(profile)
    if sign is None:
        sign = (
            -1.0
            if np.sort(-z)[-max(1, n // 50) :].mean() >= np.sort(z)[-max(1, n // 50) :].mean()
            else 1.0
        )
    zs = z * sign
    pitch = pitch or _period(zs)
    lines: list[tuple[int, int]] = []
    if pitch:
        reach = max(2, int(0.04 * pitch))
        pos = np.maximum(zs, 0)
        best, best_phase = -1.0, 0.0
        for phase in np.arange(0, pitch, 0.5):
            idx = np.round(np.arange(phase, n, pitch)).astype(int)
            idx = idx[idx < n]
            score = pos[idx].sum()
            if score > best:
                best, best_phase = score, phase
        # One pitch beyond each end too: a seamless texture often has half a
        # joint at each edge, which the spacing alone would miss.
        for c in np.arange(best_phase - pitch, n + pitch, pitch):
            lo, hi = max(0, int(round(c)) - reach), min(n, int(round(c)) + reach + 1)
            if hi <= lo:
                continue
            peak = lo + int(np.argmax(zs[lo:hi]))
            if zs[peak] > LINE_Z / 2:
                a, b = _spread(zs, peak, max(LINE_Z / 4, zs[peak] / 3))
                if b - a <= MAX_LINE_FRACTION * n:
                    lines.append((a, b))
        if len(lines) >= 2:
            return lines, sign, pitch
    hits = zs > LINE_Z  # no regular spacing: the clearest stripes only
    i = 0
    while i < n:
        if hits[i]:
            j = i
            while j + 1 < n and hits[j + 1]:
                j += 1
            peak = i + int(np.argmax(zs[i : j + 1]))
            a, b = _spread(zs, peak, LINE_Z / 2)
            if b - a <= MAX_LINE_FRACTION * n:
                lines.append((a, b))
            i = max(j, b - 1) + 1
        else:
            i += 1
    return lines, sign, None


def _segments(lines: list[tuple[int, int]], n: int) -> list[tuple[int, int]]:
    """The spans between lines (tile faces), including partial ones at the edges."""
    cuts = [0] + [v for a, b in lines for v in (a, b)] + [n]
    return [(cuts[k], cuts[k + 1]) for k in range(0, len(cuts), 2) if cuts[k + 1] - cuts[k] > 2]


@dataclass
class Grid:
    rows: list[tuple[int, int]]  # horizontal joints (y0, y1)
    bands: list[dict]  # per row of tiles: {"y": (y0, y1), "cols": [(x0, x1) joints]}
    tiles: list[tuple[int, int, int, int]]  # clean faces (x0, y0, x1, y1), picture coordinates
    tile_px: tuple[int, int]  # median face size (w, h), picture coordinates
    # Rows and bands were found on the turned picture (planks running up
    # and down): their y is the picture's x.
    vertical: bool = False

    @property
    def found(self) -> bool:
        """Grout was found: at least two clean tiles between joints."""
        return len(self.tiles) >= 2

    def as_dict(self) -> dict:
        return {
            "rows": [list(r) for r in self.rows],
            "bands": [
                {"y": list(b["y"]), "cols": [list(c) for c in b["cols"]]} for b in self.bands
            ],
            "tiles": [list(t) for t in self.tiles],
            "tile_px": list(self.tile_px),
            "found": self.found,
            "vertical": self.vertical,
        }


def _full_faces(spans, n):
    """Faces not cut by the picture's edge (or all of them if none are whole)."""
    if not spans:
        return []
    sizes = sorted(b - a for a, b in spans)
    typical = sizes[len(sizes) // 2] if len(spans) < 3 else sizes[-1]
    whole = [(a, b) for a, b in spans if b - a >= 0.8 * typical and a > 0 and b < n]
    return whole or [(a, b) for a, b in spans if b - a >= 0.8 * typical]


def _frame(luma: np.ndarray, cols: int | None, rows: int | None):
    """Rows of tiles (horizontal joints running right across) and the
    joints within each row, on one orientation of the picture."""
    h, w = luma.shape
    sign = -1.0
    if cols and rows:
        jw, jh = max(1, round(w * 0.015)), max(1, round(h * 0.015))
        hlines = [
            (round(r * h / rows) - jh // 2, round(r * h / rows) + jh - jh // 2)
            for r in range(1, rows)
        ]
        bands = []
        for y0, y1 in _segments(hlines, h):
            vlines = [
                (round(c * w / cols) - jw // 2, round(c * w / cols) + jw - jw // 2)
                for c in range(1, cols)
            ]
            bands.append({"y": (y0, y1), "cols": vlines})
    else:
        hlines, sign, _ = _lines(luma.mean(axis=1))
        hlines = _real_joints(luma.T, hlines, sign)
        spans = _segments(hlines, h)
        # One spacing for the vertical joints of all rows (bonds shift them).
        strengths = [np.maximum(_strength(luma[y0:y1].mean(axis=0)) * sign, 0) for y0, y1 in spans]
        pitch = _period(*strengths) if strengths else None
        bands = []
        for y0, y1 in spans:
            vlines, _, _ = _lines(luma[y0:y1].mean(axis=0), sign, pitch)
            vlines = _real_joints(luma[y0:y1], vlines, sign)
            bands.append({"y": (y0, y1), "cols": vlines})
    tiles = []
    manual = bool(cols and rows)  # the user's grid: every cell is a whole tile
    band_spans = [b["y"] for b in bands]
    good_rows = set(band_spans if manual else _full_faces(band_spans, h))
    for band in bands:
        if band["y"] not in good_rows:
            continue
        y0, y1 = band["y"]
        spans = _segments(band["cols"], w)
        for x0, x1 in spans if manual else _full_faces(spans, w):
            inset = max(1, round(0.01 * min(x1 - x0, y1 - y0)))
            if x1 - x0 > 2 * inset + 4 and y1 - y0 > 2 * inset + 4:
                tiles.append((x0 + inset, y0 + inset, x1 - inset, y1 - inset))
    return hlines, bands, tiles, _continuity(luma, hlines, sign)


def _run(luma: np.ndarray, a: int, b: int, sign: float) -> float | None:
    """The share of the picture's width along which rows a..b are a joint
    (darker or lighter than just above and below), or None at the edge."""
    d = max(2, b - a)
    if a - d < 0 or b + d > luma.shape[0] or b <= a:
        return None
    line = luma[a:b].mean(axis=0)
    around = (luma[a - d : a].mean(axis=0) + luma[b : b + d].mean(axis=0)) / 2
    return float(np.mean((line - around) * sign > 4))


def _continuity(luma: np.ndarray, hlines, sign: float) -> float:
    """How much of the picture's width the horizontal joints really run
    across (1 for the long joints between planks, low for the staggered
    end joints of planks running the other way)."""
    fracs = [f for a, b in hlines if (f := _run(luma, a, b, sign)) is not None]
    return float(np.mean(fracs)) if fracs else 0.0


def _real_joints(band: np.ndarray, vlines, sign: float) -> list:
    """Joints that run the whole height of a row of tiles; grain or a vein
    that only lines up by chance stops part way."""
    turned = band.T
    return [(a, b) for a, b in vlines if (f := _run(turned, a, b, sign)) is None or f >= 0.6]


def detect(img: Image.Image, cols: int | None = None, rows: int | None = None) -> Grid:
    """Finds the grout lines and the clean tile faces between them.

    cols/rows: the user's count of tiles across and down, for when the lines
    can't be found (an even grid is then assumed, joints about 1.5%).

    Planks may run either way: the joints are looked for on the picture and
    on the picture turned on its side, and the way whose long joints run
    right across is kept.
    """
    arr = np.asarray(img.convert("RGB"), np.float32)
    luma = _luma(arr)
    hlines, bands, tiles, score = _frame(luma, cols, rows)
    vertical = False
    if not (cols and rows):
        t_hlines, t_bands, t_tiles, t_score = _frame(luma.T, None, None)
        better = t_score > score + 0.15 or (len(tiles) < 2 <= len(t_tiles) and t_score >= score)
        if better:
            hlines, bands, vertical = t_hlines, t_bands, True
            tiles = [(y0, x0, y1, x1) for x0, y0, x1, y1 in t_tiles]
    if tiles:
        tw = int(np.median([t[2] - t[0] for t in tiles]))
        th = int(np.median([t[3] - t[1] for t in tiles]))
    else:
        tw = th = 0
    return Grid(hlines, bands, tiles, (tw, th), vertical)


def clean_tiles(img: Image.Image, grid: Grid, limit: int = 24) -> list[Image.Image]:
    """The clean tile faces as pictures (at most ``limit``)."""
    rgb = img.convert("RGB")
    crops = [rgb.crop(t) for t in grid.tiles[:limit]]
    if grid.vertical:  # planks running up and down: lay them along x like the new ones
        crops = [c.transpose(Image.Transpose.TRANSPOSE) for c in crops]
    return crops


def overlay(img: Image.Image, grid: Grid, size: int = 512) -> Image.Image:
    """A preview: the picture with the found joints in red and faces outlined."""
    from PIL import ImageDraw  # noqa: PLC0415

    view = img.convert("RGB").copy()
    scale = min(1.0, size / max(view.size))
    view = view.resize((max(1, int(view.width * scale)), max(1, int(view.height * scale))))
    if grid.vertical:  # joints were found on the turned picture
        view = view.transpose(Image.Transpose.TRANSPOSE)
    draw = ImageDraw.Draw(view, "RGBA")
    for y0, y1 in grid.rows:
        draw.rectangle(
            [0, y0 * scale, view.width, max(y0 * scale, y1 * scale - 1)], fill=(255, 40, 40, 140)
        )
    for band in grid.bands:
        by0, by1 = band["y"]
        for x0, x1 in band["cols"]:
            draw.rectangle(
                [x0 * scale, by0 * scale, max(x0 * scale, x1 * scale - 1), by1 * scale],
                fill=(255, 40, 40, 140),
            )
    if grid.vertical:
        view = view.transpose(Image.Transpose.TRANSPOSE)
        draw = ImageDraw.Draw(view, "RGBA")
    for x0, y0, x1, y1 in grid.tiles:
        draw.rectangle(
            [x0 * scale, y0 * scale, x1 * scale - 1, y1 * scale - 1],
            outline=(40, 220, 90, 255),
            width=2,
        )
    return view
