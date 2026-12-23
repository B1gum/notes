# Foam tensile analysis v0.2.0

A Python CLI for the foam-core thermoforming project. Read MTS TestSuite `.tsproj` archives directly, review apparent modulus fits in a CSV, and export CSV results plus PDF figures. TestSuite and Excel are not required.

**The independent observation is a specimen.** Training runs, pending properties, excluded results, unresolved input errors, and repeated archive snapshots do not become extra study observations.

Version 0.2.0 uses **25 °C as the actual study baseline** and performs **per-run force-zero correction before fitting and strength calculations**. Acquired data remain unchanged. See the upgrade and force-zero sections below before reusing decisions from a v0.1.0 project.

## Install

Requires Python **3.11 or newer**. Internet access is needed to install dependencies initially; analysis then runs locally without a vendor service or TestSuite installation. h5py supplies the HDF5 reader through the usual Python packages.

From the extracted `foam-analysis` directory on macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
foam --help
```

On Windows in PowerShell, activation is optional:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\foam.exe --help
```

The following examples use `foam`; on Windows substitute `.\.venv\Scripts\foam.exe` when the environment is not activated. `python -m foam_analysis` is another entry point in the installed environment. A built wheel is also provided in `dist/`; `python -m pip install dist/foam_analysis-0.2.0-py3-none-any.whl` installs it with dependencies.

## Upgrade an existing project

Install the new extracted package using `python -m pip install --upgrade /path/to/foam-analysis`, and check `foam --version`. For this study, replace `[plan]` in the existing project's `project.toml` with:

```toml
[plan]
specimens_per_condition = 5
baseline_temperature_c = 25.0
PET = [25.0, 85.0, 150.0]
SAN = [25.0, 65.0, 110.0]
PVC = [25.0, 65.0, 110.0]
```

Then run `foam scan --project analysis` to add the new metadata columns while preserving existing edits. Existing CSVs also remain readable without scanning; blank force fields use the new first-sample default. Re-review previously included values because the force reference and automatic intervals may change. There is no need to initialise over your existing project.

Old configurations that explicitly contain a 20 °C plan remain readable and retain that baseline. Updating the installed application does not relabel your experiment. This study needs the 25 °C plan above. New `init` projects already have it. Baseline comparisons use the configured `baseline_temperature_c`, including values other than 20 or 25 if present in every material's plan.

## Try the supplied training project

The three provided project snapshots are bundled in `examples/training-inputs`. The editable example project already marks their five unique runs as **training**:

```bash
foam analyze --project examples/training-project
```

It writes per-run diagnostic figures and numeric candidates, but **zero approved study values**. Material/temperature labels in the example were inferred from the first snapshot in which each new run appears: SAN/110 °C, then PVC/110 °C, then PET/150 °C. The CSV notes identify that inference. These are not the 45 study specimens, and their failure modes/inclusion decisions have not been invented.

For a fresh training project:

```bash
foam init examples/training-inputs --project training-check --initial-role training
foam analyze --project training-check
```

Later snapshots contain earlier runs. The parser should report **five unique runs and 11 source occurrences**, not 11 specimens. A reference result set from the training data is included for inspection; generating your own creates a new timestamped folder.

## Analyse study data

```bash
foam init /path/to/tsproj-files --project analysis
foam analyze --project analysis
```

Quote paths containing spaces. On Windows a path can look like `"C:\Users\Noah\Documents\Foam tests"`. Input directories are searched recursively. Several files/directories may be given before `--project`.

1. Edit `analysis/metadata.csv`. Match specimens using the generated UUID, MTS run name, original source filename, and test time.
2. Set `role=study`, a unique `specimen_id`, `material` (`PET`, `SAN`, or `PVC`), target temperature, measured chamber temperature, and the recorded heating duration. Leave genuinely unknown measurements blank.
3. Run `foam analyze` with both property decisions initially `pending`. Review `figures/runs`, `specimen_results.csv`, and `quality_flags.csv` in the printed result folder.
4. Accept a suggested interval or enter both `fit_strain_min_pct` and `fit_strain_max_pct` to override it. Bounds are **percent**, so `0.2` means 0.2% strain, not a strain fraction of 0.2.
5. Set `modulus_status` and `strength_status` separately to `include` or `exclude`. Give each exclusion a reason. Inclusion despite a critical flag also requires a reason in the corresponding `*_reason` column. Record the observed `failure_mode`.
6. Rerun the same command. Only eligible, explicitly included study properties enter summaries and tests.

For example, a later adhesive failure can leave an approved initial-region modulus usable while strength is excluded. Enter the appropriate modulus review reason, `failure_mode=bond`, `modulus_status=include`, `strength_status=exclude`, and a strength exclusion reason. A reason cannot override missing units, conflicting acquired data, a time reset, or multiple acquisition sessions; those require resolving the source problem.

CSV files use UTF-8, comma separators, and decimal points when written. The reader also accepts semicolon-separated metadata and explicitly quoted decimal commas. Preserve `run_uuid` and the column names. Extra user columns are preserved by `scan`; no analysis command edits the review CSV.

Add new data and preserve existing decisions with:

```bash
foam scan --project analysis
foam analyze --project analysis
```

`init` refuses to overwrite an existing project. `scan` adds new UUIDs without changing existing rows, including extra columns. Metadata without a current source is retained and flagged. A new unmapped run seen by `analyze` remains unknown; run `scan` to add its editable row.

For a quick numerical rerun:

```bash
foam analyze --project analysis --no-plots
```

Exit codes: `0` completed; `1` output/inventory was written but contains blocking import or metadata errors; `2` configuration/input/operation failure; `130` interrupted. Pending study decisions and an empty study set are reported and are not themselves command failures. `RUN_STATUS.txt` starts with `INCOMPLETE` while output generation is in progress and is updated to `COMPLETE` only after successful generation. An incomplete, missing, or unreadable status record must not be treated as a finished result set. A complete run can still contain scientifically pending or blocked properties.

## Experimental plan

| Material | Colour | Target temperatures, °C | Replicates per condition |
|---|---|---|---:|
| PET / Kerdyn 80 | Teal | 25, 85, 150 | 5 |
| SAN / Corecell M80 | Gold/yellow | 25, 65, 110 | 5 |
| PVC / PVC200 | Brown | 25, 65, 110 | 5 |

The plan has 45 study tests. Within each material the batch/stock and cutting orientation are consistent. Results describe those stocks/orientations; this design does not replicate material production batches.

The nominal cross section is 25 × 10 mm, and the chosen strain reference is 50 mm. The 150 mm dogbones have 25 mm plates bonded at their ends, leaving approximately 100 mm of unbonded foam including shoulders. Crosshead displacement also contains loading-system deformation. The application follows the agreed 50 mm approximation and labels its outputs **apparent crosshead-based strain** and **apparent tensile modulus**. It also reports the load–displacement stiffness. This does not validate intrinsic modulus for an Abaqus material model.

Acquired signals remain unshifted and unsmoothed. A separate corrected force array is used for analysis, as described below. Crosshead displacement is not shifted, no 0.5 N preload is added or subtracted separately, and TestSuite's slack correction is not reapplied. Some supplied runs store a 50.8 mm reference and 20 × 2 mm settings, which differ from the chosen project geometry. Those differences are retained in the inventory and flagged; primary quantities are recomputed from acquired signals and the explicit force reference.

## Force zeroing

The default is `F_corrected = F_recorded - F_recorded[0]`, applied independently for each unique run, before selecting automatic modulus intervals, computing peaks, checking the force range, generating plots, or calculating statistics. This defines zero at acquisition start. It does not prove that the first scan was physically unloaded, restore a true preload, correct drift, or recover deformation before recording.

The first sample is used instead of averaging an arbitrary starting window because the uploaded records already show movement and increasing load in the first few scans. The original arrays, units, scan order, and archive fingerprints are preserved. Reanalysis always starts from those originals, so it does not apply the offset twice.

| Metadata field | Behaviour |
| --- | --- |
| `force_zero_method` blank | Use the project default, or `manual` if a numeric `force_offset_n` was supplied. |
| `force_zero_method=first_sample` | Subtract the first acquired force in N. Leave the manual offset blank. |
| `force_zero_method=manual` | Subtract the signed `force_offset_n` in N. This number is required. |
| `force_zero_method=none` | Use recorded force unchanged. Leave the manual offset blank. |
| `force_offset_n` | An explicit signed offset to subtract, not a corrected target force. Zero is a valid manual offset. |
| `force_offset_standard_uncertainty_n` | Optional nonnegative standard uncertainty in the applied offset. Unknown remains blank. |

An explicit `none` or `first_sample` together with a numeric manual offset is a blocking conflict, not a silently ignored field. A non-finite first reading also blocks automatic zeroing; supply a justified manual offset or explicitly disable correction rather than silently choosing another scan.

New configurations contain:

```toml
[force_zero]
method = "first_sample"
large_offset_absolute_n = 5.0
large_offset_fraction = 0.05
```

These defaults also apply when the section is absent. `method="none"` disables correction globally; a per-run method can override it. The large-offset flag is raised when the absolute offset exceeds **both** 5 N and 5% of the finite force range, using the configured limits. This is a review heuristic, not an uncertainty bound. Such a critical flag requires a property-specific inclusion reason, just like the existing review rules. Automatic initial-reference assumptions are separately reported as warnings.

In `curves.csv`, `recorded_force_n` is the unshifted reading in N; `force_n` is the corrected force; `recorded_stress_mpa` is the unshifted force divided by area; and `stress_mpa` is corrected stress. `original_force` and `original_force_unit` preserve the original acquisition representation. Unselected/conflicting/multi-session records retain raw values but have blank corrected fields when no per-run reference can be applied safely.

`specimen_results.csv` records the effective `force_zero_method`, applied `force_offset_n`, recorded first/peak forces, and corrected `peak_force_n`. The metadata snapshot retains your original requested fields. Diagnostics show raw and corrected force together when they differ. Modulus/strength plots and statistics use the corrected analysis.

Correcting a constant offset leaves a free-intercept slope unchanged for fixed points, but can change the peak-fraction interval selection. Therefore review fits again after changing force zeroing. The offset's standard uncertainty, if explicitly supplied, is propagated to strength as `u(F0)/area` under the documented independence assumption. If unavailable, it is marked unknown and is not silently treated as zero. A constant offset cancels for the fixed-window slope; its effect on automatic selection remains a method dependency.

## Fit rules and review

The automatic suggestion searches contiguous early-loading intervals between 5% and 50% of the force-corrected peak tensile force, before the first global peak. It requires at least 20 points, 0.2 percentage points of apparent-strain span, a positive slope, and R² ≥ 0.995. The widest qualifying interval wins; ties favour more points and the earlier interval. Motion reversal before the peak requires a manual interval. A manual fit requires at least three distinct finite strain values and a positive slope.

These are project method defaults, **not an ISO-prescribed modulus window**. A high R² alone does not demonstrate elasticity. A test with no qualifying interval gets a blank modulus and a review flag rather than an invented value. The fitted intercept is free. The slope standard error is diagnostic and is not treated as a complete metrology uncertainty.

Each bound is perturbed by ±10% of the selected span for a deterministic interval-sensitivity range. That range is not a confidence interval. Edit `[fit]` in `project.toml` if the agreed method changes; every result folder retains its settings and metadata snapshot.

## Statistics and temperature models

- Summaries use actual, property-specific valid counts, sample SD, SEM, and two-sided 95% Student-t intervals. One specimen has no sample SD/SEM/CI. Missing conditions remain visible. `group_summary.csv` is tidy: nine conditions × two properties = 18 rows.
- Two-sided Welch comparisons cover each heated condition versus its own material's configured baseline (25 °C for this study), all three material pairs at 25 °C, and SAN versus PVC at 65 and 110 °C.
- Holm adjustment retains the prespecified family of 22 pairwise hypotheses across modulus and strength. Unavailable comparisons are retained as unavailable, with p=1 padding for adjustment. Mean-difference intervals are individual **unadjusted** intervals, explicitly labelled.
- There is no direct PET/85 versus SAN/65 material-effect test. Different temperatures are not interchangeable factor levels.
- Temperature models are descriptive linear regressions, separately for each material/property. They use measured chamber temperatures if every included value in that fit has one, otherwise nominal temperatures consistently. Plots include residuals and a sampling band conditional on those entered temperatures. A model with only two nominal levels is labelled a partial design. No extrapolation or automatic high-order polynomial selection is performed.

The independent unit is a specimen, never a time-series scan. The application never removes a statistical outlier automatically. Small-n distribution assumptions and possible model inadequacy still need scientific interpretation.

## Uncertainty

`uncertainty_budget.csv` distinguishes standard-uncertainty components, covariance terms, bounded sensitivities, and unknown effects. The displayed total is a **partial measurement budget**, separate from specimen-sampling intervals.

- Dimensional limits ±0.1 mm are initially modelled as rectangular (`bound / sqrt(3)`). The geometry correlation matrix is configurable. The common nominal-geometry model and common force calibration do not shrink with specimen count.
- The reported ±0.6% force limit is used only within its configured range. The generic LPS.104 family range starts at 100 N; an actual calibration can change that range. Out-of-range values are flagged and the unsupported force contribution is blank, not zero. Inspect the actual LPS.104D certificate before treating the generic range as final.
- The extensometer-related ±0.5% strain specification is not used for a setup with no extensometer.
- Default displacement mode uses coherent endpoint perturbations bounded by `max(0.008 mm, 0.0005 × |recorded displacement|)`. It reports a sensitivity envelope, not a probabilistic standard uncertainty. A window that the bounds can collapse/reverse has an unbounded envelope and a critical flag. Verified gain-calibration mode requires an explicit relative **standard uncertainty** and verification flag in the configuration.
- Chamber limits are only assigned at the stated setpoints (±0.5 °C at 65 °C and ±3 °C at 280 °C). The program does not interpolate or manufacture other temperature accuracies. If a temperature model exists, `|slope| × u(T)` is reported as a separate local sensitivity, not added to the instrument/geometry total.
- Specimen temperature lag, gradients, shoulders, adhesive deformation, slip, alignment, machine compliance, and missing preload history remain explicitly unquantified.

The calibration flags are declarations supported by your records, not controls to suppress inconvenient warnings. Unknown contributions must not be interpreted as zero. Random scatter already present between specimens must not be added twice as a second independent error source.

## Files and provenance

Each `analyze` creates a new folder below the configured `results` directory. Existing results and source archives are retained.

| File | Purpose |
|---|---|
| `curves.csv` | Original and normalised raw signals, corrected force/stress, applied offsets, apparent strain, original indices, units, fit membership, and point flags |
| `specimen_results.csv` | Candidate properties, fits, metadata, separate study-inclusion booleans, decisions, and flags |
| `group_summary.csv` | Planned conditions with actual valid counts and sampling summaries |
| `comparisons.csv` | Matched experimental comparisons, effects, confidence intervals, and raw/Holm p-values |
| `temperature_models.csv` | Descriptive coefficients, temperature basis, domain, and diagnostics |
| `uncertainty_budget.csv` | Components, correlations, partial totals, bounds, and unknowns |
| `quality_flags.csv` | Run/property/point issues and source problems |
| `source_inventory.csv` | Every source occurrence, archive/data fingerprints, original MTS settings, and reference results |
| `analysis_manifest.csv` | Software version, fingerprint, measurement basis, and effective configuration |
| `RUN_STATUS.txt` | Explicit output-generation completion status; separate from scientific inclusion decisions |
| `metadata_snapshot.csv`, `project_snapshot.toml` | Exact review/configuration inputs used for that analysis |
| `figures/` | PDF diagnostic, replicate, temperature, model, and uncertainty/sensitivity plots |

Property candidates may be numeric even when pending, excluded, or training. **Use the `study_included_modulus` and `study_included_strength` flags or the group tables for accepted study inference.** Explicit non-finite original/curve values are retained as `NaN`/`Infinity` with point flags; unavailable result estimates are blank.

Deduplication uses the stored run UUID and acquired data/units, not the archive name or repeated `TSR1` labels. Conflicting data under one UUID block that run. To choose a particular acquired variant, copy its full source archive SHA256 from the inventory into:

```toml
[source_overrides]
"the-run-uuid" = "the-full-source-archive-sha256"
```

Multiple acquisition sessions and time resets are not silently concatenated; their individual data are exported for inspection, and automatic specimen results are blocked. Initial format coverage is the observed TestSuite 4.10 Signals/Scans layout; other versions are flagged as unverified and incompatible layouts give an explicit diagnostic. Embedded .NET execution state is never executed/deserialised.

## Development and validation

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python -m pip wheel . --no-deps --wheel-dir dist
```

The tests cover supplied-archive deduplication/raw-array agreement, explicit unit and signal-column mapping, source conflicts, multiple sessions, missing units, metadata preservation, known-answer mechanics, property-specific review, Student-t intervals, Holm family size, training exclusion, temperature-basis fallback, uncertainty/covariance, and an end-to-end 45-specimen synthetic study.

The application is designed for macOS/Windows using platform-neutral paths and noninteractive Matplotlib rendering. Validation in this delivery ran on Linux; native macOS/Windows execution was not available here. The bundled actual training records do not substitute for validation against the later study measurements.

The accepted requirements and primary method references are in [docs/specification.md](docs/specification.md). Excel support, Abaqus integration, and intrinsic-modulus recovery are outside this release.
