"""Isolate QiboLab execution grouping and multiplexed readout on sinq9.

Offline by default. Hardware mode requires the existing reserved-job guard.
The A/B/A order distinguishes a grouping effect from time drift; all blocks
retain the pinned pulse definitions and save raw I/Q for later analysis.
"""

import argparse
import json
from pathlib import Path

import numpy as np
from qibolab import AcquisitionType, PulseSequence, create_platform

from compare_sinq9_qibolab import EXPECTED, guard

ROOT = Path(__file__).resolve().parents[1]
QUBITS = ("q5", "q6", "q7")
SHOTS = 1000


def references(platform, qubits):
    """Build the same ground and X sequences as Qibocal classification."""
    ground = PulseSequence()
    excited_readout = PulseSequence()
    drives = PulseSequence()
    handles = {0: {}, 1: {}}
    for qubit in qubits:
        native = platform.natives.single_qubit[qubit]
        ground_readout = native.MZ()
        x_readout = native.MZ()
        ground += ground_readout
        excited_readout += x_readout
        drives += native.RX()
        handles[0][qubit] = ground_readout[0][1].id
        handles[1][qubit] = x_readout[0][1].id
    return (ground, drives | excited_readout), handles


def blocks():
    # First isolate one versus two platform.execute calls, one qubit at a time.
    for qubit in QUBITS:
        for mode in ("combined", "separate", "combined"):
            yield mode, (qubit,)
    # Then hold separate calls fixed and isolate simultaneous readout.
    yield "multiplex", QUBITS
    for qubit in QUBITS:
        yield "separate", (qubit,)
    yield "multiplex", QUBITS


def summary(ground, excited):
    direction = excited.mean(0) - ground.mean(0)
    if not np.isfinite(ground).all() or not np.isfinite(excited).all():
        raise RuntimeError("Nonfinite I/Q in diagnostic")
    distance = np.linalg.norm(direction)
    if distance < 1e-12:
        raise RuntimeError("Identical reference means in diagnostic")
    direction /= distance
    g, x = ground @ direction, excited @ direction
    midpoint = (g.mean() + x.mean()) / 2
    return {
        "mean_iq_ground": ground.mean(0).tolist(),
        "mean_iq_x": excited.mean(0).tolist(),
        "reference_mean_separation_sigma": float((x.mean() - g.mean()) /
            np.sqrt((g.var(ddof=1) + x.var(ddof=1)) / 2)),
        "midpoint_ground_zero_fraction": float(np.mean(g < midpoint)),
        "midpoint_x_one_fraction": float(np.mean(x > midpoint)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    job_id = guard(args.run)
    platform = create_platform("sinq9")
    planned = list(blocks())
    for mode, qubits in planned:
        references(platform, qubits)
    if not args.run:
        print("SINQ9_READOUT_EXECUTION_OFFLINE_READY=" + json.dumps(planned))
        return

    from qibolab._core.instruments.qblox.cluster import Cluster

    record = {"job_id": job_id, "source_hashes": EXPECTED, "shots": SHOTS,
              "plan": planned, "blocks": []}
    path = ROOT.parent / "offline_checks" / f"sinq9_readout_execution_{job_id}.json"
    reset_original = Cluster.reset
    configure_original = Cluster._configure_sequencers
    current = {"block": None}

    def record_reset(self):
        if current["block"] is not None:
            current["block"]["cluster_resets"] += 1
        return reset_original(self)

    def record_configure(self, *positional, **keyword):
        result = configure_original(self, *positional, **keyword)
        if current["block"] is not None:
            sequencers, configs = result[:2]
            current["block"]["uploaded"].append({
                "allocation": {str(slot): {ch: int(ix) for ch, ix in channels.items()}
                               for slot, channels in sequencers.items()},
                "settings": {str(slot): {str(ix): {
                    "program": (data := cfg.model_dump(exclude_none=True)).get("sequence", {}).get("program"),
                    "integration_length_acq": data.get("integration_length_acq"),
                    "nco_freq": data.get("nco_freq"),
                    "waveform_peaks": {
                        name: max(abs(sample) for sample in wave["data"])
                        for name, wave in data.get("sequence", {}).get("waveforms", {}).items()
                    },
                } for ix, cfg in slot_configs.items()}
                for slot, slot_configs in configs.items()},
            })
        return result

    Cluster.reset = record_reset
    Cluster._configure_sequencers = record_configure
    try:
        platform.connect()
        for index, (mode, qubits) in enumerate(planned):
            sequences, handles = references(platform, qubits)
            entry = {"index": index, "mode": mode, "qubits": qubits,
                     "cluster_resets": 0, "uploaded": [], "iq": {}, "summary": {}}
            current["block"] = entry
            if mode == "combined":
                results = platform.execute(list(sequences), nshots=SHOTS,
                                           acquisition_type=AcquisitionType.INTEGRATION)
            else:
                results = {}
                for sequence in sequences:
                    results.update(platform.execute([sequence], nshots=SHOTS,
                                                    acquisition_type=AcquisitionType.INTEGRATION))
            for qubit in qubits:
                ground = np.asarray(results[handles[0][qubit]], dtype=float)
                excited = np.asarray(results[handles[1][qubit]], dtype=float)
                if ground.shape != (SHOTS, 2) or excited.shape != (SHOTS, 2):
                    raise RuntimeError(f"Unexpected I/Q shape for {qubit}")
                entry["iq"][qubit] = {"ground": ground.tolist(), "x": excited.tolist()}
                entry["summary"][qubit] = summary(ground, excited)
                print("SINQ9_READOUT_EXECUTION_BLOCK=" + json.dumps({
                    "index": index, "mode": mode, "qubit": qubit,
                    "cluster_resets": entry["cluster_resets"],
                    **entry["summary"][qubit]}), flush=True)
            current["block"] = None
            record["blocks"].append(entry)
            path.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
    finally:
        current["block"] = None
        platform.disconnect()
        Cluster.reset = reset_original
        Cluster._configure_sequencers = configure_original
    print(f"SINQ9_READOUT_EXECUTION_COMPLETE={path}", flush=True)


if __name__ == "__main__":
    main()
