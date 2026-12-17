# Compiler source provenance

The initial bundled compiler and execution implementations came from
`https://github.com/igres26/qibo_qrc_implementation`, branch `qrc-driver`,
commit `2509b942357f4fff645ffd428959e8652c599c07`, package `qibo_qrc/`.
That repository is historical source provenance, not an installation dependency.

| Original source | Location in this repository |
| --- | --- |
| `src/qibo_qrc/{ir,gates,qasm,schedule,q1,export}.py` | `qblox-compiler/src/qblox_compiler/` |
| `src/qibo_qrc/platform.py` | `qblox-compiler/src/qblox_compiler/configuration.py` |
| `src/qibo_qrc/runner.py` | `src/qblox_backend/hardware/runner.py` |
| `src/qibo_qrc/simulate.py` | `src/qblox_backend/emulator/schedule.py` |

On this branch, the compiler model and scheduler are being reconciled with the
pinned sinq9 `sinq9` QiboLab data. See `configs/qibolab/SOURCE.md` for the current
source commit and conversion map. The source-to-generated-program comparison and
dummy-assembly proof are the next work stage; this document does not claim them.
