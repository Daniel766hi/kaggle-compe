# %% [markdown]
# # Training a curve segmenter for scanned well logs: more wells (ROGII 2)
#
# Third run. Starts from the weights of the longer run and trains on the first run's crops **plus** new crops
# from about 1,500 wells that the first run did not use. Same validation wells; everything else as before.
#
# Step one of a two-step pipeline for
# [ROGII 2 – Wellbore Curve Tracing](https://www.kaggle.com/competitions/rogii-2-wellbore-curve-tracing):
# a U-Net with an ImageNet ResNet-34 encoder predicts which pixels of a scan are curve ink. Step two, a row-by-row
# curve tracker, turns the mask into separate polylines (in the companion dataset `rogii-curvetrace`).
#
# * **Training data:** crops from wells of batches 1–11. Crops are sampled inside the evaluation zone, and the
#   loss counts only pixels inside the zone, because the annotation is complete only there.
# * **Validation:** 60 wells of batch 12 (never used for training), scored end to end with the competition's
#   `metric.py` after linking. These are the same 60 wells as in all earlier local experiments.

# %%
import glob
import json
import os
import subprocess
import sys
import time
from multiprocessing import get_context

import numpy as np
import pandas as pd

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "segmentation-models-pytorch==0.5.0"], check=True)


def find(name, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in dirs or name in files:
            return os.path.join(d, name)
    return None


CODE = os.path.dirname(find("curvetrace"))
sys.path.insert(0, CODE)
from curvetrace import data, link  # noqa: E402

TRAIN_ROOT = os.path.dirname(find("train_curves_b01.csv"))
TEST_ROOT = os.path.dirname(find("metric.py"))
sys.path.insert(0, TEST_ROOT)
OUT = "/kaggle/working"
VAL_IDS = [l.strip() for l in open(os.path.join(CODE, "val_ids.txt")) if l.strip()]

ARCH = "smp:resnet34"
CROP = 320
WELLS_PER_BATCH = 200
CROPS_PER_WELL = 10
STEPS = 36000
NEW_WELLS_PER_BATCH = 140
BATCH = 16
LR = 2e-4
SEED = 0
rng = np.random.default_rng(SEED)

# %% [markdown]
# ## Crops
#
# Every well is read once, in worker processes; each returns a few crops with a combined label
# (0 = outside the zone, 1 = background in the zone, 2 = curve). About two thirds of the crops are centred
# on annotated curve pixels, the rest anywhere in the zone.

# %%
zones = {}
for b in range(1, 12):
    f = os.path.join(TRAIN_ROOT, f"train_curves_b{b:02d}.csv")
    ids = []
    for chunk in pd.read_csv(f, dtype={"id": str}, usecols=["id", "zone"], chunksize=100):
        zones.update(zip(chunk.id, chunk.zone)); ids += list(chunk.id)
    print(f"b{b:02d}: {len(ids)} wells", flush=True)

paths = {}
for b in range(1, 12):
    for p in glob.glob(os.path.join(TRAIN_ROOT, "**", f"train_images_b{b:02d}", "*.tif"), recursive=True):
        paths[os.path.basename(p)[:-4]] = (b, p)
chosen = []
for b in range(1, 12):
    ids = sorted(i for i, (bb, _) in paths.items() if bb == b and i in zones)
    chosen += list(rng.choice(ids, size=min(WELLS_PER_BATCH, len(ids)), replace=False))
first_run = set(chosen)               # the wells behind the cached crops (same seed as the first run)
rng2 = np.random.default_rng(SEED + 1)
new_wells = []
for b in range(1, 12):
    ids = sorted(i for i, (bb, _) in paths.items() if bb == b and i in zones and i not in first_run)
    new_wells += list(rng2.choice(ids, size=min(NEW_WELLS_PER_BATCH, len(ids)), replace=False))
print(f"{len(new_wells)} new wells", flush=True)
print(f"{len(chosen)} training wells", flush=True)


def crops_for(args):
    iid, seed = args
    b, img_path = paths[iid]
    mask_path = img_path.replace("train_images_", "train_masks_")[:-4] + ".png"
    try:
        from curvetrace import seg
        im, m = data.load_image(img_path), data.load_mask(mask_path)
        x, y, v = seg.sample_crops(im, m, json.loads(zones[iid]), CROPS_PER_WELL, CROP, np.random.default_rng(seed))
        return x, (v * (1 + y)).astype(np.uint8)
    except Exception as e:
        print(iid, repr(e), flush=True)
        return None


CACHE = find("crops_X.npy")       # a crop cache saved by an earlier run of this notebook, if attached
t0 = time.time()
X = np.zeros((len(chosen) * CROPS_PER_WELL, CROP, CROP, 3), np.uint8)
L = np.zeros((len(chosen) * CROPS_PER_WELL, CROP, CROP), np.uint8)
n = 0
if CACHE:
    X0 = np.load(CACHE, mmap_mode="r"); L0 = np.load(CACHE.replace("crops_X", "crops_L"), mmap_mode="r")
    X = np.zeros((len(X0) + len(new_wells) * CROPS_PER_WELL, CROP, CROP, 3), np.uint8)
    L = np.zeros(X.shape[:3], np.uint8)
    X[:len(X0)], L[:len(X0)] = X0, L0; n = len(X0); del X0, L0
    with get_context("fork").Pool(4) as pool:
        for k, r in enumerate(pool.imap_unordered(crops_for, [(i, (SEED + 1) * 100000 + j) for j, i in enumerate(new_wells)])):
            if r is not None:
                X[n:n + len(r[0])], L[n:n + len(r[0])] = r; n += len(r[0])
            if k % 200 == 0:
                print(f"new {k}/{len(new_wells)} wells, {time.time() - t0:.0f}s", flush=True)
    X, L = X[:n], L[:n]
else:
    with get_context("fork").Pool(4) as pool:
        for k, r in enumerate(pool.imap_unordered(crops_for, [(i, SEED * 100000 + j) for j, i in enumerate(chosen)])):
            if r is not None:
                X[n:n + len(r[0])], L[n:n + len(r[0])] = r; n += len(r[0])
            if k % 200 == 0:
                print(f"{k}/{len(chosen)} wells, {time.time() - t0:.0f}s", flush=True)
    X, L = X[:n], L[:n]
    np.save(os.path.join(OUT, "crops_X.npy"), X); np.save(os.path.join(OUT, "crops_L.npy"), L)
print(f"{n} crops, curve share in zone {(L == 2).sum() / max(1, (L > 0).sum()):.3f}, {time.time() - t0:.0f}s")

# %% [markdown]
# ## Training

# %%
import segmentation_models_pytorch as smp  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

from curvetrace import seg  # noqa: E402

torch.manual_seed(SEED)
device = torch.device("cuda")
model = smp.Unet(ARCH[4:], encoder_weights=None, in_channels=3, classes=1)
def find_in(name, slug, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in files and slug in d:
            return os.path.join(d, name)
    return None


model.load_state_dict(torch.load(find_in("seg_r34.pt", "longer-training"), map_location="cpu"))  # longer run
model.to(device)
opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=LR, total_steps=STEPS, pct_start=0.05)
scaler = torch.amp.GradScaler()


def batch(idx):
    x = X[idx].astype(np.float32); lab = L[idx]
    if rng.random() < 0.5:
        x = x[..., rng.permutation(3)]
    x = np.clip(x * rng.uniform(0.75, 1.25, (len(idx), 1, 1, 3)) + rng.uniform(-30, 30, (len(idx), 1, 1, 1)), 0, 255)
    x = x.astype(np.float32)
    if rng.random() < 0.5:
        x, lab = x[:, :, ::-1], lab[:, :, ::-1]
    if rng.random() < 0.5:
        x, lab = x[:, ::-1], lab[:, ::-1]
    xt = torch.from_numpy(np.ascontiguousarray(x)).to(device).permute(0, 3, 1, 2).div_(127.5).sub_(1)
    lt = torch.from_numpy(np.ascontiguousarray(lab)).to(device)
    return xt, (lt == 2).float()[:, None], (lt > 0).float()[:, None]


model.train()
t0, run = time.time(), None
for step in range(1, STEPS + 1):
    xb, yb, vb = batch(rng.integers(0, len(X), BATCH))
    with torch.autocast("cuda"):
        logits = model(xb)
    loss = seg.loss_fn(logits.float(), yb, vb)
    opt.zero_grad(set_to_none=True)
    scaler.scale(loss).backward(); scaler.step(opt); scaler.update(); sched.step()
    run = loss.item() if run is None else 0.98 * run + 0.02 * loss.item()
    if step % 500 == 0:
        print(f"step {step} loss {run:.4f} {time.time() - t0:.0f}s", flush=True)
torch.save(model.state_dict(), os.path.join(OUT, "seg_r34.pt"))
del X, L

# %% [markdown]
# ## Validation on 60 wells of batch 12
#
# The same 60 wells as in every earlier experiment. The probability maps are saved (compressed) so that the
# linking can be tuned offline.

# %%
import metric  # noqa: E402

os.makedirs(os.path.join(OUT, "val_probs"), exist_ok=True)
val_paths = {i: p for i, (b, p) in paths.items() if i in set(VAL_IDS)}
if not val_paths:
    val_paths = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(TRAIN_ROOT, "**", "train_images_b12", "*.tif"), recursive=True)
                 if os.path.basename(p)[:-4] in set(VAL_IDS)}
model.eval()
t0 = time.time()
for iid in VAL_IDS:
    prob = seg.predict(model, data.load_image(val_paths[iid]), strip=2048)
    prob[prob < 8] = 0
    np.savez_compressed(os.path.join(OUT, "val_probs", f"{iid}.npz"), p=prob)
print(f"val inference {time.time() - t0:.0f}s", flush=True)


def link_val(iid):
    with np.load(os.path.join(OUT, "val_probs", f"{iid}.npz")) as d:
        mask = (d["p"] >= 128).astype(np.uint8)
    return iid, data.dumps(link.mask_to_curves(mask, data.load_image(val_paths[iid])))


with get_context("fork").Pool(4) as pool:
    res = dict(pool.imap_unordered(link_val, VAL_IDS))
sol = pd.read_csv(os.path.join(TRAIN_ROOT, "train_curves_b12.csv"), dtype={"id": str})
sol = sol[sol.id.isin(VAL_IDS)].reset_index(drop=True); sol["Usage"] = "Public"
sub = pd.DataFrame({"id": VAL_IDS, "curves": [res[i] for i in VAL_IDS]})
print(f"VALIDATION Curve-PQ on {len(sol)} wells: {metric.score(sol, sub, 'id'):.4f}")
per = metric.score_per_well(sol, sub, "id")
pd.DataFrame({"id": list(per), "score": list(per.values())}).to_csv(os.path.join(OUT, "val_per_well.csv"), index=False)
