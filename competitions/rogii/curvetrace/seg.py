"""A small U-Net that maps a scan to a curve-probability map. Small enough to train and run on CPU.

Training uses only pixels inside the evaluation zone (labels are complete only there).
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def _block(cin, cout):
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
        nn.Conv2d(cout, cout, 3, padding=1, bias=False), nn.BatchNorm2d(cout), nn.ReLU(inplace=True),
    )


class TinyUNet(nn.Module):
    def __init__(self, ch=(16, 32, 48, 64)):
        super().__init__()
        c1, c2, c3, c4 = ch
        self.e1, self.e2, self.e3, self.e4 = _block(3, c1), _block(c1, c2), _block(c2, c3), _block(c3, c4)
        self.d3, self.d2, self.d1 = _block(c4 + c3, c3), _block(c3 + c2, c2), _block(c2 + c1, c1)
        self.head = nn.Conv2d(c1, 1, 1)

    def forward(self, x):
        e1 = self.e1(x)
        e2 = self.e2(F.max_pool2d(e1, 2))
        e3 = self.e3(F.max_pool2d(e2, 2))
        e4 = self.e4(F.max_pool2d(e3, 2))
        up = lambda a, b: torch.cat([F.interpolate(a, size=b.shape[-2:], mode="nearest"), b], 1)
        d3 = self.d3(up(e4, e3))
        d2 = self.d2(up(d3, e2))
        d1 = self.d1(up(d2, e1))
        return self.head(d1)


def build_model(arch: str = "tiny") -> nn.Module:
    """"tiny" (our 0.3 M-parameter U-Net) or "smp:<encoder>" (segmentation_models_pytorch U-Net,
    e.g. "smp:resnet34"; ImageNet weights are loaded only when training starts from scratch)."""
    if arch == "tiny":
        return TinyUNet()
    if arch.startswith("smp:"):
        import segmentation_models_pytorch as smp
        return smp.Unet(arch[4:], encoder_weights=None, in_channels=3, classes=1)
    raise ValueError(arch)


def _resize_rows(a: np.ndarray, H: int, W: int, area: bool) -> np.ndarray:
    """cv2.resize to (H, W) in row blocks (cv2 refuses images taller than 32,767 rows)."""
    import cv2
    interp = cv2.INTER_AREA if area else cv2.INTER_LINEAR
    h = a.shape[0]
    block = 16384
    out = []
    for y0 in range(0, H, block):
        y1 = min(H, y0 + block)
        s0 = int(np.floor(y0 * h / H)); s1 = max(s0 + 1, min(h, int(np.ceil(y1 * h / H))))
        out.append(cv2.resize(np.ascontiguousarray(a[s0:s1]), (W, y1 - y0), interpolation=interp))
    return np.concatenate(out)


def to_tensor(rgb: np.ndarray) -> torch.Tensor:
    """(..., H, W, 3) uint8 -> (..., 3, H, W) float in [-1, 1]."""
    t = torch.from_numpy(np.ascontiguousarray(rgb)).float().div_(127.5).sub_(1.0)
    return t.movedim(-1, -3)


def sample_crops(image, mask, zone, n, size, rng, pos_frac=0.7):
    """n crops of size x size from inside the zone; most centred on annotated curve pixels."""
    H, W = mask.shape
    rects = [(max(0, int(x0)), max(0, int(y0)), min(W - 1, int(x1)), min(H - 1, int(y1))) for x0, y0, x1, y1 in zone]
    rects = [r for r in rects if r[2] > r[0] and r[3] > r[1]]
    area = np.array([(r[2] - r[0]) * (r[3] - r[1]) for r in rects], float)
    zm = np.zeros((H, W), bool)
    for x0, y0, x1, y1 in rects:
        zm[y0:y1 + 1, x0:x1 + 1] = True
    pys, pxs = np.nonzero(mask & zm) if mask.any() else (np.array([]), np.array([]))
    imgs, msks, vals = [], [], []
    h = size // 2
    for _ in range(n):
        if len(pys) and rng.random() < pos_frac:
            k = rng.integers(len(pys)); cy, cx = pys[k], pxs[k]
        else:
            x0, y0, x1, y1 = rects[rng.choice(len(rects), p=area / area.sum())]
            cy, cx = rng.integers(y0, y1 + 1), rng.integers(x0, x1 + 1)
        cy += rng.integers(-h // 2, h // 2 + 1); cx += rng.integers(-h // 2, h // 2 + 1)
        y0 = int(np.clip(cy - h, 0, max(0, H - size))); x0 = int(np.clip(cx - h, 0, max(0, W - size)))
        sl = (slice(y0, y0 + size), slice(x0, x0 + size))
        im, m, v = image[sl], mask[sl], zm[sl]
        if im.shape[:2] != (size, size):  # tiny image: pad
            ph, pw = size - im.shape[0], size - im.shape[1]
            im = np.pad(im, ((0, ph), (0, pw), (0, 0)), constant_values=255)
            m = np.pad(m, ((0, ph), (0, pw))); v = np.pad(v, ((0, ph), (0, pw)))
        imgs.append(im); msks.append(m); vals.append(v)
    return np.stack(imgs), np.stack(msks).astype(np.uint8), np.stack(vals).astype(np.uint8)


def loss_fn(logits, target, valid, pos_weight=3.0):
    bce = F.binary_cross_entropy_with_logits(logits, target, reduction="none",
                                             pos_weight=torch.tensor(pos_weight))
    bce = (bce * valid).sum() / valid.sum().clamp(min=1)
    p = torch.sigmoid(logits) * valid
    t = target * valid
    dice = 1 - (2 * (p * t).sum() + 1) / (p.sum() + t.sum() + 1)
    return bce + dice


@torch.no_grad()
def predict(model, image: np.ndarray, strip=1024, overlap=32, batch=1, mult=32, max_width=0) -> np.ndarray:
    """Probability map (uint8, 0..255) for a whole scan, processed in row strips.
    max_width > 0: scans wider than this are shrunk to that width first (the model was trained on typical
    scans, ~1,100-1,700 px wide) and the probability map is scaled back to the original size."""
    if max_width and image.shape[1] > max_width:
        H0, W0 = image.shape[:2]
        f = max_width / W0
        small = _resize_rows(image, max(1, round(H0 * f)), max_width, area=True)
        return _resize_rows(predict(model, small, strip, overlap, batch, mult, 0), H0, W0, area=False)
    model.eval()
    dev = next(model.parameters()).device
    H, W, _ = image.shape
    Wp = (W + mult - 1) // mult * mult
    out = np.zeros((H, W), np.uint8)
    y = 0
    while y < H:
        y0 = max(0, y - overlap); y1 = min(H, y + strip + overlap)
        chunk = image[y0:y1]
        hp = (chunk.shape[0] + mult - 1) // mult * mult
        chunk = np.pad(chunk, ((0, hp - chunk.shape[0]), (0, Wp - W), (0, 0)), constant_values=255)
        x = to_tensor(chunk)[None].to(dev)
        with torch.autocast(dev.type, enabled=dev.type == "cuda"):
            logits = model(x)
        prob = torch.sigmoid(logits.float())[0, 0].cpu().numpy()
        a = y - y0
        b = a + min(strip, H - y)
        out[y:y + (b - a)] = (prob[a:b, :W] * 255).astype(np.uint8)
        y += strip
    return out
