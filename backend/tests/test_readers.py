"""Checks the three QR readers of docs/architecture.md."""

import hashlib
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image
from skimage import data

from qrimage.qr import build_qr
from qrimage.scoring import readers as readers_module
from qrimage.scoring.readers import READERS, Reader

ASCII_CONTENTS = [
    "https://example.com",
    "HELLO WORLD 123",
    "https://example.com/a/longer/path?with=query&and=more#fragment",
]
# Several scripts and lengths, since readers guess the character set from the bytes.
NON_ASCII_CONTENTS = [
    "Crème brûlée à Paris",
    "é",
    "日本語のテキスト",
    "Привет, мир",
    "https://example.com/?q=café",
    "QR code ✓ 🎉",
]
PHOTOS = {
    "astronaut": data.astronaut,
    "camera": data.camera,
    "coffee": data.coffee,
}


@pytest.fixture(params=READERS, ids=[reader.name for reader in READERS])
def reader(request) -> Reader:
    return request.param


def test_reader_names() -> None:
    assert [reader.name for reader in READERS] == ["apple_vision", "zxing", "wechat"]


@pytest.mark.parametrize("ec", ["M", "H"])
@pytest.mark.parametrize("content", ASCII_CONTENTS)
def test_decodes_clean_code_to_exact_content(reader: Reader, content: str, ec: str) -> None:
    assert reader(build_qr(content, ec=ec).image) == [content]


@pytest.mark.parametrize("content", NON_ASCII_CONTENTS)
def test_decodes_non_ascii_content(reader: Reader, content: str) -> None:
    assert reader(build_qr(content).image) == [content]


@pytest.mark.parametrize("photo", PHOTOS)
def test_finds_nothing_on_a_photo(reader: Reader, photo: str) -> None:
    assert reader(Image.fromarray(PHOTOS[photo]())) == []


def test_finds_nothing_on_a_blank_image(reader: Reader) -> None:
    assert reader(Image.new("RGB", (400, 400), "white")) == []


@pytest.mark.parametrize("mode", ["L", "RGBA"])
def test_accepts_other_image_modes(reader: Reader, mode: str) -> None:
    content = "https://example.com"
    assert reader(build_qr(content).image.convert(mode)) == [content]


def test_leaves_its_input_untouched(reader: Reader) -> None:
    image = build_qr("https://example.com").image
    before = image.tobytes()
    reader(image)
    assert image.tobytes() == before


def test_works_from_several_threads_at_once(reader: Reader) -> None:
    content = "https://example.com"
    image = build_qr(content).image
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(reader, [image] * 8))
    assert results == [[content]] * 8


@pytest.mark.parametrize("bad_input", [None, "not an image", Image.new("RGB", (1, 1))])
def test_bad_input_returns_nothing(reader: Reader, bad_input: object) -> None:
    assert reader(bad_input) == []


def test_reader_error_returns_nothing() -> None:
    def broken(_image: Image.Image) -> list[str]:
        raise RuntimeError("the reader crashed")

    assert Reader("broken", broken)(Image.new("RGB", (64, 64))) == []


class FakeResponse:
    """Stands in for urlopen: gives `chunks` then, if set, fails like a dropped connection."""

    def __init__(self, chunks: list[bytes], error: Exception | None = None) -> None:
        self.chunks = list(chunks)
        self.error = error

    def read(self, _size: int = -1) -> bytes:
        if self.chunks:
            return self.chunks.pop(0)
        if self.error:
            raise self.error
        return b""

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def expect_contents(monkeypatch: pytest.MonkeyPatch, contents: dict[str, bytes]) -> None:
    """Makes each WeChat file expected to hold `contents[name]`."""
    monkeypatch.setattr(
        readers_module, "_WECHAT_FILES", {name: sha256(content) for name, content in contents.items()}
    )


WECHAT_BASE = (
    "https://raw.githubusercontent.com/WeChatCV/opencv_3rdparty/3487ef7cde71d93c6a01bb0b84aa0f22c6128f6b/"
)
WECHAT_NAMES = ["detect.prototxt", "detect.caffemodel", "sr.prototxt", "sr.caffemodel"]


def test_wechat_files_are_pinned_to_a_commit_and_a_hash() -> None:
    assert readers_module._WECHAT_URL.format(name="sr.prototxt") == WECHAT_BASE + "sr.prototxt"
    assert list(readers_module._WECHAT_FILES) == WECHAT_NAMES
    assert all(len(digest) == 64 for digest in readers_module._WECHAT_FILES.values())


def test_wechat_fetches_each_missing_file_from_the_pinned_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    urls = []

    def fake_urlopen(url: str, timeout: float) -> FakeResponse:
        urls.append(url)
        return FakeResponse([url.encode()])

    expect_contents(monkeypatch, {name: (WECHAT_BASE + name).encode() for name in WECHAT_NAMES})
    target = tmp_path / "models" / "wechat"
    monkeypatch.setattr(readers_module, "_WECHAT_DIR", target)
    monkeypatch.setattr(readers_module.urllib.request, "urlopen", fake_urlopen)
    target.mkdir(parents=True)
    (target / "sr.prototxt").write_bytes(b"already here")

    paths = readers_module._wechat_model_paths()

    base = WECHAT_BASE
    assert urls == [base + "detect.prototxt", base + "detect.caffemodel", base + "sr.caffemodel"]
    assert [Path(path).name for path in paths] == [
        "detect.prototxt",
        "detect.caffemodel",
        "sr.prototxt",
        "sr.caffemodel",
    ]
    assert (target / "sr.prototxt").read_bytes() == b"already here"
    assert sorted(path.name for path in target.iterdir()) == sorted(Path(path).name for path in paths)


def test_wechat_interrupted_download_leaves_no_partial_file_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    responses = [FakeResponse([b"partial"], error=urllib.error.URLError("connection dropped"))]

    def fake_urlopen(url: str, timeout: float) -> FakeResponse:
        return responses.pop(0) if responses else FakeResponse([b"complete"])

    expect_contents(monkeypatch, {name: b"complete" for name in WECHAT_NAMES})
    monkeypatch.setattr(readers_module, "_WECHAT_DIR", tmp_path)
    monkeypatch.setattr(readers_module.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(urllib.error.URLError):
        readers_module._wechat_model_paths()
    assert list(tmp_path.iterdir()) == []

    readers_module._wechat_model_paths()
    assert len(list(tmp_path.iterdir())) == 4
    assert all(path.read_bytes() == b"complete" for path in tmp_path.iterdir())


def test_wechat_file_with_the_wrong_hash_is_refused_and_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_urlopen(url: str, timeout: float) -> FakeResponse:
        return FakeResponse([b"tampered"])

    expect_contents(monkeypatch, {name: b"genuine" for name in WECHAT_NAMES})
    monkeypatch.setattr(readers_module, "_WECHAT_DIR", tmp_path)
    monkeypatch.setattr(readers_module.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(ValueError, match="SHA-256"):
        readers_module._wechat_model_paths()
    assert list(tmp_path.iterdir()) == []


def test_wechat_reader_returns_nothing_when_models_cannot_be_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(url: str, timeout: float) -> FakeResponse:
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(readers_module, "_WECHAT_DIR", tmp_path)
    monkeypatch.setattr(readers_module.urllib.request, "urlopen", no_network)
    readers_module._wechat_detector.cache_clear()
    try:
        wechat = next(reader for reader in READERS if reader.name == "wechat")
        assert wechat(build_qr("https://example.com").image) == []
    finally:
        readers_module._wechat_detector.cache_clear()
