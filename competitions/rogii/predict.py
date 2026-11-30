"""Scan -> curve probability -> mask -> polylines, for validation (scored) or test (submission.csv.zip).

Validation:  python -I predict.py --model m.pt --data DIR --imgs DIR --ids val_ids.txt --score
Test:        python -I predict.py --model m.pt --data DIR --imgs DIR --sub submission.csv.zip
Probability maps are cached as .npy in --cache so that linking can be re-tuned without re-running the net.
"""
import argparse
import glob
import os
import sys
import time
import zipfile
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from curvetrace import data, link  # noqa: E402

_P = {}


def _init(params, thr):
    _P["p"], _P["thr"] = params, thr


def _link(args):
    iid, img_path, prob_path = args
    try:
        prob = np.load(prob_path, mmap_mode="r")
        im = data.load_image(img_path)
        mask = (np.asarray(prob) >= _P["thr"]).astype(np.uint8)
        return iid, data.dumps(link.mask_to_curves(mask, im, _P["p"]))
    except Exception as e:  # a failed well is still written, as []
        print(f"{iid}: {e!r}", flush=True)
        return iid, "[]"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model"); ap.add_argument("--data", required=True); ap.add_argument("--imgs", required=True)
    ap.add_argument("--ids"); ap.add_argument("--cache", default="probs")
    ap.add_argument("--thr", type=int, default=128, help="threshold on the 0..255 probability")
    ap.add_argument("--set", nargs="*", default=[]); ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--arch", default="tiny", help='"tiny" or "smp:resnet34"')
    ap.add_argument("--max_width", type=int, default=0, help="shrink wider scans to this width before the network")
    ap.add_argument("--well_timeout", type=int, default=900, help="seconds to wait for one well's linking")
    ap.add_argument("--score", action="store_true"); ap.add_argument("--sub"); ap.add_argument("--per_well")
    ap.add_argument("--save_csv", help="also write the predictions as a plain csv (for diagnostics)")
    a = ap.parse_args()
    imgs = {os.path.basename(p)[:-4]: p for p in glob.glob(os.path.join(a.imgs, "**", "*.tif"), recursive=True)}
    if a.ids:
        ids = [l.strip() for l in open(a.ids) if l.strip()]
    elif a.sub:
        ids = pd.read_csv(os.path.join(a.data, "sample_submission.csv"), dtype={"id": str}).id.tolist()
    else:
        ids = sorted(imgs)
    os.makedirs(a.cache, exist_ok=True)
    todo = [i for i in ids if i in imgs and not os.path.exists(os.path.join(a.cache, f"{i}.npy"))]
    if todo:
        import torch
        from curvetrace import seg
        torch.set_num_threads(a.threads)
        model = seg.build_model(a.arch); model.load_state_dict(torch.load(a.model, map_location="cpu")); model.eval()
        t0 = time.time()
        for k, i in enumerate(todo):
            np.save(os.path.join(a.cache, f"{i}.npy"), seg.predict(model, data.load_image(imgs[i]), max_width=a.max_width))
            if k % 10 == 0:
                print(f"net {k+1}/{len(todo)} {time.time()-t0:.0f}s", flush=True)
    p = link.Params()
    for kv in a.set:
        k, v = kv.split("="); setattr(p, k, type(getattr(p, k))(v))
    jobs = [(i, imgs[i], os.path.join(a.cache, f"{i}.npy")) for i in ids if i in imgs]
    t0 = time.time()
    res = {}
    with Pool(a.jobs, initializer=_init, initargs=(p, a.thr), maxtasksperchild=20) as pool:
        pending = [(j[0], pool.apply_async(_link, (j,))) for j in jobs]
        for iid, r in pending:
            try:
                res[iid] = r.get(timeout=a.well_timeout)[1]
            except Exception as e:  # a worker that died or hung: the well is written as []
                print(f"{iid}: no result ({e!r})", flush=True)
                res[iid] = "[]"
    print(f"linked {len(res)} wells in {time.time()-t0:.0f}s", flush=True)
    sub = pd.DataFrame({"id": ids, "curves": [res.get(i, "[]") for i in ids]})
    if a.save_csv:
        sub.to_csv(a.save_csv, index=False)
    if a.score:
        sys.path.insert(0, a.data)
        import metric
        sol = pd.read_csv(os.path.join(a.data, "train_curves_b12.csv"), dtype={"id": str})
        sol = sol[sol.id.isin(ids)].reset_index(drop=True); sol["Usage"] = "Public"
        print(f"VAL wells={len(sol)} score={metric.score(sol, sub, 'id'):.4f} thr={a.thr} set={a.set}")
        if a.per_well:
            per = metric.score_per_well(sol, sub, "id")
            pd.DataFrame({"id": list(per), "score": list(per.values())}).to_csv(a.per_well, index=False)
    if a.sub:
        with zipfile.ZipFile(a.sub, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("submission.csv", sub.to_csv(index=False))
        print("wrote", a.sub, f"{sum(c != '[]' for c in sub.curves)}/{len(sub)} wells with curves")


if __name__ == "__main__":
    main()
