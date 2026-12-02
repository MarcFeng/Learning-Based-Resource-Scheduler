"""Exercise the real CPUFreq adapter's file operations on temporary fixtures.

Purpose: show Controller -> LinuxCPUFreqBackend integration without a Pi or live
sysfs. This is a filesystem/interface test, not a frequency or power simulator.
Flow: build policy fixture -> request -> inspect separate reported state ->
restore; then remove a fixture interface to demonstrate automatic fallback.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import tempfile

from controller import Controller, Telemetry
from pi_adapter import LinuxCPUFreqBackend


def fixture(directory: Path, original_governor: str) -> None:
    """Illustrative values only; no assumption about actual Pi capabilities."""
    directory.mkdir()
    fields = {"related_cpus": "0-3", "scaling_available_frequencies": "600000 1200000 1800000",
              "scaling_available_governors": "userspace schedutil performance",
              "scaling_governor": original_governor, "scaling_min_freq": "600000",
              "scaling_max_freq": "1800000", "scaling_setspeed": "1200000",
              "scaling_cur_freq": "1200000"}
    for key, value in fields.items():
        (directory / key).write_text(value + "\n")


def run_fixture_demo() -> dict:
    sample = Telemetry(0.0, .8, 45.0, 1200000, None, "synthetic")
    scenarios = []
    with tempfile.TemporaryDirectory(prefix="pi-adapter-fixture-") as temporary:
        for name, initial in (("normal_restore", "performance"),
                              ("missing_interface_fallback", "userspace")):
            path = Path(temporary) / name / "policy0"
            path.parent.mkdir()
            fixture(path, initial)
            with LinuxCPUFreqBackend(path) as backend:
                control = Controller(backend.capabilities, backend,
                                     lambda telemetry, allowed: allowed[-1],
                                     min_khz=600000, max_khz=1800000,
                                     fallback_governor="schedutil", temperature_limit_c=75,
                                     require_power=False)
                requested = control.step(sample, now_s=0.0)
                after_request = backend.status()
                fault = None
                if name == "missing_interface_fallback":
                    # Only this temporary file is removed, imitating a driver
                    # attribute disappearing. The adapter must not recreate it.
                    (path / "scaling_setspeed").unlink()
                    fault = control.step(sample, now_s=0.1)
                scenarios.append({"scenario": name, "initial_governor": initial,
                                  "request": requested, "state_after_request": after_request,
                                  "fault": fault})
            scenarios[-1]["final_governor"] = (path / "scaling_governor").read_text().strip()
            scenarios[-1]["speed_interface_exists"] = (path / "scaling_setspeed").exists()
    return {"system": platform.system(), "machine": platform.machine(),
            "python": platform.python_version(), "execution": "temporary_file_fixture",
            "hardware_validated": False, "sensor_attached": False,
            "frequency_values": "illustrative fixture only", "scenarios": scenarios}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    encoded = json.dumps(run_fixture_demo(), indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as handle:
            handle.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    main()
