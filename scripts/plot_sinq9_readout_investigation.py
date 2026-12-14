"""Plot the pinned 14 December sinq9 readout investigation JSON records."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def load(directory, job):
    matches = list(directory.glob(f"*readout_investigation_{int(job)}.json"))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected one readout investigation record for job {job}; found {len(matches)}")
    path = matches[0]
    data = json.loads(path.read_text())
    if not data["acquisitions"]:
        raise ValueError(f"No acquisitions in {path}")
    return data


def points(acquisition):
    bins = acquisition["raw_bins"]["integration"]
    return np.column_stack((bins["path0"], bins["path1"]))


def reset_figure(directory, output):
    # Each track is no-X only: any movement cannot be attributed to X.
    rows = [("q3", 71980, 71990), ("q4", 71984, 71991)]
    fig, axes = plt.subplots(2, 2, figsize=(11, 7), constrained_layout=True)
    for row, (qubit, reset_job, no_reset_job) in enumerate(rows):
        for col, (job, title) in enumerate(((reset_job, "Full reset before every acquisition"),
                                            (no_reset_job, "One reset, then reconfigure"))):
            ax = axes[row, col]
            data = load(directory, job)
            for entry in data["acquisitions"]:
                iq = points(entry)
                ax.scatter(iq[::8, 0], iq[::8, 1], s=5, alpha=0.08, color="tab:blue")
                mean = np.asarray(entry["mean_iq"])
                ax.scatter(*mean, s=95, marker="x", linewidths=2.5,
                           color=plt.cm.plasma(entry["index"] / 3),
                           label=f"batch {entry['index'] + 1}")
            ax.set_title(f"{qubit}: {title}\njob {job}; all four batches request NO X", fontsize=10)
            ax.set_xlabel("Integrated I")
            ax.set_ylabel("Integrated Q")
            ax.grid(alpha=0.2)
            ax.legend(fontsize=8, loc="best", ncol=2)
    fig.suptitle("The no-X readout point can jump after a full Cluster reset", fontsize=14)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def x_figure(directory, output):
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.6), constrained_layout=True)
    for ax, (qubit, job) in zip(axes, (("q2", 71997), ("q3", 71994), ("q4", 71995))):
        data = load(directory, job)
        for x_count, color in ((0, "tab:blue"), (1, "tab:orange")):
            entries = [a for a in data["acquisitions"] if a["x_count"] == x_count]
            iq = np.concatenate([points(a) for a in entries])
            ax.scatter(iq[::10, 0], iq[::10, 1], s=8, alpha=0.2, color=color,
                       label=f"{x_count} X pulse" + ("s" if x_count else ""))
            mean = iq.mean(axis=0)
            ax.scatter(*mean, s=110, marker="x", linewidths=3, color=color)
        ax.set_title(f"{qubit}, job {job}")
        ax.set_xlabel("Integrated I")
        ax.set_ylabel("Integrated Q")
        ax.grid(alpha=0.2)
        ax.legend(fontsize=9)
    fig.suptitle("Stable readout location, but no measurable difference after X", fontsize=14)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def fix_figure(directory, output):
    rows = (("q2", 71997, 72019), ("q3", 71994, 72017),
            ("q4", 71995, 72018))
    fig, axes = plt.subplots(3, 2, figsize=(11, 11), constrained_layout=True,
                             sharex="row", sharey="row")
    for row, (qubit, before, after) in enumerate(rows):
        for col, (job, title) in enumerate(((before, "Before reconciliation"),
                                            (after, "Corrected sinq9 settings"))):
            ax = axes[row, col]
            data = load(directory, job)
            for x_count, color in ((0, "tab:blue"), (1, "tab:orange"), (2, "tab:green")):
                entries = [a for a in data["acquisitions"] if a["x_count"] == x_count]
                iq = np.concatenate([points(a) for a in entries])
                ax.scatter(iq[::12, 0], iq[::12, 1], s=8, alpha=0.18, color=color,
                           label=f"{x_count} X")
                ax.scatter(*iq.mean(axis=0), s=100, marker="x", linewidths=2.5,
                           color=color)
            ax.set_title(f"{qubit}: {title} (job {job})", fontsize=11)
            ax.set_xlabel("Integrated I")
            ax.set_ylabel("Integrated Q")
            ax.grid(alpha=0.2)
            ax.legend(fontsize=8)
    fig.suptitle("sinq9 calibration: X contrast recovered with corrected drive timing and flux offsets",
                 fontsize=13)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    reset_figure(args.data_dir, args.output_dir / "sinq9_readout_reset_control.png")
    x_figure(args.data_dir, args.output_dir / "sinq9_readout_x_control.png")
    fix_figure(args.data_dir, args.output_dir / "sinq9_readout_fix_controls.png")


if __name__ == "__main__":
    main()
