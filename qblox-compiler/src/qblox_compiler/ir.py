"""Intermediate representation of OpenQASM 3 programs with classical control flow.

Qubits are flattened to integer indices (in declaration order), classical bits are
identified by ``(register, index)`` pairs. Conditions are boolean expressions over bits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product

BitId = tuple[str, int]
"""A classical bit: register name and index (bit 0 is the least significant)."""


# --- conditions ---------------------------------------------------------------------


@dataclass(frozen=True)
class Bit:
    """The current value of a classical bit."""

    bit: BitId

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return values[self.bit]


@dataclass(frozen=True)
class Const:
    value: bool

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return self.value


@dataclass(frozen=True)
class Not:
    arg: Expr

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return not self.arg.evaluate(values)


@dataclass(frozen=True)
class And:
    args: tuple[Expr, ...]

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return all(a.evaluate(values) for a in self.args)


@dataclass(frozen=True)
class Or:
    args: tuple[Expr, ...]

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return any(a.evaluate(values) for a in self.args)


@dataclass(frozen=True)
class Xor:
    args: tuple[Expr, ...]

    def evaluate(self, values: dict[BitId, bool]) -> bool:
        return sum(a.evaluate(values) for a in self.args) % 2 == 1


Expr = Bit | Const | Not | And | Or | Xor


def describe(expr: Expr) -> str:
    """Compact infix representation of a condition."""
    if isinstance(expr, Bit):
        reg, i = expr.bit
        return f"e{i}" if reg == "#" else f"{reg}[{i}]"
    if isinstance(expr, Const):
        return str(expr.value).lower()
    if isinstance(expr, Not):
        return f"!{describe(expr.arg)}"
    op = {And: " && ", Or: " || ", Xor: " ^ "}[type(expr)]
    return "(" + op.join(describe(a) for a in expr.args) + ")"


def bits_of(expr: Expr) -> list[BitId]:
    """Bits read by ``expr``, in order of first appearance."""
    if isinstance(expr, Bit):
        return [expr.bit]
    if isinstance(expr, Const):
        return []
    args = (expr.arg,) if isinstance(expr, Not) else expr.args
    seen: dict[BitId, None] = {}
    for a in args:
        for b in bits_of(a):
            seen.setdefault(b)
    return list(seen)


def truth_table(expr: Expr, bits: list[BitId]) -> dict[tuple[bool, ...], bool]:
    """Value of ``expr`` for every assignment of ``bits``."""
    return {
        values: expr.evaluate(dict(zip(bits, values)))
        for values in product((False, True), repeat=len(bits))
    }


def register_equals(register: str, size: int, value: int) -> Expr:
    """``register == value``, with bit 0 the least significant (OpenQASM convention)."""
    if not 0 <= value < 2**size:
        return Const(False)
    literals = tuple(
        Bit((register, i)) if (value >> i) & 1 else Not(Bit((register, i)))
        for i in range(size)
    )
    return literals[0] if size == 1 else And(literals)


# --- statements ---------------------------------------------------------------------


@dataclass(frozen=True)
class Gate:
    """Application of a gate, by OpenQASM name, on flattened qubit indices."""

    name: str
    qubits: tuple[int, ...]
    params: tuple[float, ...] = ()


@dataclass(frozen=True)
class Measure:
    qubit: int
    bit: BitId


@dataclass(frozen=True)
class Reset:
    qubit: int


@dataclass(frozen=True)
class Barrier:
    qubits: tuple[int, ...]


@dataclass
class If:
    condition: Expr
    then: list[Statement] = field(default_factory=list)
    else_: list[Statement] = field(default_factory=list)


Statement = Gate | Measure | Reset | Barrier | If


@dataclass
class Program:
    """A parsed OpenQASM 3 program."""

    qubits: list[tuple[str, int]]
    """Qubit register and index of every flattened qubit."""
    registers: dict[str, int]
    """Classical registers and their sizes, in declaration order."""
    body: list[Statement]

    @property
    def nqubits(self) -> int:
        return len(self.qubits)
