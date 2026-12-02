# Phase technical report

Date: December 2, 2026. Phase: development tools, core software, technical
feasibility, and initial functionality. This report uses that phase goal as its
checklist; no separate course grading rubric was supplied.

## Objective and scope

The project investigates an RL CPU-frequency controller for Linux on Raspberry
Pi 5, evaluated against available governors using energy, execution time, EDP,
temperature and controller overhead. CPU affinity is retained as an optional
separate experiment. It changes a workload's allowed CPU set, whereas frequency
control requests an operating rate for a CPUFreq domain. Shared domains and
available controls must be discovered on the target.

The current deliverable is portable software that can be developed and checked
before connecting a Pi or INA219. Physical frequency switching, electrical
measurement, and a learned energy-performance advantage are subsequent results.
The original objective is preserved in `../project_objective.md`; refinements
and acceptance criteria appear in `PHASE_PLAN.md`.

Standard Linux governors are predefined policies, not uniformly static ones.
For example, `schedutil` uses scheduler utilization information. The eventual
comparison must use the target's actual available governors rather than assume
that all baselines are fixed frequencies. [Linux CPUFreq documentation](https://docs.kernel.org/admin-guide/pm/cpufreq.html)

## Architecture and implementation

```text
telemetry adapter/replay → Telemetry record → policy callback
                                             ↓
CPUFreq capabilities + limits → Controller checks → Backend operation
                                             ↓
                                  structured decision evidence
```

`controller.py` implements read-only CPUFreq discovery, explicit telemetry,
supported-frequency filtering, stale/invalid-data checks, a temperature guard,
policy/backend error handling, a latched fallback path, and energy/EDP arithmetic.
`demo.py` connects these components using temporary CPUFreq-shaped files and
synthetic samples. `DryRunBackend` records requested operations; it cannot modify
the host's frequency or governor. The same controller now accepts the
`LinuxCPUFreqBackend` adapter with `apply_frequency(khz)` and `fallback(governor)`
operations; its interface tests are described below.

Frequencies use kHz, utilization is a fraction in [0,1], temperature uses degrees
Celsius, timestamps use seconds on a common time basis, and power uses watts or
`None` when unavailable. The requested frequency remains separate from the input
observation. Linux's `scaling_cur_freq` can represent the last requested state;
the discovery record also retains `cpuinfo_cur_freq` when available. Writing
`scaling_setspeed` would require a supported `userspace` governor, so physical
actuation is intentionally a later adapter verification. [CPUFreq interface](https://docs.kernel.org/admin-guide/pm/cpufreq.html)

The default sensor-required controller requests fallback when power is missing.
An explicitly selected software-only mode permits interface development without
power, while keeping physical energy unavailable. Fallback failures produce
`fallback_failed`; the software does not report that recovery succeeded.
Failure state stays latched rather than automatically resuming control.

The optional RL smoke uses an existing SB3 `ActorCriticPolicy` with initialized,
untrained weights. It maps an inference index to the fixture frequency table.
This checks framework integration and discrete frequency-action plumbing only.
It supplies neither a trained frequency controller nor an energy reward. The
three-feature smoke-test observation is not the final research contract.

## Environment and procedure

The dependency-free core, demo and unit tests run with Python 3.10+. The actual
checks were run on macOS ARM64 and in the existing Debian/Python Linux ARM64
development image, without network access during container execution. The
optional framework environment uses NumPy 2.4.2, PyTorch 2.10.0, Gymnasium 1.2.2
and Stable-Baselines3 2.7.1. Setup and commands are in `../README.md`.

The procedure was:

1. Preserve the supplied objective and initialize an independent Git repository.
2. Create temporary files with CPUFreq attribute names and read their capabilities.
3. Replay normal requests and injected failures through the portable controller.
4. Run automated checks for valid/invalid data, actions, fallback and arithmetic.
5. Repeat the demo and untrained RL-framework smoke in Linux ARM64.
6. Retain JSON evidence and test output with explicit source and backend labels.

No physical Pi, INA219, live sysfs writes, or privileged hardware operation was
used. Fixture frequencies and temperature limits are illustrative test values,
not a discovered Pi table or a hardware safety recommendation.

## Results and requirements to evidence mapping

| Phase goal | Implemented result | Evidence |
|---|---|---|
| Set up development tools | Python core runs on host and ARM64 Linux; optional existing RL framework initializes and predicts | `requirements-rl.txt`, README commands, environment manifest and RL-smoke JSON |
| Implement core components | Capability discovery, telemetry contract, policy boundary, action checks, backend interface, fallback and energy arithmetic | `controller.py`, `demo.py` |
| Validate technical feasibility | Initial core: 18 tests per platform; CPUFreq increment: 42 total per platform | Original and `pi-adapter-tests-*` records in `evidence/` |
| Demonstrate initial functionality | Six demo scenarios produce expected request/fallback intentions with unchanged fixture controls | Host/Linux demo JSON |
| Facilitate later Pi integration | Hardware dependencies are confined to adapter boundaries and target discovery | Backend protocol and integration sequence in `PHASE_PLAN.md` |

The scenarios cover a software-only request without a sensor, low load,
sensor-required missing power, a temperature guard, stale telemetry, and an
injected frequency-interface failure. Additional tests cover unsupported and
noninteger actions, fallback failure, failure latching, nonfinite values,
read-only discovery, and incomplete/mixed-provenance energy windows.

The arithmetic test integrates synthetic constant 2 W over 2 s to 4 J and EDP
8 J·s. Those numbers are explicitly `synthetic_formula_check`; the no-sensor
energy/EDP fields remain null. This validates units and formulas, not Pi energy.

Suitable technical submission material is the repository at a fixed Git
revision, these documented run commands, the tests, the saved JSON/text evidence,
and the phase plan/report. It demonstrates initial software functionality and
an integration path. It should not be submitted as a completed hardware benchmark.

## Relationship to previous work

The earlier `pi-policy-sim` experiment demonstrated real Linux workloads and
saved PPO inference in ARM64. Its trained action permits 1–4 CPUs by affinity.
It is useful toolchain evidence and a candidate optional affinity comparison,
but its reward and weights are not frequency or energy control. Its recorded
results remain at `../../pi-policy-sim/RESULTS.md`; no old result is relabeled.

The original task-mapping RL scripts and output plots remain research history.
The prior gem5 route was not executed and is deferred: detailed microarchitecture
simulation is not needed to demonstrate this phase's software interfaces.
Existing thesis use-case writing can be reused after aligning “Pi 4” and generic
“scheduler” wording with the current Pi 5 CPU-frequency-controller scope.

## Limitations and next phase

This work verifies software behavior with labeled fixtures. It does not establish
safe physical switching, governor restoration, real sensor acquisition, Pi
timing, thermal response or energy savings. Replay is not a hardware simulator.
No Pi traces have been collected, and fixed traces alone cannot predict the
outcomes of unchosen actions without an action-conditioned model or measurements.

Next, physically verify the writable Pi backend, implement OS/sensor readers,
test real shutdown restoration and fallback, and validate measurement placement/calibration.
The INA219 chip provides current/voltage/power monitoring, but its datasheet does
not validate a particular breakout board, wiring or whole-system measurement
boundary. [TI INA219 documentation](https://www.ti.com/product/INA219)

Collect repeatable workloads under available governors, then finalize the RL
observation/action/reward contract and train/evaluate the frequency controller.
Compare energy with an explicit latency budget and thermal constraints, report
controller overhead, and classify fallback trials separately. Keep affinity
fixed for the primary comparison; evaluate it separately before joint control.

## CPUFreq adapter implementation increment

`pi_adapter.py` implements the writable Linux CPUFreq interface. Construction is
read-only; a context-managed session captures the prior governor, requires the
driver's explicit frequency table/userspace support, validates each request
against current limits, and writes existing control attributes without creating
missing files. Normal cleanup restores the captured governor/request, while a
successfully selected automatic fallback remains active. Startup, request and
restoration errors remain visible. Requested and reported frequency are distinct.

The adapter has been tested with ordinary temporary files on macOS ARM64 and
Linux ARM64. The expanded suite has 42 tests, including startup rollback, Ctrl+C
cleanup, original-userspace restoration, retained fallback, changing limits,
permission errors, missing interfaces, and retryable restoration failure. The
original 18-test evidence remains the initial-core baseline; the new records use
the `pi-adapter-*` prefix. `adapter_demo.py` wires this backend into the unchanged
controller for a normal request and a disappearing-interface fault.

These are software/interface checks. They do not validate Pi driver acceptance,
actual clocks, power or thermal response. No live policy was changed. The caller
must establish exclusive domain control and use context cleanup; service-level
handling of termination/power loss remains outside this increment.
