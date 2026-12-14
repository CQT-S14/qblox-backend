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


def _json_default(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def capture_circuit(circuit, name, *, backend, shots=SHOTS, logical_qubit=0):
    # Diagnostic-only runner extension: normal execution plus readout retention.
    # The package's source and existing runner remain unchanged.
    capture = CaptureReadout(backend.configuration)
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
