# Paul CZ hardware screen

`validate_paul_pairs.py` checks the proposed `q3-q4-q9` chain. Its default mode
only compiles and dummy-assembles 12 circuits. The `--run` mode requires a Slurm
job reserved on `nqch-login` and the dedicated `.venv_2qgates` environment.
It fits and verifies fresh readout boundaries for q3, q4, and q9 before running
any CZ circuit. It then measures the conditional action of q3-q4 and q4-q9 in
both directions, with no-CZ references. It writes partial and final results to
`test-qblox-backend/offline_checks/paul_pair_validation_<jobid>.json`.

The experiment is a **functional screen**, not an independent CZ fidelity
measurement. A passing screen alone does not establish the pairs' calibrated
fidelities or authorize interpretation of the QEC notebooks.

The instrument users must confirm the Cluster is free. From a sudo-enabled
account on `cqt-paul-server`, reserve the access node:

```bash
sudo scontrol create reservation ReservationName=elis_qblox_paul_2q StartTime=now Duration=60 Nodes=nqch-login Users=nqch-deploy
scontrol show reservation elis_qblox_paul_2q -o
```

From the `nqch-deploy` account, after confirming the queue and instrument are
still free, submit the prepared job:

```bash
cd /mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
sbatch --parsable --reservation=elis_qblox_paul_2q --export=ALL,PAUL_RESERVATION=elis_qblox_paul_2q scripts/validate_paul_pairs.sbatch
```

The batch script selects `.venv_2qgates` explicitly and checks the feature
branch. The Python runner checks the reservation and that its job is the only
running Slurm job on `nqch-login` before each experiment. The reservation does
not stop users who connect to the instrument directly from another machine.
When validation is done, the sudo account can release the reservation with
`sudo scontrol delete ReservationName=elis_qblox_paul_2q`.
