"""Two-round fast reset on physical q2 after freshly measured SSRO calibration.

Run on a machine with instrument access and exclusive Cluster reservation.
The YAML supplies pulse/wiring settings. Readout rotation and threshold are
measured and verified before the reset circuit runs; the YAML is not rewritten.
"""

import json
from pathlib import Path

import qibo
from qibo import Circuit, gates
from qblox_backend.calibration import calibrate_readout


def fast_reset():
    circuit = Circuit(1)
    circuit.add(gates.H(0))
    before = circuit.add(gates.M(0, collapse=True, register_name="before_reset"))
    circuit.add(gates.IfElse(before.is_one(), then_do=gates.X(0)))
    again = circuit.add(gates.M(0, collapse=True, register_name="before_reset2"))
    circuit.add(gates.IfElse(again.is_one(), then_do=gates.X(0)))
    circuit.add(gates.M(0, register_name="after_reset"))
    return circuit


def main():
    qibo.set_backend(
        "qblox-backend",
        configuration_path=Path(__file__).resolve().parents[1]
        / "configs" / "garnet",
        physical_qubits=("q2",),
        target="cluster",  # Use "emulator" for schedule simulation without hardware.
    )
    backend = qibo.get_backend()
    if backend.target == "cluster":
        calibrate_readout(backend)
    result = fast_reset()(nshots=1000)
    print("\nFinal counts:", result.frequencies(), flush=True)
    print("\nAll measurement registers:", result.register_frequencies(), flush=True)
    print("\nJoint counts:", result.joint_frequencies(), flush=True)
    payload = {
        "shots": result.nshots,
        "register_order": list(result.register_names),
        "final_counts": dict(result.frequencies()),
        "register_counts": {name: dict(counts) for name, counts in result.register_frequencies().items()},
        "joint_counts": dict(result.joint_frequencies()),
    }
    print("\nQBLOX_FAST_RESET_RESULT=" + json.dumps(payload), flush=True)


if __name__ == "__main__":
    main()
