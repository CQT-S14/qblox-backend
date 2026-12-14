"""T teleportation on Paul's candidate q3-q4 pair, with q9 as local reference."""

from pathlib import Path
import qibo
from qibo import Circuit, gates
from qblox_backend.calibration import calibrate_readout

def t_gate_teleportation():
    """T-gate teleportation with a conditional S, and a direct-T reference."""
    circuit = Circuit(3)
    circuit.add(gates.H(0))
    circuit.add(gates.H(1))
    circuit.add(gates.T(1))
    circuit.add(gates.CNOT(0, 1))
    feedback = circuit.add(gates.M(1, collapse=True, register_name="feedback"))
    circuit.add(gates.IfElse(feedback.is_one(), then_do=gates.S(0)))
    circuit.add(gates.H(0))
    circuit.add(gates.M(0, register_name="teleported"))
    circuit.add(gates.H(2))
    circuit.add(gates.T(2))
    circuit.add(gates.H(2))
    circuit.add(gates.M(2, register_name="local"))
    return circuit


def main():
    qibo.set_backend(
        "qblox-backend",
        configuration_path=Path(__file__).resolve().parents[1]
        / "configs" / "qibolab",
        physical_qubits=("q3", "q4", "q9"),
        target="emulator",  # Use "cluster" to execute on the real instruments.
    )
    circuit = t_gate_teleportation()
    backend = qibo.get_backend()
    if backend.target == "cluster":
        calibrate_readout(backend)
    result = circuit(nshots=10000)
    print("\nFinal counts:", result.frequencies())
    print("\nAll measurement registers:", result.register_frequencies())
    print("\nJoint counts:", result.joint_frequencies())


if __name__ == "__main__":
    main()
