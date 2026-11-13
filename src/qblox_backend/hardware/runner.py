"""Execution of compiled programs on a Qblox cluster, through ``qblox-instruments`` only.

qibolab is not involved: the cluster is configured directly with QCoDeS parameters and
the generated sequences, and results are taken from the thresholded acquisition bins.
"""

from __future__ import annotations

import math
import re
import sys
import time
import warnings
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from qblox_compiler import q1, qasm
from qblox_compiler.configuration import PlatformConfig
from qblox_compiler.schedule import schedule

if TYPE_CHECKING:
    from qblox_instruments import Cluster


@dataclass
class Results:
    samples: dict[str, np.ndarray]
    """Final value of every classical register, ``(shots, size)`` arrays (bit 0 first).
    ``-1`` marks invalid bins (e.g. on a dummy cluster without injected data)."""
    events: np.ndarray
    """Outcome of every measurement event (also mid-circuit ones), ``(shots, events)``."""

    def frequencies(self, register: str) -> dict[str, int]:
        """Counts of the bit strings of ``register``, bit 0 first (qibo convention)."""
        out: dict[str, int] = defaultdict(int)
        for row in self.samples[register]:
            out["".join("x" if b < 0 else str(int(b)) for b in row)] += 1
        return dict(out)


class HardwareRunner:
    """Compile and run OpenQASM 3 dynamic circuits on a QRC cluster."""

    def __init__(self, config: PlatformConfig, cluster: Cluster | None = None):
        self.config = config
        self._cluster = cluster
        self._owns_cluster = cluster is None
        self._execution_touched = False

    @property
    def cluster(self) -> Cluster:
        if self._cluster is None:
            from qblox_instruments import Cluster

            if self.config.address is None:
                raise ValueError("No cluster address configured.")
            self._cluster = Cluster(self.config.name, identifier=self.config.address)
        return self._cluster

    # --- compilation -----------------------------------------------------------------

    def compile(
        self, circuit, nshots: int = 1000, qubits: list[str] | None = None
    ) -> q1.CompiledProgram:
        """Compile OpenQASM 3 source, or a qibo ``Circuit`` (exported to OpenQASM 3)."""
        source = circuit if isinstance(circuit, str) else circuit.to_qasm3()
        program = qasm.parse(source)
        return q1.generate(self.config, schedule(self.config, program, qubits), nshots)

    # --- execution -------------------------------------------------------------------

    def configure(self, compiled: q1.CompiledProgram) -> None:
        cluster = self.cluster
        modules = {m.slot_idx: m for m in cluster.modules}
        # Validate expected module kinds before changing the instrument state.
        for slot in compiled.modules:
            module = modules.get(slot)
            if module is None or not module.present():
                raise RuntimeError(f"Configured Qblox module is absent in slot {slot}")
            kind = self.config.modules[slot].kind
            matches = module.is_qrc_type if kind == "qrc" else (module.is_qcm_type and not module.is_rf_type)
            if not matches:
                raise RuntimeError(f"Slot {slot} does not contain the configured {kind.upper()} module")
        self._execution_touched = True
        cluster.reset()
        cluster.clear_router()
        if self.config.reference_source is not None:
            cluster.reference_source(self.config.reference_source)
        # Restore all standing DC biases first, including inactive coupler modules.
        for slot in sorted(compiled.modules, key=lambda s: self.config.modules[s].kind != "qcm"):
            module = modules[slot]
            module.disconnect_outputs()
            if module.is_qrc_type:
                module.disconnect_inputs()
            for sequencer in module.sequencers:
                sequencer.sync_en(False)
            self._apply_settings(module, compiled.modules[slot])
        for seq in compiled.sequencers:
            sequencer = modules[seq.slot].sequencers[seq.index]
            sequencer.connect_sequencer(seq.connection)
            for name, value in seq.settings.items():
                sequencer.parameters[name].set(value)
            sequencer.sequence(seq.sequence)

    @staticmethod
    def _apply_settings(module, settings):
        # Attenuate QRC inputs before changing their shared LOs. Use a conservative
        # 20 dB during initialization, then apply the exact configured attenuation.
        inputs = {name: value for name, value in settings.items() if re.fullmatch(r"in[01]_att", name)}
        los = {name: value for name, value in settings.items() if name.endswith("_lo_freq")}
        for name in los:
            match = re.fullmatch(r"out([01])_in[01]_lo_freq", name)
            if match:
                parameter = f"in{match[1]}_att"
                module.parameters[parameter].set(min(inputs.get(parameter, 20.0), 20.0))
        for name, value in los.items():
            module.parameters[name].set(value)
        for name, value in inputs.items():
            module.parameters[name].set(value)
        for name, value in settings.items():
            if name not in los and name not in inputs:
                module.parameters[name].set(value)

    def close(self):
        """Close a connection created by this runner; externally supplied Clusters stay owned by their caller."""
        if self._owns_cluster and self._cluster is not None:
            try:
                self._cluster.close()
            finally:
                self._cluster = None

    def _cleanup(self, compiled):
        cluster = self._cluster
        failures = []
        if cluster is not None:
            for slot in sorted({seq.slot for seq in compiled.sequencers} if self._execution_touched else set()):
                try:
                    cluster.stop_sequencer(slot)
                except Exception as error:
                    failures.append(error)
            try:
                self.close()
            except Exception as error:
                failures.append(error)
        if failures:
            message = "Qblox execution cleanup failed: " + "; ".join(map(str, failures))
            if sys.exception() is not None:
                warnings.warn(message, stacklevel=2)
            else:
                raise RuntimeError(message) from failures[0]

    def execute(self, compiled, timeout=None, before_start=None) -> Results:
        """Configure, execute and retrieve; always stop programs and close owned connections.

        The caller must reserve exclusive use of the Cluster during this operation.
        Static biases remain at their configured operating points after execution.
        """
        self._execution_touched = False
        try:
            return self._execute(compiled, timeout, before_start)
        finally:
            self._cleanup(compiled)

    def _execute(
        self,
        compiled: q1.CompiledProgram,
        timeout: float | None = None,
        before_start: Callable[[Cluster, q1.CompiledProgram], None] | None = None,
    ) -> Results:
        """Run ``compiled`` and collect the results.

        ``timeout`` (in s) defaults to the expected duration plus a minute.
        ``before_start`` is called after the configuration, e.g. to inject dummy data.
        """
        from qblox_instruments import SequencerStatuses

        self.configure(compiled)
        if before_start is not None:
            before_start(self.cluster, compiled)
        cluster = self.cluster
        modules = {m.slot_idx: m for m in cluster.modules}
        for seq in compiled.sequencers:
            modules[seq.slot].arm_sequencer(seq.index)
        for slot in {seq.slot for seq in compiled.sequencers}:
            modules[slot].start_sequencer()
        time.sleep(compiled.duration)
        # qblox-instruments timeouts are in minutes
        minutes = math.ceil(
            (60 + compiled.duration if timeout is None else timeout) / 60
        )
        for seq in compiled.sequencers:
            status = cluster.get_sequencer_status(seq.slot, seq.index, timeout=minutes)
            if status.status is SequencerStatuses.ERROR:
                raise RuntimeError(f"{seq.resource}: {status}")
            if status.status is SequencerStatuses.WARNING:
                warnings.warn(f"{seq.resource}: {status}", stacklevel=2)
        return self._results(compiled, minutes)

    def run(
        self, circuit, nshots: int = 1000, qubits: list[str] | None = None, **kwargs
    ) -> Results:
        return self.execute(self.compile(circuit, nshots, qubits), **kwargs)

    def _results(self, compiled: q1.CompiledProgram, minutes: int) -> Results:
        sched = compiled.schedule
        outcomes = np.full((compiled.nshots, len(sched.events)), -1, dtype=int)
        for resource, (slot, index) in compiled.readout.items():
            if not self.cluster.get_acquisition_status(slot, index, timeout=minutes):
                raise RuntimeError(f"Acquisition did not complete: slot {slot}, sequencer {index}")
            data = self.cluster.get_acquisitions(slot, index)
            for event in sched.events:
                if event.emitter != resource:
                    continue
                bins = np.asarray(
                    data[f"e{event.id}"]["acquisition"]["bins"]["threshold"],
                    dtype=float,
                )
                if bins.shape != (compiled.nshots,):
                    raise RuntimeError(f"Acquisition e{event.id} has {bins.shape} bins; expected {(compiled.nshots,)}")
                valid = ~np.isnan(bins)
                outcomes[valid, event.id] = bins[valid].astype(int)
        samples = {
            reg: np.zeros((compiled.nshots, size), dtype=int)
            for reg, size in sched.public_registers.items()
        }
        for (reg, i), event in sched.final_bits.items():
            if event is not None and reg in samples:
                samples[reg][:, i] = outcomes[:, event]
        return Results(samples, outcomes)
