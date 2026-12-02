# Portable controller software phase

The current phase is to set up development tools, implement core components,
validate technical feasibility, and demonstrate initial functionality. Its
deliverable is portable controller software and reproducible evidence that its
interfaces and decision path work. A physical Raspberry Pi and INA219 are not
prerequisites for this software phase. Physical frequency switching, sensor
integration and energy-efficiency evaluation remain subsequent validation work.

`project_objective.md` preserves the supplied project objective. The refinements
below keep that objective achievable while retaining useful earlier work.

## Refined project scope

**Primary experiment:** compare an RL CPU-frequency controller with available
Linux governors on the same Pi, using repeated workloads, electrical energy,
execution time, EDP, temperature and controller overhead.

**Optional affinity experiment:** hold the frequency policy fixed while varying
the workload's allowed CPU set. Affinity controls where a workload may execute;
frequency controls a CPUFreq domain's requested operating rate. Test them
separately before adding a joint RL action space. A smaller allowed CPU set is
not an energy measurement or an exclusive CPU reservation.

The research question should say “predefined governors” rather than imply that
all Linux governors are static. Governors such as `schedutil` and `ondemand`
respond to workload information. Supported governors, frequency states and
shared CPU domains must be discovered on the target. A requested frequency can
differ from the actual operating frequency because of hardware coordination or
thermal and power constraints. [Linux CPUFreq documentation](https://docs.kernel.org/admin-guide/pm/cpufreq.html)

The ultimate optimization question is whether electrical energy can be reduced
while respecting an explicit execution-time/SLO budget and thermal limits. EDP
is an additional comparison metric, not an automatic guarantee of acceptable
latency. CPU utilization alone cannot establish an energy improvement.

## Software boundary

```text
telemetry adapter → Telemetry → policy → Controller checks → Backend
                                      ↓
                               decision audit log
```

`controller.py` supplies capability discovery, the telemetry record, supported
frequency filtering, input/action checks, fallback handling and energy/EDP
arithmetic. `DryRunBackend` records intended actions without changing sysfs or
pretending that the observed frequency changed. A future Pi adapter implements
the same `Backend` interface and reports operation failures.

Replay inputs exercise this software boundary. Synthetic fixtures are not a
Pi performance simulator or collected Pi traces. No collected Pi power traces
are currently available. Any framework smoke test using initialized RL weights
demonstrates inference integration only, not a trained frequency controller or
energy optimization.

Missing electrical power remains unavailable. A deliberately power-optional
development mode may exercise decisions, but cannot produce an energy reward
or measured energy result. Sensor-required mode must request fallback when
power is unavailable. A synthetic power sequence can verify the arithmetic
`E = integral P(t) dt` and `EDP = E × execution_time`; its result must retain the
synthetic label.

## Phase acceptance checklist

These are the agreed phase-goal checks, not a claim about an external grading
rubric. Record pass/fail results and evidence after running the commands in the
repository README.

| Phase goal | Exit condition | Suitable evidence |
|---|---|---|
| Set up development tools | A documented environment runs the demo and tests from a fresh checkout; versions are recorded | Setup/run commands, Git revision, runtime/version output |
| Implement core components | Capability, telemetry, policy and backend interfaces share explicit units and error behavior | `controller.py`, demo inputs/output, interface explanation |
| Validate technical feasibility | Checks cover supported frequency limits, stale/invalid telemetry, missing power, action failure and fallback failure | Automated test results and decision logs |
| Demonstrate initial functionality | A reproducible no-hardware run produces valid requests and visible fallback events without live control writes | Demo command, labeled fixture, saved audit log |
| Preserve integration path | Hardware dependencies are isolated; replacement adapters and target checks are identified | Backend contract and next-phase integration checklist |

Fallback evidence in this phase proves the requested control flow. It does not
prove that a real governor was restored, that a sensor failed physically, or
that hardware thermal protections were tested. A fallback-operation error must
remain visible rather than be reported as a successful recovery.

## Technical deliverable

Submit the clean `rl-cpufreq` Git repository with:

1. The original objective and this scoped phase plan.
2. Reproducible setup, demo and test instructions.
3. The portable core, replay/dry-run demo, and small labeled fixtures.
4. Automated tests plus saved results and action/failure logs.
5. A requirements-to-evidence mapping that separates implemented software,
   supporting prior evidence, and work requiring physical validation.

The earlier ARM64 PPO experiment can support toolchain, workload and inference
feasibility. Its learned CPU-affinity policy is an optional comparison baseline;
its weights and reward are not a frequency-control policy or energy reward.

## Phase report

The report should explain the problem and refined scope, the current-phase
acceptance criteria, software architecture and units, environment and procedure,
implemented components, test/demo results, and the next integration steps.
Attach or link the exact evidence rather than presenting plans as completed work.

Keep the previous affinity experiment in a short supporting-work section. Its
reported VM results may demonstrate Linux workload execution and PPO portability;
they do not establish Pi timing, governor superiority or energy savings. This
phase's main conclusion should concern software/control-flow feasibility. Real
benchmark conclusions require the later measurements below.

## What stays and what is deferred

| Existing work | Disposition |
|---|---|
| `pi-policy-sim` CPUFreq discovery and logging patterns | Reuse relevant interfaces and conventions in the focused core |
| Native CPU/memory workloads and saved PPO replay evidence | Retain as supporting feasibility and optional affinity baseline |
| Old affinity environment, reward and checkpoint | Preserve in the prior experiment; do not relabel as frequency/energy control |
| `RL-DVFS-Scheduling` and its baseline outputs | Preserve as research/reproduction history outside the active software folder |
| Prior gem5 route | Defer; detailed cache/microarchitecture simulation is not a phase prerequisite |
| `thesis-use-cases` | Retain as writing history; align future text to Pi 5 and CPU-frequency-controller terminology |

## Next integration phase

1. Discover the Pi's actual CPUFreq domains, states, governors and permissions.
   Physically verify the new `pi_adapter.py` backend and requested/observed-state logging,
   controlled shutdown restoration and real fallback behavior. Preserve hardware
   protections; do not infer independently adjustable clocks from core count.
2. Implement Linux telemetry collection with a common monotonic time basis,
   recording utilization, temperature, frequency and workload boundaries.
3. Select and validate the INA219 board, shunt, wiring and calibration for the
   chosen measurement boundary and expected current. The chip reports current,
   voltage and power, but its product specification alone does not establish a
   particular breakout board's safe installation or whole-system coverage.
   [TI INA219 documentation](https://www.ti.com/product/INA219)
4. Collect baseline traces before training an energy-aware frequency policy.
   Match observations, action frequency table, units and provenance with the
   deployed policy. Trace replay cannot by itself predict the outcome of unseen
   actions without an action-conditioned model or additional measurements.
5. Compare available governors and RL over identical repeated workloads. Record
   failed/fallback trials, energy-window coverage, execution time, EDP,
   temperature and controller overhead. Add affinity as a separate ablation if
   its benefit is supported, then consider joint control.

Sensor integration, physical frequency switching, collected traces, trained
energy-aware decisions and hardware energy improvement are not completed claims
of the current no-hardware software phase.

The CPUFreq backend increment implements a context-managed writer behind the
existing interface. Its tests use temporary files: supported requests, startup
rollback, normal restoration, retained automatic fallback and visible cleanup
errors. This advances adapter implementation without completing the physical
validation milestone. `adapter_demo.py` is the reproducible integration example.
