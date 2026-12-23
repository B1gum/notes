"""Known-answer and end-to-end checks, using deterministic inputs, not random fixtures."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
import uuid
import zipfile
from xml.etree import ElementTree as ET

import h5py
import numpy as np
from scipy import stats

from foam_analysis.config import default_text, validate
from foam_analysis.importer import read_projects
from foam_analysis.mechanics import analyze_run, finalize_eligibility
from foam_analysis.metadata import FIELDS, read_rows, sync_metadata, write_csv
from foam_analysis.models import Analysis, Fit, Run
from foam_analysis.pipeline import analyze, scan
from foam_analysis.statistics import comparisons, holm, summaries, temperature_models
from foam_analysis.uncertainty import budget


def config():
    cfg = tomllib.loads(default_text(["."]))
    cfg["uncertainty"]["force_min_n"] = .1
    cfg["uncertainty"]["force_specification_verified"] = True
    return cfg


def uid(n):
    return str(uuid.UUID(int=n))


def curve(modulus=200., n=301, offset=10.):
    t = np.arange(n)*.1
    x = np.linspace(.05, .65, n)  # mm; deliberately not zero at the first scan
    f = modulus*(x/50.)*250. + offset
    f[-1] = 0.  # A recorded post-peak drop, not a stop exactly at maximum.
    return t, x, f


def acquisition(t, x, f, order=("displacement", "force", "time"), units=None, sessions=1):
    units = units or {"displacement": "m", "force": "N", "time": "sec"}
    identifiers = {"displacement": "_Extension", "force": "_Load", "time": "_Time"}
    dimensions = {"displacement": "length", "force": "force", "time": "time"}
    factors = {"m": 1000., "mm": 1., "kN": 1000., "N": 1., "sec": 1., "s": 1., "ms": .001, "volts": 1.}
    values = {"displacement": x, "force": f, "time": t}
    buf = io.BytesIO()
    dtype = np.dtype([(n, h5py.string_dtype("utf-8")) for n in ("Name", "Identifier", "Dimension", "Unit")])
    with h5py.File(buf, "w") as h:
        for j in range(sessions):
            g = h.create_group(f"Session{j:016d}")
            g.attrs["SessionIndex"] = j; g.attrs["AcquiredDataFormatVersion"] = 1
            rows = [(k, identifiers[k], dimensions[k], units[k]) for k in order]
            g.create_dataset("Signals", data=np.array(rows, dtype=dtype))
            g.create_dataset("Scans", data=np.column_stack([values[k]/factors[units[k]] for k in order]))
    return buf.getvalue()


def archive(path, runs):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for index, (identifier, data) in enumerate(runs):
            p = f"Projects/Unusual.Project/Tests/Another.Test/TestRuns/R{index}.TestRun"
            root = ET.Element("TestRun", version="4.10")
            for key, val in (("Name", f"TSR{index+1}"), ("Date", f"11/06/2026 10:{index%60:02d}:00"), ("UniqueId", "{"+identifier+"}")):
                ET.SubElement(root, key).text = val
            z.writestr(p+"/TestRun.Traits", ET.tostring(root))
            detail = ET.Element("TestRun", version="4.10")
            variables = ET.SubElement(detail, "Variables")
            for name, val in (("Width", .025), ("Thickness", .01), ("GageLength", .0508)):
                v = ET.SubElement(variables, "Variable")
                ET.SubElement(v, "Name").text = name
                ET.SubElement(v, "Value").text = str(val)
            z.writestr(p+"/TestRun.1.Traits", ET.tostring(detail))
            z.writestr(p+"/Data/RenamedDaq.h5", data)


def metadata(identifier, material="SAN", temperature=65, role="study"):
    return dict.fromkeys(FIELDS, "") | dict(run_uuid=identifier, specimen_id="S-"+identifier[-6:], role=role,
        material=material, temperature_setpoint_c=str(temperature), temperature_measured_c=str(temperature+.2),
        heating_minutes="7", failure_mode="gauge", modulus_status="include", strength_status="include",
        modulus_reason="Reviewed synthetic elastic region", strength_reason="Reviewed synthetic post-peak record")


class ImportTests(unittest.TestCase):
    def test_actual_archives_deduplicate_and_match_stored_raw_arrays(self):
        folder = Path(__file__).resolve().parents[1]/"examples/training-inputs"
        files = sorted(folder.glob("*.tsproj"))
        self.assertEqual(len(files), 3)
        cat = read_projects(files)
        self.assertEqual(len(cat.runs), 5)
        self.assertEqual(sum(len(r.sources) for r in cat.runs.values()), 11)
        self.assertEqual(sorted(len(r.variant.sessions[0].time_s) for r in cat.runs.values()), [30, 224, 242, 288, 497])
        for run in cat.runs.values():
            self.assertEqual(len(run.variants), 1)
            s = run.variant.sessions[0]; source = run.variant.sources[0]
            with zipfile.ZipFile(source.archive) as z:
                ref = source.internal_path+"/AnalysisRuns/ANR1.AnalysisRun/persistent.h5"
                with h5py.File(io.BytesIO(z.read(ref)), "r") as h:
                    v = h["Values"][0]
                    np.testing.assert_array_equal(s.force_n, v["_LoadArray"])
                    np.testing.assert_array_equal(s.time_s, v["_TimeArray"])
                    np.testing.assert_array_equal(s.displacement_mm, v["_ExtensionArray"]*1000)
            self.assertNotEqual(float(s.displacement_mm[0]), 0.)
        self.assertFalse(cat.issues)

    def test_explicit_units_and_reordered_signal_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"units.tsproj"; t, x, f = curve()
            archive(p, [(uid(1), acquisition(t, x, f, order=("force", "time", "displacement"),
                     units={"force": "kN", "time": "ms", "displacement": "mm"}))])
            s = read_projects([p]).runs[uid(1)].variant.sessions[0]
            np.testing.assert_allclose(s.time_s, t); np.testing.assert_allclose(s.force_n, f); np.testing.assert_allclose(s.displacement_mm, x)

    def test_unknown_units_are_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"bad.tsproj"; t, x, f = curve()
            archive(p, [(uid(2), acquisition(t, x, f, units={"force": "volts", "time": "sec", "displacement": "m"}))])
            r = read_projects([p]).runs[uid(2)]
            self.assertFalse(r.variant.sessions)
            self.assertTrue(any(i.code == "unsupported_acquisition" for i in r.variant.issues))
            a = analyze_run(r, metadata(uid(2)), config()); finalize_eligibility([a])
            self.assertIsNone(a.strength_mpa); self.assertFalse(a.eligible_strength)

    def test_conflicting_uuid_requires_explicit_archive_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp)/"a.tsproj", Path(tmp)/"b.tsproj"
            archive(a, [(uid(3), acquisition(*curve(100)))])
            archive(b, [(uid(3), acquisition(*curve(200)))])
            cat = read_projects([a, b]); self.assertIsNone(cat.runs[uid(3)].selected)
            sha = cat.archives[str(b.resolve())]
            selected = read_projects([a, b], {uid(3): sha}).runs[uid(3)]
            self.assertIsNotNone(selected.variant)
            np.testing.assert_allclose(selected.variant.sessions[0].force_n, curve(200)[2])

    def test_multiple_sessions_are_retained_and_not_combined(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"multi.tsproj"
            archive(p, [(uid(4), acquisition(*curve(), sessions=2))])
            r = read_projects([p]).runs[uid(4)]
            self.assertEqual(len(r.variant.sessions), 2)
            a = analyze_run(r, metadata(uid(4)), config()); finalize_eligibility([a])
            self.assertIsNone(a.fit); self.assertIsNone(a.strength_mpa)

    def test_scan_preserves_edits_and_extra_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); p = root/"one.tsproj"; m = root/"metadata.csv"
            archive(p, [(uid(5), acquisition(*curve()))])
            sync_metadata(m, read_projects([p]))
            rows, fields = read_rows(m); rows[0].update(specimen_id="Do not overwrite", operator="Noah", role="training")
            write_csv(m, rows, fields+["operator"])
            archive(p, [(uid(5), acquisition(*curve())), (uid(6), acquisition(*curve(210)))])
            added, total = sync_metadata(m, read_projects([p]))
            rows, fields = read_rows(m)
            self.assertEqual((added, total), (1, 2)); self.assertIn("operator", fields)
            self.assertEqual(rows[0]["specimen_id"], "Do not overwrite"); self.assertEqual(rows[0]["operator"], "Noah")
            self.assertEqual(rows[0]["role"], "training"); self.assertEqual(rows[1]["role"], "unknown")

    def test_time_reset_blocks_results_even_with_an_inclusion_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"reset.tsproj"; t, x, f = curve()
            t[150:] -= t[150]
            archive(p, [(uid(7), acquisition(t, x, f))])
            r = read_projects([p]).runs[uid(7)]
            a = analyze_run(r, metadata(r.uuid), config()); finalize_eligibility([a])
            self.assertTrue(any(i.code == "nonincreasing_time" for i in a.issues))
            self.assertIsNone(a.fit); self.assertFalse(a.eligible_strength)


class MechanicsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"curve.tsproj"
        self.cfg = config()

    def make(self, n=301, modulus=200.):
        archive(self.path, [(uid(10), acquisition(*curve(modulus, n)))])
        return read_projects([self.path]).runs[uid(10)]

    def test_known_modulus_stiffness_and_unshifted_peak_strain(self):
        r = self.make(); a = analyze_run(r, metadata(r.uuid), self.cfg)
        self.assertIsNotNone(a.fit)
        self.assertAlmostEqual(a.fit.modulus_mpa, 200., places=8)
        self.assertAlmostEqual(a.fit.stiffness_n_per_mm, 1000., places=8)
        self.assertAlmostEqual(a.fit.intercept_mpa, -.2, places=10)
        self.assertAlmostEqual(a.strain_at_peak, curve()[1][-2]/50.)
        finalize_eligibility([a]); self.assertTrue(a.eligible_modulus); self.assertTrue(a.eligible_strength)

    def test_manual_interval_and_separate_property_exclusion(self):
        r = self.make(n=10); m = metadata(r.uuid)
        a = analyze_run(r, m, self.cfg); self.assertIsNone(a.fit)
        m.update(fit_strain_min_pct="0.1", fit_strain_max_pct="1.2", failure_mode="bond",
                 strength_status="exclude", strength_reason="Bond separated after initial region")
        a = analyze_run(r, m, self.cfg); finalize_eligibility([a])
        self.assertAlmostEqual(a.fit.modulus_mpa, 200., places=8)
        self.assertEqual(a.fit.origin, "manual"); self.assertTrue(a.eligible_modulus); self.assertFalse(a.eligible_strength)

    def test_critical_flags_need_reason_and_errors_cannot_be_overridden(self):
        r = self.make(); cfg = config(); cfg["uncertainty"]["force_min_n"] = 100.
        m = metadata(r.uuid); m["modulus_reason"] = ""
        a = analyze_run(r, m, cfg); finalize_eligibility([a]); self.assertFalse(a.eligible_modulus)
        m["modulus_reason"] = "Reviewed fit below generic force range; uncertainty remains partial"
        a = analyze_run(r, m, cfg); finalize_eligibility([a]); self.assertTrue(a.eligible_modulus)
        m["fit_strain_max_pct"] = "nonsense"
        a = analyze_run(r, m, cfg); finalize_eligibility([a]); self.assertFalse(a.eligible_modulus)

    def test_partial_budget_and_displacement_bound_have_known_answers(self):
        r = self.make(); a = analyze_run(r, metadata(r.uuid), self.cfg)
        rows = budget(a, self.cfg)
        rel = np.array([.1/25, .1/10, .1/50, .006])/np.sqrt(3.)
        expected = a.fit.modulus_mpa*np.sqrt(np.sum(rel**2))
        self.assertAlmostEqual(a.uncertainty["modulus_mpa_partial_standard_uncertainty_mpa"], expected, places=10)
        span = np.ptp(a.session.displacement_mm[a.fit.indices])
        self.assertAlmostEqual(a.uncertainty["displacement_high_mpa"], 200/(1-.016/span), places=9)
        self.assertAlmostEqual(a.uncertainty["displacement_low_mpa"], 200/(1+.016/span), places=9)
        self.assertTrue(any(row["component"] == "partial_combined" and row["status"] == "partial" for row in rows))
        # Shared correlated dimensions change the budget; they cannot just be summed independently.
        cfg = config(); cfg["uncertainty"]["geometry_correlation"] = [[1., 1., 0.], [1., 1., 0.], [0., 0., 1.]]
        validate(cfg); budget(a, cfg)
        extra = 2*(200*.1/25/np.sqrt(3.))*(200*.1/10/np.sqrt(3.))
        self.assertAlmostEqual(a.uncertainty["modulus_mpa_partial_standard_uncertainty_mpa"]**2, expected**2+extra, places=10)


def specimen_analyses():
    out = []; serial = 100
    for mi, mat in enumerate(("PET", "SAN", "PVC")):
        for t in config()["plan"][mat]:
            for j in range(5):
                identifier = uid(serial); serial += 1
                meta = metadata(identifier, mat, t)
                meta["temperature_setpoint_c"] = t; meta["temperature_measured_c"] = t+.2
                value = 10+mi*5 - .02*(t-25) + (j-2)*.1
                fit = Fit(np.arange(3), "manual", value, value*5, 0., 1., 0., 0., .001, .01)
                a = Analysis(Run(identifier, identifier, "", []), meta, [], fit=fit,
                             strength_mpa=.5+mi*.1-.001*(t-25)+(j-2)*.01,
                             eligible_modulus=True, eligible_strength=True)
                out.append(a)
    return out


class StatisticsTests(unittest.TestCase):
    def test_property_specific_n_student_t_and_training_exclusion(self):
        aa = specimen_analyses(); aa[0].eligible_modulus = False
        training = specimen_analyses()[0]
        training.metadata["role"] = "training"; training.fit.modulus_mpa = 1e8
        aa.append(training)
        rows = summaries(aa, config())
        e = next(r for r in rows if r["material"] == "PET" and r["temperature_setpoint_c"] == 25 and r["property"] == "modulus_mpa")
        strength = next(r for r in rows if r["material"] == "PET" and r["temperature_setpoint_c"] == 25 and r["property"] == "strength_mpa")
        self.assertEqual(len(rows), 18); self.assertEqual(e["valid_n"], 4); self.assertEqual(strength["valid_n"], 5)
        values = np.array([9.9, 10., 10.1, 10.2])
        self.assertAlmostEqual(e["mean_mpa"], values.mean())
        self.assertAlmostEqual(e["ci_high_mpa"], values.mean()+stats.t.ppf(.975, 3)*values.std(ddof=1)/2)

    def test_prespecified_family_and_no_unmatched_temperature_comparison(self):
        aa = specimen_analyses(); rows = comparisons(aa, config())
        self.assertEqual(len(rows), 22); self.assertTrue(all(r["family_size"] == 22 for r in rows))
        self.assertTrue(all(r["status"] == "available" for r in rows))
        for r in rows:
            if r["contrast_kind"] == "matched_temperature_material":
                self.assertEqual(r["temperature_a_c"], r["temperature_b_c"])
        self.assertEqual(holm([.001, None, .01]), [.003, None, .02])

    def test_models_use_one_temperature_basis_and_keep_training_out(self):
        aa = specimen_analyses(); aa[0].metadata["temperature_measured_c"] = None
        training = specimen_analyses()[0]; training.metadata["role"] = "training"; training.fit.modulus_mpa = 1e7; aa.append(training)
        models, detail = temperature_models(aa, config())
        pet = next(m for m in models if m["material"] == "PET" and m["property"] == "modulus_mpa")
        self.assertEqual(pet["temperature_basis"], "nominal_consistent_fallback")
        self.assertEqual(pet["n"], 15); self.assertAlmostEqual(pet["slope_mpa_per_c"], -.02, places=12)
        self.assertEqual(detail[("PET", "modulus_mpa")]["grid"][-1], 150)


class WorkflowTests(unittest.TestCase):
    def test_nonfinite_raw_values_are_exported_explicitly_and_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/"missing.tsproj"
            t, x, f = curve(); f[0] = np.nan
            archive(source, [(uid(999), acquisition(t, x, f))])
            (root/"project.toml").write_text(default_text(["missing.tsproj"]), encoding="utf-8")
            scan(root, "training")
            result = analyze(root, plots=False)
            with (Path(result["output"])/"curves.csv").open() as stream:
                first = next(csv.DictReader(stream))
            self.assertEqual(first["original_force"], "NaN")
            self.assertIn("nonfinite_measurement", first["point_flags"])
            self.assertEqual(result["included_strength"], 0)

    def test_full_45_specimen_pipeline_and_training_cannot_pollute_it(self):
        with tempfile.TemporaryDirectory(prefix="foam analysis spaces ") as tmp:
            root = Path(tmp); project = root/"project"; project.mkdir()
            source = root/"study.tsproj"; raw = []; rows = []; serial = 200
            for mi, mat in enumerate(("PET", "SAN", "PVC")):
                for t in config()["plan"][mat]:
                    for j in range(5):
                        identifier = uid(serial); serial += 1
                        raw.append((identifier, acquisition(*curve(200+mi*20-.5*(t-25)+j))))
                        rows.append(metadata(identifier, mat, t))
            training_uid = uid(900)
            raw.append((training_uid, acquisition(*curve(900))))
            rows.append(metadata(training_uid, "PET", 150, "training"))
            archive(source, raw)
            text = default_text(["../study.tsproj"]).replace("force_min_n = 100.0", "force_min_n = 0.1")
            (project/"project.toml").write_text(text, encoding="utf-8")
            scan(project)
            write_csv(project/"metadata.csv", rows, FIELDS)
            result = analyze(project, plots=False)
            self.assertEqual(result["study_runs"], 45); self.assertEqual(result["training_runs"], 1)
            self.assertEqual(result["included_modulus"], 45); self.assertEqual(result["included_strength"], 45)
            out = Path(result["output"])
            with (out/"group_summary.csv").open() as f:
                group = list(csv.DictReader(f))
            self.assertTrue(all(int(r["valid_n"]) == 5 for r in group))
            with (out/"comparisons.csv").open() as f:
                self.assertEqual(len(list(csv.DictReader(f))), 22)
            self.assertTrue((out/"RUN_STATUS.txt").read_text(encoding="utf-8").startswith("COMPLETE\n"))
            for name in ("curves.csv", "specimen_results.csv", "temperature_models.csv", "uncertainty_budget.csv", "quality_flags.csv", "source_inventory.csv", "analysis_manifest.csv"):
                self.assertTrue((out/name).stat().st_size > 0, name)


if __name__ == "__main__":
    unittest.main()
