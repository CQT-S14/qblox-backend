# Pinned sinq9 calibration source

This directory contains a byte-for-byte copy of `sinq9/platform.py`,
`sinq9/parameters.json`, and `sinq9/calibration.json` from
`https://github.com/qiboteam/qibolab_platforms_nqch`, branch `qblox-demo`,
commit `a97df58f85d2012015e715c3a8c359710e31f3f2` (15 December 2026).
The backend reads the copied files as data. It does not import `platform.py`,
follow a live server path, or silently update the snapshot.

| Source file | SHA-256 |
| --- | --- |
| `source/platform.py` | `cc61d67225944da343dc8203afa14956ea094e1a381bc3e57f69985e63c7ebdd` |
| `source/parameters.json` | `e003a0eb49475aad793292b0ac1dcc16c0b2029af20ac98a6c2562626de3522e` |
| `source/calibration.json` | `383b8fbe587365902c1764bd0fc8b01298fb10d4818223e4c7fc5aef8d4ced3c` |

## Reconciliation map

The loader in `src/qblox_backend/configuration/qibolab.py` maps the source data
without invoking QiboLab:

| sinq9 source | Backend meaning |
| --- | --- |
| `platform.py` `QRC` / `FLUX_LINES` | QRC drive/readout and QCM qubit/coupler physical ports |
| `configs/qrc*/out*` | QRC LO frequencies and attenuation |
| `configs/*/flux` | QCM static offsets and FIR/exponential predistortion settings |
| `native_gates.single_qubit.*.RX/RX90` | Separate calibrated pi and pi/2 DRAG samples, including distinct durations and beta |
| `native_gates.single_qubit.*.MZ` and acquisition config | Probe amplitude/length, integration, readout NCO, saved rotation/threshold and flight time |
| `native_gates.two_qubit.*.CZ` | Two simultaneous flux waveforms with exact 10/40/10 ns samples and virtual-Z corrections |

The source QiboLab setup scales DC offsets by `2.5` before setting QCM outputs.
Installed QiboLab excludes QRC probe channels from its 340 ns predistortion
delay compensation. The pinned acquisition delay is 324 ns, so this model uses
**324 ns** for QRC readout. A reserved q5 test changed only this delay from
664 ns to 324 ns: fresh separation rose from 2.726σ to 4.249σ and verification
passed. The 10 ns quiet CZ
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
conditional contrast. A controlled 280 ns test restored it. For the same reason,
feedback triggers reach the QCM sequencers 280 ns later on their own clock, and
conditional flux pulses wait for that long.

The teleportation placement is **q3-q4-q9**. The proposed repetition-code
placement is **q3-q4-q5-q6-q7**. The snapshot has seven CZ sequences; this branch
enables the union of those two graphs: `q3-q4`, `q4-q5`, `q5-q6`, `q6-q7`, and
`q4-q9`. The new commit adds `q5-q6` and `q6-q7`, updates `q4-q5`, and changes
saved readout thresholds for several qubits. Single-qubit pulse definitions are
unchanged. The calibration JSON is unchanged and does not establish CZ fidelity
for the repetition chain. `q3-q4`, `q4-q5`, and `q4-q9` use the q4 flux leg;
`q5-q6` and `q6-q7` use the q6 flux leg, each alongside its coupler line. The
source also wires q10, but has no `RX90` calibration for it; q10 is excluded
from the runnable platform model.

Local tests compare dual-flux waveforms and phase-correction values with the
pinned source and dummy-assemble the runnable notebook circuits. These tests
cannot establish physical CZ fidelity, analog filter response, or feedback
latency. The source's `q2/flux: -3` channel delay is preserved in
`platform.py` but not applied: none of the enabled CZs uses q2 flux, and q2
fast reset contains no flux pulse. Extending the allowed CZ set requires an
explicit delay reconciliation where applicable.
