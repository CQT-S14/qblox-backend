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
from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.cz import (
    SCAN_PHASES, assess_direction, assess_pair, ramsey_circuit,
)
from qblox_backend.calibration.readout import assess_verification, reference_circuit


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/qibolab"
PLACEMENT = ("q3", "q4", "q9")
PAIRS = ((0, 1), (1, 2))
CHAIN_PLACEMENT = ("q3", "q4", "q5", "q6", "q7")
CHAIN_PAIRS = ((0, 1), (1, 2), (2, 3), (3, 4))
SHOTS = 1000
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
    """Yield ``(pair, target, use_cz, excited, circuits)``, with a circuit per phase."""
    for left, right in pairs:
        for control, target in ((left, right), (right, left)):
            for use_cz in (False, True):
                for excited in (False, True):
                    circuits = [
                        ramsey_circuit(len(placement), control, target, excited=excited,
                                       use_cz=use_cz, phase=phase)
                        for phase in SCAN_PHASES
                    ]
                    yield (left, right), target, use_cz, excited, circuits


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
    planned = list(scans(placement, pairs))
    for pair, target, use_cz, excited, circuits in planned:
        for circuit in circuits:
            backend.prepare_circuit(circuit, nshots=SHOTS, preflight=True)
        label = "-".join(placement[q] for q in pair)
        print(f"QBLOX_PAIR_PREFLIGHT={label} target={placement[target]} "
              f"cz={int(use_cz)} control={int(excited)}", flush=True)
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
            "ssro_recheck": {},
            "ssro_final_recheck": {},
            "scan_phases": SCAN_PHASES,
            "shots": SHOTS,
            "scans": [],
            "pairs": {},
        }
        save_record(record, job_id)
        # A different qubit's program can reconfigure shared QRC paths. Verify
        # each saved classifier before and after the full graph screen.
        recheck_readout(backend, placement, ssro, record, job_id, "before")
        counts = {}
        for pair, target, use_cz, excited, circuits in planned:
            ones = []
            for circuit in circuits:
                # Recheck ownership before each hardware execution. A direct connection
                # from another machine still requires human coordination.
                slurm_guard()
                result = circuit(nshots=SHOTS)
                ones.append(int(result.register_frequencies()["target"].get("1", 0)))
            counts.setdefault((pair, target), {False: {}, True: {}})[use_cz][excited] = ones
            record["scans"].append({
                "pair": [placement[q] for q in pair], "target": placement[target],
                "cz": use_cz, "prepared_control": int(excited), "target_ones": ones,
            })
            save_record(record, job_id)
            if any(len(counts.get((pair, q), {}).get(cz, {})) < 2
                   for q in pair for cz in (False, True)):
                continue
            names = tuple(placement[q] for q in pair)
            report = assess_pair(
                names,
                {placement[q]: assess_direction(counts[pair, q], SHOTS) for q in pair},
                backend.configuration.cz_for(*names).phase_corrections,
            )
            record["pairs"]["-".join(names)] = report
            save_record(record, job_id)
            print("QBLOX_PAIR_PHASES=" + json.dumps(
                {"pair": names, **report}, allow_nan=False), flush=True)
        recheck_readout(backend, placement, ssro, record, job_id, "after")
    failed = [name for name, report in record["pairs"].items() if not report["passed"]]
    if failed:
        raise RuntimeError(f"CZ phases out of tolerance: {', '.join(failed)}")


if __name__ == "__main__":
    main()
