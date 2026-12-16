"""Interpreter of the generated Q1ASM, used to check programs against the source circuit.

It shares no code with the scheduler or with the code generator: it executes what is
uploaded to the cluster (programs, waveforms, settings) on a common clock, and identifies
gates by comparing waveforms with the pinned ``parameters.json``. Semantics follow the
Q1 documentation, https://docs.qblox.com/en/main/products/qblox_instruments/q1/index.html:

- ``set_ph_delta`` and ``reset_ph`` act once, on the next ``play``, ``acquire`` or
  ``upd_param`` (not ``wait`` or ``latch_rst``), and are lost if ``set_cond`` skips it;
- a skipped real-time instruction lasts the ``else`` duration of ``set_cond``.

Outcomes are imposed, and the joint probability is returned: comparisons are exact.
"""

import heapq
import itertools
import json
import math
from collections import defaultdict

import numpy as np

from fixtures import PLATFORM

RT = {"play", "acquire", "wait", "upd_param", "latch_rst"}
LATCH_UPDATING = {"play", "acquire", "upd_param"}
OPERATORS = (
    any,
    lambda v: not any(v),
    all,
    lambda v: not all(v),
    lambda v: sum(v) % 2 == 1,
    lambda v: sum(v) % 2 == 0,
)
PARAMETERS = json.loads((PLATFORM / "source" / "parameters.json").read_text())
QCM_LATENCY = 110 + 340 - 170
"""Output latency of QCM ports (with filters) in excess of the QRC ones."""


def rotation(theta, phi):
    c, s = math.cos(theta / 2), -1j * math.sin(theta / 2)
    return np.array([[c, s * np.exp(-1j * phi)], [s * np.exp(1j * phi), c]])


def rz(angle):
    return np.diag([np.exp(-0.5j * angle), np.exp(0.5j * angle)])


CZ = np.diag([1, 1, 1, -1]).astype(complex)


class State:
    def __init__(self, n):
        self.n = n
        self.psi = np.zeros([2] * n, dtype=complex)
        self.psi[(0,) * n] = 1

    def apply(self, op, *qubits):
        k = len(qubits)
        psi = np.tensordot(
            op.reshape([2] * (2 * k)), self.psi, axes=(range(k, 2 * k), qubits)
        )
        self.psi = np.moveaxis(psi, range(k), qubits)

    def project(self, qubit, outcome):
        index = [slice(None)] * self.n
        index[qubit] = 1 - outcome
        self.psi[tuple(index)] = 0

    @property
    def probability(self):
        return float(np.sum(abs(self.psi) ** 2))


def _shot(program):
    body = program.split("shot:")[1].split("add R1")[0]
    for line in body.splitlines():
        words = line.split("#")[0].split(None, 1)
        if words:
            args = words[1].split(",") if len(words) > 1 else []
            yield words[0], [a.strip() for a in args]


class _Sequencer:
    def __init__(self, seq):
        self.kind, self.name, _ = seq.resource
        self.seq = seq
        self.code = iter(list(_shot(seq.program)))
        self.waves = {w["index"]: np.array(w["data"]) for w in seq.waveforms.values()}
        self.events = {a["index"]: int(e[1:]) for e, a in seq.acquisitions.items()}
        self.listening = "set_latch_en 1" in seq.program
        self.counters = defaultdict(int)
        self.condition = None
        self.phase = 0.0
        self.delta = None
        self.reset = False

    def enabled(self):
        if self.condition is None:
            return True
        mask, operator, _ = self.condition
        values = []
        for a in range(1, 16):
            if mask >> (a - 1) & 1:
                fired = self.counters[a] >= self.seq.settings[f"trigger{a}_count_threshold"]
                values.append(fired != self.seq.settings[f"trigger{a}_threshold_invert"])
        return OPERATORS[operator](values)


def _drive_gate(name, envelope):
    """Rotation angle of a played envelope, and phase of its axis."""
    centre = envelope[len(envelope) // 2]
    for gate, theta in (("RX", math.pi), ("RX90", math.pi / 2)):
        (_, pulse), = PARAMETERS["native_gates"]["single_qubit"][name][gate]
        n, sigma = int(pulse["duration"]), pulse["envelope"]["rel_sigma"]
        t = np.arange(n) - (n - 1) / 2
        g = np.exp(-(t**2) / (2 * (sigma * n) ** 2))
        ref = pulse["amplitude"] * (g - 1j * pulse["envelope"]["beta"] * t / (sigma * n) ** 2 * g)
        if n == len(envelope):
            phase = np.angle(centre / ref[n // 2])
            if np.allclose(ref * np.exp(1j * phase), envelope, atol=1e-12):
                return theta, phase
    raise AssertionError(f"Unknown drive waveform on {name}")


def _flux_gates(lines):
    """CZs made of simultaneous pulses, ``{line: (start, duration, amplitude)}``."""
    lines, found = dict(lines), []
    for pair, gates in PARAMETERS["native_gates"]["two_qubit"].items():
        expected, corrections = {}, {}
        clock = defaultdict(float)
        for channel, event in gates["CZ"]:
            element, kind = channel.split("/")
            if event["kind"] == "pulse":
                expected[element] = (clock[channel], event["duration"], event["amplitude"])
            elif event["kind"] == "virtualz":
                corrections[element] = event["phase"]
            clock[channel] += event.get("duration", 0)
        if set(expected) <= set(lines):
            for line, values in expected.items():
                assert np.allclose(values, lines.pop(line), atol=1e-12), (pair, line)
            found.append((pair.split("-"), corrections))
    assert not lines, f"Flux pulses on {sorted(lines)} are not a CZ"
    return found


def run(compiled, qubits, outcomes, latency=348):
    """Joint probability of ``outcomes`` (by measurement event) in a single shot."""
    index = {q: i for i, q in enumerate(qubits)}
    state = State(len(qubits))
    sequencers = [_Sequencer(s) for s in compiled.sequencers]
    busy = defaultdict(list)  # qubit -> intervals with drive pulses, at the device
    free = defaultdict(int)  # qubit -> end of its last CZ, at the device
    flux = defaultdict(dict)  # time -> line -> pulse
    order = itertools.count()
    # (time, priority, order, function): actions on qubits come before instructions
    queue = [(0, 1, next(order), lambda t, s=s: step(s, t)) for s in sequencers]

    def trigger(address):
        for s in sequencers:
            if s.listening:
                s.counters[address] += 1

    def cz(t):
        for (a, b), corrections in _flux_gates(flux.pop(t)):
            for q in (a, b):
                assert all(end <= t for _, end in busy[q]), f"late pulse on {q}"
                free[q] = t + 60
            state.apply(CZ, index[a], index[b])
            for q, c in corrections.items():
                state.apply(rz(c), index[q])  # what VirtualZ(c) compensates

    def play(s, args, t):
        i, q, duration = (int(a) for a in args)
        envelope = s.waves[i] + 1j * s.waves[q]
        if s.kind == "drive":
            theta, phase = _drive_gate(s.name, envelope)
            assert len(envelope) <= duration
            assert t >= free[s.name], f"drive pulse on {s.name} during a CZ"
            busy[s.name].append((t, t + len(envelope)))
            state.apply(rotation(theta, phase + s.phase), index[s.name])
        elif s.kind == "flux":
            on = np.flatnonzero(envelope)
            start = t + QCM_LATENCY
            if start not in flux:
                heapq.heappush(queue, (start, 0, next(order), cz))
            flux[start][s.name] = (on[0], len(on), envelope[on[0]].real)

    def acquire(s, args, t):
        event = s.events[int(args[0])]
        state.project(index[s.name], outcomes[event])
        if outcomes[event] and s.seq.settings.get("thresholded_acq_trigger_en"):
            address = s.seq.settings["thresholded_acq_trigger_address"]
            arrival = t + s.seq.settings["integration_length_acq"] + latency
            heapq.heappush(
                queue, (arrival, 0, next(order), lambda _, a=address: trigger(a))
            )

    def step(s, t):
        for name, args in s.code:
            if name == "set_cond":
                enable, mask, operator, skip = (int(a) for a in args)
                s.condition = (mask, operator, skip) if enable else None
            elif name == "set_ph_delta":
                value = int(args[0])
                assert 0 <= value < 10**9
                s.delta = 2 * math.pi * value / 1e9
            elif name == "reset_ph":
                s.reset = True
            else:
                assert name in RT, name
                break
        else:
            return
        duration = int(args[-1])
        executed = s.enabled()
        if executed and name == "latch_rst":
            s.counters.clear()
        if name in LATCH_UPDATING:
            if executed:
                s.phase = (0.0 if s.reset else s.phase) + (s.delta or 0.0)
                if name == "play":
                    play(s, args, t)
                elif name == "acquire":
                    acquire(s, args, t)
            s.delta, s.reset = None, False
        if not executed:
            duration = s.condition[2]
        heapq.heappush(queue, (t + duration, 1, next(order), lambda t: step(s, t)))

    while queue:
        t, _, _, action = heapq.heappop(queue)
        action(t)
    assert not flux
    return state.probability
