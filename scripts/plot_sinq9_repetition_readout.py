"""Plot QiboLab ground/X I/Q references for the candidate repetition chain."""

import argparse
import json
from pathlib import Path
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from qblox_backend.calibration.readout import fit_discriminator


def read_record(path, qubit):
    record = json.loads(path.read_text())
    if record["qubit"] != qubit or record["pattern"] != "no_x_x":
        raise ValueError(f"Expected no-X/X references for {qubit}: {path}")
    ground = np.asarray(record["references"]["no_x"]["iq"], dtype=float)
    excited = np.asarray(record["references"]["x"]["iq"], dtype=float)
    if ground.shape != excited.shape or ground.ndim != 2 or ground.shape[1] != 2:
        raise ValueError(f"Unexpected I/Q shape in {path}")
    try:
        separation = fit_discriminator(ground, excited)["separation_sigma"]
    except RuntimeError as error:
        match = re.search(r"separation is insufficient: ([\d.]+) sigma", str(error))
        if match is None:
            raise
        separation = float(match.group(1))
    return ground, excited, separation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("q5", type=Path)
    parser.add_argument("q6", type=Path)
    parser.add_argument("q7", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    figure, axes = plt.subplots(1, 3, figsize=(13, 4.3), constrained_layout=True)
    for ax, qubit in zip(axes, ("q5", "q6", "q7")):
        ground, excited, separation = read_record(getattr(args, qubit), qubit)
        for iq, label, color in ((ground, "No X", "tab:blue"),
                                 (excited, "X", "tab:orange")):
            ax.scatter(iq[:, 0], iq[:, 1], s=8, alpha=.2, color=color, label=label)
            ax.scatter(*iq.mean(axis=0), s=115, marker="x", linewidths=2.5, color=color)
        ax.set(title=f"{qubit}: {separation:.2f}σ separation", xlabel="Integrated I",
               ylabel="Integrated Q", aspect="equal")
        ax.grid(alpha=.2)
        ax.legend(loc="best")
    figure.suptitle("sinq9 readout references: 1,000 no-X and 1,000 X shots per qubit\n"
                    "QiboLab acquisition; required separation for fresh classifier: 3.5σ")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, dpi=180)
    plt.close(figure)
    print(args.output)


if __name__ == "__main__":
    main()
