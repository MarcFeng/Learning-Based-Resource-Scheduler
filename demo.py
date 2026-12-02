"""Demonstrate the portable controller with synthetic input and dry-run actions.

Purpose/context: a phase-one software integration demo; no Pi, sensor, privileged
writes, physics simulator or learned energy policy is needed. Temporary files
use Linux's CPUFreq names so read-only discovery exercises the future adapter.
Flow: create fixture domain -> discover -> replay controller decisions/faults ->
write JSON evidence. Optional SB3 smoke checks library inference, not learning.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import platform
import tempfile

from controller import Capabilities, Controller, DryRunBackend, Telemetry, discover, energy_metrics


def demand_policy(sample, frequencies):
    """A development test policy, not a clone of any Linux governor or RL policy."""
    return frequencies[-1] if sample.utilization >= .6 else frequencies[0]


def library_smoke(capabilities):
    """Check the existing SB3 prediction interface with explicitly untrained weights.

    This is a plumbing test. Power observations, reward design and trained
    frequency weights require a later validated data/transition contract.
    """
    import gymnasium as gym
    import numpy as np
    import torch
    from stable_baselines3.common.policies import ActorCriticPolicy
    torch.manual_seed(0)
    torch.set_num_threads(1)
    policy = ActorCriticPolicy(gym.spaces.Box(0, 1, (3,), dtype=np.float32),
                              gym.spaces.Discrete(len(capabilities.frequencies_khz)),
                              lambda _: 0.0, net_arch={"pi": [16], "vf": [16]})
    policy.set_training_mode(False)
    def choose(sample, frequencies):
        observation = np.array([sample.utilization, sample.temperature_c / 100,
                                sample.observed_frequency_khz / max(frequencies)], dtype=np.float32)
        action, _ = policy.predict(observation, deterministic=True)
        return frequencies[int(action)]
    return choose


def run_demo(use_rl_smoke=False):
    """Exercise normal requests and faults through the same controller class."""
    with tempfile.TemporaryDirectory(prefix="cpufreq-fixture-") as temporary:
        domain = Path(temporary) / "policy0"
        domain.mkdir()
        # Illustrative test values only: never a claim of Pi-supported states.
        attributes = {"related_cpus": "0 1 2 3", "scaling_available_frequencies": "600000 1200000 1800000",
                      "scaling_available_governors": "userspace schedutil performance",
                      "scaling_governor": "schedutil", "scaling_driver": "fixture-only",
                      "scaling_min_freq": "600000", "scaling_max_freq": "1800000",
                      "scaling_cur_freq": "600000"}
        for key, value in attributes.items():
            (domain / key).write_text(value)
        records = discover(Path(temporary))
        record = records[0]
        capabilities = Capabilities(record["policy"], tuple(map(int, record["related_cpus"].split())),
                                    tuple(map(int, record["scaling_available_frequencies"].split())),
                                    tuple(record["scaling_available_governors"].split()))
        original = {name: (domain / name).read_text() for name in attributes}
        choose = library_smoke(capabilities) if use_rl_smoke else demand_policy
        good = Telemetry(0.0, .8, 45.0, 600000, None, "synthetic")
        results = []

        class FailedBackend(DryRunBackend):
            def apply_frequency(self, frequency_khz):
                raise OSError("injected frequency-interface failure")

        for scenario, sample, now, require_power, backend in [
            ("software_only_without_sensor", good, 0.0, False, DryRunBackend()),
            ("low_load", replace(good, utilization=.2), 0.0, False, DryRunBackend()),
            ("sensor_required_but_missing", good, 0.0, True, DryRunBackend()),
            ("temperature_guard", replace(good, temperature_c=80), 0.0, False, DryRunBackend()),
            ("stale_telemetry", good, 2.0, False, DryRunBackend()),
            ("frequency_interface_failure", good, 0.0, False, FailedBackend()),
        ]:
            control = Controller(capabilities, backend, choose, min_khz=600000, max_khz=1800000,
                                 fallback_governor="schedutil", temperature_limit_c=75,
                                 require_power=require_power)
            decision = control.step(sample, now_s=now)
            results.append({"scenario": scenario, **decision, "operations": backend.operations})
        # Assert discovery/control did not change even the temporary sysfs fixture.
        assert original == {name: (domain / name).read_text() for name in attributes}
        formula_samples = [replace(good, timestamp_s=t, power_w=2.0) for t in (0., 1., 2.)]
        return {"phase": "software_core_feasibility", "system": platform.system(),
                "machine": platform.machine(), "sensor_attached": False,
                "telemetry_source": "synthetic", "actuation": "dry_run",
                "policy": "SB3_untrained_inference_smoke" if use_rl_smoke else "development_demand_rule",
                "frequencies_and_temperature_limit": "fixture values; not verified Pi capabilities or limits",
                "capability_discovery": records, "decisions": results,
                "physical_energy": energy_metrics([good, replace(good, timestamp_s=2)], 2),
                "synthetic_formula_check": energy_metrics(formula_samples, 2),
                "fixture_files_unchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rl-smoke", action="store_true")
    parser.add_argument("--discover", action="store_true", help="read real host CPUFreq metadata only")
    args = parser.parse_args()
    result = {"mode": "read_only_discovery", "domains": discover()} if args.discover else run_demo(args.rl_smoke)
    encoded = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as handle:
            handle.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
