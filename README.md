# qr-code-image

Generate images that hide a scannable QR code, and score how well each one scans.

Everything runs on your Mac. Once the models are downloaded, nothing leaves the machine, and both servers listen on `127.0.0.1` only.

## What it does

You give the content of the QR code, a prompt and a number of images. For each image, the tool:

1. builds the QR code at error correction level H, by default;
2. paints the picture around it with [DreamShaper 8](https://huggingface.co/Lykon/dreamshaper-8) and the [QR Code Monster v2](https://huggingface.co/monster-labs/control_v1p_sd15_qrcode_monster) ControlNet, on the Mac GPU;
3. scores how well the result scans, and adds it to a gallery sorted by score, best first.

You can open an image to see its score in detail and download the PNG. "Improve" runs the SR-MPGD refinement of DiffQRCoder on an image and shows both versions side by side, with their scores. Every run is saved in `outputs/` and can be reopened from "History".

## Requirements

- A Mac with Apple Silicon. Other systems are not supported.
- At least 16 GB of RAM.
- At least 10 GB of free disk space.
- [Node.js](https://nodejs.org) 20.9 or newer.
- An internet connection for the install and the first run.

`./install.sh` checks each of these and says what to do when one is missing.

## Install

```sh
git clone https://github.com/theorisons/qr-code-image.git
cd qr-code-image
./install.sh
```

The script installs [uv](https://docs.astral.sh/uv/) in `~/.local/bin` if it is missing, then the Python and frontend dependencies, and builds the frontend. It can be run again safely. It does not download the models.

## Usage

### Web interface

```sh
./qr start
```

This starts both servers and opens <http://127.0.0.1:3765>. The first time, the page downloads the models, about 3.3 GB, into `models/` and shows a progress bar. The form unlocks when the download is done.

`./qr start` stays in the foreground. Press Ctrl-C to stop both servers, or run this from another terminal:

```sh
./qr stop
```

### Command line

Score any image against the content its QR code should hold, as a table or as JSON:

```sh
./qr score path/to/image.png "https://example.com"
./qr score path/to/image.png "https://example.com" --json
```

Generate one image and score it, or run a batch without the interface and print its events:

```sh
./qr try "a watercolor painting of a forest" --content "https://example.com" --seed 42
./qr demo --count 2
```

`try` and `demo` need the models, so run `./qr start` once first. Both save their images in `outputs/`.

The first score fetches four small files, about 1 MB, for the WeChat reader into `models/wechat/`.

## How the score works

The score is the share of successful reads, from 0 to 100. Each image goes through 8 conditions imitating what a phone camera sees, and each condition is read by 3 QR readers ([Apple Vision](https://developer.apple.com/documentation/vision), [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) and the [WeChat reader](https://github.com/WeChatCV/opencv_3rdparty) of OpenCV), which makes 24 reads.

| Condition | What happens to the image |
|---|---|
| Full image | Nothing |
| Half size | Scaled to half its size |
| Small (200 px) | Scaled so its longest side is 200 px |
| Blur | Gaussian blur of 0.3% of the longest side, at least 1 px |
| JPEG compression | Saved as a JPEG at quality 40 |
| Rotated | Turned by 8 degrees |
| Perspective | Top edge narrowed by 4% of the width on each side |
| Low contrast | Contrast reduced to 60% |

Small, Blur and Perspective also brighten the mid-tones. A read succeeds only when a reader returns exactly the expected content, so `score = round(100 * successful_reads / 24)`. A classic QR code scores 100, a photo without a QR code scores 0, and a QR code holding other content scores 0.

**The score is a computer estimate, not a phone test.** No phone, camera, screen or print is involved, and a phone can disagree with it in either direction. Before you rely on an image, scan it with a real phone.

<!-- measured-results:start -->
### Measured results

50 images over 5 prompts, on default settings. These are computer scores from the score above, on this one Mac, not tests with a phone.

- **Speed**: 69.5 seconds per image on average, generation only.
- **As generated**: 13 of 50 (26%) images score 50 or more. The mean score is 31.5.
- **After "Improve" on the 37 images below 50**: 25 of 50 (50%) images score 50 or more. The mean score is 41.3.

The tables are in [`docs/benchmark.md`](docs/benchmark.md), and the raw data of each image in [`docs/benchmark.json`](docs/benchmark.json). The memory figure and the five-image run under Limits are in [`docs/feasibility.md`](docs/feasibility.md).
<!-- measured-results:end -->

## Limits

- **Only tested on one Mac**: an Apple M1 Max with 64 GB of RAM, on macOS 26.6.1. The 16 GB preset, which uses half precision, has never run on a Mac with 16 GB.
- **Speed**: 69.5 seconds per image on average over the 50 images of the benchmark, on that Mac at the default 30 steps, from 61 to 95 seconds, and about 89 seconds per image in an earlier run, plus the model load. One GPU job runs at a time, and the next waits in a queue.
- **Memory**: generation peaked at 14.0 GiB in [an earlier run](docs/feasibility.md).
- **Most images do not scan well**. Over the 50 images of [the benchmark](docs/benchmark.md), at default settings, scores went from 0 to 75, with a mean of 31.5, and none reached 100. The prompt matters a lot: images scoring 50 or more went from 0 of 10 to 6 of 10 depending on the prompt. Generate several images and keep the best one.
- **Improve does not always raise the score**. Over the 37 images below 50 in the benchmark, the score rose on 26, fell on 4 and stayed the same on 7. An earlier run of five images went the other way: it removed almost all module errors (mean 72.6 to 0.2), but the mean score went from 27.6 to 22.4. The original image is always kept.
- **Content length**: 58 bytes at most in the interface, at level H. A lower error correction level in "Advanced" leaves more room.
- **Batch size**: 20 images per run.

## Credits

The scanning-robustness code and the SR-MPGD refinement are reused and adapted from [DiffQRCoder](https://github.com/jwliao1209/DiffQRCoder), which is under the MIT license according to its README. The files and the changes made to them are listed in [`backend/qrimage/generation/third_party/diffqrcoder/README.md`](backend/qrimage/generation/third_party/diffqrcoder/README.md).

> Jia-Wei Liao, Winston Wang, Tzu-Sian Wang, Li-Xuan Peng, Ju-Hsian Weng, Cheng-Fu Chou, Jun-Cheng Chen. *DiffQRCoder: Diffusion-based Aesthetic QR Code Generation with Scanning Robustness Guided Iterative Refinement.* WACV 2025. [arXiv:2409.06355](https://arxiv.org/abs/2409.06355).

The models are downloaded from Hugging Face and are not part of this repository. They keep their own licences, which include use restrictions: see the model cards of [DreamShaper 8](https://huggingface.co/Lykon/dreamshaper-8) and [QR Code Monster v2](https://huggingface.co/monster-labs/control_v1p_sd15_qrcode_monster).

The code of this project is under the MIT license: see [`LICENSE`](LICENSE).
