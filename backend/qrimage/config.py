"""Paths and default settings shared by the backend."""

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / "models"
OUTPUTS_DIR = ROOT / "outputs"
# Lock and process ids of ./qr start.
RUN_DIR = ROOT / ".run"

# The servers never bind to anything but this address.
HOST = "127.0.0.1"
BACKEND_PORT = 8765
FRONTEND_PORT = 3765
FRONTEND_ORIGIN = f"http://{HOST}:{FRONTEND_PORT}"

# Most images in one batch.
MAX_COUNT = 20
# Widest QR canvas, in pixels. A 1456 px canvas peaked at 42.8 GiB and nearly filled the swap.
MAX_CANVAS = 1024

# "float32" or "float16". docs/feasibility.md explains the choice.
PRECISION = "float32"


@dataclass(frozen=True)
class RamPreset:
    name: str
    min_ram_gib: int
    precision: str
    # Share of Metal's recommended working set the GPU may use. Going over it
    # raises an out-of-memory error instead of filling the swap.
    mps_memory_fraction: float


# Seconds to generate one image at the default steps, measured in docs/feasibility.md.
SECONDS_PER_IMAGE = {"float32": 88.8, "float16": 75.2}

# Smallest first. docs/feasibility.md measured 14.0 GiB per image in float32 and
# 7.6 GiB in float16. Only the 32 GB preset ran on real hardware, on a 64 GB Mac.
RAM_PRESETS = (
    RamPreset("16 GB", 16, "float16", 0.9),
    RamPreset("32 GB", 32, PRECISION, 1.0),
)


def total_ram_gib() -> float:
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def preset_for_ram(ram_gib: float) -> RamPreset:
    """Return the largest preset this much RAM allows, or raise ValueError below the minimum."""
    allowed = [preset for preset in RAM_PRESETS if preset.min_ram_gib <= ram_gib]
    if not allowed:
        minimum = RAM_PRESETS[0].min_ram_gib
        raise ValueError(f"This tool needs at least {minimum} GB of RAM, found {ram_gib:.0f} GB")
    return allowed[-1]


# Generation defaults.
STEPS = 30
GUIDANCE_SCALE = 7.5
CONTROLNET_SCALE = 1.3
NEGATIVE_PROMPT = "blurry, low quality, deformed"
# QR error correction level. docs/benchmark.md explains the choice.
ERROR_CORRECTION = "H"

# SR-MPGD defaults, from DiffQRCoder. Measured in docs/feasibility.md.
SRMPGD_ITERATIONS = 20
SRMPGD_LEARNING_RATE = 0.1
SRMPGD_SCANNING_WEIGHT = 500
