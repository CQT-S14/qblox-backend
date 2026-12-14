"""State teleportation on Paul's candidate q3-q4-q9 CZ chain."""

from pathlib import Path
import qibo
from qibo import Circuit, gates
from qblox_backend.calibration import calibrate_readout

def quantum_state_teleportation():
    """Teleport |-> from qubit 0 to qubit 2; the final H makes outcome 1 ideal."""
    circuit = Circuit(3)
    circuit.add(gates.X(0))
    circuit.add(gates.H(0))
    circuit.add(gates.H(2))
    circuit.add(gates.H(1))
    circuit.add(gates.CZ(1, 2))
    circuit.add(gates.CZ(0, 1))
    circuit.add(gates.H(1))
    circuit.add(gates.H(0))
    feedback_x = circuit.add(gates.M(1, collapse=True, register_name="feedback_x"))
    feedback_z = circuit.add(gates.M(0, collapse=True, register_name="feedback_z"))
    circuit.add(gates.IfElse(feedback_x.is_one(), then_do=gates.X(2)))
    circuit.add(gates.IfElse(feedback_z.is_one(), then_do=gates.Z(2)))
    circuit.add(gates.H(2))
    circuit.add(gates.M(2, register_name="result"))
    return circuit


def main():
    qibo.set_backend(
        "qblox-backend",
        configuration_path=Path(__file__).resolve().parents[1]
        / "configs" / "qibolab",
        physical_qubits=("q3", "q4", "q9"),
        target="emulator",  # Use "cluster" to execute on the real instruments.
    )
    circuit = quantum_state_teleportation()
    backend = qibo.get_backend()
    if backend.target == "cluster":
        calibrate_readout(backend)
    result = circuit(nshots=1000)
    print("\nFinal counts:", result.frequencies())
    print("\nAll measurement registers:", result.register_frequencies())
    print("\nJoint counts:", result.joint_frequencies())


if __name__ == "__main__":
    main()
