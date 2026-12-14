"""Retain vendor I/Q bins for explicit single-shot readout calibration.

Uses the normal backend execution path. Does not change calibration, thresholds,
waveforms or feedback implementation. No instruments are opened at import time.
"""
from copy import deepcopy
import json
import time

import numpy as np
from qblox_backend.hardware import HardwareRunner

SHOTS = 1000


class CaptureReadout(HardwareRunner):
    def execute(self, compiled, timeout=None, before_start=None):
        def settle(cluster, program):
            # Allow relaxation after configuration/bias restoration, including shot 0.
            # The pinned source requests 200 us of relaxation between shots.
            time.sleep(0.05)
            if before_start is not None:
                before_start(cluster, program)
        return super().execute(compiled, timeout=timeout, before_start=settle)

    def _results(self, compiled, minutes):
        result = super()._results(compiled, minutes)
        self.raw_bins = {}
        for resource, (slot, index) in compiled.readout.items():
            # Retrieve the same acquisition a second time; this does NOT execute it again.
            data = self.cluster.get_acquisitions(slot, index)
            for event in compiled.schedule.events:
                if event.emitter == resource:
                    self.raw_bins[f"e{event.id}"] = {
                        "slot": slot,
                        "sequencer": index,
                        "register": list(event.bit),
                        "bins": deepcopy(data[f"e{event.id}"]["acquisition"]["bins"]),
                    }
        return result


class SessionCaptureReadout(CaptureReadout):
    """Keep one Cluster configuration epoch across reference and circuit batches.

    The first batch performs the normal reset. Later batches reprogram the
    required sequencers without resetting the Cluster, which preserves the IQ
    reference used by the in-memory discriminator. Use only with exclusive
    instrument ownership and close the session when finished.
    """

    def __init__(self, config):
        super().__init__(config)
        self._configured_once = False
        self._session_open = True

    def configure(self, compiled):
        if not self._configured_once:
            super().configure(compiled)
            self._configured_once = True
            return
        cluster = self.cluster
        modules = {module.slot_idx: module for module in cluster.modules}
        for slot in compiled.modules:
            module = modules.get(slot)
            if module is None or not module.present():
                raise RuntimeError(f"Configured Qblox module is absent in slot {slot}")
            kind = self.config.modules[slot].kind
            if not (module.is_qrc_type if kind == "qrc" else
                    module.is_qcm_type and not module.is_rf_type):
                raise RuntimeError(f"Slot {slot} does not contain the configured {kind.upper()} module")
        cluster.clear_router()
        # The previous batch has stopped. Disconnect its paths before loading
        # a circuit with a different set of drive and readout sequencers.
        for slot in self.config.modules:
            module = modules[slot]
            module.disconnect_outputs()
            if module.is_qrc_type:
                module.disconnect_inputs()
            for sequencer in module.sequencers:
                sequencer.sync_en(False)
        for slot in sorted(compiled.modules, key=lambda s: self.config.modules[s].kind != "qcm"):
            self._apply_settings(modules[slot], compiled.modules[slot])
        for seq in compiled.sequencers:
            sequencer = modules[seq.slot].sequencers[seq.index]
            if seq.resource[0] == "readout":
                modules[seq.slot].delete_acquisition_data(seq.index, all=True)
            sequencer.connect_sequencer(seq.connection)
            for name, value in seq.settings.items():
                sequencer.parameters[name].set(value)
            sequencer.sequence(seq.sequence)
        self._execution_touched = True

    def close(self):
        if not self._session_open:
            super().close()

    def finish(self):
        self._session_open = False
        self.close()


def _json_default(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def capture_circuit(circuit, name, *, backend, shots=SHOTS, logical_qubit=0):
    # Diagnostic-only runner extension: normal execution plus readout retention.
    # The package's source and existing runner remain unchanged.
    capture = (backend._runner if isinstance(backend._runner, SessionCaptureReadout)
               else CaptureReadout(backend.configuration))
    backend._runner = capture
    physical_qubit = backend.physical_qubits[logical_qubit]
    print(f"\nDiagnostic: {name}; physical {physical_qubit}; {shots} shots; target=cluster", flush=True)
    print("\nCircuit:\n" + circuit.to_qasm3(), flush=True)
    backend._ssro_capture = True
    try:
        result = backend.execute_circuit(circuit, nshots=shots)
    finally:
        backend._ssro_capture = False
    print("\nFinal counts:", result.frequencies(), flush=True)
    print("\nMeasurement registers:", result.register_frequencies(), flush=True)
    ro = backend.configuration.qubits[physical_qubit].readout
    for event, record in capture.raw_bins.items():
        integration = record["bins"]["integration"]
        print(f"\n{event} SDK integrated I/Q summary (not divided by integration length):", flush=True)
        for path, values in integration.items():
            values = np.asarray(values, dtype=float)
            print(f"  {path}: mean={values.mean():.9g}, std={values.std():.9g}, min={values.min():.9g}, max={values.max():.9g}", flush=True)
    payload = {
        "diagnostic": name, "target": "cluster", "physical_qubit": physical_qubit,
        "shots": result.nshots,
        "counts": dict(result.frequencies()),
        "qasm3": result.prepared.qasm3,
        "initial_settling_seconds": 0.05,
        "relaxation_ns_between_shots": backend.configuration.timing.relaxation_time,
        "integration_length_ns": ro.integration_length,
        "configured_rotation_degrees": float(np.degrees(ro.rotation)),
        "configured_normalized_threshold": ro.threshold,
        "instrument_threshold_argument": ro.threshold * ro.integration_length,
        "sequencers": [
            {"resource": list(s.resource), "slot": s.slot, "index": s.index,
             "settings": s.settings, "program": s.program}
            for s in result.prepared.compiled.sequencers
        ],
        "acquisitions": capture.raw_bins,
    }
    # Full per-shot I/Q, threshold bits and averaging counts live in the Slurm .out.
    print("\nQBLOX_DIAGNOSTIC_RESULT=" + json.dumps(payload, default=_json_default, allow_nan=False), flush=True)
    return payload
