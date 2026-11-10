# Benchmark

Every number here is a computer score from `score_image`, measured on this one Mac. It is not a test with phones. The raw data of each image is in `docs/benchmark.json`.

<!-- error-correction:start -->
## Error correction: H against M

Content `https://example.com`, the same 10 prompts and seeds at each level. Default settings: 30 steps, guidance 7.5, ControlNet 1.3. Seconds cover generation only.

| Level | Images | QR version | Canvas px | Mean score | Median score | Min score | Max score | Images scoring 50 or more | Mean s/image |
|---|---|---|---|---|---|---|---|---|---|
| H | 10 | 3 | 736 | 27.6 | 31.5 | 0 | 67 | 1 of 10 | 86.0 |
| M | 10 | 2 | 656 | 17.5 | 4 | 0 | 50 | 1 of 10 | 60.7 |

| Prompt | Seed | H score | M score | H s | M s |
|---|---|---|---|---|---|
| a watercolor painting of a forest | 101 | 42 | 42 | 92.18 | 69.72 |
| a medieval city seen from above, detailed illustration | 202 | 0 | 0 | 95.3 | 67.41 |
| a bowl of ramen on a wooden table, photograph | 303 | 4 | 0 | 89.13 | 58.34 |
| a coral reef with colorful fish, underwater photograph | 404 | 46 | 33 | 87.47 | 59.32 |
| a snowy mountain village at night, oil painting | 505 | 46 | 50 | 84.43 | 60.28 |
| a watercolor painting of a forest | 102 | 67 | 42 | 82.01 | 58.88 |
| a medieval city seen from above, detailed illustration | 203 | 0 | 0 | 79.55 | 57.94 |
| a bowl of ramen on a wooden table, photograph | 304 | 8 | 0 | 84.21 | 56.68 |
| a coral reef with colorful fish, underwater photograph | 405 | 38 | 8 | 80.07 | 61.64 |
| a snowy mountain village at night, oil painting | 506 | 25 | 0 | 85.85 | 56.98 |

Power during the timed runs, from `pmset -g batt`: AC Power for 14 images, Battery Power for 6 images.

Conclusion: the level with the higher mean score becomes the default, and H stays on a tie. The mean scores are 27.6 for H against 17.5 for M, so `config.ERROR_CORRECTION` is `H`.
<!-- error-correction:end -->

<!-- video:start -->
## Video numbers

50 images over 5 prompts, content `https://example.com`, error correction level H. Default settings: 30 steps, guidance 7.5, ControlNet 1.3. SR-MPGD ran with its default settings on every image scoring below 50. These are computer scores from `score_image`, on this one Mac. No phone was involved.

| Stage | Mean score | Median score | Min score | Max score | Images scoring 50 or more |
|---|---|---|---|---|---|
| As generated | 31.5 | 29 | 0 | 75 | 13 of 50 (26%) |
| After SR-MPGD on the images below 50 | 41.3 | 48 | 0 | 75 | 25 of 50 (50%) |

| Step | Images | Mean s/image | Min s | Max s |
|---|---|---|---|---|
| Generation | 50 | 69.5 | 61.01 | 95.36 |
| SR-MPGD | 37 | 9.1 | 2.73 | 35.15 |

Seconds cover generation or SR-MPGD only, not the model load or the scoring. Generating all 50 images and improving those below 50 took 76.2 s per image on average.

Of the 37 images improved, the score rose on 26, fell on 4 and stayed the same on 7.

Score distribution, in images:

| Score | As generated | After SR-MPGD on the images below 50 |
|---|---|---|
| 0 | 3 | 1 |
| 1 to 24 | 18 | 13 |
| 25 to 49 | 16 | 11 |
| 50 to 74 | 12 | 24 |
| 75 to 99 | 1 | 1 |
| 100 | 0 | 0 |

| Prompt | Images | Mean score | Scoring 50 or more | Mean score after SR-MPGD | Scoring 50 or more after SR-MPGD |
|---|---|---|---|---|---|
| a watercolor painting of a forest | 10 | 57.1 | 6 of 10 (60%) | 58.2 | 8 of 10 (80%) |
| a medieval city seen from above, detailed illustration | 10 | 4.4 | 0 of 10 (0%) | 19.8 | 1 of 10 (10%) |
| a bowl of ramen on a wooden table, photograph | 10 | 25.8 | 1 of 10 (10%) | 42.9 | 5 of 10 (50%) |
| a coral reef with colorful fish, underwater photograph | 10 | 22.0 | 1 of 10 (10%) | 29.9 | 2 of 10 (20%) |
| a snowy mountain village at night, oil painting | 10 | 48.1 | 5 of 10 (50%) | 55.5 | 9 of 10 (90%) |

Power during the timed runs, from `pmset -g batt`, generation: AC Power for 30 images, Battery Power for 20 images; SR-MPGD: Battery Power for 37 images.
<!-- video:end -->
