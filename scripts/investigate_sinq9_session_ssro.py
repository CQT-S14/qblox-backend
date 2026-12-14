"""Reserved SSRO fit and verification in one QRC session, without CZ."""

import argparse
from pathlib import Path

import qibo

from qblox_backend.calibration.readout import (
    assess_verification,
    fit_discriminator,
)
from investigate_sinq9_readout import (
    DynamicNoResetRunner,
    one_acquisition,
    readout_circuit,
    save_record,
)
from validate_sinq9_pairs import ROOT, branch_guard, slurm_guard


def payload(entry):
    return {"acquisitions": {"e0": {"bins": entry["raw_bins"]}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q2", "q3", "q4"), default="q3")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    branch_guard()
    job_id, reservation = slurm_guard() if args.run else (None, None)
    qibo.set_backend(
        "qblox-backend", configuration_path=ROOT / "configs/qibolab",
        physical_qubits=(args.qubit,), target="cluster" if args.run else "emulator",
    )
    backend = qibo.get_backend()
    for shots in (2000, 1000):
        for x_count in (0, 1):
            backend.prepare_circuit(readout_circuit(x_count),
                                    nshots=shots, preflight=True)
    if not args.run:
        print(f"SINQ9_SESSION_SSRO_OFFLINE_READY={args.qubit}", flush=True)
        return

    from qblox_instruments import Cluster

    cluster = Cluster(backend.configuration.name,
                      identifier=backend.configuration.address)
    runner = DynamicNoResetRunner(backend.configuration, cluster)
    path = ROOT.parent / "offline_checks" / f"sinq9_session_ssro_{job_id}.json"
    record = {"job_id": job_id, "reservation": reservation,
              "qubit": args.qubit, "reset_count": 1,
              "references": [], "calibration": None, "verification": None}
    save_record(record, path)
    try:
        for index, (stage, x_count, shots) in enumerate((
            ("fit", 0, 2000), ("fit", 1, 2000),
            ("verify", 0, 1000), ("verify", 1, 1000),
        )):
            slurm_guard()
            entry = one_acquisition(backend, args.qubit, x_count, shots, index,
                                    runner=runner)
            entry["stage"] = stage
            record["references"].append(entry)
            save_record(record, path)
            print(f"SINQ9_SESSION_SSRO_REFERENCE={stage}:{x_count}:{entry['mean_iq']}",
                  flush=True)
            if index == 1:
                ground, excited = record["references"][:2]
                from qblox_backend.calibration.readout import iq_from
                calibration = fit_discriminator(iq_from(payload(ground))[0],
                                                iq_from(payload(excited))[0])
                record["calibration"] = calibration
                backend.set_readout_discriminator(
                    args.qubit, rotation_degrees=calibration["rotation_degrees"],
                    integrated_threshold=calibration["integrated_threshold"],
                )
                save_record(record, path)
                print("SINQ9_SESSION_SSRO_FIT=" + str({
                    key: calibration[key] for key in (
                        "separation_sigma", "ground_excited_cloud_fraction",
                        "x_excited_cloud_fraction")}), flush=True)
        ground_check, x_check = record["references"][2:]
        report = assess_verification(payload(ground_check), payload(x_check),
                                     record["calibration"])
        record["verification"] = report
        save_record(record, path)
        print("SINQ9_SESSION_SSRO_VERIFY=" + str({
            key: report[key] for key in (
                "ground_reference_zero_fraction", "x_reference_one_fraction",
                "passed")}), flush=True)
        if not report["passed"]:
            raise RuntimeError("Same-session SSRO verification failed")
    finally:
        cluster.close()
    print(f"SINQ9_SESSION_SSRO_COMPLETE={path}", flush=True)


if __name__ == "__main__":
    main()
