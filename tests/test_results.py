"""Shot order, temporal measurements and bit order through the Qibo result API.

The emulator target replays the compiled schedule with the trigger-network feedback
rules; the four demonstrations are compared with qibo's own NumPy simulation.
"""

from collections import Counter
from pathlib import Path
import tempfile
import unittest

import numpy as np
import qibo
import pytest
from qibo import Circuit, gates
from qibo.result import MeasurementOutcomes

from fixtures import PLATFORM, RestoreGlobal, backend, total_variation
from circuits import CASES
from qblox_backend.results import QbloxResult

SHOTS = 600


def reference(build):
    qibo.set_backend("numpy")
    circuit = build()
    circuit(nshots=SHOTS)
    return {g.register_name: Counter(dict(g.result.frequencies(binary=True)))
            for g in circuit.queue if isinstance(g, gates.M)}


@pytest.mark.parametrize("name", CASES)
def test_available_demonstrations_match_qibo(name):
    case = CASES[name]
    instance = backend(case.physical_qubits, target="emulator", seed=5)
    try:
        instance.prepare_circuit(case.builder(), nshots=SHOTS, preflight=False)
    except ValueError as error:
        if "No CZ calibrated" in str(error):
            pytest.skip(f"Pending real calibration: {error}")
        raise
    previous = qibo.backends._Global._backend, qibo.backends._Global._transpiler
    try:
        expected = reference(case.builder)
        circuit = case.builder()
        result = instance.execute_circuit(circuit, nshots=SHOTS)
        registers = result.register_frequencies()
        assert result.register_names == tuple(expected)
        for register, counts in expected.items():
            assert total_variation(registers[register], counts) < 0.1
        for gate in circuit.queue:
            if isinstance(gate, gates.M):
                assert Counter(dict(gate.result.frequencies(binary=True))) == registers[gate.register_name]
        joint = result.joint_frequencies(case.registers)
        for position, register in enumerate(case.registers):
            marginal = Counter()
            for key, count in joint.items():
                marginal[key.split()[position]] += count
            assert marginal == registers[register]
        if name == "fast_reset":
            assert registers["after_reset"] == {"0": SHOTS}
        elif name == "quantum_state_teleportation":
            assert registers["result"] == {"1": SHOTS}
        elif name == "repetition_code":
            assert registers["result"].get("000", 0) + registers["result"].get("111", 0) == SHOTS
        else:
            for register in ("teleported", "local"):
                assert abs(registers[register].get("1", 0)/SHOTS - 0.14644660940672624) < 0.08
    finally:
        qibo.backends._Global._backend, qibo.backends._Global._transpiler = previous


class ResultInterfaceTests(RestoreGlobal, unittest.TestCase):
    def test_reset_history_on_the_same_qubit(self):
        instance = backend(("q2",), seed=1)
        circuit = CASES["fast_reset"].builder()
        result = instance.execute_circuit(circuit, nshots=200)
        history = result.register_samples()
        self.assertEqual(set(np.unique(history["before_reset2"])), {0})
        self.assertEqual(result.mid_circuit_registers, ("before_reset", "before_reset2"))
        self.assertEqual(result.register_qubits["after_reset"], (0,))
        self.assertIsInstance(result, MeasurementOutcomes)
        self.assertEqual(result.frequencies(), Counter({"0": 200}))

    def test_final_qibo_interface_and_bit_order(self):
        instance = backend(("q2", "q1", "q5"), seed=2)
        circuit = Circuit(3)
        circuit.add(gates.X(2))
        circuit.add(gates.M(2, 0, 1, register_name="result"))  # non-sorted qubits
        result = instance.execute_circuit(circuit, nshots=20)
        self.assertEqual(result.frequencies(), Counter({"100": 20}))
        self.assertEqual(result.register_frequencies()["result"], Counter({"100": 20}))
        self.assertEqual(result.register_frequencies(binary=False)["result"], Counter({4: 20}))
        np.testing.assert_allclose(result.probabilities(), np.eye(8)[4])
        np.testing.assert_allclose(result.probabilities((2,)), [0.0, 1.0])
        with self.assertRaises(ValueError):
            result.probabilities((2, 2))
        with self.assertRaises(ValueError):
            result.joint_frequencies(("absent",))

    def test_repeated_execution_does_not_mutate_older_results(self):
        instance = backend(("q2",), seed=4)
        circuit = Circuit(1)
        circuit.add(gates.H(0))
        handle = circuit.add(gates.M(0, register_name="result"))
        first = instance.execute_circuit(circuit, nshots=100)
        before = first.register_samples()["result"].copy()
        instance.execute_circuit(circuit, nshots=100)
        np.testing.assert_array_equal(first.register_samples()["result"], before)
        self.assertEqual(sum(handle.frequencies().values()), 100)  # the latest run

    def test_dump_and_load(self):
        instance = backend(("q2",), seed=6)
        result = instance.execute_circuit(CASES["fast_reset"].builder(), nshots=50)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.npy"
            result.dump(str(path))
            loaded = QbloxResult.load(str(path))
        self.assertEqual(loaded.register_frequencies(), result.register_frequencies())
        self.assertEqual(loaded.frequencies(), result.frequencies())
        self.assertEqual(loaded.joint_frequencies(), result.joint_frequencies())
        self.assertEqual(loaded.target, "emulator")
        np.testing.assert_array_equal(loaded.events, result.events)
        self.assertIsNone(loaded.prepared)


if __name__ == "__main__":
    unittest.main()
