# Paul sinq9 calibration source

This directory contains a byte-for-byte copy of `sinq9/platform.py`,
`sinq9/parameters.json`, and `sinq9/calibration.json` from
`https://github.com/qiboteam/qibolab_platforms_nqch`, branch `qblox-demo`,
commit `5216d5693a7495b53d6b81c32d59921ed9230aa2` (14 December 2026).
The backend reads the copied files as data. It does not import `platform.py`,
follow a live server path, or silently update the snapshot.

| Source file | SHA-256 |
| --- | --- |
| `source/platform.py` | `cc61d67225944da343dc8203afa14956ea094e1a381bc3e57f69985e63c7ebdd` |
| `source/parameters.json` | `53de7a0b327a06dd87027be6543f0465f69a74bdf514db923a9f9b8f8c643333` |
| `source/calibration.json` | `383b8fbe587365902c1764bd0fc8b01298fb10d4818223e4c7fc5aef8d4ced3c` |

## Reconciliation map

The loader in `src/qblox_backend/configuration/qibolab.py` maps the source data
without invoking QiboLab:

| Paul source | Backend meaning |
| --- | --- |
| `platform.py` `QRC` / `FLUX_LINES` | QRC drive/readout and QCM qubit/coupler physical ports |
| `configs/qrc*/out*` | QRC LO frequencies and attenuation |
| `configs/*/flux` | QCM static offsets and FIR/exponential predistortion settings |
| `native_gates.single_qubit.*.RX/RX90` | Separate calibrated pi and pi/2 DRAG samples, including distinct durations and beta |
| `native_gates.single_qubit.*.MZ` and acquisition config | Probe amplitude/length, integration, readout NCO, saved rotation/threshold and flight time |
| `native_gates.two_qubit.*.CZ` | Two simultaneous flux waveforms with exact 10/40/10 ns samples and virtual-Z corrections |

Paul's installed QiboLab scales DC offsets by `2.5` before setting QCM outputs. Its
Qblox path adds 340 ns for predistortion compensation to each acquisition delay;
the pinned source has 324 ns, so this model uses 664 ns. The 10 ns quiet CZ
intervals cannot each be a separate 4 ns-grid Q1 instruction. They are retained
as zero-valued waveform samples around the 40 ns pulse, yielding a 60 ns `play`
on each flux sequencer. QiboLab's output filter settings are translated to the
corresponding vendor module parameters. FIR arrays shorter than the SDK's
required 32 taps are padded with trailing zeros, preserving their impulse
response. Only settings available on QRC sequencers are submitted to those
modules.

For circuits with both QRC drive/readout and QCM flux pulses, installed
QiboLab aligns their physical output paths. The QRC path is 170 ns; the QCM
path is 110 ns plus 340 ns of filter delay. This branch therefore delays QRC
shot operations by **280 ns** and pads QCM shot tails by the same amount.
Without that alignment, the two target rotations and readout started before
the CZ flux pulse reached the device; reserved q3–q4 screening showed no
conditional contrast. A controlled 280 ns test restored it.

Paul recommended **q3-q4-q9** for a trial. The snapshot has five CZ sequences,
but only `q3-q4` and `q4-q9` are enabled in this branch. The calibration JSON has
no CZ-fidelity record for both of these pairs, and the source commit is labelled
`feat: tq trial`; the JSON is not evidence of validated conditional execution.
Both enabled CZs use the **q4 flux leg** alongside their respective coupler
line. The source also wires q10, but has no `RX90` calibration for it; q10 is
excluded from the runnable platform model.

Local tests compare dual-flux waveforms and phase-correction values with the
pinned source and dummy-assemble the runnable notebook circuits. These tests
cannot establish physical CZ fidelity, analog filter response, or feedback
latency. Those require the separately approved hardware-validation stage under
a reservation. The source's `q2/flux: -3` channel delay is preserved in
`platform.py` but not applied: none of the enabled CZs uses q2 flux, and q2
fast reset contains no flux pulse. Extending the allowed CZ set requires an
explicit delay reconciliation where applicable.
