# Qblox backend for Qibo

Compile and execute Qibo circuits with measurement-dependent control flow on Qblox
QRC instruments, without QiboLab or Qiskit.

The compiler, hardware runner, emulator and Qibo result interface are included in
this repository and installed together. `qblox-instruments` is the external vendor
library used to communicate with instruments.

**Current status:** Carlo's Garnet configuration is ingested directly, with single-qubit
conditional execution prepared and checked offline. The supplied-source hardware test
remains for the user to run. Entangling-gate calibration is not yet available.
The existing emulator simulates schedules, not generated Q1ASM; instruction-level
emulation is deferred.

For the first real-configuration test, review
[fast_reset.py](examples/fast_reset.py). It explicitly targets hardware on
physical q2 for 1,000 shots.

## Installation

Use Python 3.12 or 3.13 and the
[CQT-Qibo fork](https://github.com/CQT-S14/CQT-qibo), branch `eo-qm-backend`.
Upstream PyPI Qibo at the same version does not contain the required dispatch changes.

```bash
python -m pip install -e /path/to/CQT-qibo
python -m pip install -e .
```

See [environment.md](environment.md) for the isolated development environment and
pinned dependencies. There is no separate `qibo-qrc` installation.

## Execute a circuit

```python
import qibo
from qibo import Circuit, gates

qibo.set_backend(
    "qblox-backend",
    configuration_path="/path/to/your/configuration",
    physical_qubits=("q2",),  # User supplies logical wire 0 -> physical q2
    target="emulator",  # Use "cluster" to execute on the real instruments.
)

circuit = Circuit(1)
circuit.add(gates.H(0))
feedback = circuit.add(gates.M(0, collapse=True, register_name="before_reset"))
circuit.add(gates.IfElse(feedback.is_one(), then_do=gates.X(0)))
circuit.add(gates.M(0, register_name="after_reset"))
result = circuit(nshots=1000)

print(result.frequencies())
print(result.register_frequencies())
print(result.joint_frequencies(("before_reset", "after_reset")))
```

`physical_qubits[i]` names the physical qubit for logical wire `i`. Every required
two-qubit interaction needs a calibrated CZ; placement and routing are not automatic.

For hardware, select `target="cluster"` and supply validated instrument connections,
wiring, calibration and timing. Hardware errors propagate; there is no fallback to
emulation. `configuration_path` points to a directory containing either `platform.json` or Carlo's
`dut_config_garnet.yaml` and `hw_config_garnet.json`.
Alternatively, set `QBLOX_BACKEND_PLATFORMS` to a parent directory and pass
`platform="configuration-folder-name"`. This name selects configuration for this
backend, not a QiboLab Platform.

Hardware and emulation use the same lab configuration pair. Set
`configuration_path` to its containing directory.

The model consumed by compilation is
`qblox_compiler.configuration.PlatformConfig`. The backend's `configuration/`
module loads it and converts the Garnet source pair without a QiboLab dependency.

## Inspect compilation and results

`qibo.get_backend().prepare_circuit(circuit, nshots=1000)` returns the exported QASM,
schedule and compiled sequencer programs/settings without hardware execution. Its
preflight uploads the programs to a vendor dummy Cluster for assembly and parameter
checks. `prepared.write(folder)` saves the instrument payloads for inspection.
The dummy assembler may write `tmp.q1asm` and `tmp.hex` in the working directory.

Final measurements use Qibo's `samples()`, `frequencies()` and empirical
`probabilities()`. `register_samples()` and `register_frequencies()` also retain
intermediate measurements. `joint_frequencies()` preserves their shot correlations.
Results can be dumped/loaded; live connections and prepared programs are not restored.

Measured readout settings can be applied with
`backend.set_readout_discriminator("q2", rotation_degrees=angle, integrated_threshold=threshold)`.
The threshold uses SDK-integrated I/Q units. This updates subsequent compilation
and instrument configuration in memory; it does not rewrite the source YAML or
perform a calibration automatically.

## Examples and checks

Every example uses Carlo's same Garnet configuration pair. Changing only `target`
selects hardware or schedule emulation; it does not change wiring, calibration or
the user-supplied `physical_qubits` tuple.

- [Fast reset](examples/fast_reset.py): physical q2, 1,000 shots, explicit hardware target.
  Measures and verifies a fresh SSRO discriminator before running on hardware;
  the source YAML is unchanged. Emulation skips hardware calibration.
- [T-gate teleportation](examples/t_gate_teleportation.py): 10,000 shots.
- [Quantum-state teleportation](examples/quantum_state_teleportation.py): 1,000 shots.
- [Repetition code](examples/repetition_code.py): 1,000 shots.

The last three currently select the emulator but require real CZ calibration even
in that mode. They fail with a missing-calibration error until it is supplied; no
fictional gates are inserted. Their visible placement tuples are user-editable
examples on wired qubit chains, not automatic placements or claims of calibrated
interactions. Once the required pairs have valid calibration and the user selects a
valid placement, changing the target is sufficient to use the same pipeline on hardware.

Run `python examples/fast_reset.py` through the lab's hardware-access/reservation
procedure; edit its explicit target to `"emulator"` for an offline run of the same
configuration.

Install test dependencies with `python -m pip install -e '.[tests]'`, then run
`python -m pytest`. Tests block network connections and use vendor dummy instruments configured from
Carlo's files. Supply those files before running the integration suite; there is no
placeholder configuration fallback.
See [tests/README.md](tests/README.md) for verification boundaries.

## Limitations

Supported conditional shapes include `IfElse`, `Switch` and nested gate branches,
with measurements before those branches. Measurements inside branches are unsupported
by both the current Qibo API and the compiler and remain out of scope.

Carlo's calibration waveform/threshold conventions are explicit assumptions awaiting
confirmation.

The compiler accepts a defined OpenQASM 3 subset. It does not implement arbitrary
classical computations, loops, timing statements or `defcal`. Instrument sequencer,
feedback and memory limits apply. Batch execution and simulator initial states are
unsupported.

> **Warning:** execution resets the whole Cluster, requiring exclusive reservation; it restores all configured biases and leaves them at their operating values after closing the connection.

See [qblox-compiler/SOURCE.md](qblox-compiler/SOURCE.md) for the compiler source baseline.
