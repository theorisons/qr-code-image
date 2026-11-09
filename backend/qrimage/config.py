"""Paths and default settings shared by the backend."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = ROOT / "models"
OUTPUTS_DIR = ROOT / "outputs"

# "float32" or "float16". docs/feasibility.md explains the choice.
PRECISION = "float32"

# Generation defaults.
STEPS = 30
GUIDANCE_SCALE = 7.5
CONTROLNET_SCALE = 1.3
NEGATIVE_PROMPT = "blurry, low quality, deformed"

# SR-MPGD defaults, from DiffQRCoder. Measured in docs/feasibility.md.
SRMPGD_ITERATIONS = 20
SRMPGD_LEARNING_RATE = 0.1
SRMPGD_SCANNING_WEIGHT = 500
