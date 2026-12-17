# Five-qubit repetition-code readiness — 15 December 2026

The pinned QiboLab source at `a97df58f85d2012015e715c3a8c359710e31f3f2`
contains the required q3–q4–q5–q6–q7 CZ chain. The backend maps all four
sequences, including each flux channel and virtual-Z correction. The exact
notebook circuit and 24 pair-screen circuits pass compiler and vendor dummy
assembly. These checks establish program readiness, not physical CZ quality.

## Reserved hardware result

The five-qubit screen job `72174` stopped during fresh single-shot readout
calibration, **before any CZ trial**. q3 and q4 passed. q5's ground and X
reference clouds were 2.699σ apart, below the backend's 3.5σ requirement.
Separate single-qubit jobs show the limitation persists without the five-qubit
placement:

| Qubit | Backend job | Backend cloud separation | QiboLab job | QiboLab cloud separation |
| --- | ---: | ---: | ---: | ---: |
| q5 | 72175 | 2.749σ | 72176 | 2.779σ |
| q6 | 72177 | 2.497σ | 72180 | 2.517σ |
| q7 | 72178 | 3.065σ | 72181 | 3.003σ |

The QiboLab controls used the same shared source files and acquired 1,000 no-X
and 1,000 X shots per qubit. We applied the backend's separation calculation
to those raw QiboLab shots. Both systems see a shift after X, but substantial
overlap remains. An illustrative midpoint boundary on the QiboLab shots
classified only 92.4%/87.4% of q5 ground/X references, 89.2%/88.8% of q6,
and 92.6%/89.4% of q7. These are reference classification fractions, **not**
independent state-preparation or readout fidelities.

![No-X and X I/Q clouds for q5, q6, and q7](figures/sinq9_repetition_readout_q5_q6_q7.png)

The new source changed the q4–q5 CZ pulse and saved readout thresholds, and
added q5–q6 and q6–q7 CZ pulses. Single-qubit pulse definitions are unchanged.
Fresh readout fitting ignores the saved thresholds. The close backend/QiboLab
agreement on q5–q7 establishes that the weak separation was not specific to
our backend **during these 13:26–13:31 runs**. It does not identify the
physical cause or describe the device at a later time.

## Later shared Qibocal classification

The shared `EO_iq_ss` report records a q5–q7 classification run at 18:10 on
15 December, over four hours after the controls above. Slurm identifies this
as completed `rocal` job **72227** (18:08:39–18:10:44), not the earlier
suspected job 72187. Its pre-run
`parameters.json` is byte-for-byte identical to the pinned source. It used
QiboLab 0.2.18, 1,024 ground and 1,024 X shots per qubit, and 200 µs of
relaxation. The output `new_platform/parameters.json` changes only the three
readout classifier angles and thresholds; it does not change acquisition delay,
readout amplitude, or pulse duration. The archived `calibration.json` contains
later characterization metadata and differs from the earlier pinned one.

The later points are in `EO_iq_ss/data/iq_ss-0/data.npz` (shared locally and
excluded from Git); the earlier points are in server records
`sinq9_qibolab_comparison_72176.json`, `_72180.json`, and `_72181.json`.
The same backend two-cloud separation calculation applied to both raw IQ
datasets gives:

| Qubit | Earlier QiboLab control | Later shared Qibocal run | Later midpoint ground/X reference labels |
| --- | ---: | ---: | ---: |
| q5 | 2.779σ | 4.359σ | 98.4% / 95.9% |
| q6 | 2.517σ | 4.114σ | 96.9% / 95.7% |
| q7 | 3.003σ | 5.372σ | 99.4% / 96.0% |

The later raw clouds **really are better separated**; this is not a plotting
convention or a different classifier threshold. The reference-label fractions
include state-preparation errors and are not independent readout fidelities.

![Shared classification and earlier QiboLab control projected onto each run's reference axis](figures/sinq9_readout_shared_vs_prior.png)

The two acquisitions were not a controlled A/B comparison: the earlier control
ran each qubit individually with ground and X in one `platform.execute` call;
Qibocal's default classification runs q5–q7 together and ground and X in
separate calls, resetting the Cluster between calls. They also ran hours apart,
with other instrument activity between them. The matching pulse settings do
not isolate which of execution grouping, simultaneous readout, or changing
device conditions caused the improvement. A reserved alternating A/B/A
diagnostic subsequently tested execution grouping and simultaneous readout,
as described below. The shared classification result alone did not establish
CZ readiness or execute the repetition notebook.

## Root-cause check on reserved hardware, evening of 15 December

The A/B/A diagnostic in job **72247** found strong readout even for individual
qubits with ground and X in one QiboLab execution. Splitting them into two
executions and multiplexing q5–q7 did not account for the earlier weak clouds.
However, the backend five-qubit screen in job **72249** again failed at q5
(2.726σ) before any CZ trial, while QiboLab was strong in the same reservation.

Comparing uploaded programs exposed the difference: current QiboLab starts
QRC acquisition **324 ns** after the probe begins; the backend used **664 ns**.
The installed QiboLab code, updated on this server at 14:05, excludes QRC
probe channels from its 340 ns predistortion delay compensation. Our loader
still added that delay. In isolated backend job **72250**, changing only the
q5 acquisition timing to 324 ns raised fresh separation to **4.249σ** and
fresh verification passed (ground reference zero 98.9%, X reference one
94.1%). The pinned source files and other pulse settings were unchanged.

This explains how identical `parameters.json` files yielded different IQ:
the two software paths interpreted the same 324 ns source value differently.
The updated feature-branch loader now uses 324 ns for QRC readout. Reserved job **72252** then passed the full five-qubit readout and CZ screen
with this correction. Fresh readout and its later rechecks passed for q3–q7;
all 24 CZ contrast trials on q3–q4, q4–q5, q5–q6, and q6–q7 completed.
This was a screening gate, not a CZ fidelity measurement.

## Other notebook runs on the new snapshot

| Notebook circuit | Slurm job | Result |
| --- | ---: | --- |
| q2 fast reset | 72182 | Stopped before the circuit: q2 reference separation 3.202σ |
| T-gate teleportation, q3–q4–q9 | 72183 | Completed; teleported P(1) 0.3827, local P(1) 0.1480 |
| Quantum-state teleportation, q3–q4–q9 | 72184 | Completed; final P(1) 0.510 |

q3, q4, and q9 fresh readout rechecks passed in both teleportation jobs. Their
outputs remain far from the noiseless teleportation targets; completion is not
evidence of high-fidelity gates. The q2 failure suggests current readout
conditions are weaker than during the prior fast-reset run.

## Repetition notebook execution

After job 72252 passed, the `Qblox-backend_Conditional_Ops.ipynb` repetition
submit cell was enabled. The **actual notebook cells** submitted reserved job
**72254** on the q3–q4–q5–q6–q7 placement. It completed with fresh per-qubit
single-shot readout calibration and rechecks, then 1,000 correlated shots of
the circuit with `Switch` correction. The syndrome counts were `00:244`,
`01:251`, `10:273`, `11:232`; final data counts were `000:422`, `111:192`,
and the other six strings together `386`. Thus 614/1,000 shots ended in a
codeword. The notebook now contains the hardware result and syndrome/data
plots. This demonstrates end-to-end execution; it does not establish useful
error correction or calibrated CZ fidelities.

![Repetition syndrome and final data counts](figures/sinq9_repetition_72254_distributions.png)

![Shot-correlated syndrome and final data counts](figures/sinq9_repetition_72254_joint.png)

## Rerun of every currently eligible Qblox notebook

The actual notebook cells submitted the following jobs under reservation
`elis_qblox_qec_debug` after the timing correction. Fresh readout calibration
and verification passed for every placed qubit in every job. The conditional
jobs also passed their per-qubit readout rechecks immediately before circuit
execution. The notebook outputs and plots are saved in the two `Qblox-*.ipynb`
files in `CQT-conditional-operations/notebooks/qblox-backend_path/`.

| Notebook circuit | Job | Placed qubits | Measured result |
| --- | ---: | --- | --- |
| Fast reset | 72258 | q2 | Final `0`: 981/1,000 |
| T-gate teleportation | 72256 | q3–q4–q9 | Teleported `1`: 5,697/10,000; local `1`: 1,453/10,000 |
| Quantum-state teleportation | 72257 | q3–q4–q9 | Final `1`: 583/1,000 |
| Repetition code | 72254 | q3–q4–q5–q6–q7 | Final `000` or `111`: 614/1,000 |

The repetition syndrome counts were close to uniform, but the data codeword
rate and teleportation outcomes remain well short of ideal circuit behavior.
The readout timing fault is resolved; the remaining performance question
requires gate-level characterization and cannot be settled by the pair screen
or notebook completion alone. The seven-qubit surface-code prototype remains
disabled because its required CZ graph is not calibrated.
