"""Conditional circuits retained as offline regression fixtures."""

from typing import NamedTuple, Callable
from qibo import Circuit, gates

def fast_reset():
    """Two-round fast reset: prepare |+>, measure, conditional X, twice."""
    circuit = Circuit(1)
    circuit.add(gates.H(0))
    before_reset = circuit.add(gates.M(0, collapse=True, register_name="before_reset"))
    circuit.add(gates.IfElse(before_reset.is_one(), then_do=gates.X(0)))
    before_reset2 = circuit.add(gates.M(0, collapse=True, register_name="before_reset2"))
    circuit.add(gates.IfElse(before_reset2.is_one(), then_do=gates.X(0)))
    circuit.add(gates.M(0, register_name="after_reset"))
    return circuit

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

class Case(NamedTuple):
    builder: Callable
    physical_qubits: tuple[str, ...]
    registers: tuple[str, ...]

CASES = {
    "fast_reset": Case(fast_reset, ("q2",), ("before_reset", "before_reset2", "after_reset")),
    "t_gate_teleportation": Case(t_gate_teleportation, ("q1", "q2", "q5"), ("feedback", "teleported", "local")),
    "quantum_state_teleportation": Case(quantum_state_teleportation, ("q1", "q2", "q5"), ("feedback_x", "feedback_z", "result")),
    "repetition_code": Case(repetition_code, ("q1", "q2", "q5", "q6", "q7"), ("syndrome", "result")),
}
