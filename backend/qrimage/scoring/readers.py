"""The three QR readers a score relies on, behind one interface.

Each entry of READERS is called on a PIL image and returns the decoded strings.
It returns an empty list when it finds nothing, and also when it fails: a reader
error counts as "not found" and never reaches the score.
"""

import hashlib
import logging
import os
import shutil
import tempfile
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import objc
import Vision
import zxingcpp
from Foundation import NSData
from PIL import Image

logger = logging.getLogger(__name__)

_WECHAT_DIR = Path(__file__).resolve().parents[3] / "models" / "wechat"
# The last commit of the wechat_qrcode branch, pinned so the score never changes under us.
_WECHAT_COMMIT = "3487ef7cde71d93c6a01bb0b84aa0f22c6128f6b"
_WECHAT_URL = f"https://raw.githubusercontent.com/WeChatCV/opencv_3rdparty/{_WECHAT_COMMIT}/{{name}}"
# SHA-256 of each file at that commit, in the order the OpenCV constructor takes them.
_WECHAT_FILES = {
    "detect.prototxt": "e8acfc395caf443a47f15686a9b9207b36cb8f7e6ceb8fbaf6466665e68a9466",
    "detect.caffemodel": "cc49b8c9babaf45f3037610fe499df38c8819ebda29e90ca9f2e33270f6ef809",
    "sr.prototxt": "8ae41acba97e8b4a8e741ee350481e49b8e01d787193f470a4c95ee1c02d5b61",
    "sr.caffemodel": "e5d36889d8e6ef2f1c1f515f807cec03979320ac81792cd8fb927c31fd658ae3",
}
_DOWNLOAD_TIMEOUT_SECONDS = 60
# The OpenCV detector is shared, and only one thread may download or use it.
_wechat_lock = threading.Lock()


@dataclass(frozen=True)
class Reader:
    """A named QR reader: calling it never raises."""

    name: str
    decode: Callable[[Image.Image], list[str]]

    def __call__(self, image: Image.Image) -> list[str]:
        try:
            return self.decode(image)
        except Exception as error:
            logger.warning("QR reader %s failed: %s", self.name, error)
            return []


def _read_apple_vision(image: Image.Image) -> list[str]:
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="PNG", compress_level=1)
    png = buffer.getvalue()

    # Scoring runs on worker threads, which have no pool to drain Objective-C objects.
    with objc.autorelease_pool():
        request = Vision.VNDetectBarcodesRequest.alloc().init()
        request.setSymbologies_([Vision.VNBarcodeSymbologyQR])
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
            NSData.dataWithBytes_length_(png, len(png)), {}
        )
        succeeded, error = handler.performRequests_error_([request], None)
        if not succeeded:
            raise RuntimeError(f"Vision request failed: {error}")
        payloads = [result.payloadStringValue() for result in request.results() or []]
        return [str(payload) for payload in payloads if payload]


def _read_zxing(image: Image.Image) -> list[str]:
    barcodes = zxingcpp.read_barcodes(
        image.convert("RGB"),
        formats=zxingcpp.BarcodeFormat.QRCode,
        text_mode=zxingcpp.TextMode.Plain,
    )
    return [barcode.text for barcode in barcodes if barcode.text]


def _download(url: str, destination: Path, sha256: str) -> None:
    """Fetch `url` so that `destination` only ever holds a complete file with this SHA-256."""
    file_descriptor, partial = tempfile.mkstemp(dir=destination.parent, prefix=destination.name)
    try:
        with os.fdopen(file_descriptor, "wb") as output:
            with urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT_SECONDS) as response:
                shutil.copyfileobj(response, output)
        with open(partial, "rb") as written:
            found = hashlib.file_digest(written, "sha256").hexdigest()
        if found != sha256:
            raise ValueError(f"{destination.name} has SHA-256 {found}, expected {sha256}")
        os.chmod(partial, 0o644)
        os.replace(partial, destination)
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise


def _wechat_model_paths() -> list[str]:
    """Return the model files, fetching the missing ones."""
    _WECHAT_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, sha256 in _WECHAT_FILES.items():
        path = _WECHAT_DIR / name
        if not path.exists():
            logger.info("Downloading WeChat QR model file %s", name)
            _download(_WECHAT_URL.format(name=name), path, sha256)
        paths.append(path)
    return [str(path) for path in paths]


@cache
def _wechat_detector() -> cv2.wechat_qrcode_WeChatQRCode:
    # A failed download raises, which is not cached, so the next read retries.
    return cv2.wechat_qrcode_WeChatQRCode(*_wechat_model_paths())


def _read_wechat(image: Image.Image) -> list[str]:
    gray = np.asarray(image.convert("L"))
    with _wechat_lock:
        decoded, _points = _wechat_detector().detectAndDecode(gray)
    return [text for text in decoded if text]


READERS: tuple[Reader, ...] = (
    Reader("apple_vision", _read_apple_vision),
    Reader("zxing", _read_zxing),
    Reader("wechat", _read_wechat),
)
