"""The generated Q1ASM, executed instruction by instruction, reproduces the circuits."""

import itertools
import math

import numpy as np
import pytest
import q1sim
from circuits import CASES
from platforms import lab_config

from qblox_compiler import gates, ir, q1, qasm, schedule

PLATFORM = lab_config()


def ideal(program: ir.Program, outcomes) -> float:
    """Joint probability of the measurement ``outcomes`` in the source program."""
    state, bits, events = q1sim.State(program.nqubits), {}, iter(range(len(outcomes)))

    def run(stmts):
        for s in stmts:
            if isinstance(s, ir.Gate):
                for g in gates.expand(s):
                    op = q1sim.CZ if g.name == "cz" else gates.matrix(g)
                    state.apply(op, *g.qubits)
            elif isinstance(s, ir.Measure):
                bits[s.bit] = bool(outcomes[next(events)])
                state.project(s.qubit, int(bits[s.bit]))
            elif isinstance(s, ir.If):
                run(s.then if s.condition.evaluate(bits) else s.else_)

    run(program.body)
    return state.probability


def check(source: str, qubits, latencies=(321, 348)):
    program = qasm.parse(source)
    sched = schedule.schedule(PLATFORM, program, list(qubits))
    compiled = q1.generate(PLATFORM, sched, 10)
    for outcomes in itertools.product((0, 1), repeat=len(sched.events)):
        expected = ideal(program, outcomes)
        for latency in latencies:
            measured = q1sim.run(compiled, sched.qubits, outcomes, latency)
            assert measured == pytest.approx(expected, abs=1e-6), (outcomes, latency)
    return sched, compiled


HEAD = 'OPENQASM 3.0; include "stdgates.inc"; '


@pytest.mark.parametrize("name", CASES)
def test_demo_circuits(name):
    case = CASES[name]
    check(case.builder().to_qasm3(), case.physical_qubits)


@pytest.mark.parametrize(
    "pair", [("q3", "q4"), ("q4", "q5"), ("q5", "q6"), ("q6", "q7"), ("q4", "q9")]
)
def test_cz_phases_of_both_qubits(pair):
    """Ramsey sequences on both qubits, sensitive to the phase corrections."""
    for body in (
        "h q[0]; h q[1]; cz q[0], q[1]; h q[1];",
        "sx q[0]; sx q[1]; cz q[0], q[1]; t q[0]; s q[1]; cz q[1], q[0]; h q[0]; h q[1];",
    ):
        check(
            f"{HEAD} qubit[2] q; bit[2] r; {body} r[0] = measure q[0]; r[1] = measure q[1];",
            pair,
        )


BRANCHES = {
    "z": "if (m) { z q[0]; }",
    "t_else_s": "if (m) { t q[0]; } else { s q[0]; }",
    "x_then_z": "if (m) { x q[0]; t q[0]; }",
    "z_then_x": "if (m) { t q[0]; h q[0]; }",
    "cz": "if (m) { cz q[0], q[1]; }",
    "cz_inside_gates": "if (m) { h q[0]; cz q[0], q[1]; t q[0]; h q[0]; }",
    "consecutive": "if (m) { s q[0]; } t q[0]; if (m) { t q[0]; } else { x q[0]; }",
    "phase_before": "t q[0]; if (m) { h q[0]; } t q[0];",
}


@pytest.mark.parametrize("late_gates", ["", "t q[0]; h q[0]; h q[1]; " * 12])
@pytest.mark.parametrize("name", BRANCHES)
def test_branches(name, late_gates):
    """Also with gates ending after the result is ready, right before the branch."""
    check(
        f"""{HEAD} qubit[3] q; bit m; bit[2] r; h q[2]; h q[0]; t q[0]; h q[1];
        m = measure q[2]; {late_gates} {BRANCHES[name]} cz q[0], q[1]; h q[0]; h q[1];
        r[0] = measure q[0]; r[1] = measure q[1];""",
        ("q3", "q4", "q9"),
    )


def test_conditional_z_needs_no_pulse():
    sched, compiled = check(
        f"""{HEAD} qubit[2] q; bit m; bit r; h q[0]; h q[1]; m = measure q[1];
        if (m) {{ s q[0]; }} h q[0]; r = measure q[0];""",
        ("q3", "q4"),
    )
    (block,) = sched.blocks
    assert [type(op.op) for op in block.ops] == [schedule.PhaseShift]
    assert block.duration == 4
    program = compiled.by_resource()[("drive", "q3", 0)].program
    branch = program.split("# if")[1].split("# else")[0]
    assert "set_ph_delta 750000000" in branch and "play" not in branch


def test_one_waveform_per_calibrated_pulse():
    _, compiled = check(
        f"""{HEAD} qubit q; bit r; h q; t q; h q; t q; x q; t q; h q; t q; h q;
        r = measure q;""",
        ("q3",),
    )
    waveforms = compiled.by_resource()[("drive", "q3", 0)].waveforms
    assert len(waveforms) == 4  # I and Q of RX and RX90


@pytest.mark.parametrize("gate", ["z", "s", "t", "t q[0]; h"])
def test_conditional_phases_reach_every_drive_lane(gate):
    """Conditions needing different inversions use several sequencers for a qubit."""
    sched, _ = check(
        f"""{HEAD} qubit[3] q; bit[2] b; bit r; h q[0];
        h q[1]; h q[2]; b[0] = measure q[1]; b[1] = measure q[2];
        if (b == 1) {{ {gate} q[0]; }} if (b == 3) {{ {gate} q[0]; h q[0]; }}
        if (b == 2) {{ h q[0]; t q[0]; }} if (b == 1) {{ h q[0]; }}
        h q[0]; r = measure q[0];""",
        ("q3", "q4", "q9"),
    )
    assert ("drive", "q3", 1) in sched.receivers


def _random_program(rng) -> str:
    one = ("h", "x", "s", "t", "z", "sx", "tdg", "y")

    def body(n, qubits):
        out = []
        for _ in range(n):
            if len(qubits) > 1 and rng.random() < 0.3:
                out.append("cz q[0], q[1];")
            else:
                out.append(f"{rng.choice(one)} q[{rng.choice(qubits)}];")
        return " ".join(out)

    def condition():
        if rng.random() < 0.5:
            return f"b == {rng.integers(4)}"
        return rng.choice(["b[0]", "!b[1]", "b[0] && b[1]", "b[0] || !b[1]", "(b[0] && !b[1]) || (!b[0] && b[1])"])

    out = [HEAD, "qubit[3] q; bit[2] b; bit[2] r; h q[2];", body(4, [0, 1])]
    out.append("b[0] = measure q[2]; h q[2]; b[1] = measure q[2];")
    out.append(body(int(rng.integers(0, 30)), [0, 1]))
    for _ in range(3):
        out.append(f"if ({condition()}) {{ {body(rng.integers(1, 4), [0, 1])} }}")
        if rng.random() < 0.5:
            out.append(f"else {{ {body(rng.integers(1, 3), [0, 1])} }}")
        out.append(body(int(rng.integers(0, 3)), [0, 1]))
    out.append("h q[0]; h q[1]; r[0] = measure q[0]; r[1] = measure q[1];")
    return " ".join(out)


@pytest.mark.parametrize("seed", range(40))
def test_random_dynamic_circuits(seed):
    check(_random_program(np.random.default_rng(seed)), ("q3", "q4", "q9"), (348,))


def test_interpreter_detects_wrong_phases():
    """Guard against a vacuous check: a tampered phase must be noticed."""
    source = f"""{HEAD} qubit[2] q; bit[2] r; h q[0]; h q[1]; cz q[0], q[1]; h q[1];
        r[0] = measure q[0]; r[1] = measure q[1];"""
    _, compiled = check(source, ("q3", "q4"))
    seq = compiled.by_resource()[("drive", "q4", 0)]
    shifts = [line for line in seq.program.splitlines() if "set_ph_delta" in line]
    tampered = int(shifts[-2].split()[1]) + 10**8
    seq.program = seq.program.replace(shifts[-2].split("#")[0], f"set_ph_delta {tampered % 10**9} ")
    assert not math.isclose(
        q1sim.run(compiled, ["q3", "q4"], (0, 1)), 0.0, abs_tol=1e-3
    )
