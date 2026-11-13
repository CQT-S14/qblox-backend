"""Offline preparation: export, registers, scheduling, Q1ASM and dummy preflight."""

import dataclasses
import unittest
from unittest.mock import patch

from qibo import Circuit, gates

from fixtures import RestoreGlobal, backend
from circuits import CASES
from qblox_backend.pipeline import PreparedCircuit, _preflight


def feedback_circuit():
    circuit = Circuit(2)
    circuit.add(gates.H(0))
    feedback = circuit.add(gates.M(0, collapse=True, register_name="feedback"))
    circuit.add(gates.IfElse(feedback.is_one(), then_do=gates.X(1)))
    circuit.add(gates.M(1, register_name="result"))
    return circuit


class PipelineTests(RestoreGlobal, unittest.TestCase):
    def test_stages_without_execution(self):
        instance = backend(("q2", "q1"))
        with patch("qblox_instruments.Cluster", side_effect=AssertionError("connected")), \
             patch("qblox_backend.pipeline._preflight", return_value=None) as preflight:
            prepared = instance.prepare_circuit(feedback_circuit(), nshots=7)
        preflight.assert_called_once()
        self.assertIsNone(instance._runner._cluster)
        self.assertIsInstance(prepared, PreparedCircuit)
        self.assertIn("if (feedback[0])", prepared.qasm3)
        self.assertEqual(prepared.registers, (("feedback", 1), ("result", 1)))
        self.assertEqual(prepared.physical_qubits, ("q2", "q1"))
        self.assertEqual(prepared.nshots, 7)
        self.assertEqual(len(prepared.schedule.blocks), 1)
        programs = {seq.resource: seq.program for seq in prepared.compiled.sequencers}
        self.assertIn("set_cond 1, 1, 0, 4", programs[("drive", "q1", 0)])
        self.assertIn("move 7, R0", programs[("readout", "q2", 0)])

    def test_measurement_bindings(self):
        circuit = Circuit(3)
        circuit.add(gates.X(2))
        syndrome = circuit.add(gates.M(2, 0, collapse=True, register_name="result"))
        circuit.add(gates.IfElse(syndrome.equals("10"), then_do=gates.X(1)))
        circuit.add(gates.M(1, 0, register_name="result_final"))
        prepared = backend(("q2", "q1", "q5")).prepare_circuit(circuit, preflight=False)
        mid, final = prepared.measurements
        # mid-circuit bits follow the qubit order, final ones the target order
        self.assertEqual((mid.qubits, mid.mid_circuit), ((0, 2), True))
        self.assertEqual((final.qubits, final.mid_circuit), ((1, 0), False))
        self.assertEqual(final.register, "result_final")

    def test_exporter_renamed_registers(self):
        """A mid-circuit register sharing a final register's name is renamed on export."""
        circuit = Circuit(1)
        circuit.add(gates.X(0))
        circuit.add(gates.M(0, collapse=True, register_name="read"))
        circuit.add(gates.M(0, register_name="read"))
        prepared = backend().prepare_circuit(circuit, preflight=False)
        self.assertEqual([b.register for b in prepared.measurements], ["read_1", "read"])
        self.assertEqual(prepared.registers, (("read_1", 1), ("read", 1)))

    def test_invalid_inputs(self):
        instance = backend(("q2", "q1"))
        with self.assertRaises(TypeError):
            instance.prepare_circuit("OPENQASM 3.0;")
        with self.assertRaises(TypeError):
            instance.prepare_circuit(feedback_circuit(), preflight="yes")
        with self.assertRaisesRegex(ValueError, "logical qubits"):
            backend(("q2",)).prepare_circuit(feedback_circuit(), preflight=False)
        unmeasured = Circuit(2)
        unmeasured.add(gates.H(0))
        with self.assertRaisesRegex(ValueError, "measured circuit"):
            instance.prepare_circuit(unmeasured, preflight=False)
        only_feedback = Circuit(2)
        f = only_feedback.add(gates.M(0, collapse=True, register_name="f"))
        only_feedback.add(gates.IfElse(f.is_one(), then_do=gates.X(1)))
        with self.assertRaisesRegex(ValueError, "final"):
            instance.prepare_circuit(only_feedback, preflight=False)
        repeated = Circuit(2)
        repeated.add(gates.M(0, register_name="a"))
        repeated.add(gates.M(0, register_name="b"))
        with self.assertRaisesRegex(ValueError, "Repeated final"):
            instance.prepare_circuit(repeated, preflight=False)
        noisy = Circuit(2)
        noisy.add(gates.M(0, 1, p0=0.1))
        with self.assertRaisesRegex(ValueError, "bit-flip"):
            instance.prepare_circuit(noisy, preflight=False)

    def test_preflight_of_the_demos_on_a_dummy_cluster(self):
        for name, demo in CASES.items():
            with self.subTest(demo=name):
                try:
                    prepared = backend(demo.physical_qubits).prepare_circuit(demo.builder(), nshots=20)
                except ValueError as error:
                    if "No CZ calibrated" not in str(error):
                        raise
                    # Confirm rejection instead of substituting a synthetic gate.
                    with self.assertRaisesRegex(ValueError, "No CZ calibrated"):
                        backend(demo.physical_qubits, target="cluster").prepare_circuit(demo.builder(), nshots=20)
                    continue
                checked = prepared.preflight
                self.assertEqual(set(checked.statuses), {s.resource for s in prepared.compiled.sequencers})
                self.assertEqual(len(checked.branch_lines),
                                 sum(len(b.guards) for b in prepared.schedule.blocks))
                self.assertEqual(checked.acquisitions,
                                 tuple(sorted(f"e{e.id}" for e in prepared.schedule.events)))

    def test_preflight_detects_missing_branches(self):
        instance = backend(("q2", "q1"))
        prepared = instance.prepare_circuit(feedback_circuit(), preflight=False)
        compiled = prepared.compiled
        broken = dataclasses.replace(
            compiled,
            sequencers=[
                dataclasses.replace(seq, program=seq.program.replace("# if", "# xx"))
                for seq in compiled.sequencers
            ],
        )
        with self.assertRaisesRegex(RuntimeError, "conditional blocks"):
            _preflight(instance.configuration, broken)


if __name__ == "__main__":
    unittest.main()
