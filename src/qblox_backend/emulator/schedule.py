"""State-vector emulation of a :class:`qblox_compiler.schedule.Schedule`, with the hardware feedback semantics.

The emulator plays the schedule as the cluster would:

- drive pulses are rotations ``Rxy(theta, phi)`` whose phase adds to the one accumulated
  by the NCO of their own sequencer, which is all that virtual Z rotations change;
- flux pulses are a CZ with the uncorrected dynamical phases of the calibration
  (``Rz(+correction)`` on each qubit), which the compiler must cancel;
- measurement results are sent as triggers that reach every receiving sequencer
  ``latency`` ns after the end of the integration, where they increment counters
  (cleared by ``latch_rst``). Flux sequencers run ahead of the QRC ones by
  ``qrc_qcm_output_alignment``: on their clock, every trigger arrives that much later;
- conditional blocks are gated per sequencer by ``set_cond``, evaluated on the
  thresholds vector ``(count >= 1) XOR invert``, *at every gated instruction*.

It is used to check the compiler end to end against an ideal simulation of the source
circuit. Besides the outcomes it reports :class:`FeedbackError` if a guard disagrees
with the logical condition, or changes value during a block.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from qblox_compiler import gates
from qblox_compiler.configuration import PlatformConfig
from qblox_compiler.schedule import (
    Block,
    DrivePulse,
    FluxPulse,
    Guard,
    LatchReset,
    PhaseShift,
    Readout,
    Schedule,
    TimedOp,
    event_bit,
)


class FeedbackError(AssertionError):
    pass


@dataclass
class SimulationResult:
    samples: dict[str, np.ndarray]
    """Final value of every classical register: ``(shots, size)`` arrays of bits."""
    events: np.ndarray
    """Outcome of every measurement event, ``(shots, events)``."""

    def frequencies(self, register: str) -> dict[str, int]:
        """Counts of the bit strings of ``register``, bit 0 first (qibo convention)."""
        out: dict[str, int] = defaultdict(int)
        for row in self.samples[register]:
            out["".join(str(int(b)) for b in row)] += 1
        return dict(out)


def _apply(state: np.ndarray, op: np.ndarray, qubits: list[int], n: int) -> np.ndarray:
    """Apply ``op`` on ``qubits`` (qubit 0 is the most significant)."""
    psi = state.reshape([2] * n)
    k = len(qubits)
    psi = np.tensordot(
        op.reshape([2] * (2 * k)), psi, axes=(list(range(k, 2 * k)), qubits)
    )
    return np.moveaxis(psi, list(range(k)), qubits).reshape(-1)


CZ = np.diag([1, 1, 1, -1]).astype(complex)


class _Shot:
    """State of a single execution."""

    def __init__(
        self,
        schedule: Schedule,
        platform: PlatformConfig,
        rng,
        latency: int,
        readout_error: float = 0.0,
    ):
        self.schedule = schedule
        self.platform = platform
        self.rng = rng
        self.latency = latency
        self.readout_error = readout_error
        self.index = {name: i for i, name in enumerate(schedule.qubits)}
        self.n = len(schedule.qubits)
        self.events = {e.id: e for e in schedule.events}
        self.state = np.zeros(2**self.n, dtype=complex)
        self.state[0] = 1
        self.results: dict[int, int] = {}
        self.phase = defaultdict(float)  # sequencer -> accumulated NCO phase
        self.counters = defaultdict(lambda: defaultdict(int))
        self.arrivals: list[tuple[int, int, bool]] = []  # (time, event, flux receivers)

    def deliver(self, until: int) -> None:
        """Increment the counters for the triggers arrived by ``until``."""
        arrived = [arrival for arrival in self.arrivals if arrival[0] <= until]
        for arrival in sorted(arrived):
            self.arrivals.remove(arrival)
            _, e, flux = arrival
            if self.results[e]:
                address = self.schedule.addresses[self.events[e].emitter]
                for r in self.schedule.receivers:
                    if (r[0] == "flux") == flux:
                        self.counters[r][address] += 1

    def physical(self, op: TimedOp) -> None:
        if isinstance(op.op, DrivePulse):
            u = gates.rxy(op.op.theta, op.op.phi + self.phase[op.resource])
            self.state = _apply(self.state, u, [self.index[op.resource[1]]], self.n)
        elif isinstance(op.op, PhaseShift):
            self.phase[op.resource] += op.op.delta
        elif isinstance(op.op, FluxPulse):
            if not op.op.apply_gate:
                return
            a, b = op.op.pair
            self.state = _apply(self.state, CZ, [self.index[a], self.index[b]], self.n)
            # uncorrected dynamical phases, also on spectator qubits
            corr = self.platform.cz_for(a, b).phase_corrections
            for q, c in corr.items():
                if q in self.index:
                    self.state = _apply(
                        self.state, gates.rz(c), [self.index[q]], self.n
                    )

    def readout(self, op: TimedOp) -> None:
        q = self.index[op.resource[1]]
        p1 = np.sum(abs(self.state.reshape([2] * self.n).take(1, axis=q)) ** 2)
        outcome = int(self.rng.random() < p1)
        proj = np.zeros((2, 2))
        proj[outcome, outcome] = 1
        self.state = _apply(self.state, proj, [q], self.n)
        self.state /= np.linalg.norm(self.state)
        # the thresholded (reported and triggered) result, with assignment errors
        if self.readout_error and self.rng.random() < self.readout_error:
            outcome = 1 - outcome
        self.results[op.op.event] = outcome
        event = self.events[op.op.event]
        if event.emitter in self.schedule.addresses:
            arrival = event.acq_end + self.latency
            self.arrivals.append((arrival, event.id, False))
            self.arrivals.append(
                (arrival + self.platform.timing.qrc_qcm_output_alignment, event.id, True)
            )

    def _guard_value(self, guard: Guard, r) -> bool:
        inversions = self.schedule.inversions.get(r, {})
        values = [
            (self.counters[r][a] >= 1) != inversions.get(a, False)
            for a in range(1, 16)
            if guard.mask >> (a - 1) & 1
        ]
        return guard.operator.evaluate(values)

    def block(self, block: Block) -> None:
        """Run a conditional block, checking guards against the logical condition."""
        truth = block.condition.evaluate(
            {event_bit(e): bool(v) for e, v in self.results.items()}
        )
        decisions = {}
        for r, guard in block.guards.items():
            decisions[r] = self._guard_value(guard, r)
            if decisions[r] != truth:
                raise FeedbackError(
                    f"Sequencer {r} evaluates the condition to {decisions[r]}, "
                    f"expected {truth}."
                )
        for op in sorted(block.ops, key=lambda o: o.start):
            self.deliver(op.start)
            if (
                self._guard_value(block.guards[op.resource], op.resource)
                != decisions[op.resource]
            ):
                raise FeedbackError(
                    f"The condition of {op.resource} changed in a block."
                )
            if decisions[op.resource]:
                self.physical(op)
        self.deliver(block.end)
        for r, guard in block.guards.items():
            if self._guard_value(guard, r) != decisions[r]:
                raise FeedbackError(f"The condition of {r} changed in a block.")

    def run(self) -> None:
        timeline: list[tuple[int, int, TimedOp | Block]] = [
            (op.start, 0, op) for op in self.schedule.ops
        ] + [(b.start, 1, b) for b in self.schedule.blocks]
        for _, _, item in sorted(timeline, key=lambda i: (i[0], i[1])):
            self.deliver(item.start)
            if isinstance(item, Block):
                self.block(item)
            elif isinstance(item.op, Readout):
                self.readout(item)
            elif isinstance(item.op, LatchReset):
                self.counters[item.resource].clear()
            else:
                self.physical(item)


def simulate(
    schedule: Schedule,
    platform: PlatformConfig,
    nshots: int = 1000,
    seed: int | None = None,
    latency: int | None = None,
    readout_error: float = 0.0,
) -> SimulationResult:
    """Emulate ``nshots`` executions of ``schedule``.

    ``latency`` is the actual trigger latency after the integration (default: the
    platform ``feedback_latency``, that the compiler assumes as an upper bound).
    ``readout_error`` is the probability that a thresholded result is flipped (the
    qubit still collapses on the true outcome). It makes successive results of a
    qubit differ, which exposes feedback that mixes them up.
    """
    rng = np.random.default_rng(seed)
    latency = platform.timing.feedback_latency if latency is None else latency
    samples = {
        r: np.zeros((nshots, size), dtype=int)
        for r, size in schedule.public_registers.items()
    }
    outcomes = np.zeros((nshots, len(schedule.events)), dtype=int)
    for k in range(nshots):
        shot = _Shot(schedule, platform, rng, latency, readout_error)
        shot.run()
        outcomes[k] = [shot.results[e.id] for e in schedule.events]
        for (reg, i), e in schedule.final_bits.items():
            if reg in samples:
                samples[reg][k, i] = 0 if e is None else shot.results[e]
    return SimulationResult(samples, outcomes)
