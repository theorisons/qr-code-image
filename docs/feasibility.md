# Feasibility on the Mac GPU

Every number comes from the runs recorded in `docs/feasibility-results.json`. The tables between the markers are the output of `uv run python -m qrimage.feasibility report`, and a test checks that they still match that file.

## Setup

Apple M1 Max, 64 GB of memory, on mains power, torch 2.15.0, diffusers 0.42.1. Five prompts with one seed each, content `https://example.com`, canvas 736 px, 30 steps. Each measurement ran alone in its own process. Peak footprint is the "peak memory footprint" of `/usr/bin/time -l`, and covers the model load. Peak GPU is the highest `torch.mps.driver_allocated_memory()` sampled every 0.1 s while images were produced.

## Conclusions

- **Precision: keep float32.** float16 is faster (75.2 s against 88.8 s per image) and uses about half the memory (7.6 GiB against 14.0 GiB), but it never scored higher on any of the five images, and scored lower on two (4 to 0, 46 to 33). Memory is not a limit on this Mac, so score decides. Five images is a small sample, and float32 ran first, so the speed gap may be partly due to the order.
- **Black images: none**, in 10 generations across both precisions.

## Defaults in `config.py`

<!-- defaults:start -->
`PRECISION` is `float32`, because its score was at least equal to that of float16 on all five images.
<!-- defaults:end -->

The other generation defaults were not varied in these runs and are unchanged.

## Measurements

<!-- measurements:start -->
### Generation

| Precision | Images | Mean s/image | Min s | Max s | Peak footprint GiB | Peak GPU GiB | Black images | Mean score |
|---|---|---|---|---|---|---|---|---|
| float32 | 5 | 88.8 | 82.9 | 93.4 | 14.0 | 12.6 | 0 | 27.6 |
| float16 | 5 | 75.2 | 71.0 | 78.0 | 7.6 | 6.9 | 0 | 24.2 |

### Generation, image by image

| Precision | Image | Seconds | Score | Black |
|---|---|---|---|---|
| float32 | 0 | 82.9 | 42 | False |
| float32 | 1 | 85.65 | 0 | False |
| float32 | 2 | 93.37 | 4 | False |
| float32 | 3 | 91.97 | 46 | False |
| float32 | 4 | 90.15 | 46 | False |
| float16 | 0 | 78.02 | 42 | False |
| float16 | 1 | 71.01 | 0 | False |
| float16 | 2 | 76.18 | 0 | False |
| float16 | 3 | 76.08 | 33 | False |
| float16 | 4 | 74.67 | 46 | False |
<!-- measurements:end -->
