"""Ordinary ``circuit(...)`` dispatch reaches the QRC pipeline; inputs are validated."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import qibo
from qibo import Circuit, gates

from fixtures import PLATFORM, RestoreGlobal, backend
from qblox_backend.hardware import Results


class ExecutionEntryTests(RestoreGlobal, unittest.TestCase):
    def setUp(self):
        super().setUp()
        qibo.set_backend("qblox-backend", configuration_path=PLATFORM,
                         physical_qubits=("q1", "q2"), seed=3)
        self.backend = qibo.get_backend()
        # Ensures even an explicitly supplied global transpiler is bypassed.
        qibo.set_transpiler(Mock(side_effect=AssertionError("Global transpiler was called")))

    def circuit(self, switch=False):
        circuit = Circuit(2)
        circuit.add(gates.H(0))
        feedback = circuit.add(gates.M(0, collapse=True, register_name="feedback"))
        operation = (gates.Switch(feedback).case(1, gates.X(1)).default([]) if switch
                     else gates.IfElse(feedback.is_one(), then_do=gates.X(1)))
        circuit.add(operation)
        circuit.add(gates.M(1, register_name="result"))
        return circuit

    def test_normal_call_for_both_operators(self):
        for switch in (False, True):
            with self.subTest(switch=switch):
                circuit = self.circuit(switch)
                result = circuit(nshots=50)
                joint = result.joint_frequencies(("feedback", "result"))
                self.assertEqual(set(joint), {"0 0", "1 1"})
                self.assertIs(circuit._final_state, result)
                self.assertEqual(result.target, "emulator")

    def test_invalid_execution_inputs(self):
        circuit = self.circuit()
        for nshots in (0, -1, True, 1.5):
            with self.subTest(nshots=nshots), self.assertRaises(ValueError):
                circuit(nshots=nshots)
        with self.assertRaises(ValueError):
            self.backend.execute_circuit(circuit, initial_state=np.ones(4), nshots=10)
        circuit.compiled = object()
        with self.assertRaisesRegex(ValueError, "uncompiled"):
            self.backend.execute_circuit(circuit, nshots=10)
        with self.assertRaises(NotImplementedError):
            self.backend.execute_circuits([self.circuit()])
        with self.assertRaises(NotImplementedError):
            self.backend.execute_circuit_repeated(self.circuit())

    def test_output_dir_receives_the_cluster_files(self):
        with tempfile.TemporaryDirectory() as folder:
            instance = backend(("q1", "q2"), output_dir=folder)
            result = instance.execute_circuit(self.circuit(), nshots=10)
            names = {Path(p).name for p in result.files}
            self.assertTrue({"settings.json", "schedule.txt", "program.qasm"} <= names)
            self.assertEqual(sum(n.endswith(".q1asm") for n in names),
                             len(result.prepared.compiled.sequencers))

    def test_cluster_target_delegates_to_the_runner(self):
        instance = backend(("q1", "q2"), target="cluster")
        # Runner dispatch is tested here; SSRO fitting is covered separately.
        instance.mark_readout_verified("q1")
        instance.mark_readout_verified("q2")

        def fake_execute(compiled):
            events = np.zeros((compiled.nshots, len(compiled.schedule.events)), dtype=int)
            events[::2] = 1  # every other shot measures 1 everywhere
            return Results({}, events)

        with patch.object(instance._runner, "execute", side_effect=fake_execute) as execute:
            result = instance.execute_circuit(self.circuit(), nshots=6)
        execute.assert_called_once()
        self.assertEqual(result.target, "cluster")
        self.assertEqual(result.joint_frequencies(), {"1 1": 3, "0 0": 3})

        def invalid(compiled):
            return Results({}, -np.ones((compiled.nshots, len(compiled.schedule.events)), int))

        with patch.object(instance._runner, "execute", side_effect=invalid), \
             self.assertRaisesRegex(RuntimeError, "invalid acquisition bins"):
            instance.execute_circuit(self.circuit(), nshots=6)


if __name__ == "__main__":
    unittest.main()
