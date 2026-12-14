"""Plot the raw per-shot I/Q retained by diagnose_sinq9_readout.py.

Usage: python scripts/plot_sinq9_readout.py LOG_71949 LOG_71951 LOG_71954 OUTPUT_DIR
The three logs are read-only inputs. Figures are descriptive; they do not
estimate readout fidelity or assign physical causes to the cloud changes.
"""

import json
from pathlib import Path
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


JOBS = ("71949", "71951", "71954")
LABELS = (
    "q3 · job 71949 · 1,000 shots/reference",
    "q3 · job 71951 · 5,000 shots/reference",
    "q4 · job 71954 · 1,000 shots/reference",
)
COLORS = {False: "#2077b4", True: "#e07821"}


def read_log(path):
    records = []
    for line in path.read_text().splitlines():
        if not line.startswith("QBLOX_DIAGNOSTIC_RESULT="):
            continue
        item = json.loads(line.partition("=")[2])
        bins = item["acquisitions"]["e0"]["bins"]["integration"]
        iq = np.column_stack((bins["path0"], bins["path1"]))
        if iq.shape != (item["shots"], 2) or not np.isfinite(iq).all():
            raise ValueError(f"Invalid I/Q bins in {path}: {item['diagnostic']}")
        records.append({"name": item["diagnostic"], "excited": "_x_" in item["diagnostic"],
                        "iq": iq, "mean": iq.mean(axis=0)})
    if len(records) != 4 or [r["excited"] for r in records] != [False, True, False, True]:
        raise ValueError(f"Expected ground, X, ground, X in {path}")
    return records


def scatter_grid(data, out):
    fig, axes = plt.subplots(3, 4, figsize=(17, 11), layout="constrained")
    fig.suptitle("sinq9 Qblox readout: no-X and X references change between acquisitions",
                 fontsize=18, weight="bold")
    rng = np.random.default_rng(20261214)
    for row, records in enumerate(data):
        pooled = np.concatenate([r["iq"] for r in records])
        lo = np.floor(pooled.min(axis=0) / 10) * 10 - 5
        hi = np.ceil(pooled.max(axis=0) / 10) * 10 + 5
        for col, record in enumerate(records):
            ax = axes[row, col]
            iq = record["iq"]
            shown = iq[rng.choice(len(iq), size=min(500, len(iq)), replace=False)]
            color = COLORS[record["excited"]]
            ax.scatter(shown[:, 0], shown[:, 1], s=9, alpha=.22, c=color,
                       edgecolors="none", rasterized=True)
            ax.scatter(*record["mean"], marker="X", s=145, color=color,
                       edgecolors="white", linewidths=1.1, zorder=5)
            ax.set(xlim=(lo[0], hi[0]), ylim=(lo[1], hi[1]),
                   xlabel="Integrated I", ylabel="Integrated Q")
            ax.set_title(f"{col + 1}. {'X requested' if record['excited'] else 'No X (relax)'}"
                         f"  ·  mean ({record['mean'][0]:.1f}, {record['mean'][1]:.1f})",
                         fontsize=10, color=color)
            ax.grid(alpha=.18)
            ax.set_aspect("equal", adjustable="box")
            if col == 0:
                ax.text(-.42, .5, LABELS[row], transform=ax.transAxes,
                        rotation=90, ha="center", va="center", fontsize=11, weight="bold")
    fig.supxlabel("Each panel is a separate hardware acquisition; X marks the full-shot mean. "
                  "Up to 500 points shown per panel.", fontsize=11)
    fig.savefig(out, dpi=170, facecolor="white")
    plt.close(fig)


def center_sequence(data, out):
    fig, axes = plt.subplots(3, 1, figsize=(12, 8), layout="constrained")
    fig.suptitle("The measured cloud follows the acquisition, not consistently the X pulse",
                 fontsize=17, weight="bold")
    xs = np.arange(1, 5)
    for ax, records, label in zip(axes, data, LABELS):
        # Use the I/Q coordinate with the largest between-acquisition excursion.
        means = np.array([r["mean"] for r in records])
        coord = int(np.argmax(np.ptp(means, axis=0)))
        component = "I" if coord == 0 else "Q"
        ax.plot(xs, means[:, coord], color="#555555", linewidth=1.5, zorder=1)
        for x, record in zip(xs, records):
            standard_error = record["iq"][:, coord].std(ddof=1) / np.sqrt(len(record["iq"]))
            ax.errorbar(x, record["mean"][coord], yerr=1.96 * standard_error,
                        fmt="o", markersize=10, color=COLORS[record["excited"]],
                        capsize=3, zorder=3)
        ax.set(title=label, ylabel=f"Mean integrated {component}", xlim=(.7, 4.3), xticks=xs,
               xticklabels=("1 No X", "2 X requested", "3 No X", "4 X requested"))
        ax.grid(axis="y", alpha=.22)
    fig.supxlabel("Order of separate acquisitions · error bars: 95% intervals for the mean",
                  fontsize=11)
    fig.savefig(out, dpi=180, facecolor="white")
    plt.close(fig)


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    logs = [Path(path) for path in sys.argv[1:4]]
    if any(job not in path.name for job, path in zip(JOBS, logs)):
        raise SystemExit("Provide logs in order: 71949, 71951, 71954")
    out = Path(sys.argv[4])
    out.mkdir(parents=True, exist_ok=True)
    data = [read_log(path) for path in logs]
    scatter_grid(data, out / "sinq9_readout_iq_clouds.png")
    center_sequence(data, out / "sinq9_readout_acquisition_order.png")
    for name in ("sinq9_readout_iq_clouds.png", "sinq9_readout_acquisition_order.png"):
        print(out / name)


if __name__ == "__main__":
    main()
