"""Reserved hardware replay of the Qblox fast-reset notebook circuit on q2."""

import argparse
import json
import qibo
from qibo import Circuit, gates
from qblox_backend.calibration import calibrate_readout, stable_readout_session
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def circuit():
    c = Circuit(1)
    c.add(gates.H(0))
    before = c.add(gates.M(0, collapse=True, register_name="before_reset"))
    c.add(gates.IfElse(before.is_one(), then_do=gates.X(0)))
    before2 = c.add(gates.M(0, collapse=True, register_name="before_reset2"))
    c.add(gates.IfElse(before2.is_one(), then_do=gates.X(0)))
    c.add(gates.M(0, register_name="after_reset"))
    return c


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=("q2",),
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    c = circuit()
    backend.prepare_circuit(c, nshots=1000, preflight=True)
    if not args.run:
        print("SINQ9_FAST_RESET_OFFLINE_READY", flush=True)
        return
    with stable_readout_session(backend):
        calibrate_readout(backend)
        slurm_guard()
        result = c(nshots=1000)
        payload = {
            "shots": result.nshots,
            "register_order": list(result.register_names),
            "final_counts": dict(result.frequencies()),
            "register_counts": {name: dict(counts) for name, counts in result.register_frequencies().items()},
            "joint_counts": dict(result.joint_frequencies()),
        }
        print("QBLOX_FAST_RESET_RESULT=" + json.dumps(payload), flush=True)


if __name__ == "__main__":
    main()
