# Senior Design: Learning-Based Resource Scheduler

Software for developing a CPU-frequency policy for Raspberry Pi 5. Run the
controller and Linux adapter checks on your computer before using a physical Pi.

The examples below use synthetic readings and temporary files. They demonstrate
frequency requests, error handling, and cleanup. Pi performance and electrical
power measurements require later hardware testing. The default demo uses a
simple rule; an optional check runs an untrained RL policy.

## Get started

You need **Python 3.10 or newer**. The tests and basic demos need no additional
packages, Pi, sensor, or administrator permissions.

```bash
git clone https://github.com/MarcFeng/Learning-Based-Resource-Scheduler.git
cd Learning-Based-Resource-Scheduler
```

If you already have the project, open a terminal in its root directory instead.
Run all commands below from that directory.

## 1. Run the tests

```bash
python3 -m unittest discover -s tests
```

Expected result: **42 tests pass**, ending with `OK`. The elapsed time varies.
These tests check valid and invalid requests, missing data, failure handling,
and restoration of the original settings in temporary files.

## 2. Run the controller demo

```bash
python3 demo.py --output outputs/demo.json
```

This prints JSON in the terminal and saves the same JSON to `outputs/demo.json`.
The controller receives example readings, chooses a frequency, checks the
request, and records the intended operation without changing your CPU settings.

The `decisions` list contains six scenarios:

| Scenario | Expected result |
|---|---|
| `software_only_without_sensor` | Request `1800000` kHz for high load |
| `low_load` | Request `600000` kHz for low load |
| `sensor_required_but_missing` | Request fallback because power data is missing |
| `temperature_guard` | Request fallback because the example temperature exceeds the limit |
| `stale_telemetry` | Request fallback because the reading is too old |
| `frequency_interface_failure` | Request fallback after an injected write failure |

The first two have `status: "requested"`; the other four have
`status: "fallback_requested"`. Fallback means asking an automatic Linux
frequency policy, called a **governor**, to take over. In this demo, all
operations are recorded intentions: `actuation` is `"dry_run"`.

## 3. Run the Pi adapter demo

```bash
python3 adapter_demo.py --output outputs/pi-adapter.json
```

This also prints and saves JSON. It exercises the adapter's file reads and
writes using temporary files with Linux CPUFreq attribute names.

| Scenario | Expected result |
|---|---|
| `normal_restore` | Request `1800000` kHz, then restore the original `performance` governor on exit |
| `missing_interface_fallback` | Remove a temporary control file, handle the failure, and leave the `schedutil` fallback governor active |

The output identifies this as `execution: "temporary_file_fixture"` and
`hardware_validated: false`. In the failure scenario, `speed_interface_exists`
is `false`: the adapter did not recreate the missing control file.

Both demos refuse to overwrite an existing output file. For another run, choose
a new filename or omit `--output` to print JSON without saving it.

## Understand the output

| Field | Meaning |
|---|---|
| `requested_frequency_khz` | Frequency the controller asked for, in kilohertz; `1800000` kHz = 1.8 GHz |
| `observed_frequency_khz` | Frequency supplied in the input reading, separate from the request |
| `reason` | Why a request failed or fallback was needed; `null` when there is no reason to report |
| `final_governor` | Governor left in the adapter's temporary files after cleanup |
| `power_w: null` | No power reading is available; it does not mean zero watts |

In the adapter demo, the request is `1800000` kHz while `scaling_cur_freq_khz`
stays at the fixture value `1200000`. A file-write test cannot establish a real
clock change.

The controller demo reports physical energy and energy-delay product (EDP) as
`null`. Its separate `synthetic_formula_check` uses an artificial constant 2 W
over 2 seconds: energy is **4 J**, and EDP is **8 J·s**. This checks arithmetic,
not Pi energy consumption.

## Optional: check RL inference

The saved RL check used **Python 3.13**. With that version installed, create a
separate environment and install the optional dependencies:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements-rl.txt
.venv/bin/python demo.py --rl-smoke --output outputs/rl-smoke.json
```

Expected output: the same six-scenario JSON structure, with
`policy: "SB3_untrained_inference_smoke"`. An initialized Stable-Baselines3
policy predicts an action, which is mapped to a supported fixture frequency.
This checks that RL inference connects to the controller; the weights are
untrained, so it does not demonstrate scheduling quality or energy savings.

## Project files and what belongs on GitHub

GitHub contains the shared software, documentation, and selected results:

| Tracked file or directory | Purpose |
|---|---|
| `controller.py` | Validate readings/actions, request fallback, and calculate energy metrics |
| `pi_adapter.py` | Read and write an explicitly selected Linux CPUFreq policy directory |
| `demo.py`, `adapter_demo.py` | Runnable examples described above |
| `tests/` | Automated checks for the core and adapter |
| `requirements-rl.txt` | Pinned packages for the optional RL check |
| `project_objective.md`, `docs/` | Project specification, phase plan, and technical report |
| `evidence/` | Selected saved demo results, environment versions, test logs, and file hashes |
| `README.md`, `LICENSE`, `.gitignore` | Run instructions, license, and local-file exclusion rules |

These files stay **local only** and are excluded by `.gitignore`:

| Local path | Purpose |
|---|---|
| `outputs/` | New demo results and scratch runs |
| `local/` | Personal notes or machine-specific instructions; create it as needed |
| `.venv/` | Installed Python environment |
| `__pycache__/`, `*.pyc`, `.DS_Store` | Generated caches and macOS metadata |
| `handoff.md` | Chat continuation notes; the project's handoff is kept outside this repository |

Keep new runs in `outputs/`; copy only deliberately selected, labeled results
into `evidence/` for review and commit. Ignoring a file does not untrack a file
that Git already tracks.

For scope and implementation details, see the [phase plan](docs/PHASE_PLAN.md)
and [technical report](docs/TECHNICAL_REPORT.md). Saved records in `evidence/`
include the initial 18-test core suite and the later 42-test suite with the
CPUFreq adapter.
