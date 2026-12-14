"""Repetition circuit retained for when Paul validates a five-qubit CZ chain."""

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
    raise RuntimeError("Paul has not identified a validated four-CZ five-qubit chain")


if __name__ == "__main__":
    main()
