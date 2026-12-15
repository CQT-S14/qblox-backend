"""Reserved readout diagnostic with an explicit acquisition-delay candidate.

The override exists only in this process. The pinned source and normal backend
loader stay unchanged, and no CZ or notebook circuit is run by this script.
"""

import argparse
import json

import qibo

import qblox_backend.configuration.qibolab as qibolab_config
from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.calibration.readout import reference_circuit
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q5", "q6", "q7"), default="q5")
    parser.add_argument("--filter-delay-ns", type=int, choices=(0, 340), required=True)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    job_id, reservation = slurm_guard() if args.run else (None, None)
    qibolab_config.FILTER_DELAY_NS = args.filter_delay_ns
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=(args.qubit,),
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    actual_delay = backend.configuration.qubits[args.qubit].readout.time_of_flight
    expected_delay = 324 + args.filter_delay_ns
    if actual_delay != expected_delay:
        raise RuntimeError(f"Unexpected acquisition delay: {actual_delay} ns")
    for excited in (False, True):
        backend.prepare_circuit(reference_circuit(1, 0, excited),
                                nshots=2000, preflight=True)
    print("SINQ9_ACQUISITION_TIMING_READY=" + json.dumps({
        "job_id": job_id, "reservation": reservation, "qubit": args.qubit,
        "time_of_flight_ns": actual_delay,
        "source_files_unchanged": True,
    }), flush=True)
    if not args.run:
        return
    with stable_readout_session(backend):
        report = calibrate_readout(backend, reference_shots=2000,
                                   verification_shots=1000,
                                   physical_qubits=(args.qubit,))
    print("SINQ9_ACQUISITION_TIMING_PASS=" + json.dumps(report, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
