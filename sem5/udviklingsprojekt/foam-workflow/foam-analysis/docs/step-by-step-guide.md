# Analysing your foam tests with Foam Analysis

Step-by-step guide for `foam-analysis` v0.2.0 and the attached `data(1).zip`  
Prepared for Noah, 10 November 2026

This guide uses the `foam` command-line application from `foam-analysis-v0.2.0.zip`. You do not need MTS TestSuite or Excel. Commands below assume you keep the application, extracted data, and analysis project together in one working folder.

**Use 25 °C as the actual study baseline.** Version 0.2.0 now supports that confirmed baseline throughout grouping and comparisons. It also applies a per-run force correction before fitting and strength calculations: by default, each run's first recorded force is subtracted from its entire force trace. Start with diagnostic outputs and review that initial-reference assumption along with the fits and failure observations.

The companion `foam-analysis-metadata-starter.csv` identifies the runs and fills filename-derived labels. It leaves every property decision pending and leaves the 29 later tests with `role=unknown` until you check them against your records. Its five known training runs are marked `training`. The new force-zero fields are blank so the first-sample correction runs automatically; you can override it per run.

## 1. Know what is actually in this upload

I checked the upload with the installed v0.2.0 application. It contains **32 `.tsproj` archives, 40 run occurrences, and 34 unique run UUIDs**. Five unique runs are the previously identified training tests. The other 29 unique runs are later tests whose identities and validity still need your review.

| Filename group | Material inferred from colour | Later test runs present |
| --- | --- | ---: |
| `yellow_25_1` through `yellow_25_7` | SAN / Corecell M80 | 7 |
| `yellow_110_1` through `yellow_110_4` | SAN / Corecell M80 | 4 |
| `teal_25_1` through `teal_25_5` | PET / Kerdyn 80 | 5 |
| `teal_150_1` through `teal_150_6` | PET / Kerdyn 80 | 6 |
| `brown_25_1` through `brown_25_5` | PVC / PVC200 | 5 |
| `brown_110_1` through `brown_110_2` | PVC / PVC200 | 2 |
| `testrun1`, `testrun2`, `testrun3Teal` | Known training snapshots | 5 unique runs in 11 occurrences |

All names above have the `.tsproj` extension. Each of the 29 colour-named archives contains one unique later run. The three training archives repeat earlier runs. Let the importer deduplicate them; do not count every archive occurrence as another specimen.

The upload has no colour-named PET/85 °C, SAN/65 °C, or PVC/65 °C study files. It is therefore a partial dataset relative to the original 45-test plan. Extra SAN baseline tests and PET/150 °C tests are not automatically invalid. Check whether they are additional independent specimens, replacements, or repeats on the same specimen. Decide from the test record, rather than selecting five results that happen to look favourable.

## 2. Create a working folder and install the application

### macOS

Create `~/Documents/foam-workflow` and put these downloads inside it:

- `foam-analysis-v0.2.0.zip`, the application package from our earlier conversation.
- `data(1).zip`, the data attached to this conversation.
- `foam-analysis-metadata-starter.csv`, supplied with this guide.

The metadata starter is also bundled at `foam-analysis/examples/foam-analysis-metadata-starter.csv` if you prefer to copy it from the new application package after extraction.

In Terminal:

```bash
mkdir -p ~/Documents/foam-workflow
cd ~/Documents/foam-workflow
python3 --version
```

Use Python **3.11 or newer**. If `python3` points to an older installation, use your newer interpreter to create the environment. Extract the two ZIPs once:

```bash
python3 -m zipfile -e foam-analysis-v0.2.0.zip .
python3 -m zipfile -e "data(1).zip" .
```

The application archive creates `foam-analysis/`; the data archive creates `data/`. Leave the individual `.tsproj` files intact. They are archives internally, but the application opens them itself.

Create an isolated Python environment and install the package:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./foam-analysis
foam --version
foam --help
```

The version command should print `foam-analysis 0.2.0`. The first installation needs access to the Python package index for dependencies. Subsequent analysis runs read your local files.

Every time you open a new Terminal session to continue working:

```bash
cd ~/Documents/foam-workflow
source .venv/bin/activate
```

### Windows / PowerShell

Use the same folder arrangement in `Documents\foam-workflow`. After putting the downloads there:

```powershell
Set-Location "$HOME\Documents\foam-workflow"
py -3 --version
py -3 -m zipfile -e foam-analysis-v0.2.0.zip .
py -3 -m zipfile -e "data(1).zip" .
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .\foam-analysis
.\.venv\Scripts\foam.exe --version
```

Check that the selected Python is at least 3.11. For every later command in this guide, replace `foam` with `.\.venv\Scripts\foam.exe` if you have not activated the environment. This avoids changing PowerShell's script-execution policy. For optional Python commands, use `.\.venv\Scripts\python.exe` in place of `python`.

### If you already installed v0.1.0

Extract the v0.2.0 package and reinstall from its source folder, or install the supplied wheel. From the working folder used in this guide:

```bash
python -m pip install --upgrade ./foam-analysis
foam --version
```

The version must now be 0.2.0. Preserve your existing `analysis/metadata.csv`. Update its `[plan]` as shown in Step 5, then run `foam scan --project analysis` to add the new metadata columns without overwriting your edits. Old CSVs also remain readable directly. Re-review any previously included properties because the corrected force can change strength and the suggested interval. Do not initialise over an existing project.

## 3. Initialise the analysis project

Run this from `foam-workflow`, not from inside `data` or the application's source directory:

```bash
foam init data --project analysis
```

For this exact upload, the important output is:

```text
34 unique runs; 40 source occurrences; 34 metadata rows added.
```

The command creates these editable/project files:

| Path relative to `foam-workflow` | Purpose |
| --- | --- |
| `data/` | Your original `.tsproj` input files |
| `analysis/project.toml` | Input paths, geometry, study plan, fitting rules, uncertainty settings |
| `analysis/metadata.csv` | One row per unique run; your experimental labels and review decisions |
| `analysis/source_inventory.csv` | All 40 occurrences, including UUIDs, archive paths, fingerprints, and original MTS settings |
| `analysis/scan_flags.csv` | Import problems found during discovery |

An empty `scan_flags.csv` apart from its header is expected for this upload. That means importing succeeded; it does not approve the experimental results.

`init` deliberately refuses to overwrite an existing project. When returning to an existing analysis, use `foam scan --project analysis`, as described in Step 14.

## 4. Load the starter metadata, then check the identities

On a **fresh** project, keep a copy of the generated CSV and use the supplied starter. On macOS:

```bash
cp analysis/metadata.csv analysis/metadata.generated.csv
cp foam-analysis-metadata-starter.csv analysis/metadata.csv
nvim analysis/metadata.csv
```

On Windows, the corresponding copy commands are:

```powershell
Copy-Item analysis\metadata.csv analysis\metadata.generated.csv
Copy-Item foam-analysis-metadata-starter.csv analysis\metadata.csv
```

Do this before making your own edits. Replacing metadata later would discard your review decisions. If you have already reviewed runs, use the starter only as a reference.

The CSV is UTF-8, comma-separated, with decimal points. You can use Neovim or a spreadsheet editor. If using Excel or Numbers, import as CSV, keep the headers and UUIDs, and export back to CSV. Avoid sorting a single column on its own. Keep a backup before bulk edits.

### Match a run using UUID, filename, and time

Many independent projects call their run `TSR1`. That name alone does not identify a specimen. Check `run_uuid`, `source_file`, and `test_datetime`, then compare them with your lab notes. `brown_25_3.tsproj`, for example, contains a run called `TSR2`; that is not a reason to rename it as specimen 2.

The five training runs in the starter are:

| UUID prefix | MTS name | Material / temperature mapping | Role |
| --- | --- | --- | --- |
| `28992477` | TSR1 | SAN, 110 °C | training |
| `544dc09b` | TSR2 | SAN, 110 °C | training |
| `467b99a3` | TSR3 | PVC, 110 °C | training |
| `61d8a0cc` | TSR4 | PVC, 110 °C | training |
| `a9c63cc0` | TSR5 | PET, 150 °C | training |

The CSV contains each full UUID. These mappings follow the previously agreed training classification; their temperatures are historical training conditions. Keep their role as `training`; they do not supplement a study group with too few valid specimens.

### Fill the fields that describe the actual experiment

| Column | What you enter |
| --- | --- |
| `run_uuid` | Leave the imported full UUID unchanged. |
| `mts_run_name`, `source_file`, `test_datetime` | Retain the imported identification information. |
| `specimen_id` | A unique physical-specimen ID, such as `SAN_25_1`; verify the starter's filename-derived ID. |
| `role` | `study`, `training`, or `unknown`. Use `study` only after confirming membership in the experiment. |
| `material` | Exactly `SAN`, `PET`, or `PVC`. |
| `temperature_setpoint_c` | The actual intended test-condition temperature; resolve the 20/25 °C issue below. |
| `temperature_measured_c` | The measured chamber temperature from your record; do not copy a filename into this field as a measurement. |
| `heating_minutes` | The recorded duration for that specimen; leave blank if only the overall 5-10 minute procedure is known. |
| `failure_mode` | `gauge`, `shoulder`, `bond`, `grip_slip`, `other`, or `unknown`. |
| `modulus_status`, `strength_status` | Begin with `pending`; later use `include` or `exclude` independently. |
| `modulus_reason`, `strength_reason` | Record exclusions and any justified inclusion despite critical flags. |
| `fit_strain_min_pct`, `fit_strain_max_pct` | Leave both blank for an automatic suggestion; enter both to override it. |
| `force_zero_method` | Blank uses the default; alternatives are `first_sample`, `manual`, or `none`. |
| `force_offset_n` | Optional signed manual offset in N to subtract. Blank selects the automatic reference. |
| `force_offset_standard_uncertainty_n` | Optional nonnegative standard uncertainty in the offset, in N. Leave unknown values blank. |
| `notes` | Experimental observations, temperature-label explanation, repeat-test history, and other context. |

Do not fill unknown measurements with zero. Zero is a number and can be mistaken for an actual observation. The starter leaves measured temperature, duration, and failure mode unconfirmed.

## 5. Use the confirmed 25 °C baseline

Your intended baseline condition is now confirmed as 25 °C. Keep `temperature_setpoint_c=25` for those runs. Use `temperature_measured_c` only for an actual recorded chamber measurement; the confirmation of a nominal condition is not an individual temperature measurement.

New v0.2.0 projects already contain this plan:

```toml
[plan]
specimens_per_condition = 5
baseline_temperature_c = 25.0
PET = [25.0, 85.0, 150.0]
SAN = [25.0, 65.0, 110.0]
PVC = [25.0, 65.0, 110.0]
```

For an existing project, replace its old `[plan]` block with the block above. Keep the other sections and your metadata edits. Do not add a second `[plan]` block. After saving:

```bash
foam scan --project analysis
```

The baseline is now an explicit configuration value used by the comparisons, rather than a fixed 20 °C constant. The three material lists must each include the chosen baseline. Missing middle or upper conditions remain visible in the planned summary; they do not prevent you from analysing the runs already present.

For compatibility, an old configuration that still explicitly contains the 20 °C plan retains that baseline when loaded. Installing the update alone does not silently change it. For this experiment, change that plan to 25 °C as shown above. The starter already uses 25 °C in its baseline metadata rows.

## 6. Check the project settings before calculating

Open the configuration:

```bash
nvim analysis/project.toml
```

For the agreed nominal geometry, retain:

```toml
[geometry]
width_mm = 25.0
thickness_mm = 10.0
reference_length_mm = 50.0
overall_length_mm = 150.0
plate_length_mm = 25.0
```

These are global analysis settings; v0.2.0 does not provide per-specimen geometry overrides in the CSV. The cross-sectional area is 250 mm². The program calculates:

```text
engineering stress in MPa = corrected force in N / 250
apparent strain as a fraction = recorded crosshead movement in mm / 50
apparent tensile modulus = slope of stress versus apparent strain
load-displacement stiffness in N/mm = apparent modulus * 250 / 50
candidate strength in MPa = maximum corrected tensile force in N / 250
```

The 50 mm reference is the agreed approximation. Movement also includes the shoulders, adhesive, fixtures, and any slip. Report the resulting slope as **apparent crosshead-based tensile modulus**. The calculation does not establish an intrinsic material modulus.

The files store an MTS gauge length of 50.8 mm. Earlier training files also store 20 × 2 mm section settings. A `geometry_setting_mismatch` flag is therefore expected. The application uses your configuration for the recalculation and retains the saved MTS settings for provenance.

Keep the calibration-verification settings false unless you have supporting records. Do not reduce `force_min_n` just to remove flags. Those options describe evidence about the equipment.

## 7. Run the first diagnostic analysis

For a quick numerical pass:

```bash
foam analyze --project analysis --no-plots
```

For the diagnostic figures as well:

```bash
foam analyze --project analysis
```

The command prints the exact results folder. Each run creates a new directory under `analysis/results/`, named with a UTC timestamp and a fingerprint. Later runs do not overwrite earlier ones. Use the newly printed folder when inspecting results.

With the starter unchanged, expect **34 unique runs: 5 training and 29 unknown**. The CLI prints the training and study counts, so its line will say `5 training, 0 study`. Both included-study counts should be zero because nothing has been approved. That is the intended first-pass behaviour.

On macOS, browse the outputs with:

```bash
open analysis/results
```

On Windows:

```powershell
Invoke-Item analysis\results
```

Open the newest completed folder and check, in this order:

1. `RUN_STATUS.txt`: its first line must be `COMPLETE`.
2. `quality_flags.csv`: start with non-point `error` and `critical` issues.
3. `specimen_results.csv`: inspect the candidate values and selected intervals.
4. `figures/runs/`: inspect each force-displacement and stress-strain diagnostic.

`COMPLETE` means output generation finished. It does not mean the data, fits, or scientific decisions are approved. `--no-plots` also produces a complete numerical folder, but no figures.

## 8. Review the automatic force-zero correction

**Version 0.2.0 performs force zeroing in post-processing.** For each unique run, the default is:

```text
F0 = first recorded force in that run, converted to newtons
corrected force = recorded force - F0
corrected engineering stress = corrected force / 250
```

The corrected first force is exactly zero. The correction runs before the automatic peak-fraction search, strength calculation, force-range checks, uncertainty calculations, and plotting. It is applied again from the original arrays on each analysis, so rerunning cannot subtract it twice. Displacement is left unchanged, and no separate 0.5 N preload adjustment is added.

The first sample is used because the first few scans already show displacement and increasing load. Averaging a long initial window could remove some real loading. This remains an **acquisition-start reference**, not proof that the physical specimen was unloaded. A real preload, drift during the test, and any missing pre-acquisition deformation cannot be recovered by a constant offset.

Inspect these outputs in the new result folder:

| Field or figure | What to check |
| --- | --- |
| `specimen_results.csv`: `force_zero_method`, `force_offset_n` | Effective method and the signed offset actually subtracted |
| `recorded_first_force_n`, `recorded_peak_force_n`, `peak_force_n` | Recorded starting/maximum load and the corrected maximum |
| `curves.csv`: `recorded_force_n`, `force_n` | Unshifted and corrected forces, both in N |
| `recorded_stress_mpa`, `stress_mpa` | Stress before and after the applied reference |
| `original_force`, `original_force_unit` | Original acquisition representation, such as N or kN |
| Per-run force-displacement diagnostic | Recorded force in grey dashes and corrected force in colour when the offset is nonzero |

For example, `teal_25_2.tsproj` starts at about 71.66 N and has a recorded peak of about 257.66 N. The default subtracts that first reading and gives a corrected peak of about 186.00 N, or about 0.744 MPa using 250 mm². The application flags this large correction for review. The arithmetic is verified; whether the starting load represents a tare offset or real loading still needs experimental evidence.

### Override a run if you have better reference information

Edit the working metadata CSV, then rerun:

| Requested behaviour | `force_zero_method` | `force_offset_n` |
| --- | --- | --- |
| Use automatic first-sample zeroing | blank or `first_sample` | blank |
| Subtract an independently established +10 N offset | `manual` | `10` |
| Correct an independently established -2 N offset | `manual` | `-2` |
| Preserve the recorded force unchanged for this run | `none` | blank |
| Explicitly use a zero manual offset | `manual` | `0` |

The manual numbers above illustrate the sign convention; they are not recommended corrections for any specimen. A numeric offset with a blank method also selects `manual`. An explicit `first_sample` or `none` together with a numeric manual offset is a blocking conflict, so clear the unused field.

Optional project defaults are:

```toml
[force_zero]
method = "first_sample"
large_offset_absolute_n = 5.0
large_offset_fraction = 0.05
```

These defaults also apply if the section is absent. `method="none"` disables correction globally, with per-run overrides still available. The large-offset warning becomes critical when the offset exceeds both the absolute limit and the configured fraction of the finite force range. These thresholds flag a review issue; they are not uncertainty estimates. Inclusion despite such a flag needs the existing property-specific review reason.

If the first force is not finite, the application blocks automatic zeroing. It retains the original values and does not silently choose a later scan. Supply a justified manual offset or explicitly disable correction for diagnosis. Conflicting sources and multiple sessions also retain raw data without inventing one combined force reference.

A constant vertical offset leaves the free-intercept slope unchanged for a fixed set of points, but changes the force fractions used to select an automatic interval. Review fits after changing the reference. Enter `force_offset_standard_uncertainty_n` only when you have a numerical standard uncertainty for the offset; otherwise keep it blank. The unknown contribution remains explicit in the partial budget.

## 9. Review and override the apparent-modulus interval

Open a PDF in `figures/runs/`. Its name combines the specimen ID with the first eight UUID characters. With the starter, the SAN baseline specimen 1 diagnostic is named `SAN_25_1_cdbc0293.pdf`.

The left panel shows recorded and corrected force against crosshead displacement. The right panel uses force-corrected stress against apparent strain in percent. A fitted curve has highlighted fit points and a fitted line labelled with apparent modulus and R².

The default automatic search looks before the first global peak of the corrected force, within 5-50% of that corrected peak. It requires at least 20 points, at least 0.20 percentage points of strain span, a positive slope, and R² of at least 0.995. It chooses the widest qualifying interval. These are project defaults, not a standard-prescribed modulus interval.

For each study candidate:

1. Inspect the whole loading curve and locate seating, slip, curvature, and any change in loading regime.
2. Read `selected_fit_min_pct`, `selected_fit_max_pct`, `fit_sample_count`, `fit_r_squared`, and `fit_force_min_n` in `specimen_results.csv`.
3. Decide whether the selected region represents the initial approximately elastic response you intend to report. R² alone does not answer this.
4. Retain the suggestion or enter a reviewed interval in the editable `analysis/metadata.csv`.
5. Rerun, inspect the changed diagnostic, and record the reason for any method choice that needs explaining.

**Pay particular attention to the hot specimens.** Several suggestions still span tens of percent apparent strain. A long, nearly linear force-displacement segment is not by itself evidence of a small-strain elastic modulus. Inspect the actual selected bounds in your new corrected results, review the physical regime, and use a defensible, consistently documented fitting method across specimens.

### Entering an override

Use both columns in `analysis/metadata.csv`:

| Field | Illustrative entry |
| --- | ---: |
| `fit_strain_min_pct` | 0.5 |
| `fit_strain_max_pct` | 1.5 |

Those example numbers are **not validated recommendations for these specimens**. They mean 0.5% through 1.5% apparent strain. In contrast, `curves.csv` stores `apparent_strain_fraction`, where 0.005 means 0.5%.

After saving:

```bash
foam analyze --project analysis
```

The new result should show `fit_origin=manual` if the override is usable. The reported selected bounds are the actual sampled strain values inside your requested limits, so they may differ slightly from the typed endpoints. A manual fit needs at least three distinct finite strain values and a positive slope; manually selected points are restricted to the pre-peak portion.

To return to automatic selection, clear **both** override fields. Filling only one is an error. If a fit remains invalid or physically inappropriate, leave modulus pending or exclude it with an explanation; do not relax thresholds merely to obtain a number.

## 10. Review strength and failure mode separately

The numeric `strength_mpa` is the maximum force after the configured correction, divided by area. It becomes a defensible specimen tensile-strength result only after reviewing the force baseline, whether the relevant peak was captured, and where/how failure occurred.

| `failure_mode` | What it records | Review implication |
| --- | --- | --- |
| `gauge` | Failure in the intended central region | Review the peak and record before considering inclusion. |
| `shoulder` | Failure outside that region | Assess whether the result represents the intended tensile strength. |
| `bond` | Adhesive or bonded-interface failure | Usually exclude strength as a foam tensile-strength measurement; the initial modulus may still be usable. |
| `grip_slip` | Slip in the gripping arrangement | Check both displacement-based modulus and the recorded maximum force. |
| `other` | Another observed failure mechanism | Explain it in notes and property-specific reasons. |
| `unknown` | Failure evidence is unavailable | Keep the decision pending until reviewed, or exclude with an explanation. |

A graph does not reliably distinguish foam rupture from adhesive failure. Use photographs and observations where available. The program does not automatically classify the failure from curve shape.

One possible outcome is `modulus_status=include`, `strength_status=exclude`, `failure_mode=bond`, with a specific explanation for each decision. Include modulus only if the reviewed loading region predates the bond problem and the other measurement issues are acceptable. A reason should describe your actual evidence, rather than repeat a generic template.

## 11. Approve properties and check that approval took effect

Edit the working CSV in `analysis/metadata.csv`, not a historical `metadata_snapshot.csv` or the exported `specimen_results.csv`.

An included property needs a confirmed study role, unique physical specimen ID, valid material/temperature metadata, a usable numeric result, no relevant blocking error, and a completed review. Set `modulus_status` and `strength_status` independently.

Critical flags require a non-empty reason for the affected property before inclusion can take effect. In this dataset, modulus fits commonly extend below the provisional 100 N lower accuracy limit. Both `brown_110` specimens also remain below 100 N at their corrected peaks. Large force offsets need review as well. A review reason can document why an apparent result is retained with a stated limitation; it cannot establish an unverified calibration or supply a missing uncertainty contribution.

Do not blanket-fill every row with `include` and a repeated reason. The program can accept text without evaluating whether your scientific justification is adequate.

Rerun after the decisions:

```bash
foam analyze --project analysis
```

Then check these **output** columns in the new `specimen_results.csv`:

- `study_included_modulus`
- `study_included_strength`

They must be `True` for a value to enter that property's study statistics. A numeric candidate can remain present even when the run is training, unknown, pending, excluded, or blocked. Requesting `include` in metadata does not guarantee eligibility.

If two included runs share the same `specimen_id`, the application blocks them as duplicate specimen observations. Investigate repeat testing; assigning artificial new IDs to the same physical specimen does not make the measurements independent.

## 12. Read the results in the right order

### Individual specimens and accepted group results

| File | What to use it for |
| --- | --- |
| `specimen_results.csv` | Candidate properties, selected-fit diagnostics, property-specific decisions, actual inclusion booleans, and quality codes |
| `group_summary.csv` | Property-specific valid counts, group mean, sample SD, SEM, and 95% confidence interval |
| `curves.csv` | All acquired/normalised raw measurements, corrected force/stress, applied offsets, original units, apparent strain, and fit membership |
| `quality_flags.csv` | Reasons to investigate or resolve a particular property, run, or recorded point |

Start with `group_summary.csv` counts: `planned_n`, `imported_study_n`, `valid_n`, `pending_n`, `excluded_n`, and `blocked_n`. They explain why a group has fewer usable values than files on disk.

The summary has nine planned conditions times two properties, giving 18 rows. A missing group is retained with no estimate. One approved specimen provides a mean but no sample SD, SEM, or confidence interval. Do not interpret a blank as zero. Modulus and strength can have different valid counts within the same group.

`ci_low_mpa` and `ci_high_mpa` are Student-t intervals for specimen sampling. They are not full measurement-uncertainty limits and do not include every systematic effect.

### Temperature comparisons and trends

`comparisons.csv` uses two-sided Welch tests for heated conditions against the material's baseline and for materials at shared nominal temperatures. In the default plan, this gives 22 planned hypotheses across modulus and strength. Use `p_holm` for the application's multiplicity-adjusted result and read the effect estimate `difference_a_minus_b_mpa` alongside it. Mean-difference confidence intervals in that table are individual, unadjusted intervals.

Comparisons need at least two included values in each group. Unavailable comparisons remain visible. Until the baseline runs are confirmed and included as usable study properties, their comparisons remain unavailable. The configured reference condition is now 25 °C. Do not compare PET/150 °C with SAN/110 °C and interpret the difference as a material effect at equal temperature.

`temperature_models.csv` fits descriptive linear relationships separately for each material/property. If all included specimens in a model have measured chamber temperatures, it uses those; otherwise it consistently uses nominal values for that model. Inspect `temperature_basis`, `nominal_temperature_levels`, `status`, and the fitted domain.

Your upload supplies two nominal temperature groups per material. Once usable properties are included from both, a fit is labelled `partial_temperature_design`. Two levels cannot establish the shape between them, and the missing middle conditions cannot be reconstructed by treating an interpolated point as another specimen. Check residuals and avoid extrapolation. Abaqus integration is outside v0.2.0.

### Figures for your report

| Location under a result folder | Contents |
| --- | --- |
| `figures/runs/` | Per-run force-displacement and stress-strain diagnostics |
| `figures/conditions/` | Overlaid study curves by material and planned nominal condition, when such study rows exist |
| `figures/modulus_mpa_vs_temperature.pdf` | Included apparent-modulus values, means, and sampling intervals |
| `figures/strength_mpa_vs_temperature.pdf` | Included strength values, means, and sampling intervals |
| `figures/models/` | Available temperature regressions and residuals |
| `figures/uncertainty/` | Per-run partial measurement budgets |
| `figures/modulus_sensitivities.pdf` | Fitting-interval and displacement-bound sensitivities |

Diagnostic figures include unapproved and training runs. Condition plots can show pending/excluded curves as grey dashed lines. Use the actual inclusion booleans and group tables to determine what belongs in accepted results.

## 13. Interpret uncertainty without combining unlike quantities

Use `uncertainty_budget.csv` together with the per-run uncertainty figures. Keep these three quantities separate:

| Quantity | Meaning in the application |
| --- | --- |
| Specimen-sampling interval | Variation in the group mean estimated from independent specimens |
| Partial standard measurement uncertainty | Known modelled dimension, covariance, applicable force-scale, verified gain, and explicitly supplied offset contributions |
| Sensitivity range | Change in apparent modulus under chosen fit-bound or displacement-bound perturbations |

The defaults use ±0.1 mm dimensional bounds with a rectangular model, giving standard uncertainty of about 0.0577 mm per dimension before propagation. The nominal-geometry and force-calibration components are treated as shared effects; collecting more specimens does not eliminate them.

An offset standard uncertainty, if entered, adds `u(F0)/250` to the strength budget under the documented independence assumption. If unknown, its contribution stays unknown. It is not inferred from one force scan. A constant offset cancels for the fixed-window modulus slope, while automatic interval selection remains dependent on the force reference.

The reported ±0.6% force bound is provisionally applied only from 100 to 10,000 N, evaluated on the force used in the analysis. Outside the configured range, the unsupported force contribution is blank. A numeric `partial_combined` value can therefore still exist while an important contribution is unknown. It is not a complete uncertainty total.

Displacement defaults use bounds of `max(0.008 mm, 0.0005 * abs(recorded displacement))` in a coherent endpoint-sensitivity calculation. That produces a sensitivity envelope. The extensometer-related ±0.5% strain figure is not used for this crosshead-only setup.

Temperature bounds are initially specified only at 65 °C and 280 °C. The application does not interpolate oven accuracy for your 25, 85, 110, or 150 °C labels. Measured chamber temperature also does not prove that the specimen core reached the same temperature. Retain measured temperature and heating duration where available.

Shoulder deformation, compliance, adhesive deformation, alignment, slip, temperature gradients, and unknown zero/preload history remain unquantified. The approximately 100 mm unbonded foam length is another reason to retain the apparent-modulus interpretation when using a 50 mm reference.

## 14. Continue when more tests arrive

Put additional `.tsproj` files under the same `data/` folder. The input search is recursive. Then run:

```bash
foam scan --project analysis
```

`scan` adds rows for new UUIDs and preserves existing metadata edits, decisions, and additional user columns. New rows normally start with `role=unknown` and pending property decisions. Earlier snapshots do not become extra specimens merely because you copied another archive.

Review the new rows and rerun:

```bash
foam analyze --project analysis
```

If the inputs live elsewhere, update `inputs` under `[paths]` in `analysis/project.toml`; relative paths are resolved from the configuration file's directory. The arrangement in this guide normally gives `inputs = ["../data"]`. Then scan again.

Keep the original archives, working metadata, and configuration together when moving the project to another machine. Recreate the virtual environment on that machine. Keep the complete result folder used for the report, including `metadata_snapshot.csv`, `project_snapshot.toml`, `source_inventory.csv`, and `analysis_manifest.csv`. It records the inputs and settings behind those particular figures and tables.

## 15. Troubleshoot the problems most likely here

| Symptom or flag | Meaning and action |
| --- | --- |
| `foam: command not found` | Activate the macOS environment from the working folder, or use `.venv/bin/foam`. On Windows use the explicit executable path. |
| ZIP input is rejected | Extract the outer `data(1).zip`; pass `data/` or individual `.tsproj` files to `init`. |
| `Project/configuration already exists` | Continue with `scan` or `analyze`; do not initialise over your review decisions. |
| Zero included study values | Expected during the first diagnostic pass. Check roles, decisions, errors, and actual inclusion booleans. |
| `unplanned_temperature` | A study row is outside its configured plan. For this experiment, use the 25 °C plan in Step 5 and retain the actual condition labels. |
| `large_force_zero_offset` | A large initial or manual reference was subtracted. Check the acquisition start and record your property-specific decision. |
| `invalid_force_zero` | A method/offset conflict, missing manual offset, or invalid initial reading blocks correction. Resolve the stated problem. |
| `geometry_setting_mismatch` | Saved MTS dimensions differ from the analysis geometry; verify your chosen geometry. The 50.8/50 mm discrepancy is expected here. |
| `force_accuracy_out_of_range` | The peak or some fit points are outside the provisional accuracy range. Check calibration evidence and the affected property. |
| `failure_requires_review` | Failure mode has not been established as gauge failure. Consult test observations. |
| `no_auto_fit` | No qualifying automatic interval. Inspect and consider a manual interval; leave unavailable values blank if no defensible fit exists. |
| `poor_linearity` | The selected manual fit is below the configured R² threshold. Check the chosen physical region and residuals. |
| `motion_reversal` or `motion_rate_mismatch` | Review loading history and saved speed. A changing displacement history can invalidate an apparent-modulus interpretation. |
| `review_reason_required` | An included property still has critical flags and no property-specific justification. Investigate before approving. |
| `duplicate_specimen_id` | Multiple included runs use one specimen identity. Resolve independent-specimen versus repeat-test status. |
| `conflicting_run` | One UUID has different acquired arrays in different archives. Inspect source variants before choosing an archive fingerprint in `[source_overrides]`. |
| `multiple_sessions` or `nonincreasing_time` | Automatic specimen analysis is blocked. Resolve the acquisition history; a review reason cannot repair it. |
| `INCOMPLETE` output status | Output generation did not finish. Rerun and inspect the newly generated folder. |

Repeated point-level force-range flags can make `quality_flags.csv` long. Begin with run/property-level issues. A low-force point during initial approach does not by itself invalidate the whole record; the application checks the selected fit and peak for the relevant properties.

Exit code 0 means the operation completed, 1 means output/inventory was written with blocking import or metadata errors, 2 means a configuration/input/operation failure, and 130 means interruption. Pending reviews and no approved study observations are not command failures. Code 0 does not certify scientific validity.

## 16. A practical order for this exact dataset

1. Install v0.2.0, extract `data(1).zip`, and initialise `analysis`, or upgrade your existing installation without overwriting metadata.
2. Confirm 34 unique runs and 40 occurrences. Load the starter only on a fresh project; use `scan` to add columns to existing reviews.
3. Keep the five training UUIDs out of the study. Confirm the 29 later identities, including the extra SAN baseline and PET/150 °C specimens.
4. Use 25 °C as the actual baseline in both the plan and baseline metadata rows. Enter measured temperatures separately where recorded.
5. Generate diagnostic outputs. Check the per-run first-sample force offsets, raw/corrected overlays, and especially the large correction on `teal_25_2`.
6. Enter chamber readings, actual heating durations, and failure observations from the records. Leave missing information blank or unknown.
7. Review apparent-modulus intervals after correction, particularly the very broad hot-specimen intervals. Save overrides in the working CSV.
8. Decide inclusion separately for modulus and strength, with specific reasons where needed. Rerun and check the actual inclusion booleans.
9. Read valid counts and exclusions before means or p-values. Keep missing conditions visible and temperature fits labelled as partial/descriptive.
10. Use PDF figures and CSV tables from one completed, traceable result folder for the report.

The repeatable working loop is: inspect current outputs, edit `analysis/metadata.csv` or `analysis/project.toml`, run `foam analyze --project analysis`, and review the newly printed results folder. Force correction is recalculated from the originals each time.

## What was checked for this guide

The guide is grounded in the attached archive, the v0.2.0 implementation, and installed-CLI runs against these files. The updated analysis reads all 34 unique runs without blocking import errors and applies the first-sample correction independently to each. Every corrected first force is zero, and every exported corrected sample equals its recorded force minus the logged run offset. Source acquisition arrays remain unchanged.

All 31 automated tests pass. They cover the original importer/statistics behaviour, the 25 °C and configurable baseline, legacy 20 °C configurations, positive/negative/manual/disabled offsets, correction before fit selection, invalid references, offset uncertainty, corrected plotting, and repeated analysis without double subtraction.

The starter retains five training rows and 29 unknown rows, with every property pending. The 25 °C baseline is confirmed; the remaining experimental metadata and approvals need review. No measurements or manual offsets were invented. Validation ran on Linux; native macOS/Windows execution remains untested.

The package includes the source, installable wheel, tests, updated guide, and metadata starter. See `README.md` for the processing rules and upgrade instructions.
