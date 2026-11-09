"""The three QR readers a score relies on, behind one interface.

Each entry of READERS is called on a PIL image and returns the decoded strings.
It returns an empty list when it finds nothing, and also when it fails: a reader
error counts as "not found" and never reaches the score.
"""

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
_WECHAT_URL = "https://raw.githubusercontent.com/WeChatCV/opencv_3rdparty/wechat_qrcode/{name}"
# In the order the OpenCV constructor takes them.
_WECHAT_FILES = ("detect.prototxt", "detect.caffemodel", "sr.prototxt", "sr.caffemodel")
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


def _download(url: str, destination: Path) -> None:
    """Fetch `url` so that `destination` only ever holds a complete file."""
    file_descriptor, partial = tempfile.mkstemp(dir=destination.parent, prefix=destination.name)
    try:
        with os.fdopen(file_descriptor, "wb") as output:
            with urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT_SECONDS) as response:
                shutil.copyfileobj(response, output)
        os.chmod(partial, 0o644)
        os.replace(partial, destination)
    except BaseException:
        Path(partial).unlink(missing_ok=True)
        raise


def _wechat_model_paths() -> list[str]:
    """Return the model files, fetching the missing ones."""
    _WECHAT_DIR.mkdir(parents=True, exist_ok=True)
    paths = [_WECHAT_DIR / name for name in _WECHAT_FILES]
    for path in paths:
        if not path.exists():
            logger.info("Downloading WeChat QR model file %s", path.name)
            _download(_WECHAT_URL.format(name=path.name), path)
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
