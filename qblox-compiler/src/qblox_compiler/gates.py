"""Gates of ``stdgates.inc`` and their decomposition into the native gate set.

The native gates are:

- ``Rz(theta)``: rotation around Z, implemented virtually (frame change) when
  unconditional, and physically (two pi pulses) inside conditional branches;
- ``Rxy(theta, phi)``: rotation by ``theta`` around the axis ``cos(phi) X + sin(phi) Y``,
  i.e. a single drive pulse whose IQ phase is ``phi``;
- ``CZ``: controlled-Z, implemented as a flux pulse.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from .ir import Gate

I2 = np.eye(2, dtype=complex)
X = np.array([[0, 1], [1, 0]], dtype=complex)
Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
Z = np.diag([1, -1]).astype(complex)


def rx(theta):
    return math.cos(theta / 2) * I2 - 1j * math.sin(theta / 2) * X


def ry(theta):
    return math.cos(theta / 2) * I2 - 1j * math.sin(theta / 2) * Y


def rz(theta):
    return np.diag([np.exp(-0.5j * theta), np.exp(0.5j * theta)])


def rxy(theta, phi):
    """Rotation by ``theta`` around ``cos(phi) X + sin(phi) Y``."""
    axis = math.cos(phi) * X + math.sin(phi) * Y
    return math.cos(theta / 2) * I2 - 1j * math.sin(theta / 2) * axis


def u(theta, phi, lam):
    """OpenQASM ``U`` gate."""
    c, s = math.cos(theta / 2), math.sin(theta / 2)
    return np.array(
        [
            [c, -np.exp(1j * lam) * s],
            [np.exp(1j * phi) * s, np.exp(1j * (phi + lam)) * c],
        ]
    )


def phase(lam):
    return np.diag([1, np.exp(1j * lam)])


SINGLE_QUBIT: dict[str, Callable[..., np.ndarray]] = {
    "id": lambda: I2,
    "x": lambda: X,
    "y": lambda: Y,
    "z": lambda: Z,
    "h": lambda: np.array([[1, 1], [1, -1]], dtype=complex) / math.sqrt(2),
    "s": lambda: phase(math.pi / 2),
    "sdg": lambda: phase(-math.pi / 2),
    "t": lambda: phase(math.pi / 4),
    "tdg": lambda: phase(-math.pi / 4),
    "sx": lambda: np.array([[1 + 1j, 1 - 1j], [1 - 1j, 1 + 1j]]) / 2,
    "sxdg": lambda: np.array([[1 - 1j, 1 + 1j], [1 + 1j, 1 - 1j]]) / 2,
    "rx": rx,
    "ry": ry,
    "rz": rz,
    "p": phase,
    "phase": phase,
    "u1": phase,
    "u2": lambda phi, lam: u(math.pi / 2, phi, lam),
    "u3": u,
    "u": u,
    "U": u,
}
"""Unitaries of the single-qubit gates, as functions of their parameters."""


def _g(name, *qubits, params=()):
    return Gate(name, tuple(qubits), tuple(params))


def _ccx(a, b, c):
    return [
        _g("h", c), _g("cx", b, c), _g("tdg", c), _g("cx", a, c), _g("t", c),
        _g("cx", b, c), _g("tdg", c), _g("cx", a, c), _g("t", b), _g("t", c),
        _g("h", c), _g("cx", a, b), _g("t", a), _g("tdg", b), _g("cx", a, b),
    ]  # fmt: skip


MULTI_QUBIT: dict[str, Callable[..., list[Gate]]] = {
    "cx": lambda c, t: [_g("h", t), _g("cz", c, t), _g("h", t)],
    "CX": lambda c, t: [_g("h", t), _g("cz", c, t), _g("h", t)],
    "cy": lambda c, t: [_g("sdg", t), _g("cx", c, t), _g("s", t)],
    "ch": lambda c, t: [
        _g("s", t),
        _g("h", t),
        _g("t", t),
        _g("cx", c, t),
        _g("tdg", t),
        _g("h", t),
        _g("sdg", t),
    ],
    "swap": lambda a, b: [_g("cx", a, b), _g("cx", b, a), _g("cx", a, b)],
    "cp": lambda c, t, lam: [
        _g("p", c, params=(lam / 2,)),
        _g("cx", c, t),
        _g("p", t, params=(-lam / 2,)),
        _g("cx", c, t),
        _g("p", t, params=(lam / 2,)),
    ],
    "crz": lambda c, t, th: [
        _g("rz", t, params=(th / 2,)),
        _g("cx", c, t),
        _g("rz", t, params=(-th / 2,)),
        _g("cx", c, t),
    ],
    "cry": lambda c, t, th: [
        _g("ry", t, params=(th / 2,)),
        _g("cx", c, t),
        _g("ry", t, params=(-th / 2,)),
        _g("cx", c, t),
    ],
    "crx": lambda c, t, th: [
        _g("rz", t, params=(math.pi / 2,)),
        _g("ry", t, params=(th / 2,)),
        _g("cx", c, t),
        _g("ry", t, params=(-th / 2,)),
        _g("cx", c, t),
        _g("rz", t, params=(-math.pi / 2,)),
    ],
    "cu": lambda c, t, th, phi, lam, gam: [
        _g("p", c, params=(gam + (lam + phi) / 2,)),
        _g("p", t, params=((lam - phi) / 2,)),
        _g("cx", c, t),
        _g("u", t, params=(-th / 2, 0, -(phi + lam) / 2)),
        _g("cx", c, t),
        _g("u", t, params=(th / 2, phi, 0)),
    ],
    "ccx": _ccx,
    "cswap": lambda c, a, b: [_g("cx", b, a), *_ccx(c, a, b), _g("cx", b, a)],
}
MULTI_QUBIT["cphase"] = MULTI_QUBIT["cp"]
MULTI_QUBIT["cu1"] = MULTI_QUBIT["cp"]
"""Decompositions of the multi-qubit gates (other than ``cz``) into simpler gates."""

NATIVE_TWO_QUBIT = "cz"


class UnsupportedGate(NotImplementedError):
    pass


def expand(gate: Gate) -> list[Gate]:
    """Decompose ``gate`` into single-qubit gates and ``cz``, recursively."""
    if gate.name in SINGLE_QUBIT or gate.name == NATIVE_TWO_QUBIT:
        return [gate]
    if gate.name not in MULTI_QUBIT:
        raise UnsupportedGate(
            f"Gate '{gate.name}' is not supported; define it with a 'gate' statement."
        )
    return [
        g
        for sub in MULTI_QUBIT[gate.name](*gate.qubits, *gate.params)
        for g in expand(sub)
    ]


def matrix(gate: Gate) -> np.ndarray:
    """Unitary of a single-qubit gate."""
    try:
        return np.asarray(SINGLE_QUBIT[gate.name](*gate.params), dtype=complex)
    except TypeError as err:
        raise ValueError(f"Wrong parameters for '{gate.name}': {gate.params}") from err


def zyz(matrix: np.ndarray) -> tuple[float, float, float]:
    """Angles ``(a, b, c)`` such that ``matrix ~ Rz(a) Ry(b) Rz(c)`` up to a phase."""
    m = matrix / np.sqrt(np.linalg.det(matrix))
    b = 2 * math.atan2(abs(m[1, 0]), abs(m[0, 0]))
    plus = 2 * np.angle(m[1, 1]) if abs(m[1, 1]) > 1e-12 else 0.0  # a + c
    minus = 2 * np.angle(m[1, 0]) if abs(m[1, 0]) > 1e-12 else 0.0  # a - c
    return (plus + minus) / 2, b, (plus - minus) / 2


def wrap(angle: float) -> float:
    """Wrap an angle to ``(-pi, pi]``."""
    wrapped = math.remainder(angle, 2 * math.pi)
    return math.pi if math.isclose(wrapped, -math.pi) else wrapped
