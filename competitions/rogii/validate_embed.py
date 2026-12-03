"""Validate the ink + curve-identity model on the validation wells: link every well with and without the vectors.

python -I validate_embed.py --model seg_emb_r34.pt --data DIR --imgs DIR --ids val_ids.txt --cache DIR [--mask_cache DIR]
The network output (probability + sparse vectors) is cached per well, so linking can be re-tuned cheaply.
--mask_cache: use another model's probability maps (.npy) for the mask, and this model only for the vectors.
"""
import argparse
import glob
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from curvetrace import data, link, seg  # noqa: E402

A = None


def load_store(path):
    with np.load(path) as d:
        st = {k: d[k] for k in ("lin", "e")}
        st.update(f=float(d["f"]), w=int(d["w"]), scale=float(d["scale"]))
        return d["p"], st


def link_one(args):
    iid, use_emb, img_path = args
    prob, st = load_store(os.path.join(A.cache, f"{iid}.npz"))
    if A.mask_cache:
        prob = np.load(os.path.join(A.mask_cache, f"{iid}.npy"), mmap_mode="r")
    mask = (np.asarray(prob) >= A.thr).astype(np.uint8)
    p = link.Params()
    for kv in A.set:
        k, v = kv.split("="); setattr(p, k, type(getattr(p, k))(v))
    emb = None
    if use_emb:
        ys, xs = np.nonzero(mask)
        emb = seg.emb_lookup(st, ys, xs) * A.emb_gain
    return iid, use_emb, data.dumps(link.mask_to_curves(mask, data.load_image(img_path), p, emb=emb))


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--data", required=True); ap.add_argument("--imgs", required=True)
    ap.add_argument("--ids", required=True); ap.add_argument("--cache", required=True); ap.add_argument("--mask_cache")
    ap.add_argument("--thr", type=int, default=128); ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=4); ap.add_argument("--set", nargs="*", default=[])
    ap.add_argument("--emb_gain", type=float, default=1.0, help="multiply the vectors (their scale vs. the linker weights)")
    ap.add_argument("--modes", default="0,1", help="0 = without vectors, 1 = with")
    A = ap.parse_args()
    imgs = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(A.imgs, "**", "*.tif"), recursive=True)}
    ids = [l.strip() for l in open(A.ids) if l.strip()]
    os.makedirs(A.cache, exist_ok=True)
    todo = [i for i in ids if not os.path.exists(os.path.join(A.cache, f"{i}.npz"))]
    if todo:
        import segmentation_models_pytorch as smp
        import torch
        torch.set_num_threads(A.threads)
        model = smp.Unet("resnet34", encoder_weights=None, in_channels=3, classes=9)
        model.load_state_dict(torch.load(A.model, map_location="cpu")); model.eval()
        t0 = time.time()
        for k, i in enumerate(todo):
            prob, st = seg.predict_emb(model, data.load_image(imgs[i]), strip=1024, max_width=1700)
            prob[prob < 8] = 0
            np.savez_compressed(os.path.join(A.cache, f"{i}.npz"), p=prob, lin=st["lin"], e=st["e"],
                                f=st["f"], w=st["w"], scale=st["scale"])
            print(f"net {k + 1}/{len(todo)} {time.time() - t0:.0f}s", flush=True)
    modes = [m == "1" for m in A.modes.split(",")]
    res = []
    with Pool(A.jobs, maxtasksperchild=10) as pool:
        pending = [(i, u, pool.apply_async(link_one, ((i, u, imgs[i]),))) for i in ids for u in modes]
        for i, u, r in pending:
            try:
                res.append(r.get(timeout=1800))
            except Exception as e:  # a worker that died (e.g. out of memory): the well counts as empty
                print(f"{i} vectors={u}: no result ({e!r})", flush=True)
                res.append((i, u, "[]"))
    sys.path.insert(0, A.data)
    import metric
    sol = pd.read_csv(os.path.join(A.data, "train_curves_b12.csv"), dtype={"id": str})
    sol = sol[sol.id.isin(ids)].reset_index(drop=True); sol["Usage"] = "Public"
    for u in modes:
        got = {i: c for i, uu, c in res if uu == u}
        sub = pd.DataFrame({"id": ids, "curves": [got[i] for i in ids]})
        print(f"VAL wells={len(sol)} {'with' if u else 'without'} vectors: {metric.score(sol, sub, 'id'):.4f} "
              f"mask={'other' if A.mask_cache else 'own'} gain={A.emb_gain} set={A.set}", flush=True)


if __name__ == "__main__":
    main()
