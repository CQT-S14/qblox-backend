"""Timing and feedback resolution: from the IR to a time-resolved schedule of hardware
operations.

Model
-----
Every qubit has a drive sequencer (QRC), a readout sequencer (QRC) and optionally a
flux sequencer (QCM). All sequencers start together (``wait_sync``) and their real-time
pipelines advance deterministically, so the compiler assigns an absolute time to every
operation.

- Single-qubit gates are merged per qubit and decomposed as ``Rxy(theta, phi) Rz(g)``.
  ``Rz`` rotations are *virtual*: the frame of a qubit is the phase accumulated by the
  NCO of its drive sequencer, shifted at run time with ``set_ph_delta``
  (:class:`PhaseShift`). ``Rz(g)`` shifts it by ``-g``.
- Inside conditional branches ``Rz`` is virtual as well: a phase shift applied by an
  instruction skipped by ``set_cond`` never happens, so the frame follows the
  measurement outcome of every shot. Since the shift takes effect with the next
  ``play`` or ``upd_param``, 4 ns are reserved where none follows in the same branch.
- All the drive sequencers (*lanes*) of a qubit must keep the same frame: every shift is
  repeated on each of them (cf. :meth:`Scheduler._mirror_phase`).
- A conditional statement (an ``if``/``else`` tree) is flattened into a sequence of
  *guarded blocks*, one per branch path, executed one after the other on the hardware.
  Following the Qblox scheme, a block of duration ``D`` guarded by a condition lasts
  ``D + 4`` ns whatever its outcome (cf. :mod:`qblox_compiler.q1`).
- Measurement results reach other sequencers through the trigger network. The readout
  sequencer of every qubit whose results are used in conditions sends its thresholded
  result to a dedicated trigger address. Receiving sequencers latch the triggers in
  counters and evaluate conditions with ``set_cond <mask> <operator>``, over the
  thresholds vector ``(count >= 1) XOR invert[address]``; the inversions are static
  sequencer parameters, solved here per receiving sequencer.
- A counter accumulates *every* trigger of its address, and ``latch_rst`` clears all
  the counters of a sequencer. A readout sequencer (an *emitter*) can therefore hold a
  single live result: a qubit re-measured while an earlier result of it is still to be
  read uses another readout sequencer (a readout *lane*, with its own address), and a
  lane is reused only once its previous results are no longer needed, after clearing
  the counters of the sequencers reading the new result (when all the earlier
  triggers have arrived).
- When flux pulses are used, the programs of QRC sequencers are delayed by
  ``qrc_qcm_output_alignment`` with respect to the QCM ones (cf. :mod:`.q1`). Times here
  are relative to the start of the shot of each sequencer, so a trigger reaches flux
  sequencers later by the same amount.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from itertools import product

import numpy as np

from . import gates, ir
from .configuration import GRID, PlatformConfig

EPS = 1e-9
MAX_ADDRESSES = 15
MAX_ACQUISITIONS = 32

Role = tuple[str, str]
"""A sequencer role: ``("drive" | "readout" | "flux", qubit name)``."""
Resource = tuple[str, str, int]
"""A sequencer: role and *lane*.

Unconditional operations always use lane 0. Conditional blocks may use further lanes:
extra sequencers on the same output and frequency, used when a condition needs trigger
inversions (static per sequencer) conflicting with the ones of the previous lanes.
"""
MAX_LANES = 4


class CompilationError(ValueError):
    pass


class Operator(Enum):
    """``set_cond`` operators."""

    OR = 0
    NOR = 1
    AND = 2
    NAND = 3
    XOR = 4
    XNOR = 5

    def evaluate(self, values: list[bool]) -> bool:
        return {
            Operator.OR: any(values),
            Operator.NOR: not any(values),
            Operator.AND: all(values),
            Operator.NAND: not all(values),
            Operator.XOR: sum(values) % 2 == 1,
            Operator.XNOR: sum(values) % 2 == 0,
        }[self]

    @property
    def inverse(self) -> Operator:
        return Operator(self.value ^ 1)


# --- schedule elements --------------------------------------------------------------


@dataclass(frozen=True)
class DrivePulse:
    theta: float
    """Rotation angle, in ``(0, pi]``."""
    phi: float
    """Phase of the rotation axis, relative to the accumulated phase of the NCO."""


@dataclass(frozen=True)
class PhaseShift:
    """Virtual Z: shift of the NCO phase (rad) of a drive sequencer, for the rest of the
    shot. It has no duration, and it is ``Rz(-delta)`` on the qubit."""

    delta: float


@dataclass(frozen=True)
class FluxPulse:
    amplitude: float
    pair: tuple[str, str]
    leading_idle: int
    pulse_duration: int
    apply_gate: bool


@dataclass(frozen=True)
class Readout:
    event: int


@dataclass(frozen=True)
class LatchReset:
    pass


@dataclass(frozen=True)
class TimedOp:
    start: int
    duration: int
    resource: Resource
    op: DrivePulse | PhaseShift | FluxPulse | Readout | LatchReset

    @property
    def end(self) -> int:
        return self.start + self.duration


@dataclass(frozen=True)
class Guard:
    mask: int
    operator: Operator


@dataclass
class Block:
    """Operations executed only if ``condition`` holds.

    The block occupies ``[start, start + duration + GRID)`` on every sequencer of the
    conditional statement, whatever the outcome.
    """

    start: int
    duration: int
    condition: ir.Expr
    """Condition over measurement events (pseudo-bits ``("#", event)``)."""
    ops: list[TimedOp]
    guards: dict[Resource, Guard]

    @property
    def end(self) -> int:
        return self.start + self.duration + GRID


@dataclass
class Event:
    """A measurement."""

    id: int
    qubit: str
    bit: ir.BitId
    start: int
    acq_start: int
    acq_end: int
    ready: int
    """Time from which its result can be used in conditions."""
    index: int
    """Acquisition index on the readout sequencer."""
    emitter: Resource
    """Readout sequencer (``("readout", qubit, lane)``) performing the measurement."""


@dataclass
class Schedule:
    qubits: list[str]
    """Physical qubit of every logical qubit."""
    registers: dict[str, int]
    ops: list[TimedOp]
    blocks: list[Block]
    events: list[Event]
    duration: int
    final_bits: dict[ir.BitId, int | None]
    """Event setting the final value of every bit (``None``: never measured, 0)."""
    addresses: dict[Resource, int]
    """Trigger address of every readout sequencer whose results are used for feedback."""
    inversions: dict[Resource, dict[int, bool]]
    """Static ``trigger<address>_threshold_invert`` of every receiving sequencer."""
    receivers: set[Resource] = field(default_factory=set)
    """Sequencers that listen to the trigger network."""

    @property
    def public_registers(self) -> dict[str, int]:
        """Registers of the source program (without the ones added for ``reset``)."""
        return {r: n for r, n in self.registers.items() if not r.startswith("__")}

    def resources(self) -> set[Resource]:
        """All the sequencers used."""
        res = {op.resource for op in self.ops}
        res |= {op.resource for b in self.blocks for op in b.ops}
        res |= {e.emitter for e in self.events}
        return res | self.receivers


def event_bit(event: int) -> ir.BitId:
    return ("#", event)


# --- preprocessing ------------------------------------------------------------------


def _lower(stmts: list[ir.Statement], resets: list[int]) -> list[ir.Statement]:
    """Expand multi-qubit gates and resets (measure + conditional X)."""
    out: list[ir.Statement] = []
    for s in stmts:
        if isinstance(s, ir.Gate):
            out.extend(gates.expand(s))
        elif isinstance(s, ir.Reset):
            bit = (f"__reset{len(resets)}", 0)
            resets.append(s.qubit)
            out.append(ir.Measure(s.qubit, bit))
            out.append(ir.If(ir.Bit(bit), [ir.Gate("x", (s.qubit,))], []))
        elif isinstance(s, ir.If):
            out.append(
                ir.If(s.condition, _lower(s.then, resets), _lower(s.else_, resets))
            )
        else:
            out.append(s)
    return out


def _flatten(stmts, path: ir.Expr) -> list[tuple[ir.Expr, list[ir.Statement]]]:
    """Flatten nested conditionals into ``(path condition, operations)`` blocks."""
    blocks: list[tuple[ir.Expr, list[ir.Statement]]] = []
    run: list[ir.Statement] = []
    for s in stmts:
        if isinstance(s, ir.If):
            if run:
                blocks.append((path, run))
                run = []
            blocks += _flatten(s.then, _and(path, s.condition))
            blocks += _flatten(s.else_, _and(path, ir.Not(s.condition)))
        elif isinstance(s, (ir.Measure, ir.Reset)):
            raise CompilationError(
                "Measurements inside conditional branches are not supported."
            )
        elif isinstance(s, ir.Barrier):
            continue  # branch bodies are executed sequentially anyway
        else:
            run.append(s)
    if run:
        blocks.append((path, run))
    return blocks


def _and(a: ir.Expr, b: ir.Expr) -> ir.Expr:
    if isinstance(a, ir.Const) and a.value:
        return b
    return ir.And((a, b))


def _substitute(expr: ir.Expr, mapping: dict[ir.BitId, ir.Expr]) -> ir.Expr:
    if isinstance(expr, ir.Bit):
        return mapping.get(expr.bit, ir.Const(False))
    if isinstance(expr, ir.Const):
        return expr
    if isinstance(expr, ir.Not):
        return ir.Not(_substitute(expr.arg, mapping))
    return type(expr)(tuple(_substitute(a, mapping) for a in expr.args))


def _qubits_in(stmts) -> set[int]:
    return {q for s in stmts if isinstance(s, ir.Gate) for q in s.qubits}


# --- scheduler ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Lanes:
    """Final number of lanes of every role, and trigger inversions of every sequencer."""

    count: dict[Role, int]
    inversions: dict[Resource, dict[int, bool]]


class Scheduler:
    """Schedule a program.

    ``lanes`` is the outcome of a first pass, required to keep the frames of several
    drive lanes aligned (cf. :func:`schedule`). Their number and their inversions only
    depend on the conditions of the program, not on its timing.
    """

    def __init__(
        self,
        platform: PlatformConfig,
        program: ir.Program,
        qubits: list[str],
        lanes: _Lanes | None = None,
    ):
        if len(qubits) < program.nqubits:
            raise CompilationError(
                f"The program uses {program.nqubits} qubits, {len(qubits)} mapped."
            )
        unknown = [q for q in qubits if q not in platform.qubits]
        if unknown:
            raise CompilationError(f"Unknown platform qubits: {unknown}")
        if len(set(qubits[: program.nqubits])) != program.nqubits:
            raise CompilationError(
                f"Logical qubits mapped to repeated platform qubits: {qubits}"
            )
        self.platform = platform
        self.program = program
        self.names = qubits[: program.nqubits]
        self.resets: list[int] = []
        self.body = _lower(program.body, self.resets)
        self.registers = dict(program.registers) | {
            f"__reset{i}": 1 for i in range(len(self.resets))
        }

        self.cursor = defaultdict(int)  # qubit -> time
        self.flux_free = defaultdict(int)  # flux qubit -> time
        self.final = lanes
        # qubit -> last time when a phase shift may still be waiting for an instruction
        self.phase_time: dict[str, int] = {}
        self.pending: dict[str, np.ndarray] = {}
        self.bit_event: dict[ir.BitId, int] = {}
        self.events: list[Event] = []
        self.ops: list[TimedOp] = []
        self.blocks: list[Block] = []
        self.inversions: dict[Resource, dict[int, bool]] = defaultdict(dict)
        self.lanes: dict[Role, int] = defaultdict(lambda: 1)
        self.latch_times: dict[Role, list[int]] = defaultdict(list)
        self.last_trigger = -math.inf
        self.last_read_end = defaultdict(int)  # emitter -> time
        self.acq_count = defaultdict(int)  # emitter -> acquisitions
        self._analyse()

    # --- feedback analysis -----------------------------------------------------------

    def _analyse(self) -> None:
        """Find which measurement events are read, by which sequencers, and assign every
        measurement to a readout sequencer (lane) and every emitter to an address.

        ``self.reads[k]`` lists the ``(event, receiver)`` pairs of the ``k``-th
        conditional statement, in program order: a receiver reads the events of the
        (path) conditions of the blocks it takes part in.
        """
        self.reads: list[list[tuple[int, Role]]] = []
        positions: list[int] = []  # measurements before each conditional statement
        bit_event: dict[ir.BitId, int] = {}
        qubits: list[str] = []  # measured qubit of every event
        for s in self.body:
            if isinstance(s, ir.Measure):
                bit_event[s.bit] = len(qubits)
                qubits.append(self.names[s.qubit])
            elif isinstance(s, ir.If):
                reads = {
                    (bit_event[b], r)
                    for cond, stmts in _flatten([s], ir.Const(True))
                    for b in ir.bits_of(cond)
                    if b in bit_event
                    for r in self._block_roles(stmts)
                }
                self.reads.append(sorted(reads))
                positions.append(len(qubits))
        self.event_lane = self._readout_lanes(qubits, positions)
        read = {e for reads in self.reads for e, _ in reads}
        emitters = sorted({("readout", qubits[e], self.event_lane[e]) for e in read})
        if len(emitters) > MAX_ADDRESSES:
            raise CompilationError(
                f"At most {MAX_ADDRESSES} readout sequencers can send results for "
                f"feedback, {len(emitters)} required."
            )
        self.addresses = {r: i + 1 for i, r in enumerate(emitters)}
        self.receiver_roles = {r for reads in self.reads for _, r in reads}
        self._ifs_done = 0

    def _readout_lanes(self, qubits: list[str], positions: list[int]) -> list[int]:
        """Readout lane of every measurement event.

        The counters of an address accumulate all the triggers of its emitter, so an
        emitter can not take a new measurement while one of its results is still to be
        read (*live*). It can not take one either if clearing the counters of the
        readers of the new result (``latch_rst`` clears all their addresses) would
        lose results they still need. In both cases another lane is used.
        """
        lanes: list[int] = []
        history: dict[tuple[str, int], list[int]] = defaultdict(list)
        for k, q in enumerate(qubits):
            pending = [
                read
                for reads, position in zip(self.reads, positions)
                if position > k
                for read in reads
            ]
            live = {e for e, _ in pending}
            readers = {r for e, r in pending if e == k}
            for lane in range(MAX_LANES):
                previous = history[(q, lane)]
                if any(e in live for e in previous):
                    continue
                # reusing the lane clears the counters of the readers
                if previous and any(r in readers for e, r in pending if e < k):
                    continue
                break
            else:
                raise CompilationError(
                    f"Measurement {k} of qubit {q} needs more than {MAX_LANES} readout "
                    "sequencers: too many of its results are pending at once."
                )
            history[(q, lane)].append(k)
            lanes.append(lane)
        return lanes

    def _cz_corrections(self, cz) -> dict[str, float]:
        """Non-zero phase corrections of ``cz`` on qubits used by the program."""
        return {q: c for q, c in cz.phase_corrections.items() if c and q in self.names}

    def _block_roles(self, stmts) -> set[Role]:
        res: set[Role] = set()
        for s in stmts:
            if s.name == "cz":
                cz = self.platform.cz_for(*(self.names[q] for q in s.qubits))
                res |= {("flux", c.flux_line) for c in cz.components}
                # phase corrections are physical pulses inside branches
                res |= {("drive", q) for q in self._cz_corrections(cz)}
            else:
                res.add(("drive", self.names[s.qubits[0]]))
        return res

    # --- unconditional operations ----------------------------------------------------

    def _drive(self, name: str):
        return self.platform.qubits[name].drive

    def _drive_lanes(self, name: str) -> int:
        return 1 if self.final is None else self.final.count.get(("drive", name), 1)

    def _virtual_z(self, name: str, angle: float) -> None:
        """Apply ``Rz(angle)`` at the current time, on every drive lane of ``name``."""
        delta = gates.wrap(-angle)
        if abs(delta) < EPS:
            return
        start = self.cursor[name]
        for lane in range(self._drive_lanes(name)):
            self.ops.append(TimedOp(start, 0, ("drive", name, lane), PhaseShift(delta)))
        self.phase_time[name] = start

    def _phase_settled(self, name: str) -> int:
        """Time from which no phase shift of ``name`` is waiting for an instruction.

        A shift still waiting when a conditional block starts would be attached to an
        instruction of the block, and lost when it is skipped.
        """
        return self.phase_time[name] + GRID if name in self.phase_time else 0

    def _alignment(self, r: Role) -> int:
        """Extra time taken by triggers to reach ``r``, on its own clock."""
        return self.platform.timing.qrc_qcm_output_alignment if r[0] == "flux" else 0

    def _pulse(self, name: str, theta: float, phi: float, start: int, out: list):
        """Place a drive pulse ``Rxy(theta, phi)`` at ``start``."""
        theta = theta % (2 * math.pi)
        if theta > math.pi:
            theta, phi = 2 * math.pi - theta, phi + math.pi
        # Preserve the calibrated waveform length in DriveConfig. A play starts
        # those exact samples, then its output is zero until the next grid point.
        drive = self._drive(name)
        if math.isclose(theta, math.pi / 2, rel_tol=0, abs_tol=1e-10):
            samples = drive.pi_half_duration
        elif math.isclose(theta, math.pi, rel_tol=0, abs_tol=1e-10):
            samples = drive.duration
        elif theta > EPS:
            raise CompilationError(f"No calibrated RX pulse for angle {theta:g} on {name}")
        else:
            return start
        duration = ((samples + GRID - 1) // GRID) * GRID
        if theta > EPS:
            out.append(
                TimedOp(
                    start,
                    duration,
                    ("drive", name, 0),
                    DrivePulse(theta, gates.wrap(phi)),
                )
            )
            return start + duration
        return start

    def _flush(self, name: str) -> None:
        """Play the pending single-qubit unitary of ``name``, with virtual Z."""
        m = self.pending.pop(name, None)
        if m is None:
            return
        a, b, c = gates.zyz(m)
        self._virtual_z(name, a + c)
        start = self.cursor[name]
        self.cursor[name] = self._pulse(name, b, a + math.pi / 2, start, self.ops)
        if self.cursor[name] > start:
            # the phase of the pulse itself is undone by the next instruction
            self.phase_time[name] = self.cursor[name]

    def _apply_1q(self, pending: dict, name: str, unitary: np.ndarray) -> None:
        pending[name] = unitary @ pending.get(name, np.eye(2, dtype=complex))

    def _gate(self, g: ir.Gate) -> None:
        names = [self.names[q] for q in g.qubits]
        if g.name != "cz":
            unitary = gates.matrix(g)
            # Preserve a preceding calibrated rotation before a virtual-Z
            # gate. Folding H followed by T into one Euler angle requests an
            # uncalibrated pi/4 drive pulse.
            if abs(unitary[0, 1]) < EPS and abs(unitary[1, 0]) < EPS:
                self._flush(names[0])
            self._apply_1q(self.pending, names[0], unitary)
            return
        a, b = names
        cz = self.platform.cz_for(a, b)
        corrections = self._cz_corrections(cz)
        # spectators with a phase correction pick up a dynamical phase during the
        # pulse: their earlier gates must be played before it, the later ones after
        involved = [a, b, *(q for q in corrections if q not in names)]
        for n in involved:
            self._flush(n)
        start = max(
            [self.flux_free[c.flux_line] for c in cz.components]
            + [self.cursor[n] for n in involved]
        )
        for index, component in enumerate(cz.components):
            self.ops.append(TimedOp(
                start, cz.duration, ("flux", component.flux_line, 0),
                FluxPulse(component.amplitude, (a, b),
                          component.leading_idle, component.pulse_duration,
                          index == 0),
            ))
        end = start + cz.duration
        for component in cz.components:
            self.flux_free[component.flux_line] = end
        for n in involved:
            self.cursor[n] = end
        for q, c in corrections.items():
            # QiboLab VirtualZ(+c) is ``set_ph_delta(+c)``, i.e. Rz(-c).
            self._virtual_z(q, -c)

    def _resource_free(self, r: Role) -> int:
        return self.flux_free[r[1]] if r[0] == "flux" else self.cursor[r[1]]

    def _measure(self, m: ir.Measure) -> None:
        name = self.names[m.qubit]
        self._flush(name)
        ro = self.platform.qubits[name].readout
        timing = self.platform.timing
        event_id = len(self.events)
        emitter: Resource = ("readout", name, self.event_lane[event_id])
        start = self.cursor[name]
        if emitter in self.addresses:
            # one trigger at a time on the network
            start = max(
                start,
                self.last_trigger
                + timing.trigger_spacing
                - ro.time_of_flight
                - ro.integration_length,
            )
            # previous results of this emitter must not change while they are read
            start = max(start, self.last_read_end[emitter])
            start = self._latch_reset(event_id, emitter, start, ro)
        acq_start = start + ro.time_of_flight
        acq_end = acq_start + ro.integration_length
        if emitter in self.addresses:
            self.last_trigger = acq_end
        occupancy = max(ro.duration, ro.time_of_flight + ro.integration_length)
        index = self.acq_count[emitter]
        if index >= MAX_ACQUISITIONS:
            raise CompilationError(f"Too many measurements on {emitter}.")
        self.acq_count[emitter] += 1
        self.events.append(
            Event(event_id, name, m.bit, start, acq_start, acq_end,
                  acq_end + timing.feedback_latency, index, emitter)
        )  # fmt: skip
        self.ops.append(TimedOp(start, occupancy, emitter, Readout(event_id)))
        self.cursor[name] = start + occupancy + ro.depletion
        self.bit_event[m.bit] = event_id

    def _latch_reset(self, event_id: int, emitter: Resource, start: int, ro) -> int:
        """Clear the trigger counters of the sequencers reading ``event_id``, if needed.

        Counters accumulate all the triggers of an emitter. If it already measured,
        every sequencer reading the new result must reset its counters after the
        earlier triggers arrived and before the new one does. This clears *all* the
        addresses of that sequencer, which the lane assignment
        (:meth:`_readout_lanes`) makes harmless.
        """
        readers = {r for reads in self.reads for e, r in reads if e == event_id}
        previous = [e for e in self.events if e.emitter == emitter]
        if not readers or not previous:
            return start
        arrived = max(e.ready for e in previous)
        latest = start
        for r in sorted(readers):
            still_needed = {
                e for e, rr in self.pending_reads if rr == r and e < event_id
            }
            if still_needed:  # pragma: no cover - prevented by the lane assignment
                raise CompilationError(
                    f"Measuring on {emitter} requires resetting the trigger counters "
                    f"of {r}, which still needs results {sorted(still_needed)}."
                )
            t = max(self._resource_free(r), arrived + self._alignment(r))
            self.latch_times[r].append(t)
            if r[0] == "drive" and self._phase_settled(r[1]) > t:
                self.phase_time[r[1]] = t + GRID  # latch_rst does not apply phases
            for lane in range(self.lanes[r]):
                self.ops.append(TimedOp(t, GRID, (*r, lane), LatchReset()))
            if r[0] == "flux":
                self.flux_free[r[1]] = t + GRID
            else:
                self.cursor[r[1]] = t + GRID
            # the reset must precede the end of the acquisition (trigger emission)
            latest = max(latest, t + GRID - ro.time_of_flight - ro.integration_length)
        return latest

    @property
    def pending_reads(self) -> list[tuple[int, Role]]:
        """Reads of the conditional statements not yet scheduled."""
        return [read for reads in self.reads[self._ifs_done :] for read in reads]

    # --- conditional statements ------------------------------------------------------

    def _conditional(self, stmt: ir.If) -> None:
        raw = _flatten([stmt], ir.Const(True))
        mapping = {b: ir.Bit(event_bit(e)) for b, e in self.bit_event.items()}
        blocks = []
        for cond, stmts in raw:
            cond = _substitute(cond, mapping)
            evs = [e for _, e in ir.bits_of(cond)]
            table = ir.truth_table(cond, [event_bit(e) for e in evs])
            if not any(table.values()):
                continue  # never executed
            blocks.append((cond, evs, table, stmts))
        qubits = {self.names[q] for _, _, _, stmts in blocks for q in _qubits_in(stmts)}
        resources = {r for *_, stmts in blocks for r in self._block_roles(stmts)}
        qubits |= {r[1] for r in resources if r[0] == "drive"}
        flux = {r[1] for r in resources if r[0] == "flux"}
        for q in qubits:
            self._flush(q)
        used_events = sorted({e for _, evs, _, _ in blocks for e in evs})
        ready = max((self.events[e].ready for e in used_events), default=0)
        if used_events:
            ready += max((self._alignment(r) for r in resources), default=0)
        start = max(
            [ready]
            + [max(self.cursor[q], self._phase_settled(q)) for q in qubits]
            + [self.flux_free[f] for f in flux]
        )
        for cond, evs, table, stmts in blocks:
            for sub_cond, guards in self._guards(cond, evs, table, stmts):
                start = self._block(start, sub_cond, guards, stmts)
        for q in qubits:
            self.cursor[q] = start
        for f in flux:
            self.flux_free[f] = start
        for e in used_events:
            emitter = self.events[e].emitter
            self.last_read_end[emitter] = max(self.last_read_end[emitter], start)
        self._ifs_done += 1

    def _guards(self, cond, evs, table, stmts):
        """Split a block condition into ``set_cond`` guards for every receiver.

        Returns ``(condition, guards)`` pairs, to be executed in sequence: a single one
        if every receiver can evaluate the condition with one ``set_cond``, otherwise one
        per minterm (true assignment) of the condition.
        """
        resources = sorted(self._block_roles(stmts))
        if all(table.values()):
            return [(ir.Const(True), {})]
        addresses = [self.addresses[self.events[e].emitter] for e in evs]
        if len(set(addresses)) != len(addresses):  # pragma: no cover - lanes prevent it
            raise CompilationError(
                "A condition can not depend on two results of the same emitter."
            )
        solution = self._solve(resources, addresses, table)
        if solution is not None:
            return [(cond, solution)]
        out = []
        for values, value in table.items():
            if not value:
                continue
            minterm = {a: v for a, v in zip(addresses, values)}
            sub = ir.And(
                tuple(
                    ir.Bit(event_bit(e)) if v else ir.Not(ir.Bit(event_bit(e)))
                    for e, v in zip(evs, values)
                )
            )
            sub_table = {k: k == values for k in table}
            guards = self._solve(resources, addresses, sub_table)
            if guards is None:
                raise CompilationError(
                    f"Condition on {sorted(minterm)} needs more than {MAX_LANES} "
                    "sequencers per qubit."
                )
            out.append((sub, guards))
        return out

    def _solve(self, roles, addresses, table) -> dict[Resource, Guard] | None:
        """Find a lane, an operator and consistent inversions for every receiver.

        Existing lanes are preferred, a new lane is opened if none fits (it then
        replays the counter resets of the previous ones). ``None`` if the condition can
        not be expressed with a single ``set_cond``.
        """
        mask = sum(1 << (a - 1) for a in addresses)
        guards = {}
        updates = {}
        for role in roles:
            for lane in range(min(self.lanes[role] + 1, MAX_LANES)):
                found = _operator(self.inversions[(*role, lane)], addresses, table)
                if found is not None:
                    break
            if found is None:
                return None
            op, inversions = found
            guards[(*role, lane)] = Guard(mask, op)
            updates[(*role, lane)] = inversions
        for (kind, name, lane), inversions in updates.items():
            if lane == self.lanes[(kind, name)]:
                self._open_lane((kind, name))
            self.inversions[(kind, name, lane)].update(inversions)
        return guards

    def _open_lane(self, role: Role) -> None:
        lane = self.lanes[role]
        self.lanes[role] += 1
        for t in self.latch_times[role]:
            self.ops.append(TimedOp(t, GRID, (*role, lane), LatchReset()))

    def _block(self, start: int, cond, guards: dict[Resource, Guard], stmts) -> int:
        """Schedule a branch body, from ``start``."""
        local = defaultdict(lambda: start)
        flux_local = defaultdict(lambda: start)
        pending: dict[str, np.ndarray] = {}
        ops: list[TimedOp] = []
        shifts = defaultdict(float)  # qubit -> total phase shift of the branch
        waiting = defaultdict(float)  # qubit -> shift not applied by an instruction yet

        def flush(name):
            m = pending.pop(name, None)
            if m is None:
                return
            a, b, c = gates.zyz(m)
            delta = gates.wrap(-(a + c))
            if abs(delta) > EPS:
                ops.append(
                    TimedOp(local[name], 0, ("drive", name, 0), PhaseShift(delta))
                )
                shifts[name] += delta
                waiting[name] += delta
            end = self._pulse(name, b, a + math.pi / 2, local[name], ops)
            if end > local[name]:
                waiting[name] = -ops[-1].op.phi
            local[name] = end

        for s in stmts:
            names = [self.names[q] for q in s.qubits]
            if s.name != "cz":
                self._apply_1q(pending, names[0], gates.matrix(s))
                continue
            cz = self.platform.cz_for(*names)
            corrections = self._cz_corrections(cz)
            involved = [*names, *(q for q in corrections if q not in names)]
            for n in involved:
                flush(n)
            t = max([flux_local[c.flux_line] for c in cz.components]
                    + [local[n] for n in involved])
            for index, component in enumerate(cz.components):
                ops.append(TimedOp(
                    t, cz.duration, ("flux", component.flux_line, 0),
                    FluxPulse(component.amplitude, tuple(names),
                              component.leading_idle, component.pulse_duration,
                              index == 0),
                ))
                flux_local[component.flux_line] = t + cz.duration
            for n in involved:
                local[n] = t + cz.duration
            for q, c in corrections.items():
                self._apply_1q(pending, q, gates.rz(-c))
        for name in list(pending):
            flush(name)
        if not ops:
            return start
        for name, delta in waiting.items():
            if abs(gates.wrap(delta)) > EPS:
                local[name] += GRID  # upd_param in the branch, to apply the phase
        end = max([op.end for op in ops] + list(local.values()))
        lanes = {r[:2]: r for r in guards}
        if not guards:
            # unconditional within the conditional statement (condition always true)
            self.ops.extend(ops)
        else:
            # move the operations to the lanes selected by the guards
            ops = [
                TimedOp(op.start, op.duration, lanes[op.resource[:2]], op.op)
                for op in ops
            ]
            self.blocks.append(Block(start, end - start, cond, ops, guards))
            end += GRID
        if self.final is None:
            return end  # first pass: the lanes to keep aligned are not known yet
        for name, delta in shifts.items():
            role = ("drive", name)
            for lane in range(self._drive_lanes(name)):
                if (*role, lane) != lanes.get(role, (*role, 0)):
                    end = max(
                        end,
                        self._mirror_phase(
                            (*role, lane), start, cond if guards else None, delta
                        ),
                    )
        return end

    def _mirror_phase(self, r: Resource, start: int, cond, delta: float) -> int:
        """Repeat on lane ``r`` the phase shift of a block played by another lane.

        Lanes differ because their static inversions are incompatible, so ``cond`` may
        have no ``set_cond`` equivalent here. But shifts add up, and any function of the
        latched bits ``x`` is a sum of products of them (``x XOR y = x + y - 2 x y``):
        each product is an ``AND`` guard, whatever the inversions. Returns the end time.
        """
        delta = gates.wrap(delta)
        if abs(delta) < EPS:
            return start
        if cond is None:
            self.ops.append(TimedOp(start, 0, r, PhaseShift(delta)))
            return start + GRID
        bits = ir.bits_of(cond)
        addresses = [self.addresses[self.events[e].emitter] for _, e in bits]
        table = ir.truth_table(cond, bits)
        static = self.final.inversions.get(r, {})
        inverted = [static.get(a, False) for a in addresses]
        found = _operator(dict(zip(addresses, inverted)), addresses, table)
        if found is not None:
            mask = sum(1 << (a - 1) for a in addresses)
            terms = [(1, cond, Guard(mask, found[0]))]
        else:
            terms = []
            for subset in product((False, True), repeat=len(bits)):
                weight = sum(
                    (-1) ** (sum(subset) - sum(x))
                    * table[tuple(v != i for v, i in zip(x, inverted))]
                    for x in product((False, True), repeat=len(bits))
                    if all(s or not v for s, v in zip(subset, x))
                )
                chosen = [k for k, s in enumerate(subset) if s]
                if not chosen:
                    if abs(gates.wrap(weight * delta)) > EPS:
                        shift = PhaseShift(gates.wrap(weight * delta))
                        self.ops.append(TimedOp(start, 0, r, shift))
                        start += GRID
                    continue
                literals = tuple(
                    ir.Not(ir.Bit(bits[k])) if inverted[k] else ir.Bit(bits[k])
                    for k in chosen
                )
                mask = sum(1 << (addresses[k] - 1) for k in chosen)
                terms.append((weight, ir.And(literals), Guard(mask, Operator.AND)))
        for weight, condition, guard in terms:
            shift = gates.wrap(weight * delta)
            if abs(shift) < EPS:
                continue
            ops = [TimedOp(start, 0, r, PhaseShift(shift))]
            self.blocks.append(Block(start, GRID, condition, ops, {r: guard}))
            start += 2 * GRID
        return start

    # --- driver ----------------------------------------------------------------------

    def run(self) -> Schedule:
        for s in self.body:
            if isinstance(s, ir.Gate):
                self._gate(s)
            elif isinstance(s, ir.Measure):
                self._measure(s)
            elif isinstance(s, ir.Barrier):
                names = [self.names[q] for q in s.qubits]
                for n in names:
                    self._flush(n)
                t = max(self.cursor[n] for n in names)
                for n in names:
                    self.cursor[n] = t
            elif isinstance(s, ir.If):
                self._conditional(s)
        for name in list(self.pending):
            self._flush(name)
        # the frame of a qubit without pulses is not observable
        played = {op.resource[:2] for op in self.ops if isinstance(op.op, DrivePulse)}
        played |= {r[:2] for block in self.blocks for r in block.guards}
        self.ops = [
            op
            for op in self.ops
            if not isinstance(op.op, PhaseShift) or op.resource[:2] in played
        ]
        ends = [0, *self.cursor.values(), *self.flux_free.values()]
        ends += [op.end for op in self.ops] + [b.end for b in self.blocks]
        duration = max(ends)
        final = {
            (reg, i): self.bit_event.get((reg, i))
            for reg, n in self.registers.items()
            for i in range(n)
        }
        return Schedule(
            qubits=self.names,
            registers=self.registers,
            ops=sorted(self.ops, key=lambda o: (o.start, o.resource)),
            blocks=self.blocks,
            events=self.events,
            duration=duration,
            final_bits=final,
            addresses=self.addresses,
            inversions={r: dict(v) for r, v in self.inversions.items() if v},
            receivers={
                (*role, lane)
                for role in self.receiver_roles
                for lane in range(self.lanes[role])
            },
        )


def _operator(
    fixed: dict[int, bool], addresses: list[int], table: dict
) -> tuple[Operator, dict[int, bool]] | None:
    """Find a ``set_cond`` operator computing ``table`` over ``addresses``.

    The thresholds vector is ``bit XOR invert[address]``: inversions already ``fixed``
    are kept, the free ones are chosen (preferring no inversion). Returns the operator
    and the newly fixed inversions, or ``None``.
    """
    free = [a for a in addresses if a not in fixed]
    for values in product((False, True), repeat=len(free)):
        inv = fixed | dict(zip(free, values))
        for op in Operator:
            if all(
                op.evaluate([b != inv[a] for a, b in zip(addresses, assignment)]) == v
                for assignment, v in table.items()
            ):
                return op, dict(zip(free, values))
    return None


def schedule(
    platform: PlatformConfig, program: ir.Program, qubits: list[str] | None = None
) -> Schedule:
    """Compute the schedule of ``program`` on ``platform``.

    ``qubits`` maps logical qubits to platform qubits (default: platform order).
    """
    names = qubits or list(platform.qubits)
    scheduler = Scheduler(platform, program, names)
    result = scheduler.run()
    if all(n == 1 for role, n in scheduler.lanes.items() if role[0] == "drive"):
        return result
    # several lanes drive a qubit: schedule again, keeping their frames aligned
    lanes = _Lanes(dict(scheduler.lanes), dict(scheduler.inversions))
    scheduler = Scheduler(platform, program, names, lanes)
    result = scheduler.run()
    if (dict(scheduler.lanes), dict(scheduler.inversions)) != (
        lanes.count,
        lanes.inversions,
    ):  # pragma: no cover - they do not depend on timing
        raise CompilationError("The drive lanes changed between scheduling passes.")
    return result
