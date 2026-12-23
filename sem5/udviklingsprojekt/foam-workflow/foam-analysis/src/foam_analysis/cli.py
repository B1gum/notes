from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from . import __version__
from .config import DEFAULT_YIELD_OFFSET_PCT, EXCLUDED_TEST_MODES, default_text
from .models import FoamError


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="foam", description="Tensile analysis of TestSuite .tsproj files without TestSuite.")
    parser.add_argument("--version", action="version", version=f"foam-analysis {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create configuration and an editable per-run metadata CSV")
    init.add_argument("inputs", nargs="+", type=Path, help=".tsproj files or directories (searched recursively)")
    init.add_argument("--project", required=True, type=Path, help="Analysis project directory")
    init.add_argument("--initial-role", choices=("unknown", "training"), default="unknown", help="Role for newly discovered runs; default unknown")
    for name, help_text in (("scan", "Discover new runs while preserving metadata edits"), ("analyze", "Write CSV results and PDF figures")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--project", required=True, type=Path)
        if name == "analyze":
            cmd.add_argument("--no-plots", action="store_true", help="Skip figures for a quick numerical rerun")
            cmd.add_argument("--excluded-tests", choices=EXCLUDED_TEST_MODES,
                             help="Mark or hide excluded tests in figures (project default: mark)")
            cmd.add_argument("--force-zero", choices=("first_sample", "strain_origin", "none"),
                             help="Override the project force reference. strain_origin uses each specimen's chosen strain start for both axes")
            cmd.add_argument("--yield-offset", type=float, nargs="?", const=DEFAULT_YIELD_OFFSET_PCT, metavar="PERCENT",
                             help="Find apparent offset yield points on shared-origin curves (use 0.2 for 0.2%%; bare flag uses 0.2%%)")
    args = parser.parse_args(argv)
    try:
        from .pipeline import analyze, scan
        project = args.project.expanduser().resolve()
        if args.command == "init":
            config = project/"project.toml"
            if config.exists() or (project/"metadata.csv").exists():
                raise FoamError("Project/configuration already exists. Use 'foam scan' to add runs; init will not overwrite review decisions.")
            paths = []
            for raw in args.inputs:
                path = raw.expanduser().resolve()
                if not path.exists():
                    raise FoamError(f"Input does not exist: {path}")
                try:
                    paths.append(Path(os.path.relpath(path, project)).as_posix())
                except ValueError:  # Separate Windows drive letters cannot be made relative.
                    paths.append(str(path))
            project.mkdir(parents=True, exist_ok=True)
            config.write_text(default_text(paths), encoding="utf-8")
            result = scan(project, args.initial_role)
            print(f"Created {project}")
            print(f"{result['unique_runs']} unique runs; {result['source_occurrences']} source occurrences; {result['added']} metadata rows added.")
            print("Edit metadata.csv: assign study/training roles and experimental conditions. New property decisions start pending.")
            if result["import_errors"]:
                print("Some imports need attention: see scan_flags.csv.", file=sys.stderr)
                return 1
        elif args.command == "scan":
            result = scan(project)
            print(f"{result['unique_runs']} unique runs; {result['source_occurrences']} occurrences; {result['added']} new metadata rows. Existing edits preserved.")
            if result["import_errors"]:
                print("Some imports need attention: see scan_flags.csv.", file=sys.stderr)
                return 1
        else:
            result = analyze(project, plots=not args.no_plots, force_zero_method=args.force_zero,
                             excluded_tests=args.excluded_tests, yield_offset_pct=args.yield_offset)
            print(f"Results: {result['output']}")
            print(f"{result['unique_runs']} unique runs ({result['training_runs']} training, {result['study_runs']} study); {result['source_occurrences']} source occurrences.")
            print(f"Included study values: modulus {result['included_modulus']}; strength {result['included_strength']}.")
            if result["normalized_curves_generated"]:
                print(f"Normalized curves exported for {result['normalized_runs']} of {result['unique_runs']} unique runs.")
            if result["yield_offset_pct"] is not None:
                print(f"Found {result['study_yield_points']} apparent {result['yield_offset_pct']:g}% offset yield points in {result['study_runs']} study runs.")
                print(f"Exported post-yield curve summaries for {result['post_yield_conditions']} material/temperature conditions.")
            if not result["included_modulus"] and not result["included_strength"]:
                print("No approved study values. Training, unknown, pending, excluded, and blocked results did not enter study statistics.")
            if result["errors"]:
                print("Outputs include blocking import/metadata errors; inspect quality_flags.csv before using results.", file=sys.stderr)
                return 1
        return 0
    except (FoamError, OSError, ValueError) as exc:
        print(f"foam: error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("foam: interrupted", file=sys.stderr)
        return 130
