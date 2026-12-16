"""Measure the phases of the CZs of a placement, only from a reserved Slurm job.

Default mode compiles and dummy-assembles every circuit without hardware access.
``--run`` additionally requires the matching Slurm reservation and performs
fresh SSRO before any physical CZ experiment. The phases of both qubits and the
conditional phase are fitted from Ramsey scans (cf. qblox_backend.calibration.cz).
They do not include the incoherent errors of the gate: this is not a fidelity.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import qibo

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.calibration.cz import (
    SCAN_PHASES, assess_direction, assess_pair, expected_contrast, ramsey_circuit,
)


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/qibolab"
PLACEMENT = ("q3", "q4", "q9")
PAIRS = ((0, 1), (1, 2))
CHAIN_PLACEMENT = ("q3", "q4", "q5", "q6", "q7")
CHAIN_PAIRS = ((0, 1), (1, 2), (2, 3), (3, 4))
SHOTS = 3000
BRANCHES = ("eo-2qgates-paul-calibration", "cz-fix")


def branch_guard():
    branch = subprocess.check_output(
        ["git", "-C", str(ROOT), "branch", "--show-current"], text=True
    ).strip()
    if branch not in BRANCHES:
        raise RuntimeError(f"Expected one of the branches {BRANCHES}; found {branch!r}")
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


def scans(placement=PLACEMENT, pairs=PAIRS):
    """Yield ``(pair, control, target, circuits)``, with a circuit per phase."""
    for pair in pairs:
        for control, target in (pair, pair[::-1]):
            yield pair, control, target, [
                ramsey_circuit(len(placement), control, target, phase)
                for phase in SCAN_PHASES
            ]


def save_record(record, job_id):
    folder = ROOT.parent / "offline_checks"
    folder.mkdir(exist_ok=True)
    path = folder / f"sinq9_pair_validation_{job_id}.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)
    print(f"QBLOX_PAIR_RECORD={path}", flush=True)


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
    planned = list(scans(placement, pairs))
    for _, control, target, circuits in planned:
        for circuit in circuits:
            backend.prepare_circuit(circuit, nshots=SHOTS, preflight=True)
        print(f"QBLOX_PAIR_PREFLIGHT={placement[control]}-{placement[target]} "
              f"target={placement[target]}", flush=True)
    if not args.run:
        print(f"QBLOX_PAIR_OFFLINE_READY={sum(len(p[-1]) for p in planned)}", flush=True)
        return

    with stable_readout_session(backend):
        # Each placed qubit must pass fresh reference acquisition and verification.
        ssro = calibrate_readout(backend)
        record = {
            "schema": 2,
            "purpose": "CZ phases from Ramsey scans, not gate fidelity",
            "job_id": job_id,
            "reservation": reservation,
            "graph": args.graph,
            "placement": placement,
            "source_commit": subprocess.check_output(
                ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
            ).strip(),
            "ssro": ssro,
            "scan_phases": SCAN_PHASES,
            "shots": SHOTS,
            "scans": [],
            "pairs": {},
        }
        save_record(record, job_id)
        fractions = {
            q: (report["verification"]["ground_reference_zero_fraction"],
                report["verification"]["x_reference_one_fraction"])
            for q, report in ssro.items()
        }
        directions = {}
        for pair, control, target, circuits in planned:
            counts = []
            for circuit in circuits:
                # Recheck ownership before each hardware execution. A direct connection
                # from another machine still requires human coordination.
                slurm_guard()
                result = circuit(nshots=SHOTS)
                counts.append(dict(result.joint_frequencies(
                    registers=("control", "target"))))
            names = tuple(placement[q] for q in pair)
            control, target = placement[control], placement[target]
            record["scans"].append({"pair": names, "control": control,
                                    "target": target, "counts": counts})
            save_record(record, job_id)
            directions.setdefault(names, {})[target] = assess_direction(
                counts, expected_contrast(fractions[control], fractions[target]))
            if len(directions[names]) == 2:
                report = assess_pair(names, directions[names],
                                     backend.configuration.cz_for(*names).phase_corrections)
                record["pairs"]["-".join(names)] = report
                print("QBLOX_PAIR_PHASES=" + json.dumps(
                    {"pair": names, **report}, allow_nan=False), flush=True)
            save_record(record, job_id)
    failed = [name for name, report in record["pairs"].items() if not report["passed"]]
    if failed:
        raise RuntimeError(f"CZ phases out of tolerance: {', '.join(failed)}")


if __name__ == "__main__":
    main()
