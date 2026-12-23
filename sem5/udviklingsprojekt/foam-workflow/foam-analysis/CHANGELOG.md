# Changes

## 0.2.0 - 10 November 2026

- Use 25 °C as the actual default study baseline. Baseline temperature is configurable and used consistently in validation and comparisons. Existing explicitly configured 20 °C studies remain readable.
- Subtract each run's first acquired force before mechanical calculations by default. Preserve the original acquisition and separately export recorded and corrected force/stress with the applied signed offset.
- Support per-run manual offsets, disabling correction, and an optional offset standard uncertainty. Reject conflicting methods and invalid reference values explicitly.
- Plot acquired and corrected forces together and use corrected values for fit selection, strength, force-range checks, study curves, and statistical results.
- Flag large offsets and retain the assumption that the acquisition start is the force reference. Do not claim that unknown physical preload, load drift, or missing pre-acquisition deformation has been recovered.
- Update the guide, metadata starter, training reference outputs, provenance, and tests. All 31 automated checks pass; the installed CLI also processes the supplied 34 unique runs.
