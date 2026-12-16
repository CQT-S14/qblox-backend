"""Reserved QiboLab no-X/X control using the shared, pinned sinq9 platform.

This comparison uses the existing QiboLab installation only for diagnosis.
It does not change the backend environment or the platform calibration files.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import numpy as np
from qibolab import AcquisitionType, create_platform


ROOT = Path(__file__).resolve().parents[1]
PLATFORM_DIR = Path("/mnt/scratch/qibolab_platforms_nqch")
EXPECTED = {
    "platform.py": "cc61d67225944da343dc8203afa14956ea094e1a381bc3e57f69985e63c7ebdd",
    "parameters.json": "e003a0eb49475aad793292b0ac1dcc16c0b2029af20ac98a6c2562626de3522e",
    "calibration.json": "383b8fbe587365902c1764bd0fc8b01298fb10d4818223e4c7fc5aef8d4ced3c",
}


def guard(run):
    branch = subprocess.check_output(
        ["git", "-C", str(ROOT), "branch", "--show-current"], text=True
    ).strip()
    if branch not in ("eo-2qgates-paul-calibration", "cz-fix"):
        raise RuntimeError(f"Wrong branch: {branch}")
    if Path(os.environ.get("QIBOLAB_PLATFORMS", "")) != PLATFORM_DIR:
        raise RuntimeError(f"QIBOLAB_PLATFORMS must be {PLATFORM_DIR}")
    for name, expected in EXPECTED.items():
        actual = hashlib.sha256((PLATFORM_DIR / "sinq9" / name).read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Shared {name} has changed; comparison needs review")
    if not run:
        return None
    job_id = os.environ.get("SLURM_JOB_ID", "")
    reservation = os.environ.get("SINQ9_RESERVATION", "")
    if not job_id.isdecimal() or not re.fullmatch(r"[A-Za-z0-9_.-]+", reservation):
        raise RuntimeError("Hardware requires a reserved Slurm job")
    job = subprocess.check_output(["scontrol", "show", "job", "-o", job_id], text=True)
    fields = set(job.split())
    if (f"Reservation={reservation}" not in fields
            and f"ReservationName={reservation}" not in fields) or "NodeList=nqch-login" not in fields:
        raise RuntimeError("Job is not reserved on nqch-login")
    jobs = subprocess.check_output(
        ["squeue", "-h", "-w", "nqch-login", "-t", "R", "-o", "%i"], text=True
    ).split()
    if jobs != [job_id]:
        raise RuntimeError(f"Unexpected concurrent jobs: {jobs}")
    return job_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qubit", choices=("q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9"), default="q3")
    parser.add_argument("--pattern", choices=("no_x_x", "no_x_no_x",
                                              "single_x", "single_no_x"),
                        default="no_x_x")
    parser.add_argument("--shots", type=int, default=1000)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.shots != 1000:
        parser.error("This control is pinned to 1000 shots per reference")
    job_id = guard(args.run)
    platform = create_platform("sinq9")
    native = platform.natives.single_qubit[args.qubit]
    if args.pattern == "single_x":
        references = [("x", native.RX() | native.MZ())]
    elif args.pattern == "single_no_x":
        references = [("no_x", native.MZ())]
    else:
        references = [("no_x", native.MZ()),
                      ("x" if args.pattern == "no_x_x" else "second_no_x",
                       native.RX() | native.MZ() if args.pattern == "no_x_x" else native.MZ())]
    pulse_ids = [(label, sequence[-1][1].id) for label, sequence in references]
    if not args.run:
        print(f"SINQ9_QIBOLAB_OFFLINE_READY={args.qubit}:{args.pattern}:{pulse_ids}", flush=True)
        return
    record = {"job_id": job_id, "platform": "sinq9", "source_hashes": EXPECTED,
              "qubit": args.qubit, "pattern": args.pattern, "shots": args.shots,
              "references": {},
              "configured_batches": [], "module_settings": []}
    # Record what QiboLab actually uploads, including its sequencer allocation.
    # This wrapper delegates to the unmodified QiboLab implementation.
    from qibolab._core.instruments.qblox.cluster import Cluster as QiboLabCluster
    original = QiboLabCluster._configure_sequencers
    original_modules = QiboLabCluster._configure_modules

    def inspect_modules(self, *positional, **keyword):
        configs = original_modules(self, *positional, **keyword)
        record["module_settings"].append({str(slot): cfg.model_dump(exclude_none=True)
                                          for slot, cfg in configs.items()})
        return configs

    def inspect_configure(self, *positional, **keyword):
        result = original(self, *positional, **keyword)
        sequencers, configs = result[:2]
        record["configured_batches"].append({
            "sequencers": {
                str(slot): {channel: int(index) for channel, index in channels.items()}
                for slot, channels in sequencers.items()
            },
            "settings": {
                str(slot): {str(index): cfg.model_dump(exclude_none=True)
                            for index, cfg in slot_configs.items()}
                for slot, slot_configs in configs.items()
            },
        })
        return result

    QiboLabCluster._configure_sequencers = inspect_configure
    QiboLabCluster._configure_modules = inspect_modules
    platform.connect()
    try:
        # Both sequences are passed to one QiboLab play, which resets the
        # Cluster once and then configures/executes each reference.
        result = platform.execute([sequence for _, sequence in references], nshots=args.shots,
                                  acquisition_type=AcquisitionType.INTEGRATION)
    finally:
        platform.disconnect()
        QiboLabCluster._configure_sequencers = original
        QiboLabCluster._configure_modules = original_modules
    for label, pulse_id in pulse_ids:
        iq = np.asarray(result[pulse_id], dtype=float)
        if iq.shape != (args.shots, 2) or not np.isfinite(iq).all():
            raise RuntimeError(f"Invalid {label} IQ shape: {iq.shape}")
        record["references"][label] = {"pulse_id": str(pulse_id),
                                       "mean_iq": iq.mean(axis=0).tolist(),
                                       "std_iq": iq.std(axis=0, ddof=1).tolist(),
                                       "iq": iq.tolist()}
        print("SINQ9_QIBOLAB_REFERENCE=" + json.dumps({
            "qubit": args.qubit, "label": label,
            "mean_iq": record["references"][label]["mean_iq"],
            "std_iq": record["references"][label]["std_iq"]}), flush=True)
    path = ROOT.parent / "offline_checks" / f"sinq9_qibolab_comparison_{job_id}.json"
    path.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    print(f"SINQ9_QIBOLAB_COMPLETE={path}", flush=True)


if __name__ == "__main__":
    main()
