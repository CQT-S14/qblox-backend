"""Reserved readout-only q4-to-q9 conditional-X feedback check."""

import argparse
import json

import qibo
from qibo import Circuit, gates

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def circuit():
    c = Circuit(2)
    c.add(gates.H(0))
    feedback = c.add(gates.M(0, collapse=True, register_name="feedback"))
    c.add(gates.IfElse(feedback.is_one(), then_do=gates.X(1)))
    c.add(gates.M(1, register_name="target"))
    return c


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=("q4", "q9"),
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    c = circuit()
    backend.prepare_circuit(c, nshots=1000, preflight=True)
    if not args.run:
        print("SINQ9_CROSS_FEEDBACK_OFFLINE_READY", flush=True)
        return
    with stable_readout_session(backend):
        calibrate_readout(backend, reference_shots=2000, verification_shots=1000)
        slurm_guard()
        result = c(nshots=1000)
        joint = dict(result.joint_frequencies(registers=("feedback", "target")))
        payload = {"shots": result.nshots, "joint_counts": joint,
                   "match_fraction": (joint.get("0 0", 0) + joint.get("1 1", 0)) / result.nshots}
        print("SINQ9_CROSS_FEEDBACK_RESULT=" + json.dumps(payload), flush=True)


if __name__ == "__main__":
    main()
