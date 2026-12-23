"""Baseline selection, offset invariance, review, and end-to-end provenance."""
from pathlib import Path
import csv
import hashlib
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from test_application import acquisition, archive, config, curve, metadata, specimen_analyses, uid
from foam_analysis.config import baseline_temperature, default_text, validate
from foam_analysis.mechanics import analyze_run, finalize_eligibility
from foam_analysis.metadata import FIELDS, parse_metadata, write_csv
from foam_analysis.importer import read_projects
from foam_analysis.pipeline import analyze, scan
from foam_analysis.statistics import comparisons, summaries
from foam_analysis.uncertainty import budget


class BaselineTests(unittest.TestCase):
    def test_new_plan_accepts_25_and_all_baseline_contrasts_use_it(self):
        cfg = config(); validate(cfg)
        self.assertEqual(baseline_temperature(cfg), 25)
        row, issues = parse_metadata(metadata(uid(1), temperature=25), cfg)
        self.assertFalse(any(i.severity == 'error' for i in issues))
        contrasts = comparisons(specimen_analyses(), cfg)
        self.assertEqual(len(contrasts), 22)
        self.assertTrue(all(r['temperature_b_c'] == 25 for r in contrasts if r['contrast_kind'] == 'temperature_vs_baseline'))
        self.assertTrue(all(r['status'] == 'available' for r in contrasts))
        self.assertFalse(any(r['temperature_setpoint_c'] == 20 for r in summaries([], cfg)))

    def test_configured_baseline_is_not_hardcoded_to_20_or_25(self):
        cfg = config(); cfg['plan']['baseline_temperature_c'] = 30.
        for mat in ('PET', 'SAN', 'PVC'): cfg['plan'][mat][0] = 30.
        validate(cfg)
        rows = comparisons([], cfg)
        self.assertTrue(all(r['temperature_b_c'] == 30 for r in rows if r['contrast_kind'] == 'temperature_vs_baseline'))
        cfg['plan']['PET'][0] = 25
        with self.assertRaises(ValueError): validate(cfg)

    def test_legacy_20_plan_and_missing_zero_settings_remain_readable(self):
        cfg = config(); del cfg['plan']['baseline_temperature_c']; del cfg['force_zero']
        for mat in ('PET', 'SAN', 'PVC'): cfg['plan'][mat][0] = 20.
        validate(cfg)
        self.assertEqual(cfg['plan']['baseline_temperature_c'], 20.)
        self.assertEqual(cfg['force_zero']['method'], 'first_sample')
        rows = comparisons([], cfg)
        self.assertTrue(all(r['temperature_b_c'] == 20 for r in rows if r['contrast_kind'] == 'temperature_vs_baseline'))

    def test_invalid_zero_configuration_is_rejected(self):
        for value in ('manual', 'typo', None):
            cfg = config(); cfg['force_zero']['method'] = value
            with self.assertRaises(ValueError): validate(cfg)
        cfg = config(); cfg['force_zero']['large_offset_fraction'] = -1
        with self.assertRaises(ValueError): validate(cfg)


class ForceZeroTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'shift.tsproj'
        self.cfg = config()

    def run_analysis(self, bias=0., edits=None, force=None, cfg=None):
        t, x, f = curve()
        if force is not None: f = np.asarray(force)
        archive(self.path, [(uid(600), acquisition(t, x, f+bias))])
        run = read_projects([self.path]).runs[uid(600)]
        row = metadata(run.uuid, temperature=25) | (edits or {})
        return analyze_run(run, row, cfg or self.cfg)

    def test_positive_and_negative_offsets_cancel_without_mutating_raw_arrays(self):
        base = self.run_analysis(); raw = curve()[2]
        for bias in (500., -500.):
            a = self.run_analysis(bias)
            np.testing.assert_array_equal(a.session.force_n, raw+bias)
            np.testing.assert_allclose(a.corrected_force_n, base.corrected_force_n, atol=1e-12)
            self.assertEqual(a.corrected_force_n[0], 0.)
            self.assertAlmostEqual(a.force_offset_n, raw[0]+bias)
            self.assertAlmostEqual(a.fit.modulus_mpa, 200., places=8)
            self.assertAlmostEqual(a.strength_mpa, (raw.max()-raw[0])/250.)
            np.testing.assert_array_equal(a.session.displacement_mm, base.session.displacement_mm)

    def test_manual_offset_and_disabled_mode_have_distinct_meanings(self):
        raw = curve()[2]
        a = self.run_analysis(40, {'force_offset_n':'40'})
        self.assertEqual(a.force_zero_method, 'manual')
        np.testing.assert_allclose(a.corrected_force_n, raw)
        self.assertAlmostEqual(a.strength_mpa, raw.max()/250.)
        a = self.run_analysis(40, {'force_zero_method':'none'})
        self.assertEqual(a.force_offset_n, 0.)
        np.testing.assert_array_equal(a.corrected_force_n, raw+40)
        a = self.run_analysis(40, {'force_zero_method':'manual', 'force_offset_n':'0'})
        self.assertEqual(a.force_zero_method, 'manual')
        np.testing.assert_array_equal(a.corrected_force_n, raw+40)

    def test_global_disable_can_be_overridden_per_run(self):
        cfg = config(); cfg['force_zero']['method'] = 'none'
        a = self.run_analysis(cfg=cfg)
        np.testing.assert_array_equal(a.corrected_force_n, curve()[2])
        a = self.run_analysis(edits={'force_zero_method':'first_sample'}, cfg=cfg)
        self.assertEqual(a.corrected_force_n[0], 0.)

    def test_correction_precedes_the_peak_fraction_search(self):
        zeroed = self.run_analysis(1000.)
        raw = self.run_analysis(1000., {'force_zero_method':'none'})
        self.assertIsNotNone(zeroed.fit)
        self.assertAlmostEqual(zeroed.fit.modulus_mpa, 200., places=8)
        self.assertIsNone(raw.fit)  # All raw loads are above half the uncorrected peak.

    def test_invalid_or_conflicting_offsets_block_both_properties(self):
        cases = [
            {'force_zero_method':'manual'},
            {'force_zero_method':'none','force_offset_n':'5'},
            {'force_zero_method':'first_sample','force_offset_n':'5'},
            {'force_offset_n':'nan'}, {'force_offset_n':'inf'}, {'force_offset_n':'bad'},
            {'force_zero_method':'typo'}, {'force_offset_standard_uncertainty_n':'-1'},
        ]
        for edit in cases:
            with self.subTest(edit=edit):
                a = self.run_analysis(edits=edit); finalize_eligibility([a])
                self.assertIsNone(a.corrected_force_n)
                self.assertFalse(a.eligible_modulus); self.assertFalse(a.eligible_strength)

    def test_nonfinite_initial_sample_is_not_replaced_by_a_later_sample(self):
        f = curve()[2]; f[0] = np.nan
        a = self.run_analysis(force=f)
        self.assertIsNone(a.corrected_force_n)
        self.assertTrue(np.isnan(a.session.force_n[0]))
        self.assertTrue(any(i.code == 'invalid_force_zero' for i in a.issues))
        a = self.run_analysis(force=f, edits={'force_offset_n':'10'})
        self.assertIsNotNone(a.corrected_force_n)
        self.assertTrue(np.isnan(a.corrected_force_n[0]))

    def test_constant_force_after_zero_has_no_invented_tensile_peak(self):
        a = self.run_analysis(force=np.full(301, 70.))
        self.assertIsNone(a.strength_mpa); self.assertIsNone(a.fit)
        self.assertTrue(any(i.code == 'no_tensile_force' for i in a.issues))

    def test_large_offset_requires_a_real_property_review_reason(self):
        a = self.run_analysis(1000, {'modulus_reason':'', 'strength_reason':''})
        finalize_eligibility([a])
        self.assertTrue(any(i.code == 'large_force_zero_offset' for i in a.issues))
        self.assertFalse(a.eligible_modulus); self.assertFalse(a.eligible_strength)

    def test_offset_uncertainty_is_not_silently_zero(self):
        a = self.run_analysis(); rows = budget(a, self.cfg)
        r = next(r for r in rows if r['component']=='force_zero_offset' and r['property']=='strength_mpa')
        self.assertEqual(r['status'], 'unknown')
        self.assertIsNone(r['variance_contribution_mpa2'])
        previous = a.uncertainty['strength_mpa_partial_standard_uncertainty_mpa']
        b = self.run_analysis(edits={'force_offset_standard_uncertainty_n':'0.5'})
        budget(b, self.cfg)
        actual = b.uncertainty['strength_mpa_partial_standard_uncertainty_mpa']
        self.assertAlmostEqual(actual**2, previous**2+(.5/250)**2, places=12)
        self.assertAlmostEqual(a.fit.modulus_mpa, b.fit.modulus_mpa)

    def test_diagnostic_and_condition_plots_use_corrected_forces(self):
        import matplotlib.pyplot as plt
        from foam_analysis.plotting import run_plots, study_plots
        a = self.run_analysis(70.)
        captured = {}
        def capture(fig, path):
            captured[path.parent.name] = [np.asarray(line.get_ydata()).copy() for line in fig.axes[0].lines]
            plt.close(fig)
        with patch('foam_analysis.plotting.save', side_effect=capture):
            run_plots(a, self.cfg, Path(self.tmp.name)/'figures', [])
            study_plots([a], summaries([a], self.cfg), [], {}, self.cfg, Path(self.tmp.name)/'figures')
        np.testing.assert_array_equal(captured['runs'][0], a.session.force_n)
        np.testing.assert_array_equal(captured['runs'][1], a.corrected_force_n)
        np.testing.assert_array_equal(captured['conditions'][0], a.corrected_force_n/250.)


class ExportTests(unittest.TestCase):
    def test_export_preserves_original_units_and_never_zeros_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/'source.tsproj'; project = root/'project'; project.mkdir()
            t, x, f = curve(); f = f+70.
            archive(source, [(uid(700), acquisition(t,x,f,units={'force':'kN','time':'sec','displacement':'m'}))])
            fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
            (project/'project.toml').write_text(default_text(['../source.tsproj']))
            scan(project); write_csv(project/'metadata.csv',[metadata(uid(700),temperature=25)], FIELDS)
            for iteration in range(2):
                result = analyze(project, plots=False); out = Path(result['output'])
                with (out/'curves.csv').open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual(float(rows[0]['force_n']),0.)
                self.assertEqual(float(rows[0]['recorded_force_n']), f[0])
                self.assertEqual(float(rows[0]['original_force']), f[0]/1000.)
                self.assertEqual(rows[0]['original_force_unit'],'kN')
                self.assertAlmostEqual(max(float(r['force_n']) for r in rows), f.max()-f[0])
                with (out/'specimen_results.csv').open() as stream:
                    specimen = next(csv.DictReader(stream))
                self.assertEqual(float(specimen['force_offset_n']), f[0])
                self.assertAlmostEqual(float(specimen['strength_mpa']), (f.max()-f[0])/250.)
                self.assertTrue((out/'RUN_STATUS.txt').read_text().startswith('COMPLETE'))
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),fingerprint)


if __name__ == '__main__': unittest.main()
