"""Procedural materials: seamless textures made from settings, not photos.

Each generator returns a colour image plus its own height and roughness, so
the PBR maps come from the real shape (grout sits lower than tiles, wood
pores are rough) instead of being guessed from the colours. Everything
tiles: noise is periodic and every pattern repeats exactly at the edges.

Generators: tiles, brick, planks, concrete, stone, terrazzo, marble.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw

from ..jobs import NO_JOB, Job

MIN_SIZE, MAX_SIZE = 64, 4096


class GeneratorError(ValueError):
    """Bad generator settings (shown to the user as-is)."""


@dataclass
class Result:
    color: Image.Image
    height: np.ndarray  # 0..1, 1 = high
    roughness: np.ndarray  # 0..1, 1 = matte
    width_mm: float  # real size of one tile of the texture
    metallic: float = 0.0


# ------------------------------------------------------------------ helpers


def _hex(color, default="#808080") -> np.ndarray:
    text = str(color or default).strip()
    if not (len(text) == 7 and text.startswith("#")):
        text = default
    try:
        return np.array([int(text[i : i + 2], 16) for i in (1, 3, 5)], dtype=np.float32)
    except ValueError:
        return _hex(default)


def _num(params: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(params.get(key, default))
    except (TypeError, ValueError):
        value = default
    return float(min(hi, max(lo, value)))


def noise(size: int, cells: int, rng: np.random.Generator) -> np.ndarray:
    """Smooth periodic value noise in 0..1 (cells = blobs across the image)."""
    cells = max(1, int(cells))
    grid = rng.random((cells, cells)).astype(np.float32)
    pad = 2
    wrapped = np.pad(grid, pad, mode="wrap")
    step = size / cells
    big = Image.fromarray(wrapped, "F").resize(
        (round((cells + 2 * pad) * step),) * 2, Image.Resampling.BICUBIC
    )
    off = round(pad * step)
    return np.asarray(big, np.float32)[off : off + size, off : off + size]


def fractal(size: int, cells: int, rng: np.random.Generator, octaves: int = 4) -> np.ndarray:
    total = np.zeros((size, size), np.float32)
    amp, norm = 1.0, 0.0
    for i in range(octaves):
        c = cells * 2**i
        if c > size // 2:
            break
        total += amp * noise(size, c, rng)
        norm += amp
        amp *= 0.5
    return total / max(norm, 1e-6)


def _sample(grid: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bilinear lookup in a periodic grid at fractional cell coordinates."""
    gh, gw = grid.shape
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = x - x0, y - y0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    xi, yi = x0.astype(np.int64) % gw, y0.astype(np.int64) % gh
    xj, yj = (xi + 1) % gw, (yi + 1) % gh
    top = grid[yi, xi] * (1 - fx) + grid[yi, xj] * fx
    bottom = grid[yj, xi] * (1 - fx) + grid[yj, xj] * fx
    return top * (1 - fy) + bottom * fy


def _fbm(u: np.ndarray, v: np.ndarray, rng: np.random.Generator, cells: int, octaves: int = 5):
    """Periodic fractal noise at texture coordinates u, v (0..1 = one repeat)."""
    total = np.zeros_like(u)
    amp, norm = 1.0, 0.0
    for i in range(octaves):
        c = cells * 2**i
        grid = rng.random((c, c)).astype(np.float32)
        total += amp * _sample(grid, u * c, v * c)
        norm += amp
        amp *= 0.5
    return total / norm


def _mix(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> np.ndarray:
    t = t[..., None] if t.ndim == 2 else t
    return a * (1 - t) + b * t


def _color_image(rgb: np.ndarray) -> Image.Image:
    return Image.fromarray(np.clip(rgb + 0.5, 0, 255).astype(np.uint8), "RGB")


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _grid_mask(size, nx, ny, joint, bevel, stagger=0.0, rng=None, jitter=0.0):
    """Tiles/bricks on a grid: per-pixel (height 0..1, tile id).

    stagger: offset of every other row (0.5 = running bond).
    """
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5  # pixel centres
    v = y / size * ny
    row = np.floor(v).astype(np.int64)
    u = x / size * nx + stagger * (row % 2)
    col = np.floor(u).astype(np.int64)
    fu, fv = u - col, v - row
    # Distance to the nearest edge, in tile-width units (x) and height units (y).
    dx = np.minimum(fu, 1 - fu) * (size / nx)
    dy = np.minimum(fv, 1 - fv) * (size / ny)
    if rng is not None and jitter:
        dx = dx + (noise(size, max(4, int(nx * 4)), rng) - 0.5) * jitter
        dy = dy + (noise(size, max(4, int(ny * 4)), rng) - 0.5) * jitter
    edge = np.minimum(dx, dy)
    half = joint / 2
    height = _smooth((edge - half) / max(1.0, bevel))
    ids = (row % ny) * 1009 + (col % nx)
    return height, ids


def _per_tile(ids: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """A random value 0..1 for each tile id (same everywhere in the tile)."""
    uniq, inv = np.unique(ids, return_inverse=True)
    values = rng.random(len(uniq)).astype(np.float32)
    return values[inv].reshape(ids.shape)


# --------------------------------------------------------------- generators


def tiles(size, p, rng) -> Result:
    nx = int(_num(p, "columns", 4, 1, 40))
    ny = int(_num(p, "rows", 4, 1, 40))
    joint = _num(p, "joint", 2, 0, 20) / 100 * size / max(nx, ny)
    bevel = max(1.0, _num(p, "bevel", 30, 0, 100) / 100 * size / max(nx, ny) * 0.15)
    stagger = 0.5 if p.get("layout") == "staggered" else 0.0
    h, ids = _grid_mask(size, nx, ny, joint, bevel, stagger)
    tone = (_per_tile(ids, rng) - 0.5) * _num(p, "variation", 20, 0, 100) / 100
    base, grout = _hex(p.get("color"), "#e8e4dc"), _hex(p.get("joint_color"), "#9a948a")
    speck = (fractal(size, 16, rng) - 0.5) * 18
    tile_rgb = base[None, None] * (1 + tone[..., None] * 0.6) + speck[..., None]
    grout_rgb = grout[None, None] + (noise(size, 64, rng)[..., None] - 0.5) * 20
    rgb = _mix(grout_rgb, tile_rgb, h)
    gloss = _num(p, "gloss", 60, 0, 100) / 100
    rough = _mix(
        np.full_like(h, 0.9)[..., None], np.full_like(h, 0.75 - 0.65 * gloss)[..., None], h
    )[..., 0]
    height = h * 0.8 + 0.2 * h * fractal(size, 8, rng)
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 1200, 10, 100000))


def brick(size, p, rng) -> Result:
    nx = int(_num(p, "columns", 4, 1, 20))
    ny = int(_num(p, "rows", 10, 1, 60))
    joint = _num(p, "joint", 12, 0, 40) / 100 * size / ny
    h, ids = _grid_mask(
        size, nx, ny, joint, max(1.0, size / ny * 0.06), 0.5, rng, jitter=size / ny * 0.06
    )
    pick = _per_tile(ids, rng)
    c1, c2 = _hex(p.get("color"), "#9c4a32"), _hex(p.get("color2"), "#7a3a28")
    var = _num(p, "variation", 50, 0, 100) / 100
    brick_rgb = _mix(c1[None, None], c2[None, None], pick * var)
    grain = fractal(size, max(8, ny * 2), rng)
    brick_rgb = brick_rgb * (0.85 + 0.3 * grain[..., None])
    mortar = _hex(p.get("joint_color"), "#b8b0a2")[None, None] * (
        0.9 + 0.2 * noise(size, 96, rng)[..., None]
    )
    rgb = _mix(mortar, brick_rgb, h)
    height = h * (0.75 + 0.25 * grain)
    rough = 0.95 - 0.1 * h
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 900, 10, 100000))


def planks(size, p, rng) -> Result:
    """Flat-sawn boards: arched growth rings, fine fibres, thin dark joints."""
    count = int(_num(p, "planks", 5, 1, 30))
    segments = int(_num(p, "segments", 2, 1, 8))
    gap = _num(p, "gap", 0.8, 0, 20) / 100 * size / count
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5  # pixel centres
    v = x / size * count  # planks run vertically (along y)
    col = np.floor(v).astype(np.int64)
    offset = _per_tile(col, rng)
    u = (y / size + offset) * segments
    seg = np.floor(u).astype(np.int64)
    fu, fv = u - seg, v - col  # along / across the board, 0..1
    edge = np.minimum(
        np.minimum(fv, 1 - fv) * size / count, np.minimum(fu, 1 - fu) * size / segments
    )
    h = _smooth((edge - gap / 2) / max(1.0, size / count * 0.012))
    ids = (col % count) * 1009 + (seg % segments)
    # Per-board random values; the pattern uses only board-local
    # coordinates, so it continues across the texture's edges.
    uniq, inv = np.unique(ids, return_inverse=True)
    inv = inv.reshape(ids.shape)
    n = len(uniq)
    centre = (0.2 + 0.6 * rng.random(n))[inv]
    phase = (rng.random(n) * 10)[inv]
    tilt = ((rng.random(n) - 0.5) * 0.6)[inv]
    tone_b = rng.random(n)[inv]
    board_len = size / segments / (size / count)  # board length in widths
    density = 4 + 10 * _num(p, "grain", 50, 0, 100) / 100
    a = fv - centre + tilt * fu
    wobble = 0.04 * np.sin(fu * 6.28 * 1.3 + phase) + 0.02 * np.sin(fu * 6.28 * 3.1 + phase * 2)
    # Cathedral arches: rings are where (across^2 + along) is constant.
    r = np.abs(a + wobble) ** 1.6 * 4 + fu * board_len * 0.08 + phase
    ring = r * density
    t = ring - np.floor(ring)
    late = _smooth((t - 0.72) / 0.18) * (1 - _smooth((t - 0.95) / 0.05))  # thin dark late-wood band
    # Where rings get closer than a few pixels, fade them out instead of
    # letting them alias into moire.
    per_px = np.abs(np.gradient(ring, axis=1)) + np.abs(np.gradient(ring, axis=0))
    late = late * np.clip(1.6 - per_px * 6, 0, 1)
    fibre_grid = rng.random((64, 512)).astype(np.float32)
    fibres = _sample(fibre_grid, fv * 512 + phase * 37, fu * 6 + phase)  # long thin streaks
    light, dark = _hex(p.get("color"), "#c39a6b"), _hex(p.get("color2"), "#8a5a34")
    var = _num(p, "variation", 40, 0, 100) / 100
    streak_grid = rng.random((16, 64)).astype(np.float32)
    streaks = _sample(streak_grid, fv * 64 + phase * 11, fu * 2 + phase)  # broad colour bands
    mix_t = 0.5 * late + 0.4 * (fibres - 0.5) + 0.35 * (streaks - 0.5) + 0.2
    wood = _mix(light[None, None], dark[None, None], np.clip(mix_t, 0, 1))
    wood = wood * (1 + (tone_b[..., None] - 0.5) * 0.35 * var)
    joint_rgb = dark[None, None] * 0.45
    rgb = _mix(joint_rgb, wood, h)
    height = h * (0.92 + 0.06 * (1 - late) + 0.02 * fibres)
    gloss = _num(p, "gloss", 30, 0, 100) / 100
    rough = np.clip(0.75 - 0.4 * gloss + 0.12 * late + 0.1 * (1 - h), 0, 1)
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 1000, 10, 100000))


def concrete(size, p, rng) -> Result:
    base = _hex(p.get("color"), "#9a9792")
    blotch = fractal(size, 3, rng, 3)
    fine = fractal(size, 32, rng, 3)
    var = _num(p, "variation", 40, 0, 100) / 100
    lum = 1 + (blotch - 0.5) * 0.5 * var + (fine - 0.5) * 0.25
    pores_amount = _num(p, "pores", 30, 0, 100) / 100
    pores = (noise(size, max(8, size // 6), rng) > 1 - 0.08 * pores_amount).astype(np.float32)
    rgb = base[None, None] * lum[..., None] * (1 - 0.45 * pores[..., None])
    height = np.clip(0.6 + 0.3 * (fine - 0.5) - 0.5 * pores, 0, 1)
    rough = np.clip(0.85 + 0.1 * (blotch - 0.5), 0, 1)
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 2000, 10, 100000))


def _voronoi(size: int, cells: int, rng: np.random.Generator):
    """Periodic jittered-grid Voronoi: (distance to the border, cell id)."""
    pts = rng.random((cells, cells, 2)).astype(np.float32)
    y, x = np.mgrid[0:size, 0:size].astype(np.float32) + 0.5  # pixel centres
    gy, gx = y / size * cells, x / size * cells
    cy, cx = np.floor(gy).astype(np.int64), np.floor(gx).astype(np.int64)
    best = np.full((size, size), np.inf, np.float32)
    second = np.full((size, size), np.inf, np.float32)
    ids = np.zeros((size, size), np.int64)
    for oy in (-1, 0, 1):
        for ox in (-1, 0, 1):
            ny, nx = cy + oy, cx + ox
            p = pts[ny % cells, nx % cells]
            d = np.hypot(ny + p[..., 0] - gy, nx + p[..., 1] - gx)
            closer = d < best
            second = np.where(closer, best, np.minimum(second, d))
            ids = np.where(closer, (ny % cells) * cells + (nx % cells), ids)
            best = np.where(closer, d, best)
    return (second - best) * (size / cells) / 2, ids


def stone(size, p, rng) -> Result:
    cells = int(_num(p, "stones", 5, 2, 30))
    border, ids = _voronoi(size, cells, rng)
    border += (noise(size, cells * 6, rng) - 0.5) * size / cells * 0.12
    joint = _num(p, "joint", 6, 0, 30) / 100 * size / cells
    h = _smooth((border - joint / 2) / max(1.0, size / cells * 0.08))
    pick = _per_tile(ids, rng)
    c1, c2 = _hex(p.get("color"), "#a39a8a"), _hex(p.get("color2"), "#6f675c")
    var = _num(p, "variation", 60, 0, 100) / 100
    surf = fractal(size, cells * 4, rng)
    stone_rgb = _mix(c1[None, None], c2[None, None], pick * var) * (0.8 + 0.4 * surf[..., None])
    grout = _hex(p.get("joint_color"), "#5d5850")[None, None] * (
        0.9 + 0.2 * noise(size, 128, rng)[..., None]
    )
    rgb = _mix(grout, stone_rgb, h)
    dome = _smooth(border / (size / cells * 0.5))
    height = h * (0.6 + 0.25 * dome + 0.15 * surf)
    rough = 0.9 - 0.15 * h * surf
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 1500, 10, 100000))


def terrazzo(size, p, rng) -> Result:
    base = _hex(p.get("color"), "#e9e4da")
    chips = [
        _hex(c) for c in (p.get("chip_colors") or ["#8c8c8c", "#c9a27a", "#4f5b62", "#f2f0ea"])
    ][:6]
    density = _num(p, "density", 40, 0, 100) / 100
    chip_px = max(2.0, _num(p, "chip_size", 30, 1, 100) / 100 * size / 20)
    canvas = Image.new("RGB", (size, size), tuple(int(v) for v in base))
    mask = Image.new("L", (size, size), 0)
    draw, mdraw = ImageDraw.Draw(canvas), ImageDraw.Draw(mask)
    count = int(density * (size / chip_px) ** 2 * 0.35)
    for _ in range(count):
        cx, cy = rng.random(2) * size
        r = chip_px * (0.4 + rng.random() * 1.2)
        n = int(rng.integers(4, 8))
        ang = np.sort(rng.random(n) * 2 * np.pi)
        rad = r * (0.6 + 0.4 * rng.random(n))
        poly = np.stack([np.cos(ang) * rad, np.sin(ang) * rad], 1)
        color = tuple(
            int(v) for v in chips[int(rng.integers(len(chips)))] * (0.85 + 0.3 * rng.random())
        )
        # Draw wrapped copies so chips crossing an edge continue on the other side.
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                pts = [(float(x + cx + ox), float(y + cy + oy)) for x, y in poly]
                draw.polygon(pts, fill=color)
                mdraw.polygon(pts, fill=255)
    speck = (fractal(size, 48, rng) - 0.5) * 14
    rgb = np.asarray(canvas, np.float32) + speck[..., None]
    chip = np.asarray(mask, np.float32) / 255
    height = 0.7 + 0.05 * chip
    gloss = _num(p, "gloss", 60, 0, 100) / 100
    rough = np.clip(0.7 - 0.55 * gloss + 0.08 * chip, 0, 1)
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 800, 10, 100000))


def marble(size, p, rng) -> Result:
    """Veins from domain-warped ridged noise: they branch, fade and swirl."""
    base, vein = _hex(p.get("color"), "#eeebe5"), _hex(p.get("color2"), "#6b6660")
    y, x = (np.mgrid[0:size, 0:size].astype(np.float32) + 0.5) / size
    swirl = _num(p, "turbulence", 70, 0, 100) / 100
    cells = int(_num(p, "veins", 3, 1, 12))
    # Warp the coordinates by noise (twice) so veins meander like real stone.
    qx = _fbm(x, y, rng, 2, 4)
    qy = _fbm(x, y, rng, 2, 4)
    wx = x + swirl * 0.35 * (qx - 0.5)
    wy = y + swirl * 0.35 * (qy - 0.5)
    field = _fbm(wx, wy, rng, cells, 5)
    sharp = _num(p, "sharpness", 50, 0, 100) / 100
    ridge = 1 - np.abs(field - 0.5) * 2  # 1 on the vein line
    main = ridge ** (8 + 40 * sharp)
    fine_field = _fbm(wx * 1.0, wy * 1.0, rng, cells * 3, 4)
    fine = (1 - np.abs(fine_field - 0.5) * 2) ** (20 + 60 * sharp) * 0.5
    fade = _smooth((_fbm(x, y, rng, 3, 3) - 0.3) / 0.4)  # veins come and go
    veins = np.clip(main * (0.4 + 0.6 * fade) + fine * fade, 0, 1)
    haze = ridge**3 * 0.18
    cloud = _fbm(x, y, rng, 4, 4)
    body = base[None, None] * (0.94 + 0.09 * cloud[..., None])
    rgb = _mix(body, vein[None, None] * 0.5 + body * 0.5, haze)
    rgb = _mix(rgb, vein[None, None], veins * 0.9)
    gloss = _num(p, "gloss", 80, 0, 100) / 100
    rough = np.clip(0.6 - 0.55 * gloss + 0.05 * veins, 0, 1)
    height = 0.7 + 0.02 * cloud
    return Result(_color_image(rgb), height, rough, _num(p, "width_mm", 1200, 10, 100000))


GENERATORS = {
    "tiles": tiles,
    "brick": brick,
    "planks": planks,
    "concrete": concrete,
    "stone": stone,
    "terrazzo": terrazzo,
    "marble": marble,
}


def generate(kind: str, params: dict | None, size: int, job: Job = NO_JOB) -> Result:
    fn = GENERATORS.get(str(kind))
    if fn is None:
        raise GeneratorError(f"Unknown material type: {kind}")
    size = int(min(MAX_SIZE, max(MIN_SIZE, size)))
    params = params or {}
    rng = np.random.default_rng(int(_num(params, "seed", 1, 0, 2**31 - 1)))
    job.check()
    result = fn(size, params, rng)
    job.check()
    return result
