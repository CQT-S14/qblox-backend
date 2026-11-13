"""Two-round fast reset on physical q2 using Carlo's Garnet calibration.

Run on a machine with instrument access and exclusive Cluster reservation.
The DRAG recipe and threshold convention are documented in Carlo_Questions.md.
"""

from pathlib import Path

import qibo
from qibo import Circuit, gates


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
        / "tmp_config_sources" / "carlo_config_files",
        physical_qubits=("q2",),
        target="cluster",  # Use "emulator" for schedule simulation without hardware.
    )
    result = fast_reset()(nshots=1000)
    print("\nFinal counts:", result.frequencies(), flush=True)
    print("\nAll measurement registers:", result.register_frequencies(), flush=True)
    print("\nJoint counts:", result.joint_frequencies(), flush=True)


if __name__ == "__main__":
    main()
