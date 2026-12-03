#!/usr/bin/env python3
"""Compile and run Activity 2.2 independently of the historical Activity 2.1 campaign."""

import argparse
import csv
import fcntl
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

sys.dont_write_bytecode = True

from run_activity21 import DURATIONS, FLAGS, HERE, ROOT, atomic_json, output_directory, trace_info

DATES = ("201801251400", "201801261400", "201801301400")
DAYS = ("25", "26", "30")
EXPECTED_PACKETS = (103704262, 102202137, 93170763)
GLOBAL_TABLES = ("protocolos_globales.csv", "proporcion_protocolos_globales.csv")


def global_protocols(paths, out):
    start = monotonic()
    with TemporaryDirectory() as build:
        executable = Path(build) / "global_protocols"
        subprocess.run(["g++", *FLAGS, HERE / "global_protocols.cpp", "-o", executable], check=True)
        print("Counting IPv4 protocols in three complete traces", flush=True)
        scan_start = monotonic()
        result = subprocess.check_output([executable, *paths], text=True)
        scan_seconds = monotonic() - scan_start
    counts = [tuple(map(int, line.split())) for line in result.splitlines()]
    for day, values, expected in zip(DAYS, counts, EXPECTED_PACKETS, strict=True):
        if values[-1] != expected or sum(values[:-1]) != values[-1]:
            raise ValueError(f"Day {day}: protocol counts {values[:-1]}, "
                             f"{values[-1]} records read, {expected} expected")

    def percent(numerator, denominator):
        return f"{100 * numerator / denominator:.6f}" if denominator else "Indefinido"

    labels = ("TCP", "UDP", "ICMP", "Otros protocolos IPv4", "Total")
    count_rows = [["Protocolo", *(f"Día {day}" for day in DAYS),
                   "Variación 25/30 (%)", "Variación 26/30 (%)"]]
    share_rows = [["Protocolo", *(f"Día {day} (%)" for day in DAYS)]]
    for label, values in zip(labels, zip(*counts), strict=True):
        day25, day26, day30 = values
        count_rows.append([label, day25, day26, day30,
                           percent(day30 - day25, day25), percent(day30 - day26, day26)])
        share_rows.append([label, *(percent(count, day_counts[-1])
                                     for count, day_counts in zip(values, counts, strict=True))])

    with TemporaryDirectory(dir=out) as staging:
        for name, rows in zip(GLOBAL_TABLES, (count_rows, share_rows), strict=True):
            with (Path(staging) / name).open("w", encoding="utf-8", newline="") as stream:
                csv.writer(stream, lineterminator="\n").writerows(rows)
        for name in GLOBAL_TABLES:
            (Path(staging) / name).replace(out / name)
    print(f"Trace scan: {scan_seconds:.2f} s. Total: {monotonic() - start:.2f} s.")


def baseline(source, trace, t):
    """Snapshot the Activity 2.1 comparison series needed for offline analysis."""
    import pandas as pd

    info = json.loads((source / "manifest.json").read_text())
    old = info["trace"]
    if info["mode"] != "full" or any(old[key] != trace[key] for key in ("start_us", "duration_us", "packets")):
        raise ValueError("Activity 2.1 baseline does not describe the January 26 input trace")
    observations = source / "observations.csv"
    table = pd.read_csv(observations)
    selected = table[(table.T_seconds == t) & (table.k == 512) & (table.seed == 42)]
    columns = ["T_seconds", "k", "seed", "q", "N_previous", "N_q", "L_q", "estimated_L1",
               "exact_normalized", "estimated_normalized"]
    return selected[columns].sort_values("q"), sha256(observations.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--global-protocols-only", action="store_true",
                        help="Scan the complete traces and write only the two global protocol tables")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trace-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--activity21", type=Path, default=HERE / "results/actividad2_1")
    parser.add_argument("--T", type=int, choices=DURATIONS, default=60)
    parser.add_argument("--k", type=int, default=512)
    parser.add_argument("--cache", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--other-seed", type=int, default=123)
    args = parser.parse_args()
    out = args.out.resolve()
    paths = [(args.trace_dir / f"{date}.bin").resolve() for date in DATES]
    if args.global_protocols_only:
        out.mkdir(parents=True, exist_ok=True)
        lock = os.open(out, os.O_RDONLY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            global_protocols(paths, out)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            parser.error(str(error))
        finally:
            os.close(lock)
        return
    if args.k <= 0 or args.cache < 0 or args.seed == args.other_seed or not (
        0 <= args.seed < 2**64 and 0 <= args.other_seed < 2**64
    ):
        parser.error("Expected positive k, nonnegative cache and two distinct unsigned 64-bit seeds")
    output_directory(out)
    lock = os.open(out, os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    traces = [trace_info(path) for path in paths]
    selected, baseline_hash = baseline(args.activity21.resolve(), traces[1], args.T)
    config = dict(T=args.T, k=args.k, cache=args.cache, seed=args.seed, other_seed=args.other_seed,
                  traces=dict(zip(DAYS, traces, strict=True)),
                  baseline_sha256=baseline_hash)
    manifest = out / "days_manifest.json"

    if manifest.is_file():
        previous = json.loads(manifest.read_text())
        if previous["config"] != config:
            parser.error("Results configuration differs. Choose a new output directory.")
        print("Using completed raw Activity 2.2 results", flush=True)
    else:
        if any(out.iterdir()):
            parser.error("Use an empty output directory for a new run.")
        # At most one 16-byte spill record per packet plus space for lightweight outputs.
        needed = 16 * sum(trace["packets"] for trace in traces) + 128 * 1024**2
        if shutil.disk_usage(out).free < needed:
            parser.error(f"Need {needed} bytes of free disk space for the worst-case spill.")
        start = monotonic()
        executable = out / "compare_days"
        subprocess.run(["g++", *FLAGS, HERE / "compare_days.cpp", "-o", executable], check=True)
        build_time = monotonic() - start
        print("Processing three traces, exact count partitions and selected destinations", flush=True)
        result = subprocess.check_output([executable, *paths, out, str(args.T), str(args.k),
                                         str(args.cache), str(args.seed), str(args.other_seed)], text=True)
        if traces != [trace_info(path) for path in paths]:
            raise ValueError("Trace metadata changed during the run")
        selected.to_csv(out / "within_26.csv", index=False)
        atomic_json(manifest, {
            "config": config, "seconds": {"compilation": build_time, **json.loads(result)},
            "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
            "compiler_flags": list(FLAGS), "python": sys.version.split()[0], "platform": platform.platform(),
            "packages": {package: version(package) for package in ("numpy", "pandas", "matplotlib")},
            "source_sha256": {p.name: sha256(p.read_bytes()).hexdigest() for p in
                              (HERE / "compare_days.cpp", HERE / "day_trace.hpp", HERE / "run_activity22.py",
                               HERE / "analysis_activity22.py", ROOT / "cache.hpp", ROOT / "cauchySketch.hpp")},
        })

    from analysis_activity22 import analyze_days
    start = monotonic()
    analyze_days(out)
    print(f"Report tables and figures generated in {monotonic() - start:.2f} s")


if __name__ == "__main__":
    main()
