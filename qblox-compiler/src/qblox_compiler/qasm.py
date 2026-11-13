"""OpenQASM 3 parser for the dynamic-circuit subset used by CQT-qibo and Qiskit.

Supported: ``qubit``/``bit`` (and legacy ``qreg``/``creg``) declarations, ``include``,
gate calls with parameters (``stdgates.inc`` and ``U``), ``gate`` definitions (inlined),
``gphase`` (ignored), measurements (``c[0] = measure q[0];``, ``c = measure q;``,
``measure q -> c;``), ``reset``, ``barrier``, ``if``/``else if``/``else`` with conditions
built from bits, register comparisons with integers, ``!``, ``&&``, ``||``, ``==``,
``!=``, and ``switch (int(reg))`` with ``case``/``default``.

Not supported (rejected with an error): classical arithmetic and variables, loops,
subroutines, ``delay``/``box``/timing, gate modifiers, pulse-level ``defcal``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from lark import Lark, Token, Tree

from . import ir

GRAMMAR = r"""
start: version? stmt*
version: "OPENQASM" VERSION_NUM ";"

?stmt: include | qdecl | cdecl | qreg | creg | gatedef | measure_assign
     | measure_arrow | barrier | reset | ifstmt | switchstmt | gatecall | empty
empty: ";"
include: "include" STRING ";"
qdecl: "qubit" designator? NAME ";"
cdecl: "bit" designator? NAME ";"
qreg: "qreg" NAME designator ";"
creg: "creg" NAME designator ";"
designator: "[" INT "]"

gatedef: "gate" NAME gparams? idlist "{" gatecall* "}"
gparams: "(" [idlist] ")"
idlist: NAME ("," NAME)*
gatecall: NAME cparams? qargs? ";"
cparams: "(" [expr ("," expr)*] ")"
qargs: qarg ("," qarg)*
qarg: NAME [index]
carg: NAME [index]
index: "[" INT "]"

measure_assign: carg "=" "measure" qarg ";"
measure_arrow: "measure" qarg "->" carg ";"
barrier: "barrier" qargs? ";"
reset: "reset" qarg ";"

ifstmt: "if" "(" cond ")" block elsepart?
elsepart: "else" (block | ifstmt)
block: "{" stmt* "}"
switchstmt: "switch" "(" "int" "(" NAME ")" ")" "{" case* default? "}"
case: "case" INT ("," INT)* block
default: "default" block

?cond: or_e
?or_e: and_e | or_e "||" and_e -> or_
?and_e: cmp_e | and_e "&&" cmp_e -> and_
?cmp_e: un_e | un_e "==" un_e -> eq | un_e "!=" un_e -> ne
?un_e: "!" un_e -> not_ | c_atom
?c_atom: carg | INT -> int_lit | "true" -> true_ | "false" -> false_ | "(" cond ")"

?expr: term | expr "+" term -> add | expr "-" term -> sub
?term: factor | term "*" factor -> mul | term "/" factor -> div
?factor: power | "-" factor -> neg | "+" factor
?power: atom_e | atom_e "**" factor -> pow
?atom_e: NUMBER -> number | INT -> number | NAME -> name
       | NAME "(" expr ")" -> func | "(" expr ")"

VERSION_NUM: /\d+(\.\d+)?/
NAME: /[A-Za-z_π][A-Za-z0-9_]*/
STRING: /"[^"]*"/
INT: /\d+/
NUMBER: /(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?/
COMMENT: /\/\/[^\n]*/ | /\/\*(.|\n)*?\*\//
%import common.WS
%ignore WS
%ignore COMMENT
"""

_PARSER = Lark(GRAMMAR, parser="lalr")

CONSTANTS = {"pi": math.pi, "π": math.pi, "tau": 2 * math.pi, "euler": math.e}
FUNCTIONS = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "exp": math.exp,
    "ln": math.log,
    "sqrt": math.sqrt,
    "arcsin": math.asin,
    "arccos": math.acos,
    "arctan": math.atan,
}


class QasmError(ValueError):
    """Invalid or unsupported OpenQASM 3 input."""


@dataclass
class _GateDef:
    params: list[str]
    qubits: list[str]
    body: list[Tree]


def parse(source: str) -> ir.Program:
    """Parse an OpenQASM 3 program into the :mod:`qblox_compiler.ir` representation."""
    try:
        tree = _PARSER.parse(source)
    except Exception as err:  # lark raises several exception types
        raise QasmError(f"Unsupported or invalid OpenQASM 3: {err}") from err
    return _Lowering().program(tree)


def _name(token) -> str:
    return str(token)


class _Lowering:
    def __init__(self) -> None:
        self.qregs: dict[str, list[int]] = {}
        self.qubits: list[tuple[str, int]] = []
        self.cregs: dict[str, int] = {}
        self.gates: dict[str, _GateDef] = {}

    # --- program structure -----------------------------------------------------------

    def program(self, tree: Tree) -> ir.Program:
        body = self.statements(tree.children)
        return ir.Program(qubits=self.qubits, registers=dict(self.cregs), body=body)

    def statements(self, nodes) -> list[ir.Statement]:
        out: list[ir.Statement] = []
        for node in nodes:
            if isinstance(node, Tree):
                out.extend(self.statement(node))
        return out

    def statement(self, node: Tree) -> list[ir.Statement]:
        handler = getattr(self, f"_{node.data}", None)
        if handler is None:
            raise QasmError(f"Unsupported statement: {node.data}")
        return handler(*node.children) or []

    def _version(self, number):
        if not str(number).startswith("3"):
            raise QasmError(f"Only OpenQASM 3 is supported, got version {number}.")

    def _empty(self):
        return None

    def _include(self, path):
        if path.strip('"') not in ("stdgates.inc",):
            raise QasmError(f"Unsupported include: {path}")

    def _declare_qubits(self, name: str, size: int) -> None:
        if name in self.qregs or name in self.cregs:
            raise QasmError(f"Register '{name}' declared twice.")
        start = len(self.qubits)
        self.qregs[name] = list(range(start, start + size))
        self.qubits.extend((name, i) for i in range(size))

    def _declare_bits(self, name: str, size: int) -> None:
        if name in self.qregs or name in self.cregs:
            raise QasmError(f"Register '{name}' declared twice.")
        self.cregs[name] = size

    def _qdecl(self, *children):
        size = int(children[0].children[0]) if len(children) == 2 else 1
        self._declare_qubits(_name(children[-1]), size)

    def _cdecl(self, *children):
        size = int(children[0].children[0]) if len(children) == 2 else 1
        self._declare_bits(_name(children[-1]), size)

    def _qreg(self, name, designator):
        self._declare_qubits(_name(name), int(designator.children[0]))

    def _creg(self, name, designator):
        self._declare_bits(_name(name), int(designator.children[0]))

    def _gatedef(self, name, *rest):
        params: list[str] = []
        if rest and isinstance(rest[0], Tree) and rest[0].data == "gparams":
            idlist = rest[0].children[0]
            params = [_name(t) for t in idlist.children] if idlist is not None else []
            rest = rest[1:]
        qubits = [_name(t) for t in rest[0].children]
        self.gates[_name(name)] = _GateDef(params, qubits, list(rest[1:]))

    # --- quantum operations ----------------------------------------------------------

    def _qubits_of(self, qarg: Tree, scope: dict[str, int] | None = None) -> list[int]:
        name = _name(qarg.children[0])
        index = qarg.children[1]
        if scope is not None and name in scope:
            if index is not None:
                raise QasmError("Gate arguments can not be indexed.")
            return [scope[name]]
        if name not in self.qregs:
            raise QasmError(f"Unknown qubit register '{name}'.")
        reg = self.qregs[name]
        if index is None:
            return list(reg)
        i = int(index.children[0])
        if i >= len(reg):
            raise QasmError(f"Qubit {name}[{i}] out of range.")
        return [reg[i]]

    def _bits_of(self, carg: Tree) -> list[ir.BitId]:
        name = _name(carg.children[0])
        if name not in self.cregs:
            raise QasmError(f"Unknown bit register '{name}'.")
        index = carg.children[1]
        if index is None:
            return [(name, i) for i in range(self.cregs[name])]
        i = int(index.children[0])
        if i >= self.cregs[name]:
            raise QasmError(f"Bit {name}[{i}] out of range.")
        return [(name, i)]

    def _gatecall(self, *children, scope=None, env=None) -> list[ir.Statement]:
        name = _name(children[0])
        params: list[float] = []
        qargs: list[list[int]] = []
        for child in children[1:]:
            if child is None:
                continue
            if child.data == "cparams":
                params = [
                    self.expr(e, env or {}) for e in child.children if e is not None
                ]
            elif child.data == "qargs":
                qargs = [self._qubits_of(q, scope) for q in child.children]
        if name == "gphase":
            return []  # global phase: no physical effect
        # broadcast over registers of equal size
        width = max((len(q) for q in qargs), default=1)
        if any(len(q) not in (1, width) for q in qargs):
            raise QasmError(f"Mismatched register sizes in '{name}'.")
        calls = [
            tuple(q[0] if len(q) == 1 else q[i] for q in qargs) for i in range(width)
        ]
        out: list[ir.Statement] = []
        for qubits in calls:
            if len(set(qubits)) != len(qubits):
                raise QasmError(f"Repeated qubit in '{name}'.")
            out.extend(self.apply_gate(name, qubits, tuple(params)))
        return out

    def apply_gate(self, name, qubits, params) -> list[ir.Statement]:
        if name in self.gates:
            gdef = self.gates[name]
            if len(gdef.params) != len(params) or len(gdef.qubits) != len(qubits):
                raise QasmError(f"Wrong number of arguments for gate '{name}'.")
            env = dict(zip(gdef.params, params))
            scope = dict(zip(gdef.qubits, qubits))
            out = []
            for call in gdef.body:
                out.extend(self._gatecall(*call.children, scope=scope, env=env))
            return out
        return [ir.Gate(name, tuple(qubits), tuple(params))]

    def _measure_assign(self, carg, qarg):
        return self._measure(qarg, carg)

    def _measure_arrow(self, qarg, carg):
        return self._measure(qarg, carg)

    def _measure(self, qarg, carg):
        qubits, bits = self._qubits_of(qarg), self._bits_of(carg)
        if len(qubits) != len(bits):
            raise QasmError("Measurement between registers of different size.")
        return [ir.Measure(q, b) for q, b in zip(qubits, bits)]

    def _reset(self, qarg):
        return [ir.Reset(q) for q in self._qubits_of(qarg)]

    def _barrier(self, qargs=None):
        if qargs is None:
            qubits = tuple(range(len(self.qubits)))
        else:
            qubits = tuple(q for qa in qargs.children for q in self._qubits_of(qa))
        return [ir.Barrier(qubits)]

    # --- control flow ----------------------------------------------------------------

    def _block(self, *stmts):
        return self.statements(stmts)

    def _ifstmt(self, cond, block, elsepart=None):
        then = self.statement(block)
        else_: list[ir.Statement] = []
        if elsepart is not None:
            else_ = self.statement(elsepart.children[0])
        return [ir.If(self.condition(cond), then, else_)]

    def _switchstmt(self, name, *cases):
        reg = _name(name)
        if reg not in self.cregs:
            raise QasmError(f"Unknown bit register '{reg}'.")
        size = self.cregs[reg]
        branches = []
        default: list[ir.Statement] = []
        for case in cases:
            if case.data == "default":
                default = self.statement(case.children[0])
                continue
            *values, block = case.children
            conds = [ir.register_equals(reg, size, int(v)) for v in values]
            cond = conds[0] if len(conds) == 1 else ir.Or(tuple(conds))
            branches.append((cond, self.statement(block)))
        # an if / else if chain, cases being mutually exclusive
        result = default
        for cond, body in reversed(branches):
            result = [ir.If(cond, body, result)]
        return result

    def condition(self, node) -> ir.Expr:
        if isinstance(node, Token):
            raise QasmError(f"Unsupported condition: {node}")
        kind = node.data
        if kind == "carg":
            bits = self._bits_of(node)
            if len(bits) != 1:
                raise QasmError("A register can only be compared with an integer.")
            return ir.Bit(bits[0])
        if kind == "true_":
            return ir.Const(True)
        if kind == "false_":
            return ir.Const(False)
        if kind == "not_":
            return ir.Not(self.condition(node.children[0]))
        if kind == "and_":
            return ir.And(tuple(self.condition(c) for c in node.children))
        if kind == "or_":
            return ir.Or(tuple(self.condition(c) for c in node.children))
        if kind in ("eq", "ne"):
            expr = self.comparison(*node.children)
            return expr if kind == "eq" else ir.Not(expr)
        raise QasmError(f"Unsupported condition: {kind}")

    def comparison(self, left, right) -> ir.Expr:
        # register == integer (or integer == register)
        if isinstance(right, Tree) and right.data == "carg" and _is_int(left):
            left, right = right, left
        if isinstance(left, Tree) and left.data == "carg" and _is_int(right):
            bits = self._bits_of(left)
            value = int(right.children[0])
            if len(bits) == 1:
                return (
                    ir.Bit(bits[0])
                    if value == 1
                    else (ir.Not(ir.Bit(bits[0])) if value == 0 else ir.Const(False))
                )
            return ir.register_equals(bits[0][0], len(bits), value)
        # boolean equality, i.e. not xor
        return ir.Not(ir.Xor((self.condition(left), self.condition(right))))

    # --- classical parameters --------------------------------------------------------

    def expr(self, node, env: dict[str, float]) -> float:
        if isinstance(node, Token):
            raise QasmError(f"Unsupported expression: {node}")
        kind, ch = node.data, node.children
        if kind == "number":
            return float(ch[0])
        if kind == "name":
            name = _name(ch[0])
            if name in env:
                return env[name]
            if name in CONSTANTS:
                return CONSTANTS[name]
            raise QasmError(f"Unknown parameter '{name}'.")
        if kind == "func":
            fname = _name(ch[0])
            if fname not in FUNCTIONS:
                raise QasmError(f"Unsupported function '{fname}'.")
            return FUNCTIONS[fname](self.expr(ch[1], env))
        if kind == "neg":
            return -self.expr(ch[0], env)
        ops = {
            "add": lambda a, b: a + b,
            "sub": lambda a, b: a - b,
            "mul": lambda a, b: a * b,
            "div": lambda a, b: a / b,
            "pow": lambda a, b: a**b,
        }
        if kind in ops:
            return ops[kind](self.expr(ch[0], env), self.expr(ch[1], env))
        raise QasmError(f"Unsupported expression: {kind}")


def _is_int(node) -> bool:
    return isinstance(node, Tree) and node.data == "int_lit"
