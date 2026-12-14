# Paul CZ timing and conditional-circuit validation — 14 December 2026

Branch `eo-2qgates-paul-calibration`; pinned Paul `sinq9` source commit
`5216d5693a7495b53d6b81c32d59921ed9230aa2`. All hardware jobs ran
under a named `nqch-login` Slurm reservation. The Carlo safety branch was
untouched. The readout reset problem and its separate fix are described in
[the readout report](paul-readout-root-cause-2026-12-14.md).

## What failed, and the cause

The first production q3–q4 CZ screen (`72034`) failed a simple conditional
check. With control q3 prepared in `0`, the target q4 ended in `1` in **83.2%**
of shots. With control prepared in `1`, it ended in `1` in **81.5%**. No-CZ
references ended in `1` in less than 1%. The pulse was changing the target
almost independently of the control, so we stopped the remaining trials.

Paul's installed QiboLab aligns physical output paths when QRC and QCM
channels are mixed. Its QRC output path takes **170 ns**; its QCM flux path
takes **110 ns plus 340 ns of filter delay**. It therefore starts QRC shot
operations **280 ns later** than QCM flux operations. Our compiler omitted
this shift. In our Q1ASM trace, the target's two rotations began before the
flux pulse reached the device, and flux overlapped readout. Thus the Ramsey
sequence could not measure the intended conditional phase.

For the failed q3→q4 circuit, the compiled second target rotation started at
about 120 ns of sequencer time and target readout at 168 ns. The flux `play`
started at 60 ns. Adding the installed output-path latencies gives about
290 ns for that rotation, 338 ns for readout, and **510 ns for flux arrival**.
The corrected QRC shift moves the rotation to 570 ns and readout to 618 ns,
after the 60 ns flux pulse.

An isolated control that changed only this 280 ns timing (`72039`) restored
conditional contrast. The production compiler now applies the delay only to
mixed QRC/QCM programs, and leaves single-qubit readout programs unchanged.
It pads the QCM shot tail to keep every sequencer's shot length equal.

![q3–q4 before and after output-latency alignment](figures/paul_cz_latency_screen.png)

| q3→q4 screen | Control 0: target `1` | Control 1: target `1` |
| --- | ---: | ---: |
| Original backend `72034` | 83.2% | 81.5% |
| Isolated 280 ns diagnostic `72039` | 6.5% | 88.3% |
| Production fix `72041` | 8.3% | 88.8% |

Paul's own QiboLab path (`72038`) also produced a control-dependent result,
but its test used two X90 pulses rather than the backend's H–CZ–H circuit, so
its percentages are not directly comparable. Its reference I/Q values are
normalized; an initial comparison script incorrectly used a threshold in
integrated backend units (`72036`). We corrected that unit check and repeated
the control before interpreting the QiboLab result.

## Production pair-screen result

Job `72041` fitted and independently verified q3, q4, and q9 readout in one
Cluster session, then rechecked every classifier after switching among the
three qubits. All passed. Its 12 trial circuits screened both Paul pairs in
both control directions:

| Direction | Target `1` with control 0 and CZ | Target `1` with control 1 and no CZ | Target `1` with control 1 and CZ |
| --- | ---: | ---: | ---: |
| q3→q4 | 8.3% | 0.5% | 88.8% |
| q4→q3 | 6.5% | 1.0% | 80.3% |
| q4→q9 | 7.4% | 0.7% | 83.9% |
| q9→q4 | 2.9% | 0.6% | 83.7% |

These are conditional truth-table screens, **not independent CZ fidelities**.
In particular, q9 measured as `1` in only 74.3% of the q9→q4 control-1 CZ
shots, versus 92.5% in its no-CZ reference. Paul and Carlo should review
that degradation before treating the pair as calibrated for high-quality QEC.

## Conditional notebook execution

The exact Qibo circuit sources in the allowed `Qblox-*.ipynb` notebooks were
copied into guarded validation scripts, compared with the notebook QASM, and
vendor dummy-assembled before reserved hardware execution. Each job performs
fresh per-qubit SSRO and rechecks the boundaries before the notebook circuit.

The q2 fast-reset circuit completed 1,000 shots in job `72030`: **96.4%**
ended in `0` after two reset rounds. The T-gate teleportation circuit
completed 10,000 shots in job `72045`. Its local T control measured `1` in
**13.9%** and its teleported output measured `1` in **34.6%**. It ran, but those
outputs differ substantially, so this is not evidence of successful
teleportation. The quantum-state teleportation circuit (`72049`) completed
1,000 shots, with **52.1%** final `1` against 100% from the noiseless Qibo
circuit. All three readout rechecks passed before each of these two jobs.

![Measured notebook outcomes compared with noiseless circuits](figures/paul_notebook_outcomes.png)

No-CZ controls help separate feedback from gate quality. A q4-measurement to
q9 conditional-X circuit (`72050`) matched its feedback bit in **96.5%** of
shots. A q4-to-q3 conditional-S Ramsey circuit (`72053`) did change the q3
result with the feedback bit, but its baseline was already poor: q3 measured
`1` in **28.2%** of feedback-0 shots, when no S correction was requested.
A short q3 H–H Ramsey control (`72054`, repeated in `72055`) ended in `1` in
only **0.6–0.7%** of shots. Adding q4 measurement and a feedback wait raised
that to **27.4–29.0%**. A separate q4-measurement barrier control without a
conditional branch (`72055`) produced **57.0%**. These controls show that q3
loses Ramsey contrast during the q4 readout/wait segment even without a CZ or
conditional S branch. They do **not** by themselves distinguish intrinsic
idle dephasing, readout backaction, resonator settling, or an additional timing
error; the programs have different wait points.

Next, Paul and Carlo should characterize q3 coherence through q4 measurement,
including resonator depletion and the drive start after readout. The two pairs
also need full CZ phase/leakage and fidelity measurements; their truth-table
screens alone do not establish QEC-quality gates. Then rerun the conditional
notebooks against their noiseless output distributions. The notebook submit
flag remains disabled for these two experiments while their measured outputs
are unexplained. The q2 fast-reset path is separately enabled.

The five-qubit repetition code and seven-qubit surface-code prototype remain
blocked by their missing full CZ graphs. Neither was run on hardware.
