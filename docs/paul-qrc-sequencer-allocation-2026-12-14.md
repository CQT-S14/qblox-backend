# Paul QRC sequencer allocation investigation

Scope: offline investigation on `eo-2qgates-paul-calibration` after
the 14 December 2026 readout root-cause tests. No new hardware job or
production allocator change was made for this investigation.

## Result

The different sequencer numbers **did not cause the earlier missing X
response**. In reserved job `72003`, q3 was assigned QiboLab's sequencer
numbers while retaining our then-incorrect QRC drive delay settings; X still
had no measurable effect. In job `72014`, using QiboLab's q4 numbers plus the
drive-delay correction left q4's X response weak while the old flux-offset
factor remained. After correcting the drive delay and flux-offset factor, our
normal allocator produced strong zero/one/two-X separation on q2, q3, and q4
(jobs `72019`, `72017`, `72018`). Therefore changing sequencer numbers is
neither required nor justified as a fix for that observed failure.

There is a **separate, untested calibration consistency risk**. The current
backend assigns sequencers from only the channels active in each compiled
circuit. QiboLab assigns them from the complete `sinq9` channel list. Our
per-qubit readout references for a q3–q4–q9 placement all use readout
sequencer 0. In both three-qubit conditional-operation notebook circuits,
q4 readout uses sequencer 3 and q9 readout uses sequencer 1. A boundary
fitted on one sequencer has not been verified on those other sequencers.
The q2 fast-reset reference and notebook both use sequencer 0.

| Channel | Physical QRC route | Backend single-qubit reference | Backend q3–q4–q9 notebooks | Paul's QiboLab fixed assignment |
| --- | --- | ---: | ---: | ---: |
| q2 readout | slot 2 `io0` | 0 | — | 4 |
| q2 drive | slot 5 `out5` | 3 | — | 11 |
| q3 readout | slot 5 `io0` | 0 | 0 | 2 |
| q3 drive | slot 5 `out4` | 2 | 2 | 10 |
| q4 readout | slot 5 `io0` | 0 | 3 | 1 |
| q4 drive | slot 2 `out1` | 0 | 0 | 3 |
| q9 readout | slot 5 `io0` | 0 | 1 | 0 |
| q9 drive | slot 2 `out4` | 2 | 2 | 8 |

These notebook values were read from the exact
`Qblox-backend_Conditional_Ops.ipynb` T-gate and quantum-teleportation
circuits, compiled with the pinned Paul configuration. The QiboLab column
comes from its installed `assign_sequencers` implementation on the shared
`sinq9` platform. It is stable across circuits because it considers all
platform channels, including inactive ones.

## Why the assignments differ

A QRC has eight sequencers that can acquire readout data and four additional
control sequencers. For outputs 2–5, QiboLab prefers those four control-only
sequencers, preserving acquisition-capable sequencers for readout. Our
compiler uses a valid matching algorithm but tries the lowest permitted
index first. It can therefore put a drive on an acquisition-capable
sequencer. Both choices obey the Qblox SDK's output reachability map.
Readout on `io0` is permitted on sequencers 0–7; output `out4` is permitted
on sequencers 2, 6, and 8–11; output `out5` on 3, 7, and 8–11.

For q4 and q9, the compiled readout NCO frequency, integration length,
rotation, and threshold are identical in the reference and notebook; the
sequencer number changes. The exact T-gate and quantum-teleportation circuits vendor dummy-assemble
with both our allocation and QiboLab's fixed numbers (8 and 9 sequencer
programs respectively). This proves that the routes and programs are
accepted offline. It does not prove that raw IQ data or fitted boundaries
transfer unchanged between different readout sequencers on hardware.

## Required check before changing the allocator

After the separate Cluster-session/readout-phase problem is addressed, run
q4 no-X/X references on readout sequencers 0 and 3 within one unchanged
hardware session; do the same for q9 on 0 and 1. Compare raw IQ clouds and
the result of applying one sequencer's fitted boundary to the other. Include
the matching drive program and verify the operating flux offsets. Do not
use a CZ for this check. If boundaries differ materially, pin a stable
per-platform sequencer map or calibrate on the exact sequencer used by the
notebook, then independently verify all measured qubits. The fixed QiboLab
map is a viable candidate because the exact notebooks already pass the
vendor dummy check with those indices.

The current production allocator and the already validated Paul single-qubit
configuration were left unchanged pending that hardware comparison.

QRC routing sources: [Qblox QRC architecture](https://docs.qblox.com/en/main/products/architecture/modules/qrc.html)
and [Qblox SDK allowed-channel map](https://docs.qblox.com/en/main/_modules/qblox_instruments/native/definitions.html).
