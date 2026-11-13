"""Run repetition_code with Carlo's Garnet configuration.

The physical_qubits tuple is supplied by the user. Check that every required pair
has a real CZ calibration. Until then, both targets reject the missing gate.
Change only target to switch execution mode; configuration and placement stay fixed.
"""

from pathlib import Path
import qibo
from qibo import Circuit, gates

def repetition_code():
    """Parity measurement of a 3-qubit repetition code and Switch correction."""
    data0, anc0, data1, anc1, data2 = range(5)
    circuit = Circuit(5)
    circuit.add(gates.H(data0))
    circuit.add(gates.H(data1))
    circuit.add(gates.H(data2))
    circuit.add(gates.H(anc0))
    circuit.add(gates.H(anc1))
    circuit.add(gates.CZ(anc0, data1))
    circuit.add(gates.CZ(anc1, data2))
    circuit.add(gates.CZ(anc0, data0))
    circuit.add(gates.CZ(anc1, data1))
    circuit.add(gates.H(anc0))
    circuit.add(gates.H(anc1))
    syndrome = circuit.add(gates.M(anc0, anc1, collapse=True, register_name="syndrome"))
    circuit.add(
        gates.Switch(syndrome)
        .case("10", gates.X(data0))
        .case("11", gates.X(data1))
        .case("01", gates.X(data2))
        .default([])
    )
    circuit.add(gates.M(data0, data1, data2, register_name="result"))
    return circuit


def main():
    qibo.set_backend(
        "qblox-backend",
        configuration_path=Path(__file__).resolve().parents[1]
        / "tmp_config_sources" / "carlo_config_files",
        physical_qubits=("q1", "q2", "q5", "q6", "q7"),  # User-supplied placement; verify calibrated pairs.
        target="emulator",  # Use "cluster" to execute on the real instruments.
    )
    circuit = repetition_code()
    result = circuit(nshots=1000)
    print("\nFinal counts:", result.frequencies())
    print("\nAll measurement registers:", result.register_frequencies())
    print("\nJoint counts:", result.joint_frequencies())


if __name__ == "__main__":
    main()
