# ROGII 2 – Wellbore Curve Tracing

Competition: <https://www.kaggle.com/competitions/rogii-2-wellbore-curve-tracing> (Curve-PQ, ends 2026-12-20).
Turn scanned paper well logs into separate curve polylines.

## Pipeline

1. `curvetrace/seg.py`: a small U-Net (about 0.3 M parameters) that predicts curve ink. It is trained only inside the
   evaluation zone, where the labels are complete (`train_seg.py`).
2. `curvetrace/link.py`: a row-by-row tracker that turns the mask into curves. Runs of ink are matched across rows by
   overlap, predicted position and colour (Hungarian assignment). Swings keep their full span, duplicate and short
   fragments are pruned, continuing fragments are chained, and curves far apart in depth are packed together to stay
   under 300 curves per well.
3. `predict.py` (local validation or test), `eval_oracle.py` (the linker on ground-truth masks), and the Kaggle
   inference notebook `notebooks/rogii_curve_tracing.py` (GPU for the network, CPU workers for linking).

## Results (all measured, Curve-PQ from the official `metric.py`)

Validation uses 60 wells from batch 12 (random, seed 0), never used in training.

**Linker on ground-truth masks** (a ceiling on how well mask-to-curves can work):

| Linker version | Wells | Score |
|---|---|---|
| First version | 21 | 0.185 |
| Swing fix + pruning | 60 | 0.789 |
| Near-duplicate tracks kept (bundles of 8+ curves) | 60 | 0.821 |
| Bounded duplicates + looser chaining | 60 | 0.845 |
| Chaining without colour check, 1,000-row gap | 60 | 0.855 |
| Colour layers (split the mask by ink colour); tried, rejected | 60 | 0.60–0.69 |

**Full pipeline** (scan, then network, then linker):

| Segmenter | Linker | Score |
|---|---|---|
| Tiny U-Net, 60 wells, CPU (submission 1: **public LB 0.3136**) | first | 0.343 |
| ResNet-34 U-Net, 2,200 wells, 14k steps (Kaggle GPU) | then-current | 0.525 |
| same | loose chaining, min_len 700, redundant 0.6 | 0.643 |
| same + shrink scans wider than 1,700 px | same | 0.653 |
| ResNet-34, +36k steps (submission 2: **public LB 0.6525**, rank 90 of 200) | same | 0.671 |
| ResNet-34, +36k steps on 3,740 wells | same | 0.674 |
| **Average of the last two models** (submission 3: **public LB 0.6630**, rank 91 of 203) | same | **0.687** |

**Per-curve identity (embedding) rebuild:**

| Experiment | Score |
|---|---|
| Ceiling: ground-truth masks, no vectors (current linker defaults) | 0.833 |
| Ceiling: ground-truth masks + ideal vectors (one random vector per curve), runs split at vector jumps | 0.826 |
| Ceiling: ground-truth masks + ideal vectors, used for matching and chaining only | **0.862** |
| Identity model alone (own mask), without / with vectors | 0.650 / 0.647 |
| Two-model mask + identity vectors replacing colour (w 8) | 0.681 |
| Two-model mask + vectors only for chaining | 0.624 |
| Two-model mask + vectors **and** ink colour (w 2 / 4 / 8 / 16 / 32) | 0.694 / 0.697 / 0.702 / **0.706** / 0.703 |

The identity model is a ResNet-34 U-Net with 1 + 8 outputs (mask + vector), trained with a discriminative loss on
22,000 crops whose labels come from the polylines (pixels shared by two curves are ignored). Its vectors add about
+0.02 over the two-model pipeline (0.687 → 0.706). In bundle logs 29–39 % of ink pixels belong to two or more
curves, which caps what any identity signal can do there.

Where the rest goes: wells with bundles of 15+ curves (cement-bond logs) score about 0.45, and real curves that
annotators did not trace still count as spurious. Even on perfect masks the linker stops at 0.855, so getting much
higher needs per-curve identity from the model, not only a better binary mask.

## Next steps

1. **Per-curve identity instead of a binary mask.** Even perfect masks stop at 0.855, below the leaderboard top
   (0.90), so the model has to separate curves itself. Options: an embedding head trained so that pixels of one
   annotated curve cluster together, or per-pixel direction and offset heads that the tracker can follow through
   crossings and bundles.
2. **Learn which curves annotators trace.** Unannotated real curves inside the zone count as spurious. A small
   classifier per tracked curve (colour, style, length, track position) could drop the ones that are usually not
   traced.
3. **Cheaper inference.** About 5 h per test run, mostly CPU linking. Faster linking frees GPU quota for training.
