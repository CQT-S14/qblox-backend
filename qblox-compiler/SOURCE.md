# Compiler source baseline

The bundled compiler and relocated execution implementations were taken from:

- Repository: https://github.com/igres26/qibo_qrc_implementation
- Branch: `qrc-driver`
- Commit: `2509b942357f4fff645ffd428959e8652c599c07`
- Original package directory: `qibo_qrc/`

This is a source record, not an installation dependency. The runtime contains no
imports from the external `qibo_qrc` package.

| Original source | Location in this repository |
|---|---|
| `src/qibo_qrc/{ir,gates,qasm,schedule,q1,export}.py` | `qblox-compiler/src/qblox_compiler/` |
| `src/qibo_qrc/platform.py` | `qblox-compiler/src/qblox_compiler/configuration.py` |
| `src/qibo_qrc/runner.py` | `src/qblox_backend/hardware/runner.py` |
| `src/qibo_qrc/simulate.py` | `src/qblox_backend/emulator/schedule.py` |
| Compiler tests and source-QASM examples | `tests/compiler/` |

The initial consolidation changed module paths and names, not compiler/scheduler algorithms.
The old compiler CLI is not included; its export check exercises the Python API.
The compiler package imports no backend, emulator or hardware-execution modules.

The historical synthetic-platform digest fixture has been retired. Current execution
and emulation tests use Carlo's source configuration only; no fabricated all-to-all
CZ calibration is retained. Tests compare the same actual compiled payload across
execution targets instead.

## Garnet integration changes

The compiler now supports independent flux-line resources for couplers, an explicit
Carlo DRAG waveform selector, optional QRC NCO compensation, and restoration of DC
biases on modules without pulse programs. Legacy waveform defaults remain unchanged.
Bias restoration and shared configuration/compilation across targets are tested
separately. Entangling execution checks await actual calibration rather than a
synthetic substitute. The schedule emulator implementation itself has not been changed.
