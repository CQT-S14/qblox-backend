"""Reserved q3-q4 Ramsey/CZ comparison using Paul's unmodified QiboLab."""

import argparse
import json
from pathlib import Path

import numpy as np
from qibolab import AcquisitionType, create_platform

from compare_paul_qibolab import ROOT, guard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    job_id = guard(args.run)
    platform = create_platform("sinq9")
    q3 = platform.natives.single_qubit["q3"]
    q4 = platform.natives.single_qubit["q4"]
    cz = platform.natives.two_qubit["q3", "q4"].CZ()
    sequences = [
        ("ground", q4.MZ()),
        ("x", q4.RX() | q4.MZ()),
        ("c0_no_cz", q4.RX90() | q4.RX90() | q4.MZ()),
        ("c1_no_cz", (q3.RX() + q4.RX90()) | q4.RX90() | q4.MZ()),
        ("c0_cz", q4.RX90() | cz | q4.RX90() | q4.MZ()),
        ("c1_cz", (q3.RX() + q4.RX90()) | cz | q4.RX90() | q4.MZ()),
    ]
    ids = {label: sequence[-1][1].id for label, sequence in sequences}
    if len(set(ids.values())) != len(ids):
        raise RuntimeError("QiboLab acquisitions must have distinct IDs")
    if not args.run:
        print("PAUL_QIBOLAB_CZ_OFFLINE_READY=" + str([(label, len(seq), seq.duration)
                                                       for label, seq in sequences]), flush=True)
        return
    platform.connect()
    try:
        # One QiboLab play holds one Cluster session across all six sequences.
        result = platform.execute([seq for _, seq in sequences], nshots=1000,
                                  acquisition_type=AcquisitionType.INTEGRATION)
    finally:
        platform.disconnect()
    iq = {label: np.asarray(result[pulse_id], dtype=float)
          for label, pulse_id in ids.items()}
    for label, data in iq.items():
        if data.shape != (1000, 2) or not np.isfinite(data).all():
            raise RuntimeError(f"Invalid {label} I/Q shape: {data.shape}")
    center0, center1 = iq["ground"].mean(0), iq["x"].mean(0)
    axis = center1 - center0
    distance = np.linalg.norm(axis)
    if distance <= 0:
        raise RuntimeError("QiboLab reference centers coincide")
    axis /= distance
    spread = np.sqrt(sum(np.var(iq[name] @ axis, ddof=1)
                         for name in ("ground", "x")) / 2)
    separation_sigma = float(distance / spread)
    boundary = (center0 + center1) @ axis / 2
    summary = {label: {"mean_iq": data.mean(0).tolist(),
                       "excited_fraction": float(np.mean(data @ axis > boundary))}
               for label, data in iq.items()}
    summary["reference_separation_sigma"] = separation_sigma
    print("PAUL_QIBOLAB_CZ_RESULT=" + json.dumps(summary, allow_nan=False), flush=True)
    path = ROOT.parent / "offline_checks" / f"paul_qibolab_cz_{job_id}.json"
    path.write_text(json.dumps({"job_id": job_id, "summary": summary,
                                "iq": {label: data.tolist() for label, data in iq.items()}},
                               allow_nan=False) + "\n")
    print(f"PAUL_QIBOLAB_CZ_RECORD={path}", flush=True)
    if separation_sigma < 3.5:
        raise RuntimeError("QiboLab reference clouds did not separate enough to label CZ outcomes")


if __name__ == "__main__":
    main()
