"""Files describing a compiled program: what would be uploaded to the cluster.

:func:`write_files` writes, for every sequencer, its Q1ASM program and the dictionary
given to ``Sequencer.sequence`` (waveforms, acquisitions, program), plus the QCoDeS
module and sequencer parameters and a readable timeline of the schedule
(:func:`describe`), for review before any hardware execution.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import ir
from .q1 import CompiledProgram
from .schedule import Block, DrivePulse, FluxPulse, LatchReset, PhaseShift, Readout, Resource

__all__ = ["describe", "write_files"]


def _name(resource: Resource) -> str:
    kind, qubit, lane = resource
    return f"{kind} {qubit}/{lane}"


def stem(compiled: CompiledProgram, resource: Resource) -> str:
    """Base name of the files of the sequencer playing ``resource``."""
    seq = compiled.by_resource()[resource]
    return f"slot{seq.slot}_seq{seq.index}_{'_'.join(map(str, resource))}"


def _operation(op) -> str:
    if isinstance(op, DrivePulse):
        return f"Rxy(theta={op.theta:.4f}, phi={op.phi:+.4f})"
    if isinstance(op, PhaseShift):
        return f"virtual Z, NCO phase {op.delta:+.4f}"
    if isinstance(op, FluxPulse):
        return f"flux pulse, amplitude {op.amplitude:g} (CZ {op.pair[0]}-{op.pair[1]})"
    if isinstance(op, Readout):
        return f"readout + acquisition of e{op.event}"
    if isinstance(op, LatchReset):
        return "latch_rst (clear trigger counters)"
    return repr(op)  # pragma: no cover


def describe(compiled: CompiledProgram) -> str:
    """Readable timeline of the schedule: events, trigger network, operations."""
    sched = compiled.schedule
    by = compiled.by_resource()
    lines = [
        f"nshots: {compiled.nshots}",
        (
            f"shot: {sched.duration} ns of operations, "
            f"{compiled.shot_duration} ns including preamble and relaxation"
        ),
        f"logical -> physical qubits: {dict(enumerate(sched.qubits))}",
        "",
        "sequencers (slot/index <- resource, connection):",
    ]
    for r in sorted(by):
        seq = by[r]
        lines.append(f"  {seq.slot}/{seq.index:<3} <- {_name(r):<16} {seq.connection}")
    lines += ["", "trigger addresses (thresholded results sent on the network):"]
    if not sched.addresses:
        lines.append("  none")
    for r, address in sorted(sched.addresses.items(), key=lambda i: i[1]):
        lines.append(f"  address {address:<2} <- {_name(r)}")
    if sched.inversions:
        lines += ["", "static trigger inversions (trigger<address>_threshold_invert):"]
        for r, inv in sorted(sched.inversions.items()):
            flags = ", ".join(f"{a}: {v}" for a, v in sorted(inv.items()))
            lines.append(f"  {_name(r):<16} {flags}")
    lines += ["", "measurements:"]
    for e in sched.events:
        reg, i = e.bit
        lines.append(
            f"  e{e.id:<3} {e.qubit} -> {reg}[{i}]  on {_name(e.emitter)}, start "
            f"{e.start} ns, integration [{e.acq_start}, {e.acq_end}) ns, result "
            f"usable from {e.ready} ns, acquisition index {e.index}"
        )
    lines += ["", "timeline (ns):"]
    items: list[tuple[int, int, str]] = [
        (op.start, 0, _line(op.start, op.end, op.resource, op.op)) for op in sched.ops
    ]
    for b in sched.blocks:
        items.append((b.start, 1, _block(b)))
    lines += [text for *_, text in sorted(items)]
    return "\n".join(lines) + "\n"


def _block(b: Block) -> str:
    guards = "; ".join(
        f"{_name(r)}: mask {g.mask:#06b} {g.operator.name}"
        for r, g in sorted(b.guards.items())
    )
    out = [
        (
            f"{b.start:>7} {b.end:>7}  if {ir.describe(b.condition)}  "
            f"(D = {b.duration} ns, lasts D + 4 either way; set_cond on {guards})"
        )
    ]
    for op in sorted(b.ops, key=lambda o: (o.start, o.resource)):
        out.append(" " * 19 + _line(op.start, op.end, op.resource, op.op))
    return "\n".join(out)


def _line(start: int, end: int, resource: Resource, op) -> str:
    return f"{start:>7} {end:>7}  {_name(resource):<16} {_operation(op)}"


def write_files(
    compiled: CompiledProgram, folder: str | Path, source: str | None = None
) -> list[Path]:
    """Write everything the cluster would receive, and return the written paths.

    - ``<stem>.q1asm``: the program of each sequencer;
    - ``<stem>.json``: the dictionary uploaded with ``Sequencer.sequence``;
    - ``settings.json``: module parameters, and connection and parameters of every
      sequencer, as set with ``qblox-instruments``;
    - ``schedule.txt``: readable timeline (:func:`describe`);
    - ``program.qasm``: the OpenQASM 3 source, if given.
    """
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    written = []

    def write(name: str, text: str) -> None:
        path = out / name
        path.write_text(text)
        written.append(path)

    sched = compiled.schedule
    summary = {
        "nshots": compiled.nshots,
        "shot_duration_ns": compiled.shot_duration,
        "qubits": sched.qubits,
        "trigger_addresses": {
            "/".join(map(str, r)): a for r, a in sorted(sched.addresses.items())
        },
        "modules": {str(slot): settings for slot, settings in compiled.modules.items()},
        "sequencers": [],
    }
    for seq in compiled.sequencers:
        name = stem(compiled, seq.resource)
        write(f"{name}.q1asm", seq.program)
        write(f"{name}.json", json.dumps(seq.sequence, indent=1))
        summary["sequencers"].append(
            {
                "resource": list(seq.resource),
                "slot": seq.slot,
                "sequencer": seq.index,
                "connection": seq.connection,
                "settings": seq.settings,
                "files": name,
            }
        )
    write("settings.json", json.dumps(summary, indent=2))
    write("schedule.txt", describe(compiled))
    if source is not None:
        write("program.qasm", source)
    return written
