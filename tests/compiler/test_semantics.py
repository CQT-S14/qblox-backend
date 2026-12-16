"""The compiled schedule, run with the hardware feedback semantics, reproduces the
source program.

Two references are used: an ideal simulation of the parsed program (logical gates,
mid-circuit collapse, classical branching), and qibo's own simulation of the circuits
built with CQT-qibo's conditional operations.
"""

import math
from collections import Counter

import numpy as np
import pytest
from compiler_cases import qasm_examples
from platforms import PLACEMENT, lab_config, placed_schedule

from qblox_compiler import gates, ir, qasm, schedule
from qblox_backend.emulator import schedule as simulate

SHOTS = 600


class _Ideal:
    """Ideal execution of a program: logical gates, collapse, classical branching."""

    def __init__(self, program: ir.Program, rng):
        self.program, self.rng, self.n = program, rng, program.nqubits
        self.state = np.zeros(2**self.n, dtype=complex)
        self.state[0] = 1
        self.bits = {
            (r, i): False for r, k in program.registers.items() for i in range(k)
        }

    def apply(self, op, qubits):
        self.state = simulate._apply(self.state, op, qubits, self.n)

    def measure(self, qubit) -> int:
        p1 = np.sum(abs(self.state.reshape([2] * self.n).take(1, axis=qubit)) ** 2)
        out = int(self.rng.random() < p1)
        self.apply(np.diag([1 - out, out]).astype(complex), [qubit])
        self.state /= np.linalg.norm(self.state)
        return out

    def run(self, stmts):
        for s in stmts:
            if isinstance(s, ir.Gate):
                for g in gates.expand(s):
                    cz = np.diag([1, 1, 1, -1]).astype(complex)
                    self.apply(
                        cz if g.name == "cz" else gates.matrix(g), list(g.qubits)
                    )
            elif isinstance(s, ir.Measure):
                self.bits[s.bit] = bool(self.measure(s.qubit))
            elif isinstance(s, ir.Reset):
                if self.measure(s.qubit):
                    self.apply(gates.X, [s.qubit])
            elif isinstance(s, ir.If):
                self.run(s.then if s.condition.evaluate(self.bits) else s.else_)


def reference(program: ir.Program, nshots: int, seed: int = 0) -> dict[str, Counter]:
    """Ideal simulation of the program, per register counts (bit 0 first)."""
    rng = np.random.default_rng(seed)
    counts = {r: Counter() for r in program.registers}
    for _ in range(nshots):
        shot = _Ideal(program, rng)
        shot.run(program.body)
        for r, size in program.registers.items():
            counts[r]["".join(str(int(shot.bits[(r, i)])) for i in range(size))] += 1
    return counts


def compiled(source: str, nshots: int = SHOTS, latency=None):
    platform = lab_config()
    program = qasm.parse(source)
    sched = placed_schedule(platform, program)
    result = simulate.simulate(sched, platform, nshots=nshots, seed=1, latency=latency)
    counts = {r: Counter(result.frequencies(r)) for r in program.registers}
    return counts, sched


def total_variation(a: Counter, b: Counter) -> float:
    na, nb = sum(a.values()), sum(b.values())
    return 0.5 * sum(abs(a[k] / na - b[k] / nb) for k in set(a) | set(b))


def assert_same_distribution(source: str, tolerance: float = 0.1, **kwargs):
    counts, sched = compiled(source, **kwargs)
    ref = reference(qasm.parse(source), SHOTS)
    for reg in ref:
        assert total_variation(counts[reg], ref[reg]) < tolerance, (
            reg,
            counts[reg],
            ref[reg],
        )
    return counts, sched


def test_examples(example):
    """The OpenQASM 3 examples of CQT-conditional-operations."""
    assert_same_distribution(example[1])


def test_repetition_code_corrects_the_error():
    source = qasm_examples().get("3_BRC_correction_openqasm_3")
    if source is None:
        pytest.skip("CQT-conditional-operations not available")
    counts, sched = compiled(source)
    # an X error on data[1] is detected (syndrome 01 -> value 1) and corrected
    assert counts["logical"] == Counter({"1": SHOTS})
    assert counts["syndrome"] == Counter({"10": SHOTS})
    # three different conditions on the two syndrome bits, on three data qubits
    assert len(sched.blocks) == 3


@pytest.mark.parametrize("latency", [109 + 212, 348])
def test_feedback_latency_within_assumption(latency):
    """Any trigger latency up to the assumed one gives the same results."""
    source = """OPENQASM 3.0; include "stdgates.inc";
    qubit[2] q; bit[1] m; bit[2] out;
    h q[0]; m[0] = measure q[0];
    if (m[0]) { x q[0]; x q[1]; }
    out[0] = measure q[0]; out[1] = measure q[1];"""
    counts, _ = compiled(source, latency=latency)
    assert set(counts["out"]) == {"00", "01"}


def test_too_slow_feedback_is_detected():
    """If triggers arrive later than assumed, the emulator reports it."""
    source = """OPENQASM 3.0; include "stdgates.inc";
    qubit q; bit m; h q; m = measure q; if (m) { x q; }"""
    with pytest.raises(simulate.FeedbackError):
        compiled(source, latency=1000)


CONDITIONAL_CZ = """OPENQASM 3.0; include "stdgates.inc";
    qubit[3] q; bit m; bit[2] out;
    h q[2]; m = measure q[2];
    h q[0]; h q[1];
    if (m) { cz q[0], q[1]; }
    h q[1];
    out[0] = measure q[0]; out[1] = measure q[1];"""


def test_conditional_cz_waits_for_the_trigger_on_the_flux_clock():
    """QRC shots start later than QCM ones, hence so do the triggers they send."""
    _, sched = assert_same_distribution(CONDITIONAL_CZ)
    alignment = lab_config().timing.qrc_qcm_output_alignment
    assert alignment > 0
    (block,) = [b for b in sched.blocks if any(r[0] == "flux" for r in b.guards)]
    assert block.start >= sched.events[0].ready + alignment


def test_conditional_cz_after_a_counter_reset():
    """The counters of flux sequencers are cleared after the earlier trigger arrived."""
    assert_same_distribution("""OPENQASM 3.0; include "stdgates.inc";
        qubit[3] q; bit a; bit b; bit[2] out;
        h q[2]; a = measure q[2]; if (a) { cz q[0], q[1]; }
        h q[2]; b = measure q[2]; h q[0]; h q[1]; if (b) { cz q[0], q[1]; }
        h q[1]; out[0] = measure q[0]; out[1] = measure q[1];""")


def test_reset_statement():
    counts, _ = assert_same_distribution(
        """OPENQASM 3.0; include "stdgates.inc";
        qubit q; bit c; h q; reset q; c = measure q;"""
    )
    assert counts["c"] == Counter({"0": SHOTS})


def test_mixed_polarity_conditions_on_one_qubit_use_extra_lanes():
    """``b0 && !b1`` and ``b0 && b1`` on the same qubit need different inversions."""
    source = """OPENQASM 3.0; include "stdgates.inc";
    qubit[3] q; bit[2] b; bit[1] out;
    h q[0]; h q[1];
    b[0] = measure q[0]; b[1] = measure q[1];
    if (b == 1) { x q[2]; }
    if (b == 3) { x q[2]; }
    out[0] = measure q[2];"""
    _, sched = assert_same_distribution(source)
    lanes = {r for b in sched.blocks for r in b.guards}
    assert ("drive", PLACEMENT[2], 1) in lanes


def test_virtual_frames_and_cz_corrections():
    """Virtual Z (incl. CZ phase corrections) before and inside branches."""
    source = """OPENQASM 3.0; include "stdgates.inc";
    qubit[3] q; bit m; bit[3] out;
    h q[0]; t q[1]; h q[1]; cz q[0], q[1]; rz(0.7) q[1]; h q[1]; s q[2];
    m = measure q[0];
    if (m) { h q[1]; cx q[1], q[2]; rz(1.1) q[1]; h q[1]; } else { sx q[2]; }
    h q[2];
    out[0] = measure q[0]; out[1] = measure q[1]; out[2] = measure q[2];"""
    assert_same_distribution(source, tolerance=0.12)


# --- re-measured qubits ---------------------------------------------------------------

_REMEASURE_HEAD = """OPENQASM 3.0; include "stdgates.inc";
qubit[3] q; bit a; bit b; bit r1; bit r2;
"""
REMEASURE = {
    # an earlier result is read after the qubit is measured again
    "old_result_read_later": "h q[0]; a = measure q[0]; x q[0]; b = measure q[0];"
    " if (b) { x q[1]; } if (a) { x q[2]; } r1 = measure q[1]; r2 = measure q[2];",
    # the reader of the second result is idle: its counters must be cleared only
    # after the first trigger arrived
    "idle_reader": "h q[0]; a = measure q[0]; if (a) { x q[1]; } x q[0];"
    " b = measure q[0]; if (b) { x q[2]; } r1 = measure q[1]; r2 = measure q[2];",
    "unread_first_result": "h q[0]; a = measure q[0]; x q[0]; b = measure q[0];"
    " if (b) { x q[1]; } r1 = measure q[1]; r2 = measure q[2];",
    "same_reader_reverse_order": "h q[0]; a = measure q[0]; x q[0];"
    " b = measure q[0]; if (a) { x q[1]; } if (b) { x q[1]; } r1 = measure q[1];"
    " r2 = measure q[2];",
    # ancilla reuse: measure, active reset, decode with the first result later
    "reset_then_decode": "h q[0]; a = measure q[0]; reset q[0]; if (a) { x q[1]; }"
    " r1 = measure q[1]; r2 = measure q[0];",
    "decode_then_reset": "h q[0]; a = measure q[0]; if (a) { x q[1]; } reset q[0];"
    " r1 = measure q[1]; r2 = measure q[0];",
}


@pytest.mark.parametrize("name", sorted(REMEASURE))
def test_remeasured_qubits(name):
    """Results of a re-measured qubit are not mixed up by the trigger counters."""
    source = _REMEASURE_HEAD + REMEASURE[name]
    _, sched = assert_same_distribution(source)
    # assignment errors make successive results of a qubit differ: the emulator
    # checks every guard against the logical condition of every shot
    simulate.simulate(sched, lab_config(), nshots=SHOTS, seed=3, readout_error=0.25)


def test_old_result_read_later_uses_another_readout_lane():
    source = _REMEASURE_HEAD + REMEASURE["old_result_read_later"]
    _, sched = compiled(source)
    first, second = sched.events[:2]
    assert first.emitter == ("readout", PLACEMENT[0], 0)
    assert second.emitter == ("readout", PLACEMENT[0], 1)
    assert sched.addresses[first.emitter] != sched.addresses[second.emitter]


def test_readout_lane_is_reused_once_its_result_is_consumed():
    """Fast reset twice: the second measurement reuses the lane, after a counter
    reset that follows the arrival of the first trigger."""
    source = """OPENQASM 3.0; include "stdgates.inc";
    qubit q; bit[2] m; bit out;
    h q; m[0] = measure q; if (m[0]) { x q; }
    h q; m[1] = measure q; if (m[1]) { x q; } out = measure q;"""
    _, sched = assert_same_distribution(source)
    assert {e.emitter for e in sched.events} == {("readout", PLACEMENT[0], 0)}
    resets = [op for op in sched.ops if isinstance(op.op, schedule.LatchReset)]
    assert resets and all(op.start >= sched.events[0].ready for op in resets)


# --- circuits built with CQT-qibo conditional operations ------------------------------

qibo = pytest.importorskip("qibo")
from qibo import Circuit, conditions
from qibo import gates as qgates

qibo.set_backend("numpy")


def qibo_counts(circuit, nshots=SHOTS) -> dict[str, Counter]:
    """Per register counts of a qibo execution, including mid-circuit measurements."""
    circuit(nshots=nshots)
    return {
        g.register_name: Counter(dict(g.result.frequencies(binary=True)))
        for g in circuit.queue
        if isinstance(g, qgates.M)
    }


def fast_reset():
    c = Circuit(1)
    c.add(qgates.H(0))
    r = c.add(qgates.M(0, collapse=True, register_name="before_reset"))
    c.add(qgates.IfElse(condition=r.is_one(), then_do=qgates.X(0)))
    r2 = c.add(qgates.M(0, collapse=True, register_name="before_reset2"))
    c.add(qgates.IfElse(condition=r2.is_one(), then_do=qgates.X(0)))
    c.add(qgates.M(0, register_name="after_reset"))
    return c


def if_else():
    c = Circuit(2)
    c.add(qgates.H(0))
    f = c.add(qgates.M(0, collapse=True, register_name="feedback"))
    c.add(qgates.IfElse(f.is_one(), then_do=qgates.X(1), else_do=qgates.H(1)))
    c.add(qgates.M(0, 1, register_name="result"))
    return c


def switch():
    c = Circuit(2)
    c.add(qgates.H(0))
    c.add(qgates.H(1))
    bits = c.add(qgates.M(0, 1, collapse=True, register_name="bits"))
    c.add(
        qgates.Switch(bits)
        .case("10", qgates.X(0))
        .case("01", qgates.X(1))
        .case("11", [qgates.X(0), qgates.X(1)])
        .default([])
    )
    c.add(qgates.M(0, 1, register_name="final"))
    return c


def combined_conditions():
    c = Circuit(3)
    c.add(qgates.H(0))
    c.add(qgates.H(1))
    first = c.add(qgates.M(0, collapse=True, register_name="first"))
    second = c.add(qgates.M(1, collapse=True, register_name="second"))
    c.add(
        qgates.IfElse(
            conditions.all_of(first.is_one(), second.is_one()), then_do=qgates.X(2)
        )
    )
    c.add(
        qgates.IfElse(
            conditions.xor_of(first.is_one(), second.is_one()),
            then_do=qgates.RY(2, np.pi / 2),
        )
    )
    c.add(qgates.M(2, register_name="result"))
    return c


def teleportation(theta=np.pi / 2, phi=5.9735):
    c = Circuit(3)
    c.add(qgates.U3(0, theta, phi, 0.0))
    c.add(qgates.H(1))
    c.add(qgates.CNOT(1, 2))
    c.add(qgates.CNOT(0, 1))
    c.add(qgates.H(0))
    m0 = c.add(qgates.M(0, collapse=True, register_name="m0"))
    m1 = c.add(qgates.M(1, collapse=True, register_name="m1"))
    c.add(qgates.IfElse(m1.is_one(), then_do=qgates.X(2)))
    c.add(qgates.IfElse(m0.is_one(), then_do=qgates.Z(2)))
    # undo the teleported state: the outcome must be 0
    c.add(qgates.U3(2, theta, phi, 0.0).dagger())
    c.add(qgates.M(2, register_name="check"))
    return c


CIRCUITS = {
    "fast_reset": fast_reset,
    "if_else": if_else,
    "switch": switch,
    "combined_conditions": combined_conditions,
    "teleportation": teleportation,
}


@pytest.mark.parametrize("compatible", [True, False])
@pytest.mark.parametrize("name", CIRCUITS)
def test_qibo_circuits(name, compatible):
    circuit = CIRCUITS[name]()
    source = circuit.to_qasm3(qiskit_compatible=compatible)
    counts, _ = compiled(source)
    expected = qibo_counts(CIRCUITS[name]())
    for reg, ref in expected.items():
        assert total_variation(counts[reg], ref) < 0.1, (reg, counts[reg], ref)


def test_teleportation_is_exact():
    counts, sched = compiled(teleportation().to_qasm3())
    assert counts["check"] == Counter({"0": SHOTS})
    # the Z correction inside a branch is virtual: no pulse is played
    z_block = [b for b in sched.blocks if b.ops][-1]
    (shift,) = [op.op for op in z_block.ops]
    assert isinstance(shift, schedule.PhaseShift)
    assert math.isclose(abs(shift.delta), math.pi)
