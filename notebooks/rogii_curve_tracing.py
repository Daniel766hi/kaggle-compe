# %% [markdown]
# # Tracing well-log curves: a small U-Net and a row-by-row curve tracker (ROGII 2)
#
# The task of [ROGII 2 – Wellbore Curve Tracing](https://www.kaggle.com/competitions/rogii-2-wellbore-curve-tracing):
# take a scanned paper well log (a strip about 1,500 px wide and up to 100,000+ px tall) and return
# every curve as a separate polyline. The score (Curve-PQ) matches predicted and annotated curves one to one
# inside 1,600-row windows, so **a curve has to come out as one line**, not as pixels.
#
# The pipeline has two steps, and each one is measured separately on batch 12 of the training data (held out):
#
# 1. **Segmentation.** Two U-Nets with a ResNet-34 encoder (from two training runs, maps averaged) predict
#    which pixels are curve ink. It is trained on
#    crops from 2,200 wells sampled *inside the evaluation zone*, the only place where the labels are complete
#    (training notebook: "Well-Log Curve Segmenter"). Unusually wide scans are shrunk to 1,700 px first.
#    A third network (same encoder) adds an 8-number vector per pixel, trained so that pixels of one curve are
#    close and different curves far apart; the tracker uses it, together with ink colour, to keep curves apart.
# 2. **Linking.** Well-log curves are almost always single-valued in depth, so instead of skeletonising we
#    walk the image row by row: each row is cut into runs of ink, open tracks claim the runs of the next
#    row by position, predicted direction and ink colour (Hungarian assignment, runs may be shared where
#    curves cross), and a wide run (a horizontal swing) sends the line out to the tip of the swing and back.
#    Fragments that continue each other are chained afterwards.
#
# This notebook runs inference on the test set: the GPU runs the network, CPU workers do the linking.
# Training and the validation runs are in `competitions/rogii/` of the companion repository.

# %%
import glob
import json
import subprocess
import os
import sys
import time
import zipfile
from multiprocessing import get_context

import numpy as np
import pandas as pd


def find(name, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in dirs or name in files:
            return os.path.join(d, name)
    return None


subprocess.run([sys.executable, "-m", "pip", "install", "-q", "segmentation-models-pytorch==0.5.0"], check=True)
CODE = os.path.dirname(find("curvetrace"))          # our private dataset: the package + the weights
sys.path.insert(0, CODE)
from curvetrace import data, link  # noqa: E402

TEST_ROOT = os.path.dirname(find("sample_submission.csv"))
def find_in(name, slug, root="/kaggle/input"):
    for d, dirs, files in os.walk(root):
        if name in files and slug in d:
            return os.path.join(d, name)
    return None


# two models from two training runs; their probability maps are averaged
WEIGHTS = [find_in("seg_r34.pt", "longer-training"), find_in("seg_r34.pt", "more-wells")]
ARCH, MAX_WIDTH = "smp:resnet34", 1700
EMB_WEIGHTS = find_in("seg_emb_r34.pt", "identity-model")   # ink + curve-identity model: its vectors only
print(WEIGHTS, EMB_WEIGHTS)
WORK = "/kaggle/tmp/masks"
os.makedirs(WORK, exist_ok=True)
images = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(TEST_ROOT, "**", "*.tif"), recursive=True)}
sample = pd.read_csv(os.path.join(TEST_ROOT, "sample_submission.csv"), dtype={"id": str})
print(f"{len(sample)} test wells, {len(images)} scans found")

# %% [markdown]
# ## Linking runs in worker processes
#
# The workers are started **before** the main process touches CUDA (a CUDA context does not survive `fork`).
# Each worker reads one thresholded mask from disk, links it into curves and deletes the mask.

# %%
THR = 128                      # threshold on the 0..255 probability
PARAMS = link.Params()


def link_one(args):
    iid, mask_path, img_path = args
    try:
        with np.load(mask_path) as d:
            mask = np.unpackbits(d["m"], axis=1, count=int(d["w"]))
            emb = None
            if "lin" in d:
                st = {"lin": d["lin"], "e": d["e"], "f": float(d["f"]), "w": int(d["sw"]), "scale": float(d["scale"])}
                ys, xs = np.nonzero(mask)
                emb = seg.emb_lookup(st, ys, xs)
        curves = link.mask_to_curves(mask, data.load_image(img_path), PARAMS, emb=emb)
        return iid, data.dumps(curves)
    except Exception as e:      # a failed well is still written, as []
        print(f"{iid}: {e!r}", flush=True)
        return iid, "[]"
    finally:
        if os.path.exists(mask_path):
            os.remove(mask_path)


from curvetrace import seg  # noqa: E402  (numpy helpers only; CUDA is first used after the fork)

pool = get_context("fork").Pool(max(1, os.cpu_count() - 1), maxtasksperchild=20)

# %% [markdown]
# ## Segmentation on the GPU, linking on the CPU

# %%
import torch  # noqa: E402

from curvetrace import seg  # noqa: E402

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
models = []
for w in WEIGHTS:
    m = seg.build_model(ARCH); m.load_state_dict(torch.load(w, map_location="cpu")); models.append(m.to(device).eval())
emb_model = None
if EMB_WEIGHTS:
    import segmentation_models_pytorch as smp
    emb_model = smp.Unet("resnet34", encoder_weights=None, in_channels=3, classes=9)
    emb_model.load_state_dict(torch.load(EMB_WEIGHTS, map_location="cpu")); emb_model.to(device).eval()

results, pending = {}, []
t0 = time.time()
for k, iid in enumerate(sample.id):
    if iid not in images:
        results[iid] = "[]"
        continue
    img = data.load_image(images[iid])
    prob = np.zeros(img.shape[:2], np.uint16)
    for m in models:
        prob += seg.predict(m, img, strip=2048, max_width=MAX_WIDTH)
    prob = (prob // len(models)).astype(np.uint8)
    path = os.path.join(WORK, f"{iid}.npz")
    extra = {}
    if emb_model is not None:
        _, st = seg.predict_emb(emb_model, img, strip=2048, max_width=MAX_WIDTH)
        extra = dict(lin=st["lin"], e=st["e"], f=st["f"], sw=st["w"], scale=st["scale"])
    np.savez(path, m=np.packbits(prob >= THR, axis=1), w=prob.shape[1], **extra)
    pending.append(pool.apply_async(link_one, ((iid, path, images[iid]),)))
    while sum(not r.ready() for r in pending) > 8:   # keep the disk queue short
        time.sleep(0.5)
    if k % 50 == 0:
        print(f"{k + 1}/{len(sample)} wells, {time.time() - t0:.0f}s", flush=True)
for r in pending:
    iid, curves = r.get()
    results[iid] = curves
pool.close()
print(f"done in {time.time() - t0:.0f}s")

# %% [markdown]
# ## Submission
#
# Whole-number coordinates, compact JSON and a zipped csv keep the file small.

# %%
sub = pd.DataFrame({"id": sample.id, "curves": [results.get(i, "[]") for i in sample.id]})
with zipfile.ZipFile("/kaggle/working/submission.csv.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("submission.csv", sub.to_csv(index=False))
n_curves = sub.curves.map(lambda c: len(json.loads(c)))
print(f"{(n_curves > 0).sum()}/{len(sub)} wells with curves, median {n_curves.median():.0f} curves per well")
