"""Plot the converted example physiology relative to the first logged volume."""

import gzip
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
import numpy as np


def main():
    output_dir = Path(__file__).resolve().parent
    data_dir = output_dir / "sub-01" / "func"
    channels = (
        ("resp", "RESP · 50 Hz", "#007F78"),
        ("puls", "PULS · 200 Hz", "#2055A5"),
    )
    recordings = {}
    for path in data_dir.glob("*_recording-*_physio.json"):
        run = int(path.stem.split("_run-")[1].split("_")[0])
        channel = path.stem.split("_recording-")[1].split("_")[0]
        metadata = json.loads(path.read_text())
        with gzip.open(path.with_suffix(".tsv.gz"), "rt") as table:
            values = np.loadtxt(table, ndmin=1)
        times = metadata["StartTime"] + np.arange(len(values)) / metadata["SamplingFrequency"]
        recordings[run, channel] = times, values

    plot_recordings(recordings, channels, output_dir)
    plot_recordings(recordings, channels, output_dir, window=(-10, 10))


def plot_recordings(recordings, channels, output_dir, window=None):
    runs = sorted({run for run, _ in recordings})
    plt.style.use("seaborn-v0_8-whitegrid")
    fig, axes = plt.subplots(len(runs), 2, figsize=(13, 9.5), sharex="row", squeeze=False)
    fig.subplots_adjust(left=0.11, right=0.985, top=0.865, bottom=0.10,
                        wspace=0.18, hspace=0.45)
    fig.text(0.11, 0.965, "Respiration and pulse across four example scans",
             fontsize=20, weight="bold", color="#192637")
    subtitle = "Dashed line marks the first logged volume. Each row shows the full recording."
    if window:
        subtitle = "Dashed line marks the first logged volume. Shading marks time after the recording ends."
    fig.text(0.11, 0.933, subtitle, fontsize=11, color="#425268")
    fig.supxlabel("Time from first logged volume (s)", y=0.035)
    fig.supylabel("Signal (raw Siemens PMU values)", x=0.026)

    for col, (channel, label, color) in enumerate(channels):
        low = min(recordings[run, channel][1].min() for run in runs)
        high = max(recordings[run, channel][1].max() for run in runs)
        pad = (high - low) * 0.05
        for row, run in enumerate(runs):
            ax = axes[row, col]
            times, values = recordings[run, channel]
            ax.plot(times, values, color=color, linewidth=0.62)
            ax.axvline(0, color="#292E38", linestyle="--", linewidth=1, zorder=3)
            ax.set_ylim(low - pad, high + pad)
            # Include a zero tick even on recordings that span several minutes.
            stop = max(recordings[run, name][0][-1] for name, _, _ in channels)
            ticks = MaxNLocator(nbins=6).tick_values(times[0], stop)
            step = ticks[1] - ticks[0]
            first_tick = np.ceil(times[0] / step) * step
            ax.set_xticks(np.arange(first_tick, stop, step))
            ax.set_xlim(times[0] - (stop - times[0]) * 0.01, stop * 1.01)
            if window:
                ax.set_xlim(*window)
                ax.set_xticks(np.arange(window[0], window[1] + 1, 5))
                if times[-1] < window[1]:
                    ax.axvspan(times[-1], window[1], color="#E8EDF3", zorder=0)
            ax.yaxis.set_major_locator(MaxNLocator(4, integer=True))
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(color="#E4E9EF", linewidth=0.65)
            if row == 0:
                ax.set_title(label, loc="left", color=color, weight="bold", pad=9)
            if col == 0:
                ax.text(1, 1.015, f"physio-{run:02d}.dcm", transform=ax.transAxes,
                        ha="right", va="bottom", fontsize=9, weight="bold", color="#425268")

    filename = "example_waveforms_zoom" if window else "example_waveforms"
    for extension in ("png", "pdf"):
        fig.savefig(output_dir / f"{filename}.{extension}", dpi=180, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
