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

| Run | Wells | Score |
|---|---|---|
| Linker on ground-truth masks, first version | 21 | 0.185 |
| Linker on ground-truth masks, swing fix + pruning | 21 | 0.844 |
| Full pipeline, first linker | 21 | 0.121 |
| Full pipeline, current linker | 30 | 0.389 |
| **Full pipeline, current linker** | **60** | **0.343** |
| **Public leaderboard** (submission 1) | 300 | **0.3136** (rank 170 of 192 on 2026-11-30) |

The segmenter was trained for 3,000 steps on CPU, using 60 wells from batches 1, 5 and 9 (about 1 % of the
training data). With perfect masks the linker reaches 0.84, so the gap is mostly segmentation quality.

## Next steps

1. Train the segmenter on Kaggle's free GPU with all 11 training batches, plus a wider network and longer training.
2. Tune the linker on the cached probability maps (gap tolerance, chaining, swing width, pruning).
3. Classify tracks as curve or not curve (grid lines, text, track borders), to cut spurious curves inside the zone.
