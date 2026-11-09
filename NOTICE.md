# Notice

The licences of this project and of everything it uses. Each one was read from its source on 2026-11-09, at the version or revision shown. This file is a summary, not legal advice: the linked texts are what applies.

## This project

The code of this repository is under the MIT license: see [`LICENSE`](LICENSE). That covers neither the reused code nor the models below.

## Reused code

| Code | Licence | Checked from |
|---|---|---|
| [DiffQRCoder](https://github.com/jwliao1209/DiffQRCoder), commit `e24ea73ee2e13c7e6e87cb422e8b11784e70ae00` | MIT according to its README | README of that commit |

The upstream repository has no `LICENSE` file at this commit and GitHub detects no licence for it, so the MIT badge in its README is the only statement of the licence. The reused files and the changes made to them are listed in [`backend/qrimage/generation/third_party/diffqrcoder/README.md`](backend/qrimage/generation/third_party/diffqrcoder/README.md).

> Jia-Wei Liao, Winston Wang, Tzu-Sian Wang, Li-Xuan Peng, Ju-Hsian Weng, Cheng-Fu Chou, Jun-Cheng Chen. *DiffQRCoder: Diffusion-based Aesthetic QR Code Generation with Scanning Robustness Guided Iterative Refinement.* WACV 2025. [arXiv:2409.06355](https://arxiv.org/abs/2409.06355).

## Models

The weights are downloaded into `models/` on first use. They are not part of this repository and keep their own licences.

| Model | Revision | Licence | Checked from |
|---|---|---|---|
| [QR Code Monster v2](https://huggingface.co/monster-labs/control_v1p_sd15_qrcode_monster) (`monster-labs/control_v1p_sd15_qrcode_monster`) | `560fb7b15d0badb409f8cd578a2bfe63bd4b8046` | OpenRAIL++ | `license: openrail++` in the model card at that revision |
| [DreamShaper 8](https://huggingface.co/Lykon/dreamshaper-8) (`Lykon/dreamshaper-8`) | `a7e52b98680b1ba8ff7bce97c7f9f2e2e5337917` | CreativeML OpenRAIL-M | `license: creativeml-openrail-m` in the model card at that revision |
| [WeChat QR detector and super-resolution](https://github.com/WeChatCV/opencv_3rdparty/tree/wechat_qrcode) (`detect` and `sr`, in `models/wechat/`) | branch `wechat_qrcode` | Apache-2.0 | `LICENSE` of that branch |

Neither Hugging Face repository holds a licence file, so the model cards are the statement of the licence. The full texts are the [CreativeML OpenRAIL-M license](https://huggingface.co/spaces/CompVis/stable-diffusion-license) and, for OpenRAIL++, the [CreativeML Open RAIL++-M license](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/main/LICENSE.md) that Stability AI publishes.

### Use restrictions

Both licences carry the same use restrictions in their Attachment A. In short, the models and their derivatives must not be used:

- in a way that breaks any applicable law;
- to exploit or harm minors;
- to create or spread verifiably false information meant to harm others;
- to create or spread personal information that can be used to harm someone;
- to defame, disparage or harass others;
- for fully automated decisions that harm a person's legal rights or create binding obligations;
- to discriminate against or harm people based on their social behaviour, personal characteristics or legally protected categories;
- to exploit the vulnerabilities of a group, because of age or of social, physical or mental characteristics, in a way that causes or is likely to cause harm;
- to give medical advice or interpret medical results;
- to produce information for the administration of justice, law enforcement, or immigration and asylum processes.

Anyone who uses the models must comply with these restrictions and pass them on to their own users. The licensors claim no rights in generated images, but the use of those images must not break the licence either.

### VGG16 weights

Not used. The perceptual term of DiffQRCoder and its VGG16 were removed, so no VGG16 weights are downloaded. `torchvision` stays a declared dependency, but the code in `backend/qrimage` does not import it.

## Python libraries

Direct dependencies of `pyproject.toml`, at the versions in `uv.lock`. "Package files" means the licence file installed with the package and its metadata.

| Library | Version | Licence | Checked from |
|---|---|---|---|
| torch | 2.15.0 | BSD-3-Clause, with bundled components under Apache-2.0, BSD-2-Clause, BSL-1.0, ISC, MIT and Zlib | Package files |
| torchvision | 0.29.2 | BSD-3-Clause | Package files |
| diffusers | 0.42.1 | Apache-2.0 | Package files |
| transformers | 5.22.2 | Apache-2.0 | Package files |
| accelerate | 1.15.0 | Apache-2.0 | Package files |
| safetensors | 0.8.0 | Apache-2.0 | Package files |
| opencv-contrib-python-headless | 4.14.0.94 | Apache-2.0 for OpenCV, MIT for the packaging, bundled components in `cv2/LICENSE-3RD-PARTY.txt` | Package files |
| zxing-cpp | 3.1.1 | Apache-2.0 | Package files |
| pyobjc-framework-Vision | 13.0 | MIT | `pyobjc-framework-Vision/License.txt` in the v13.0 source, and package metadata |
| qrcode | 8.2 | BSD-3-Clause | Package files |
| pillow | 13.0.0 | MIT-CMU | Package files |
| numpy | 2.5.4 | BSD-3-Clause, with bundled components under 0BSD, MIT, Zlib and CC0-1.0 | Package files |
| fastapi | 0.162.2 | MIT | Package files |
| uvicorn | 0.54.0 | BSD-3-Clause | Package files |
| sse-starlette | 3.7.0 | BSD-3-Clause | Package files |
| pytest (development) | 9.2.0 | MIT | Package files |
| httpx (development) | 0.28.1 | BSD-3-Clause | Package files |
| scikit-image (development) | 0.26.0 | BSD-3-Clause | Package files |
| hatchling (build only) | not pinned | MIT | `backend/LICENSE.txt` in the pypa/hatch repository, and PyPI |

`pyobjc-framework-Vision` calls the Vision framework of macOS, which comes with the system and is not distributed here.

## Frontend libraries

Direct dependencies of `frontend/package.json`, at the versions in `frontend/package-lock.json`. "Package files" means the `license` field of the lockfile and the licence file installed with the package.

| Library | Version | Licence | Checked from |
|---|---|---|---|
| next | 16.4.5 | MIT | Package files |
| react | 19.3.0 | MIT | Package files |
| react-dom | 19.3.0 | MIT | Package files |
| @playwright/test (development) | 1.65.0 | Apache-2.0 | Package files |
| @tailwindcss/turbopack (development) | 4.3.5 | MIT | Package files |
| @types/node (development) | 24.19.2 | MIT | Package files |
| @types/react (development) | 19.3.0 | MIT | Package files |
| @types/react-dom (development) | 19.3.0 | MIT | Package files |
| eslint (development) | 9.39.5 | MIT | Package files |
| eslint-config-next (development) | 16.4.5 | MIT | `license` field of the lockfile and of its `package.json`; the package ships no licence file |
| tailwindcss (development) | 4.3.5 | MIT | Package files |
| typescript (development) | 5.9.3 | Apache-2.0 | Package files |

## Trademark

"QR Code" is a registered trademark of Denso Wave Incorporated.
