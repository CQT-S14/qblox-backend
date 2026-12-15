# Qblox backend: sinq9 calibration workflow

`eo-2qgates-paul-calibration` is the Qibo-to-QRC backend branch for the pinned
QiboLab `sinq9` source. It does not load the other calibration workflow. The
source snapshot and conversion map are in [configs/qibolab/SOURCE.md](configs/qibolab/SOURCE.md).

The backend exports Qibo conditional circuits to OpenQASM 3, schedules calibrated
drive, readout, dual-flux CZ and feedback operations, generates Q1ASM, and can
either simulate the schedule or execute it through `qblox-instruments`.

## Validated execution boundary

The pinned source mapping, dual-flux waveforms, exact notebook circuits, and
per-qubit readout reference circuits passed local compiler and Qblox dummy
assembly checks. Fast reset, T-gate teleportation, and quantum-state
teleportation were also run from their notebook cells on reserved hardware.
The teleportation output distributions remain far from their ideal targets.

The pinned source enables the candidate `q3-q4-q5-q6-q7` repetition chain as
well as `q4-q9` for teleportation. The new pairs still need a reserved hardware
screen before the five-qubit repetition notebook is submitted. Seven-qubit
surface-code circuits still lack the required CZ graph.

## Configuration

Select the copied QiboLab source directory explicitly:

```python
import qibo

qibo.set_backend(
    "qblox-backend",
    configuration_path="/path/to/qblox-backend/configs/qibolab",
    physical_qubits=("q3", "q4", "q9"),
    target="emulator",
)
```

`physical_qubits[i]` names the physical qubit assigned to logical wire `i`.
Placement and routing are not automatic. The copied `platform.py` is parsed as
literal wiring data and never imported. This branch has no Garnet loader or
configuration directory.

## Fresh readout classification

Before a hardware circuit, `calibrate_readout(qibo.get_backend())` acquires
relaxed and X-prepared I/Q references for every placed qubit, fits a separate
threshold and rotation for each, applies them in memory, and verifies them on
fresh shots. It stops on any failed verification. Circuit execution also checks
that every measured qubit has passed fresh verification on that backend instance.
The saved JSON thresholds are initial source values, not a substitute for the
fresh procedure.

The supplied example runners call this routine whenever `target="cluster"`.
They default to schedule emulation. The editable Qblox notebooks use
`.venv_2qgates` and `configs/qibolab`. Fast reset and the two teleportation
submit cells are enabled for reserved research runs. Repetition remains blocked
until its newly pinned chain passes hardware screening; surface code lacks its
required CZ graph.

The backend requires the CQT-Qibo fork on `eo-qm-backend`, Python 3.12 or 3.13,
and `qblox-instruments==1.4.1`. The local and server `.venv_2qgates`
environments are staged. The editable notebooks check the server branch and
use the server `.venv_2qgates` explicitly. The existing `.venv` belongs to the
other branch. See [environment.md](environment.md) for the server assembler
compatibility setup.
