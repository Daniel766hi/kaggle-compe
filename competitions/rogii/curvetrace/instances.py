"""Per-curve (instance) labels from annotated polylines, for training an embedding head and for ceiling tests."""
from __future__ import annotations

import numpy as np


def _segments(curve):
    seg = []
    for q in list(curve) + [None]:
        if q is None:
            if len(seg) > 1:
                yield np.round(np.asarray(seg, np.float64)).astype(np.int32)
            seg = []
        else:
            seg.append(q)


def instance_ids(curves, shape, thickness: int = 3, y0: int = 0, x0: int = 0):
    """Draw every curve with its own id (1..K) into an image of `shape` whose top-left is (x0, y0) in source pixels.

    Returns (ids, overlap): ids is uint16 (0 = no curve); overlap marks pixels covered by two or more curves
    (there the id is one of them). Curves are drawn twice, forward and backward: pixels whose id differs
    between the two orders belong to more than one curve."""
    import cv2
    H, W = shape
    fwd = np.zeros((H, W), np.uint16)
    bwd = np.zeros((H, W), np.uint16)
    off = np.array([x0, y0], np.int32)
    for order, img in ((range(len(curves)), fwd), (range(len(curves) - 1, -1, -1), bwd)):
        for k in order:
            for s in _segments(curves[k]):
                s = s - off
                if s[:, 1].max() < 0 or s[:, 1].min() >= H:
                    continue
                # cv2 draws on int32 images only for this purpose; use a uint16 view through int32 copy per band
                cv2.polylines(img, [s.reshape(-1, 1, 2)], False, int(k + 1), thickness=thickness)
    return fwd, (fwd != bwd) & (fwd > 0)


def ideal_embeddings(mask: np.ndarray, curves, dim: int = 8, scale: float = 2.0, seed: int = 0):
    """Ceiling test: give every mask pixel the (random) vector of its annotated curve, in np.nonzero(mask) order.
    Pixels shared by two curves get the mean of both vectors, as a blended prediction would."""
    import cv2  # noqa: F401
    H, W = mask.shape
    rng = np.random.default_rng(seed)
    vec = rng.normal(size=(len(curves) + 1, dim)).astype(np.float32)
    vec /= np.linalg.norm(vec, axis=1, keepdims=True)
    vec *= scale
    vec[0] = 0
    out = np.zeros((int(mask.sum()), dim), np.float32)
    band = 8192
    k = 0
    for y in range(0, H, band):
        m = mask[y:y + band]
        n = int(m.sum())
        if n == 0:
            continue
        fwd, ov = instance_ids(curves, m.shape, thickness=3, y0=y)
        ys, xs = np.nonzero(m)
        bwd = np.where(ov, 0, fwd)
        e = vec[fwd[ys, xs]]
        # overlap pixels: mean of the two ids seen from both drawing orders
        if ov.any():
            fwd2, _ = instance_ids(curves[::-1], m.shape, thickness=3, y0=y)
            other = (len(curves) - fwd2.astype(np.int64)) + 1
            other[fwd2 == 0] = 0
            o = ov[ys, xs]
            e[o] = 0.5 * (vec[fwd[ys, xs][o]] + vec[other[ys, xs][o]])
        out[k:k + n] = e
        k += n
    return out
