"""Score the linker on ground-truth masks: the ceiling of mask -> curves, separate from segmentation.

python -I eval_oracle.py --data DIR --imgs DIR --masks DIR --ids val_ids.txt [--metric DIR]
"""
import argparse
import os
import sys
import time
from multiprocessing import Pool

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from curvetrace import data, link  # noqa: E402


IDEAL_EMB = False
GT = {}


def run(args):
    iid, imgs, masks, params = args
    t = time.time()
    m = data.load_mask(os.path.join(masks, f"{iid}.png"))
    im = data.load_image(os.path.join(imgs, f"{iid}.tif"))
    emb = None
    if IDEAL_EMB:
        import json
        from curvetrace import instances
        emb = instances.ideal_embeddings(m > 0, json.loads(GT[iid]), dim=8)
    curves = link.mask_to_curves(m, im, params, log=lambda s: print(iid, s, flush=True), emb=emb)
    print(f"{iid} rows={m.shape[0]} curves={len(curves)} {time.time()-t:.0f}s", flush=True)
    return iid, data.dumps(curves), time.time() - t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--imgs", required=True)
    ap.add_argument("--masks", required=True)
    ap.add_argument("--ids", required=True)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--set", nargs="*", default=[], help="Params overrides, e.g. max_gap=12")
    ap.add_argument("--out", default=None)
    ap.add_argument("--ideal_emb", action="store_true", help="give the linker ideal per-curve vectors (ceiling test)")
    a = ap.parse_args()
    sys.path.insert(0, a.data)
    import metric

    global IDEAL_EMB, GT
    if a.ideal_emb:
        IDEAL_EMB = True
        sol0 = pd.read_csv(os.path.join(a.data, "train_curves_b12.csv"), dtype={"id": str}, usecols=["id", "curves"])
        GT = dict(zip(sol0.id, sol0.curves))
    p = link.Params()
    for kv in a.set:
        k, v = kv.split("=")
        setattr(p, k, type(getattr(p, k))(v))
    ids = [l.strip() for l in open(a.ids) if l.strip()]
    ids = [i for i in ids if os.path.exists(os.path.join(a.imgs, f"{i}.tif")) and os.path.exists(os.path.join(a.masks, f"{i}.png"))]
    with Pool(a.jobs) as pool:
        res = list(pool.imap_unordered(run, [(i, a.imgs, a.masks, p) for i in ids]))
    sub = pd.DataFrame([(i, c) for i, c, _ in res], columns=["id", "curves"])
    if a.out:
        sub.to_csv(a.out + ".sub.csv", index=False)
    sol = pd.read_csv(os.path.join(a.data, "train_curves_b12.csv"), dtype={"id": str})
    sol = sol[sol.id.isin(ids)].reset_index(drop=True)
    sol["Usage"] = "Public"
    per = metric.score_per_well(sol, sub, "id")
    print(f"wells={len(ids)} score={metric.score(sol, sub, 'id'):.4f} sec/well={sum(r[2] for r in res)/len(res):.1f}")
    if a.out:
        pd.DataFrame({"id": list(per), "score": list(per.values())}).to_csv(a.out, index=False)


if __name__ == "__main__":
    main()
