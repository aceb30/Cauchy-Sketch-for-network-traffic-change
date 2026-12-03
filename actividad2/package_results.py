"""Copy the completed Activity 2.1 or 2.2 campaign into the source tree."""

import argparse
from pathlib import Path
import shutil
import sys


def activity21_files(source, parser):
    from run_activity21 import CAPACITIES, DURATIONS

    from analysis_activity21 import load_manifest

    try:
        manifest = load_manifest(source)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))

    # Enumerate the exact input files needed to rerun the analysis offline.
    raw = [f"exact_{kind}_{t}.csv" for t in DURATIONS for kind in ("raw", "storage")]
    raw += [f"seed_{seed}.csv" for seed in manifest["seeds"]]
    for rep in range(1, manifest["repetitions"] + 1):
        raw += [f"bench_first_{capacity}_{rep}.json" for capacity in CAPACITIES]
        raw += [f"bench_full_{capacity}_{rep}.json" for capacity in CAPACITIES[1:]]

    derived = ["exact_filtered.csv", "observations.csv", "resumen.csv", "cobertura.csv",
               "rendimiento.csv", "memoria_implementacion.json"]
    figures = ["cambio_temporal", "cambio_temporal_semillas", "error", "desviacion", "memoria", "cache"]
    figures += [f"cambio_temporal_seed{seed}" for seed in manifest["seeds"]]
    figures += [f"cambio_temporal_T{t}" for t in DURATIONS]
    derived += [f"{name}.{extension}" for name in figures for extension in ("png", "pdf")]
    files = ["manifest.json", "sizes.json", "resources.json", "build_time.json", *raw, *derived]
    files += [f"{name}.time.json" for name in ["sizes.json", *raw]]
    return files


def main():
    sys.dont_write_bytecode = True
    from run_activity21 import HERE, ROOT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="External directory containing the completed campaign")
    parser.add_argument("--activity", choices=["2.1", "2.2"], default="2.1")
    parser.add_argument("--derived", type=Path, help="Separate offline export directory for Activity 2.2")
    args = parser.parse_args()
    source = args.source.resolve()
    destination = HERE / "results" / {"2.1": "actividad2_1", "2.2": "actividad2_2"}[args.activity]
    if source == ROOT or ROOT in source.parents:
        parser.error("Select an external full run directory")
    if destination.exists():
        parser.error(f"Destination already exists: {destination}")

    if args.activity == "2.1":
        if args.derived is not None:
            parser.error("--derived applies only to Activity 2.2")
        paths = [source / name for name in activity21_files(source, parser)]
    else:
        from analysis_activity22 import FIGURE_NAMES, RAW_FILES, TABLE_NAMES
        from run_activity22 import GLOBAL_TABLES

        derived = args.derived.resolve() if args.derived else source
        paths = [source / name for name in RAW_FILES]
        paths += [derived / f"{name}.csv" for name in TABLE_NAMES]
        paths += [derived / f"{name}.{extension}" for name in FIGURE_NAMES for extension in ("png", "pdf")]

        global_tables = [source / name for name in GLOBAL_TABLES]
        if any(path.exists() for path in global_tables):
            paths += global_tables

    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        parser.error(f"Full campaign outputs missing: {', '.join(missing)}")

    destination.mkdir(parents=True)
    try:
        for path in paths:
            shutil.copy2(path, destination / path.name)
    except OSError:
        shutil.rmtree(destination)
        raise
    print(f"Packaged {len(paths)} files in {destination}")


if __name__ == "__main__":
    main()
