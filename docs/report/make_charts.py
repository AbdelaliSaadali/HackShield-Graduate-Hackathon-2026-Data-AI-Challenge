"""Detector comparison chart for the report (numbers from docs/training/vehide-detector-comparison.md).

Run with any Python that has matplotlib:  python3 docs/report/make_charts.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = Path(__file__).resolve().parent / "assets/screenshots/derived/yolo-comparison-chart.png"
A, B = "YOLO26s (selected)", "YOLO11n"
CA, CB = "#5f7a2e", "#a9a9a9"
overall = {"mAP50": (0.496, 0.441), "mAP50-95": (0.318, 0.275), "Precision\n@0.25": (0.522, 0.525),
           "Recall\n@0.25": (0.431, 0.334), "F1\n@0.25": (0.472, 0.408)}
per_class = {"broken\nglass": (0.818, 0.773), "missing\npart": (0.688, 0.612), "broken\nlamp": (0.572, 0.520),
             "puncture": (0.473, 0.429), "scratch": (0.314, 0.262), "tear": (0.313, 0.252), "dent": (0.297, 0.240)}

plt.rcParams.update({"font.family": "Arial", "font.size": 13, "axes.edgecolor": "#444", "axes.linewidth": 0.8})
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.8), gridspec_kw={"width_ratios": [5, 7]})
for ax, data, title in ((ax1, overall, "(a) Overall metrics, 2,322 held-out images"),
                        (ax2, per_class, "(b) AP50 per damage class")):
    xs = range(len(data)); w = 0.38
    va = [v[0] for v in data.values()]; vb = [v[1] for v in data.values()]
    ba = ax.bar([x - w / 2 for x in xs], va, w, color=CA, label=A)
    bb = ax.bar([x + w / 2 for x in xs], vb, w, color=CB, label=B)
    for bars in (ba, bb):
        for r in bars:
            ax.text(r.get_x() + r.get_width() / 2, r.get_height() + 0.012, f"{r.get_height():.2f}", ha="center", fontsize=10.5)
    ax.set_xticks(list(xs)); ax.set_xticklabels(list(data.keys()), fontsize=11.5, rotation=0)
    ax.set_ylim(0, 1.0); ax.set_title(title, loc="left", fontsize=13.5, fontweight="bold")
    ax.spines[["top", "right"]].set_visible(False); ax.yaxis.grid(True, color="#e3e3e3"); ax.set_axisbelow(True)
ax1.legend(frameon=False, loc="upper right", fontsize=11.5)
fig.tight_layout()
fig.savefig(OUT, dpi=200)
print(OUT)
