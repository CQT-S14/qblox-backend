"""Reserved replay of the eligible Qblox conditional-operations notebook circuits."""

import argparse
import json

import qibo
from qibo import Circuit, gates

from qblox_backend.calibration import calibrate_readout, stable_readout_session
from qblox_backend.calibration.acquisition import capture_circuit
from qblox_backend.calibration.readout import assess_verification, reference_circuit
from validate_sinq9_pairs import ROOT, CONFIG, PLACEMENT, branch_guard, slurm_guard


def t_gate_circuit():
    # Qblox-backend_Conditional_Ops.ipynb: t_gate_circuit_source
    c = Circuit(3)
    c.add(gates.H(0))
    c.add(gates.H(1))
    c.add(gates.T(1))
    c.add(gates.CNOT(0, 1))
    feedback = c.add(gates.M(1, collapse=True, register_name="feedback"))
    c.add(gates.IfElse(feedback.is_one(), then_do=gates.S(0)))
    c.add(gates.H(0))
    c.add(gates.M(0, register_name="teleported"))
    c.add(gates.H(2))
    c.add(gates.T(2))
    c.add(gates.H(2))
    c.add(gates.M(2, register_name="local"))
    return c


def quantum_circuit():
    # Qblox-backend_Conditional_Ops.ipynb: quantum_circuit_source
    c = Circuit(3)
    c.add(gates.X(0))
    c.add(gates.H(0))
    c.add(gates.H(2))
    c.add(gates.H(1))
    c.add(gates.CZ(1, 2))
    c.add(gates.CZ(0, 1))
    c.add(gates.H(1))
    c.add(gates.H(0))
    feedback_x = c.add(gates.M(1, collapse=True, register_name="feedback_x"))
    feedback_z = c.add(gates.M(0, collapse=True, register_name="feedback_z"))
    c.add(gates.IfElse(feedback_x.is_one(), then_do=gates.X(2)))
    c.add(gates.IfElse(feedback_z.is_one(), then_do=gates.Z(2)))
    c.add(gates.H(2))
    c.add(gates.M(2, register_name="result"))
    return c


def check_pair_record(job_id, experiment):
    matches = list((ROOT.parent / "offline_checks").glob(f"*pair_validation_{int(job_id)}.json"))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one pair-screen record for job {job_id}; found {len(matches)}")
    path = matches[0]
    record = json.loads(path.read_text())
    if tuple(record["placement"]) != PLACEMENT or set(record["ssro_recheck"]) != set(PLACEMENT):
        raise RuntimeError("Pair screen placement or readout recheck is incomplete")
    if not all(r["passed"] for r in record["ssro_recheck"].values()):
        raise RuntimeError("Pair screen readout verification failed")
    required = ("q3-q4",) if experiment == "tgate" else ("q3-q4", "q4-q9")
    for pair in required:
        a, b = pair.split("-")
        for control, target in ((a, b), (b, a)):
            for prepared, use_cz in ((0, True), (1, False), (1, True)):
                expected = f"{control}_to_{target}_c{prepared}_{'cz' if use_cz else 'reference'}"
                rows = [r for r in record["trials"] if r["label"] == expected]
                if len(rows) != 1:
                    raise RuntimeError(f"Missing pair-screen control: {expected}")
                fraction = rows[0]["target_one_fraction"]
                if (prepared == 0 and use_cz and fraction > .30
                        or prepared == 1 and not use_cz and fraction > .20
                        or prepared == 1 and use_cz and fraction < .60):
                    raise RuntimeError(f"Pair-screen control failed: {expected}")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", choices=("tgate", "quantum"), required=True)
    parser.add_argument("--pair-job", type=int)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    if args.run:
        slurm_guard()
        if args.pair_job is None:
            raise RuntimeError("Hardware mode requires the passing pair-screen job ID")
        print(f"SINQ9_NOTEBOOK_PAIR_SCREEN={check_pair_record(args.pair_job, args.experiment)}",
              flush=True)
    qibo.set_backend("qblox-backend", configuration_path=CONFIG,
                     physical_qubits=PLACEMENT,
                     target="cluster" if args.run else "emulator")
    backend = qibo.get_backend()
    circuit = t_gate_circuit() if args.experiment == "tgate" else quantum_circuit()
    shots = 10_000 if args.experiment == "tgate" else 1_000
    backend.prepare_circuit(circuit, nshots=shots, preflight=True)
    if not args.run:
        print(f"SINQ9_NOTEBOOK_OFFLINE_READY={args.experiment}", flush=True)
        return
    with stable_readout_session(backend):
        ssro = calibrate_readout(backend)
        for logical, physical in enumerate(PLACEMENT):
            slurm_guard()
            ground = capture_circuit(reference_circuit(3, logical),
                                     f"notebook_{physical}_ground_recheck",
                                     backend=backend, shots=1000,
                                     logical_qubit=logical)
            excited = capture_circuit(reference_circuit(3, logical, True),
                                      f"notebook_{physical}_x_recheck",
                                      backend=backend, shots=1000,
                                      logical_qubit=logical)
            check = assess_verification(ground, excited,
                                        ssro[physical]["calibration"])
            print("SINQ9_NOTEBOOK_SSRO_RECHECK=" + json.dumps({
                "physical_qubit": physical, "passed": check["passed"]}), flush=True)
            if not check["passed"]:
                raise RuntimeError(f"Readout drifted before notebook circuit: {physical}")
        slurm_guard()
        result = circuit(nshots=shots)
        registers = (("feedback", "teleported", "local") if args.experiment == "tgate"
                     else ("feedback_x", "feedback_z", "result"))
        payload = {"experiment": args.experiment, "shots": result.nshots,
                   "physical_qubits": list(backend.physical_qubits),
                   "joint_registers": list(registers),
                   "register_counts": {name: dict(counts)
                                       for name, counts in result.register_frequencies().items()},
                   "joint_counts": dict(result.joint_frequencies(registers=registers)),
                   "final_counts": dict(result.frequencies())}
        print("QBLOX_NOTEBOOK_RESULT=" + json.dumps(payload), flush=True)


if __name__ == "__main__":
    main()
