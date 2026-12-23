# Foam material tables for KW_FE

These are provisional inputs for a screening run with the default constant-elastic-modulus model. The tables were generated from `foam-workflow(10).zip`, results folder `20261207-094956_8e4193178d`.

| Folder | Foam | Test setpoints (°C) | Constant apparent (E) used by KW_FE (MPa) |
|---|---|---|---|
| `PVC` | PVC200 | 25, 67.5, 110 | 17.685 |
| `SAN` | Corecell M80 | 25, 67.5, 110 | 32.003 |
| `PET` | Kerdyn 80 | 25, 87.5, 150 | 11.242 |

Each foam folder contains the exact filenames and headerless formats expected by the Abaqus model.

| File | Columns |
|---|---|
| `elasticFoamEST.csv` | Young's modulus (Pa), Poisson's ratio, temperature (°C) |
| `plasticFoamEST.csv` | Estimated true flow stress (Pa), equivalent plastic strain (fraction), temperature (°C) |

## Use in KW_FE

Unzip this archive into `KW_FE` so it contains the `fe_materials` folder. Before running a specific foam, set `RHO`, `K_TH`, `CP`, and `CTE` in section 1b of `thermoform_model_family.py` to its density, conductivity, specific heat, and thermal expansion coefficient. The distributed model's `80 kg/m³` density and its two example CSVs represent an H80 estimate. The workflow's PVC samples are PVC200. Use the actual sheet thickness for `T_BLANKET` if it differs from 20 mm.

Run the following from the `KW_FE` folder on Windows with Abaqus installed. Use a fresh run directory for each material or temperature because the launcher can reuse a previously completed FORM job with the same name.

```powershell
.\tools\run_case.ps1 -Model family -Die 2 -Mesh quick `
  -MaterialDir (Join-Path $PWD.Path 'fe_materials\PVC') `
  -RunDir (Join-Path $PWD.Path 'runs\PVC_110_quick') `
  -Options 'tsheet=110'
```

`-BuildOnly` builds the `.inp` files for inspecting `*Elastic` and `*Plastic` before running. For PVC and SAN, 110 °C is the highest tested setpoint and 123 °C is outside the calibration range. The 25 °C rows also serve as the end values at the model's 23 °C room condition. PET brackets 123 °C with 87.5 and 150 °C. These exports use the default constant elastic modulus. The optional `tdE` changes the elastic law and requires a different plastic-strain calibration. The script can also impose a minimum initial yield stress of 50 kPa in COOL.

## Regenerate from a results folder

From the folder containing `fe_materials`, pass the directory that contains `group_summary.csv`, `specimen_results.csv`, and `normalized_curves.csv`.

```bash
python3 fe_materials/export_fe_materials.py \
  foam-workflow/analysis/results/20261207-094956_8e4193178d fe_materials
```

The export uses each setpoint's approved mean modulus and the example Poisson's ratio of 0.30. The current model reads only the 25 °C modulus unless `tdE` is enabled. The `post_yield_mean_curves.csv` strain column is apparent total strain, so the exporter starts with the individual approved, force-zeroed curves. It uses each specimen's 0.2% offset proof point as the first yield point and stops at peak engineering stress. It cuts earlier if engineering stress drops by at least 8% of its peak over 1 s or one acquisition interval, whichever is longer. This clips the SAN_110_2 curve before its abrupt pre-peak load drop.

For each retained point, estimated true stress is `engineering_stress * (1 + apparent_strain)` and log strain is `log(1 + apparent_strain)`. The calculation assumes homogeneous, volume-preserving extension. The plastic strain coordinate is log strain minus `estimated_true_stress / E_25`, shifted so the proof point is zero. Only samples advancing that coordinate are retained. The export averages the curves with equal specimen weights at each common plastic strain on a 0.001 strain grid. Beyond the last supported grid point, the stress is held constant. `material_summary.csv` gives the fitted strain limits and specimen counts for each setpoint.

Use the results for screening. The tensile strain is inferred from crosshead displacement over a 50 mm reference length, and the tests do not independently establish specimen-gauge strain, current area, or unloading stiffness. The default elastic branch consequently misses the measured temperature dependence of the initial slope. The tension-only calibration also leaves compression, rate effects, and recovery during cooling unverified. For interpreting a springback result, validate against a formed panel and check the simulated `PEEQ` against the data range in `material_summary.csv`.

References for the conversion and Abaqus table behavior. [Defining plasticity](https://abaqus.uclouvain.be/English/SIMACAEGSARefMap/simagsa-c-matdefining.htm) · [Material data definition](https://docs.software.vt.edu/abaqusv2025/English/SIMACAEMATRefMap/simamat-c-materialdata.htm)
