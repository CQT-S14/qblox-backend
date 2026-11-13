"""Run quantum_state_teleportation with Carlo's Garnet configuration.

The physical_qubits tuple is supplied by the user. Check that every required pair
has a real CZ calibration. Until then, both targets reject the missing gate.
Change only target to switch execution mode; configuration and placement stay fixed.
"""

from pathlib import Path
import qibo
from qibo import Circuit, gates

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
        / "tmp_config_sources" / "carlo_config_files",
        physical_qubits=("q1", "q2", "q5"),  # User-supplied placement; verify calibrated pairs.
        target="emulator",  # Use "cluster" to execute on the real instruments.
    )
    circuit = quantum_state_teleportation()
    result = circuit(nshots=1000)
    print("\nFinal counts:", result.frequencies())
    print("\nAll measurement registers:", result.register_frequencies())
    print("\nJoint counts:", result.joint_frequencies())


if __name__ == "__main__":
    main()
