"""Qibo final outcomes plus complete, shot-aligned measurement histories."""

from collections import Counter

import numpy as np
from qibo import gates
from qibo.backends import NumpyBackend
from qibo.result import MeasurementOutcomes


class QbloxResult(MeasurementOutcomes):
    """Standard Qibo final measurements, with all register histories retained.

    samples()/frequencies() follow Qibo's final-measurement semantics.
    register_samples()/register_frequencies() include feedback and final reads.
    joint_frequencies() preserves correlations between any selected registers.
    """

    def __init__(self, measurements, samples, *, backend, history, register_qubits,
                 mid_circuit_registers, physical_qubits, target, files=(), events=None,
                 prepared=None):
        self._history = {name: np.array(data, dtype=np.int64, copy=True)
                         for name, data in history.items()}
        self.register_names = tuple(self._history)
        self.register_qubits = {name: tuple(qubits) for name, qubits in register_qubits.items()}
        self.mid_circuit_registers = tuple(mid_circuit_registers)
        self.physical_qubits = tuple(physical_qubits)
        self.target = target
        """``"emulator"`` or ``"cluster"``: where the outcomes come from."""
        self.files = tuple(str(path) for path in files)
        """Files written for this execution (programs, settings, schedule)."""
        self.events = None if events is None else np.array(events, dtype=np.int64, copy=True)
        """Outcome of every measurement event, ``(shots, events)``, incl. those of ``reset``."""
        self.prepared = prepared
        """The :class:`qblox_backend.pipeline.PreparedCircuit` (not restored by load)."""
        super().__init__(measurements, backend=backend, samples=np.array(samples, copy=True),
                         nshots=len(samples), nqubits=len(physical_qubits))

    def register_samples(self, binary=True):
        """All named registers, Qibo bit order; row i is the same shot everywhere."""
        return {name: data.copy() if binary else self.backend.samples_to_decimal(data, data.shape[1])
                for name, data in self._history.items()}

    def register_frequencies(self, binary=True):
        return {name: Counter("".join(str(int(bit)) for bit in row) if binary
                              else int("".join(str(int(bit)) for bit in row), 2)
                              for row in data)
                for name, data in self._history.items()}

    def joint_frequencies(self, registers=None, binary=True):
        """Joint counts in requested register order; binary keys use spaces."""
        names = self.register_names if registers is None else tuple(registers)
        if not names or len(set(names)) != len(names) or any(n not in self._history for n in names):
            raise ValueError("Choose distinct register names present in register_names")
        result = Counter()
        for shot in range(self.nshots):
            bits = ["".join(str(int(bit)) for bit in self._history[name][shot]) for name in names]
            key = " ".join(bits) if binary else tuple(int(value, 2) for value in bits)
            result[key] += 1
        return result

    def probabilities(self, qubits=None):
        """Empirical final probabilities; unmeasured qubits have no inferred state."""
        measured = self.measurement_gate.qubits
        chosen = tuple(measured) if qubits is None else tuple(qubits)
        if len(set(chosen)) != len(chosen) or not set(chosen) <= set(measured):
            raise ValueError("Hardware probabilities require distinct, finally measured logical qubits")
        columns = [measured.index(qubit) for qubit in chosen]
        samples = self.samples()[:, columns]
        values = self.backend.samples_to_decimal(samples, len(columns))
        return np.bincount(values, minlength=2 ** len(columns)) / self.nshots

    def to_dict(self):
        payload = super().to_dict()
        payload.update(history=self.register_samples(), register_qubits=self.register_qubits,
                       mid_circuit_registers=self.mid_circuit_registers,
                       physical_qubits=self.physical_qubits, target=self.target,
                       files=self.files, events=self.events)
        return payload

    @classmethod
    def from_dict(cls, payload):
        """Restore data without a cluster connection; the prepared circuit is omitted."""
        return cls([gates.M.load(gate) for gate in payload["measurements"]], payload["samples"],
                   backend=NumpyBackend(), history=payload["history"],
                   register_qubits=payload["register_qubits"],
                   mid_circuit_registers=payload["mid_circuit_registers"],
                   physical_qubits=payload["physical_qubits"], target=payload["target"],
                   files=payload["files"], events=payload["events"])


def decode_result(prepared, events, *, backend, target, files=()):
    """Assemble register histories from the per-shot outcome of every measurement event.

    ``events[shot, e]`` is the thresholded outcome of event ``e`` of the schedule. Each
    register bit takes the event that wrote it last (registers are not reused).
    """
    sched = prepared.schedule
    events = np.asarray(events)
    expected = (prepared.nshots, len(sched.events))
    if events.shape != expected:
        raise RuntimeError(f"Received outcomes of shape {events.shape}; expected {expected}")
    if not np.isin(events, (0, 1)).all():
        invalid = int((~np.isin(events, (0, 1))).sum())
        raise RuntimeError(f"{invalid} invalid acquisition bins returned")
    history = {}
    for name, size in prepared.registers:
        columns = [events[:, sched.final_bits[(name, i)]] for i in range(size)]
        history[name] = np.stack(columns, axis=1).astype(np.int64)
    final = [binding for binding in prepared.measurements if not binding.mid_circuit]
    final_gates = [gates.M(*binding.qubits, register_name=binding.register) for binding in final]
    final_samples = np.concatenate([history[binding.register] for binding in final], axis=1)
    outcome = QbloxResult(
        final_gates, final_samples, backend=backend, history=history,
        register_qubits={binding.register: binding.qubits for binding in prepared.measurements},
        mid_circuit_registers=tuple(b.register for b in prepared.measurements if b.mid_circuit),
        physical_qubits=prepared.physical_qubits, target=target, files=files, events=events,
        prepared=prepared,
    )
    # Update measurement handles only after all validation succeeds. The returned
    # result owns independent final gates/history, so future executions do not
    # overwrite earlier results.
    for binding in prepared.measurements:
        binding.gate.result.reset()
        binding.gate.result.register_samples(history[binding.register].copy())
    return outcome
