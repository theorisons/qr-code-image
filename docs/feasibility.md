# Feasibility on the Mac GPU

Every number comes from the runs recorded in `docs/feasibility-results.json`. The tables between the markers are the output of `uv run python -m qrimage.feasibility report`, and a test checks that they still match that file.

## Setup

Apple M1 Max, 64 GB of memory, on mains power, torch 2.15.0, diffusers 0.42.1. Five prompts with one seed each, content `https://example.com`, canvas 736 px, 30 steps. Each measurement ran alone in its own process. Peak footprint is the "peak memory footprint" of `/usr/bin/time -l`, and covers the model load. Peak GPU is the highest `torch.mps.driver_allocated_memory()` sampled every 0.1 s while images were produced. The SR-MPGD runs still loaded VGG16: random weights for the original term, the real weights for the fixed term. Their memory figures therefore include it. The comparison table is the mean absolute difference between the images each term produced.

## Conclusions

- **Precision: keep float32.** float16 is faster (75.2 s against 88.8 s per image) and uses about half the memory (7.6 GiB against 14.0 GiB), but it never scored higher on any of the five images, and scored lower on two (4 to 0, 46 to 33). Memory is not a limit on this Mac, so score decides. Five images is a small sample, and float32 ran first, so the speed gap may be partly due to the order.
- **Black images: none**, in 10 generations across both precisions.
- **SR-MPGD is fast**: 1.81 s per iteration at float32, 1.12 s at float16, and every run ended after 3 of the 20 iterations allowed.
- **SR-MPGD with the original term removes module errors but does not raise the score.** At float32, mean module errors fall from 72.6 to 0.2, while the mean score goes from 27.6 to 22.4. The score fell on three images of five and rose on two. At float16 the mean score goes from 24.2 to 20.8. Fewer module errors do not by themselves give a higher score in these runs.
- **Fixed perceptual term: it brought nothing, so it and VGG16 are removed.** At float32 it gives the same score and the same module errors as the original term on all five images, and the images differ by at most 0.0004 gray levels out of 255. At float16 the module errors are the same on all five, the score is 4 points higher on two images (21 to 25, 38 to 42) and equal on three, and the images differ by at most 0.0266 gray levels. That gain comes from differences too small to see, at the precision that is not the default. It also cost a 0.53 GB download. Only the perceptual weight of 2 was measured, against a scanning weight of 500, and every run ended after 3 iterations, so a much larger weight remains untested. `improve` now uses the scanning loss alone. The original term had no gradient, so removing it does not change what the loop does.

## Defaults in `config.py`

<!-- defaults:start -->
| Setting | Value | Basis |
|---|---|---|
| `PRECISION` | `float32` | Score at least equal on all five images |
| `SRMPGD_ITERATIONS` | `20` | Never reached: every run ended after 3 |
<!-- defaults:end -->

The other generation and SR-MPGD defaults were not varied in these runs and are unchanged.

## Measurements

<!-- measurements:start -->
### Generation

| Precision | Images | Mean s/image | Min s | Max s | Peak footprint GiB | Peak GPU GiB | Black images | Mean score | Mean module errors |
|---|---|---|---|---|---|---|---|---|---|
| float32 | 5 | 88.8 | 82.9 | 93.4 | 14.0 | 12.6 | 0 | 27.6 | 72.6 |
| float16 | 5 | 75.2 | 71.0 | 78.0 | 7.6 | 6.9 | 0 | 24.2 | 72.4 |

### Generation, image by image

| Precision | Image | Seconds | Score | Module errors | Black |
|---|---|---|---|---|---|
| float32 | 0 | 82.9 | 42 | 33 | False |
| float32 | 1 | 85.65 | 0 | 184 | False |
| float32 | 2 | 93.37 | 4 | 40 | False |
| float32 | 3 | 91.97 | 46 | 66 | False |
| float32 | 4 | 90.15 | 46 | 40 | False |
| float16 | 0 | 78.02 | 42 | 34 | False |
| float16 | 1 | 71.01 | 0 | 184 | False |
| float16 | 2 | 76.18 | 0 | 40 | False |
| float16 | 3 | 76.08 | 33 | 65 | False |
| float16 | 4 | 74.67 | 46 | 39 | False |

### SR-MPGD

| Precision | Perceptual | Images | Mean s/iteration | Mean iterations | Peak footprint GiB | Score before | Score after | Errors before | Errors after |
|---|---|---|---|---|---|---|---|---|---|
| float32 | original | 5 | 1.81 | 3.0 | 25.4 | 27.6 | 22.4 | 72.6 | 0.2 |
| float16 | original | 5 | 1.12 | 3.0 | 14.5 | 24.2 | 20.8 | 72.4 | 0.4 |
| float32 | fixed | 5 | 1.60 | 3.0 | 25.9 | 27.6 | 22.4 | 72.6 | 0.2 |
| float16 | fixed | 5 | 1.31 | 3.0 | 15.1 | 24.2 | 22.4 | 72.4 | 0.4 |

### SR-MPGD, image by image

| Precision | Perceptual | Image | Iterations | Seconds | Score | Module errors |
|---|---|---|---|---|---|---|
| float32 | original | 0 | 3 | 10.12 | 42 -> 21 | 33 -> 1 |
| float32 | original | 1 | 3 | 10.38 | 0 -> 12 | 184 -> 0 |
| float32 | original | 2 | 3 | 9.79 | 4 -> 12 | 40 -> 0 |
| float32 | original | 3 | 3 | 8.25 | 46 -> 25 | 66 -> 0 |
| float32 | original | 4 | 3 | 8.55 | 46 -> 42 | 40 -> 0 |
| float16 | original | 0 | 3 | 8.13 | 42 -> 21 | 34 -> 0 |
| float16 | original | 1 | 3 | 6.6 | 0 -> 8 | 184 -> 0 |
| float16 | original | 2 | 3 | 6.76 | 0 -> 12 | 40 -> 1 |
| float16 | original | 3 | 3 | 6.68 | 33 -> 25 | 65 -> 0 |
| float16 | original | 4 | 3 | 6.78 | 46 -> 38 | 39 -> 1 |
| float32 | fixed | 0 | 3 | 6.84 | 42 -> 21 | 33 -> 1 |
| float32 | fixed | 1 | 3 | 7.53 | 0 -> 12 | 184 -> 0 |
| float32 | fixed | 2 | 3 | 7.66 | 4 -> 12 | 40 -> 0 |
| float32 | fixed | 3 | 3 | 7.88 | 46 -> 25 | 66 -> 0 |
| float32 | fixed | 4 | 3 | 7.96 | 46 -> 42 | 40 -> 0 |
| float16 | fixed | 0 | 3 | 6.07 | 42 -> 25 | 34 -> 0 |
| float16 | fixed | 1 | 3 | 6.4 | 0 -> 8 | 184 -> 0 |
| float16 | fixed | 2 | 3 | 6.41 | 0 -> 12 | 40 -> 1 |
| float16 | fixed | 3 | 3 | 6.39 | 33 -> 25 | 65 -> 0 |
| float16 | fixed | 4 | 3 | 6.33 | 46 -> 42 | 39 -> 1 |

### Original against fixed perceptual term

| Precision | Image | Mean absolute difference (gray levels, 0 to 255) |
|---|---|---|
| float32 | 0 | 0.0004 |
| float32 | 1 | 0.0003 |
| float32 | 2 | 0.0004 |
| float32 | 3 | 0.0003 |
| float32 | 4 | 0.0004 |
| float16 | 0 | 0.0181 |
| float16 | 1 | 0.0226 |
| float16 | 2 | 0.0266 |
| float16 | 3 | 0.022 |
| float16 | 4 | 0.0183 |
<!-- measurements:end -->
