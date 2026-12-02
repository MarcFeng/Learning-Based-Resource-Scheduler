"""Exercise the writable CPUFreq adapter against temporary files, never /sys.

Purpose/context: verify the existing Controller/Backend boundary before Pi use.
Mapping: frequency integers are kHz requests for one policy domain; independent
reported-frequency files stand in for driver observations, not simulated clocks.
Flow: build fixture -> enter a managed session -> request/fault -> inspect file
effects and restoration. Injected failures cover cleanup as well as control.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from controller import Controller, Telemetry
from pi_adapter import LinuxCPUFreqBackend


class LinuxCPUFreqBackendTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.policy = Path(self.temporary.name) / "policy0"
        self.policy.mkdir()
        self.attributes = {
            "related_cpus": "0 1 2 3", "scaling_available_frequencies": "600000 1200000 1800000",
            "scaling_available_governors": "userspace schedutil performance powersave",
            "scaling_governor": "schedutil", "scaling_setspeed": "<unsupported>",
            "scaling_min_freq": "600000", "scaling_max_freq": "1800000",
            "scaling_cur_freq": "600000",
        }
        for name, value in self.attributes.items():
            self.write(name, value)

    def write(self, name, value):
        (self.policy / name).write_text(f"{value}\n")

    def read(self, name):
        return (self.policy / name).read_text().strip()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.policy.iterdir()}

    def test_constructor_discovers_without_mutating_controls(self):
        before = self.snapshot()
        backend = LinuxCPUFreqBackend(self.policy)
        self.assertEqual(backend.capabilities.policy, "policy0")
        self.assertEqual(backend.capabilities.related_cpus, (0, 1, 2, 3))
        self.assertEqual(backend.capabilities.frequencies_khz, (600000, 1200000, 1800000))
        self.assertEqual(before, self.snapshot())

    def test_cpu_list_ranges_and_duplicate_frequency_entries(self):
        self.write("related_cpus", "0-2,4 6-7")
        self.write("scaling_available_frequencies", "1800000 600000 600000 1200000")
        backend = LinuxCPUFreqBackend(self.policy)
        self.assertEqual(backend.capabilities.related_cpus, (0, 1, 2, 4, 6, 7))
        self.assertEqual(backend.capabilities.frequencies_khz, (600000, 1200000, 1800000))

    def test_missing_or_invalid_frequency_table_is_not_guessed(self):
        for value in ("", "0 1200000", "-1", "not-a-frequency"):
            with self.subTest(value=value):
                self.write("scaling_available_frequencies", value)
                with self.assertRaises(ValueError):
                    LinuxCPUFreqBackend(self.policy)
        (self.policy / "scaling_available_frequencies").unlink()
        with self.assertRaises(FileNotFoundError):
            LinuxCPUFreqBackend(self.policy)
        self.assertEqual(self.read("scaling_governor"), "schedutil")

    def test_missing_userspace_or_setspeed_refuses_start_without_writes(self):
        self.write("scaling_available_governors", "schedutil performance")
        backend = LinuxCPUFreqBackend(self.policy)
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError, "userspace"):
            backend.__enter__()
        self.assertEqual(before, self.snapshot())
        self.write("scaling_available_governors", self.attributes["scaling_available_governors"])
        (self.policy / "scaling_setspeed").unlink()
        backend = LinuxCPUFreqBackend(self.policy)
        before = self.snapshot()
        with self.assertRaises(FileNotFoundError):
            backend.__enter__()
        self.assertEqual(before, self.snapshot())

    def test_session_requests_supported_frequency_and_restores_governor(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            self.assertEqual(self.read("scaling_governor"), "userspace")
            backend.apply_frequency(1200000)
            self.assertEqual(self.read("scaling_setspeed"), "1200000")
            self.assertEqual(self.read("scaling_min_freq"), "600000")
            self.assertEqual(self.read("scaling_max_freq"), "1800000")
        self.assertEqual(self.read("scaling_governor"), "schedutil")
        self.assertFalse(backend.status()["active"])

    def test_original_userspace_request_is_restored_too(self):
        self.write("scaling_governor", "userspace")
        self.write("scaling_setspeed", "1200000")
        with LinuxCPUFreqBackend(self.policy) as backend:
            backend.apply_frequency(1800000)
        self.assertEqual(self.read("scaling_governor"), "userspace")
        self.assertEqual(self.read("scaling_setspeed"), "1200000")

    def test_body_exception_and_keyboard_interrupt_restore_original_state(self):
        for error in (ValueError("body-failed"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__), self.assertRaises(type(error)):
                with LinuxCPUFreqBackend(self.policy) as backend:
                    backend.apply_frequency(1200000)
                    raise error
            self.assertEqual(self.read("scaling_governor"), "schedutil")

    def test_operations_require_an_active_session_and_closed_session_is_not_reused(self):
        backend = LinuxCPUFreqBackend(self.policy)
        with self.assertRaises(RuntimeError):
            backend.apply_frequency(1200000)
        with self.assertRaises(RuntimeError):
            backend.fallback("schedutil")
        with backend:
            with self.assertRaises(RuntimeError):
                backend.__enter__()
        for operation in (lambda: backend.apply_frequency(1200000), backend.__enter__):
            with self.assertRaises(RuntimeError):
                operation()
        backend.close()  # Completed cleanup is idempotent.

    def test_invalid_requests_do_not_write_and_disarm_the_session(self):
        for value in (True, False, 1200000.0, "1200000", 0, 900000, 2400000):
            with self.subTest(value=value), LinuxCPUFreqBackend(self.policy) as backend:
                before = self.read("scaling_setspeed")
                with self.assertRaises(ValueError):
                    backend.apply_frequency(value)
                self.assertEqual(self.read("scaling_setspeed"), before)
                with self.assertRaisesRegex(RuntimeError, "disarmed"):
                    backend.apply_frequency(1200000)

    def test_current_limits_and_advertised_states_are_rechecked(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            self.write("scaling_max_freq", "1200000")
            with self.assertRaisesRegex(ValueError, "current CPUFreq limits"):
                backend.apply_frequency(1800000)
        self.write("scaling_max_freq", "1800000")
        with LinuxCPUFreqBackend(self.policy) as backend:
            self.write("scaling_available_frequencies", "600000 1200000")
            with self.assertRaisesRegex(ValueError, "no longer advertised"):
                backend.apply_frequency(1800000)

    def test_external_governor_change_prevents_a_frequency_write(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            self.write("scaling_governor", "powersave")
            before = self.read("scaling_setspeed")
            with self.assertRaisesRegex(RuntimeError, "Another governor"):
                backend.apply_frequency(1200000)
            self.assertEqual(self.read("scaling_setspeed"), before)

    def test_status_keeps_requested_and_reported_frequency_separate(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            backend.apply_frequency(1800000)
            status = backend.status()
            self.assertEqual(status["last_requested_frequency_khz"], 1800000)
            self.assertEqual(status["scaling_cur_freq_khz"], 600000)
            self.assertIsNone(status["hardware_frequency_khz"])
            self.write("cpuinfo_cur_freq", "1200000")
            self.assertEqual(backend.status()["hardware_frequency_khz"], 1200000)

    def test_fallback_changes_governor_and_latches_frequency_control(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            backend.fallback("performance")
            self.assertEqual(self.read("scaling_governor"), "performance")
            with self.assertRaisesRegex(RuntimeError, "disarmed"):
                backend.apply_frequency(1200000)
        self.assertEqual(self.read("scaling_governor"), "performance")

    def test_successful_fallback_from_userspace_survives_context_exit(self):
        # Cleanup must not undo an automatic fallback by restoring the previous
        # manual userspace mode or reasserting its old frequency request.
        self.write("scaling_governor", "userspace")
        self.write("scaling_setspeed", "1200000")
        with LinuxCPUFreqBackend(self.policy) as backend:
            backend.apply_frequency(1800000)
            backend.fallback("schedutil")
        self.assertEqual(self.read("scaling_governor"), "schedutil")
        self.assertEqual(self.read("scaling_setspeed"), "1800000")

    def test_unavailable_or_userspace_fallback_is_rejected_without_governor_change(self):
        for governor in ("userspace", "missing-governor"):
            with self.subTest(governor=governor), LinuxCPUFreqBackend(self.policy) as backend:
                with self.assertRaises(ValueError):
                    backend.fallback(governor)
                self.assertEqual(self.read("scaling_governor"), "userspace")
                self.assertTrue(backend.status()["disarmed"])

    def test_disappeared_control_file_is_not_recreated(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            (self.policy / "scaling_setspeed").unlink()
            with self.assertRaises(FileNotFoundError):
                backend.apply_frequency(1200000)
            self.assertFalse((self.policy / "scaling_setspeed").exists())
        self.assertEqual(self.read("scaling_governor"), "schedutil")

    def test_startup_partial_write_failure_rolls_back(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_write = backend._write
        def fail_after_switch(attribute, value):
            original_write(attribute, value)
            if attribute == "scaling_governor" and value == "userspace":
                raise PermissionError("startup-write-failed")
        with patch.object(backend, "_write", side_effect=fail_after_switch):
            with self.assertRaisesRegex(PermissionError, "startup-write-failed"):
                backend.__enter__()
        self.assertEqual(self.read("scaling_governor"), "schedutil")
        self.assertFalse(backend.status()["active"])

    def test_startup_keyboard_interrupt_also_rolls_back(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_write = backend._write
        def interrupt_after_switch(attribute, value):
            original_write(attribute, value)
            if value == "userspace":
                raise KeyboardInterrupt()
        with patch.object(backend, "_write", side_effect=interrupt_after_switch):
            with self.assertRaises(KeyboardInterrupt):
                backend.__enter__()
        self.assertEqual(self.read("scaling_governor"), "schedutil")

    def test_governor_readback_mismatch_is_not_reported_as_started(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_read = backend._read
        def mismatched_once(attribute):
            value = original_read(attribute)
            if attribute == "scaling_governor" and value == "userspace":
                return "performance"
            return value
        with patch.object(backend, "_read", side_effect=mismatched_once):
            with self.assertRaisesRegex(OSError, "not reflected"):
                backend.__enter__()
        self.assertEqual(self.read("scaling_governor"), "schedutil")

    def test_controller_permission_failure_requests_available_fallback(self):
        with LinuxCPUFreqBackend(self.policy) as backend:
            original_write = backend._write
            def deny_frequency(attribute, value):
                if attribute == "scaling_setspeed":
                    raise PermissionError("frequency-permission-denied")
                original_write(attribute, value)
            controller = Controller(backend.capabilities, backend, lambda sample, allowed: allowed[-1],
                                    min_khz=600000, max_khz=1800000,
                                    fallback_governor="schedutil", temperature_limit_c=75)
            sample = Telemetry(1.0, .5, 40.0, 600000, 2.0, "synthetic")
            with patch.object(backend, "_write", side_effect=deny_frequency):
                row = controller.step(sample, now_s=1.1)
            self.assertEqual(row["status"], "fallback_requested")
            self.assertIn("frequency-permission-denied", row["reason"])
            self.assertEqual(self.read("scaling_governor"), "schedutil")
            self.assertTrue(backend.status()["disarmed"])

    def test_restoration_failure_is_visible_and_can_be_retried(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_write = backend._write
        def deny_restore(attribute, value):
            if attribute == "scaling_governor" and value == "schedutil":
                raise PermissionError("restore-denied")
            original_write(attribute, value)
        with patch.object(backend, "_write", side_effect=deny_restore):
            with self.assertRaisesRegex(PermissionError, "restore-denied"):
                with backend:
                    backend.apply_frequency(1200000)
        self.assertTrue(backend.status()["active"])
        self.assertTrue(backend.status()["disarmed"])
        backend.close()
        self.assertEqual(self.read("scaling_governor"), "schedutil")
        self.assertFalse(backend.status()["active"])

    def test_userspace_restore_validates_saved_request_before_changing_governor(self):
        self.write("scaling_governor", "userspace")
        self.write("scaling_setspeed", "1200000")
        backend = LinuxCPUFreqBackend(self.policy)
        backend.__enter__()
        try:
            # A changed policy limit makes the old manual request inadmissible.
            # Cleanup must leave the current automatic governor running until
            # restoration is possible, not enter userspace and then fail.
            self.write("scaling_governor", "schedutil")
            self.write("scaling_max_freq", "600000")
            with self.assertRaisesRegex(ValueError, "current CPUFreq limits"):
                backend.close()
            self.assertEqual(self.read("scaling_governor"), "schedutil")
            self.assertTrue(backend.status()["disarmed"])
            self.assertTrue(backend.status()["active"])
            self.write("scaling_max_freq", "1800000")
            backend.close()
            self.assertEqual(self.read("scaling_governor"), "userspace")
            self.assertEqual(self.read("scaling_setspeed"), "1200000")
            self.assertFalse(backend.status()["active"])
        finally:
            self.write("scaling_max_freq", "1800000")
            backend.close()

    def test_body_error_is_retained_when_cleanup_also_fails(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_write = backend._write
        def deny_restore(attribute, value):
            if value == "schedutil":
                raise OSError("restore-failed")
            original_write(attribute, value)
        with patch.object(backend, "_write", side_effect=deny_restore):
            with self.assertRaisesRegex(RuntimeError, "body-failed.*restoration failed.*restore-failed"):
                with backend:
                    raise ValueError("body-failed")
        backend.close()

    def test_startup_and_rollback_errors_are_both_visible(self):
        backend = LinuxCPUFreqBackend(self.policy)
        original_write = backend._write
        def fail_both(attribute, value):
            if value == "userspace":
                original_write(attribute, value)
                raise OSError("start-failed")
            raise OSError("restore-failed")
        with patch.object(backend, "_write", side_effect=fail_both):
            with self.assertRaisesRegex(RuntimeError, "start-failed.*restoration failed.*restore-failed"):
                backend.__enter__()
        backend.close()


if __name__ == "__main__":
    unittest.main()
