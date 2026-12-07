"""Finding material swatches on a catalogue page or screenshot.

Catalogue pages show each material as a filled rectangle on a plain
background, with its code and name printed underneath. The swatches are found
as large, nearly rectangular regions that differ from the background, either
in colour. The colour is averaged over a few pixels first, so JPEG noise on
the page does not count but dark wood on a dark page still does.

Pure numpy, no SciPy or OpenCV: the page is small (a 72 dpi catalogue page is
about 600 x 720 pixels), so a run-length connected-component pass is quick.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

COLOR_DIFF = 7.0  # 0-255, away from the background colour
MIN_FILL = 0.82  # region pixels / bounding box: rectangles only
MIN_SIDE_FRACTION = 0.075  # of the page's shorter side
MAX_AREA_FRACTION = 0.75  # larger means a full-page photo, not a swatch
MAX_ASPECT = 8.0
TIGHT_FILL = 0.9
ERODE = 3  # pixels


@dataclass
class Box:
    x0: int
    y0: int
    x1: int  # exclusive
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    def as_list(self) -> list[int]:
        return [self.x0, self.y0, self.width, self.height]


def _box_mean(arr: np.ndarray, radius: int) -> np.ndarray:
    """Mean over a (2r+1)^2 window, edges clamped, via summed-area tables."""
    pad = np.pad(arr, radius + 1, mode="edge").astype(np.float64)
    sat = pad.cumsum(0).cumsum(1)
    k = 2 * radius + 1
    total = sat[k:, k:] - sat[:-k, k:] - sat[k:, :-k] + sat[:-k, :-k]
    h, w = arr.shape
    return (total / (k * k))[:h, :w]


def background_color(rgb: np.ndarray) -> np.ndarray:
    """The page colour: the median of a thin frame around the edge."""
    h, w = rgb.shape[:2]
    m = max(2, min(h, w) // 50)
    frame = np.concatenate(
        [
            rgb[:m].reshape(-1, 3),
            rgb[-m:].reshape(-1, 3),
            rgb[:, :m].reshape(-1, 3),
            rgb[:, -m:].reshape(-1, 3),
        ]
    )
    return np.median(frame, axis=0)


def foreground(rgb: np.ndarray) -> np.ndarray:
    """True where the page shows something other than its plain background."""
    arr = rgb.astype(np.float32)
    bg = background_color(arr)
    # Colour difference of the local mean, so JPEG noise on the page doesn't count.
    smooth = np.stack([_box_mean(arr[..., c], 1) for c in range(3)], axis=2)
    diff = np.abs(smooth - bg).max(axis=2)
    return diff > COLOR_DIFF


def _runs(row: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    padded = np.concatenate(([False], row, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return edges[0::2], edges[1::2]


def components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """8-connected regions of a boolean mask as (x0, y0, x1, y1, pixels)."""
    parent: list[int] = []
    stats: list[list[int]] = []  # x0, y0, x1, y1, count per run root

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev: list[tuple[int, int, int]] = []  # start, end, run id
    for y in range(mask.shape[0]):
        starts, ends = _runs(mask[y])
        cur = []
        j = 0
        for s, e in zip(starts.tolist(), ends.tolist(), strict=True):
            rid = len(parent)
            parent.append(rid)
            stats.append([s, y, e, y + 1, e - s])
            while j < len(prev) and prev[j][1] < s:  # previous runs ending left of this one
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e:
                a, b = find(rid), find(prev[k][2])
                if a != b:
                    parent[b] = a
                k += 1
            cur.append((s, e, rid))
        prev = cur

    merged: dict[int, list[int]] = {}
    for i, st in enumerate(stats):
        root = find(i)
        m = merged.get(root)
        if m is None:
            merged[root] = list(st)
        else:
            m[0] = min(m[0], st[0])
            m[1] = min(m[1], st[1])
            m[2] = max(m[2], st[2])
            m[3] = max(m[3], st[3])
            m[4] += st[4]
    return [tuple(v) for v in merged.values()]  # type: ignore[misc]


def _tighten(mask: np.ndarray, box: Box) -> Box:
    """Trims what the region picked up beside the swatch (its printed label,
    a stray icon): rows, then columns, that are not almost completely filled."""
    for _ in range(2):
        sub = mask[box.y0 : box.y1, box.x0 : box.x1]
        rows = np.flatnonzero(sub.mean(axis=1) > TIGHT_FILL)
        if len(rows) == 0:
            return box
        box = Box(box.x0, box.y0 + int(rows[0]), box.x1, box.y0 + int(rows[-1]) + 1)
        sub = mask[box.y0 : box.y1, box.x0 : box.x1]
        cols = np.flatnonzero(sub.mean(axis=0) > TIGHT_FILL)
        if len(cols) == 0:
            return box
        box = Box(box.x0 + int(cols[0]), box.y0, box.x0 + int(cols[-1]) + 1, box.y1)
    return box


def find_swatches(rgb: np.ndarray, inset: int = 2) -> list[Box]:
    """Rectangular material swatches, in reading order (top to bottom, left to right)."""
    h, w = rgb.shape[:2]
    mask = foreground(rgb)
    # Erosion: printed text and thin lines vanish, so a swatch's label does not
    # join it to its neighbours; the boxes are grown back by the same amount.
    core = _box_mean(mask.astype(np.float32), ERODE) > 0.999
    min_side = max(16, int(min(h, w) * MIN_SIDE_FRACTION))
    found = []
    for x0, y0, x1, y1, _count in components(core):
        x0, y0, x1, y1 = (
            max(0, x0 - ERODE),
            max(0, y0 - ERODE),
            min(w, x1 + ERODE),
            min(h, y1 + ERODE),
        )
        bw, bh = x1 - x0, y1 - y0
        if bw < min_side or bh < min_side:
            continue
        if bw * bh > MAX_AREA_FRACTION * w * h or max(bw, bh) / min(bw, bh) > MAX_ASPECT:
            continue
        if mask[y0:y1, x0:x1].mean() < MIN_FILL:
            continue
        box = _tighten(mask, Box(x0, y0, x1, y1))
        if box.width > 2 * inset + 8 and box.height > 2 * inset + 8:
            found.append(
                Box(
                    int(box.x0) + inset,
                    int(box.y0) + inset,
                    int(box.x1) - inset,
                    int(box.y1) - inset,
                )
            )
    return reading_order(found)


def reading_order(boxes: list[Box]) -> list[Box]:
    """Groups boxes into rows (by overlapping height), then sorts each row left to right."""
    rows: list[list[Box]] = []
    for box in sorted(boxes, key=lambda b: b.y0):
        for row in rows:
            top = min(b.y0 for b in row)
            bottom = max(b.y1 for b in row)
            overlap = min(bottom, box.y1) - max(top, box.y0)
            if overlap > 0.5 * min(box.height, bottom - top):
                row.append(box)
                break
        else:
            rows.append([box])
    return [b for row in rows for b in sorted(row, key=lambda b: b.x0)]
