"""Turn a binary curve mask into separate polylines (one per curve).

Well-log curves are almost always single-valued in depth: inside a track a curve has one x per row,
except for horizontal swings. So instead of skeletonising, we walk the image row by row:

* every row is cut into *runs* (consecutive mask pixels); a run is one curve, or several curves that
  touch there (a crossing);
* open *tracks* claim the runs of the next row by overlap, predicted position and ink colour
  (one-to-one first, Hungarian; a run can then be shared when two curves cross);
* a run nobody claims starts a new track; a track without a run for ``max_gap`` rows ends;
* a wide run (a horizontal swing) contributes its far end, so the polyline goes out to the tip
  of the swing and back instead of cutting through its middle;
* afterwards, fragments that continue each other (start just below where another ended, close in x
  and colour) are chained, and depth-disjoint fragments are packed into curves with ``None`` gaps so
  that no well exceeds the 300-curve limit.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

MAX_CURVES = 300


def row_runs(mask: np.ndarray):
    """All horizontal runs of a 0/1 mask: arrays y, x0, x1 (inclusive), sorted by y then x."""
    m = mask.astype(np.int8, copy=False)
    pad = np.zeros((m.shape[0], 1), np.int8)
    d = np.diff(np.hstack([pad, m, pad]), axis=1)
    ys, xs = np.nonzero(d == 1)
    ye, xe = np.nonzero(d == -1)
    return ys, xs, xe - 1


@dataclass
class Track:
    x0: float
    x1: float
    y: int
    color: np.ndarray
    pts: list = field(default_factory=list)
    vel: float = 0.0
    rows: int = 0
    lx: float = -1.0        # x of the last emitted point
    shared: int = 0         # consecutive rows this track has shared its run with another track
    ended: bool = False

    @property
    def c(self):
        return 0.5 * (self.x0 + self.x1)


@dataclass
class Params:
    tol: int = 3            # x tolerance (px) when matching a run to a track
    max_gap: int = 8        # rows a track may go without a run
    wide: int = 6           # a run wider than this (px) is a horizontal swing
    w_color: float = 0.15   # weight of the colour distance (0..441) in the matching cost
    min_rows: int = 20      # drop tracks supported by fewer rows ...
    min_extent: int = 40    # ... unless their polyline is at least this long
    chain_gap: int = 1000   # rows between the end of one fragment and the start of the next
    chain_dx: float = 100.0  # px
    chain_color: float = 500.0  # (colour check effectively off; measured better)
    simplify: float = 1.0   # Douglas-Peucker tolerance in px
    max_shared: int = 1000  # two tracks on the same run this long are duplicates: keep the longer
    max_active: int = 300   # safety: never keep more open tracks than this (the shortest are ended)
    layers: bool = False    # split the mask by ink colour and track each colour separately (tried: worse, see README)
    layer_k: int = 10       # k-means clusters before merging
    layer_angle: float = 14.0  # merge colour clusters closer than this (degrees)
    layer_min: float = 0.02    # a colour must hold this share of ink pixels to get its own layer
    neutral_angle: float = 20.0  # ink this close to grey (degrees) is one "neutral" layer, never split by hue
    min_len: float = 700.0  # drop fragments whose polyline is shorter than this (px)
    redundant: float = 0.6  # drop a fragment if this share of it lies within `rad` px of longer ones
    rad: int = 3
    # per-curve embeddings (a model head trained so that pixels of one curve have similar vectors)
    emb_split: float = 1e9  # (off: splitting measured worse) cut a run where the vector jumps by more than this between neighbouring pixels
    w_emb: float = 16.0     # weight of the vector distance in the matching cost (px per unit)
    chain_emb: float = 1e9  # (off: restricting chaining by vectors measured worse) chain two fragments only if their vectors are closer than this
    emb_with_color: bool = True  # with vectors, also keep the ink colour in the matching cost


def _emit(tr: Track, x0, x1, y, p: Params):
    ref = tr.lx if tr.lx >= 0 else tr.c
    if x1 - x0 + 1 > p.wide:
        # horizontal swing: go to the end farther from where we were, then come back
        near, far = (x0, x1) if abs(x0 - ref) <= abs(x1 - ref) else (x1, x0)
        tr.pts.append((near, y))
        tr.pts.append((far, y))
    else:
        tr.pts.append((0.5 * (x0 + x1), y))
    tr.lx = tr.pts[-1][0]


def split_runs(ys, xs, xe, emb: np.ndarray, thr: float):
    """Cut runs where the per-pixel vector jumps (two touching curves), and average the vector over each piece.
    `emb` holds one row per mask pixel in np.nonzero order, which is the order of the runs' pixels."""
    n = xe - xs + 1
    starts = np.concatenate([[0], np.cumsum(n)[:-1]])
    jump = np.linalg.norm(emb[1:] - emb[:-1], axis=1) > thr
    is_start = np.zeros(len(emb), bool); is_start[starts] = True
    cut = np.flatnonzero(jump) + 1
    cut = cut[~is_start[cut]]
    new_starts = np.union1d(starts, cut)
    parent = np.searchsorted(starts, new_starts, side="right") - 1
    ends = np.concatenate([new_starts[1:], [len(emb)]])
    x0 = xs[parent] + (new_starts - starts[parent])
    x1 = x0 + (ends - new_starts) - 1
    means = np.add.reduceat(emb, new_starts, axis=0) / (ends - new_starts)[:, None]
    return ys[parent], x0, x1, means.astype(np.float32)


def track_mask(mask: np.ndarray, image: np.ndarray | None = None, p: Params | None = None, emb=None):
    """Return a list of tracks (each a list of (x, y) points and a mean colour, or a mean vector if `emb`)."""
    p = p or Params()
    ys, xs, xe = row_runs(mask)
    w_feat = p.w_color
    if emb is not None:
        ys, xs, xe, cols = split_runs(ys, xs, xe, emb, p.emb_split)
        w_feat = p.w_emb
        if p.emb_with_color and image is not None:
            # keep the ink colour as well: append it, scaled so that its weight stays p.w_color
            col = image[ys, ((xs + xe) // 2)].astype(np.float32) * (p.w_color / max(p.w_emb, 1e-6))
            cols = np.concatenate([cols, col], axis=1)
    elif image is not None:
        cols = image[ys, ((xs + xe) // 2)].astype(np.float32)
    else:
        cols = np.zeros((len(ys), 3), np.float32)
    bounds = np.searchsorted(ys, np.arange(mask.shape[0] + 1))
    active: list[Track] = []
    done: list[Track] = []
    for y in range(mask.shape[0]):
        a, b = bounds[y], bounds[y + 1]
        # end stale tracks
        keep = []
        for t in active:
            (keep if y - t.y <= p.max_gap else done).append(t)
        active = keep
        if a == b:
            continue
        rx0, rx1, rc = xs[a:b], xe[a:b], cols[a:b]
        nr, nt = b - a, len(active)
        claimed = np.zeros(nr, bool)
        if nt:
            tx0 = np.array([t.x0 for t in active]); tx1 = np.array([t.x1 for t in active])
            gap = np.array([y - t.y for t in active])
            tol = p.tol + gap[:, None]
            ov = (rx0[None, :] <= tx1[:, None] + tol) & (rx1[None, :] >= tx0[:, None] - tol)
            if ov.any():
                pred = np.array([t.c + t.vel * (y - t.y) for t in active])
                rcen = 0.5 * (rx0 + rx1)
                # distance from the prediction to the run (0 inside the run)
                dx = np.maximum(0, np.maximum(rx0[None, :] - pred[:, None], pred[:, None] - rx1[None, :]))
                tcol = np.stack([t.color for t in active])
                dc = np.linalg.norm(tcol[:, None, :] - rc[None, :, :], axis=2)
                cost = np.where(ov, dx + w_feat * dc, 1e6)
                ti, ri = linear_sum_assignment(cost)
                assigned = {}
                for i, j in zip(ti, ri):
                    if cost[i, j] < 1e6:
                        assigned[i] = j
                # tracks left over may share a run (crossing)
                for i in range(nt):
                    if i not in assigned and ov[i].any():
                        assigned[i] = int(np.argmin(cost[i]))
                nshare = np.bincount(list(assigned.values()), minlength=nr)
                for i, j in assigned.items():
                    t = active[i]
                    x0, x1 = rx0[j], rx1[j]
                    _emit(t, x0, x1, y, p)
                    if x1 - x0 + 1 <= p.wide:
                        t.vel = 0.5 * t.vel + 0.5 * (0.5 * (x0 + x1) - t.c) / max(1, y - t.y)
                    else:
                        t.vel = 0.0
                    # after a swing the track keeps the whole run as its span, so that the return
                    # stroke on the next rows (anywhere along the swing) still continues this track
                    t.x0, t.x1 = x0, x1
                    t.y = y
                    t.rows += 1
                    if nshare[j] == 1:
                        t.color = 0.9 * t.color + 0.1 * rc[j]
                        t.shared = 0
                    else:
                        t.shared += 1
                    claimed[j] = True
                # duplicates: tracks that have followed the same run for max_shared rows
                if (nshare > 1).any():
                    groups = {}
                    for i, j in assigned.items():
                        if nshare[j] > 1 and active[i].shared >= p.max_shared:
                            groups.setdefault(j, []).append(i)
                    for j, idx in groups.items():
                        if len(idx) < 2:
                            continue
                        idx.sort(key=lambda i: -active[i].rows)
                        for i in idx[1:]:
                            t = active[i]
                            cut = y - t.shared
                            t.pts = [q for q in t.pts if q[1] <= cut]
                            t.ended = True
                    if groups:
                        done.extend(t for t in active if t.ended)
                        active = [t for t in active if not t.ended]
        if len(active) > p.max_active:
            active.sort(key=lambda t: -t.rows)
            done.extend(active[p.max_active:]); active = active[:p.max_active]
        for j in np.nonzero(~claimed)[0]:
            t = Track(rx0[j], rx1[j], y, rc[j].copy())
            _emit(t, rx0[j], rx1[j], y, p)
            t.rows = 1
            active.append(t)
    done.extend(active)
    out = []
    for t in done:
        if len(t.pts) < 2:
            continue
        pts = np.asarray(t.pts, np.float32)
        ext = np.abs(np.diff(pts, axis=0)).sum()
        if t.rows < p.min_rows and ext < p.min_extent:
            continue
        out.append(t)
    return out


def _dp(pts: np.ndarray, eps: float) -> np.ndarray:
    """Douglas-Peucker on an (n, 2) array (iterative)."""
    n = len(pts)
    if n < 3 or eps <= 0:
        return pts
    keep = np.zeros(n, bool); keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        seg = pts[i + 1:j]
        ab = b - a
        L = np.hypot(*ab)
        if L == 0:
            d = np.hypot(*(seg - a).T)
        else:
            d = np.abs(ab[0] * (seg[:, 1] - a[1]) - ab[1] * (seg[:, 0] - a[0])) / L
        k = int(np.argmax(d))
        if d[k] > eps:
            m = i + 1 + k
            keep[m] = True
            stack += [(i, m), (m, j)]
    return pts[keep]


def chain(tracks, p: Params, feat_limit: float | None = None):
    """Chain fragments that continue each other; returns list of curves, each a list of point arrays."""
    items = sorted(tracks, key=lambda t: t.pts[0][1])
    starts = [(t.pts[0][1], t.pts[0][0], t.color) for t in items]
    sys_ = np.array([s[0] for s in starts], np.float64)
    used = [False] * len(items)
    curves = []
    for i, t in enumerate(items):
        if used[i]:
            continue
        used[i] = True
        parts = [t]
        cur = t
        while True:
            ey, ex = cur.pts[-1][1], cur.pts[-1][0]
            best, bc = None, 1e9
            lo = int(np.searchsorted(sys_, ey, side="right"))
            hi = int(np.searchsorted(sys_, ey + p.chain_gap, side="right"))
            for j in range(max(lo, i + 1), hi):
                sy, sx, sc = starts[j]
                if used[j]:
                    continue
                dx = abs(sx - ex)
                dcol = np.linalg.norm(sc - cur.color)
                if dx <= p.chain_dx and dcol <= (p.chain_color if feat_limit is None else feat_limit):
                    c = dx + 0.2 * dcol + 0.3 * (sy - ey)
                    if c < bc:
                        best, bc = j, c
            if best is None:
                break
            used[best] = True
            cur = items[best]
            parts.append(cur)
        curves.append(parts)
    return curves


def _split_long(s: np.ndarray, limit: float = 1_600_000.0):
    """Split one polyline part into consecutive parts of at most `limit` px (the per-part length limit)."""
    if len(s) < 2:
        return [s]
    cs = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(s, axis=0).T))])
    if cs[-1] <= limit:
        return [s]
    cut = np.searchsorted(cs, np.arange(limit, cs[-1], limit))
    b = [0] + [int(c) for c in cut if 0 < c < len(s) - 1] + [len(s) - 1]
    return [s[i:j + 1] for i, j in zip(b[:-1], b[1:]) if j > i]  # neighbours share the cut point


MAX_POINTS = 4_500_000  # the limit is 5,000,000 per well; keep a margin
MAX_LENGTH = 1_800_000  # one curve may be at most 2,000,000 px long


def to_polylines(curves, p: Params):
    """List of curves -> JSON-ready lists with None between non-joined parts; at most MAX_CURVES."""
    raw = [[np.asarray(t.pts, np.float32) for t in parts] for parts in curves]
    eps = p.simplify
    while True:
        polys = [[_dp(s, eps) for s in segs] for segs in raw]
        if sum(len(s) + 1 for segs in polys for s in segs) <= MAX_POINTS:
            break
        eps *= 2
    if len(polys) > MAX_CURVES:
        # Pack curves that are far apart in depth (> one 1600-row scoring window) into one curve with
        # None gaps: they never share a window, so matching is unaffected. Heap first-fit by start depth.
        import heapq
        spans = [(min(s[:, 1].min() for s in segs), max(s[:, 1].max() for s in segs)) for segs in polys]
        order = sorted(range(len(polys)), key=lambda k: spans[k][0])
        plen = [sum(float(np.hypot(*np.diff(s, axis=0).T).sum()) for s in segs) for segs in polys]
        slots, slen, heap = [], [], []  # heap of (last hi, slot index); slen: path length per slot
        for k in order:
            lo, hi = spans[k]
            if heap and heap[0][0] < lo - 1600 and slen[heap[0][1]] + plen[k] < MAX_LENGTH:
                _, si = heapq.heappop(heap)
                slots[si].extend(polys[k]); slen[si] += plen[k]
            else:
                si = len(slots); slots.append(list(polys[k])); slen.append(plen[k])
            heapq.heappush(heap, (hi, si))
        if len(slots) > MAX_CURVES:  # still too many: keep the longest
            slots.sort(key=lambda segs: -sum(np.abs(np.diff(s, axis=0)).sum() for s in segs))
            slots = slots[:MAX_CURVES]
        polys = slots
    out = []
    for segs in polys:
        c = []
        segs = [piece for s in segs for piece in _split_long(s)]
        for k, s in enumerate(segs):
            if k:
                c.append(None)
            c.extend([[int(round(x)), int(round(y))] for x, y in s])
        out.append(c)
    return out


def _resample(pts: np.ndarray) -> np.ndarray:
    """Points every ~1 px along a polyline (integer pixel coordinates)."""
    if len(pts) < 2:
        return pts.astype(np.int64)
    seg = np.hypot(*np.diff(pts, axis=0).T)
    n = np.maximum(1, np.ceil(seg).astype(int))
    t = np.concatenate([np.linspace(0, 1, k, endpoint=False) for k in n] + [[1.0]])
    idx = np.concatenate([np.full(k, i) for i, k in enumerate(n)] + [[len(seg) - 1]])
    out = pts[idx] + (pts[np.minimum(idx + 1, len(pts) - 1)] - pts[idx]) * t[:, None]
    return np.rint(out).astype(np.int64)


def prune(tracks, shape, p: Params):
    """Drop short fragments and fragments that mostly repeat longer ones (they would score as spurious)."""
    items = []
    for t in tracks:
        r = _resample(np.asarray(t.pts, np.float32))
        if len(r) >= max(2, p.min_len):
            items.append((len(r), t, r))
    items.sort(key=lambda z: -z[0])
    H, W = shape
    claimed = np.zeros((H, W), bool)
    keep = []
    for _, t, r in items:
        x = np.clip(r[:, 0], 0, W - 1); y = np.clip(r[:, 1], 0, H - 1)
        if claimed[y, x].mean() >= p.redundant:
            continue
        keep.append(t)
        for dy in range(-p.rad, p.rad + 1):
            for dx in range(-p.rad, p.rad + 1):
                claimed[np.clip(y + dy, 0, H - 1), np.clip(x + dx, 0, W - 1)] = True
    return keep


def _ink_dirs(cols: np.ndarray):
    """Direction of ink colours away from paper white (unit vectors) and their strength."""
    d = 255.0 - cols.astype(np.float32)
    n = np.linalg.norm(d, axis=1)
    return d / np.maximum(n, 1e-3)[:, None], n


def color_labels(mask: np.ndarray, image: np.ndarray, p: Params, seed: int = 0):
    """Label every mask pixel with an ink colour (0..K-1). Returns (ys, xs, labels, K)."""
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return ys, xs, np.zeros(0, np.int64), 0
    u, n = _ink_dirs(image[ys, xs])
    rng = np.random.default_rng(seed)
    grey = np.ones(3, np.float32) / np.sqrt(3)
    neutral = (u @ grey) >= np.cos(np.deg2rad(p.neutral_angle))
    strong = np.nonzero((n > 80) & ~neutral)[0]
    if len(strong) < 50:
        return ys, xs, np.zeros(len(ys), np.int64), 1
    u = u.copy(); u[neutral] = 0  # neutral pixels are labelled separately below
    sample = u[rng.choice(strong, size=min(60000, len(strong)), replace=False)]
    # spherical k-means
    k = min(p.layer_k, len(sample))
    C = sample[rng.choice(len(sample), k, replace=False)]
    for _ in range(25):
        lab = np.argmax(sample @ C.T, axis=1)
        for j in range(k):
            m = lab == j
            if m.any():
                v = sample[m].mean(0); C[j] = v / max(np.linalg.norm(v), 1e-6)
    lab = np.argmax(sample @ C.T, axis=1)
    share = np.bincount(lab, minlength=k) / len(lab)
    # merge close directions (largest first), drop tiny clusters into their nearest neighbour
    order = np.argsort(-share)
    cos_t = np.cos(np.deg2rad(p.layer_angle))
    centers, weights = [], []
    for j in order:
        if share[j] == 0:
            continue
        if centers:
            sims = np.array([C[j] @ c for c in centers])
            i = int(np.argmax(sims))
            if sims[i] >= cos_t or share[j] < p.layer_min:
                w = weights[i] + share[j]
                v = centers[i] * weights[i] + C[j] * share[j]
                centers[i] = v / np.linalg.norm(v); weights[i] = w
                continue
        centers.append(C[j].copy()); weights.append(share[j])
    centers = np.stack(centers)
    lab = np.argmax(u @ centers.T, axis=1)
    lab[neutral] = len(centers)            # the neutral layer
    # one label per horizontal run (from its strongest-ink pixel): edges of a line take the core's colour
    starts = np.flatnonzero(np.r_[True, (ys[1:] != ys[:-1]) | (xs[1:] != xs[:-1] + 1)])
    run_id = np.cumsum(np.isin(np.arange(len(ys)), starts)) - 1
    best = np.zeros(len(starts), np.int64)
    order = np.lexsort((-n, run_id))           # within each run, strongest first
    first = np.r_[True, run_id[order][1:] != run_id[order][:-1]]
    best[run_id[order][first]] = order[first]
    return ys, xs, lab[best[run_id]], len(centers) + 1


def mask_to_curves(mask, image=None, p: Params | None = None, log=None, emb=None):
    """mask -> curves. `emb` (optional): one vector per mask pixel, in np.nonzero(mask) order."""
    import time
    p = p or Params()
    t = time.time()
    if p.layers and image is not None:
        ys, xs, lab, K = color_labels(mask, image, p)
        tracks = []
        for j in range(K):
            sub = np.zeros(mask.shape, np.uint8)
            sel = lab == j
            sub[ys[sel], xs[sel]] = 1
            tracks += track_mask(sub, image, p)
        if log:
            log(f"layers={K}")
    elif emb is not None:
        tracks = track_mask(mask, image, p, emb=emb)
    else:
        tracks = track_mask(mask, image, p)
    n0 = len(tracks)
    tracks = prune(tracks, mask.shape, p)
    if log:
        log(f"pruned {n0} -> {len(tracks)}")
    if log:
        log(f"tracks={len(tracks)} track_s={time.time()-t:.0f}")
    return to_polylines(chain(tracks, p, feat_limit=p.chain_emb if emb is not None else None), p)
