# sinq9 CZ phase check

`validate_sinq9_pairs.py` measures the phases of the CZs of a placement. The default
`--graph teleportation` uses q3–q4–q9 and takes 12 circuits; `--graph repetition` uses
q3–q4–q5–q6–q7 and takes 24. Without `--run` it never connects to
the instrument. `--run` requires a Slurm job reserved on `nqch-login` and the dedicated
`.venv_2qgates` environment. It first fits and verifies fresh readout boundaries, with
4 more circuits per placed qubit.

## What is measured

The former screen ran `H - CZ - H` on the target and required `P(1) < 0.30` with the
control in 0 and `P(1) > 0.60` with the control in 1. Since `P(1) = (1 - cos(phase))/2`
is flat around 0 and pi, it accepted errors of up to 66 degrees on the target phase and
78 degrees on the conditional one.

Now the phase of the second `H` is scanned over 3 values, in both directions of each
pair: 6 circuits per pair, of 3,000 shots. The control starts in a superposition and is
measured directly, so each circuit covers both of its states. The fits give:

| Phase | Meaning if it is wrong | Fix |
| --- | --- | --- |
| target, control in 0 | the virtual-Z correction of that qubit is wrong | update its `virtualz` phase; the record suggests a value |
| conditional | the flux pulse does not make a CZ | recalibrate the flux amplitude or duration |

A pair passes if every phase is within 10 degrees and known to better than 3 degrees, and
the contrast is at least 85% of the one expected from the readout errors. Three values
are the minimum for a fit, so there is no check of its quality. An error of 10 degrees on all the phases is an
average gate infidelity of about 3%. The limits are in
`src/qblox_backend/calibration/cz.py`. All the pairs are measured before the script
reports a failure. Suggested corrections are never applied: the pinned source files
stay as they are.

This is still not a CZ fidelity. Pairs are measured one at a time, while the repetition
code plays q3–q4 and q5–q6 simultaneously.

Results are written after every scan to
`test-qblox-backend/offline_checks/sinq9_pair_validation_<jobid>.json` (`"schema": 2`).
`validate_sinq9_conditional.py` requires such a record, with the pairs passed: records of
the former screen are rejected.

## Running it

Check that the Cluster is free. From a sudo-enabled account on the Qblox login
server, reserve the access node:

```bash
sudo scontrol create reservation ReservationName=qblox_sinq9_screen StartTime=now Duration=20 Nodes=nqch-login Users=nqch-deploy
scontrol show reservation qblox_sinq9_screen -o
```

From the `nqch-deploy` account, after confirming the queue and instrument are
still free, submit the prepared job:

```bash
cd /mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
sbatch --parsable --reservation=qblox_sinq9_screen --export=ALL,SINQ9_RESERVATION=qblox_sinq9_screen scripts/validate_sinq9_pairs.sbatch
```

For the five-qubit repetition chain, add `SINQ9_GRAPH=repetition` to the
`--export` list. The shots themselves, with 200 us of relaxation, take about 15 seconds
for the teleportation graph and 30 for the repetition one, readout calibration included.
Compiling and uploading the circuits comes on top. The Slurm script stops after 15
minutes, and results are saved after every scan.

The batch script selects `.venv_2qgates` explicitly and accepts the branches
`eo-2qgates-paul-calibration` and `cz-fix`. The Python runner checks the reservation and that its job is the only
running Slurm job on `nqch-login` before each experiment. The reservation does
not stop users who connect to the instrument directly from another machine.
When validation is done, the sudo account can release the reservation with
`sudo scontrol delete ReservationName=qblox_sinq9_screen`.
