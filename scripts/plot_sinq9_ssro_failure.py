"""Plot q3 SSRO references and verification from reserved job 72020."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    references = {}
    calibration = None
    for line in args.log.open():
        if line.startswith("QBLOX_DIAGNOSTIC_RESULT="):
            data = json.loads(line.split("=", 1)[1])
            bins = data["acquisitions"]["e0"]["bins"]["integration"]
            references[data["diagnostic"]] = np.column_stack((bins["path0"], bins["path1"]))
        elif line.startswith("QBLOX_SSRO_CALIBRATION="):
            calibration = json.loads(line.split("=", 1)[1])
    if len(references) != 4 or calibration is None:
        raise ValueError("Expected four q3 reference acquisitions and one fit")
    angle = np.deg2rad(calibration["rotation_degrees"])
    axis = np.array([np.cos(angle), -np.sin(angle)])
    threshold = calibration["integrated_threshold"]
    ordered = (("ssro_q3_ground_reference", "1. Fit: no X"),
               ("ssro_q3_x_reference", "2. Fit: X"),
               ("ssro_q3_ground_verification", "3. Verify: no X"),
               ("ssro_q3_x_verification", "4. Verify: X"))
    fig, axes = plt.subplots(2, 2, figsize=(10, 8), constrained_layout=True,
                             sharex=True, sharey=True)
    for ax, (key, title) in zip(axes.flat, ordered):
        iq = references[key]
        ax.scatter(iq[::8, 0], iq[::8, 1], s=9, alpha=0.18,
                   color="tab:blue" if "ground" in key else "tab:orange")
        ax.scatter(*iq.mean(axis=0), s=140, marker="x", linewidths=3,
                   color="tab:blue" if "ground" in key else "tab:orange")
        if abs(axis[1]) > 0.1:
            xx = np.linspace(-60, 30, 2)
            yy = (threshold - axis[0] * xx) / axis[1]
            ax.plot(xx, yy, color="black", linewidth=1.5, label="fitted boundary")
        else:
            ax.axvline(threshold / axis[0], color="black", linewidth=1.5,
                       label="fitted boundary")
        ax.set_title(title)
        ax.set_xlabel("Integrated I")
        ax.set_ylabel("Integrated Q")
        ax.set_xlim(-60, 30)
        ax.set_ylim(-55, 55)
        ax.grid(alpha=0.2)
        ax.legend(fontsize=8)
    fig.suptitle("q3: boundary fitted before reset fails after readout phase changes",
                 fontsize=14)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    main()
