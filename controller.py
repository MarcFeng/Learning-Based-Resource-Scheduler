"""Portable frequency-controller core for the first software phase.

Purpose: capability discovery, explicit telemetry, validated decisions, fallback.
Context: demo.py supplies replay inputs and a dry-run backend; future Pi adapters
implement the same Backend interface. No machine-speed/power simulation exists.
Mapping: kHz describes a CPUFreq policy domain, not independent per-core clocks;
power=None means unavailable. Energy is integral P dt, not CPU utilization.
Flow: validate capability limits -> check sample -> ask policy -> check action
-> request backend operation -> latch fallback on any failure -> return audit row.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path
from typing import Callable, Protocol


@dataclass(frozen=True)
class Capabilities:
    policy: str
    related_cpus: tuple[int, ...]
    frequencies_khz: tuple[int, ...]
    governors: tuple[str, ...]


@dataclass(frozen=True)
class Telemetry:
    timestamp_s: float
    utilization: float
    temperature_c: float | None
    observed_frequency_khz: int | None
    power_w: float | None
    source: str  # synthetic or hardware; replay does not turn synthetic into measured.


class Backend(Protocol):
    """Future Pi adapter must report write errors rather than imply success."""
    mode: str
    def apply_frequency(self, frequency_khz: int) -> None: ...
    def fallback(self, governor: str) -> None: ...


class DryRunBackend:
    """Record intentions only; never write sysfs or fabricate observed frequency."""
    mode = "dry_run"

    def __init__(self):
        self.operations: list[tuple[str, int | str]] = []

    def apply_frequency(self, frequency_khz):
        self.operations.append(("request_frequency_khz", frequency_khz))

    def fallback(self, governor):
        self.operations.append(("request_governor", governor))


def discover(root: Path = Path("/sys/devices/system/cpu/cpufreq")) -> list[dict]:
    """Read Linux CPUFreq domains, keeping unsupported/missing attributes explicit.

    Reuses the earlier experiment's read-only discovery pattern. scaling_cur_freq
    is commonly a requested state, so it is kept separate from cpuinfo_cur_freq.
    Discovery never assumes a Raspberry Pi frequency table or modifies controls.
    """
    fields = ("related_cpus", "scaling_available_frequencies", "scaling_available_governors",
              "scaling_governor", "scaling_min_freq", "scaling_max_freq",
              "scaling_cur_freq", "cpuinfo_cur_freq", "scaling_driver")
    return [{"policy": p.name, **{name: (p / name).read_text().strip()
             if (p / name).exists() else None for name in fields}}
            for p in sorted(root.glob("policy*")) if p.is_dir()]


class Controller:
    """Run the same checked decision path for replay and later hardware adapters."""

    def __init__(self, capabilities: Capabilities, backend: Backend,
                 choose: Callable[[Telemetry, tuple[int, ...]], int], *,
                 min_khz: int, max_khz: int, fallback_governor: str,
                 temperature_limit_c: float, max_sample_age_s: float = 1.0,
                 require_power: bool = True):
        if type(min_khz) is not int or type(max_khz) is not int or min_khz <= 0 or min_khz > max_khz:
            raise ValueError("Frequency limits must be ordered integers in kHz.")
        if any(type(f) is not int or f <= 0 for f in capabilities.frequencies_khz):
            raise ValueError("Capability frequency entries must be positive integers.")
        self.allowed = tuple(sorted({f for f in capabilities.frequencies_khz if min_khz <= f <= max_khz}))
        if not self.allowed:
            raise ValueError("No explicitly supported frequency falls inside the limits.")
        if fallback_governor not in capabilities.governors:
            raise ValueError("Fallback governor must be available on this policy domain.")
        if not math.isfinite(temperature_limit_c) or max_sample_age_s <= 0 or not math.isfinite(max_sample_age_s):
            raise ValueError("Temperature and sample-age limits must be finite.")
        self.capabilities, self.backend, self.choose = capabilities, backend, choose
        self.fallback_governor, self.temperature_limit_c = fallback_governor, temperature_limit_c
        self.max_age, self.require_power, self.failure = max_sample_age_s, require_power, None

    def _check_sample(self, sample: Telemetry, now_s: float):
        if sample.source not in {"synthetic", "hardware"}:
            raise ValueError("Unknown telemetry provenance.")
        if not math.isfinite(now_s) or not math.isfinite(sample.timestamp_s):
            raise ValueError("Nonfinite timestamp.")
        if not 0 <= now_s - sample.timestamp_s <= self.max_age:
            raise ValueError("Stale or future telemetry.")
        if not math.isfinite(sample.utilization) or not 0 <= sample.utilization <= 1:
            raise ValueError("Utilization must be a finite fraction in [0, 1].")
        if sample.temperature_c is None or not math.isfinite(sample.temperature_c):
            raise ValueError("Temperature unavailable.")
        if sample.temperature_c >= self.temperature_limit_c:
            raise ValueError("Temperature limit reached.")
        if sample.power_w is None:
            if self.require_power:
                raise ValueError("Power unavailable; sensor-required mode cannot continue.")
        elif not math.isfinite(sample.power_w) or sample.power_w < 0:
            raise ValueError("Invalid power sample.")

    def step(self, sample: Telemetry, *, now_s: float) -> dict:
        """Latch failures; a dry-run success is an intention, not hardware proof."""
        requested = None
        status = "requested"
        try:
            if self.failure is not None:
                raise RuntimeError(self.failure)
            self._check_sample(sample, now_s)
            candidate = self.choose(sample, self.allowed)
            if type(candidate) is not int or candidate not in self.allowed:
                raise ValueError("Policy requested an unsupported or out-of-limit frequency.")
            requested = candidate  # Invalid policy objects never enter the JSON log.
            self.backend.apply_frequency(requested)
        except Exception as error:
            self.failure = self.failure or str(error)
            status = "fallback_requested"
            try:
                self.backend.fallback(self.fallback_governor)
            except Exception as fallback_error:
                status = "fallback_failed"
                self.failure += f"; fallback failed: {fallback_error}"
        serialized = asdict(sample)
        invalid_fields = [name for name, value in serialized.items()
                          if isinstance(value, float) and not math.isfinite(value)]
        for name in invalid_fields:
            serialized[name] = None  # Preserve JSON validity for faulty sensors.
        return {"telemetry": serialized, "invalid_nonfinite_fields": invalid_fields,
                "backend_mode": self.backend.mode,
                "policy_domain": self.capabilities.policy, "requested_frequency_khz": requested,
                "status": status, "reason": self.failure,
                "fallback_governor": self.fallback_governor if self.failure else None}


def energy_metrics(samples: list[Telemetry], duration_s: float) -> dict:
    """Trapezoid-integrate a complete power window; never fill missing data.

    Supplied sample timestamps must span duration exactly. Synthetic watts yield
    synthetic formula-check joules/EDP; only hardware-source samples can be
    labeled measured. Missing power or mixed provenance yields unavailable.
    """
    unavailable = {"energy_j": None, "edp_j_s": None, "status": "unavailable"}
    if len(samples) < 2 or not math.isfinite(duration_s) or duration_s <= 0:
        return unavailable
    sources = {s.source for s in samples}
    if len(sources) != 1 or not sources <= {"synthetic", "hardware"}:
        return unavailable
    if any(s.power_w is None or not math.isfinite(s.power_w) or s.power_w < 0
           or not math.isfinite(s.timestamp_s) for s in samples):
        return unavailable
    gaps = [b.timestamp_s - a.timestamp_s for a, b in zip(samples, samples[1:])]
    if any(gap <= 0 for gap in gaps) or not math.isclose(sum(gaps), duration_s, rel_tol=1e-9):
        return unavailable
    energy = sum((a.power_w + b.power_w) * .5 * gap
                 for a, b, gap in zip(samples, samples[1:], gaps))
    return {"energy_j": energy, "edp_j_s": energy * duration_s,
            "status": "synthetic_formula_check" if sources == {"synthetic"} else "measured"}
