# Qblox backend: sinq9 calibration workflow

`eo-2qgates-paul-calibration` is the Qibo-to-QRC backend branch for the pinned
QiboLab `sinq9` source. It does not load the other calibration workflow. The
source snapshot and conversion map are in [configs/qibolab/SOURCE.md](configs/qibolab/SOURCE.md).
`cz-fix` starts from it and changes how phases and conditional CZs are compiled, and
how the CZs are checked (see below).

The backend exports Qibo conditional circuits to OpenQASM 3, schedules calibrated
drive, readout, dual-flux CZ and feedback operations, generates Q1ASM, and can
either simulate the schedule or execute it through `qblox-instruments`.

## Phases and conditional CZs

- `RZ` and the phase corrections of a CZ are shifts of the NCO phase, applied with
  `set_ph_delta`. No pulse carries a precomputed frame: there is one waveform per
  calibrated pulse.
- Inside an `if`, a `Z` or `RZ` is the same instruction under `set_cond`. It takes 4 ns
  and no pulse, instead of two pi pulses.
- `set_ph_delta` acts on the next `play` or `upd_param` only, and is lost if `set_cond`
  skips that one. The compiler never leaves a shift waiting across the border of a
  conditional block, and raises `CodegenError` if one is.
- Flux sequencers run 280 ns ahead of the QRC ones, so triggers reach them 280 ns later
  on their own clock. Conditional CZs wait for it. Previously the flux pulses were
  skipped while the phase corrections were still applied.

`tests/q1sim.py` executes the generated Q1ASM independently of the compiler, and
`tests/compiler/test_q1_execution.py` compares the outcome with the ideal circuits. The
280 ns come from the source configuration: only hardware can confirm them.

## Validated execution boundary

The pinned source mapping, dual-flux waveforms, exact notebook circuits, and
per-qubit readout reference circuits passed local compiler and Qblox dummy
assembly checks. Fast reset, T-gate teleportation, and quantum-state
teleportation were also run from their notebook cells on reserved hardware.
The teleportation output distributions remain far from their ideal targets.

The pinned source enables the candidate `q3-q4-q5-q6-q7` repetition chain as
well as `q4-q9` for teleportation. All five pairs passed the former contrast screen,
and the repetition notebook ran on hardware (614 codewords out of 1,000 shots). That
screen accepted phase errors of more than 60 degrees: the CZ phases still have to be
measured with the [phase scans](scripts/README.md) that replace it. Seven-qubit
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
`.venv_2qgates` and `configs/qibolab`. Fast reset, the two teleportation and the
repetition submit cells are enabled for reserved research runs; surface code lacks its
required CZ graph. `examples/repetition_code.py` still refuses to run. The notebooks
check for the branch `eo-2qgates-paul-calibration`, so they refuse `cz-fix`.

The backend requires the CQT-Qibo fork on `eo-qm-backend`, Python 3.12 or 3.13,
and `qblox-instruments==1.4.1`. The local and server `.venv_2qgates`
environments are staged. The editable notebooks check the server branch and
use the server `.venv_2qgates` explicitly. The existing `.venv` belongs to the
other branch. See [environment.md](environment.md) for the server assembler
compatibility setup.
