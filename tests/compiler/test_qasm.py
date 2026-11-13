"""Parsing of the OpenQASM 3 dialects produced by CQT-qibo and Qiskit."""

import pytest

from qblox_compiler import ir, qasm


def test_examples_parse(example):
    _, source = example
    program = qasm.parse(source)
    assert program.nqubits > 0
    assert any(isinstance(s, ir.If) for s in program.body)


def test_registers_and_broadcast():
    p = qasm.parse(
        """OPENQASM 3.0; include "stdgates.inc";
        qubit[2] a; qubit b; bit[3] c;
        h a; cx a[0], b; c[0] = measure a[0];"""
    )
    assert p.qubits == [("a", 0), ("a", 1), ("b", 0)]
    assert p.body[:2] == [ir.Gate("h", (0,)), ir.Gate("h", (1,))]
    assert p.body[2] == ir.Gate("cx", (0, 2))
    assert p.body[3] == ir.Measure(0, ("c", 0))


def test_gate_definition_and_parameters():
    p = qasm.parse(
        """OPENQASM 3.0; include "stdgates.inc";
        gate rzz(_p0) _q0, _q1 { cx _q0, _q1; rz(_p0) _q1; cx _q0, _q1; }
        gate sxdg _q0 { rx(-pi/2) _q0; gphase(-pi/4); }
        qubit[2] q; rzz(2*0.25) q[0], q[1]; sxdg q[1]; U(pi, -pi/2, 1e-1) q[0];"""
    )
    assert p.body[1] == ir.Gate("rz", (1,), (0.5,))
    assert p.body[3].params[0] == pytest.approx(-3.141592653589793 / 2)
    assert p.body[4] == ir.Gate(
        "U", (0,), (3.141592653589793, -1.5707963267948966, 0.1)
    )


def test_register_comparison_bit_order():
    """``reg == 1`` means ``reg[0] = 1`` and all other bits 0."""
    p = qasm.parse(
        """OPENQASM 3.0; qubit q; bit[2] s;
        if (s == 1) { x q; }"""
    )
    cond = p.body[0].condition
    assert cond.evaluate({("s", 0): True, ("s", 1): False})
    assert not cond.evaluate({("s", 0): False, ("s", 1): True})


def test_switch_and_operators():
    p = qasm.parse(
        """OPENQASM 3.0; qubit[2] q; bit[2] b; bit f;
        switch (int(b)) { case 1, 2 { x q[0]; } default { z q[1]; } }
        if (b[0] && !f || b[1] != f) { x q[1]; } else if (f) { } else { y q[0]; }"""
    )
    sw = p.body[0]
    assert isinstance(sw, ir.If) and sw.else_ == [ir.Gate("z", (1,))]
    assert sw.condition.evaluate({("b", 0): False, ("b", 1): True})
    assert not sw.condition.evaluate({("b", 0): True, ("b", 1): True})
    cond = p.body[1].condition
    assert cond.evaluate({("b", 0): True, ("b", 1): False, ("f", 0): False})
    assert cond.evaluate({("b", 0): False, ("b", 1): True, ("f", 0): False})
    assert not cond.evaluate({("b", 0): False, ("b", 1): False, ("f", 0): False})
    assert isinstance(p.body[1].else_[0], ir.If)


@pytest.mark.parametrize(
    "source",
    [
        "OPENQASM 2.0; qreg q[1];",
        "OPENQASM 3.0; qubit q; for int i in [0:2] { x q; }",
        "OPENQASM 3.0; qubit q; delay[100ns] q;",
        "OPENQASM 3.0; qubit q; ctrl @ x q;",
        "OPENQASM 3.0; qubit q; bit c; if (c) { x r; }",
    ],
)
def test_unsupported(source):
    with pytest.raises(qasm.QasmError):
        qasm.parse(source)


def test_both_qibo_dialects_agree():
    """CQT-qibo's two export dialects describe the same conditions."""
    pytest.importorskip("qibo")
    from qibo import Circuit, conditions, gates

    c = Circuit(3)
    c.add(gates.H(0))
    c.add(gates.H(1))
    bits = c.add(gates.M(0, 1, collapse=True, register_name="bits"))
    first = c.add(gates.M(2, collapse=True, register_name="first"))
    c.add(
        gates.Switch(bits)
        .case("10", gates.X(0))
        .case("01", gates.X(1))
        .case("11", [gates.X(0), gates.X(1)])
        .default([])
    )
    c.add(
        gates.IfElse(
            conditions.all_of(bits.bit(0).is_one(), first.is_zero()),
            then_do=gates.RX(2, 0.3),
            else_do=[gates.CZ(0, 2)],
        )
    )
    c.add(
        gates.IfElse(
            conditions.xor_of(bits.bit(0).is_one(), bits.bit(1).is_one()),
            then_do=gates.X(2),
        )
    )
    tables = []
    for compatible in (True, False):
        program = qasm.parse(c.to_qasm3(qiskit_compatible=compatible))
        tables.append(_gate_conditions(program))
    assert tables[0] == tables[1]


def _gate_conditions(program):
    """For every gate in a branch, the set of bit assignments under which it runs."""
    from itertools import product

    bits = [(r, i) for r, n in program.registers.items() for i in range(n)]
    result = {}
    for values in product((False, True), repeat=len(bits)):
        result[values] = _executed(program.body, dict(zip(bits, values)))
    return result


def _executed(stmts, assignment) -> list:
    out = []
    for s in stmts:
        if isinstance(s, ir.If):
            branch = s.then if s.condition.evaluate(assignment) else s.else_
            out.extend(_executed(branch, assignment))
        elif isinstance(s, ir.Gate):
            out.append((s.name, s.qubits, s.params))
    return out
