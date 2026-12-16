"""Isolate QiboLab's 280 ns QRC/QCM output alignment for q3-q4 CZ."""

import argparse
import json

import qibo
from qibo import Circuit, gates

from qblox_backend.calibration import calibrate_readout
from qblox_backend.calibration.acquisition import SessionCaptureReadout, capture_circuit
from qblox_backend.calibration.readout import assess_verification, reference_circuit
from qblox_backend.pipeline import _preflight
from validate_sinq9_pairs import CONFIG, PLACEMENT, ROOT, branch_guard, slurm_guard


QRC_DELAY_NS = 280  # installed QiboLab: (110 + 340) ns QCM - 170 ns QRC


def align_qrc_qcm(compiled, config):
    """Shift QRC operations per shot and pad QCM tails to keep equal shot length."""
    if not any(seq.resource[0] == "flux" for seq in compiled.sequencers):
        return False
    for seq in compiled.sequencers:
        lines = seq.program.splitlines()
        if lines.count("shot:") != 1:
            raise RuntimeError(f"Unexpected shot loop for {seq.resource}")
        start = lines.index("shot:")
        if config.modules[seq.slot].kind == "qrc":
            positions = [i for i in range(start + 1, len(lines))
                         if lines[i].strip().startswith("upd_param 4")]
            if len(positions) != 1:
                raise RuntimeError(f"Unexpected QRC update point for {seq.resource}")
            lines.insert(positions[0] + 1, f"    wait {QRC_DELAY_NS}                      # QRC/QCM output alignment")
        else:
            positions = [i for i in range(start + 1, len(lines))
                         if lines[i].strip().startswith("add R1, 1, R1")]
            if len(positions) != 1:
                raise RuntimeError(f"Unexpected QCM shot end for {seq.resource}")
            lines.insert(positions[0], f"    wait {QRC_DELAY_NS}                      # equal shot period")
        seq.program = "\n".join(lines) + "\n"
    compiled.shot_duration += QRC_DELAY_NS
    return True


def trial(control, target, prepared_control, use_cz, nqubits=3):
    circuit = Circuit(nqubits)
    if prepared_control:
        circuit.add(gates.X(control))
    circuit.add(gates.H(target))
    if use_cz:
        circuit.add(gates.CZ(control, target))
    circuit.add(gates.H(target))
    circuit.add(gates.M(control, register_name="control"))
    circuit.add(gates.M(target, register_name="target"))
    return circuit


class AlignedSession(SessionCaptureReadout):
    def configure(self, compiled):
        aligned = align_qrc_qcm(compiled, self.config)
        if aligned:
            print("SINQ9_CZ_LATENCY_ALIGNMENT_NS=280", flush=True)
        super().configure(compiled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
    qibo.set_backend("qblox-backend", configuration_path=CONFIG,
                     physical_qubits=PLACEMENT,
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    planned = [(f"q3_to_q4_c{control}_{'cz' if use_cz else 'reference'}",
                control, use_cz, trial(0, 1, control, use_cz))
               for control in (0, 1) for use_cz in (False, True)]
    for label, _, _, circuit in planned:
        compiled = backend.prepare_circuit(circuit, nshots=1000, preflight=False).compiled
        align_qrc_qcm(compiled, backend.configuration)
        _preflight(backend.configuration, compiled)
        print(f"SINQ9_CZ_LATENCY_PREFLIGHT={label}", flush=True)
    if not args.run:
        print("SINQ9_CZ_LATENCY_OFFLINE_READY", flush=True)
        return

    previous = backend._runner
    runner = AlignedSession(backend.configuration)
    backend._runner = runner
    try:
        ssro = calibrate_readout(backend, reference_shots=2000,
                                 verification_shots=1000,
                                 physical_qubits=("q3", "q4"))
        for logical, physical in ((0, "q3"), (1, "q4")):
            slurm_guard()
            ground = capture_circuit(reference_circuit(3, logical),
                                     f"latency_{physical}_ground_recheck",
                                     backend=backend, shots=1000,
                                     logical_qubit=logical)
            excited = capture_circuit(reference_circuit(3, logical, True),
                                      f"latency_{physical}_x_recheck",
                                      backend=backend, shots=1000,
                                      logical_qubit=logical)
            check = assess_verification(ground, excited,
                                        ssro[physical]["calibration"])
            print("SINQ9_CZ_LATENCY_SSRO=" + json.dumps({"qubit": physical,
                                                         "passed": check["passed"]}), flush=True)
            if not check["passed"]:
                raise RuntimeError(f"Readout changed before aligned CZ control: {physical}")
        for label, control, use_cz, circuit in planned:
            slurm_guard()
            result = circuit(nshots=1000)
            counts = result.register_frequencies()
            report = {"label": label, "control": control, "cz": use_cz,
                      "control_counts": dict(counts["control"]),
                      "target_counts": dict(counts["target"]),
                      "target_one_fraction": counts["target"].get("1", 0) / result.nshots}
            print("SINQ9_CZ_LATENCY_RESULT=" + json.dumps(report), flush=True)
    finally:
        backend._verified_readout.clear()
        backend._runner = previous
        runner.finish()


if __name__ == "__main__":
    main()
