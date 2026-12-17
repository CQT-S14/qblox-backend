"""Readout-only check of q3/q4/q9 classifier stability across reconfiguration."""

import argparse
import json

import qibo

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.readout import assess_verification, reference_circuit
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard

PLACEMENT = ("q3", "q4", "q9")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=PLACEMENT,
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    for qubit in range(3):
        for excited in (False, True):
            backend.prepare_circuit(reference_circuit(3, qubit, excited),
                                    nshots=2000, preflight=True)
            backend.prepare_circuit(reference_circuit(3, qubit, excited),
                                    nshots=1000, preflight=True)
    if not args.run:
        print("SINQ9_MULTI_SSRO_OFFLINE_READY", flush=True)
        return
    with stable_readout_session(backend):
        reports = calibrate_readout(backend, reference_shots=2000,
                                    verification_shots=1000)
        print("SINQ9_MULTI_SSRO_INITIAL_PASS=" + json.dumps({
            name: report["verification"]["passed"]
            for name, report in reports.items()}), flush=True)
        # Revisit every classifier after the other qubits have changed the
        # active readout and drive paths. Stop before any CZ or notebook run.
        for logical, physical in enumerate(PLACEMENT):
            slurm_guard()
            ground = capture_circuit(reference_circuit(3, logical),
                                     f"multi_{physical}_ground_recheck",
                                     backend=backend, shots=1000,
                                     logical_qubit=logical)
            excited = capture_circuit(reference_circuit(3, logical, True),
                                      f"multi_{physical}_x_recheck",
                                      backend=backend, shots=1000,
                                      logical_qubit=logical)
            check = assess_verification(ground, excited,
                                        reports[physical]["calibration"])
            print("SINQ9_MULTI_SSRO_RECHECK=" + json.dumps({
                "qubit": physical,
                "ground_zero_fraction": check["ground_reference_zero_fraction"],
                "x_one_fraction": check["x_reference_one_fraction"],
                "passed": check["passed"],
            }), flush=True)
            if not check["passed"]:
                raise RuntimeError(f"Classifier moved after switching qubits: {physical}")


if __name__ == "__main__":
    main()
