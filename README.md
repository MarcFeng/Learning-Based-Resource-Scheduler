# Senior Design: Learning-Based Resource Scheduler
Learning-based resource scheduling for real-time workloads on resource-constrained edge computing systems

Portable energy-aware CPU controller software.

Current phase: **set up development tools, implement core components, validate
technical feasibility, and demonstrate initial functionality**. This clean
repository is the active software project. No physical Pi or sensor is required
for its replay/dry-run demonstrations.

The supplied `project_objective.md` is preserved unchanged. The working scope
keeps CPU frequency control as the primary energy experiment and CPU affinity as
an optional comparison. See [phase plan](docs/PHASE_PLAN.md) and
[phase technical report](docs/TECHNICAL_REPORT.md) for the boundary and evidence.

## Files

```text
rl-cpufreq/
├── project_objective.md       Original supplied scope
├── controller.py             Portable core and backend interface
├── demo.py                   Replay/dry-run and optional RL-framework smoke
├── requirements-rl.txt       Optional pinned ML dependencies
├── tests/test_controller.py  Hardware-free validation
├── docs/                    Refined phase plan and technical report
└── evidence/                Labeled demo output and test records
```

## Run the software demo

Python 3.10+ is sufficient for the core. The recorded environments used Python
3.13 on macOS ARM64 and Debian ARM64. No package installation is needed:

```bash
python3 -m unittest discover -s tests -v
python3 demo.py --output outputs/demo.json
python3 demo.py --discover
```

The first command checks limits, invalid/stale telemetry, missing power, thermal
guards, policy/backend errors, fallback failure, and energy arithmetic. The
demo exercises supported frequency requests and fallback intentions through
the same `Controller` class. `--discover` reads the host's CPUFreq attributes;
an empty result is expected on a host/VM without those interfaces.

Output files are created exclusively: choose a fresh path for a repeated run.
The demo's frequency states, temperature values and threshold are synthetic
test inputs, not verified Pi capabilities or recommended hardware settings.

## Optional existing RL-framework check

For a separate environment with the optional dependencies:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-rl.txt
.venv/bin/python demo.py --rl-smoke --output outputs/rl-smoke.json
```

This creates initialized SB3 `ActorCriticPolicy` weights and maps its predicted
index to a supported fixture frequency. It demonstrates inference integration,
not a trained energy-aware frequency policy. Its three-feature observation is a
smoke-test interface, not a frozen research/training contract. The normal demo
uses a small development demand rule, not a claimed standard governor model.

The existing local `pi-policy-linux:local` image can run the same files without
downloading anything if it remains cached:

```bash
docker run --rm --platform linux/arm64 --network=none \
  -v "$PWD:/work" pi-policy-linux:local python -m unittest discover -s tests -v
docker run --rm --platform linux/arm64 --network=none \
  -v "$PWD:/work" pi-policy-linux:local python demo.py --rl-smoke
```

That image's exact setup remains documented in the prior experiment's
`../pi-policy-sim/VERIFICATION.md`. New machines can use the Python environment
above; the cached image is a convenience, not a hidden project dependency.

## Integration boundary

The policy receives explicit telemetry and the allowed frequency table. The
controller validates data and actions before calling `Backend.apply_frequency`
or `Backend.fallback`. `DryRunBackend` records these intentions without writing
sysfs. It does not change the input's observed frequency after a request.
`fallback_requested` is not proof that a governor was restored.

A future Pi backend implements those two operations, verifies permissions and
driver support, and restores the prior governor on exit. A sensor/OS telemetry
adapter supplies readings on a common monotonic time base. Real measurements,
supported frequency states and availability must be discovered on the target.
Missing power is `None`. Software-only mode requires explicit `require_power=False`;
sensor-required mode requests fallback when power is unavailable. Failures latch
until the caller explicitly constructs/reinitializes the controller.

The code has no live frequency writer, INA219 driver, privileged mode, trained
frequency policy, validated action-conditioned simulator, or claimed hardware
energy result. These are subsequent integration/validation milestones. Energy
and EDP are reported only for complete power windows, with synthetic arithmetic
tests kept distinct from measured results.

## Retained earlier work

`../pi-policy-sim/` remains an optional affinity/RL feasibility experiment with
its original tests, data and model. Its action permits CPU IDs; it is not a
frequency policy. Its real Linux workload/PPO evidence can support this phase's
technical feasibility section and later affinity ablations. Its old checkpoint
must not be loaded as a frequency-controller checkpoint.

`../RL-DVFS-Scheduling/`, `../baseline-runs/` and `../thesis-use-cases/` remain
historical references. They were not deleted or copied wholesale into this
active folder. The unexecuted gem5 setup is deferred rather than a prerequisite
for demonstrating these software interfaces.
