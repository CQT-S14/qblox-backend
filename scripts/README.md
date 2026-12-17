# sinq9 CZ hardware screen

`validate_sinq9_pairs.py` checks two graphs. The default `--graph teleportation`
uses q3–q4–q9 and dummy-assembles 12 circuits. `--graph repetition` uses
q3–q4–q5–q6–q7 and dummy-assembles 24 circuits. The `--run` mode requires a
Slurm job reserved on `nqch-login` and the dedicated `.venv_2qgates`
environment. It fits and verifies fresh readout boundaries for every placed
qubit, then checks each CZ edge in both directions with no-CZ references. It
rechecks every readout boundary before and after the pair screens. It writes
partial and final results to
`test-qblox-backend/offline_checks/sinq9_pair_validation_<jobid>.json`.

The experiment is a **functional screen**, not an independent CZ fidelity
measurement. A passing screen alone does not establish the pairs' calibrated
fidelities or authorize interpretation of the QEC notebooks.

Check that the Cluster is free. From a sudo-enabled account on the Qblox login
server, reserve the access node:

```bash
sudo scontrol create reservation ReservationName=qblox_sinq9_screen StartTime=now Duration=60 Nodes=nqch-login Users=nqch-deploy
scontrol show reservation qblox_sinq9_screen -o
```

From the `nqch-deploy` account, after confirming the queue and instrument are
still free, submit the prepared job:

```bash
cd /mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
sbatch --parsable --reservation=qblox_sinq9_screen --export=ALL,SINQ9_RESERVATION=qblox_sinq9_screen scripts/validate_sinq9_pairs.sbatch
```

For the five-qubit repetition chain, add `SINQ9_GRAPH=repetition` to the
`--export` list. The Slurm script allows one hour for the larger screen.

The batch script selects `.venv_2qgates` explicitly and accepts the branches
`main` and `eo-2qgates-paul-calibration`. The Python runner checks the reservation and that its job is the only
running Slurm job on `nqch-login` before each experiment. The reservation does
not stop users who connect to the instrument directly from another machine.
When validation is done, the sudo account can release the reservation with
`sudo scontrol delete ReservationName=qblox_sinq9_screen`.
