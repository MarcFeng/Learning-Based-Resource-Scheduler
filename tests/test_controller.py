"""Verify phase-one frequency/safety/telemetry behavior without Pi hardware.

Purpose/context: exercise controller.py through dry-run operations and temporary
CPUFreq-shaped files. Fixture frequencies/temperatures are test values, not Pi
capabilities or certified protection thresholds. No real sysfs path is written.
Mappings: kHz actions belong to one policy domain; P(W)*dt(s) integrates to J,
and EDP multiplies energy by the measured-window duration. Missing power is None.
Flow: build explicit fixtures -> run a decision or fault -> inspect intentions,
latched state and provenance; independently check known energy arithmetic.
"""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from controller import (Capabilities, Controller, DryRunBackend, Telemetry,
                        discover, energy_metrics)


CAPABILITIES = Capabilities("policy0", (0, 1, 2, 3),
                            (600000, 1200000, 1800000),
                            ("userspace", "schedutil"))
SAMPLE = Telemetry(10.0, .5, 40.0, 1200000, 2.0, "synthetic")


class FailingBackend(DryRunBackend):
    """Inject request/fallback errors at the hardware adapter boundary only."""

    def __init__(self, *, fail_apply=True, fail_fallback=False):
        super().__init__()
        self.fail_apply, self.fail_fallback = fail_apply, fail_fallback

    def apply_frequency(self, frequency_khz):
        super().apply_frequency(frequency_khz)
        if self.fail_apply:
            raise OSError("injected frequency write failure")

    def fallback(self, governor):
        super().fallback(governor)
        if self.fail_fallback:
            raise OSError("injected governor write failure")


class ControllerTests(unittest.TestCase):
    def make_controller(self, *, backend=None, choose=None, **overrides):
        """Keep safety settings explicit and independent of physical hardware."""
        options = dict(min_khz=600000, max_khz=1800000,
                       fallback_governor="schedutil", temperature_limit_c=75.0,
                       max_sample_age_s=1.0, require_power=True)
        options.update(overrides)
        return Controller(CAPABILITIES, backend or DryRunBackend(),
                          choose or (lambda sample, allowed: allowed[1]), **options)

    def assert_fallback(self, sample, *, now_s=10.1, **options):
        controller = self.make_controller(**options)
        row = controller.step(sample, now_s=now_s)
        self.assertEqual(row["status"], "fallback_requested")
        self.assertIsNotNone(row["reason"])
        self.assertEqual(controller.backend.operations,
                         [("request_governor", "schedutil")])
        self.assertIsNone(row["requested_frequency_khz"])
        return row

    def test_valid_sample_requests_only_an_allowed_frequency(self):
        controller = self.make_controller(min_khz=1000000, max_khz=1600000,
                                          choose=lambda sample, allowed: allowed[0])
        self.assertEqual(controller.allowed, (1200000,))
        row = controller.step(SAMPLE, now_s=10.1)
        self.assertEqual(row["status"], "requested")
        self.assertEqual(row["backend_mode"], "dry_run")
        self.assertEqual(row["requested_frequency_khz"], 1200000)
        self.assertEqual(row["telemetry"]["observed_frequency_khz"], 1200000)
        self.assertIsNone(row["reason"])
        self.assertIsNone(row["fallback_governor"])
        self.assertEqual(controller.backend.operations,
                         [("request_frequency_khz", 1200000)])

    def test_frequency_limits_reject_boolean_noninteger_empty_and_reversed(self):
        for limits in ((True, 1800000), (600000, False), (600000.0, 1800000),
                       (1800000, 600000), (700000, 800000)):
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                self.make_controller(min_khz=limits[0], max_khz=limits[1])

    def test_capability_frequency_entries_must_be_positive_integers(self):
        for frequencies in ((True,), (0,), (-1,), (1200000.0,), ()):
            with self.subTest(frequencies=frequencies), self.assertRaises(ValueError):
                Controller(replace(CAPABILITIES, frequencies_khz=frequencies),
                           DryRunBackend(), lambda sample, allowed: allowed[0],
                           min_khz=600000, max_khz=1800000,
                           fallback_governor="schedutil", temperature_limit_c=75)

    def test_unavailable_fallback_governor_rejected_before_control(self):
        with self.assertRaises(ValueError):
            self.make_controller(fallback_governor="invented_governor")

    def test_nonfinite_or_nonpositive_safety_limits_rejected(self):
        for options in ({"temperature_limit_c": float("nan")},
                        {"temperature_limit_c": float("inf")},
                        {"max_sample_age_s": 0}, {"max_sample_age_s": -1},
                        {"max_sample_age_s": float("inf")}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.make_controller(**options)

    def test_stale_future_or_nonfinite_timestamps_trigger_fallback(self):
        for sample, now in ((replace(SAMPLE, timestamp_s=8.0), 10.1),
                            (replace(SAMPLE, timestamp_s=10.2), 10.1),
                            (replace(SAMPLE, timestamp_s=float("nan")), 10.1),
                            (SAMPLE, float("inf"))):
            with self.subTest(sample=sample, now=now):
                self.assert_fallback(sample, now_s=now)

    def test_invalid_utilization_temperature_power_and_provenance_fail_closed(self):
        samples = [replace(SAMPLE, utilization=value)
                   for value in (-.1, 1.1, float("nan"), float("inf"))]
        samples += [replace(SAMPLE, temperature_c=value)
                    for value in (None, float("nan"), 75.0, 80.0)]
        samples += [replace(SAMPLE, power_w=value)
                    for value in (-1, float("nan"), float("inf"))]
        samples.append(replace(SAMPLE, source="unverified"))
        for sample in samples:
            with self.subTest(sample=sample):
                self.assert_fallback(sample)

    def test_missing_power_requires_explicit_performance_only_mode(self):
        missing = replace(SAMPLE, power_w=None)
        self.assert_fallback(missing)
        controller = self.make_controller(require_power=False)
        row = controller.step(missing, now_s=10.1)
        self.assertEqual(row["status"], "requested")
        self.assertIsNone(row["telemetry"]["power_w"])

    def test_bad_policy_actions_trigger_fallback_without_frequency_request(self):
        for action in (True, False, 1200000.0, 900000, 2400000, None):
            with self.subTest(action=action):
                controller = self.make_controller(choose=lambda sample, allowed: action)
                row = controller.step(SAMPLE, now_s=10.1)
                self.assertEqual(row["status"], "fallback_requested")
                self.assertIn("unsupported", row["reason"])
                self.assertEqual(controller.backend.operations,
                                 [("request_governor", "schedutil")])

    def test_policy_exception_also_requests_fallback(self):
        def broken_policy(sample, allowed):
            raise RuntimeError("injected policy failure")
        controller = self.make_controller(choose=broken_policy)
        row = controller.step(SAMPLE, now_s=10.1)
        self.assertEqual(row["status"], "fallback_requested")
        self.assertIn("policy failure", row["reason"])

    def test_rejected_policy_values_keep_fault_logs_strictly_json_serializable(self):
        # A rejected candidate is not an issued frequency request. Fault logs
        # must survive even when the policy returns NaN or a non-JSON object.
        for candidate in (float("nan"), float("inf"), object()):
            with self.subTest(candidate=candidate):
                controller = self.make_controller(choose=lambda sample, allowed: candidate)
                row = controller.step(SAMPLE, now_s=10.1)
                self.assertEqual(row["status"], "fallback_requested")
                self.assertIsNone(row["requested_frequency_khz"])
                encoded = json.dumps(row, allow_nan=False)
                self.assertIsNone(json.loads(encoded)["requested_frequency_khz"])

    def test_backend_frequency_failure_requests_governor_and_latches(self):
        backend = FailingBackend()
        calls = []
        def choose(sample, allowed):
            calls.append(sample)
            return allowed[0]
        controller = self.make_controller(backend=backend, choose=choose)
        first = controller.step(SAMPLE, now_s=10.1)
        second = controller.step(SAMPLE, now_s=10.2)
        self.assertEqual(first["status"], "fallback_requested")
        self.assertEqual(second["status"], "fallback_requested")
        self.assertEqual(len(calls), 1)  # A valid later sample cannot silently resume RL.
        self.assertEqual(backend.operations,
                         [("request_frequency_khz", 600000),
                          ("request_governor", "schedutil"),
                          ("request_governor", "schedutil")])

    def test_fallback_failure_is_not_reported_as_success(self):
        backend = FailingBackend(fail_fallback=True)
        controller = self.make_controller(backend=backend)
        row = controller.step(SAMPLE, now_s=10.1)
        self.assertEqual(row["status"], "fallback_failed")
        self.assertIn("frequency write failure", row["reason"])
        self.assertIn("governor write failure", row["reason"])
        self.assertIsNotNone(controller.failure)

    def test_discovery_keeps_missing_fields_explicit_and_never_mutates_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            policy = root / "policy0"
            policy.mkdir()
            files = {"related_cpus": "0 1 2 3\n", "scaling_cur_freq": "1200000\n",
                     "scaling_available_frequencies": "600000 1200000 1800000\n"}
            for name, value in files.items():
                (policy / name).write_text(value)
            (root / "policy-file").write_text("not a policy directory")
            before = {str(p.relative_to(root)): p.read_bytes()
                      for p in root.rglob("*") if p.is_file()}
            records = discover(root)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["related_cpus"], "0 1 2 3")
            self.assertEqual(records[0]["scaling_cur_freq"], "1200000")
            self.assertIsNone(records[0]["cpuinfo_cur_freq"])
            self.assertIsNone(records[0]["scaling_available_governors"])
            after = {str(p.relative_to(root)): p.read_bytes()
                     for p in root.rglob("*") if p.is_file()}
            self.assertEqual(before, after)
            self.assertEqual(discover(root / "missing"), [])


class EnergyMetricsTests(unittest.TestCase):
    def window(self, *, source="synthetic", powers=(2.0, 2.0), times=(0.0, 2.0)):
        return [replace(SAMPLE, source=source, timestamp_s=t, power_w=p)
                for t, p in zip(times, powers)]

    def test_known_power_window_and_edp_have_synthetic_provenance(self):
        result = energy_metrics(self.window(), 2.0)
        self.assertAlmostEqual(result["energy_j"], 4.0)
        self.assertAlmostEqual(result["edp_j_s"], 8.0)
        self.assertEqual(result["status"], "synthetic_formula_check")

    def test_trapezoid_integrates_varying_power_and_hardware_label(self):
        result = energy_metrics(self.window(source="hardware", powers=(1.0, 3.0)), 2.0)
        self.assertAlmostEqual(result["energy_j"], 4.0)
        self.assertEqual(result["status"], "measured")

    def test_missing_invalid_power_or_mixed_sources_remain_unavailable(self):
        windows = [self.window(powers=(2.0, power))
                   for power in (None, -1, float("nan"), float("inf"))]
        mixed = self.window()
        mixed[1] = replace(mixed[1], source="hardware")
        windows += [mixed, self.window(source="unknown")]
        for samples in windows:
            with self.subTest(samples=samples):
                result = energy_metrics(samples, 2.0)
                self.assertEqual(result["status"], "unavailable")
                self.assertIsNone(result["energy_j"])
                self.assertIsNone(result["edp_j_s"])

    def test_incomplete_nonincreasing_or_nonfinite_time_windows_unavailable(self):
        windows = [self.window(times=times) for times in
                   ((0, 0), (2, 0), (0, 1), (0, float("nan")))]
        windows += [[], self.window()[:1]]
        for samples in windows:
            with self.subTest(samples=samples):
                self.assertEqual(energy_metrics(samples, 2.0)["status"], "unavailable")
        for duration in (0, -1, float("nan"), float("inf")):
            with self.subTest(duration=duration):
                self.assertEqual(energy_metrics(self.window(), duration)["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
