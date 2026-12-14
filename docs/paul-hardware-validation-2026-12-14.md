# Paul calibration hardware validation, 14 December 2026

Scope: step 7 only, on branch `eo-2qgates-paul-calibration`, using the pinned
Paul `sinq9` snapshot. Jobs ran on `nqch-login` under reservation
`elis_qblox_paul_2q` with the dedicated `.venv_2qgates` environment.

## In plain language

Before we can trust a measured 0 or 1, we run the same readout twice: once
after waiting for the qubit to relax, and once after requesting an X pulse to
flip it. The two sets of measurement points should form repeatable, distinct
groups. On q3 they did in one short run, but in later runs the distributions
from *separate* no-X and X acquisitions occupied the same I/Q region. We did
not observe two state blobs merging within a single acquisition. The measured
distribution also moved between separate acquisitions, even
when no X pulse was requested. q4 showed the same kind of movement. A fixed
classification line cannot repair that: it would sometimes give a confident
answer about the wrong state. We therefore stopped before testing CZ gates.

Two concrete possibilities remain: the requested X microwave pulse sometimes
does not rotate the qubit, or a hardware setting/state changes between separate
acquisitions. The compiled X program contains Paul's drive pulse, but this
does not prove it reaches the qubit. Our runner resets and reconfigures the
Cluster for each acquisition; the applied LO/readout settings, standing flux
biases, and any settling after reconfiguration need direct comparison with
Paul's working QiboLab sequence. Stale drive/readout calibration is also
possible. An incorrect discriminator angle or threshold can mislabel a fixed
I/Q distribution but cannot itself move the *raw* I/Q points. The plots do
**not** identify the failing setting or show that Paul's CZ pulses are bad.

## Plots to attach when asking for help

The figures come from the raw per-shot I/Q bins in the Slurm logs. Each panel
represents a separate acquisition; "No X" means passive relaxation, not a
verified ground state. The large X-shaped marker is the mean of *all* shots in
that acquisition. The scatter plot shows up to 500 individual shots per panel.

![Raw I/Q reference clouds for q3 and q4](figures/paul_readout_iq_clouds.png)

![Cloud centers in acquisition order](figures/paul_readout_acquisition_order.png)

The first q3 row (job `71949`) shows the expected separation. The second q3
row (job `71951`) shows that the first no-X and X acquisitions land in the
same region, then
both later acquisitions land at a different location. On q4 (job `71954`),
one no-X acquisition moves away and the following X acquisition moves back.
This rules out solving the problem by merely moving the classification line.
In job `71949`, Paul's saved q3 discriminator also labelled 100% of no-X shots
as bit 1 and only about 10% of X shots as bit 1; its current orientation is
unsuitable even during that apparently separated run.

### Copyable Slack message for Paul and Carlo

> Hi Paul and Carlo — we tried validating q3–q4–q9 using Paul's `sinq9`
> configuration from `qiboteam/qibolab_platforms_nqch`, `qblox-demo` commit
> `5216d5693a7495b53d6b81c32d59921ed9230aa2`, in our isolated
> `qblox-backend` Paul branch. The circuits compile and pass the Qblox dummy
> check. On real hardware, we stopped before any CZ pulse because the required
> single-qubit readout check is not repeatable. We alternated no-X (relaxed)
> and X-requested references on q3 and q4. Each plotted panel is a separate
> acquisition. q3's two reference distributions separated once, but in later
> runs the no-X and X acquisitions landed in the same I/Q region. The location
> also changed between acquisitions; q4 showed a similar no-X jump. This could
> mean the X pulse is ineffective in some runs or that hardware settings/state
> change when we reconfigure between acquisitions. Please see the two
> attached plots. In the one separated q3 run, the saved discriminator labelled
> the no-X shots as 1 and most X shots as 0, so it also needs fresh calibration.
> This is not yet evidence about CZ fidelity.
>
> Could you help check (1) whether the q3/q4 drive, readout frequencies and
> flux operating points in that commit still match the current device;
> (2) whether QiboLab applies any additional QRC/readout settings or preserves
> state between acquisitions that our backend must reproduce; and (3) whether
> you have a current minimal q3/q4 no-X versus X run with raw I/Q that we can
> compare against? We can share the full Slurm logs for jobs `71949`, `71951`,
> and `71954` if useful.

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

The next reserved diagnostic should distinguish drive failure from a changing
readout/configuration state. Compare repeated no-X references with alternating
no-X/X references, and compare our result with a currently working QiboLab
measurement of the same qubit using the same Paul source revision. Record the
actual drive output connection, LO/NCO settings, readout settings and standing
flux offsets after each reconfiguration. If no-X repeats move without any X
pulse, investigate readout or configuration state first; if no-X stays stable
but X makes no difference, investigate the drive path and pulse calibration.

Obtain repeatable, labelled ground/X I/Q separation on every measured qubit
under the Paul configuration, then fit and independently verify each boundary.
Only then rerun the q3–q4/q4–q9 conditional-phase screens. If separation still
fails, compare the active device calibration and QRC output/readout state with
Paul's current working setup before changing pulse amplitudes or classifier
thresholds. The Carlo safety branch and its configuration were untouched.
