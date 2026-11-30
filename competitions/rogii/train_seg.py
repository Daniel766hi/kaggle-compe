"""Train the curve segmenter on crops from training wells (any batch but b12, which is validation).

python -I train_seg.py --data DIR --imgs DIR --masks DIR --out model.pt [--steps 3000]
--imgs/--masks are searched recursively for <id>.tif / <id>.png; annotations come from train_curves_bXX.csv in --data.
"""
import argparse
import glob
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import torch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from curvetrace import data, seg  # noqa: E402


def build_cache(a, rng):
    imgs = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(a.imgs, "**", "*.tif"), recursive=True)}
    msks = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(a.masks, "**", "*.png"), recursive=True)}
    zones = {}
    for f in glob.glob(os.path.join(a.data, "train_curves_b*.csv")):
        if f.endswith("b12.csv"):
            continue
        for chunk in pd.read_csv(f, dtype={"id": str}, usecols=["id", "zone"], chunksize=200):
            zones.update(zip(chunk.id, chunk.zone))
    ids = sorted(set(imgs) & set(msks) & set(zones))
    print(f"training wells: {len(ids)}", flush=True)
    X, Y, V = [], [], []
    for i in ids:
        im, m = data.load_image(imgs[i]), data.load_mask(msks[i])
        x, y, v = seg.sample_crops(im, m, json.loads(zones[i]), a.per_well, a.size, rng)
        X.append(x); Y.append(y); V.append(v)
    return np.concatenate(X), np.concatenate(Y), np.concatenate(V)


def augment(x, rng):
    """Colour jitter and channel shuffles: the scans differ mostly in colours and paper."""
    x = x.astype(np.float32)
    if rng.random() < 0.5:
        x = x[..., rng.permutation(3)]
    gain = rng.uniform(0.8, 1.2, size=(len(x), 1, 1, 3)); bias = rng.uniform(-25, 25, size=(len(x), 1, 1, 1))
    return np.clip(x * gain + bias, 0, 255).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True); ap.add_argument("--imgs", required=True)
    ap.add_argument("--masks", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--steps", type=int, default=3000); ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--size", type=int, default=256); ap.add_argument("--per_well", type=int, default=120)
    ap.add_argument("--lr", type=float, default=2e-3); ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed); torch.manual_seed(a.seed)
    t0 = time.time()
    X, Y, V = build_cache(a, rng)
    print(f"crops {X.shape}, positive share {Y.mean():.3f}, cache {time.time()-t0:.0f}s", flush=True)
    model = seg.TinyUNet()
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.steps, pct_start=0.1)
    model.train(); run = 0.0
    for step in range(1, a.steps + 1):
        idx = rng.integers(0, len(X), a.batch)
        xb, yb, vb = augment(X[idx], rng), Y[idx], V[idx]
        if rng.random() < 0.5:  # mirror left-right (curves keep their shape)
            xb, yb, vb = xb[:, :, ::-1], yb[:, :, ::-1], vb[:, :, ::-1]
        logits = model(seg.to_tensor(xb))
        loss = seg.loss_fn(logits, torch.from_numpy(yb.copy()).float()[:, None], torch.from_numpy(vb.copy()).float()[:, None])
        opt.zero_grad(); loss.backward(); opt.step(); sched.step()
        run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
        if step % 100 == 0:
            print(f"step {step} loss {run:.4f} {time.time()-t0:.0f}s", flush=True)
    torch.save(model.state_dict(), a.out)
    print("saved", a.out)


if __name__ == "__main__":
    main()
