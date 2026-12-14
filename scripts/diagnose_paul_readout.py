"""Repeat relaxed and X-prepared I/Q references without fitting a boundary."""

import argparse
import json
from pathlib import Path

import numpy as np
import qibo

from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.readout import reference_circuit
from validate_paul_pairs import ROOT, branch_guard, slurm_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q3", "q4", "q9"), default="q3")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    job_id = slurm_guard()[0] if args.run else None
    qibo.set_backend(
        "qblox-backend", configuration_path=ROOT / "configs/qibolab",
        physical_qubits=(args.qubit,), target="cluster" if args.run else "emulator",
    )
    backend = qibo.get_backend()
    for excited in (False, True):
        backend.prepare_circuit(reference_circuit(1, 0, excited), nshots=1000)
    if not args.run:
        print("QBLOX_READOUT_DIAGNOSTIC_OFFLINE_READY", args.qubit, flush=True)
        return

    record = {"job_id": job_id, "qubit": args.qubit, "shots_per_reference": 1000,
              "purpose": "check I/Q stability and X-preparation contrast; no boundary fitted",
              "references": []}
    path = ROOT.parent / "offline_checks" / f"paul_readout_diagnostic_{job_id}.json"
    for index, excited in enumerate((False, True, False, True)):
        slurm_guard()
        label = f"{args.qubit}_{'x' if excited else 'ground'}_{index}"
        payload = capture_circuit(
            reference_circuit(1, 0, excited), label, backend=backend,
            shots=1000, logical_qubit=0,
        )
        bins = payload["acquisitions"]["e0"]["bins"]
        iq = np.column_stack((bins["integration"]["path0"], bins["integration"]["path1"]))
        summary = {"label": label, "excited_preparation": excited,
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
