"""Seamless tiling that works on the whole material, and repeat-free textures.

Three tools, used by the processing steps in :mod:`imaging`:

* :func:`even_lighting` removes slow brightness and colour drifts (a lit
  corner, vignetting, a shadow across the photo). Without it every repeat of
  a tile shows the same light and dark patch, which the eye reads as a grid
  even when the edges themselves match.
* :func:`make_tileable` makes opposite edges continue into each other by
  cutting through the texture along the path where the two edges look most
  alike (a "minimum error boundary cut", as in image quilting), then
  feathering that path by a few pixels. The join follows the pattern (grain,
  grout, stone borders) instead of being a straight blend, so it is hard to
  find. The result is a little smaller than the input (by the overlap).
* :func:`synthesize` builds a larger texture from pieces of the source,
  placed so their borders match and stitched along cuts, then made tileable.
  The repeat becomes 2-3x larger and the obvious repeats disappear.

Everything works per channel on float32 arrays with NumPy, so 4K-8K images
fit in memory and run in seconds.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter

from ..jobs import NO_JOB, Job

FEATHER_PX = 6  # softening on each side of a cut


# ----------------------------------------------------------------- helpers


def to_array(img: Image.Image) -> tuple[np.ndarray, str]:
    """HxWxC float32 array (C = 1, 3 or 4) and the PIL mode to rebuild."""
    mode = img.mode if img.mode in ("L", "RGB", "RGBA") else "RGB"
    arr = np.asarray(img.convert(mode), dtype=np.float32)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    return arr, mode


def from_array(arr: np.ndarray, mode: str) -> Image.Image:
    out = np.clip(arr + 0.5, 0, 255).astype(np.uint8)
    if mode == "L":
        out = out[:, :, 0]
    return Image.fromarray(out, mode)


def _luma(arr: np.ndarray) -> np.ndarray:
    if arr.shape[2] >= 3:
        return arr[:, :, 0] * 0.299 + arr[:, :, 1] * 0.587 + arr[:, :, 2] * 0.114
    return arr[:, :, 0]


def _blur(arr2d: np.ndarray, radius: float) -> np.ndarray:
    """Gaussian blur of a 2-D float array; large radii on a reduced copy."""
    h, w = arr2d.shape
    factor = max(1, int(radius // 8))
    small = Image.fromarray(arr2d.astype(np.float32), "F")
    if factor > 1:
        small = small.resize((max(4, w // factor), max(4, h // factor)), Image.Resampling.BOX)
    pad = int(min(radius / factor * 3, min(small.size) - 1))
    a = np.pad(np.asarray(small, dtype=np.float32), pad, mode="reflect")
    lo, hi = float(a.min()), float(a.max())
    scale = 255.0 / (hi - lo) if hi > lo else 1.0
    # Pillow's Gaussian blur works on 8-bit images: blur a 16x finer version
    # in two halves to keep precision (coarse + residual).
    coarse = Image.fromarray(((a - lo) * scale).astype(np.uint8), "L")
    blurred = np.asarray(coarse.filter(ImageFilter.GaussianBlur(radius / factor)), np.float32)
    blurred = blurred / scale + lo
    if pad:
        blurred = blurred[pad:-pad, pad:-pad]
    if factor > 1:
        blurred = np.asarray(
            Image.fromarray(blurred, "F").resize((w, h), Image.Resampling.BICUBIC), np.float32
        )
    return blurred


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


# ----------------------------------------------------------- even lighting


def even_lighting(arr: np.ndarray, strength: float = 0.6) -> np.ndarray:
    """Removes slow light and colour drifts across the image (0..1 strength).

    Each channel is divided by its own very blurred copy (about a sixth of
    the image wide) and multiplied by its mean: fine detail and the pattern
    stay, the large-scale gradient goes.
    """
    if strength <= 0:
        return arr
    h, w, c = arr.shape
    radius = max(4.0, min(h, w) / 6.0)
    out = arr.copy()
    for i in range(min(c, 3)):  # alpha untouched
        band = out[:, :, i]
        low = np.maximum(_blur(band, radius), 1.0)
        gain = (float(band.mean()) / low) ** strength
        band *= gain
    return out


def reduce_spots(arr: np.ndarray, strength: float = 0.5, in_place: bool = False) -> np.ndarray:
    """Tones down stand-out marks (a knot, a stain) that make repeats obvious.

    Medium-scale details much brighter or darker than usual are compressed
    toward the typical range; fine texture is left alone.
    """
    if strength <= 0:
        return arr
    h, w, c = arr.shape
    size = min(h, w)
    fine, coarse = max(1.0, size / 100), max(3.0, size / 6)
    lum = _luma(arr)
    band = _blur(lum, fine) - _blur(lum, coarse)
    limit = 1.5 * float(band.std()) + 1e-3
    squashed = limit * np.tanh(band / limit)
    delta = (squashed - band) * strength
    out = arr if in_place else arr.copy()
    for i in range(min(c, 3)):
        out[:, :, i] += delta
    return out


# ----------------------------------------------------------- min-cut seams


def _min_cut(cost: np.ndarray, closed: bool = False) -> np.ndarray:
    """Cheapest top-to-bottom path through cost (rows x cols): a column per row.

    closed: the path must end in the column it started in (needed when the
    band itself wraps around, so the cut joins up with itself).
    """
    rows, cols = cost.shape
    acc = cost.astype(np.float64).copy()
    back = np.zeros((rows, cols), dtype=np.int8)
    big = np.inf
    start = int(np.argmin(cost[0])) if closed else -1
    if closed:
        acc[0, :] = big
        acc[0, start] = cost[0, start]
    for r in range(1, rows):
        prev = acc[r - 1]
        left = np.concatenate(([big], prev[:-1]))
        right = np.concatenate((prev[1:], [big]))
        stack = np.stack([left, prev, right])
        choice = np.argmin(stack, axis=0)
        acc[r] += stack[choice, np.arange(cols)]
        back[r] = choice - 1
    path = np.empty(rows, dtype=np.int64)
    path[-1] = start if closed and np.isfinite(acc[-1, start]) else int(np.argmin(acc[-1]))
    for r in range(rows - 1, 0, -1):
        path[r - 1] = path[r] + back[r, path[r]]
    return path


def _cut_mask(path: np.ndarray, width: int, feather: int = FEATHER_PX) -> np.ndarray:
    """rows x width weights: 0 left of the path, 1 right of it, soft near it."""
    cols = np.arange(width, dtype=np.float32)[None, :]
    dist = cols - path[:, None].astype(np.float32)
    return _smoothstep(dist / max(1, 2 * feather) + 0.5)


def _cost(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Where a and b differ (colour and edges), slightly smoothed."""
    diff = ((a - b) ** 2).sum(axis=2)
    ga, gb = np.gradient(_luma(a)), np.gradient(_luma(b))
    diff += 0.5 * ((ga[0] - gb[0]) ** 2 + (ga[1] - gb[1]) ** 2)
    return _blur(diff, 1.5) if min(diff.shape) > 8 else diff


def _tile_horizontally(arr: np.ndarray, overlap: int, closed: bool) -> np.ndarray:
    """Width shrinks by overlap; the right edge continues into the left edge.

    The output starts with the image's right strip, crossing over into its
    left strip along the cheapest cut. Its last column is the column just
    before that right strip in the source, so tile N's right edge flows into
    tile N+1's left edge exactly like neighbouring source pixels.
    """
    h, w, _ = arr.shape
    right, left = arr[:, w - overlap :], arr[:, :overlap]
    path = _min_cut(_cost(right, left), closed=closed)
    mask = _cut_mask(path, overlap)[:, :, None]
    # Two bands: detail switches sharply at the cut (no ghosting), while
    # overall tone and colour fade across the whole overlap (no step in
    # brightness along the cut).
    ramp = _smoothstep(np.linspace(0.0, 1.0, overlap, dtype=np.float32))[None, :, None]
    radius = max(2.0, overlap / 6)
    band = np.empty_like(right)
    for i in range(arr.shape[2]):
        r, lf = right[:, :, i], left[:, :, i]
        r_low, l_low = _blur(r, radius), _blur(lf, radius)
        m, g = mask[:, :, 0], ramp[:, :, 0]
        band[:, :, i] = (r_low * (1 - g) + l_low * g) + ((r - r_low) * (1 - m) + (lf - l_low) * m)
    return np.concatenate([band, arr[:, overlap : w - overlap]], axis=1)


def make_tileable(
    arr: np.ndarray, overlap: float = 0.15, job: Job = NO_JOB, pixels: tuple[int, int] | None = None
) -> np.ndarray:
    """Seamless in both directions with min-cut joins (see module notes).

    overlap: fraction of the size used for the joins (the result is that
    much smaller); pixels: the overlap as (x, y) pixels instead.
    """
    h, w, _ = arr.shape
    if w < 16 or h < 16:
        return arr
    ox, oy = pixels or (round(w * overlap), round(h * overlap))
    ox = int(np.clip(ox, 4, w // 3))
    oy = int(np.clip(oy, 4, h // 3))
    out = _tile_horizontally(arr, ox, closed=False)
    job.check()
    # Vertical pass on the transposed image; this band wraps horizontally
    # now, so its cut must close on itself.
    out = _tile_horizontally(out.transpose(1, 0, 2), oy, closed=True).transpose(1, 0, 2)
    return np.ascontiguousarray(out)


# ------------------------------------------------------------ synthesis


def synthesize(
    arr: np.ndarray,
    factor: float = 2.0,
    seed: int = 1,
    job: Job = NO_JOB,
    span: tuple[float, float] = (0.0, 1.0),
    max_side: int = 8192,
) -> np.ndarray:
    """A larger, repeat-free texture made from pieces of the source.

    Patches about a quarter of the source wide are placed in rows; each one
    is picked among random candidates for how well it matches the patches
    already placed (left and above), then stitched in along min-error cuts.
    The result is made tileable at the end.
    """
    h, w, c = arr.shape
    rng = np.random.default_rng(seed)
    patch = int(np.clip(min(h, w) // 3, 24, 768))
    ov = max(4, patch // 4)
    step = patch - ov
    target_w = min(max_side, int(w * factor))
    target_h = min(max_side, int(h * factor))
    # make_tileable trims its overlap off again: build that much extra.
    jx, jy = max(8, target_w // 8), max(8, target_h // 8)
    out_w, out_h = target_w + jx, target_h + jy
    nx = max(1, (out_w - ov) // step + 1)
    ny = max(1, (out_h - ov) // step + 1)
    canvas = np.zeros((ov + ny * step, ov + nx * step, c), dtype=np.float32)
    candidates = 48
    max_y, max_x = h - patch, w - patch
    if max_y < 1 or max_x < 1:
        return arr
    # How often each area of the source was used: reusing the same piece
    # again and again is exactly the repetition we want to avoid.
    cells = 8
    used = np.zeros((cells, cells), dtype=np.float64)
    # Matching on a quarter-resolution copy of the overlaps is plenty to rank
    # candidates, and four times faster.
    total = nx * ny
    for gy in range(ny):
        for gx in range(nx):
            job.check()
            y0, x0 = gy * step, gx * step
            ys = rng.integers(0, max_y + 1, candidates)
            xs = rng.integers(0, max_x + 1, candidates)
            if gx == 0 and gy == 0:
                pick = 0
            else:
                errs = np.zeros(candidates, dtype=np.float64)
                for k in range(candidates):
                    cand = arr[ys[k] : ys[k] + patch : 2, xs[k] : xs[k] + patch : 2]
                    if gx > 0:
                        have = canvas[y0 : y0 + patch : 2, x0 : x0 + ov : 2]
                        errs[k] += ((cand[:, : have.shape[1]] - have) ** 2).sum()
                    if gy > 0:
                        have = canvas[y0 : y0 + ov : 2, x0 : x0 + patch : 2]
                        errs[k] += ((cand[: have.shape[0]] - have) ** 2).sum()
                # Random among the best few: closest match every time would
                # reuse the same patches and bring the repetition back.
                cy = np.minimum(cells - 1, (ys + patch // 2) * cells // h)
                cx = np.minimum(cells - 1, (xs + patch // 2) * cells // w)
                errs *= 1.0 + 0.35 * used[cy, cx]
                best = np.argsort(errs)[: max(3, candidates // 10)]
                pick = int(rng.choice(best))
            used[
                min(cells - 1, (ys[pick] + patch // 2) * cells // h),
                min(cells - 1, (xs[pick] + patch // 2) * cells // w),
            ] += 1
            piece = arr[ys[pick] : ys[pick] + patch, xs[pick] : xs[pick] + patch].copy()
            weight = np.ones((patch, patch), dtype=np.float32)
            if gx > 0:
                have = canvas[y0 : y0 + patch, x0 : x0 + ov]
                path = _min_cut(_cost(have, piece[:, :ov]))
                weight[:, :ov] *= _cut_mask(path, ov, feather=2)
            if gy > 0:
                have = canvas[y0 : y0 + ov, x0 : x0 + patch]
                path = _min_cut(_cost(have.transpose(1, 0, 2), piece[:ov].transpose(1, 0, 2)))
                weight[:ov, :] *= _cut_mask(path, ov, feather=2).T
            region = canvas[y0 : y0 + patch, x0 : x0 + patch]
            wgt = weight[:, :, None]
            canvas[y0 : y0 + patch, x0 : x0 + patch] = region * (1 - wgt) + piece * wgt
            done = gy * nx + gx + 1
            job.progress(span[0] + (span[1] - span[0]) * 0.9 * done / total, "no-repeat texture")
    canvas = canvas[:out_h, :out_w]
    return make_tileable(canvas, job=job, pixels=(jx, jy))
