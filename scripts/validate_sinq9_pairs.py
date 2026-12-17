"""Screen the q3-q4 and q4-q9 CZ pulses, only from a reserved Slurm job.

Default mode compiles and dummy-assembles every circuit without hardware access.
``--run`` additionally requires the matching Slurm reservation and performs
fresh SSRO before any physical CZ experiment. The result is a screening record,
not an independent CZ fidelity estimate.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from qibo import Circuit, gates
import qibo

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.readout import assess_verification, reference_circuit


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/qibolab"
PLACEMENT = ("q3", "q4", "q9")
PAIRS = ((0, 1), (1, 2))
CHAIN_PLACEMENT = ("q3", "q4", "q5", "q6", "q7")
CHAIN_PAIRS = ((0, 1), (1, 2), (2, 3), (3, 4))
SHOTS = 1000


def branch_guard():
    branch = subprocess.check_output(
        ["git", "-C", str(ROOT), "branch", "--show-current"], text=True
    ).strip()
    if branch not in ("main", "eo-2qgates-paul-calibration"):
        raise RuntimeError(f"Expected main or eo-2qgates-paul-calibration; found {branch!r}")
    if Path(sys.prefix).name != ".venv_2qgates":
        raise RuntimeError("Run with the dedicated .venv_2qgates/bin/python")


def slurm_guard():
    job_id = os.environ.get("SLURM_JOB_ID", "")
    reservation = os.environ.get("SINQ9_RESERVATION", "")
    if not job_id.isdecimal() or not re.fullmatch(r"[A-Za-z0-9_.-]+", reservation):
        raise RuntimeError("Hardware mode needs a Slurm job and SINQ9_RESERVATION")
    job = subprocess.check_output(["scontrol", "show", "job", "-o", job_id], text=True)
    fields = set(job.split())
    if (f"Reservation={reservation}" not in fields
            and f"ReservationName={reservation}" not in fields) or "NodeList=nqch-login" not in fields:
        raise RuntimeError("Slurm job is not reserved on nqch-login")
    jobs = subprocess.check_output(
        ["squeue", "-h", "-w", "nqch-login", "-t", "R", "-o", "%i"], text=True
    ).split()
    if jobs != [job_id]:
        raise RuntimeError(f"Unexpected concurrent Slurm jobs on nqch-login: {jobs}")
    return job_id, reservation


def trial(control, target, prepared_control, use_cz, nqubits=3):
    circuit = Circuit(nqubits)
    if prepared_control:
        circuit.add(gates.X(control))
    circuit.add(gates.H(target))
    if use_cz:
        circuit.add(gates.CZ(control, target))
    circuit.add(gates.H(target))
    circuit.add(gates.M(control, register_name="control"))
    circuit.add(gates.M(target, register_name="target"))
    return circuit


def trials(placement=PLACEMENT, pairs=PAIRS):
    for left, right in pairs:
        for control, target in ((left, right), (right, left)):
            for prepared_control, use_cz in ((0, True), (1, False), (1, True)):
                label = f"{placement[control]}_to_{placement[target]}_c{prepared_control}_{'cz' if use_cz else 'reference'}"
                yield label, control, target, prepared_control, use_cz, trial(
                    control, target, prepared_control, use_cz, len(placement)
                )


def save_record(record, job_id):
    folder = ROOT.parent / "offline_checks"
    folder.mkdir(exist_ok=True)
    path = folder / f"sinq9_pair_validation_{job_id}.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)
    print(f"QBLOX_PAIR_RECORD={path}", flush=True)


def recheck_readout(backend, placement, ssro, record, job_id, stage):
    field = "ssro_recheck" if stage == "before" else "ssro_final_recheck"
    for logical, physical in enumerate(placement):
        slurm_guard()
        ground = capture_circuit(reference_circuit(len(placement), logical),
                                 f"pair_{stage}_{physical}_ground_recheck",
                                 backend=backend, shots=1000,
                                 logical_qubit=logical)
        excited = capture_circuit(reference_circuit(len(placement), logical, True),
                                  f"pair_{stage}_{physical}_x_recheck",
                                  backend=backend, shots=1000,
                                  logical_qubit=logical)
        check = assess_verification(ground, excited, ssro[physical]["calibration"])
        record[field][physical] = check
        save_record(record, job_id)
        print("QBLOX_PAIR_SSRO_RECHECK=" + json.dumps({
            "stage": stage,
            "physical_qubit": physical,
            "ground_zero_fraction": check["ground_reference_zero_fraction"],
            "x_one_fraction": check["x_reference_one_fraction"],
            "passed": check["passed"],
        }), flush=True)
        if not check["passed"]:
            raise RuntimeError(f"Readout drifted {stage} CZ screening: {physical}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="use reserved hardware")
    parser.add_argument("--graph", choices=("teleportation", "repetition"),
                        default="teleportation")
    args = parser.parse_args()
    branch_guard()
    job_id, reservation = slurm_guard() if args.run else (None, None)
    placement, pairs = ((PLACEMENT, PAIRS) if args.graph == "teleportation"
                        else (CHAIN_PLACEMENT, CHAIN_PAIRS))
    qibo.set_backend(
        "qblox-backend", configuration_path=CONFIG, physical_qubits=placement,
        target="cluster" if args.run else "emulator",
    )
    backend = qibo.get_backend()
    planned = list(trials(placement, pairs))
    for label, _, _, _, _, circuit in planned:
        backend.prepare_circuit(circuit, nshots=SHOTS, preflight=True)
        print(f"QBLOX_PAIR_PREFLIGHT={label}", flush=True)
    if not args.run:
        print(f"QBLOX_PAIR_OFFLINE_READY={len(planned)}", flush=True)
        return

    with stable_readout_session(backend):
        # Each placed qubit must pass fresh reference acquisition and verification.
        ssro = calibrate_readout(backend)
        record = {
            "schema": 1,
            "purpose": "CZ conditional-phase screening, not gate fidelity",
            "job_id": job_id,
            "reservation": reservation,
            "graph": args.graph,
            "placement": placement,
            "source_commit": subprocess.check_output(
                ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
            ).strip(),
            "ssro": ssro,
            "ssro_recheck": {},
            "ssro_final_recheck": {},
            "trials": [],
        }
        save_record(record, job_id)
        # A different qubit's program can reconfigure shared QRC paths. Verify
        # each saved classifier before and after the full graph screen.
        recheck_readout(backend, placement, ssro, record, job_id, "before")
        for label, control, target, prepared_control, use_cz, circuit in planned:
            # Recheck ownership before each hardware execution. A direct connection
            # from another machine still requires human coordination.
            slurm_guard()
            result = circuit(nshots=SHOTS)
            counts = result.register_frequencies()
            control_counts = dict(counts["control"])
            target_counts = dict(counts["target"])
            observed = {
                "label": label,
                "control": placement[control],
                "target": placement[target],
                "prepared_control": prepared_control,
                "cz": use_cz,
                "shots": result.nshots,
                "control_counts": control_counts,
                "target_counts": target_counts,
                "joint_counts": dict(result.joint_frequencies(registers=("control", "target"))),
                "target_one_fraction": target_counts.get("1", 0) / result.nshots,
            }
            record["trials"].append(observed)
            save_record(record, job_id)
            print("QBLOX_PAIR_SCREEN=" + json.dumps(observed, allow_nan=False), flush=True)
            # Screening thresholds only: these are not CZ fidelity estimates.
            if (prepared_control == 0 and use_cz and observed["target_one_fraction"] > .30
                    or prepared_control == 1 and not use_cz and observed["target_one_fraction"] > .20
                    or prepared_control == 1 and use_cz and observed["target_one_fraction"] < .60):
                raise RuntimeError(f"CZ screening contrast failed for {label}; remaining pulses stopped")
        recheck_readout(backend, placement, ssro, record, job_id, "after")


if __name__ == "__main__":
    main()
