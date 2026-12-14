# Paul calibration hardware validation, 14 December 2026

Scope: step 7 only, on branch `eo-2qgates-paul-calibration`, using the pinned
Paul `sinq9` snapshot. Jobs ran on `nqch-login` under reservation
`elis_qblox_paul_2q` with the dedicated `.venv_2qgates` environment.

## Outcome

The twelve planned q3–q4 and q4–q9 screening circuits compiled and passed the
vendor dummy preflight. Hardware validation stopped at the required fresh
single-shot readout check on q3. **No CZ screening circuit or CZ pulse ran, and
neither pair is hardware validated by these jobs.** No conditional notebook was
run on hardware.

Job `71947` fitted a boundary to q3 reference data, but independent ground and
X verification failed (ground labelled zero in 0.2% of shots; X labelled one
in 0.7%). The fitter was then strengthened to require the X reference to
populate the excited I/Q cloud measurably more than the relaxed reference.
With that guard, job `71950` stopped before verification: the estimated excited
fractions were 0.004 for ground and 0.005 for X. Both jobs stopped before CZ.

Diagnostic jobs alternated ground and X preparations without fitting a
boundary. Their mean integrated I/Q results are in the server's
`/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/paul_readout_diagnostic_<job>.json`
and full per-shot bins are in `slurm_logs/paul-readout-diagnostic-<job>.out`.

| Job | Qubit, width, shots per reference | Observed behavior |
| --- | --- | --- |
| `71949` | q3, 1, 1000 | Ground means near (-26, -35); X means near (-31, +31), but source threshold labels are reversed. |
| `71951` | q3, 1, 5000 | First ground and X both near (-26, -35); second ground and X both near (-31, +31). |
| `71952` | q3, 3, 1000 | Same overlap and between-acquisition I/Q change as `71951`. |
| `71954` | q4, 1, 1000 | First ground and X both near (+24, -22); later ground moved near (-29, -16), then X returned near (+24, -22). |

Changing placement width or shot count did not reliably restore X contrast.
q4 shows the same general problem as q3. The shift between acquisitions makes
the source's saved readout threshold unsuitable for interpreting these runs.
The data do not yet distinguish device drift, stale calibration, or a remaining
QRC configuration/execution mismatch.

## Code and source checks

The q3 X program contains a 40 ns DRAG drive pulse on slot 5 `out4`, followed
by readout on slot 5 `io0`; the relaxed reference has no drive pulse. The q3
drive NCO is -71,297,332 Hz and readout NCO is -428,886,827 Hz, derived from
Paul's frequencies and LO settings. The compiler issues `reset_ph` per shot,
and q3 reference programs have the same sequencer settings for width 1 and 3.
QiboLab's QRC sequencing also calls `cluster.reset()` before an experiment.
These checks establish what was uploaded; they do not establish that the
physical pulse reached or rotated the qubit.

## Gate for further hardware work

Obtain repeatable, labelled ground/X I/Q separation on every measured qubit
under the Paul configuration, then fit and independently verify each boundary.
Only then rerun the q3–q4/q4–q9 conditional-phase screens. If separation still
fails, compare the active device calibration and QRC output/readout state with
Paul's current working setup before changing pulse amplitudes or classifier
thresholds. The Carlo safety branch and its configuration were untouched.
