"""Validate saved Activity 2.1 inputs and export shared report tables and figures."""

import argparse
import json
import math
from pathlib import Path
from shutil import copyfile

import numpy as np
import pandas as pd

from run_activity21 import CAPACITIES, DURATIONS, SEEDS, WIDTHS, interval_count


# Input validation and comparison tables

def require(condition, message):
    """Reject incomplete or inconsistent measurements before exporting results."""
    if not condition:
        raise ValueError(message)


def read_table(path, columns):
    """Read a raw CSV and report missing required fields by file name."""
    frame = pd.read_csv(path)
    missing = set(columns) - set(frame.columns)
    require(not missing, f"{path.name}: missing columns {', '.join(sorted(missing))}")
    return frame


def write(frame, out, filename):
    """Export a table without its pandas index."""
    frame.to_csv(out / filename, index=False)


def exact_and_memory(out, trace, sizes):
    """Return closed exact comparisons and a per-T, per-k memory table in bytes."""
    exact, storage = [], []
    for t in DURATIONS:
        q_total = interval_count(trace["used_duration_us"], t)
        raw = read_table(out / f"exact_raw_{t}.csv", ("q", "N_q", "L_q", "r_q"))
        require(raw.q.tolist() == list(range(1, q_total + 1)), f"Invalid exact intervals for T={t}")
        require(raw.N_q.sum() == trace["used_packets"], f"Raw exact packet total differs for T={t}")
        raw["N_previous"] = raw.N_q.shift(fill_value=0)
        require(raw.N_q.notna().all() and raw.N_q.ge(0).all() and raw.N_q.mod(1).eq(0).all(),
                f"Invalid packet counts for T={t}")
        # The first row lacks a predecessor. The exact program also emits the open final row.
        selected = raw.iloc[1:-1].copy()
        selected["T"] = t
        require(selected.L_q.notna().all() and selected.L_q.mod(1).eq(0).all(),
                f"Invalid exact L1 for T={t}")
        selected["L_q"] = selected.L_q.astype("int64")
        denominator = selected.N_q + selected.N_previous
        require(((selected.N_q - selected.N_previous).abs().le(selected.L_q)
                 & selected.L_q.le(denominator)).all(), f"Exact L1 bounds failed for T={t}")
        selected["exact_normalized"] = selected.L_q / denominator.where(denominator > 0)
        require(np.allclose(selected.exact_normalized, selected.r_q,
                            rtol=1e-9, atol=1e-12, equal_nan=True), "Raw normalization mismatch")
        exact.append(selected[["T", "q", "N_q", "N_previous", "L_q", "exact_normalized"]])

        census = read_table(out / f"exact_storage_{t}.csv",
                            ("q", "N_q", "N_previous", "distinct_current", "distinct_previous",
                             "current_buckets", "previous_buckets", "requested_bytes", "map_object_bytes"))
        require(census.q.tolist() == list(range(1, q_total)), f"Invalid census intervals for T={t}")
        require(census.N_q.tolist() == raw.N_q.iloc[:-1].tolist(), "Census packet count mismatch")
        require(census.N_previous.tolist() == raw.N_previous.iloc[:-1].tolist(), "Census prior count mismatch")
        require(((census.distinct_current <= census.N_q)
                 & (census.distinct_previous <= census.N_previous)).all(), "Invalid distinct counts")
        census["exact_bytes"] = census.requested_bytes + census.map_object_bytes
        # The assignment metric counts two vectors and one cache. Track other costs separately.
        for k in WIDTHS:
            vectors = 2 * k * sizes["double"]
            cache = sizes["entry"] * 4096
            row_seeds = 2 * k * sizes["row_seed"]
            objects = 2 * sizes["sketch_object"] + sizes["cache_object"]
            scratch = k * sizes["double"]
            storage.append({
                "T (s)": t, "Filas": k, "Dos vectores (bytes)": vectors,
                "Capacidad de caché": 4096, "Caché (bytes)": cache,
                "Memoria del algoritmo (bytes)": vectors + cache,
                "Semillas de dos sketches (bytes)": row_seeds,
                "Temporal de mediana (bytes)": scratch,
                "Objetos de streaming (bytes)": objects,
                "Streaming con sobrecarga (bytes)": vectors + cache + row_seeds + objects + scratch,
                "Máximo de dos tablas exactas (bytes)": census.exact_bytes.max(),
                "Máximo de IP distintas por intervalo": census.distinct_current.max(),
                "Reducción de memoria frente a tablas exactas (%)": (
                    100 * (1 - (vectors + cache) / census.exact_bytes.max())
                    if not census.empty else np.nan
                ),
            })
    return pd.concat(exact, ignore_index=True), pd.DataFrame(storage)


def join(exact, sketches, seeds):
    """Validate one estimate per exact interval, seed and sketch width, then compute errors."""
    keys = ["T", "q", "N_q", "N_previous"]
    rows = []
    for seed, sketch in zip(seeds, sketches, strict=True):
        require(sketch.seed.eq(seed).all() and sketch.k.isin(WIDTHS).all(), "Unexpected seed or k")
        require(len(sketch) == len(exact) * len(WIDTHS), f"Unexpected estimate count for seed {seed}")
        for k in WIDTHS:
            estimate = sketch[sketch.k == k]
            # An outer join catches missing rows and mismatched counts on either side.
            data = exact.merge(estimate, on=keys, how="outer", validate="one_to_one", indicator=True)
            require(data._merge.eq("both").all(), f"Exact/estimated intervals differ for seed {seed}, k={k}")
            data = data.drop(columns="_merge")
            require((np.isfinite(data.estimated_L1) & data.estimated_L1.ge(0)).all(), "Invalid estimate")
            # A zero exact distance makes relative metrics undefined; retain the original row.
            positive = data.L_q.where(data.L_q > 0)
            total = data.N_q + data.N_previous
            data["absolute_relative_error"] = (data.estimated_L1 - data.L_q).abs() / positive
            data["ratio"] = data.estimated_L1 / positive
            data["estimated_normalized"] = data.estimated_L1 / total.where(total > 0)
            rows.append(data)
    return pd.concat(rows, ignore_index=True)


def summarize(observations):
    """Pool interval and seed observations within each T and k for descriptive statistics."""
    rows = []
    for t in DURATIONS:
        for k in WIDTHS:
            group = observations[(observations.T_seconds == t) & (observations.k == k)]
            count = group.ratio.count()
            # Sample SD of estimated / exact L1 uses n - 1. The reference SD scales as k^-1/2.
            sd = group.ratio.std(ddof=1)
            theory = math.pi / (2 * math.sqrt(k))
            rows.append({
                "T (s)": t, "Filas": k, "Error relativo absoluto medio": group.absolute_relative_error.mean(),
                # Interpolate between adjacent ordered errors at fractional percentile ranks.
                "Percentil 95 del error": group.absolute_relative_error.quantile(0.95, interpolation="linear"),
                "Desviación estándar del cociente": sd, "Desviación estándar teórica": theory,
                "Diferencia empírica menos teórica": sd - theory, "Observaciones totales": len(group),
                "Observaciones válidas": count, "Observaciones excluidas": len(group) - count,
            })
    return pd.DataFrame(rows)


# Figure settings stay local to the report and avoid selecting a GUI backend.
SKETCH_STYLE = {
    32: ("#0072B2", "o", "-", ""),
    128: ("#D55E00", "s", "--", "//"),
    512: ("#009E73", "^", "-.", ".."),
}
INK = "#202C39"


def report_figure(width, height, title):
    """Create a white, constrained-layout figure with a consistent report heading."""
    from matplotlib.figure import Figure

    fig = Figure(figsize=(width, height), layout="constrained", facecolor="white")
    fig.suptitle(title, fontsize=15, fontweight="bold", color=INK)
    return fig


def style_axis(axis, grid="y"):
    """Keep guides visible while reducing competing borders and tick marks."""
    axis.set_axisbelow(True)
    axis.grid(axis=grid, color="#DDE4EB", linewidth=0.65)
    axis.spines[["top", "right"]].set_visible(False)
    axis.spines[["left", "bottom"]].set_color("#A8B4C0")
    axis.tick_params(length=3, labelsize=10, colors=INK)


def save_figure(out, name, fig):
    """Save 300 DPI raster and vector versions and return the PNG path for display."""
    for extension in ("png", "pdf"):
        fig.savefig(out / f"{name}.{extension}", dpi=300)
    return out / f"{name}.png"


def temporal_plot(out, name, exact, series, limits, seed=None, duration=None):
    """Draw the shared temporal layout for one seed or for observed seed ranges."""
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator, PercentFormatter

    dispersion = seed is None
    title = "Cambio normalizado del tráfico entre intervalos consecutivos"
    if duration is not None:
        title += f" (T = {duration} s)"
    fig = report_figure(11.4, 8.0 if duration is None else 5.3, title)
    legend, charts = fig.subfigures(2, 1, height_ratios=[1, 10] if duration is None else [1, 6])
    if duration is None:
        panels = charts.subplots(2, 2, sharex=True, sharey=True).flat
        durations = DURATIONS
    else:
        panels = (charts.subplots(),)
        durations = (duration,)
    for t, panel in zip(durations, panels, strict=True):
        data = exact[exact["T"] == t].sort_values("q")
        for k, (color, marker, line, _) in SKETCH_STYLE.items():
            subset = series[(series.T_seconds == t) & (series.k == k)].sort_values("q")
            elapsed = subset.q * t
            if dispersion:
                panel.fill_between(elapsed, subset.minimum, subset.maximum, color=color,
                                   alpha=0.14, linewidth=0)
                # A single observed interval has no area to shade.
                if len(subset) == 1:
                    panel.vlines(elapsed, subset.minimum, subset.maximum, color=color, alpha=0.35)
            panel.plot(elapsed, subset.estimated_normalized, color=color, linestyle=line,
                       marker=None if len(subset) > 45 else marker,
                       markevery=max(1, len(subset) // 8), markersize=4, linewidth=1.3)
        panel.plot(data.q * t, data.exact_normalized, color=INK, lw=2.5,
                   marker="." if len(data) < 2 else None, markersize=5, zorder=4)
        if data.empty:
            panel.text(0.5, 0.5, "Sin comparaciones cerradas", ha="center",
                       color="#526476", transform=panel.transAxes)
        if duration is None:
            panel.set_title(f"T = {t} s", loc="left", fontsize=13, fontweight="bold")
        panel.set_ylim(*limits)
        panel.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        panel.yaxis.set_major_locator(MaxNLocator(6))
        style_axis(panel)
        panel.tick_params(labelsize=12)

    handles = [Line2D([], [], color=INK, lw=2.5, label="Exacto")]
    for k, (color, _, line, _) in SKETCH_STYLE.items():
        label = f"Mediana k = {k}" if dispersion else f"k = {k}"
        handles.append(Line2D([], [], color=color, linestyle=line, lw=1.5, label=label))
    if dispersion:
        handles.append(Patch(facecolor="#617587", alpha=0.2, label="Banda: mínimo a máximo"))
    subtitle = ("Mediana y rango mínimo-máximo de las cinco semillas" if dispersion
                else f"Estimaciones con semilla {seed}")
    legend.legend(handles=handles, loc="center", ncols=len(handles), frameon=False, fontsize=11,
                  handlelength=2.7, columnspacing=1.6, title=subtitle, title_fontsize=12)
    charts.supxlabel("Tiempo transcurrido al cierre (s)", fontsize=13)
    charts.supylabel("Cambio normalizado (%)", fontsize=13)
    return save_figure(out, name, fig)


def temporal_figures(out, exact, observations, seeds):
    """Export comparable seed views and group full-run dispersion by T, k and interval."""
    values = pd.concat([exact.exact_normalized, observations.estimated_normalized]).dropna()
    low, high = (values.min(), values.max()) if not values.empty else (0, 1)
    margin = 0.04 * (high - low or 1)
    limits = (low - margin, high + margin)
    figures = {"temporal": temporal_plot(out, "cambio_temporal", exact,
                                       observations[observations.seed == 42], limits, seed=42)}
    for seed in seeds:
        name = f"cambio_temporal_seed{seed}"
        if seed == 42:
            for extension in ("png", "pdf"):
                copyfile(out / f"cambio_temporal.{extension}", out / f"{name}.{extension}")
            figures[f"seed{seed}"] = out / f"{name}.png"
        else:
            figures[f"seed{seed}"] = temporal_plot(out, name, exact,
                                                 observations[observations.seed == seed], limits, seed=seed)
    # These pointwise summaries are used only for plotting. Accuracy uses all individual estimates.
    dispersion = (observations.groupby(["T_seconds", "k", "q"])["estimated_normalized"]
                  .agg(minimum="min", estimated_normalized="median", maximum="max").reset_index())
    figures["dispersion"] = temporal_plot(out, "cambio_temporal_semillas", exact, dispersion, limits)
    for t in DURATIONS:
        figures[f"T{t}"] = temporal_plot(out, f"cambio_temporal_T{t}", exact, dispersion, limits,
                                        duration=t)
    return figures


def matched_cache_summary(timing):
    """Summarize matched first-interval repetitions and compare against B=0."""
    matched = timing[timing.Cobertura == "Primer intervalo"]
    summary = matched.groupby("Capacidad de caché").median(numeric_only=True).reindex(CAPACITIES)
    summary["Aceleración (×)"] = summary["Paquetes por segundo"] / summary.loc[0, "Paquetes por segundo"]
    return summary.reset_index()


def comparison_figures(out, summary, memory, timing):
    """Export comparable views of accuracy, dispersion, memory and benchmark results."""
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FuncFormatter, PercentFormatter

    figures = {}
    positions = np.arange(len(DURATIONS))

    fig = report_figure(10.0, 4.5, "Error relativo absoluto por duración y número de filas")
    legend, charts = fig.subfigures(2, 1, height_ratios=[1, 8])
    axes = charts.subplots(1, 2, sharey=True)
    for panel, column, heading in (
        (axes[0], "Error relativo absoluto medio", "Media"),
        (axes[1], "Percentil 95 del error", "Percentil 95"),
    ):
        for index, (k, (color, _, _, hatch)) in enumerate(SKETCH_STYLE.items()):
            values = summary[summary.Filas == k].set_index("T (s)").reindex(DURATIONS)[column]
            panel.bar(positions + (index - 1) * 0.24, values, width=0.22, color=color,
                      edgecolor=INK, linewidth=0.35, hatch=hatch, label=f"k = {k}")
        panel.set(title=heading, xlabel="Duración T (s)", xticks=positions, xticklabels=DURATIONS)
        panel.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        style_axis(panel)
    # Set the shared baseline after both panels have contributed their range.
    axes[0].set_ylim(bottom=0)
    axes[0].set_ylabel("Error relativo absoluto (%)")
    handles, labels = axes[0].get_legend_handles_labels()
    legend.legend(handles, labels, loc="center", ncols=3, frameon=False)
    figures["error"] = save_figure(out, "error", fig)

    fig = report_figure(8.9, 4.5, "Dispersión del cociente estimado/exacto")
    legend, charts = fig.subfigures(2, 1, height_ratios=[1, 8])
    panel = charts.subplots()
    x = np.arange(len(WIDTHS))
    theory = summary.drop_duplicates("Filas").set_index("Filas").reindex(WIDTHS)
    panel.plot(x, theory["Desviación estándar teórica"], color=INK, linestyle="--",
               marker="_", linewidth=1.6, label=r"Teórica: $\pi/(2\sqrt{k})$")
    reference = panel.lines[0]
    handles = [reference]
    for index, (t, marker) in enumerate(zip(DURATIONS, ("o", "s", "^", "D"), strict=True)):
        group = summary[summary["T (s)"] == t].set_index("Filas").reindex(WIDTHS)
        if not group["Desviación estándar del cociente"].notna().any():
            continue
        panel.scatter(x + (index - 1.5) * 0.12, group["Desviación estándar del cociente"],
                      c=[style[0] for style in SKETCH_STYLE.values()], marker=marker,
                      s=52, edgecolor=INK, linewidth=0.65, zorder=3)
        handles.append(Line2D([], [], marker=marker, linestyle="none", color=INK, label=f"T = {t} s"))
    panel.set(xlabel="Número de filas (k)", ylabel="Desviación estándar del cociente (%)",
              xticks=x, xticklabels=WIDTHS)
    panel.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    style_axis(panel)
    panel.set_ylim(bottom=0)
    legend.legend(handles=handles, loc="center", ncols=5, frameon=False, fontsize=10)
    figures["desviacion"] = save_figure(out, "desviacion", fig)

    fig = report_figure(11.1, 4.7, "Memoria por estructura y duración del intervalo")
    parts, comparison = fig.subplots(1, 2)
    sketch = memory.drop_duplicates("Filas").set_index("Filas").reindex(WIDTHS)
    cache = sketch["Caché (bytes)"] / 1024
    vectors = sketch["Dos vectores (bytes)"] / 1024
    totals = sketch["Memoria del algoritmo (bytes)"] / 1024
    parts.barh(x, cache, height=0.54, color="#D8E0E7", edgecolor="#8593A0", label="Caché")
    stack = parts.barh(x, vectors, left=cache, height=0.54,
                       color=[style[0] for style in SKETCH_STYLE.values()], label="Dos vectores")
    parts.bar_label(stack, labels=[f"{value:g} KiB" for value in totals], padding=5, fontsize=10)
    parts.set(title="Memoria del algoritmo de Cauchy", yticks=x,
              yticklabels=[f"k = {k}" for k in WIDTHS], xlim=(0, totals.max() * 1.25),
              xlabel="Memoria (KiB)\nIndependiente de T y de la cantidad de IP de destino")
    parts.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncols=2, frameon=False,
                 title=f"Caché de {int(sketch['Capacidad de caché'].iloc[0]):,} entradas".replace(",", " "))

    pairs = memory[memory.Filas == 512].set_index("T (s)").reindex(DURATIONS)
    exact_mib = pairs["Máximo de dos tablas exactas (bytes)"] / 1024**2
    reductions = pairs["Reducción de memoria frente a tablas exactas (%)"]
    bars = comparison.barh(positions, exact_mib.fillna(0), height=0.54, color=INK)
    comparison.bar_label(bars, padding=5, fontsize=10, labels=[
        f"{mib:.2f} MiB\n{reduction:.2f} % menos con k=512" if np.isfinite(mib) else "Sin medición"
        for mib, reduction in zip(exact_mib, reductions, strict=True)
    ])
    comparison.set(title="Memoria de las tablas hash exactas", yticks=positions,
                   yticklabels=[f"T = {t} s" for t in DURATIONS],
                   xlim=(0, max(exact_mib.max(), 1e-6) * 1.48),
                   xlabel="Memoria (MiB)\nMáximo de las dos tablas al cierre del intervalo")
    for panel in (parts, comparison):
        panel.invert_yaxis()
        style_axis(panel, grid="x")
    figures["memoria"] = save_figure(out, "memoria", fig)

    matched = matched_cache_summary(timing)
    packets = f"{int(matched['Paquetes'].iloc[0]):,}".replace(",", " ")
    title = f"Comparación del caché en el primer intervalo (T = 60 s, k = 512)\n{packets} paquetes por capacidad"
    fig = report_figure(11.1, 4.7, title)
    efficiency, throughput = fig.subplots(1, 2)
    labels = ["Sin caché\n(B=0)", "256", "4 096", "65 536"]
    bar_colors = ["#8C97A3", "#0072B2", "#0072B2", "#0072B2"]

    fraction = matched["Fracción de actualizaciones"]
    bars = efficiency.bar(positions, fraction, width=0.64, color=bar_colors)
    efficiency.bar_label(bars, labels=[f"{value:.2%}" for value in fraction], padding=5, fontsize=11)
    efficiency.set(title="Fracción de llamadas al sketch", ylabel="Llamadas por paquete (%)",
                   ylim=(0, fraction.max() * 1.18))
    efficiency.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))

    packets_per_second = matched["Paquetes por segundo"]
    bars = throughput.bar(positions, packets_per_second, width=0.64, color=bar_colors)
    throughput.bar_label(bars, padding=5, fontsize=11, labels=[
        f"{value:,.0f}".replace(",", " ") + f"\n{speedup:.2f}×"
        for value, speedup in zip(packets_per_second, matched["Aceleración (×)"], strict=True)
    ])
    throughput.set(title="Rendimiento del algoritmo", ylabel="Rendimiento (paquetes/s)",
                   ylim=(0, packets_per_second.max() * 1.24))
    throughput.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}".replace(",", " ")))
    for panel, cue in ((efficiency, "Menor es mejor"), (throughput, "Mayor es mejor · Aceleración respecto a B=0")):
        panel.set(xticks=positions, xticklabels=labels, xlabel=f"Capacidad B (entradas)\n{cue}")
        style_axis(panel)
    figures["cache"] = save_figure(out, "cache", fig)
    return figures


def benchmarks(out, manifest, sizes, exact):
    """Check coverage and projections across cache sizes and return one row per timing sample."""
    rows = []
    baseline = {}
    first_packets = int(pd.read_csv(out / "exact_raw_60.csv", nrows=1).N_q.iloc[0])
    for rep in range(1, manifest["repetitions"] + 1):
        first = json.loads((out / f"bench_first_0_{rep}.json").read_text())
        phases = (("first", CAPACITIES), ("full", CAPACITIES[1:]))
        for phase, capacities in phases:
            target = 1 if phase == "first" else interval_count(manifest["trace"]["used_duration_us"], 60) - 1
            reference = first_packets if phase == "first" else (
                first_packets + exact.loc[exact["T"] == 60, "N_q"].sum())
            for b in capacities:
                data = json.loads((out / f"bench_{phase}_{b}_{rep}.json").read_text())
                require(data["packets"] == reference and data["intervals"] == target
                        and len(data["distances"]) == target, "Benchmark coverage differs")
                require(0 <= data["flush_updates"] <= data["updates"] <= data["packets"]
                        and data["seconds"] > 0, "Invalid benchmark counters")
                require(b != 0 or (data["updates"] == data["packets"] and data["flush_updates"] == 0),
                        "No-cache counters differ")
                require(len(data["first_rows"]) == 512, "Invalid projection size")
                require(np.allclose(data["first_rows"], first["first_rows"], rtol=1e-8, atol=1e-6),
                        f"First-interval projection differs for B={b}")
                expected = baseline.setdefault((phase, rep), data["distances"])
                require(np.allclose(data["distances"], expected, rtol=1e-8, atol=1e-6),
                        f"Benchmark estimates differ for B={b}")
                rows.append({"Cobertura": "Primer intervalo" if phase == "first" else "Intervalos cerrados",
                             "Repetición": rep, "Capacidad de caché": b, "Intervalos": data["intervals"],
                             "Paquetes": data["packets"], "Actualizaciones": data["updates"],
                             "Actualizaciones al vaciar": data["flush_updates"],
                             "Fracción de actualizaciones": data["updates"] / data["packets"],
                             "Tiempo (s)": data["seconds"],
                             "Paquetes por segundo": data["packets"] / data["seconds"],
                             "Caché (bytes)": b * sizes["entry"],
                             "Dos vectores (bytes)": 2 * 512 * sizes["double"],
                             "Memoria del algoritmo (bytes)": 2 * 512 * sizes["double"] + b * sizes["entry"]})
    return pd.DataFrame(rows)


def load_manifest(out):
    """Load the saved run configuration, independently of the original trace and its path."""
    manifest = json.loads((out / "manifest.json").read_text())
    require(manifest.get("mode") == "full", "Expected a completed full results directory")
    expected = {"durations": list(DURATIONS), "widths": list(WIDTHS),
                "seeds": list(SEEDS),
                "benchmark_capacities": list(CAPACITIES), "accuracy_capacity": 4096}
    for field, value in expected.items():
        require(manifest.get(field) == value, f"Missing or unexpected configuration: {field}")
    require(isinstance(manifest.get("repetitions"), int) and manifest["repetitions"] > 0,
            "Expected a positive benchmark repetition count")
    trace = manifest["trace"]
    require(0 < trace["used_packets"] <= trace["packets"]
            and 0 <= trace["used_duration_us"] <= trace["duration_us"],
            "Invalid trace coverage in manifest")
    require(trace["used_packets"] == trace["packets"] and trace["used_duration_us"] == trace["duration_us"],
            "The full run manifest describes a partial trace")
    return manifest


def analyze(source, manifest=None, *, out=None):
    """Validate saved inputs, export report files and return tables and PNG paths for display."""
    out = source if out is None else out
    manifest = load_manifest(source) if manifest is None else manifest
    trace = manifest["trace"]
    sizes = json.loads((source / "sizes.json").read_text())
    exact, memory = exact_and_memory(source, trace, sizes)
    seeds = manifest["seeds"]
    columns = ("T", "k", "seed", "q", "N_q", "N_previous", "estimated_L1")
    sketches = [read_table(source / f"seed_{seed}.csv", columns) for seed in seeds]
    observations = join(exact, sketches, seeds)
    observations = observations.rename(columns={"T": "T_seconds"})
    timing = benchmarks(source, manifest, sizes, exact)
    summary = summarize(observations).merge(memory, on=["T (s)", "Filas"], validate="one_to_one")
    coverage = pd.DataFrame([
        {"T (s)": t, "Duración de la traza (s)": trace["duration_us"] / 1e6,
         "Duración analizada (s)": trace["used_duration_us"] / 1e6,
         "Intervalos": interval_count(trace["used_duration_us"], t),
         "Comparaciones": (exact["T"] == t).sum()}
        for t in DURATIONS])
    out.mkdir(parents=True, exist_ok=True)
    for frame, filename in ((exact, "exact_filtered.csv"), (observations, "observations.csv"),
                            (summary, "resumen.csv"), (coverage, "cobertura.csv"),
                            (timing, "rendimiento.csv")):
        write(frame, out, filename)
    figures = temporal_figures(out, exact, observations, seeds)
    figures.update(comparison_figures(out, summary, memory, timing))
    implementation = {
        "accuracy_cache_payload_bytes": 4096 * sizes["entry"],
        "accuracy_sketch_values_bytes": 512 * sizes["double"],
        "accuracy_row_seeds_bytes": 512 * sizes["row_seed"],
        "accuracy_window_objects_bytes": sizes["accuracy_windows"],
        "accuracy_estimator_scratch_max_bytes": 512 * sizes["double"],
        "accuracy_sketch_and_cache_objects_bytes": sizes["sketch_object"] + sizes["cache_object"],
        "scan_block_bytes": sizes["scan_buffer"],
        "benchmark_first_vector_bytes": 512 * sizes["double"],
        "benchmark_distance_count_full": interval_count(trace["used_duration_us"], 60) - 1,
    }
    (out / "memoria_implementacion.json").write_text(json.dumps(implementation, indent=2) + "\n")
    return {"exact": exact, "observations": observations, "summary": summary, "memory": memory,
            "coverage": coverage, "timing": timing, "implementation": implementation, "figures": figures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing the saved campaign")
    parser.add_argument("--out", type=Path, help="Directory for derived tables and figures (default: source)")
    args = parser.parse_args()
    report = analyze(args.source.expanduser().resolve(),
                     out=args.out.expanduser().resolve() if args.out else None)
    print(f"Generated 6 derived tables/metadata files and {len(report['figures'])} figures (PNG and PDF).")


if __name__ == "__main__":
    main()
