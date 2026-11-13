"""The Qibo / OpenQASM 3 / bundled-compiler pipeline, without hardware execution."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qibo import Circuit, gates
from qibo.models._qasm3 import QASM3Exporter
from qblox_compiler import q1
from qblox_compiler.export import write_files
from qblox_compiler.qasm import parse
from .hardware import HardwareRunner
from qblox_compiler.schedule import schedule

from .hardware.dummy import dummy_cluster


@dataclass(frozen=True)
class QbloxPreflight:
    """Dummy-cluster check of the generated programs, and the branch lines inspected.

    The ``qblox-instruments`` dummy assembles every Q1ASM program, validates every
    parameter and runs the sequencers. It does not model timing, analog behaviour or
    feedback.
    """

    qblox_instruments: str
    statuses: dict[tuple[str, str, int], str]
    branch_lines: tuple[str, ...]
    acquisitions: tuple[str, ...]


@dataclass(frozen=True)
class MeasurementBinding:
    """A distinct measurement event and its actual exported register name."""

    gate: Any
    register: str
    qubits: tuple[int, ...]
    mid_circuit: bool


@dataclass(frozen=True)
class PreparedCircuit:
    """Inspectable stages; this object does not execute or upload anything.

    ``compiled`` holds, for every sequencer, the Q1ASM program, the dictionary given
    to ``Sequencer.sequence`` and the QCoDeS parameters; :meth:`write` saves them.
    """

    qasm3: str
    program: Any
    """The parsed OpenQASM 3 (:class:`qblox_compiler.ir.Program`)."""
    schedule: Any
    """Timed hardware operations and feedback (:class:`qblox_compiler.schedule.Schedule`)."""
    compiled: Any
    """Sequencer programs and settings (:class:`qblox_compiler.q1.CompiledProgram`)."""
    physical_qubits: tuple[str, ...]
    registers: tuple[tuple[str, int], ...]
    nshots: int
    preflight: QbloxPreflight | None
    measurements: tuple[MeasurementBinding, ...]

    def write(self, folder) -> list[Path]:
        """Write the files the cluster would receive, cf. :func:`qblox_compiler.export.write_files`."""
        return write_files(self.compiled, folder, self.qasm3)


def _preflight(configuration, compiled) -> QbloxPreflight:
    import qblox_instruments
    from qblox_instruments import SequencerStatuses

    cluster = dummy_cluster(configuration)
    try:
        HardwareRunner(configuration, cluster).execute(compiled)
        statuses = {}
        for seq in compiled.sequencers:
            status = cluster.get_sequencer_status(seq.slot, seq.index, timeout=1)
            if status.status is not SequencerStatuses.OKAY:
                raise RuntimeError(f"Dummy cluster rejected the program of {seq.resource}: {status}")
            statuses[seq.resource] = str(status.status)
    finally:
        cluster.close()
    sched = compiled.schedule
    lines = tuple(
        line.strip()
        for seq in compiled.sequencers
        for line in seq.program.splitlines()
        if line.strip().startswith("set_cond 1") and "# if" in line
    )
    if len(lines) != sum(len(block.guards) for block in sched.blocks):
        raise RuntimeError("Q1ASM generation did not retain the expected conditional blocks")
    acquisitions = tuple(sorted(name for seq in compiled.sequencers for name in seq.acquisitions))
    if set(acquisitions) != {f"e{event.id}" for event in sched.events}:
        raise RuntimeError("Q1ASM generation changed the expected measurement outputs")
    return QbloxPreflight(
        qblox_instruments=qblox_instruments.__version__,
        statuses=statuses,
        branch_lines=lines,
        acquisitions=acquisitions,
    )


def prepare_circuit(backend, circuit, *, nshots=1000, preflight=True):
    """Export, place, schedule, generate Q1ASM and optionally check it on a dummy cluster.

    Placement is the user-supplied ``physical_qubits``; nothing is routed. The
    measurement structure is checked against the exported registers rather than
    silently accepting a mismatch.
    """
    if not isinstance(circuit, Circuit):
        raise TypeError("prepare_circuit expects a Qibo Circuit")
    if not isinstance(preflight, bool):
        raise TypeError("preflight must be True or False")
    if circuit.accelerators:
        raise ValueError("Distributed circuits are unsupported by this QRC pipeline")
    if circuit.nqubits != len(backend.physical_qubits):
        raise ValueError(
            f"Circuit has {circuit.nqubits} logical qubits, but physical_qubits "
            f"contains {len(backend.physical_qubits)} names"
        )
    allocation = QASM3Exporter(circuit, qiskit_compatible=True, reuse_registers=False)
    bindings = []
    for position, gate in enumerate(circuit.queue):
        if not isinstance(gate, gates.M):
            continue
        if gate.has_bitflip_noise():
            raise ValueError("Simulated measurement bit-flip noise is unsupported on hardware")
        mid_circuit = position in allocation.registers
        bindings.append(MeasurementBinding(
            gate=gate, register=allocation.registers.get(position, gate.register_name),
            qubits=tuple(sorted(gate.target_qubits)) if mid_circuit else tuple(gate.target_qubits),
            mid_circuit=mid_circuit,
        ))
    if not bindings:
        raise ValueError("The QRC measurement pipeline requires a measured circuit")
    final_qubits = [q for binding in bindings if not binding.mid_circuit for q in binding.qubits]
    if not final_qubits:
        raise ValueError("Hardware results require at least one final non-feedback measurement")
    if len(set(final_qubits)) != len(final_qubits):
        raise ValueError(
            "Repeated final measurements are unsupported; use collapsing measurements for earlier reads"
        )

    qasm3 = circuit.to_qasm3(qiskit_compatible=True, reuse_registers=False)
    program = parse(qasm3)
    if program.nqubits != circuit.nqubits:
        raise RuntimeError("OpenQASM 3 parsing changed the expected logical qubit register")
    registers = tuple(program.registers.items())
    if {name for name, _ in registers} != {binding.register for binding in bindings}:
        raise RuntimeError("OpenQASM 3 parsing changed the measurement registers")
    configuration = backend.configuration
    sched = schedule(configuration, program, list(backend.physical_qubits))
    unmeasured = [bit for bit, event in sched.final_bits.items() if event is None]
    if unmeasured:
        raise RuntimeError(f"Register bits are never measured: {unmeasured}")
    compiled = q1.generate(configuration, sched, nshots)
    checked = _preflight(configuration, compiled) if preflight else None
    return PreparedCircuit(
        qasm3=qasm3, program=program, schedule=sched, compiled=compiled,
        physical_qubits=backend.physical_qubits, registers=registers, nshots=nshots,
        preflight=checked, measurements=tuple(bindings),
    )
