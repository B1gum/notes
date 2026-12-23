# Validation of version 0.2.0

Validation environment: Linux, CPython 3.12.14, NumPy 2.3.5, SciPy 1.17.0, h5py 3.16.0, Matplotlib 3.10.8.

## Automated checks

The standard-library unittest suite contains 31 checks. All pass. They cover:

- The supplied archives: three snapshots, five unique UUIDs, 11 source occurrences, and scan counts 30/288/242/224/497. Acquired force, displacement, and time agree with each run's stored raw analysis arrays.
- Explicit unit conversion with reordered HDF5 signal columns; refusal to guess unsupported units.
- Conflicting acquired variants under one UUID and selection by source-archive fingerprint.
- Multiple sessions and a time reset, which are retained/flagged without producing a fictitious single-test result.
- Preservation of metadata edits and extra user columns when new runs are scanned.
- A known linear force/displacement law, recovered modulus/stiffness/intercept, and preservation of nonzero initial displacement.
- Manual interval overrides, independent modulus/strength decisions, critical-flag reasons, and blocking errors.
- Known-answer uncertainty propagation, geometry covariance, and the coherent displacement-bound envelope.
- Actual specimen counts in Student-t intervals, the 22-comparison Holm family, and exclusion of training observations from statistical routines.
- A consistent measured/nominal temperature basis within each descriptive model.
- Explicit export and flagging of a non-finite original measurement.
- An end-to-end synthetic study containing 45 study records plus a training record. The output contains five valid values per condition/property; the training value does not enter the study statistics.
- The actual 25 °C default baseline, a different explicitly configured baseline, legacy 20 °C configurations, and all baseline comparisons using the effective configuration.
- First-sample subtraction with positive and negative offsets, manual and disabled correction, invalid or conflicting settings, and no fabricated reference when the first sample is not finite.
- Offset invariance of corrected traces and the known free-intercept slope, correction before automatic interval selection, large-offset review requirements, and an explicitly supplied offset standard uncertainty in the strength budget.
- The corrected force arrays used in diagnostic and condition plots, unmodified acquired arrays, original kN units preserved alongside normalised raw/corrected N, and repeated analysis without double subtraction or source changes.

Synthetic records test numerical behaviour. They are not experimental results and are not supplied as study data.

## Packaging and figures

The pure-Python wheel was built, installed into a separate location, and exercised through its `foam` console entry point from outside the source directory. The actual training data were analysed through that installed application.

The training example produces 13 PDFs and 13 corresponding SVGs: per-run diagnostics, partial uncertainty budgets, empty-study temperature views, and modulus sensitivity ranges. Its scientific study tables remain empty of accepted observations.

The synthetic study also exercised the replicate, temperature-summary, and model/residual report paths, producing 17 PDFs and 17 corresponding SVGs. Representative training and synthetic PDFs were rendered to PNG and visually inspected for legibility, clipping, labels, and separation of sampling intervals from sensitivity ranges.

Original uploaded archives and bundled copies have identical fingerprints. Source files are opened read-only; the application writes new analysis folders and preserves the editable metadata/configuration.

The updated installed CLI was also exercised on `data(1).zip`: 32 archives, 40 source occurrences, and 34 unique runs. All 34 corrected traces start at zero with the first-sample default; every corrected scan equals its recorded force minus the logged per-run offset. The original archive files still match the entries in the upload. Five known training runs remain excluded, while 29 later records remain unknown/pending in the supplied metadata starter. No study approvals, chamber measurements, heating durations, or failure classifications were invented.

The complete diagnostic pass for that starter produced 71 PDFs and 71 SVGs. Example force-zero arithmetic: `teal_25_2.tsproj` has recorded initial force 71.6572036743164 N and recorded peak 257.6557922363281 N, giving corrected peak 185.99858856201172 N and candidate strength 0.7439943542480468 MPa. This confirms subtraction and downstream use, not that acquisition began physically unloaded. The large-offset flag is retained.

## Scope of the evidence

This is functional/numerical validation of v0.2.0 against the supplied TestSuite layout and controlled examples. It does not validate intrinsic material modulus, an unknown calibration, the physical unloaded state at acquisition start, or the scientific validity of a specimen's failure. Proposed fit thresholds remain subject to review using diagnostic plots.

The code uses platform-neutral Python paths and noninteractive rendering and is packaged for macOS and Windows. Native macOS/Windows execution was not available during this validation; those systems have not been claimed as tested.
