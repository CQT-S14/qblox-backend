"""Q1ASM code generation: from a :class:`Schedule` to sequencer programs and settings.

Every sequencer program has the structure::

    set_latch_en 1, 4      # receivers of triggers only (others: wait 4)
    wait_sync 4            # all sequencers start together
    move <nshots>, R0
    move 0, R1             # bin index
    shot:
        reset_ph
        upd_param 4
        latch_rst 4        # receivers only (others: wait 4)
        ...                # the schedule, from t = 0
        wait ...           # until the end of the shot, then relaxation
        add R1, 1, R1
        loop R0, @shot
    stop

A conditional block of duration ``D`` with ``n`` real-time instructions is emitted as
(following ``qblox_scheduler.backends.qblox.qasm_program.QASMProgram.conditional``)::

    set_cond 1, <mask>, <op>, 4
    ...                    # n instructions, D ns if executed, 4 ns each if skipped
    set_cond 1, <mask>, <inverse op>, 4
    upd_param <D - 4 n + 4>
    set_cond 0, 0, 0, 4

which lasts ``D + 4`` ns whatever the outcome.

Phases are applied by the NCO of drive sequencers, so one waveform per calibrated pulse
is enough. ``set_ph_delta`` only acts on the next ``play`` or ``upd_param``, and it is
lost if that instruction is skipped: shifts are accumulated by :class:`_Writer`, emitted
right before such an instruction, and never carried across the border of a block.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import gates, ir
from .configuration import GRID, PlatformConfig
from .schedule import (
    Block,
    DrivePulse,
    FluxPulse,
    LatchReset,
    PhaseShift,
    Readout,
    Resource,
    Schedule,
    TimedOp,
)

MAX_IMMEDIATE = 65535
"""Largest duration of a single real-time instruction."""
PREAMBLE = 2 * GRID
"""Duration of the per-shot preamble (phase reset and counters reset)."""
WAVEFORM_MEMORY = 2**14
NCO_RANGE = 500e6
PHASE_STEPS = 1_000_000_000
"""Steps of ``set_ph_delta`` in a turn."""
QRC_LO_GRID = 100e6
QRC_LO_RANGE = (0.5e9, 10.1e9)

QRC_CONNECTIONS: tuple[frozenset[str], ...] = tuple(
    frozenset({"io0", "io1", "out0", "out1", "in0", "in1", f"out{2 + s % 4}"})
    for s in range(8)
) + tuple(frozenset({"out2", "out3", "out4", "out5"}) for _ in range(4))
"""Connections allowed for every QRC sequencer (cf. ``qblox_instruments``
``native.definitions.get_allowed_channels``)."""


class CodegenError(ValueError):
    pass


@dataclass
class SequencerProgram:
    resource: Resource
    slot: int
    index: int
    connection: str
    program: str
    waveforms: dict[str, dict]
    acquisitions: dict[str, dict]
    settings: dict[str, Any]
    """QCoDeS sequencer parameters."""

    @property
    def sequence(self) -> dict:
        """The dictionary uploaded with ``Sequencer.sequence``."""
        return {
            "waveforms": self.waveforms,
            "weights": {},
            "acquisitions": self.acquisitions,
            "program": self.program,
        }


@dataclass
class CompiledProgram:
    schedule: Schedule
    nshots: int
    sequencers: list[SequencerProgram]
    modules: dict[int, dict[str, Any]]
    """QCoDeS module parameters, by slot."""
    shot_duration: int = 0
    readout: dict[Resource, tuple[int, int]] = field(default_factory=dict)
    """Sequencer (slot, index) of every readout resource (qubit and readout lane), cf.
    :attr:`qblox_compiler.schedule.Event.emitter`."""

    @property
    def duration(self) -> float:
        """Expected execution time, in s."""
        return self.nshots * self.shot_duration * 1e-9

    def by_resource(self) -> dict[Resource, SequencerProgram]:
        return {s.resource: s for s in self.sequencers}


# --- sequencer allocation -----------------------------------------------------------


def _connection(platform: PlatformConfig, r: Resource) -> tuple[int, str]:
    kind, name, _ = r
    if kind == "flux":
        flux = platform.flux_for(name)
        return flux.slot, f"out{flux.port - 1}"
    q = platform.qubits[name]
    if kind == "drive":
        return q.drive.slot, f"out{q.drive.port - 1}"
    if kind == "readout":
        return q.readout.slot, f"io{q.readout.port - 1}"
    assert q.flux is not None
    return q.flux.slot, f"out{q.flux.port - 1}"


def allocate(platform: PlatformConfig, resources: set[Resource]) -> dict[Resource, int]:
    """Assign a sequencer to every resource, respecting the QRC channel map."""
    by_slot: dict[int, list[tuple[Resource, str]]] = defaultdict(list)
    for r in sorted(resources):
        slot, conn = _connection(platform, r)
        by_slot[slot].append((r, conn))
    allocation = {}
    for slot, requests in by_slot.items():
        kind = platform.modules[slot].kind
        allowed = (
            QRC_CONNECTIONS
            if kind == "qrc"
            else tuple(frozenset(f"out{i}" for i in range(4)) for _ in range(6))
        )
        # readouts first: they have the fewest candidates
        requests.sort(key=lambda rc: rc[0][0] != "readout")
        try:
            allocation |= _match(requests, allowed)
        except CodegenError as err:
            raise CodegenError(f"Slot {slot}: {err}") from None
    return allocation


def _match(requests: list[tuple[Resource, str]], allowed) -> dict[Resource, int]:
    """Bipartite matching of requests (resource, connection) to sequencers."""
    connections = dict(requests)
    owner: dict[int, Resource] = {}

    def assign(r: Resource, visited: set[int]) -> bool:
        for s, conns in enumerate(allowed):
            if connections[r] in conns and s not in visited:
                visited.add(s)
                if s not in owner or assign(owner[s], visited):
                    owner[s] = r
                    return True
        return False

    for r, conn in requests:
        if not assign(r, set()):
            raise CodegenError(f"no sequencer available for {r} ({conn}).")
    return {r: s for s, r in owner.items()}


# --- waveforms ----------------------------------------------------------------------


class _Waveforms:
    def __init__(self) -> None:
        self.data: dict[str, dict] = {}
        self._keys: dict[Any, tuple[int, int]] = {}

    def add(self, key, i: np.ndarray, q: np.ndarray) -> tuple[int, int]:
        if key not in self._keys:
            n = len(self.data)
            for suffix, values, index in (("I", i, n), ("Q", q, n + 1)):
                if np.max(np.abs(values), initial=0) > 1:
                    raise CodegenError(f"Waveform {key} exceeds the full scale.")
                self.data[f"w{index}_{suffix}"] = {
                    "data": [float(v) for v in values],
                    "index": index,
                }
            self._keys[key] = (n, n + 1)
        return self._keys[key]

    def check(self, resource) -> None:
        samples = sum(len(w["data"]) for w in self.data.values())
        if samples > WAVEFORM_MEMORY:
            raise CodegenError(f"Waveform memory exceeded on {resource}: {samples}.")


def drag(duration: int, rel_sigma: float, beta: float, waveform: str = "qibolab_drag") -> np.ndarray:
    """QiboLab DRAG envelope, matching scipy.signal.windows.gaussian samples."""
    t = np.arange(duration)
    mu = (duration - 1) / 2
    sigma = rel_sigma * duration
    g = np.exp(-((t - mu) ** 2) / (2 * sigma**2))
    derivative = beta * (-(t - mu) / sigma**2) * g
    return g + 1j * derivative


# --- program writer -----------------------------------------------------------------


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.time = 0
        self.rt_count = 0
        self.phase = 0.0
        """Phase shift (rad) to be applied by the next ``play`` or ``upd_param``."""

    def emit(self, text: str, comment: str = "") -> None:
        self.lines.append(f"    {text:<32}" + (f"# {comment}" if comment else ""))

    def rt(self, instruction: str, *args, duration: int, comment: str = "") -> None:
        """Emit a real-time instruction, whose last argument is its duration."""
        if not GRID <= duration <= MAX_IMMEDIATE:
            raise CodegenError(f"Invalid duration {duration} for '{instruction}'.")
        operands = ", ".join(str(a) for a in (*args, duration))
        self.emit(f"{instruction} {operands}", comment)
        self.time += duration
        self.rt_count += 1

    def shift_phase(self, delta: float) -> None:
        self.phase = gates.wrap(self.phase + delta)

    @property
    def phase_steps(self) -> int:
        return round(self.phase / (2 * math.pi) * PHASE_STEPS) % PHASE_STEPS

    def apply_phase(self) -> bool:
        """Attach the pending phase shift to the next instruction, if there is any."""
        steps, self.phase = self.phase_steps, 0.0
        if steps:
            self.emit(f"set_ph_delta {steps}", f"{360 * steps / PHASE_STEPS:.4f} deg")
        return bool(steps)

    def check_phase(self, where: str) -> None:
        if self.phase_steps:
            raise CodegenError(f"Phase shift not applied at the {where}.")

    def wait(self, duration: int, comment: str = "") -> None:
        if duration < 0:
            raise CodegenError(f"Negative wait {duration}: overlapping operations.")
        while duration > 0:
            chunk = min(duration, MAX_IMMEDIATE - MAX_IMMEDIATE % GRID)
            if duration - chunk and duration - chunk < GRID:
                chunk -= GRID
            # ``wait`` does not apply phase shifts
            instruction = "upd_param" if self.apply_phase() else "wait"
            self.rt(instruction, duration=chunk, comment=comment)
            duration -= chunk

    def until(self, time: int) -> None:
        self.wait(time - self.time)


@dataclass
class _Context:
    """What is needed to generate the program of a sequencer."""

    platform: PlatformConfig
    schedule: Schedule
    nshots: int
    waveforms: _Waveforms = field(default_factory=_Waveforms)
    acquisitions: dict[str, dict] = field(default_factory=dict)


def _emit_op(w: _Writer, op: TimedOp, ctx: _Context) -> None:
    w.until(op.start)
    name = op.resource[1]
    q = ctx.platform.qubits.get(name)
    if isinstance(op.op, DrivePulse):
        d = q.drive
        if math.isclose(op.op.theta, math.pi / 2, rel_tol=0, abs_tol=1e-10):
            amplitude = d.pi_half_amplitude
            samples = d.pi_half_duration
            rel_sigma = d.pi_half_rel_sigma
            beta = d.pi_half_drag_beta
        elif math.isclose(op.op.theta, math.pi, rel_tol=0, abs_tol=1e-10):
            amplitude = d.pi_amplitude
            samples = d.duration
            rel_sigma = d.rel_sigma
            beta = d.drag_beta
        else:
            raise CodegenError(f"No calibrated RX pulse for angle {op.op.theta:g} on {name}")
        env = amplitude * drag(samples, rel_sigma, beta, d.waveform)
        key = ("drive", round(op.op.theta, 9))
        i, qq = ctx.waveforms.add(key, env.real, env.imag)
        comment = f"Rxy({op.op.theta:.4f}, {op.op.phi:.4f})"
        w.shift_phase(op.op.phi)
        w.apply_phase()
        w.rt("play", i, qq, duration=op.duration, comment=comment)
        w.shift_phase(-op.op.phi)
    elif isinstance(op.op, PhaseShift):
        w.shift_phase(op.op.delta)
    elif isinstance(op.op, FluxPulse):
        values = np.zeros(op.duration)
        values[op.op.leading_idle:op.op.leading_idle + op.op.pulse_duration] = op.op.amplitude
        i, qq = ctx.waveforms.add(
            ("flux", op.op.amplitude, op.duration, op.op.leading_idle, op.op.pulse_duration),
            values, 0 * values
        )
        w.rt("play", i, qq, duration=op.duration, comment=f"CZ{op.op.pair}")
    elif isinstance(op.op, Readout):
        ro = q.readout
        values = np.full(ro.duration, ro.amplitude)
        i, qq = ctx.waveforms.add(("readout",), values, 0 * values)
        event = ctx.schedule.events[op.op.event]
        ctx.acquisitions[f"e{event.id}"] = {
            "num_bins": ctx.nshots,
            "index": event.index,
        }
        w.rt("play", i, qq, duration=ro.time_of_flight, comment=f"measure {event.bit}")
        w.rt("acquire", event.index, "R1", duration=op.duration - ro.time_of_flight)
    elif isinstance(op.op, LatchReset):
        w.rt("latch_rst", duration=op.duration, comment="clear trigger counters")
    else:  # pragma: no cover
        raise CodegenError(f"Unknown operation {op}")


def _emit_block(w: _Writer, block: Block, r: Resource, ctx: _Context) -> None:
    guard = block.guards[r]
    w.until(block.start)
    w.check_phase(f"start of a conditional block on {r}")
    w.emit(
        f"set_cond 1, {guard.mask}, {guard.operator.value}, {GRID}",
        f"if {ir.describe(block.condition)}",
    )
    start_count = w.rt_count
    for op in sorted((o for o in block.ops if o.resource == r), key=lambda o: o.start):
        _emit_op(w, op, ctx)
    w.until(block.start + block.duration)
    w.check_phase(f"end of a conditional block on {r}")
    # n instructions: D ns if executed, else n * 4 ns; the filler makes both D + 4
    n = w.rt_count - start_count
    filler = block.duration - GRID * n + GRID
    if not GRID <= filler <= MAX_IMMEDIATE:
        raise CodegenError(f"Conditional block too long on {r}.")
    w.emit(f"set_cond 1, {guard.mask}, {guard.operator.inverse.value}, {GRID}", "else")
    w.emit(f"upd_param {filler}", "skipped (4 ns) if the block was executed")
    w.time = block.end
    w.emit(f"set_cond 0, 0, 0, {GRID}", "end if")


def _program(r: Resource, ctx: _Context, nshots: int,
             output_alignment: int = 0) -> str:
    sched, timing = ctx.schedule, ctx.platform.timing
    receiver = r in sched.receivers
    w = _Writer()
    w.lines.append(f"# {r[0]} sequencer of {r[1]} (lane {r[2]})")
    if receiver:
        w.rt("set_latch_en", 1, duration=GRID, comment="count triggers")
    else:
        w.rt("wait", duration=GRID)
    w.rt("wait_sync", duration=GRID)
    w.emit(f"move {nshots}, R0", "shots")
    w.emit("move 0, R1", "bin index")
    w.lines.append("shot:")
    w.emit("reset_ph")
    w.rt("upd_param", duration=GRID)
    w.rt("latch_rst" if receiver else "wait", duration=GRID)
    if output_alignment and r[0] != "flux":
        w.rt("wait", duration=output_alignment,
             comment="align QRC output with QCM flux")
    w.time = 0  # schedule time
    items: list[tuple[int, TimedOp | Block]] = [
        (op.start, op) for op in sched.ops if op.resource == r
    ] + [(b.start, b) for b in sched.blocks if r in b.guards]
    for _, item in sorted(items, key=lambda i: i[0]):
        if isinstance(item, Block):
            _emit_block(w, item, r, ctx)
        else:
            _emit_op(w, item, ctx)
    w.until(sched.duration)
    w.wait(timing.relaxation_time, "relaxation")
    if output_alignment and r[0] == "flux":
        w.rt("wait", duration=output_alignment,
             comment="match aligned QRC shot period")
    w.emit("add R1, 1, R1")
    w.emit("loop R0, @shot")
    w.emit("stop")
    return "\n".join(w.lines) + "\n"


# --- settings -----------------------------------------------------------------------


def _check_frequency(nco: float, what: str) -> int:
    if abs(nco) > NCO_RANGE:
        raise CodegenError(
            f"{what}: {nco / 1e6:g} MHz from the LO, beyond the NCO range of "
            f"+/-{NCO_RANGE / 1e6:g} MHz."
        )
    return round(nco)


def _sequencer_settings(r: Resource, ctx: _Context) -> dict[str, Any]:
    platform, sched = ctx.platform, ctx.schedule
    kind, name, _ = r
    q = platform.qubits.get(name)
    settings: dict[str, Any] = {
        "sync_en": True,
        "offset_awg_path0": 0.0,
        "offset_awg_path1": 0.0,
        "marker_ovr_en": True,
        "marker_ovr_value": 15,
    }
    if kind == "drive":
        lo = platform.modules[q.drive.slot].outputs[q.drive.port].lo_frequency
        settings["nco_freq"] = _check_frequency(
            q.drive.frequency - lo, f"drive of {name}"
        )
    elif kind == "readout":
        ro = q.readout
        lo = platform.modules[ro.slot].outputs[ro.port].lo_frequency
        settings |= {
            "nco_freq": _check_frequency(ro.frequency - lo, f"readout of {name}"),
            "integration_length_acq": ro.integration_length,
            "thresholded_acq_rotation": math.degrees(ro.rotation % (2 * math.pi)),
            # compared before the normalization by the integration length
            "thresholded_acq_threshold": ro.threshold * ro.integration_length,
        }
        if ro.nco_delay_compensation is not None:
            settings["nco_prop_delay_comp"] = ro.nco_delay_compensation
            settings["nco_prop_delay_comp_en"] = True
        if r in sched.addresses:
            settings |= {
                "thresholded_acq_trigger_en": True,
                "thresholded_acq_trigger_address": sched.addresses[r],
                "thresholded_acq_trigger_invert": False,
            }
    else:
        # QCM flux sequencers are baseband; their SDK has no mod_en_awg parameter.
        pass
    if r in sched.receivers:
        inversions = sched.inversions.get(r, {})
        for address in sched.addresses.values():
            settings[f"trigger{address}_count_threshold"] = 1
            settings[f"trigger{address}_threshold_invert"] = inversions.get(
                address, False
            )
    return settings


def _module_settings(platform: PlatformConfig, slots: set[int]) -> dict[int, dict]:
    out = {}
    for slot in sorted(slots):
        module = platform.modules[slot]
        settings: dict[str, Any] = {}
        if module.kind == "qrc":
            for port, cfg in module.outputs.items():
                n = port - 1
                lo = cfg.lo_frequency
                grid_ok = abs(lo / QRC_LO_GRID - round(lo / QRC_LO_GRID)) < 1e-9
                if not (QRC_LO_RANGE[0] <= lo <= QRC_LO_RANGE[1] and grid_ok):
                    raise CodegenError(
                        f"QRC slot {slot} output {port}: LO {lo:g} Hz must be on the "
                        "100 MHz grid between 0.5 and 10.1 GHz."
                    )
                prefix = f"out{n}_in{n}" if n < 2 else f"out{n}"
                settings[f"{prefix}_lo_freq"] = round(lo)
                settings[f"out{n}_att"] = _attenuation(cfg.attenuation)
            for port, cfg in module.inputs.items():
                settings[f"in{port - 1}_att"] = _attenuation(cfg.attenuation)
        else:
            for port, offset in module.offsets.items():
                settings[f"out{port - 1}_offset"] = offset
        for port in module.delay_compensation_ports:
            prefix = f"out{port - 1}"
            settings[f"{prefix}_fir_config"] = "delay_comp"
            for n in range(4):
                settings[f"{prefix}_exp{n}_config"] = "delay_comp"
        for port, filters in module.output_filters.items():
            prefix = f"out{port - 1}"
            firs = [f for f in filters if f["kind"] == "fir"]
            exps = [f for f in filters if f["kind"] == "exp"]
            if len(firs) > 1 or len(exps) > 4 or len(firs) + len(exps) != len(filters):
                raise CodegenError(f"Unsupported QiboLab filter stack on slot {slot}, port {port}")
            if firs:
                settings[f"{prefix}_fir_config"] = "enabled"
                coefficients = firs[0]["coefficients"]
                if not 1 <= len(coefficients) <= 32:
                    raise CodegenError(f"FIR on slot {slot}, port {port} has invalid length")
                # Qblox SDK requires 32 taps. Trailing zero taps preserve the
                # shorter impulse response in the pinned source exactly.
                settings[f"{prefix}_fir_coeffs"] = coefficients + [0.0] * (32 - len(coefficients))
            for n, exp in enumerate(exps):
                settings[f"{prefix}_exp{n}_config"] = "enabled"
                settings[f"{prefix}_exp{n}_amplitude"] = exp["amplitude"]
                settings[f"{prefix}_exp{n}_time_constant"] = exp["tau"]
        out[slot] = settings
    return out


def _attenuation(value: float) -> float:
    if value < 0 or abs(value * 2 - round(value * 2)) > 1e-9:
        raise CodegenError(
            f"QRC attenuation must be a non-negative multiple of 0.5 dB: {value}"
        )
    return value


# --- entry point --------------------------------------------------------------------


def generate(
    platform: PlatformConfig, schedule: Schedule, nshots: int
) -> CompiledProgram:
    """Generate the sequencer programs and settings of ``schedule``."""
    resources = schedule.resources()
    output_alignment = (platform.timing.qrc_qcm_output_alignment
                        if any(r[0] == "flux" for r in resources) else 0)
    allocation = allocate(platform, resources)
    sequencers = []
    readout = {}
    for r in sorted(resources):
        ctx = _Context(platform, schedule, nshots)
        program = _program(r, ctx, nshots, output_alignment)
        ctx.waveforms.check(r)
        slot, conn = _connection(platform, r)
        if r[0] == "readout":
            readout[r] = (slot, allocation[r])
            if len(ctx.acquisitions) * nshots > 3_000_000:
                raise CodegenError(f"Too many acquisition bins on {r}.")
        sequencers.append(
            SequencerProgram(
                resource=r,
                slot=slot,
                index=allocation[r],
                connection=conn,
                program=program,
                waveforms=ctx.waveforms.data,
                acquisitions=ctx.acquisitions,
                settings=_sequencer_settings(r, ctx),
            )
        )
    # Cluster reset clears standing biases, including on modules with no pulses.
    slots = {s.slot for s in sequencers} | {slot for slot, m in platform.modules.items() if m.offsets}
    return CompiledProgram(
        schedule=schedule,
        nshots=nshots,
        sequencers=sequencers,
        modules=_module_settings(platform, slots),
        shot_duration=PREAMBLE + schedule.duration + platform.timing.relaxation_time
                      + output_alignment,
        readout=readout,
    )
