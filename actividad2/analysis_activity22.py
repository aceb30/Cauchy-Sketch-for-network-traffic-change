"""Analyze Activity 2.2 from lightweight results, using Activity 2.1 plot styles."""

import argparse
import json
from pathlib import Path
from ipaddress import IPv4Address

import numpy as np
import pandas as pd

from analysis_activity21 import INK, SKETCH_STYLE, require, save_figure, style_axis
from run_activity21 import interval_count

PAIRS = ((25, 26), (26, 30))
PROTOCOLS = {1: "ICMP", 6: "TCP", 17: "UDP", 47: "GRE", 50: "ESP"}
BLUE, ORANGE, GREEN = (style[0] for style in SKETCH_STYLE.values())
RAW_FILES = ("days_manifest.json", "coverage.csv", "sketches.csv", "exact.csv", "exact_full.csv",
             "top_ips.csv", "protocols.csv", "ports.csv", "within_26.csv")
TABLE_NAMES = ("cobertura_dias", "comparacion_intervalos", "comparacion_completa", "cambios_temporales",
               "resumen_cambios", "resumen_semillas", "aportes_ip", "protocolos_destinos",
               "puertos_principales", "cambios_protocolos", "cambios_puertos", "contraste_dias",
               "resumen_protocolos")
REPORT_FIGURES = ("dias_intervalos", "dias_trazas_completas", "dias_y_minutos", "dias_y_minutos_media",
                  "dias_semillas", "dias_semillas_error", "dias_aportes_ip_25_26", "dias_aportes_ip",
                  "dias_protocolos_puertos", "dias_protocolos_absolutos")
INTERVAL_METRICS = ("L1", "cambio", "error")
IP_METRICS = ("volumen", "diferencia", "acumulado")
TRAFFIC_METRICS = ("protocolos", "tcp_destino", "tcp_origen", "udp_destino", "udp_origen")
FIGURE_NAMES = (
    *REPORT_FIGURES,
    *(f"dias_{a}_{b}_{metric}" for a, b in PAIRS for metric in INTERVAL_METRICS),
    "dias_trazas_completas_L1", "dias_trazas_completas_cambio",
    "dias_y_minutos_exacto", "dias_y_minutos_estimado", "dias_semillas_25_26", "dias_semillas_26_30",
    *(f"dias_aportes_ip_{a}_{b}_{metric}" for a, b in PAIRS for metric in IP_METRICS),
    *(f"dias_{metric}" for metric in TRAFFIC_METRICS),
)
ESTIMATES = ("Cambio exacto", "Cambio estimado")
SCOPES = ("25/26", "26 consecutivos", "26/30")


def compare(exact, sketches, config, coverage, full=False):
    """Join exact counts with common and mismatched coordinate differences."""
    rows = [f"y{i}" for i in range(config["k"])]
    seed, other = config["seed"], config["other_seed"]
    vectors, counts = {}, {}
    for day, day_rows in sketches.groupby("day"):
        for key, group in day_rows.groupby("seed"):
            if full:
                vectors[day, key, 0] = group[rows].to_numpy().sum(axis=0)
                counts[day, key, 0] = int(group.packets.sum())
            else:
                for q, record in group[group.closed == 1].set_index("q").iterrows():
                    vectors[day, key, q] = record[rows].to_numpy(dtype=float)
                    counts[day, key, q] = int(record.packets)

    expected = {(a, b, q) for a, b in PAIRS
                for q in ([0] if full else range(1, min(coverage.loc[a, "closed"], coverage.loc[b, "closed"]) + 1))}
    actual = set(exact[["day_a", "day_b", "q"]].itertuples(index=False, name=None))
    require(expected == actual and len(exact) == len(expected), "Unexpected exact comparison coverage")
    result = []
    for a, b, q, n_a, n_b, l1 in exact.itertuples(index=False, name=None):
        left, right = (a, seed, q), (b, seed, q)
        mixed_a, mixed_b = (a, other if a == 26 else seed, q), (b, other if b == 26 else seed, q)
        require((counts[left], counts[right]) == (n_a, n_b)
                and (counts[mixed_a], counts[mixed_b]) == (n_a, n_b), "Sketch/exact packet counts differ")
        total, volume = n_a + n_b, abs(n_a - n_b)
        require(volume <= l1 <= total, "Exact L1 violates count bounds")
        estimate = np.median(np.abs(vectors[left] - vectors[right]))
        mixed = np.median(np.abs(vectors[mixed_a] - vectors[mixed_b]))
        result.append({
            "Días": f"{a}/{b}", "Intervalo": q, "Paquetes A": n_a, "Paquetes B": n_b,
            "Diferencia de volumen": volume, "L1 exacta": l1, "L1 estimada": estimate,
            "Error absoluto": abs(estimate - l1),
            "Error relativo": abs(estimate - l1) / l1 if l1 else np.nan,
            "Cambio exacto": l1 / total if total else np.nan,
            "Cambio estimado": estimate / total if total else np.nan,
            "Semillas distintas (inválido)": mixed,
            "Desviación relativa con semillas distintas": abs(mixed - l1) / l1 if l1 else np.nan,
            "Semillas distintas / volumen total": mixed / total if total else np.nan,
        })
    return pd.DataFrame(result)


def validate_inputs(config, coverage, sketches):
    """Check stored vectors, closed interval flags and coverage against trace metadata."""
    rows = [f"y{i}" for i in range(config["k"])]
    require(list(sketches.columns) == ["day", "q", "packets", "closed", "seed", *rows]
            and np.isfinite(sketches[rows]).all().all(), "Invalid sketch vectors")
    require(set(coverage.index) == {25, 26, 30} and len(coverage) == 3, "Unexpected days in coverage")
    expected = {(day, config["seed"]) for day in coverage.index} | {(26, config["other_seed"])}
    require(set(sketches.groupby(["day", "seed"]).groups) == expected, "Unexpected day or seed in sketches")
    for day, meta in coverage.iterrows():
        trace = config["traces"][str(day)]
        require(all(meta[key] == trace[key] for key in ("duration_us", "start_us", "packets")),
                f"Trace coverage mismatch for day {day}")
        q_total = interval_count(meta.duration_us, config["T"])
        require(meta.intervals == q_total and meta.closed == q_total - 1, "Invalid closed interval count")
        for _, group in sketches[sketches.day == day].groupby("seed"):
            group = group.sort_values("q")
            require(group.q.tolist() == list(range(1, q_total + 1))
                    and group.closed.tolist() == [1] * (q_total - 1) + [0]
                    and group.packets.ge(0).all() and group.packets.sum() == meta.packets,
                    f"Invalid interval coverage for day {day}")


def contributors(raw, complete):
    """Compute percentages and display anonymized IPv4 labels in dotted notation."""
    result = []
    for (a, b), group in raw.groupby(["day_a", "day_b"], sort=True):
        label = f"{a}/{b}"
        total = complete.loc[complete["Días"] == label, "L1 exacta"].item()
        group = group.sort_values("rank")
        changed = group[f"n{b}"] - group[f"n{a}"]
        absolute = changed.abs()
        order = list(zip(-absolute, group.ip))
        require(order == sorted(order) and 0 < len(group) <= 10
                and group["rank"].tolist() == list(range(1, len(group) + 1))
                and absolute.sum() <= total, "Invalid contribution ranking")
        result.append(pd.DataFrame({
            "Días": label, "Puesto": group["rank"], "IP anonimizada": group.ip.map(lambda x: str(IPv4Address(int(x)))),
            "Paquetes A": group[f"n{a}"], "Paquetes B": group[f"n{b}"], "Diferencia B - A": changed,
            "Aporte a L1": absolute, "Fracción de L1": absolute / total,
            "Fracción acumulada": absolute.cumsum() / total,
        }))
    columns = ["Días", "Puesto", "IP anonimizada", "Paquetes A", "Paquetes B", "Diferencia B - A",
               "Aporte a L1", "Fracción de L1", "Fracción acumulada"]
    return pd.concat(result, ignore_index=True) if result else pd.DataFrame(columns=columns)


def traffic_tables(raw_top, protocol, port):
    """Reconcile selected destinations and summarize protocol and port changes."""
    selected = raw_top[(raw_top.day_a == 26) & (raw_top.day_b == 30)]
    expected = selected.set_index("ip")[["n25", "n26", "n30"]]
    require(set(protocol.ip) <= set(expected.index) and set(port.ip) <= set(expected.index),
            "Traffic results include unselected destinations")
    keys = ["day", "ip", "protocol"]
    require(not protocol.duplicated(keys).any() and not port.duplicated([*keys, "direction", "port"]).any()
            and protocol.unavailable_ports.between(0, protocol.packets).all()
            and port.port.between(0, 65535).all() and port.packets.gt(0).all()
            and port.protocol.isin([6, 17]).all() and port.direction.isin(["source", "destination"]).all(),
            "Invalid traffic measurements")
    for day in (25, 26, 30):
        total = protocol[protocol.day == day].groupby("ip").packets.sum()
        require(total.reindex(expected.index, fill_value=0).eq(expected[f"n{day}"]).all(),
                "Protocol counts differ from exact destination counts")
    transport = protocol[protocol.protocol.isin([6, 17])].set_index(keys)
    for direction in ("source", "destination"):
        counts = port[port.direction == direction].groupby(keys).packets.sum()
        available = transport.packets - transport.unavailable_ports
        require(available.sub(counts, fill_value=0).eq(0).all(), "Port counts do not reconcile")

    protocol = protocol.copy()
    protocol["fraction"] = protocol.packets / protocol.groupby(["day", "ip"]).packets.transform("sum")
    for frame in (protocol, port):
        frame["ip"] = frame.ip.map(lambda x: str(IPv4Address(int(x))))
        frame["protocol"] = frame.protocol.map(lambda x: PROTOCOLS.get(x, str(x)))
    headings = {"day": "Día", "ip": "IP anonimizada", "protocol": "Protocolo", "packets": "Paquetes",
                "fraction": "Fracción del destino", "unavailable_ports": "Puertos sin dato",
                "port": "Puerto", "direction": "Campo"}
    protocol = protocol.rename(columns=headings)
    port["direction"] = port.direction.map({"source": "Origen", "destination": "Destino"})
    port = port.rename(columns=headings)
    ports_ranked = port.sort_values(["Paquetes", "Puerto"], ascending=[False, True])
    leading = ports_ranked.groupby(["Día", "IP anonimizada", "Protocolo", "Campo"], sort=False).head(3)

    def changes(frame, keys):
        table = (frame.pivot_table(index=keys, columns="Día", values="Paquetes", aggfunc="sum")
                 .reindex(columns=[25, 26, 30]).fillna(0).astype("int64")
                 .rename(columns=lambda day: f"Paquetes {day}").reset_index())
        table["Cambio 30 - 26"] = table["Paquetes 30"] - table["Paquetes 26"]
        table["Cambio 30 - 25"] = table["Paquetes 30"] - table["Paquetes 25"]
        return table.sort_values("Cambio 30 - 26", key=lambda counts: counts.abs(), ascending=False)

    return {"protocols": protocol, "ports": port, "leading_ports": leading,
            "protocol_changes": changes(protocol, ["IP anonimizada", "Protocolo"]),
            "port_changes": changes(port, ["IP anonimizada", "Protocolo", "Campo", "Puerto"])}


def analyze_days(source, out=None):
    """Rebuild Activity 2.2 tables and figures without traces or compilation."""
    out = source if out is None else out
    manifest = json.loads((source / "days_manifest.json").read_text())
    config = manifest["config"]

    def load(name):
        return pd.read_csv(source / f"{name}.csv")

    coverage = load("coverage").set_index("day").sort_index()
    sketches = load("sketches")
    validate_inputs(config, coverage, sketches)
    intervals = compare(load("exact"), sketches, config, coverage)
    complete = compare(load("exact_full"), sketches, config, coverage, full=True).drop(columns="Intervalo")
    within = load("within_26")
    q = list(range(2, coverage.loc[26, "closed"] + 1))
    require(within.q.tolist() == q and within.T_seconds.eq(config["T"]).all()
            and within.k.eq(512).all() and within.seed.eq(42).all(), "Invalid Activity 2.1 baseline intervals")
    common = sketches[(sketches.day == 26) & (sketches.seed == config["seed"])].set_index("q")
    require(within.N_q.tolist() == common.loc[q, "packets"].tolist()
            and within.N_previous.tolist() == common.loc[[i - 1 for i in q], "packets"].tolist(),
            "Activity 2.1 baseline counts differ")
    # Preserve q=1 only for cross-day comparisons.
    temporal = intervals[["Días", "Intervalo", "Cambio exacto", "Cambio estimado"]].rename(columns={"Días": "Alcance"})
    same_day = within[["q", "exact_normalized", "estimated_normalized"]].copy()
    same_day.columns = ["Intervalo", "Cambio exacto", "Cambio estimado"]
    same_day["Alcance"] = "26 consecutivos"
    temporal = pd.concat([temporal, same_day], ignore_index=True)
    temporal_summary = temporal.groupby("Alcance")[["Cambio exacto", "Cambio estimado"]].agg(["mean", "median", "min", "max"])
    labels = {"mean": "media", "median": "mediana", "min": "mínimo", "max": "máximo"}
    temporal_summary.columns = [f"{metric} ({labels[stat]})" for metric, stat in temporal_summary.columns]
    temporal_summary = temporal_summary.reset_index()
    raw_top = load("top_ips")
    top = contributors(raw_top, complete)
    traffic = traffic_tables(raw_top, load("protocols"), load("ports"))
    seed_summary = (intervals.groupby("Días")[["Error relativo", "Desviación relativa con semillas distintas",
                                              "Semillas distintas / volumen total"]].mean().reset_index())
    trace_table = coverage.reset_index().rename(columns={"day": "Día", "packets": "Paquetes", "intervals": "Intervalos",
                                                        "closed": "Cerrados"})
    trace_table["Duración (s)"] = trace_table.pop("duration_us") / 1e6
    trace_table = trace_table.drop(columns="start_us")
    tables = {"cobertura_dias": trace_table, "comparacion_intervalos": intervals,
              "comparacion_completa": complete, "cambios_temporales": temporal,
              "resumen_cambios": temporal_summary, "resumen_semillas": seed_summary, "aportes_ip": top,
              "protocolos_destinos": traffic["protocols"], "puertos_principales": traffic["leading_ports"],
              "cambios_protocolos": traffic["protocol_changes"], "cambios_puertos": traffic["port_changes"]}
    contrast = intervals.groupby("Días").agg(
        **{"Comparaciones": ("Intervalo", "size"), "Error relativo (media)": ("Error relativo", "mean"),
           "Error relativo (máximo)": ("Error relativo", "max"),
           "Cambio exacto (media)": ("Cambio exacto", "mean"),
           "Cambio estimado (media)": ("Cambio estimado", "mean")})
    tables["contraste_dias"] = contrast.join(
        complete.set_index("Días")[["L1 exacta", "L1 estimada", "Diferencia de volumen"]]).reset_index()

    protocol = (traffic["protocols"].groupby(["Protocolo", "Día"]).Paquetes.sum().unstack(fill_value=0)
                .reindex(index=["TCP", "UDP", "ICMP"], columns=[26, 30], fill_value=0))
    protocol.columns = ["Paquetes 26", "Paquetes 30"]
    protocol["Cambio 30 - 26"] = protocol["Paquetes 30"] - protocol["Paquetes 26"]
    protocol["Evolución"] = protocol["Cambio 30 - 26"].div(protocol["Paquetes 26"].replace(0, np.nan))
    tables["resumen_protocolos"] = protocol.reset_index()

    out.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(out / f"{name}.csv", index=False)
    return {"tables": tables, "figures": plot_days(out, tables, traffic, config["T"]), "config": config}


def plot_days(out, tables, traffic, duration):
    """Render the same panel functions in both combined and standalone layouts."""
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator, PercentFormatter, StrMethodFormatter

    figures = {}
    million = 1e6
    intervals = tables["comparacion_intervalos"]
    complete = tables["comparacion_completa"]
    temporal = tables["cambios_temporales"]
    seed_summary = tables["resumen_semillas"]
    top = tables["aportes_ip"]
    pairs = [f"{a}/{b}" for a, b in PAIRS]
    l1_label = "Distancia L1 (millones de paquetes)"
    change_label = "Cambio normalizado r (%)"
    error_label = "Error relativo (%)"
    interval_label = f"Intervalo de {duration} s (q)"
    estimate_colors = (INK, BLUE)
    day_colors = {25: GREEN, 26: BLUE, 30: ORANGE}

    def render(stem, heading, panels, size, shape=(1, 1), legend=False):
        fig = Figure(figsize=size, layout="constrained", facecolor="white")
        fig.get_layout_engine().set(w_pad=.18, h_pad=.16, wspace=.10, hspace=.14)
        if heading:
            fig.suptitle(heading, fontsize=19, fontweight="bold", color=INK)
        axes = fig.subplots(*shape, squeeze=False).flat
        entries = {}
        for i, ((title, draw), ax) in enumerate(zip(panels, axes)):
            grid = draw(ax)
            label = f"({chr(97 + i)})  {title}" if len(panels) > 1 else title
            ax.set_title(label, loc="left", fontsize=15, fontweight="bold", color=INK, pad=10)
            style_axis(ax, grid=grid or "y")
            for spine in ax.spines.values():
                spine.set(visible=True, color="#A8B4C0", linewidth=.7)
            ax.tick_params(labelsize=11)
            for axis in (ax.xaxis, ax.yaxis):
                axis.label.set(fontsize=12, color=INK)
            handles, labels = ax.get_legend_handles_labels()
            entries.update(zip(labels, handles))
        for ax in axes:
            ax.remove()
        if legend and entries:
            fig.legend(entries.values(), entries.keys(), loc="outside lower center",
                       ncols=min(3, len(entries)), frameon=False, fontsize=12)
        figures[stem] = save_figure(out, stem, fig)

    def family(stem, heading, specs, size, shape, single_size, legend=False):
        panels = [(title, draw) for _, title, draw in specs]
        render(stem, heading, panels, size, shape, legend)
        for name, title, draw in specs:
            render(name, None, [(title, draw)], single_size, legend=legend)

    def temporal_axis(ax, data, series, ylabel, limits, percent=False):
        for column, label, color, line in series:
            scale = 1 if percent else million
            ax.plot(data["Intervalo"], data[column] / scale, line, color=color, label=label,
                    linewidth=2, markersize=4.5)
        ax.set(xlabel=interval_label, ylabel=ylabel, ylim=limits,
               xticks=sorted(intervals.Intervalo.unique()))
        if percent:
            ax.yaxis.set_major_formatter(PercentFormatter(1))

    def limits(frame, columns, scale=1, zero=False):
        low, high = frame[columns].min().min() / scale, frame[columns].max().max() / scale
        pad = max((high - low) * .12, abs(high) * .005, 1e-9)
        return (0 if zero else low - pad, high + pad)

    def bars(ax, data, labels, columns, colors, ylabel, xlabel, names=None, scale=1,
             percent=False, decimals=2, reference=False):
        x = np.arange(len(data))
        step = .76 / len(columns)
        for i, (column, color, name) in enumerate(zip(columns, colors, names or columns, strict=True)):
            values = data[column] / scale
            group = ax.bar(x + (i - (len(columns) - 1) / 2) * step, values, width=step * .92,
                           color=color, label=name, zorder=2)
            digits = decimals[i] if isinstance(decimals, tuple) else decimals
            annotations = [f"{v:.{digits}%}" if percent else f"{v:,.{digits}f}" for v in values]
            text_options = {"bbox": {"facecolor": "white", "edgecolor": "none", "pad": .5}} if reference else {}
            ax.bar_label(group, labels=annotations, padding=4, fontsize=10, color=INK, zorder=4, **text_options)
        ax.set(xticks=x, xticklabels=labels, xlabel=xlabel, ylabel=ylabel,
               ylim=(0, max(data[columns].max().max() / scale, 1e-9) * 1.18))
        if percent:
            ax.yaxis.set_major_formatter(PercentFormatter(1))
        if reference:
            ax.axhline(1, color="#788795", linewidth=.9, linestyle="--", zorder=3)

    l1_columns = ["L1 exacta", "L1 estimada"]
    exact_series = ("L1 exacta", "L1 exacta", INK, "o-")
    interval_specs = []
    for pair in pairs:
        data = intervals[intervals["Días"] == pair]
        for key, title, series, ylabel, percent in (
            ("L1", "Distancia L1", (("L1 exacta", "Exacto", INK, "o-"),
                                  ("L1 estimada", "Estimado", BLUE, "s--")), l1_label, False),
            ("cambio", "Cambio normalizado", tuple((c, name, color, line) for c, name, color, line in
             zip(ESTIMATES, ("Exacto", "Estimado"), estimate_colors, ("o-", "s--"), strict=True)), change_label, True),
            ("error", "Error relativo", (("Error relativo", "_error", ORANGE, "o-"),), error_label, True),
        ):
            bounds = limits(intervals, [item[0] for item in series], 1 if percent else million, key == "error")
            def draw(ax, data=data, series=series, ylabel=ylabel, bounds=bounds, percent=percent):
                temporal_axis(ax, data, series, ylabel, bounds, percent)
                if ylabel == change_label:
                    ax.axhline(1, color="#788795", linewidth=.9, linestyle="--", zorder=1)
            interval_specs.append((f"dias_{pair.replace('/', '_')}_{key}", f"{pair} · {title}", draw))
    # The line shapes are identical for exact/estimated L1 and normalized change.
    # Use one legend entry per shape in the combined figure and its panels.
    family("dias_intervalos", "Comparación de intervalos entre días", interval_specs,
           (17, 9), (2, 3), (9, 5), True)

    def complete_l1(ax):
        bars(ax, complete, pairs, [*l1_columns, "Diferencia de volumen"], (INK, BLUE, ORANGE),
             "Magnitud (millones de paquetes)", "Días de enero", scale=million)

    def complete_change(ax):
        bars(ax, complete, pairs, list(ESTIMATES), estimate_colors, change_label,
             "Días de enero", percent=True, reference=True)

    family("dias_trazas_completas", "Comparación de las trazas completas", [
        ("dias_trazas_completas_L1", "Distancia L1 y diferencia de volumen", complete_l1),
        ("dias_trazas_completas_cambio", "Cambio normalizado", complete_change),
    ], (14.5, 5.4), (1, 2), (9, 5.2), True)

    scope_labels = ("25/26 de enero", "26 de enero · minutos consecutivos", "26/30 de enero")
    scope_ticks = ("25/26 de enero", "26 de enero\nMinutos consecutivos", "26/30 de enero")
    shared = limits(temporal, list(ESTIMATES))
    scope_specs = []
    for key, metric in zip(("exacto", "estimado"), ESTIMATES, strict=True):
        def draw(ax, metric=metric):
            for scope, label, color, line in zip(SCOPES, scope_labels, (BLUE, GREEN, ORANGE),
                                                 ("o-", "^:", "s--"), strict=True):
                data = temporal[temporal.Alcance == scope]
                temporal_axis(ax, data, [(metric, label, color, line)], change_label, shared, True)
        scope_specs.append((f"dias_y_minutos_{key}", metric, draw))
    family("dias_y_minutos", "Cambio entre días y entre minutos consecutivos", scope_specs,
           (14.5, 5.4), (1, 2), (9, 5.2), True)

    def temporal_means(ax):
        means = tables["resumen_cambios"].set_index("Alcance").loc[list(SCOPES)]
        bars(ax, means, scope_ticks, [f"{m} (media)" for m in ESTIMATES], estimate_colors,
             "Media del cambio normalizado r (%)", "Comparación", names=ESTIMATES, percent=True, decimals=(4, 2))

    render("dias_y_minutos_media", None, [("Media del cambio entre días y minutos", temporal_means)],
           (9, 5.5), legend=True)

    seed_series = (exact_series, ("L1 estimada", "Semilla común", BLUE, "s--"),
                   ("Semillas distintas (inválido)", "Semillas distintas (cálculo inválido)", ORANGE, "^:"))
    seed_limits = limits(intervals, [item[0] for item in seed_series], million)
    seed_specs = []
    for pair in pairs:
        data = intervals[intervals["Días"] == pair]
        def draw(ax, data=data):
            temporal_axis(ax, data, seed_series, "Magnitud (millones de paquetes)", seed_limits)
        seed_specs.append((f"dias_semillas_{pair.replace('/', '_')}", f"{pair} de enero", draw))
    family("dias_semillas", "Comparación de las restas con semilla común y con semillas distintas",
           seed_specs, (14.5, 5.4), (1, 2), (9, 5.2), True)

    def seed_errors(ax):
        bars(ax, seed_summary, pairs, ["Error relativo", "Desviación relativa con semillas distintas"],
             (BLUE, ORANGE), "Magnitud relativa media (%)", "Días de enero",
             names=("Error · semilla común", "Desviación · semillas distintas (cálculo inválido)"), percent=True)

    render("dias_semillas_error", None, [("Error y desviación con respecto a L1 exacta", seed_errors)],
           (10, 5.4), legend=True)

    def horizontal_axis(ax, index, categories, xlabel, ylabel, bounds, percent=False):
        ax.set(xlabel=xlabel, ylabel=ylabel, yticks=index, yticklabels=categories, xlim=bounds)
        ax.invert_yaxis()
        if percent:
            ax.xaxis.set_major_formatter(PercentFormatter(1))
        return "x"

    def horizontal_bars(ax, y, values, color, height=.68, label=None, percent=False, signed=False):
        group = ax.barh(y, values, height, color=color, label=label, zorder=2)
        annotations = []
        for v in values:
            shown = abs(v) * (100 if percent else 1)
            digits = 2 if shown == 0 or shown >= .01 else max(4, 1 + int(np.ceil(-np.log10(shown))))
            annotations.append(f"{v:.{digits}%}" if percent else
                               format(v, f"{'+' if signed else ''},.{digits}f"))
        ax.bar_label(group, labels=annotations, padding=4, fontsize=9, color=INK)

    max_volume = top[["Paquetes A", "Paquetes B"]].max().max() / million
    max_signed = top["Aporte a L1"].max() / million
    max_share = top["Fracción acumulada"].max()
    for pair in pairs:
        data = top[top["Días"] == pair]
        index = np.arange(len(data))
        a, b = pair.split("/")
        first, second = f"{a} de enero", f"{b} de enero"
        early, late = day_colors[int(a)], day_colors[int(b)]
        categories = data["IP anonimizada"]
        packet_label = "Millones de paquetes"
        ip_label = "IP de destino anonimizada"

        def ip_volume(ax):
            for column, offset, color, label in (("Paquetes A", -.18, early, first),
                                                   ("Paquetes B", .18, late, second)):
                horizontal_bars(ax, index + offset, data[column] / million, color, .33, label)
            return horizontal_axis(ax, index, categories, packet_label, ip_label, (0, max_volume * 1.24))

        def ip_signed(ax):
            values = data["Diferencia B - A"] / million
            horizontal_bars(ax, index, values, np.where(values >= 0, late, early), signed=True)
            ax.axvline(0, color=INK, linewidth=.8)
            return horizontal_axis(ax, index, categories, packet_label, ip_label,
                                   (-max_signed * 1.32, max_signed * 1.23))

        def ip_share(ax):
            horizontal_bars(ax, index, data["Fracción acumulada"], INK, percent=True)
            return horizontal_axis(ax, index, categories, "Fracción de L1 exacta (%)", ip_label,
                                   (0, max_share * 1.24), True)

        base = f"dias_aportes_ip_{a}_{b}"
        ip_panels = [("Volumen por destino", ip_volume), (f"Diferencia firmada ({b} − {a})", ip_signed),
                     ("Aporte acumulado a L1", ip_share)]
        render(base if pair == "25/26" else "dias_aportes_ip", f"Principales aportes a L1 · {pair} de enero",
               ip_panels, (17, 7.5), (1, 3), True)
        for key, (title, draw) in zip(IP_METRICS, ip_panels, strict=True):
            render(f"{base}_{key}", None, [(f"{pair} · {title}", draw)], (8.4, 7),
                   legend=key == "volumen")

    protocol_counts = traffic["protocols"].groupby(["Día", "Protocolo"]).Paquetes.sum()
    protocol_totals = protocol_counts.groupby(level="Protocolo").sum()
    names = protocol_counts.index.get_level_values("Protocolo")
    combined = protocol_counts.groupby([protocol_counts.index.get_level_values("Día"),
                                       names.where(names.isin(protocol_totals.nlargest(5).index), "Otros")]).sum()
    protocol_fractions = combined / combined.groupby(level=0).transform("sum")

    def traffic_bars(ax, counts, ylabel, scale, percent=False, bounds=None):
        if counts.empty:
            ax.text(.5, .5, "Sin datos", transform=ax.transAxes, ha="center")
        ranked = counts.unstack(level=0, fill_value=0).reindex(columns=[26, 30], fill_value=0)
        ranked = ranked.loc[ranked.sum(axis=1).nlargest(5).index]
        x = np.arange(len(ranked))
        for offset, day in ((-.18, 26), (.18, 30)):
            horizontal_bars(ax, x + offset, ranked[day] / scale, day_colors[day], .33, f"{day} de enero",
                            percent=percent)
        xlabel = "Fracción de paquetes (%)" if percent else (
            "Millones de paquetes" if scale == million else "Miles de paquetes")
        if not percent:
            ax.xaxis.set_major_locator(MaxNLocator(nbins=6, integer=True))
            ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
        return horizontal_axis(ax, x, ranked.index, xlabel, ylabel, bounds, percent)

    traffic_specs = [
        ("dias_protocolos", "Distribución por protocolo",
         lambda ax: traffic_bars(ax, protocol_fractions, "Protocolo", 1, percent=True, bounds=(0, 1.19))),
    ]
    for proto, scale in (("TCP", million), ("UDP", 1e3)):
        ports = traffic["ports"]
        relevant = ports[ports.Protocolo == proto]
        port_max = relevant.groupby(["Día", "Campo", "Puerto"]).Paquetes.sum().max() / scale
        bounds = (0, port_max * 1.24) if np.isfinite(port_max) else (0, 1)
        for field in ("Destino", "Origen"):
            counts = relevant[relevant.Campo == field].groupby(["Día", "Puerto"]).Paquetes.sum()
            def draw(ax, counts=counts, scale=scale, bounds=bounds):
                return traffic_bars(ax, counts, "Puerto", scale, bounds=bounds)
            traffic_specs.append((f"dias_{proto.lower()}_{field.lower()}", f"{proto} · Puertos de {field.lower()}", draw))
    family("dias_protocolos_puertos", "Protocolos y puertos de las diez IP de destino seleccionadas",
           traffic_specs, (17, 10), (2, 3), (8.5, 5.2), True)

    def absolute_protocols(ax):
        protocol = tables["resumen_protocolos"]
        bars(ax, protocol, protocol.Protocolo, ["Paquetes 26", "Paquetes 30"], (BLUE, ORANGE),
             "Paquetes (conteo absoluto)", "Protocolo", names=("26 de enero", "30 de enero"), decimals=0)
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))

    render("dias_protocolos_absolutos", None,
           [("Paquetes por protocolo en las diez IP de destino seleccionadas", absolute_protocols)],
           (10, 5.6), legend=True)
    require(set(figures) == set(FIGURE_NAMES), "Unexpected Activity 2.2 figure inventory")
    return figures


def main():
    parser = argparse.ArgumentParser(description="Regenerate Activity 2.2 from completed saved measurements.")
    parser.add_argument("source", type=Path, help="Directory containing the saved campaign")
    parser.add_argument("--out", type=Path, help="Directory for derived CSV, PNG and PDF files (default: source)")
    args = parser.parse_args()
    report = analyze_days(args.source.expanduser().resolve(), args.out.expanduser().resolve() if args.out else None)
    print(f"Generated {len(report['tables'])} tables and {len(report['figures'])} figures (PNG and PDF).")


if __name__ == "__main__":
    main()
