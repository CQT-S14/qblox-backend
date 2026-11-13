"""Decompositions of stdgates into single-qubit gates and CZ are exact up to a phase."""

import math
from functools import reduce

import numpy as np
import pytest

from qblox_compiler import gates
from qblox_compiler.ir import Gate


def _embed(op: np.ndarray, qubits: tuple[int, ...], n: int) -> np.ndarray:
    """Matrix of ``op`` acting on ``qubits`` (qubit 0 most significant)."""
    k = len(qubits)
    full = np.zeros((2**n, 2**n), dtype=complex)
    for col in range(2**n):
        bits = [(col >> (n - 1 - i)) & 1 for i in range(n)]
        sub_in = sum(bits[q] << (k - 1 - j) for j, q in enumerate(qubits))
        for sub_out in range(2**k):
            amp = op[sub_out, sub_in]
            if amp == 0:
                continue
            out = list(bits)
            for j, q in enumerate(qubits):
                out[q] = (sub_out >> (k - 1 - j)) & 1
            full[sum(b << (n - 1 - i) for i, b in enumerate(out)), col] += amp
    return full


CZ = np.diag([1, 1, 1, -1]).astype(complex)


def _unitary(seq: list[Gate], n: int) -> np.ndarray:
    def op(g):
        if g.name == "cz":
            return _embed(CZ, g.qubits, n)
        return _embed(gates.matrix(g), g.qubits, n)

    return reduce(lambda acc, g: op(g) @ acc, seq, np.eye(2**n, dtype=complex))


def _equal_up_to_phase(a, b):
    idx = np.unravel_index(np.argmax(abs(b)), b.shape)
    return np.allclose(a * (b[idx] / a[idx]), b, atol=1e-9)


def _controlled(u):
    out = np.eye(4, dtype=complex)
    out[2:, 2:] = u
    return out


REFERENCE = {
    "cx": (lambda: _controlled(gates.X), 2),
    "cy": (lambda: _controlled(gates.Y), 2),
    "ch": (lambda: _controlled(gates.SINGLE_QUBIT["h"]()), 2),
    "swap": (lambda: np.eye(4)[[0, 2, 1, 3]].astype(complex), 2),
    "cp": (lambda: _controlled(gates.phase(0.7)), 2),
    "crz": (lambda: _controlled(gates.rz(0.7)), 2),
    "cry": (lambda: _controlled(gates.ry(0.7)), 2),
    "crx": (lambda: _controlled(gates.rx(0.7)), 2),
}
PARAMS = {"cp": (0.7,), "crz": (0.7,), "cry": (0.7,), "crx": (0.7,)}


@pytest.mark.parametrize("name", REFERENCE)
def test_two_qubit_decompositions(name):
    ref, n = REFERENCE[name]
    seq = gates.expand(Gate(name, (0, 1), PARAMS.get(name, ())))
    assert {g.name for g in seq} <= set(gates.SINGLE_QUBIT) | {"cz"}
    assert _equal_up_to_phase(_unitary(seq, n), ref())


def test_cu():
    th, phi, lam, gam = 0.3, 0.5, -0.4, 0.2
    ref = _controlled(np.exp(1j * gam) * gates.u(th, phi, lam))
    assert np.allclose(
        _unitary(gates.expand(Gate("cu", (0, 1), (th, phi, lam, gam))), 2),
        ref,
        atol=1e-9,
    ) or _equal_up_to_phase(
        _unitary(gates.expand(Gate("cu", (0, 1), (th, phi, lam, gam))), 2), ref
    )


def test_toffoli_and_fredkin():
    ccx = np.eye(8, dtype=complex)
    ccx[[6, 7]] = ccx[[7, 6]]
    assert _equal_up_to_phase(_unitary(gates.expand(Gate("ccx", (0, 1, 2))), 3), ccx)
    cswap = np.eye(8, dtype=complex)
    cswap[[5, 6]] = cswap[[6, 5]]
    assert _equal_up_to_phase(
        _unitary(gates.expand(Gate("cswap", (0, 1, 2))), 3), cswap
    )


def test_zyz_random():
    rng = np.random.default_rng(1)
    for _ in range(200):
        a = rng.normal(size=(2, 2)) + 1j * rng.normal(size=(2, 2))
        q, _ = np.linalg.qr(a)
        za, zb, zc = gates.zyz(q)
        rebuilt = gates.rz(za) @ gates.ry(zb) @ gates.rz(zc)
        assert _equal_up_to_phase(rebuilt, q)
    # degenerate cases
    for m in (gates.I2, gates.X, gates.Z, gates.rz(0.3), gates.rx(math.pi)):
        za, zb, zc = gates.zyz(m)
        assert _equal_up_to_phase(gates.rz(za) @ gates.ry(zb) @ gates.rz(zc), m)


def test_rxy_identities():
    # Rz(a) Ry(b) Rz(c) = Rxy(b, a + pi/2) Rz(a + c)
    a, b, c = 0.4, 1.1, -0.7
    lhs = gates.rz(a) @ gates.ry(b) @ gates.rz(c)
    rhs = gates.rxy(b, a + math.pi / 2) @ gates.rz(a + c)
    assert np.allclose(lhs, rhs)
    # two pi pulses make a Z rotation
    g = 0.9
    assert _equal_up_to_phase(
        gates.rxy(math.pi, g / 2) @ gates.rxy(math.pi, 0), gates.rz(g)
    )


def test_unsupported():
    with pytest.raises(gates.UnsupportedGate):
        gates.expand(Gate("rzz", (0, 1), (0.1,)))
