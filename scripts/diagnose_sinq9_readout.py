"""Repeat relaxed and X-prepared I/Q references without fitting a boundary."""

import argparse
import json
from pathlib import Path

import numpy as np
import qibo

from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.readout import reference_circuit
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q3", "q4", "q9"), default="q3")
    parser.add_argument("--width", type=int, choices=(1, 3), default=1)
    parser.add_argument("--shots", type=int, choices=(1000, 5000), default=1000)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    job_id = slurm_guard()[0] if args.run else None
    placement = (args.qubit,) if args.width == 1 else ("q3", "q4", "q9")
    logical = placement.index(args.qubit)
    qibo.set_backend(
        "qblox-backend", configuration_path=ROOT / "configs/qibolab",
        physical_qubits=placement, target="cluster" if args.run else "emulator",
    )
    backend = qibo.get_backend()
    for excited in (False, True):
        backend.prepare_circuit(reference_circuit(args.width, logical, excited), nshots=args.shots)
    if not args.run:
        print("QBLOX_READOUT_DIAGNOSTIC_OFFLINE_READY", args.qubit, flush=True)
        return

    record = {"job_id": job_id, "qubit": args.qubit, "width": args.width,
              "shots_per_reference": args.shots,
              "purpose": "check I/Q stability and X-preparation contrast; no boundary fitted",
              "references": []}
    path = ROOT.parent / "offline_checks" / f"sinq9_readout_diagnostic_{job_id}.json"
    for index, excited in enumerate((False, True, False, True)):
        slurm_guard()
        label = f"{args.qubit}_{'x' if excited else 'ground'}_{index}"
        payload = capture_circuit(
            reference_circuit(args.width, logical, excited), label, backend=backend,
            shots=args.shots, logical_qubit=logical,
        )
        bins = payload["acquisitions"]["e0"]["bins"]
        iq = np.column_stack((bins["integration"]["path0"], bins["integration"]["path1"]))
        summary = {"label": label, "width": args.width, "shots": args.shots,
                   "excited_preparation": excited,
                   "mean_iq": iq.mean(axis=0).tolist(),
                   "fraction_negative_q": float(np.mean(iq[:, 1] < 0)),
                   "threshold_bit_one_fraction": float(np.mean(bins["threshold"]))}
        record["references"].append(summary)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
        temporary.replace(path)
        print("QBLOX_READOUT_DIAGNOSTIC=" + json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
