"""Description of the hardware: cluster modules, qubits and their calibration.

Durations are in ns. Drive waveforms have 1 ns sample resolution; their scheduled
instruction spacing is rounded up to the 4 ns Q1 grid with trailing idle time.
Other timing fields must be multiples of 4. Frequencies are in Hz. Amplitudes are
relative to the full scale (``[-1, 1]``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

GRID = 4
"""Time grid of the generated programs, in ns."""


def _on_grid(value: int) -> int:
    if value % GRID != 0 or value < 0:
        raise ValueError(
            f"Durations must be non-negative multiples of {GRID} ns: {value}"
        )
    return value


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class OutputConfig(_Model):
    lo_frequency: float
    """Up-conversion ("LO") frequency of the port. On QRC: 0.5-10.1 GHz, 100 MHz grid."""
    attenuation: float = 0.0
    """Output attenuation in dB (QRC: 0.5 dB steps)."""


class InputConfig(_Model):
    attenuation: float = 0.0
    """Input attenuation in dB (QRC: 0.5 dB steps). The QRC ADC may clip already at
    -45 dBm without attenuation."""


class ModuleConfig(_Model):
    kind: Literal["qrc", "qcm"]
    outputs: dict[int, OutputConfig] = Field(default_factory=dict)
    """RF outputs (QRC), by 1-based port. Readout ports 1-2 share the frequency with the
    paired input."""
    inputs: dict[int, InputConfig] = Field(default_factory=dict)
    offsets: dict[int, float] = Field(default_factory=dict)
    """Static output offsets in V (QCM), by 1-based port, e.g. flux sweet spots."""
    output_filters: dict[int, list[dict]] = Field(default_factory=dict)
    """QiboLab FIR/exp predistortion settings on 1-based output ports."""
    delay_compensation_ports: set[int] = Field(default_factory=set)


class DriveConfig(_Model):
    slot: int
    port: int = Field(ge=1, le=6)
    """1-based output (QRC: 1-6, typically 3-6)."""
    frequency: float
    pi_amplitude: float
    """Amplitude of a pi rotation."""
    pi_half_amplitude: float | None = None
    """Separately calibrated pi/2 pulse amplitude."""
    pi_half_duration: int | None = None
    pi_half_rel_sigma: float | None = None
    pi_half_drag_beta: float | None = None
    duration: int = Field(default=40, gt=0)
    """Exact waveform length in 1 ns samples, excluding trailing scheduling idle."""
    rel_sigma: float = 0.2
    """Gaussian sigma relative to the duration."""
    drag_beta: float = 0.0
    """DRAG coefficient, in ns."""
    waveform: Literal["qibolab_drag"] = "qibolab_drag"

class ReadoutConfig(_Model):
    slot: int
    port: int
    """1-based readout pair (QRC: ``1`` = O1/I1, ``2`` = O2/I2)."""
    frequency: float
    amplitude: float
    duration: int = 2000
    """Readout pulse duration."""
    integration_length: int = 2000
    time_of_flight: int = 200
    threshold: float = 0.0
    """Discrimination threshold on the rotated, length-normalized integration result."""
    rotation: float = 0.0
    """IQ rotation (rad) applied before thresholding."""
    nco_delay_compensation: int | None = Field(default=None, ge=-50, le=109)
    """Additional delay in ns above the QRC SDK's 267 ns propagation baseline."""
    depletion: int = 0
    """Extra idle time after the measurement, before the qubit can be used again."""

    @field_validator("duration", "integration_length", "time_of_flight", "depletion")
    @classmethod
    def _grid(cls, v):
        return _on_grid(v)

    @field_validator("time_of_flight")
    @classmethod
    def _tof(cls, v):
        if v < GRID:
            raise ValueError("The time of flight must be at least 4 ns.")
        return v


class FluxConfig(_Model):
    slot: int
    port: int = Field(ge=1, le=4)
    """1-based QCM output."""


class QubitConfig(_Model):
    drive: DriveConfig
    readout: ReadoutConfig
    flux: FluxConfig | None = None


class CZFluxComponent(_Model):
    flux_line: str
    amplitude: float
    leading_idle: int
    pulse_duration: int
    trailing_idle: int

    @property
    def duration(self) -> int:
        return self.leading_idle + self.pulse_duration + self.trailing_idle


class CZConfig(_Model):
    qubits: tuple[str, str]
    components: tuple[CZFluxComponent, ...]
    phase_corrections: dict[str, float] = Field(default_factory=dict)
    """Single-qubit Z rotations (rad) appended to the CZ, cancelling the dynamical
    phases of the flux pulse."""

    @model_validator(mode="after")
    def _complete_sequence(self):
        if len(self.components) != 2:
            raise ValueError("sinq9 CZ requires its qubit and coupler flux components")
        if len({c.flux_line for c in self.components}) != 2:
            raise ValueError("CZ components must use distinct flux lines")
        if len({c.duration for c in self.components}) != 1:
            raise ValueError("CZ flux channels must have the same total duration")
        _on_grid(self.components[0].duration)
        return self

    @property
    def duration(self) -> int:
        return self.components[0].duration


class TimingConfig(_Model):
    relaxation_time: int = 200_000
    """Idle time at the end of every shot."""
    qrc_qcm_output_alignment: int = 0
    """Delay QRC shot operations relative to QCM flux operations when both
    are active. Compensates their different physical output-path latencies."""
    feedback_latency: int = 348
    """Time from the end of an integration to the availability of its thresholded
    result at every sequencer: input latency (109 ns), alignment to the 28 ns trigger
    grid (up to 24 ns) and trigger network (212 ns), rounded up to the 4 ns grid.

    Cf. https://docs.qblox.com/en/main/products/architecture/sequencers/trigger_handling.html
    """
    trigger_spacing: int = 252
    """Minimum time between two triggers on the network (one at a time)."""

    @field_validator("relaxation_time", "feedback_latency", "trigger_spacing",
                     "qrc_qcm_output_alignment")
    @classmethod
    def _grid(cls, v):
        return _on_grid(v)


class PlatformConfig(_Model):
    name: str = "qrc"
    address: str | None = None
    """Cluster IP address, ``None`` for a dummy cluster."""
    modules: dict[int, ModuleConfig]
    qubits: dict[str, QubitConfig]
    """Physical qubits by name."""
    flux_lines: dict[str, FluxConfig] = Field(default_factory=dict)
    """Independent named control lines, including tunable couplers."""
    reference_source: Literal["internal", "external"] | None = None
    cz: list[CZConfig] = Field(default_factory=list)
    timing: TimingConfig = TimingConfig()

    @model_validator(mode="after")
    def _check(self):
        for name, flux in self.flux_lines.items():
            if flux.slot not in self.modules or self.modules[flux.slot].kind != "qcm":
                raise ValueError(f"Flux line {name}: no QCM in slot {flux.slot}")
        for name, q in self.qubits.items():
            for what, slot, kind in [
                ("drive", q.drive.slot, "qrc"),
                ("readout", q.readout.slot, "qrc"),
            ] + ([("flux", q.flux.slot, "qcm")] if q.flux is not None else []):
                if self.modules.get(slot) is None or self.modules[slot].kind != kind:
                    raise ValueError(
                        f"Qubit {name}: {what} needs a {kind} in slot {slot}."
                    )
            if q.readout.port not in (1, 2):
                raise ValueError(f"Qubit {name}: QRC readout port must be 1 or 2.")
            for what, cfg in (("drive", q.drive), ("readout", q.readout)):
                if cfg.port not in self.modules[cfg.slot].outputs:
                    raise ValueError(
                        f"Qubit {name}: no output configuration (LO frequency) for its "
                        f"{what} port {cfg.port} in slot {cfg.slot}."
                    )
        for cz in self.cz:
            unknown = [
                q for q in (*cz.qubits, *cz.phase_corrections) if q not in self.qubits
            ]
            if unknown:
                raise ValueError(f"CZ {cz.qubits}: unknown qubits {unknown}.")
            for component in cz.components:
                self.flux_for(component.flux_line)
        return self

    def flux_for(self, name: str) -> FluxConfig:
        if name in self.flux_lines:
            return self.flux_lines[name]
        if name in self.qubits and self.qubits[name].flux is not None:
            return self.qubits[name].flux
        raise ValueError(f"No physical flux line defined for {name!r}")

    def cz_for(self, a: str, b: str) -> CZConfig:
        for cz in self.cz:
            if set(cz.qubits) == {a, b}:
                return cz
        raise ValueError(f"No CZ calibrated between qubits {a} and {b}; supply a calibrated two-qubit gate before executing this circuit.")

    @classmethod
    def load(cls, path: str | Path) -> PlatformConfig:
        return cls.model_validate(json.loads(Path(path).read_text()))
