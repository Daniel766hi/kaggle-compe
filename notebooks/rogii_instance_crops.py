# %% [markdown]
# # Crops with per-curve labels for well-log curve tracing (ROGII 2)
#
# Builds the training crops for a model that, besides "is this pixel curve ink?", also predicts *which curve*
# a pixel belongs to (an embedding per pixel). The labels come from the annotated polylines: every curve is
# drawn with its own id. Pixels where two curves overlap, and pixels outside the evaluation zone, are marked as
# "ignore" (255). This notebook needs no GPU; its output is read by the training notebook.

# %%
import glob
import json
import os
import sys
import time
from multiprocessing import get_context

import numpy as np
import pandas as pd


def find(name, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in dirs or name in files:
            return os.path.join(d, name)
    return None


CODE = os.path.dirname(find("curvetrace"))
sys.path.insert(0, CODE)
from curvetrace import data, instances, seg  # noqa: E402

TRAIN_ROOT = os.path.dirname(find("train_curves_b01.csv"))
OUT = "/kaggle/working"
CROP, WELLS_PER_BATCH, CROPS_PER_WELL, SEED = 320, 200, 10, 3
rng = np.random.default_rng(SEED)

paths = {}
for b in range(1, 12):
    for p in glob.glob(os.path.join(TRAIN_ROOT, "**", f"train_images_b{b:02d}", "*.tif"), recursive=True):
        paths[os.path.basename(p)[:-4]] = (b, p)
chosen = []
for b in range(1, 12):
    ids = sorted(i for i, (bb, _) in paths.items() if bb == b)
    chosen += list(rng.choice(ids, size=min(WELLS_PER_BATCH, len(ids)), replace=False))
want = set(chosen)
ann = {}
for b in range(1, 12):
    f = os.path.join(TRAIN_ROOT, f"train_curves_b{b:02d}.csv")
    for chunk in pd.read_csv(f, dtype={"id": str}, chunksize=50):
        for r in chunk.itertuples():
            if r.id in want:
                ann[r.id] = (r.curves, r.zone)
    print(f"b{b:02d} read, {len(ann)} wells so far", flush=True)
chosen = [i for i in chosen if i in ann]
print(f"{len(chosen)} wells", flush=True)

# %% [markdown]
# ## Crops and labels
#
# `L`: 0 outside the zone, 1 background in the zone, 2 curve ink. `ID`: 0 no curve, 1..254 curve id within the
# crop, 255 ignore (two curves overlap, or outside the zone).

# %%


def crops_for(args):
    iid, s = args
    b, img_path = paths[iid]
    mask_path = img_path.replace("train_images_", "train_masks_")[:-4] + ".png"
    try:
        curves, zone = json.loads(ann[iid][0]), json.loads(ann[iid][1])
        im, m = data.load_image(img_path), data.load_mask(mask_path)
        x, y, v, xy = seg.sample_crops(im, m, zone, CROPS_PER_WELL, CROP, np.random.default_rng(s), return_xy=True)
        ids_out = np.zeros(y.shape, np.uint8)
        for k, (y0, x0) in enumerate(xy):
            h, w = min(CROP, m.shape[0] - y0), min(CROP, m.shape[1] - x0)
            ids, ov = instances.instance_ids(curves, (h, w), thickness=3, y0=y0, x0=x0)
            lab = np.zeros((CROP, CROP), np.int64); lab[:h, :w] = ids
            ovp = np.zeros((CROP, CROP), bool); ovp[:h, :w] = ov
            u, inv = np.unique(lab, return_inverse=True)        # renumber the curves seen in this crop: 1..k
            lab = inv.reshape(lab.shape)
            lab = np.where(lab > 254, 255, lab)
            out = np.where(y[k] > 0, lab, 0)                    # ids only on ink pixels
            out[(y[k] > 0) & (out == 0)] = 255                  # ink not matched to a polyline
            out[ovp & (y[k] > 0)] = 255                         # two curves
            out[v[k] == 0] = 255                                # outside the zone
            ids_out[k] = out
        return x, (v * (1 + y)).astype(np.uint8), ids_out
    except Exception as e:
        print(iid, repr(e), flush=True)
        return None


n = 0
X = np.zeros((len(chosen) * CROPS_PER_WELL, CROP, CROP, 3), np.uint8)
L = np.zeros(X.shape[:3], np.uint8)
ID = np.zeros(X.shape[:3], np.uint8)
t0 = time.time()
with get_context("fork").Pool(4) as pool:
    for k, r in enumerate(pool.imap_unordered(crops_for, [(i, SEED * 100000 + j) for j, i in enumerate(chosen)])):
        if r is not None:
            m = len(r[0]); X[n:n + m], L[n:n + m], ID[n:n + m] = r; n += m
        if k % 200 == 0:
            print(f"{k}/{len(chosen)} wells, {time.time() - t0:.0f}s", flush=True)
X, L, ID = X[:n], L[:n], ID[:n]
ok = (ID > 0) & (ID < 255)
print(f"{n} crops; ink pixels with a usable curve id: {ok.sum() / max(1, (L == 2).sum()):.3f}; "
      f"curves per crop (median): {np.median([len(np.unique(i[(i > 0) & (i < 255)])) for i in ID[:2000]]):.0f}")
np.save(os.path.join(OUT, "icrops_X.npy"), X)
np.save(os.path.join(OUT, "icrops_L.npy"), L)
np.save(os.path.join(OUT, "icrops_ID.npy"), ID)
