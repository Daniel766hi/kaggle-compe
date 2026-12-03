# %% [markdown]
# # Curve ink + curve identity: a U-Net with an embedding head (ROGII 2)
#
# The earlier segmenter only says *whether* a pixel is curve ink. Turning that mask into separate curves is
# hardest where curves of the same colour cross, or where many curves run in a tight bundle. This model also
# outputs an 8-number vector per pixel, trained so that pixels of one curve get similar vectors and different
# curves distant ones (a discriminative loss). The curve tracker uses the vectors instead of ink colour when it
# decides which run of ink continues which curve, and when it joins fragments.
#
# * **Start:** the weights of the best earlier segmenter (ResNet-34 U-Net), with one output channel added per
#   vector component.
# * **Crops:** from the notebook "Crops with Per-Curve Labels" (2,200 wells of batches 1–11).
# * **Validation:** the same 60 wells of batch 12 as before, scored end to end with `metric.py`, with and
#   without the vectors, on the same masks.

# %%
import glob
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


def find_in(name, slug, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in files and slug in d:
            return os.path.join(d, name)
    return None


CODE = os.path.dirname(find("curvetrace"))
sys.path.insert(0, CODE)
from curvetrace import data, link  # noqa: E402

TRAIN_ROOT = os.path.dirname(find("train_curves_b01.csv"))
sys.path.insert(0, os.path.dirname(find("metric.py")))
OUT = "/kaggle/working"
VAL_IDS = [l.strip() for l in open(os.path.join(CODE, "val_ids.txt")) if l.strip()]
E, STEPS, BATCH, LR, LAMBDA, SEED = 8, 24000, 16, 2e-4, 1.0, 0
rng = np.random.default_rng(SEED)

X = np.load(find("icrops_X.npy"), mmap_mode="r")
L = np.load(find("icrops_L.npy"), mmap_mode="r")
ID = np.load(find("icrops_ID.npy"), mmap_mode="r")
X, L, ID = np.ascontiguousarray(X), np.ascontiguousarray(L), np.ascontiguousarray(ID)
# most crops hold a single curve; the "push apart" part of the loss needs two or more, so sample crops in
# proportion to the number of curves they contain (capped)
ncur = np.array([len(np.unique(i[(i > 0) & (i < 255)])) for i in ID])
w = 1.0 + np.minimum(ncur, 8)
w /= w.sum()
print(f"{len(X)} crops; crops with 2+ curves: {(ncur >= 2).mean():.2f}", flush=True)

# %% [markdown]
# ## Model: the earlier segmenter plus E vector channels

# %%
import segmentation_models_pytorch as smp  # noqa: E402
import torch  # noqa: E402

from curvetrace import seg  # noqa: E402

torch.manual_seed(SEED)
device = torch.device("cuda")
model = smp.Unet("resnet34", encoder_weights=None, in_channels=3, classes=1 + E)
old = torch.load(find_in("seg_r34.pt", "more-wells"), map_location="cpu")
head_w, head_b = old.pop("segmentation_head.0.weight"), old.pop("segmentation_head.0.bias")
missing = model.load_state_dict(old, strict=False)
with torch.no_grad():                    # keep the mask channel exactly as it was trained
    model.segmentation_head[0].weight[:1] = head_w
    model.segmentation_head[0].bias[:1] = head_b
print("not loaded:", missing.missing_keys)
model.to(device)
opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=1e-4)
sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=LR, total_steps=STEPS, pct_start=0.05)
scaler = torch.amp.GradScaler()


def batch(idx):
    x = X[idx].astype(np.float32); lab = L[idx]; ids = ID[idx]
    if rng.random() < 0.5:
        x = x[..., rng.permutation(3)]
    x = np.clip(x * rng.uniform(0.75, 1.25, (len(idx), 1, 1, 3)) + rng.uniform(-30, 30, (len(idx), 1, 1, 1)), 0, 255)
    x = x.astype(np.float32)
    if rng.random() < 0.5:
        x, lab, ids = x[:, :, ::-1], lab[:, :, ::-1], ids[:, :, ::-1]
    if rng.random() < 0.5:
        x, lab, ids = x[:, ::-1], lab[:, ::-1], ids[:, ::-1]
    xt = torch.from_numpy(np.ascontiguousarray(x)).to(device).permute(0, 3, 1, 2).div_(127.5).sub_(1)
    lt = torch.from_numpy(np.ascontiguousarray(lab)).to(device)
    it = torch.from_numpy(np.ascontiguousarray(ids)).to(device).long()
    return xt, (lt == 2).float()[:, None], (lt > 0).float()[:, None], it


model.train()
t0, run_s, run_e = time.time(), None, None
for step in range(1, STEPS + 1):
    xb, yb, vb, ib = batch(rng.choice(len(X), BATCH, p=w))
    with torch.autocast("cuda"):
        out = model(xb)
    out = out.float()
    ls = seg.loss_fn(out[:, :1], yb, vb)
    le = seg.disc_loss(out[:, 1:], ib)
    loss = ls + LAMBDA * le
    opt.zero_grad(set_to_none=True)
    scaler.scale(loss).backward(); scaler.step(opt); scaler.update(); sched.step()
    run_s = ls.item() if run_s is None else 0.98 * run_s + 0.02 * ls.item()
    run_e = le.item() if run_e is None else 0.98 * run_e + 0.02 * le.item()
    if step % 500 == 0:
        print(f"step {step} seg {run_s:.4f} emb {run_e:.4f} {time.time() - t0:.0f}s", flush=True)
torch.save(model.state_dict(), os.path.join(OUT, "seg_emb_r34.pt"))
del X, L, ID

# %% [markdown]
# ## Validation on the 60 wells of batch 12
#
# Each well is linked twice on the same mask: with the vectors and without them (ink colour, as before).
# The probability maps and the vectors are saved (compressed) for offline tuning.

# %%
import metric  # noqa: E402

val_paths = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(TRAIN_ROOT, "**", "train_images_b12", "*.tif"), recursive=True)
             if os.path.basename(p)[:-4] in set(VAL_IDS)}
os.makedirs(os.path.join(OUT, "val_emb"), exist_ok=True)
t0 = time.time()
for iid in VAL_IDS:
    prob, st = seg.predict_emb(model, data.load_image(val_paths[iid]), strip=2048, max_width=1700)
    prob[prob < 8] = 0
    np.savez_compressed(os.path.join(OUT, "val_emb", f"{iid}.npz"), p=prob, lin=st["lin"], e=st["e"],
                        f=st["f"], w=st["w"], scale=st["scale"])
print(f"val inference {time.time() - t0:.0f}s", flush=True)


def link_val(args):
    iid, use_emb = args
    with np.load(os.path.join(OUT, "val_emb", f"{iid}.npz")) as d:
        mask = (d["p"] >= 128).astype(np.uint8)
        st = {k: d[k] for k in ("lin", "e")}; st.update(f=float(d["f"]), w=int(d["w"]), scale=float(d["scale"]))
    emb = None
    if use_emb:
        ys, xs = np.nonzero(mask)
        emb = seg.emb_lookup(st, ys, xs)
    return iid, use_emb, data.dumps(link.mask_to_curves(mask, data.load_image(val_paths[iid]), emb=emb))


with get_context("fork").Pool(4) as pool:
    res = list(pool.imap_unordered(link_val, [(i, u) for i in VAL_IDS for u in (False, True)]))
sol = pd.read_csv(os.path.join(TRAIN_ROOT, "train_curves_b12.csv"), dtype={"id": str})
sol = sol[sol.id.isin(VAL_IDS)].reset_index(drop=True); sol["Usage"] = "Public"
for use_emb in (False, True):
    got = {i: c for i, u, c in res if u == use_emb}
    sub = pd.DataFrame({"id": VAL_IDS, "curves": [got[i] for i in VAL_IDS]})
    print(f"VALIDATION Curve-PQ on {len(sol)} wells, {'with' if use_emb else 'without'} vectors: "
          f"{metric.score(sol, sub, 'id'):.4f}")
