"""Reserved single-qubit SSRO gate check; never executes a CZ or notebook."""

import argparse
import json

import qibo

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9"), default="q3")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    job_id, reservation = slurm_guard() if args.run else (None, None)
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=(args.qubit,),
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    for excited in (False, True):
        from qblox_backend.calibration.readout import reference_circuit
        backend.prepare_circuit(reference_circuit(1, 0, excited),
                                nshots=2000, preflight=True)
    if not args.run:
        print(f"SINQ9_SSRO_ONLY_OFFLINE_READY={args.qubit}", flush=True)
        return
    print(f"SINQ9_SSRO_ONLY_JOB={job_id}:{reservation}:{args.qubit}", flush=True)
    with stable_readout_session(backend):
        report = calibrate_readout(backend, reference_shots=2000,
                                   verification_shots=1000,
                                   physical_qubits=(args.qubit,))
    print("SINQ9_SSRO_ONLY_PASS=" + json.dumps(report, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
