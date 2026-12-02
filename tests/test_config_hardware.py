"""Tests for hardware detection and Whisper profile resolution."""

from pathlib import Path

import pytest

from zabit.config import AppConfig, load_config, save_config
from zabit.hardware import GpuInfo, recommend_profile_for_gpu


def test_recommend_profile_cpu_only():
    assert recommend_profile_for_gpu(None) == ("cpu-fast", "int8")


def test_recommend_profile_3060ti():
    gpu = GpuInfo(name="NVIDIA GeForce RTX 3060 Ti", vram_mb=8192)
    assert recommend_profile_for_gpu(gpu) == ("gpu-fast", "float16")


def test_recommend_profile_mid_vram_gpu():
    gpu = GpuInfo(name="NVIDIA GeForce GTX 1660", vram_mb=6144)
    assert recommend_profile_for_gpu(gpu) == ("gpu-fast", "int8_float16")


def test_resolve_whisper_auto_cpu():
    cfg = AppConfig()
    resolved = cfg.resolve_whisper(gpu=None, detect_gpu=False)
    assert resolved.profile == "cpu-fast"
    assert resolved.model == "small"
    assert resolved.device == "cpu"
    assert resolved.compute_type == "int8"


def test_resolve_whisper_auto_gpu_with_model_override():
    cfg = AppConfig()
    cfg.whisper.model = "large-v3"
    gpu = GpuInfo(name="RTX 3060 Ti", vram_mb=8192)
    resolved = cfg.resolve_whisper(gpu=gpu, detect_gpu=False)
    assert resolved.profile == "gpu-fast"
    assert resolved.model == "large-v3"
    assert resolved.device == "cuda"
    assert resolved.compute_type == "float16"


def test_resolve_whisper_named_and_custom_profiles():
    cfg = AppConfig()
    cfg.whisper.profile = "cpu-balanced"
    r1 = cfg.resolve_whisper(detect_gpu=False)
    assert (r1.model, r1.device, r1.compute_type) == ("medium", "cpu", "int8")

    cfg.whisper.profile = "custom"
    cfg.whisper.model = "base"
    cfg.whisper.device = "cuda"
    cfg.whisper.compute_type = None
    r2 = cfg.resolve_whisper(detect_gpu=False)
    assert (r2.model, r2.device, r2.compute_type) == ("base", "cuda", "float16")


def test_resolve_whisper_invalid_profile_raises():
    cfg = AppConfig()
    cfg.whisper.profile = "nonexistent"
    with pytest.raises(ValueError, match="Geçersiz Whisper profili"):
        cfg.resolve_whisper(detect_gpu=False)


def test_save_and_load_config_roundtrip(tmp_path: Path):
    cfg_path = tmp_path / "config.toml"
    cfg = AppConfig()
    cfg.general.self_name = "Ali"
    cfg.vault.path = tmp_path / "Vault"
    cfg.recorder.backend = "obs"
    cfg.whisper.profile = "gpu-fast"
    cfg.whisper.backend = "api"
    save_config(cfg, cfg_path)

    loaded = load_config(cfg_path)
    assert loaded.general.self_name == "Ali"
    assert loaded.vault.path == tmp_path / "Vault"
    assert loaded.recorder.backend == "obs"
    assert loaded.whisper.profile == "gpu-fast"
    assert loaded.whisper.backend == "api"
