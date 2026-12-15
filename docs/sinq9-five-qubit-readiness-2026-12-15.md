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
agreement on q5–q7 points to current readout or preparation quality on these
qubits rather than a difference specific to our backend. It does not identify
the physical cause of the overlap.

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

## Gate for repetition execution

The repetition notebook remains guarded. First obtain repeatable fresh readout
fits for q5, q6, and q7 (and the other placed qubits). Then run the reserved
24-circuit conditional screen for all four chain edges, including the final
readout recheck. If that passes, enable the notebook's repetition submit cell
and run the circuit on a reservation. Do not infer that the newly pushed pulse
sequences passed a physical gate screen from their presence in the source.
