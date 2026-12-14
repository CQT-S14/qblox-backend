"""Reserved, readout-only investigation of sinq9 q2/q3/q4 reference instability.

The default offline mode compiles and dummy-assembles every reference. Hardware
mode runs separate acquisitions through the normal resetting runner and records
raw I/Q plus instrument setting readbacks. It never runs a CZ pulse, changes the
source calibration, or marks readout verified for notebook execution.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import time

import numpy as np
import qibo
from qibo import Circuit, gates

from qblox_backend.calibration.acquisition import CaptureReadout
from qblox_backend.calibration.readout import reference_circuit
from qblox_compiler.q1 import _module_settings
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


PATTERNS = {"no_x": (0, 0, 0, 0),
            "alternating": (0, 1, 0, 1),
            "double_x": (0, 2, 0, 2),
            "parity": (0, 1, 2, 0, 1, 2)}


def readout_circuit(x_count):
    if x_count in (0, 1):
        return reference_circuit(1, 0, bool(x_count))
    if x_count != 2:
        raise ValueError("Only zero, one, or two X pulses are supported")
    circuit = Circuit(1)
    circuit.add(gates.X(0))
    # A virtual Z between the two X gates preserves basis-state populations,
    # while preventing the compiler from cancelling adjacent X gates. This
    # diagnostic tests the effect of an active drive sequencer and two pulses.
    circuit.add(gates.RZ(0, 0.3))
    circuit.add(gates.X(0))
    circuit.add(gates.M(0, register_name="measurement"))
    return circuit


def serializable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [serializable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): serializable(item) for key, item in value.items()}
    return str(value)


def settings_readback(cluster, compiled, config):
    """Read each setting this program applied, while the Cluster is connected."""
    modules = {module.slot_idx: module for module in cluster.modules}
    module_values = {}
    for slot, settings in compiled.modules.items():
        module = modules[slot]
        module_values[str(slot)] = {
            name: serializable(module.parameters[name].get())
            for name in settings
        }
    # The normal compiler configures only active QRCs. QiboLab's platform
    # configuration includes inactive QRCs too, so record their post-reset state
    # without changing it. This can expose a configuration difference.
    inactive_qrc = {}
    for slot, model in config.modules.items():
        if model.kind != "qrc" or slot in compiled.modules:
            continue
        settings = _module_settings(config, {slot})[slot]
        module = modules[slot]
        inactive_qrc[str(slot)] = {
            name: serializable(module.parameters[name].get())
            for name in settings
        }
    sequencer_values = {}
    for seq in compiled.sequencers:
        sequencer = modules[seq.slot].sequencers[seq.index]
        key = f"{seq.resource[0]}:{seq.resource[1]}:{seq.resource[2]}"
        sequencer_values[key] = {
            "slot": seq.slot, "index": seq.index, "connection": seq.connection,
            "readback": {name: serializable(sequencer.parameters[name].get())
                         for name in seq.settings},
        }
    return {"modules": module_values, "inactive_qrc": inactive_qrc,
            "sequencers": sequencer_values}


class InspectRunner(CaptureReadout):
    """The normal reset/configure/execute path with read-only setting snapshots."""

    def configure(self, compiled):
        super().configure(compiled)
        self.after_configure = settings_readback(self.cluster, compiled, self.config)

    def _results(self, compiled, minutes):
        result = super()._results(compiled, minutes)
        self.after_execution = settings_readback(self.cluster, compiled, self.config)
        return result


class HeldNoXRunner(InspectRunner):
    """Repeat one identical no-X program without a second Cluster reset/upload.

    The externally owned connection is closed by the caller after all batches.
    Before each restart, clear acquisition *data* so old bins cannot masquerade
    as fresh measurements. This is diagnostic-only and never used by notebooks.
    """

    def __init__(self, config, cluster):
        super().__init__(config, cluster)
        self._program_identity = None

    def configure(self, compiled):
        identity = json.dumps({
            "shots": compiled.nshots,
            "sequencers": [(s.slot, s.index, s.connection, s.sequence, s.settings)
                           for s in compiled.sequencers],
            "modules": compiled.modules,
        }, sort_keys=True, default=serializable)
        if self._program_identity is None:
            super().configure(compiled)
            self._program_identity = identity
            return
        if identity != self._program_identity:
            raise RuntimeError("Held mode requires the exact same no-X program each time")
        modules = {module.slot_idx: module for module in self.cluster.modules}
        for seq in compiled.sequencers:
            modules[seq.slot].delete_acquisition_data(seq.index, all=True)
        self._execution_touched = True
        self.after_configure = settings_readback(self.cluster, compiled, self.config)


class ReconfigureNoResetRunner(HeldNoXRunner):
    """Reapply the identical no-X program without a full Cluster reset."""

    def configure(self, compiled):
        first = self._program_identity is None
        super().configure(compiled)
        if first:
            return
        cluster = self.cluster
        cluster.clear_router()
        modules = {module.slot_idx: module for module in cluster.modules}
        for slot in sorted(compiled.modules,
                           key=lambda s: self.config.modules[s].kind != "qcm"):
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
        self.after_configure = settings_readback(cluster, compiled, self.config)


class DynamicNoResetRunner(InspectRunner):
    """Reprogram different no-X/X references without resetting the Cluster."""

    def __init__(self, config, cluster):
        super().__init__(config, cluster)
        self._configured_once = False

    def configure(self, compiled):
        if not self._configured_once:
            super().configure(compiled)
            self._configured_once = True
            return
        cluster = self.cluster
        cluster.clear_router()
        modules = {module.slot_idx: module for module in cluster.modules}
        # Previous drive sequencers must be disconnected and desynchronized
        # before switching back to a readout-only circuit.
        for slot, model in self.config.modules.items():
            module = modules[slot]
            module.disconnect_outputs()
            if module.is_qrc_type:
                module.disconnect_inputs()
            for sequencer in module.sequencers:
                sequencer.sync_en(False)
        for slot in sorted(compiled.modules,
                           key=lambda s: self.config.modules[s].kind != "qcm"):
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
        self.after_configure = settings_readback(cluster, compiled, self.config)


# sinq9 QiboLab's actual assign_sequencers result for the pinned sinq9 platform.
# This diagnostic tests allocation only; the production compiler is unchanged.
QIBOLAB_INDICES = {
    ("readout", "q2"): (2, 4), ("drive", "q2"): (5, 11),
    ("readout", "q3"): (5, 2), ("drive", "q3"): (5, 10),
    ("readout", "q4"): (5, 1), ("drive", "q4"): (2, 3),
}


def use_qibolab_indices(compiled):
    for seq in compiled.sequencers:
        slot, index = QIBOLAB_INDICES[(seq.resource[0], seq.resource[1])]
        if seq.slot != slot:
            raise RuntimeError("QiboLab and backend module slots differ")
        seq.index = index
        if seq.resource[0] == "readout":
            compiled.readout[seq.resource] = (slot, index)


class QiboLabIndicesRunner(DynamicNoResetRunner):
    """Keep backend pulses and settings, but use QiboLab's sequencer numbers."""

    def configure(self, compiled):
        use_qibolab_indices(compiled)
        super().configure(compiled)


def use_per_shot_sync(compiled):
    """Move wait_sync into the shot loop, matching QiboLab's Q1ASM structure."""
    for seq in compiled.sequencers:
        lines = seq.program.splitlines()
        outer = [i for i, line in enumerate(lines)
                 if line.strip().startswith("wait_sync 4")]
        if len(outer) != 1 or "shot:" not in lines:
            raise RuntimeError("Unexpected backend Q1ASM; per-shot sync not applied")
        lines.pop(outer[0])
        shot = lines.index("shot:")
        update = next(i for i in range(shot + 1, len(lines))
                      if lines[i].strip().startswith("upd_param 4"))
        lines.insert(update + 1, "    wait_sync 4                     # per-shot sync control")
        seq.program = "\n".join(lines) + "\n"
    compiled.shot_duration += 4


class PerShotSyncRunner(DynamicNoResetRunner):
    """Keep backend allocation/settings, but synchronize every shot."""

    def configure(self, compiled):
        use_per_shot_sync(compiled)
        super().configure(compiled)


def remove_qrc_drive_delay_compensation(compiled, config):
    """Match installed QiboLab QRC module settings for this one test."""
    for slot, settings in compiled.modules.items():
        if config.modules[slot].kind != "qrc":
            continue
        for name in list(settings):
            if name.startswith("out") and ("_fir_config" in name or "_exp" in name and name.endswith("_config")):
                del settings[name]


class NoDriveDelayRunner(DynamicNoResetRunner):
    """Use the backend pulse without QRC output filter delay compensation."""

    def configure(self, compiled):
        remove_qrc_drive_delay_compensation(compiled, self.config)
        super().configure(compiled)


class NoDelayQiboLabIndicesRunner(DynamicNoResetRunner):
    """Combine proven QRC filter omission with QiboLab's fixed assignment."""

    def configure(self, compiled):
        remove_qrc_drive_delay_compensation(compiled, self.config)
        use_qibolab_indices(compiled)
        super().configure(compiled)


def use_current_qibolab_qcm_offsets(compiled, config):
    """Correct the legacy 2.5/sqrt(2) scale to installed QiboLab's 2.5."""
    for slot, settings in compiled.modules.items():
        if config.modules[slot].kind == "qcm":
            for name in settings:
                if name.startswith("out") and name.endswith("_offset"):
                    settings[name] *= math.sqrt(2)


class CurrentQiboLabSettingsRunner(DynamicNoResetRunner):
    """Test both observed config differences, without changing source files."""

    def configure(self, compiled):
        remove_qrc_drive_delay_compensation(compiled, self.config)
        use_current_qibolab_qcm_offsets(compiled, self.config)
        super().configure(compiled)


def save_record(record, path):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(record, indent=2, default=serializable,
                                    allow_nan=False) + "\n")
    temporary.replace(path)


def one_acquisition(backend, physical, x_count, shots, index, runner=None):
    circuit = readout_circuit(x_count)
    runner = runner or InspectRunner(backend.configuration)
    backend._runner = runner
    backend._ssro_capture = True
    try:
        result = backend.execute_circuit(circuit, nshots=shots)
    finally:
        backend._ssro_capture = False
    compiled = result.prepared.compiled
    bins = runner.raw_bins["e0"]["bins"]
    iq = np.column_stack((bins["integration"]["path0"], bins["integration"]["path1"]))
    if iq.shape != (shots, 2) or not np.isfinite(iq).all():
        raise RuntimeError(f"Invalid I/Q in acquisition {index}")
    programs = []
    for seq in compiled.sequencers:
        programs.append({
            "resource": seq.resource, "slot": seq.slot, "index": seq.index,
            "connection": seq.connection, "settings_requested": seq.settings,
            "q1asm": seq.program,
            "waveform_sha256": hashlib.sha256(
                json.dumps(seq.waveforms, sort_keys=True).encode()
            ).hexdigest(),
        })
    return {
        "index": index, "physical_qubit": physical, "x_count": x_count,
        "x_requested": bool(x_count),
        "shots": shots, "qasm3": result.prepared.qasm3,
        "compiled_module_settings": compiled.modules,
        "programs": programs,
        "settings_after_configure": runner.after_configure,
        "settings_after_execution": runner.after_execution,
        "raw_bins": bins,
        "mean_iq": iq.mean(axis=0).tolist(),
        "std_iq": iq.std(axis=0, ddof=1).tolist(),
        "first_half_mean_iq": iq[:shots // 2].mean(axis=0).tolist(),
        "last_half_mean_iq": iq[shots // 2:].mean(axis=0).tolist(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q2", "q3", "q4"), default="q3")
    parser.add_argument("--pattern", choices=PATTERNS, default="no_x")
    parser.add_argument("--mode", choices=("reset", "reset_same_connection",
                                           "held", "reconfigure", "dynamic_no_reset",
                                           "qibolab_indices", "per_shot_sync",
                                           "no_drive_delay", "no_delay_qibolab_indices",
                                           "current_qibolab_settings"),
                        default="reset")
    parser.add_argument("--shots", type=int, default=1000)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if not 100 <= args.shots <= 5000:
        parser.error("shots must be between 100 and 5000")
    if args.mode in ("held", "reconfigure", "reset_same_connection") and args.pattern != "no_x":
        parser.error("connection-control modes require repeated identical no-X circuits")
    branch_guard()
    job_id, reservation = slurm_guard() if args.run else (None, None)
    qibo.set_backend(
        "qblox-backend", configuration_path=ROOT / "configs/qibolab",
        physical_qubits=(args.qubit,), target="cluster" if args.run else "emulator",
    )
    backend = qibo.get_backend()
    pattern = PATTERNS[args.pattern]
    for x_count in set(pattern):
        prepared = backend.prepare_circuit(readout_circuit(x_count),
                                           nshots=args.shots, preflight=True)
        if args.mode == "qibolab_indices":
            from qblox_backend.pipeline import _preflight
            use_qibolab_indices(prepared.compiled)
            _preflight(backend.configuration, prepared.compiled)
        elif args.mode == "per_shot_sync":
            from qblox_backend.pipeline import _preflight
            use_per_shot_sync(prepared.compiled)
            _preflight(backend.configuration, prepared.compiled)
        elif args.mode == "no_drive_delay":
            from qblox_backend.pipeline import _preflight
            remove_qrc_drive_delay_compensation(prepared.compiled, backend.configuration)
            _preflight(backend.configuration, prepared.compiled)
        elif args.mode == "no_delay_qibolab_indices":
            from qblox_backend.pipeline import _preflight
            remove_qrc_drive_delay_compensation(prepared.compiled, backend.configuration)
            use_qibolab_indices(prepared.compiled)
            _preflight(backend.configuration, prepared.compiled)
        elif args.mode == "current_qibolab_settings":
            from qblox_backend.pipeline import _preflight
            remove_qrc_drive_delay_compensation(prepared.compiled, backend.configuration)
            use_current_qibolab_qcm_offsets(prepared.compiled, backend.configuration)
            _preflight(backend.configuration, prepared.compiled)
    if not args.run:
        print(f"SINQ9_INVESTIGATION_OFFLINE_READY={args.qubit}:{args.pattern}:{args.mode}", flush=True)
        return

    path = ROOT.parent / "offline_checks" / f"sinq9_readout_investigation_{job_id}.json"
    record = {"schema": 1, "purpose": "distinguish readout/configuration drift from X drive failure",
              "job_id": job_id, "reservation": reservation, "qubit": args.qubit,
              "pattern": args.pattern, "shots_per_acquisition": args.shots,
              "runner": args.mode,
              "acquisitions": []}
    save_record(record, path)
    cluster = None
    try:
        if args.mode != "reset":
            from qblox_instruments import Cluster
            cluster = Cluster(backend.configuration.name,
                              identifier=backend.configuration.address)
            runner_type = {"held": HeldNoXRunner,
                           "reconfigure": ReconfigureNoResetRunner,
                           "reset_same_connection": InspectRunner,
                           "dynamic_no_reset": DynamicNoResetRunner,
                           "qibolab_indices": QiboLabIndicesRunner,
                           "per_shot_sync": PerShotSyncRunner,
                           "no_drive_delay": NoDriveDelayRunner,
                           "no_delay_qibolab_indices": NoDelayQiboLabIndicesRunner,
                           "current_qibolab_settings": CurrentQiboLabSettingsRunner}[args.mode]
            held_runner = runner_type(backend.configuration, cluster)
        else:
            held_runner = None
        for index, x_count in enumerate(pattern):
            slurm_guard()
            start = time.time()
            entry = one_acquisition(backend, args.qubit, x_count, args.shots, index,
                                    runner=held_runner)
            entry["elapsed_seconds"] = time.time() - start
            record["acquisitions"].append(entry)
            save_record(record, path)
            print("SINQ9_INVESTIGATION_ACQUISITION=" + json.dumps({
                "index": index, "qubit": args.qubit, "x_count": x_count,
                "mean_iq": entry["mean_iq"], "std_iq": entry["std_iq"],
                "elapsed_seconds": entry["elapsed_seconds"],
            }, allow_nan=False), flush=True)
    finally:
        if cluster is not None:
            cluster.close()
    print(f"SINQ9_INVESTIGATION_COMPLETE={path}", flush=True)


if __name__ == "__main__":
    main()
