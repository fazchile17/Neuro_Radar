"""Configuración versionada. Los umbrales son propuestas técnicas, no cortes clínicos."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_VERSION = "1.0.0"


@dataclass
class FilterConfig:
    highpass_hz: float = 0.1
    lowpass_hz: float = 45.0
    order: int = 4
    min_duration_s: float = 30.0
    edge_exclude_s: float = 5.0
    notch_hz: float | None = None
    notch_q: float = 30.0


@dataclass
class EpochConfig:
    tmin_s: float = -0.2
    tmax_s: float = 1.0
    baseline_tmin_s: float = -0.2
    baseline_tmax_s: float = 0.0
    reject_peak_uv: float = 150.0


@dataclass
class FeatureConfig:
    beta_hz: tuple[float, float] = (14.0, 21.0)
    theta_hz: tuple[float, float] = (3.0, 7.0)
    utla_hz: tuple[float, float] = (5.5, 10.5)
    beta_window_s: tuple[float, float] = (0.0, 0.2)
    theta_window_s: tuple[float, float] = (0.25, 0.37)
    beta_floor_v2: float = 1e-16
    min_rt_n: int = 5
    min_trials_sync: int = 8
    min_duration_theta_s: float = 4.0
    min_duration_beta_s: float = 2.0
    response_window_s: float = 1.0
    min_rt_s: float = 0.1


@dataclass
class QualityConfig:
    flat_std_uv: float = 0.1
    saturation_uv: float = 500.0
    saturation_fraction: float = 0.01
    clock_tolerance_samples: float = 1.0
    min_good_channel_fraction: float = 0.6
    line_noise_hz: float = 50.0
    line_noise_ratio: float = 5.0


@dataclass
class LimitConfig:
    max_bytes: int = 20_000_000
    max_samples: int = 2_000_000
    max_duration_s: float = 3600.0
    max_channels: int = 64


@dataclass
class ModelConfig:
    domain: str = "patrones_sinteticos_ABC"
    allowed_origins: tuple[str, ...] = ("sintetico",)
    min_participants_per_class: int = 4
    min_test_for_interval: int = 10
    c_grid: tuple[float, ...] = (0.1, 1.0, 10.0)


@dataclass
class TaskConfig:
    p_go: float = 0.7
    response_window_s: float = 1.0
    min_rt_s: float = 0.1
    isi_s: float = 1.5
    practice_trials: int = 4


@dataclass
class AppConfig:
    config_version: str = CONFIG_VERSION
    filter: FilterConfig = field(default_factory=FilterConfig)
    epochs: EpochConfig = field(default_factory=EpochConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    quality: QualityConfig = field(default_factory=QualityConfig)
    limits: LimitConfig = field(default_factory=LimitConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    task: TaskConfig = field(default_factory=TaskConfig)
    mastoid_names: tuple[str, ...] = ("M1", "M2", "A1", "A2", "TP9", "TP10")
    frontal_names: tuple[str, ...] = (
        "Fp1",
        "Fp2",
        "Fz",
        "F3",
        "F4",
        "F7",
        "F8",
        "AF3",
        "AF4",
        "AFz",
    )
    parietal_names: tuple[str, ...] = (
        "Pz",
        "P3",
        "P4",
        "P7",
        "P8",
        "CP1",
        "CP2",
        "CPz",
    )
    thresholds_note: str = (
        "Umbrales técnicos provisionales para el prototipo. "
        "No son cortes clínicos validados."
    )

    def to_dict(self) -> dict:
        return asdict(self)


def _overlay(dc, values: dict):
    if not values:
        return dc
    data = asdict(dc)
    for key, value in values.items():
        if key not in data:
            raise KeyError(key)
        data[key] = value
    return dc.__class__(**data)


def load_config(path: Path | None = None) -> AppConfig:
    cfg = AppConfig()
    if path is None:
        return cfg
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("config_version") not in {None, CONFIG_VERSION}:
        raise ValueError(
            f"Versión de configuración no soportada: {raw.get('config_version')}"
        )
    cfg.config_version = raw.get("config_version", CONFIG_VERSION)
    for name in ("filter", "epochs", "features", "quality", "limits", "model", "task"):
        if name in raw:
            current = getattr(cfg, name)
            try:
                setattr(cfg, name, _overlay(current, raw[name]))
            except KeyError as exc:
                raise ValueError(f"Clave de configuración desconocida en {name}: {exc}") from exc
    for name in ("mastoid_names", "frontal_names", "parietal_names"):
        if name in raw:
            setattr(cfg, name, tuple(raw[name]))
    if "thresholds_note" in raw:
        cfg.thresholds_note = str(raw["thresholds_note"])
    _validate(cfg)
    return cfg


def _validate(cfg: AppConfig) -> None:
    filt = cfg.filter
    if filt.highpass_hz <= 0 or filt.lowpass_hz <= filt.highpass_hz:
        raise ValueError("El filtro 0,1–45 Hz quedó mal configurado.")
    if filt.order < 1:
        raise ValueError("El orden del filtro debe ser positivo.")
    if not 0 < cfg.task.p_go < 1:
        raise ValueError("La proporción Go debe estar entre 0 y 1.")
    if cfg.limits.max_bytes < 1 or cfg.limits.max_samples < 1:
        raise ValueError("Los límites de archivo deben ser positivos.")


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]
