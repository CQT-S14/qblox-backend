"""Compare the shared Qibocal classification IQ with earlier QiboLab controls.

Projection is fitted independently for each run from its reference means, then
centered at that run's midpoint. The data are never used to change calibration.
"""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def projected(ground, excited):
    direction = excited.mean(axis=0) - ground.mean(axis=0)
    direction /= np.linalg.norm(direction)
    g = ground @ direction
    x = excited @ direction
    midpoint = (g.mean() + x.mean()) / 2
    separation = (x.mean() - g.mean()) / np.sqrt((g.var(ddof=1) + x.var(ddof=1)) / 2)
    return g - midpoint, x - midpoint, separation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shared_run", type=Path)
    parser.add_argument("q5_control", type=Path)
    parser.add_argument("q6_control", type=Path)
    parser.add_argument("q7_control", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    figure, axes = plt.subplots(2, 3, figsize=(13, 6.5), constrained_layout=True)
    with np.load(args.shared_run / "data/iq_ss-0/data.npz", allow_pickle=False) as raw:
        for col, qubit in enumerate(("q5", "q6", "q7")):
            shared = raw[f'"{qubit}"']
            datasets = [
                ("Shared Qibocal, 18:10", np.column_stack((shared[shared["state"] == 0]["i"],
                                                          shared[shared["state"] == 0]["q"])),
                 np.column_stack((shared[shared["state"] == 1]["i"],
                                  shared[shared["state"] == 1]["q"]))),
            ]
            control = json.loads(getattr(args, f"{qubit}_control").read_text())
            datasets.append(("Earlier QiboLab control", np.asarray(control["references"]["no_x"]["iq"]),
                             np.asarray(control["references"]["x"]["iq"])))
            projected_data = [(name, *projected(g, x)) for name, g, x in datasets]
            limit = max(np.max(np.abs(v)) for _, g, x, _ in projected_data for v in (g, x)) * 1.05
            for row, (name, g, x, separation) in enumerate(projected_data):
                ax = axes[row, col]
                bins = np.linspace(-limit, limit, 45)
                ax.hist(g, bins=bins, density=True, alpha=.55, color="royalblue", label="No X")
                ax.hist(x, bins=bins, density=True, alpha=.55, color="tomato", label="X")
                ax.axvline(0, color="black", linewidth=1, linestyle="--")
                ax.set(title=f"{qubit} · {name} · {separation:.2f}σ",
                       xlabel="Projected IQ, centered at run midpoint [a.u.]",
                       xlim=(-limit, limit))
                ax.text(.98, .96, f"0/X: {np.mean(g < 0):.1%}/{np.mean(x > 0):.1%}",
                        transform=ax.transAxes, ha="right", va="top", fontsize=9,
                        bbox={"facecolor": "white", "alpha": .85, "edgecolor": "none"})
                if col == 0:
                    ax.set_ylabel("Density")
                if row == 0 and col == 2:
                    ax.legend(loc="upper left", fontsize=9)
    figure.suptitle("Same pinned pulse settings; different procedures and times\n"
                    "Top: q5–q7 together, separate executions · Bottom: individual controls, one execution",
                    fontsize=14)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, dpi=180)
    plt.close(figure)
    print(args.output)


if __name__ == "__main__":
    main()
