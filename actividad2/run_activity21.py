#!/usr/bin/env python3
"""Build and run the Activity 2.1 experiments on a read-only input trace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import fcntl
from importlib.metadata import version
import json
import mmap
import os
from pathlib import Path
import platform
import shutil
import struct
import sys
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DURATIONS = (10, 30, 60, 120)
WIDTHS = (32, 128, 512)
SEEDS = (42, 123, 456, 789, 2026)
CAPACITIES = (0, 256, 4096, 65536)
FLAGS = ("-std=c++20", "-O3", "-DNDEBUG", "-Wall", "-Wextra", "-Wpedantic")
# Little-endian packed format shared by pcap2bin and the C++ readers.
RECORD = struct.Struct("<QIIHHHBB")
SECOND = 1_000_000


def trace_info(path):
    """Read trace identity, packet count and endpoint timestamps."""
    stat = path.stat()
    count, remainder = divmod(stat.st_size, RECORD.size)
    if remainder or not count:
        raise ValueError("Expected a nonempty trace of complete 24-byte records")
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        def timestamp(index):
            return struct.unpack_from("<Q", data, index * RECORD.size)[0]

        start = timestamp(0)
        duration = timestamp(count - 1) - start
        if duration < 0:
            raise ValueError("Trace endpoints are out of order")
        return dict(path=str(path), bytes=stat.st_size, mtime_ns=stat.st_mtime_ns,
                    device=stat.st_dev, inode=stat.st_ino, packets=count, start_us=start,
                    duration_us=duration, used_packets=count, used_duration_us=duration)


def interval_count(duration_us, t):
    """Return the last occupied interval index from elapsed microseconds and T in seconds."""
    width = t * SECOND
    return max(1, (duration_us + width - 1) // width)


def atomic_json(path, value):
    """Publish metadata only after the complete JSON has been written."""
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def run_once(path, command):
    """Capture a subprocess result and elapsed time; require both files to resume."""
    timing = path.with_suffix(path.suffix + ".time.json")
    if path.exists() and timing.exists():
        return
    temporary = path.with_suffix(path.suffix + ".partial")
    print(f"Running {path.name}", flush=True)
    start = time.monotonic()
    with temporary.open("wb") as stream:
        subprocess.run(list(map(str, command)), check=True, stdout=stream)
    elapsed = time.monotonic() - start
    temporary.replace(path)
    atomic_json(timing, {"seconds": elapsed})


def build(out, compiler):
    """Compile the existing reference and the Activity 2.1 executable in the run folder."""
    for source, name in ((ROOT / "exact_ref.cpp", "exact_ref"), (HERE / "consecutive_intervals.cpp", "consecutive_intervals")):
        destination = out / name
        if not destination.exists():
            temporary = out / (name + ".partial")
            subprocess.run([compiler, *FLAGS, source, "-o", temporary], check=True)
            temporary.replace(destination)


def output_directory(out):
    """Create the external disk-backed run directory and place temporary files there."""
    if out == ROOT or ROOT in out.parents:
        raise ValueError("Output directory must be outside the repository")
    parent = next(path for path in (out, *out.parents) if path.exists())
    filesystem = subprocess.check_output(
        ["findmnt", "-n", "-o", "FSTYPE", "--target", parent], text=True).strip()
    if not filesystem or filesystem in {"tmpfs", "ramfs", "devtmpfs", "hugetlbfs"}:
        raise ValueError(f"Output must be disk-backed (detected {filesystem!r})")
    out.mkdir(parents=True, exist_ok=True)
    # Direct compiler and plotting intermediates to the same filesystem.
    os.environ["TMPDIR"] = str(out)
    os.environ["MPLCONFIGDIR"] = str(out / "matplotlib-cache")


def worker_limit():
    """Return a CPU- and memory-limited worker count and the available memory in KiB."""
    cpus = len(os.sched_getaffinity(0))
    available_kib = next(int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()
                         if line.startswith("MemAvailable:"))
    return max(1, min(len(SEEDS), cpus - 1, available_kib // (1024 * 1024))), available_kib


def main():
    sys.dont_write_bytecode = True
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trace", type=Path, default=ROOT / "data/201801261400.bin")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--compiler", default="g++")
    args = parser.parse_args()

    out = args.out.resolve()
    output_directory(out)
    # Prevent concurrent invocations from writing the same checkpoints.
    lock = os.open(out, os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    workers, available_kib = worker_limit()
    if args.workers is not None and not 1 <= args.workers <= workers:
        parser.error(f"--workers must be between 1 and {workers} on this machine")
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    workers = args.workers or workers
    compiler = shutil.which(args.compiler)
    if compiler is None:
        parser.error("Compiler not found")
    # Include source and environment identity so resumed runs use compatible checkpoints.
    source_files = [HERE / name for name in ("run_activity21.py", "consecutive_intervals.cpp", "analysis_activity21.py")]
    source_files += [ROOT / name for name in ("exact_ref.cpp", "cauchySketch.hpp", "cache.hpp")]
    manifest = {
        "mode": "full",
        "trace": trace_info(args.trace.resolve()),
        "compiler": compiler,
        "compiler_version": subprocess.check_output([compiler, "--version"], text=True),
        "flags": list(FLAGS),
        "python": platform.python_version(),
        "packages": {package: version(package) for package in ("numpy", "pandas", "scipy", "matplotlib")},
        "system": platform.platform(),
        "cpu": subprocess.check_output(["lscpu", "--extended=CPU,CORE,SOCKET,ONLINE"], text=True),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "cpu_model": next(line.split(":", 1)[1].strip() for line in
                          Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")),
        "workers": workers,
        "durations": list(DURATIONS), "widths": list(WIDTHS),
        "seeds": list(SEEDS),
        "benchmark_capacities": list(CAPACITIES),
        "repetitions": args.repetitions,
        "accuracy_capacity": 4096,
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},
    }
    config = out / "manifest.json"
    if config.exists():
        if json.loads(config.read_text()) != manifest:
            parser.error("Output manifest differs. Choose a new output directory.")
    else:
        if any(out.iterdir()):
            parser.error("Use an empty output directory for a new run.")
        atomic_json(config, manifest)
        atomic_json(out / "resources.json", {"memory_available_kib": available_kib,
                                            "disk_available_bytes": shutil.disk_usage(out).free})

    start_build = time.monotonic()
    build(out, compiler)
    if not (out / "build_time.json").exists():
        atomic_json(out / "build_time.json", {"seconds": time.monotonic() - start_build})
    program = out / "consecutive_intervals"
    run_once(out / "sizes.json", [program, "sizes"])
    trace = Path(manifest["trace"]["path"])

    # Exact counts and storage depend on T, but are shared by all seeds and sketch widths.
    for t in DURATIONS:
        run_once(out / f"exact_raw_{t}.csv", [out / "exact_ref", "--trace", trace, "--T", t])
        run_once(out / f"exact_storage_{t}.csv", [program, "memory", trace, t])

    def accuracy(seed):
        run_once(out / f"seed_{seed}.csv", [program, "accuracy", trace, seed, 4096])

    # Each worker launches an independent C++ process and writes one seed checkpoint.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(accuracy, manifest["seeds"]))

    # Wait for all accuracy workers before timing sequential benchmark samples.
    closed = interval_count(manifest["trace"]["used_duration_us"], 60) - 1
    for repetition in range(1, args.repetitions + 1):
        for capacity in CAPACITIES:
            run_once(out / f"bench_first_{capacity}_{repetition}.json",
                     [program, "benchmark", trace, 42, capacity, 1])
        for capacity in CAPACITIES[1:]:
            run_once(out / f"bench_full_{capacity}_{repetition}.json",
                     [program, "benchmark", trace, 42, capacity, closed])

    from analysis_activity21 import analyze
    analyze(out, manifest)
    if trace_info(trace) != manifest["trace"]:
        raise RuntimeError("Input trace metadata changed during execution")


if __name__ == "__main__":
    main()
