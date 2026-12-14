"""Reserved q3 Ramsey baseline with and without q4 measurement/feedback wait."""

import argparse
import json
from collections import Counter

import qibo
from qibo import Circuit, gates
from qblox_compiler import q1, qasm
from qblox_compiler.schedule import schedule

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.pipeline import _preflight
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


BARRIER_QASM = """OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
bit feedback;
bit target;
h q[0];
h q[1];
feedback = measure q[1];
barrier q[0], q[1];
rz(0.001) q[0];
h q[0];
target = measure q[0];
"""


def barrier_program(backend):
    parsed = qasm.parse(BARRIER_QASM)
    scheduled = schedule(backend.configuration, parsed, list(backend.physical_qubits))
    return q1.generate(backend.configuration, scheduled, 1000)


def short_ramsey():
    c = Circuit(2)
    c.add(gates.H(0))
    # A tiny virtual Z keeps the two calibrated H pulses distinct in compilation.
    c.add(gates.RZ(0, 0.001))
    c.add(gates.H(0))
    c.add(gates.M(0, register_name="target"))
    return c


def feedback_wait_ramsey():
    c = Circuit(2)
    c.add(gates.H(0))
    c.add(gates.H(1))
    feedback = c.add(gates.M(1, collapse=True, register_name="feedback"))
    # Negligible phase, but the condition forces q3 to await q4's result.
    c.add(gates.IfElse(feedback.is_one(), then_do=gates.RZ(0, 0.001)))
    c.add(gates.H(0))
    c.add(gates.M(0, register_name="target"))
    return c


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
    qibo.set_backend("qblox-backend", configuration_path=ROOT / "configs/qibolab",
                     physical_qubits=("q3", "q4"),
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    circuits = (("short", short_ramsey()), ("feedback_wait", feedback_wait_ramsey()))
    for _, c in circuits:
        backend.prepare_circuit(c, nshots=1000, preflight=True)
    _preflight(backend.configuration, barrier_program(backend))
    if not args.run:
        print("SINQ9_RAMSEY_OFFLINE_READY", flush=True)
        return
    with stable_readout_session(backend):
        calibrate_readout(backend, reference_shots=2000, verification_shots=1000)
        for label, c in circuits:
            slurm_guard()
            result = c(nshots=1000)
            counts = result.register_frequencies()
            payload = {"label": label, "shots": result.nshots,
                       "target_counts": dict(counts["target"]),
                       "target_one_fraction": counts["target"].get("1", 0) / result.nshots}
            if label == "feedback_wait":
                payload["joint_counts"] = dict(result.joint_frequencies(
                    registers=("feedback", "target")))
            print("SINQ9_RAMSEY_RESULT=" + json.dumps(payload), flush=True)
        slurm_guard()
        compiled = barrier_program(backend)
        result = backend._runner.execute(compiled)
        columns = {event.bit: index for index, event in enumerate(compiled.schedule.events)}
        feedback = result.events[:, columns[("feedback", 0)]]
        target = result.events[:, columns[("target", 0)]]
        if set(feedback) - {0, 1} or set(target) - {0, 1}:
            raise RuntimeError("Invalid thresholded bits in barrier control")
        joint = Counter(f"{f} {t}" for f, t in zip(feedback, target))
        print("SINQ9_RAMSEY_RESULT=" + json.dumps({
            "label": "measurement_barrier", "shots": len(target),
            "target_one_fraction": float(target.mean()),
            "joint_counts": dict(joint),
        }), flush=True)


if __name__ == "__main__":
    main()
