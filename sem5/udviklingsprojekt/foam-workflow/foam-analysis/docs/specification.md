> Historical requirements document. The application is implemented in this package; see `validation.md` for the current validation status.

> Historical v0.1 requirements. Version 0.2.0 incorporates the user's subsequent confirmation of a 25 °C actual study baseline and required per-run force zeroing in post-processing. The current behaviour, offset assumptions, and upgrade instructions are documented in `README.md` and `docs/step-by-step-guide.md`.

# Foam tensile analysis — v1 specification

Date: 6 November 2026  
Purpose: a Python CLI for Noah's foam-core thermoforming project.  
Status: requirements consolidated; direct reading of the supplied `.tsproj` data has been demonstrated. The application itself has not been implemented.

## 1. Agreed scope

Build a new, project-specific Python application that runs on macOS and Windows without MTS TestSuite installed. Read `.tsproj` files directly. Produce CSV data/results and PDF figures for the report.

Calculate engineering stress, apparent strain, apparent tensile modulus, load–displacement stiffness, and tensile strength. Summarise repeat specimens, compare temperature conditions and materials, fit temperature relationships, and provide a documented uncertainty budget.

Use a metadata CSV to identify specimens, supply experimental conditions, override suggested modulus intervals, and record separate validity decisions for modulus and strength. A graphical interface is unnecessary: inspect saved plots, edit the CSV, and rerun the CLI.

Excel import/export, a browser report, LaTeX table generation, and Abaqus integration are outside v1. Temperature models initially support the report. The code should keep import, mechanics, statistics, and plotting separate so Abaqus integration can be added later.

## 2. Experimental design

| Material | Identification | Target temperatures, °C | Planned specimens per temperature | Planned total |
|---|---|---|---:|---:|
| Kerdyn 80 / PET | Teal | 20, 85, 150 | 5 | 15 |
| Corecell M80 / SAN | Yellow | 20, 65, 110 | 5 | 15 |
| PVC200 / PVC | Brown | 20, 65, 110 | 5 | 15 |

There are 45 planned study tests in nine material–temperature conditions. Within each material, specimens come from the same stock/batch and have the same cutting orientation across temperatures. This supports comparisons within that stock and orientation; it does not supply replication across production batches.

Use the actual number of valid specimens for each property. Five is the target, not a fixed denominator or fixed number of degrees of freedom.

The supplied examples are preliminary/training tests at SAN/110 °C, PVC/110 °C, and PET/150 °C. They are useful for parser development and diagnostic plots. Exclude them from study summaries, hypothesis tests, and study temperature models. Later snapshots contain earlier runs, so a snapshot's material label must not be assigned to every run inside it.

## 3. Specimen geometry and measurement basis

| Quantity | Nominal value |
|---|---:|
| Overall dogbone length | 150 mm |
| Narrow-section width, b | 25 mm |
| Thickness, h | 10 mm |
| Original narrow-section area, A0 = b h | 250 mm² |
| Chosen strain reference length, Lref | 50 mm |
| Length of each reinforcing plate along the specimen | 25 mm |
| Approximate unbonded span between plate edges | 100 mm |
| Stated uncertainty limits on specimen dimensions | ±0.1 mm |

The reinforcing plates cover the specimen width and are bonded flush with the specimen ends, without protruding. Use the agreed nominal dimensions for primary calculations. Record the original MTS settings separately.

The recorded extension is crosshead displacement. There is no independent extensometer measurement and no machine/fixture compliance correction. For this project, assume recorded extension represents extension of the middle 50 mm when calculating strain. Label the result **apparent crosshead-based strain**, and label its fitted slope **apparent tensile modulus**, E_app.

The shoulders and other loaded parts can also deform. Their deformation, adhesive deformation, and load-train compliance are not bounded by the ±0.1 mm dimensional limits. Instrument uncertainty on the apparent quantity does not establish uncertainty on the intrinsic material modulus. Do not label E_app as a validated material modulus for Abaqus.

Also report load–displacement stiffness K, which preserves a useful result without choosing a gauge length.

## 4. Verified input structure and feasibility

The supplied `.tsproj` files are ZIP containers. Their MTS metadata identifies the 4.10 software/schema family. Test-run folders include XML `.Traits` metadata and HDF5 acquisition/analysis files.

The following acquisition layout was read successfully using Python and h5py, without TestSuite:

| Internal item | Observed contents |
|---|---|
| `TestRuns/.../TestRun.Traits` | Run name, date, and stable run UUID |
| `TestRuns/.../TestRun.1.Traits` | Saved variables and a serialized execution state |
| `Data/DaqTaskActivity1.h5` | HDF5 acquisition file |
| `Session.../Signals` | Signal identifier, name, physical dimension, and unit |
| `Session.../Scans` | Synchronous numeric scan rows; one column per signal |
| `_Extension` | Crosshead displacement, stored in metres in these examples |
| `_Load` | Force, stored in newtons |
| `_Time` | Time, stored in seconds |
| `AnalysisRuns/.../persistent.h5` | Stored raw arrays, processed arrays, and calculated results |

All five unique training runs contained readable, finite raw signals. Their scan counts were 30, 288, 242, 224, and 497. The sampling interval was approximately 0.1 s. The PET training run's acquisition arrays agree with its stored raw analysis arrays.

Snapshot counts are 2, 4, and 5 runs, giving 11 occurrences but five unique run UUIDs. Earlier repeated raw files are identical across snapshots.

Some saved run settings use 20 × 2 mm dimensions; other runs use 25 × 10 mm. All five store a 50.8 mm gauge length. The stored calculated strain also includes a slack correction. Therefore neither MTS stress/strain arrays nor MTS modulus values are the primary analysis source for this project.

Coverage initially means the observed archive/HDF5 layout. Detect incompatible layouts explicitly rather than claiming compatibility with every TestSuite version.

## 5. Import contract

1. Discover `.tsproj` inputs in a configured directory and enumerate all projects, tests, and run folders. Do not hardcode project/test folder names.
2. Identify runs by their stored UUID; retain run name, timestamp, source archive, archive fingerprint, and internal path as provenance.
3. Read signal identifiers and units from the HDF5 signal table. Match columns through that table, not a presumed column order.
4. Require time, force, and crosshead displacement. Convert explicitly to seconds, newtons, and millimetres. Unsupported or missing units require a clear diagnostic, not a magnitude-based guess.
5. Deduplicate repeated occurrences of the same UUID with identical acquired signals. Retain all source aliases. If a UUID has conflicting acquired data, flag the conflict and require the user to choose the input snapshot before analysing that run.
6. Preserve original scan order, values, and sample indices. Export invalid-point flags rather than silently altering the source. Source archives are read-only.
7. Detect multiple acquisition sessions, time resets, and discontinuities. Export sessions separately for inspection; do not silently concatenate them into a single loading curve or choose the first one.
8. Read ordinary XML and HDF5 data. Do not execute or deserialize the embedded .NET execution state. It is unnecessary for the primary measurements.
9. Treat MTS calculated results and variables as optional reference information. A missing analysis result must not prevent importing valid raw acquisition data.

The importer must work without Excel, Windows COM, or a TestSuite API.

## 6. Metadata and configuration

Use one project configuration file, `project.toml`, for common geometry, material labels, expected conditions, uncertainty specifications, fit settings, and plotting options. Use one editable `metadata.csv` row per unique run.

| CSV field | Meaning |
|---|---|
| `run_uuid` | Generated immutable matching key |
| `mts_run_name`, `source_file`, `test_datetime` | Generated information for identifying the run |
| `specimen_id` | User's specimen identifier |
| `role` | `study`, `training`, or `unknown` |
| `material` | `PET`, `SAN`, or `PVC` |
| `temperature_setpoint_c` | Nominal condition used for experimental grouping |
| `temperature_measured_c` | Measured chamber temperature associated with the test |
| `heating_minutes` | Recorded heating duration; approximately 5–10 min in this project |
| `failure_mode` | `gauge`, `shoulder`, `bond`, `grip_slip`, `other`, or `unknown` |
| `modulus_status` | `pending`, `include`, or `exclude` |
| `strength_status` | `pending`, `include`, or `exclude` |
| `modulus_reason`, `strength_reason` | Explanation of exclusions or inclusion despite a flag |
| `fit_strain_min_pct`, `fit_strain_max_pct` | Optional interval overrides, in percentage points of apparent strain |
| `notes` | Experimental observations and unresolved issues |

The scanner generates run keys and identification fields. It must preserve existing user edits when adding newly discovered runs. Do not infer a study material or temperature from a cumulative archive's filename. The supplied examples may be seeded as training records; provisional per-run material labels must be distinguishable from confirmed metadata.

Unknown experimental values remain blank/unknown. Do not invent an exact heating duration from the stated 5–10 min range. Measured chamber temperature is not a direct measurement of specimen core temperature.

Only explicitly included properties from identified study specimens enter final group statistics. Pending/excluded/training records remain available in per-run exports and diagnostic figures. Exclusion reasons are required; inclusion despite a critical flag requires a reason. Modulus and strength can have different valid specimen counts.

## 7. Mechanical calculations

Use unsmoothed, unrounded signals for numerical results. Keep any display-only smoothing separate and disabled by default.

- Engineering stress: sigma = F / (b h), in N/mm² = MPa.
- Apparent strain: epsilon_app = x_recorded / Lref, stored internally as a fraction and displayed as percent.
- Apparent modulus: slope of a linear regression of stress against apparent strain, with a fitted intercept.
- Stiffness: slope of force against displacement over the same selected points, in N/mm.
- Tensile strength: maximum recorded positive engineering stress, provided the strength result is accepted as valid.

Preserve the machine's recorded displacement reference. Do not subtract the first sample automatically, subtract 0.5 N automatically, or reapply TestSuite's stored slack correction.

The procedure uses a 0.5 N preload and manual zeroing before the test. The samples' saved workflow includes auto-offsetting extension and time, without force in that operation. The exact preload-related reference history is not fully established. Record that limitation; an importer cannot reconstruct an unrecorded pre-acquisition extension.

Report peak force, peak stress, and apparent strain at peak as useful companion values. A prematurely stopped test or an adhesive/grip failure is not automatically a valid tensile-strength measurement. A maximum achieved load may be retained as an observed value while strength validity remains excluded/pending. Yield stress, energy absorption, and automatic rupture-strain estimation are outside the required v1 metrics.

## 8. Modulus interval suggestion and review

The following are explicit implementation defaults, not requirements imposed by ISO 1926 and not a claim that a high R² proves elastic behaviour.

1. Search the first loading record up to its first global force maximum. Flag nonmonotonic loading for review.
2. Generate contiguous candidate intervals in the early range between 5% and 50% of peak tensile force.
3. Require at least 20 finite samples, at least 0.2 percentage points of apparent-strain span, and a positive regression slope.
4. Initially accept candidate linearity at R² ≥ 0.995.
5. Prefer the widest qualifying strain span. Break ties by sample count and then the earlier interval. Do not choose an arbitrarily tiny interval just because it maximises R².
6. If no interval qualifies, export the curve with `no_auto_fit`; leave the automatic modulus unavailable until the user supplies a valid interval. Short or genuinely nonlinear tests must not receive a fabricated modulus.
7. A CSV override replaces the suggested interval. Require at least three distinct finite strain values and a positive slope. Retain poor-linearity and other warnings for review rather than silently expanding the user's interval.

Save bounds in strain, scan indices, and force; record fit origin (`automatic` or `manual`), sample count, slope, intercept, R², and residual diagnostics. Keep the final CSV decision separate from the algorithm's suggestion.

Generate a diagnostic plot showing the full curve, selected points, fitted line, and flags. Report interval sensitivity by perturbing each bound by ±10% of the selected span where enough points remain. This gives a sensitivity range, not a 95% confidence interval or a complete uncertainty estimate.

All thresholds are configuration values. The training curves help exercise the workflow; final study fits require scientific review.

## 9. Statistics

The independent observation is a specimen-level property, not a scan. Calculate statistics independently for E_app and tensile strength.

### Group summaries

For each of the nine planned conditions, report planned n, imported study n, valid n, pending/excluded counts, mean, sample standard deviation, standard error, and a two-sided 95% Student-t confidence interval for the mean. Use the actual n and n−1 degrees of freedom. With one valid specimen, report its value/mean but no sample SD, SEM, or confidence interval. Empty conditions remain visible as missing.

These intervals describe specimen-to-specimen sampling variation under the statistical assumptions; they are not a complete instrument/metrology uncertainty interval. Display individual specimen values so that small samples and unusual results remain visible.

### Temperature and material comparisons

Use two-sided Welch independent-sample t-tests and 95% confidence intervals for mean differences as the default. Do not assume equal variances or pair specimen numbers across conditions.

- Temperature contrasts: each heated condition versus 20 °C within its material, giving six planned contrasts per property.
- Material contrasts: all three pairs at 20 °C, SAN versus PVC at 65 °C, and SAN versus PVC at 110 °C, giving five planned contrasts per property.

There are 22 planned pairwise hypotheses across the two primary properties. Use Holm adjustment over this prespecified family, with alpha = 0.05. Retain unadjusted p-values, adjusted p-values, effect direction, group n, and the mean difference. Label individual difference confidence intervals as unadjusted. Unavailable planned contrasts remain marked as unavailable; do not shrink the declared family opportunistically.

Do not compare PET/85 °C directly with SAN/65 °C as a pure material effect, or treat each material's middle/high level as the same physical temperature.

No automatic removal of statistical outliers. No automatic switch of test method based on a low-powered normality test. The small sample size and distribution assumptions accompany interpretation. Identifiable test failures are addressed through the recorded validity decisions.

### Temperature relationships

Fit E_app(T) and strength(T) separately for each material, initially as descriptive linear regressions. Prefer measured chamber temperatures when available for every included specimen in a material/property fit; otherwise use nominal temperatures consistently for that fit and record the basis.

Show individual observations, group means, the fitted relationship, residual diagnostics, and a model-based confidence band conditional on the entered temperatures. With three temperature levels, do not select a high-order polynomial automatically, imply that curvature has been established, or extrapolate beyond that material's measured range. Show inadequacy of the linear model rather than hiding it with a saturated curve.

Comparisons based on fitted/interpolated relationships are labelled model-based. They do not create additional experimentally matched conditions or additional specimens. Regression summaries are descriptive in v1; they do not add an undeclared family of slope significance claims.

## 10. Uncertainty analysis

Keep three things visible: observed specimen scatter and its confidence interval; quantified measurement contributions; and unquantified measurement/model limitations. Do not combine them into a seemingly complete single error bar.

| Input/effect | Available information | v1 treatment |
|---|---|---|
| Width, thickness, 50 mm reference | User-specified bounds ±0.1 mm | Initially model each bound as rectangular, u = 0.1/sqrt(3) mm; state the assumed dependence model |
| Force | User-reported ±0.6% of applied force | Store as a relative accuracy limit, with a documented distribution assumption and valid force range |
| Load cell range | LPS.104 family published as 10 kN, class 0.5 over 1–100% | Provisionally flag forces below 100 N; the particular LPS.104D calibration may override this range |
| Strain accuracy | ±0.5% quoted from the datasheet | Do not use it as crosshead-strain accuracy; MTS ties this entry to extensometer calibration |
| Crosshead displacement | General Criterion specification: ±0.008 mm or ±0.05% of set displacement, whichever is greater | Keep as a provisional specification pending applicable calibration; do not turn it into independent noise on every scan |
| Chamber temperature | ±0.5 °C at 65 °C; ±3 °C at 280 °C | Store both stated points; do not assume linear interpolation or invent bounds at 20/85/110/150 °C |
| Specimen temperature | Chamber measurement and approximately 5–10 min heating | Record chamber reading/heating time; core-temperature lag/gradient remains unquantified |
| Interval choice | Suggested interval and manual overrides | Export deterministic interval-sensitivity results separately |
| Compliance, shoulder deformation, adhesive/slip, alignment | No quantitative correction/bounds available | Record limitations/quality flags, never assign zero uncertainty merely because a value is unavailable |

Manufacturer error limits are not automatically one-standard-deviation uncertainties. Calibration certificates take precedence and must retain their confidence/coverage information when available.

Propagate the known components through stress = F/(b h) and E_app = K Lref/(b h), including covariance when specified. Treat scale/calibration effects as shared across scans and across affected specimens. Common effects must not decrease by 1/sqrt(n). In the absence of individual dimensional records, explicitly identify the common nominal-geometry uncertainty model; do not silently assume 45 independent calibrations.

For displacement, expose both a verified calibration-error model and a bounded sensitivity mode. If only the general accuracy limit is available, recompute the fitted stiffness over plausible coherent endpoint-error perturbations within those limits and report a bound/sensitivity envelope. This envelope is not a probabilistic confidence interval. A constant zero-offset alone cannot represent all displacement accuracy effects on a slope.

Export named components, distributions/bounds, coverage assumptions, shared-effect groups, sources, and a completeness/status field. Numeric combined standard uncertainty is labelled as a **partial budget for the specified apparent quantity** wherever contributions are missing. Use blanks/unknown status for unsupported components instead of zero. Do not add a diagnostic OLS slope standard error to a group SEM as though both were independent complete uncertainties.

Temperature uncertainty, when bounded, may be shown as a local sensitivity contribution through the fitted d(property)/dT. It does not automatically become a complete temperature-aware regression band. Sampling bands and metrology contributions remain distinguishable.

## 11. Quality and review

Flag missing/unsupported signals or units; inconsistent duplicate UUIDs; invalid/nonmonotonic time; missing or non-finite measurements; multiple sessions; motion reversal; inadequate fit span/point count; poor linearity; out-of-range force accuracy; missing metadata; ambiguous failure; and discrepancies between saved geometry and project geometry.

Keep original recorded and observed motion rates available when possible. Flag inconsistencies between acquired motion and saved settings rather than assuming that a saved procedure value establishes the actual loading rate.

Flags prompt inspection. They do not justify silently replacing data, deleting a peak, shifting a curve, or rejecting a specimen as a statistical outlier. A later bond failure can invalidate strength while leaving an approved initial-region modulus usable; visible earlier slip can invalidate both.

## 12. CLI and project organisation

Working package name: `foam-analysis`. Working command: `foam`. These names are implementation defaults.

```text
foam init path/to/tsproj-files --project path/to/analysis-project
foam scan --project path/to/analysis-project
foam analyze --project path/to/analysis-project
```

`init` inventories unique runs and writes project settings plus editable metadata. `scan` adds new runs and preserves existing decisions. `analyze` imports signals, computes per-run suggestions/results and plots, then produces study statistics from explicitly included study properties. It can produce training diagnostics even when no study records are present. It must not manufacture empty-study statistics from training runs.

Use a standard installable Python package, initially targeting Python 3.11 or later, with installation instructions for macOS and Windows virtual environments. Core dependencies are h5py, NumPy, SciPy, and Matplotlib; standard-library ZIP/XML/CSV/TOML handling is sufficient for the remaining I/O. Avoid a TeX installation or GUI backend requirement for plot generation.

Separate modules for archive import, the common data model/units, metadata, mechanics/fit selection, statistics, uncertainty, plotting, and the CLI. Use an ordinary local folder for inputs/configuration/results; a database is unnecessary for this dataset.

Each analysis output set records the input fingerprints, selected metadata/configuration, software version, fit method, and inclusion decisions. Reruns from the same inputs and settings should produce the same numerical results. Source archives and review decisions are never overwritten by analysis output.

## 13. Deliverables generated by the application

| Output | Contents |
|---|---|
| `curves.csv` | Unique run UUID, role, original scan/session index, time, displacement, force, recomputed stress/strain, fit membership, and point flags |
| `specimen_results.csv` | Specimen properties, units, fit diagnostics/bounds, statuses, reasons, and metadata |
| `group_summary.csv` | Nine planned study conditions, actual valid counts, descriptive statistics, and sampling intervals |
| `comparisons.csv` | Prespecified contrasts, effect estimates, unadjusted confidence intervals, raw/adjusted p-values, and availability status |
| `temperature_models.csv` | Material/property, temperature basis, coefficients, fit diagnostics, and valid temperature domain |
| `uncertainty_budget.csv` | Known components, assumptions, propagated contributions/sensitivities, missing components, and status |
| `quality_flags.csv` | Run/property/point flags and review decisions |
| `source_inventory.csv` | UUIDs, archive aliases/fingerprints, original MTS settings, units, and sample counts |

Generate each figure in PDF: per-run force–displacement and apparent stress–strain/fit diagnostics; replicate overlays by condition; individual values and means/95% sampling intervals versus temperature; descriptive temperature-model diagnostics; and uncertainty component/sensitivity plots where quantitative information exists.

Use readable material colours consistent with teal PET, gold/yellow SAN, and brown PVC. Label apparent quantities and units explicitly. Show training figures as training. Do not generate an averaged stress–strain curve by padding short/failed specimens or inventing a common post-fracture domain.

## 14. Completion criteria for the subsequent implementation

- Import all supplied archives without TestSuite; recover five unique training runs and preserve their 11 source occurrences without duplicated observations.
- Read the observed HDF5 unit metadata and agree with the stored raw arrays for the same run.
- Recompute all primary properties using project geometry; retain disagreements with MTS settings/results as provenance.
- Exercise metadata editing, interval overrides, and independent modulus/strength decisions through the CLI.
- Keep the training set out of every study inference and clearly report an empty study dataset until study runs are supplied.
- Use actual valid specimen counts, the prespecified comparison plan, and explicit uncertainty status.
- Produce usable CSVs and legible PDF diagnostics on macOS and Windows, with a reproducible numerical workflow.
- Document unsupported layouts and remaining calibration/temperature limitations rather than requiring unavailable facts to be invented.

These are implementation acceptance criteria, not a claim that the unbuilt application has passed them.

## 15. Sources and method references

The experimental decisions above come from the requirements conversation and direct inspection of the three supplied `.tsproj` archives. The numerical fit thresholds, CSV field names, command names, and statistical comparison protocol are explicit implementation defaults chosen to complete the specification.

- [ISO 1926:2005 preview](https://cdn.standards.iteh.ai/samples/34845/388351893bbf4939b6f4d4919873169d/ISO-1926-2005.pdf): gauge-mark elongation and tensile-property calculations. Its calculation section does not prescribe the automatic modulus interval used here.
- [ISO 527-1 scope](https://www.iso.org/standard/527-1): identifies rigid cellular materials as generally outside its normal application and refers to ISO 1926.
- [h5py quick start](https://docs.h5py.org/en/stable/quick.html): direct access to HDF5 groups, datasets, and attributes.
- [MTS Criterion specifications](https://www.mts.com/en/products/materials/static-materials-test-systems/criterion-electromechanical): distinguishes displacement and extensometer-related strain specifications.
- [MTS LPS load-cell specifications](https://www.mts.com/en/products/materials/load-cells/low-profile-shear-beam-load-cells): published LPS.104 family capacity and accuracy range; the actual instrument's calibration remains authoritative.
- [NIST TN 1297, Type B uncertainty](https://www.nist.gov/pml/nist-technical-note-1297/nist-tn-1297-4-type-b-evaluation-standard-uncertainty): interpreting specifications and rectangular bounds.
- [GUM Annex F](https://www.iso.org/sites/JCGM/GUM/JCGM100/C045315e-html/C045315e_FILES/MAIN_C045315e/AF_e.html): shared effects, correlation, and practical uncertainty evaluation.
- [NIST two-sample t-test](https://www.itl.nist.gov/div898/handbook/eda/section3/eda353.htm) and [SciPy Welch implementation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html): independent-sample mean comparisons without assuming equal variances.
- [R statistical documentation for Holm adjustment](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html): documented multiple-comparison adjustment method; this is a method reference, not a requirement to use R.
