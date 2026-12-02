"""Linux CPUFreq backend for the portable Controller, including Pi deployments.

Purpose/context: implement Backend using an explicitly selected policy directory.
Construction is read-only. A with-block owns the governor change and restoration;
tests use ordinary temporary files with the same attribute names as Linux sysfs.
Mapping: an integer action is one supported frequency in kHz for the entire
CPUFreq policy domain, not a voltage command or an independent core frequency.
Flow: discover -> enter userspace -> validate/request -> fallback if needed ->
restore on exit. Requests never stand in for observed hardware frequency.
"""
from __future__ import annotations

import os
from pathlib import Path

from controller import Capabilities


class LinuxCPUFreqBackend:
    """Explicit, context-managed frequency access; no sudo or live default path.

    Requires a discrete frequency table and userspace governor support. It never
    changes min/max limits or thermal controls. The caller must ensure no other
    program is concurrently managing this CPUFreq domain. Restoration is best
    effort on normal exit, exceptions and Ctrl+C; SIGKILL/power loss cannot run
    Python cleanup. A successfully selected automatic fallback stays active on
    exit. Any restoration failure is raised, never reported as success.
    """

    mode = "cpufreq_sysfs"

    def __init__(self, policy_directory: Path):
        self.path = Path(policy_directory)
        if not self.path.is_dir():
            raise FileNotFoundError(f"CPUFreq policy directory missing: {self.path}")
        frequencies = tuple(sorted(set(map(int, self._read("scaling_available_frequencies").split()))))
        if not frequencies or min(frequencies) <= 0:
            raise ValueError("An explicit positive supported-frequency table is required.")
        # Accept both space-separated CPU IDs and Linux CPU-list ranges.
        cpus = set()
        for token in self._read("related_cpus").replace(",", " ").split():
            ends = tuple(map(int, token.split("-")))
            if len(ends) == 1:
                cpus.add(ends[0])
            elif len(ends) == 2 and 0 <= ends[0] <= ends[1]:
                cpus.update(range(ends[0], ends[1] + 1))
            else:
                raise ValueError("Invalid CPU list.")
        if not cpus or min(cpus) < 0:
            raise ValueError("A nonempty related-CPU list is required.")
        self.capabilities = Capabilities(self.path.name, tuple(sorted(cpus)), frequencies,
                                        tuple(self._read("scaling_available_governors").split()))
        self._active = self._closed = self._failed = False
        self._original_governor = self._original_speed = None
        self._fallback_governor = None
        self.last_requested_frequency_khz = None

    def _read(self, attribute: str) -> str:
        return (self.path / attribute).read_text(encoding="ascii").strip()

    def _write(self, attribute: str, value: str | int) -> None:
        # No O_CREAT: a disappearing driver attribute must raise rather than
        # silently create a regular file. O_TRUNC also keeps fixtures accurate.
        descriptor = os.open(self.path / attribute, os.O_WRONLY | os.O_TRUNC)
        with os.fdopen(descriptor, "w", encoding="ascii") as stream:
            stream.write(f"{value}\n")

    def _governor(self, value: str) -> None:
        if value not in self._read("scaling_available_governors").split():
            raise ValueError(f"Governor unavailable: {value}")
        if self._read("scaling_governor") != value:
            self._write("scaling_governor", value)
        if self._read("scaling_governor") != value:
            raise OSError("Governor request was not reflected by the driver.")

    def _validate_frequency(self, value: int) -> None:
        if type(value) is not int or value not in self.capabilities.frequencies_khz:
            raise ValueError("Frequency must be a supported integer in kHz.")
        # Limits can change while the process runs; do not rely on a startup
        # snapshot. Do not widen them just to satisfy a policy request.
        minimum, maximum = int(self._read("scaling_min_freq")), int(self._read("scaling_max_freq"))
        if not minimum <= value <= maximum:
            raise ValueError("Frequency is outside the current CPUFreq limits.")
        if value not in map(int, self._read("scaling_available_frequencies").split()):
            raise ValueError("Frequency is no longer advertised by the driver.")

    def __enter__(self):
        if self._active or self._closed:
            raise RuntimeError("Create a new backend for each control session.")
        if "userspace" not in self._read("scaling_available_governors").split():
            raise RuntimeError("This driver does not expose the userspace governor.")
        if not (self.path / "scaling_setspeed").is_file():
            raise FileNotFoundError("scaling_setspeed is unavailable; direct requests unsupported.")
        self._original_governor = self._read("scaling_governor")
        if self._original_governor not in self._read("scaling_available_governors").split():
            raise ValueError("Original governor is not advertised by the driver.")
        # Outside userspace, scaling_setspeed may report '<unsupported>'.
        # Preserve a request only when returning to an original userspace session.
        if self._original_governor == "userspace":
            self._original_speed = int(self._read("scaling_setspeed"))
            self._validate_frequency(self._original_speed)
        self._active = True
        try:
            if self._original_governor != "userspace":
                self._governor("userspace")
            return self
        except BaseException as start_error:
            # Catch Ctrl+C as well as I/O errors during the startup transition.
            try:
                self.close()
            except Exception as restore_error:
                raise RuntimeError(f"Startup failed: {start_error}; restoration failed: {restore_error}") from start_error
            raise

    def _require_active(self):
        if not self._active:
            raise RuntimeError("Use the backend inside a with-block before requesting control.")

    def apply_frequency(self, frequency_khz: int) -> None:
        self._require_active()
        try:
            if self._failed:
                raise RuntimeError("Control session is disarmed after a failure or fallback.")
            self._validate_frequency(frequency_khz)
            if self._read("scaling_governor") != "userspace":
                raise RuntimeError("Another governor is active; refusing frequency control.")
            self._write("scaling_setspeed", frequency_khz)
            self.last_requested_frequency_khz = frequency_khz
        except BaseException:
            self._failed = True
            raise

    def fallback(self, governor: str) -> None:
        self._require_active()
        self._failed = True  # Even a failed fallback must not silently resume RL.
        if governor == "userspace":
            raise ValueError("Fallback requires an automatic governor, not userspace.")
        self._governor(governor)
        self._fallback_governor = governor

    def status(self) -> dict:
        """Read reported states without requiring hardware to match a request."""
        def optional_frequency(attribute):
            try:
                return int(self._read(attribute))
            except FileNotFoundError:
                return None
        return {"policy": self.capabilities.policy, "active": self._active,
                "disarmed": self._failed, "governor": self._read("scaling_governor"),
                "last_requested_frequency_khz": self.last_requested_frequency_khz,
                "scaling_cur_freq_khz": optional_frequency("scaling_cur_freq"),
                "hardware_frequency_khz": optional_frequency("cpuinfo_cur_freq")}

    def close(self) -> None:
        """Restore normal state, or retain confirmed fallback; errors are retryable."""
        if not self._active:
            return
        self._failed = True
        target = self._fallback_governor or self._original_governor
        if target == "userspace":
            self._validate_frequency(self._original_speed)
        self._governor(target)
        if target == "userspace":
            self._write("scaling_setspeed", self._original_speed)
        self._active, self._closed = False, True

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self.close()
        except Exception as restore_error:
            if exc_value is not None:
                raise RuntimeError(f"Control failed: {exc_value}; restoration failed: {restore_error}") from restore_error
            raise
        return False
