"""Loading scans, masks and annotations (one well at a time; the images are huge)."""
from __future__ import annotations

import json
import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


def find(name, root):
    for d, dirs, files in os.walk(root):
        if name in dirs or name in files:
            return os.path.join(d, name)
    return None


def load_image(path) -> np.ndarray:
    """RGB uint8 (the scans are RGBA)."""
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"))


def load_mask(path) -> np.ndarray:
    with Image.open(path) as im:
        m = np.asarray(im)
    if m.ndim == 3:
        m = m[..., 0]
    return (m > 0).astype(np.uint8)


def parse_curves(cell):
    return json.loads(cell) if isinstance(cell, str) and cell else []


def zone_mask(zone, shape) -> np.ndarray:
    """Boolean image of the evaluation zone (union of rectangles)."""
    z = np.zeros(shape[:2], bool)
    for x0, y0, x1, y1 in zone:
        z[max(0, int(y0)):int(np.ceil(y1)) + 1, max(0, int(x0)):int(np.ceil(x1)) + 1] = True
    return z


def dumps(curves) -> str:
    return json.dumps(curves, separators=(",", ":"))
