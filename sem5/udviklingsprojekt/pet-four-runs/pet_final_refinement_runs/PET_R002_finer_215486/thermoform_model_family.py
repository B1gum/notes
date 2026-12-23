# =============================================================================================
#  THERMOFORMING OF A PVC FOAM SHEET ON A MOULD FROM THE DIE FAMILY  -  Abaqus model generator
# =============================================================================================
#  KurvedWind project (Aarhus University / Kurvatur A/S).
#  The mould and the sheet of a case:
#    * MOULD: a shape from the die family (die_family.json), learned from real panels:
#          z(x, y) = sum_m s_m * phi_m(u, v),    u = 2x/Lx, v = 2y/Ly  in [-1, 1]
#      phi_m = shape modes (bending along the length, saddle, S-curves, twist, ...), s_m their
#      amplitudes in metres. Beyond the part the shape is continued with its slope.
#    * SHEET: a rectangular blank of the part size plus a margin (trimmed off afterwards),
#      (Lx + 2 margin) x (Ly + 2 margin), meshed with element size 1.5 m / n_sheet (5 cm for the production mesh).
#  One case = one row of family_database.csv (header: Lx, Ly, margin, s1, ..., sk).
#
#  WHAT IT DOES
#  This Abaqus/CAE script BUILDS two Abaqus input files (it does not run them):
#    FORM_<tag>.inp   Stage 1, Abaqus/Explicit: the hot sheet is pressed onto the cold mould (2 s)
#    COOL_<tag>.inp   Stage 2, Abaqus/Standard: SEAT, HOLD (cooling on the mould), RELEASE,
#                     DEMOULD, FREECOOL, SETTLE -> free part; springback = final shape vs end of
#                     HOLD, best-fit aligned (tools/springback.py, --part Lx Ly for the part only)
#
#  UNITS:  N - m - Pa - kg - s - degC
#
#  HOW TO RUN IN Abaqus/CAE (graphical interface)
#    File > Set Work Directory: a folder inside the package (e.g. KW_FE\runs); set the case in
#    section 1f; File > Run Script: this file. The two models appear in the model tree and the two
#    .inp files are written to the work directory. Job Manager: submit FORM_<tag>, when it has
#    completed submit COOL_<tag>.
#
#  HOW TO RUN FROM THE COMMAND LINE  (normally through tools/run_case.ps1 -Model family)
#    1. Put this script, die_family.json, family_database.csv and the two material csv files in a
#       run folder (on a local disk, not in a synchronised folder: Abaqus writes many large scratch files).
#    2. Build the input files:
#         abaqus cae noGUI=thermoform_model_family.py -- full free 17
#              full  = mesh (quick | full = production | fine)
#              free  = sheet edges (free | clamped - clamped is NOT verified)
#              17    = row 17 of family_database.csv (rows counted after the header)
#    3. Run stage 1, then stage 2:
#         abaqus job=FORM_full_free_fam017 double=both interactive    (Explicit in double precision)
#         abaqus job=COOL_full_free_fam017 oldjob=FORM_full_free_fam017 interactive
#    4. Post-process with tools/diag.py and tools/springback.py --part <Lx> <Ly>.
#
#  Numeric options are written key=value (e.g. hold=120); 'savecae' also saves <tag>.cae.
# =============================================================================================

import sys
import os
import csv
import json
from abaqus import *
from abaqusConstants import *
import part, material, section, assembly, step, interaction, load, mesh, job   # register CAE methods
import numpy as np

# =============================================================================================
#  1. USER SETTINGS - the things you are expected to change
# =============================================================================================

# ---- 1a. process ------------------------------------------------------------------------------
T_SHEET0 = 150.0      # sheet temperature when forming starts [C]            (option tsheet=...)
T_DIE = 23.0          # mould temperature, kept constant [C]
T_AIR = 23.0          # air (room) temperature [C]
H_AIR = 10.0          # heat-transfer coefficient sheet top face -> still air [W/m2K] (htop=...)
PVAL = 5e4            # forming (vacuum) pressure [Pa]
T_HOLD = 300.0        # time on the mould with pressure on, SEAT+HOLD [s]       (option hold=...)
T_FREE = 2400.0       # free cooling in air after demoulding [s] (long enough to reach T_AIR)
T_FORM = 60.0         # forming time (pressure ramp 0 -> PVAL over 80 % of it) [s]  (tform=...)
FRICTION = 0.2        # Coulomb friction coefficient sheet / mould

# ---- 1b. sheet --------------------------------------------------------------------------------
T_BLANKET = 20e-3     # foam thickness [m]
RHO, K_TH, CP = 80.0, 0.032, 2450.0      # density [kg/m3], conductivity [W/mK], specific heat [J/kgK]
CTE = 80e-6           # thermal expansion coefficient [1/K] (Gurit Kerdyn Green 80 datasheet)
# Mechanical tables (estimated from the H80 datasheet until the tension tests are processed with
# material/prepare_material.py - then replace these two files, nothing else):
ELASTIC_CSV = 'PET80_elasticFoamEST.csv'       # rows: E [Pa], nu, T [C]          (stiffness)
PLASTIC_CSV = 'PET80_plasticFoamEST.csv'       # rows: stress [Pa], plastic strain, T [C]  (yield/hardening)

# ---- 1c. mould (die family) and blank -----------------------------------------------------------
FAMILY_JSON = 'die_family.json'          # the shape modes
FAMILY_CSV = 'family_database.csv'       # the cases: Lx, Ly, margin, s1..sk (with header)
MOULD_EXTRA = 0.25    # mould beyond the blank on each side [m]
DIE_GAP = 0.01        # highest mould point under the sheet is this far below the flat sheet [m]

# ---- 1d. mesh / cost --------------------------------------------------------------------------------
#   element size = 1.5 m / n_sheet (the size verified on the square 1.5 m sheet); the blank gets an
#   even number of elements per edge.   n_tpts: integration points through the thickness
#   die_seed : element size on the (rigid) mould
REF_WIDTH = 1.5
RES_TABLE = {
    'quick': dict(n_sheet=16, die_seed=0.05, n_tpts=5),   # tests only
    'full':  dict(n_sheet=30, die_seed=0.05, n_tpts=9),   # PRODUCTION (5 cm elements)
    'fine':  dict(n_sheet=84, die_seed=0.03, n_tpts=9),   # convergence checks
}

# ---- 1e. edges ------------------------------------------------------------------------------------
#   free    : the sheet lies loose on the mould (Kurvatur process, VERIFIED)
#   clamped : sheet edges fixed during forming and hold (NOT verified)

# ---- 1f. the case built by Abaqus/CAE  File > Run Script -------------------------------------------
#   Used only when no row number is given on the command line (run_case.ps1 and build_inputs.ps1
#   always give one). Edit these three lines, save, and run the script again.
CASE_ROW = 2          # row of family_database.csv (counted after the header line)
CASE_MESH = 'quick'   # 'quick' (tests) | 'full' (production) | 'fine' (checks)
CASE_EDGES = 'free'   # 'free' | 'clamped'
#   Your own mould instead of a table row: polynomial coefficients of z(x, y) [m], x and y in metres
#   from the centre of the part, terms of degree 2 to 4 ('x2' = x^2, 'xy' = x*y, 'x2y2' = x^2 y^2, ...).
#   Example: z = 0.2 x^2 - 0.1 y^2 + 0.05 x y   ->   {'x2': 0.2, 'y2': -0.1, 'xy': 0.05}
#   CASE_SHAPE = None uses CASE_ROW. With a shape, CASE_SIZE gives the part size and the margin.
CASE_SHAPE = None     # e.g. {'x2': 0.2, 'y2': -0.1}
CASE_SIZE = (1.5, 1.0, 0.1)   # part length Lx, width Ly, margin around the part [m]
CASE_NAME = 'own'     # used in the file names instead of famNNN

# =============================================================================================
#  2. NUMERICAL SETTINGS - verified values; change only if you know why (see the user guide)
# =============================================================================================
MASS_DAMPING = 20.0   # Rayleigh mass damping in FORM [1/s]; small effect with real mass (damp=...)
CONTACT_K_EXP = 1e8   # Explicit contact stiffness [Pa/m]: ~0.5 mm penetration at PVAL
CONTACT_K_STD = 1e9   # Standard contact penalty [Pa/m]: the default (10x element stiffness) let the
                      # soft hot foam sink ~11 mm into the mould -> fake springback
STAB_HOLD = 2e-4      # numerical damping (dissipated-energy fraction) in SEAT and HOLD
STAB_FREE = 2e-2      # numerical damping in RELEASE, DEMOULD, FREECOOL (lift-off / snap-through);
                      # removed again in SETTLE - verified: no effect on the result   (stab=...)
YIELD_FLOOR_COOL = 0.05e6   # stage 2 only: initial yield stress never below this [Pa]. The hot foam
                      # (10-50 kPa at 100-125 C) has almost no stiffness, and on a narrow blank
                      # (width < ~0.8 m) Standard finds no equilibrium in the first increment of
                      # SEAT. 50 kPa is the yield at 100 C; changes the springback by ~4 %
SPRING_Z = 0.0        # weak vertical springs to ground [N/m] at the 3 support points: none (section 8)
MS_DT = {'quick': 2e-4, 'full': 5e-5, 'fine': 5e-5}   # mass-scaling target dt (only with 'massscale')

# =============================================================================================
#  3. COMMAND-LINE OPTIONS  (you normally do not edit this section)
# =============================================================================================
#  keywords : quick|full|fine   free|clamped   <row number>   savecae
#  numeric  : hold=  tsheet=  htop=  tform=
#  research options (not for production data):
#     massscale  Explicit forming with mass scaling      implicit  forming in Abaqus/Standard
#     tdE        temperature-dependent elastic modulus (produces a fake springback)
#     damp=  stab=  stabf=  yhot=
argv = sys.argv
MODE = next((k for k in ('fine', 'full') if k in argv), 'quick')
EDGES = 'clamped' if 'clamped' in argv else 'free'
SAVE_CAE = 'savecae' in argv
MASSSCALE = 'massscale' in argv
IMPLICIT = 'implicit' in argv
E_TDEP = 'tdE' in argv
NUMERIC = ('hold', 'tsheet', 'htop', 'tform', 'damp', 'stab', 'stabf', 'yhot')
OPTS, _used = {}, set()
for i, arg in enumerate(argv):
    arg = arg.lstrip('-')             # the abaqus launcher turns 'hold=120' into '-hold', '120'
    for key in NUMERIC:
        if arg == key or arg.startswith(key + '='):
            val = arg.split('=', 1)[1] if '=' in arg and arg.split('=', 1)[1] else argv[i + 1]
            OPTS[key] = float(val)
            _used.add(i + 1)
ids = [arg for i, arg in enumerate(argv[1:], 1) if arg.isdigit() and i not in _used]
OWN_SHAPE = None
if ids:
    ID = int(ids[-1])                 # row of family_database.csv (1-based, after the header)
else:                                 # File > Run Script in Abaqus/CAE: the case of section 1f
    ID, MODE, EDGES, OWN_SHAPE = CASE_ROW, CASE_MESH, CASE_EDGES, CASE_SHAPE

# input tables: in the work directory (run_case.ps1 copies them there) or in the folders of the
# package (work directory = the package folder or a folder inside it, e.g. KW_FE\runs)
def _find(name):
    folders = ['.', 'die_family'] + [
        os.path.join('material', m)
        for m in ('PET80', 'SANM80', 'PVC200', 'foam_estimate')
    ]
    for base in ('.', '..'):
        for folder in folders:
            path = os.path.join(base, folder, name)
            if os.path.isfile(path):
                return path
    raise IOError('%s not found from %s' % (name, os.getcwd()))
FAMILY_JSON, FAMILY_CSV = _find(FAMILY_JSON), _find(FAMILY_CSV)
ELASTIC_CSV, PLASTIC_CSV = _find(ELASTIC_CSV), _find(PLASTIC_CSV)

RES = RES_TABLE[MODE]
T_SHEET0 = OPTS.get('tsheet', T_SHEET0)
H_AIR = OPTS.get('htop', H_AIR)
T_HOLD = OPTS.get('hold', T_HOLD)
T_FORM = OPTS.get('tform', T_FORM)
T_RAMP = 0.8 * T_FORM
MASS_DAMPING = OPTS.get('damp', MASS_DAMPING)
STAB_FREE = OPTS.get('stab', STAB_FREE)

# ---- the case: part size, margin and mode amplitudes from the family table ----
fam = json.load(open(FAMILY_JSON))
EXPS = [tuple(e) for e in fam['exponents']]   # monomials u^i v^j of the modes: all of degree 2-4
PCOEF = np.zeros(len(EXPS))           # polynomial coefficients of the shape in (u, v)
if OWN_SHAPE:                         # own polynomial in x, y [m] -> coefficients in (u, v)
    import re
    PART_LX, PART_LY, MARGIN = CASE_SIZE
    for term, a in OWN_SHAPE.items():
        mt = re.match(r'^(?:x(\d*))?(?:y(\d*))?$', term.replace(' ', '').replace('^', ''))
        if not mt or not term.strip():
            raise ValueError("CASE_SHAPE term '%s': write it like 'x2', 'xy', 'x2y2'" % term)
        i = (int(mt.group(1) or 1) if 'x' in term else 0)
        j = (int(mt.group(2) or 1) if 'y' in term else 0)
        if (i, j) not in EXPS:
            raise ValueError("CASE_SHAPE term '%s' (degree %d): only terms of degree 2 to 4 are possible"
                             " (constant and linear terms only move or tilt the mould)" % (term, i + j))
        PCOEF[EXPS.index((i, j))] += a * (PART_LX / 2) ** i * (PART_LY / 2) ** j   # x = u Lx/2, y = v Ly/2
    S_AMP = []
else:
    with open(FAMILY_CSV) as fh:
        rows = [r for r in csv.reader(fh) if r]
    head, vals = [h.strip() for h in rows[0]], [float(v) for v in rows[ID]]   # row ID after the header
    row = dict(zip(head, vals))
    PART_LX, PART_LY, MARGIN = row['Lx'], row['Ly'], row['margin']
    S_AMP = [row['s%d' % (m + 1)] for m in range(len(fam['modes'])) if 's%d' % (m + 1) in row]
    for s_m, mode in zip(S_AMP, fam['modes']):
        PCOEF += s_m * np.array(mode)
HX, HY = PART_LX / 2 + MARGIN, PART_LY / 2 + MARGIN       # blank half sizes [m]

# file tag: mesh_edges_famNNN + one suffix per non-default option ('.' -> 'p' in numbers)
def _num(k):
    return '_%s%s' % (k, ('%g' % OPTS[k]).replace('.', 'p'))
TAG = '%s_%s_%s' % (MODE, EDGES, CASE_NAME if OWN_SHAPE else 'fam%03d' % ID) \
    + ''.join(_num(k) for k in ('tsheet', 'tform', 'damp', 'yhot') if k in OPTS) \
    + ('_ms' if MASSSCALE else '') + ('_impl' if IMPLICIT else '') + ('_tdE' if E_TDEP else '')
FORM = 'FORM_' + TAG
COOL = 'COOL_' + TAG + ''.join(_num(k) for k in ('hold', 'htop', 'stab', 'stabf') if k in OPTS)
print('%s: part %.2f x %.2f m, margin %.3f m   mesh %s   edges %s   ->  %s.inp, %s.inp'
      % ('own shape %s' % OWN_SHAPE if OWN_SHAPE else 'family row %d (%d modes)' % (ID, len(S_AMP)),
         PART_LX, PART_LY, MARGIN, MODE, EDGES, FORM, COOL))

session.journalOptions.setValues(replayGeometry=COORDINATE, recoverGeometry=COORDINATE)

def _poly(u, v):
    """shape polynomial and its gradient in (u, v)"""
    z = gu = gv = 0.0
    for (i, j), cf in zip(EXPS, PCOEF):
        z += cf * u**i * v**j
        if i:
            gu += cf * i * u**(i - 1) * v**j
        if j:
            gv += cf * j * u**i * v**(j - 1)
    return z, gu, gv

def f(x, y):
    """Mould shape (before the vertical shift): the part shape on the part, continued with its
    slope (C1) outside it, so the quartic does not blow up over the margin and the mould border."""
    u, v = 2 * x / PART_LX, 2 * y / PART_LY
    uc, vc = max(-1.0, min(1.0, u)), max(-1.0, min(1.0, v))
    z, gu, gv = _poly(uc, vc)
    return z + gu * (u - uc) + gv * (v - vc)

# =============================================================================================
#  4. STAGE 1 MODEL - PARTS
# =============================================================================================
for _j in (FORM, COOL):               # run twice in one CAE session: replace the old models and jobs
    if _j in mdb.jobs:
        del mdb.jobs[_j]
    if _j in mdb.models:
        del mdb.models[_j]
m = mdb.Model(name=FORM)

# ---- 4a. mould ("Die"): a smooth spline surface through the family shape, used as a rigid body ----
p = m.Part(name='Die', dimensionality=THREE_D, type=DEFORMABLE_BODY)
p.ReferencePoint(point=(0.0, 0.0, 0.0))        # the rigid body is controlled through this point
def _grid(h):                                  # points every <= 0.1 m, odd number, at least 17
    nn = int(np.ceil(2 * h / 0.1)) + 1
    return np.linspace(-h, h, max(17, nn + (nn + 1) % 2))
xs, ys = _grid(HX + MOULD_EXTRA), _grid(HY + MOULD_EXTRA)
gx, gy = np.linspace(-HX, HX, 61), np.linspace(-HY, HY, 61)
z0 = max(f(x, y) for x in gx for y in gy) + DIE_GAP    # shift: mould just below the flat sheet
_zp = [f(x, y) for x in np.linspace(-PART_LX / 2, PART_LX / 2, 41) for y in np.linspace(-PART_LY / 2, PART_LY / 2, 41)]
print('mould depth over the part %.0f mm (real panels: median %.0f mm, 95 %% below %.0f mm)'
      % (1e3 * (max(_zp) - min(_zp)), 1e3 * fam['depth_p50'], 1e3 * fam['depth_p95']))
def die_z(x, y):
    return f(x, y) - z0
for x in xs:                                    # datum points on a grid ...
    for y in ys:
        p.DatumPointByCoordinate(coords=(x, y, die_z(x, y)))
d1, e1 = p.datums, p.edges
nx, ny = len(xs), len(ys)
for ix in range(nx):                            # ... splines along y (one per x) and along x ...
    p.WireSpline(points=tuple(d1[ix * ny + 2 + j] for j in range(ny)), meshable=ON, smoothClosedSpline=ON)
for iy in range(ny):                            # (datum keys start at 2: key 1 = reference point)
    p.WireSpline(points=tuple(d1[i * ny + 2 + iy] for i in range(nx)), meshable=ON, smoothClosedSpline=ON)
p.ShellLoft(                                    # ... and a lofted shell surface through the splines
    loftsections=tuple(tuple(filter(lambda d: d.featureName == 'Wire-' + str(i), e1)) for i in range(1, nx + 1)),
    paths=tuple(tuple(filter(lambda d: d.featureName == 'Wire-' + str(i), e1)) for i in range(nx + 1, nx + ny + 1)),
    globalSmoothing=ON)
dieRegion = p.Set(faces=p.faces, name='DieFaces')
# material/section are only needed to mesh it; the die is made rigid in section 5
m.Material(name='Die-Material')
m.materials['Die-Material'].Density(table=((7800.0,),))
m.materials['Die-Material'].Elastic(table=((2.1e11, 0.3),))
m.materials['Die-Material'].Conductivity(table=((50.0,),))
m.materials['Die-Material'].SpecificHeat(table=((460.0,),))
m.HomogeneousShellSection(name='DieSection', preIntegrate=OFF, material='Die-Material',
                          thicknessType=UNIFORM, thickness=1e-3)
p.SectionAssignment(region=dieRegion, sectionName='DieSection')
p.setElementType(regions=dieRegion, elemTypes=(mesh.ElemType(elemCode=S4RT, elemLibrary=STANDARD),))
p.seedPart(size=RES['die_seed'], deviationFactor=0.1)
p.generateMesh()
# The normal of the lofted surface can point up or down depending on the shape. Make it always
# point DOWN (the sheet then touches the negative side, SNEG), the verified configuration: with
# the normals up the Explicit contact carried pressure but NO heat (bottom face stayed at 123 C)
# and the cooling job diverged at its first increment.
def _die_normals_up():
    """majority vote of the element normals (a sample of 50: the lofted face has one orientation)"""
    votes = 0
    els = p.elements
    for el in [els[k] for k in range(0, len(els), max(1, len(els) // 50))]:
        xyz = [np.array(nd.coordinates) for nd in el.getNodes()]
        votes += 1 if np.cross(xyz[1] - xyz[0], xyz[2] - xyz[0])[2] > 0 else -1
    return votes > 0
if _die_normals_up():
    p.deleteMesh()
    import regionToolset
    p.flipNormal(regions=regionToolset.Region(side1Faces=p.faces))
    p.generateMesh()
    if _die_normals_up():
        raise RuntimeError('could not orient the mould normals downwards')

# ---- 4b. foam sheet ("Blanket"): flat rectangular shell at z = 0, structured quad mesh -----------
s = m.Part(name='Blanket', dimensionality=THREE_D, type=DEFORMABLE_BODY)
sk = m.ConstrainedSketch(name='BlanketSketch', sheetSize=2.0)
sk.rectangle(point1=(-HX, -HY), point2=(HX, HY))
s.BaseShell(sketch=sk)
sheetRegion = s.Set(faces=s.faces, name='Sheet')
s.Set(edges=s.edges, name='Edges')

# ---- 4c. foam material --------------------------------------------------------------------------
foam = m.Material(name='Foam')
foam.Density(table=((RHO,),))
foam.Conductivity(table=((K_TH,),))
foam.SpecificHeat(table=((CP,),))
foam.Damping(alpha=MASS_DAMPING)                # acts only in the Explicit (dynamic) stage
with open(ELASTIC_CSV) as fh:
    etab = [tuple(map(float, r)) for r in csv.reader(fh) if r]
if E_TDEP:
    foam.Elastic(table=tuple(etab), temperatureDependency=ON)
else:
    # CONSTANT stiffness = the room-temperature row.  All softening with temperature is in the
    # yield stress.  A temperature-dependent E (Abaqus total formulation) turns the elastic
    # strain held since forming into stress when E rises on cooling -> fake springback.
    foam.Elastic(table=(min(etab, key=lambda r: r[2])[:2],))
with open(PLASTIC_CSV) as fh:
    ptab = [tuple(map(float, r)) for r in csv.reader(fh) if r]
if 'yhot' in OPTS:     # research: raise the initial yield at every temperature to >= yhot [MPa]
    y0 = dict((r[2], r[0]) for r in ptab if r[1] == 0.0)
    ptab = [(sg * max(1.0, OPTS['yhot'] * 1e6 / y0[T]), ep, T) for sg, ep, T in ptab]
foam.Plastic(table=tuple(ptab), temperatureDependency=ON)   # yield stress vs plastic strain and T
foam.Expansion(table=((CTE,),), zero=T_SHEET0)  # thermal strain = 0 at the forming temperature

# ---- 4d. shell section and mesh -------------------------------------------------------------------
# S4RT: 4-node shell with temperature dofs through the thickness (n_tpts section points),
# enhanced hourglass control (must be the same in both stages for the import)
m.HomogeneousShellSection(name='BlanketSection', preIntegrate=OFF, material='Foam',
                          thicknessType=UNIFORM, thickness=T_BLANKET, numIntPts=RES['n_tpts'])
s.SectionAssignment(region=sheetRegion, sectionName='BlanketSection')
s.setMeshControls(regions=s.faces, elemShape=QUAD)
s.setElementType(regions=sheetRegion, elemTypes=(mesh.ElemType(
    elemCode=S4RT, elemLibrary=STANDARD, hourglassControl=ENHANCED),))
# element size of the square 1.5 m sheet with n_sheet elements per edge; a rectangular blank gets
# the same element size, with an even number of elements per edge (node at the centre)
H_EL = REF_WIDTH / RES['n_sheet']
NEL_X, NEL_Y = 2 * max(1, int(round(HX / H_EL))), 2 * max(1, int(round(HY / H_EL)))
s.seedEdgeByNumber(edges=s.edges.findAt(((0.0, -HY, 0.0),), ((0.0, HY, 0.0),)), number=NEL_X)
s.seedEdgeByNumber(edges=s.edges.findAt(((-HX, 0.0, 0.0),), ((HX, 0.0, 0.0),)), number=NEL_Y)
s.generateMesh()
# support nodes of the free part (section 8): the centre and one node on each axis at 0.5 m
# (closer to the centre on a small blank)
centre = s.nodes.getClosest(coordinates=((0.0, 0.0, 0.0),))[0]
s.Set(nodes=s.nodes.sequenceFromLabels((centre.label,)), name='Centre')
AXIS_NODES = dict((nm, s.nodes.getClosest(coordinates=(xy,))[0].label)
                  for nm, xy in (('AxisX', (min(0.5, 0.6 * HX), 0.0, 0.0)),
                                 ('AxisY', (0.0, min(0.5, 0.6 * HY), 0.0))))

# =============================================================================================
#  5. STAGE 1 MODEL - ASSEMBLY, CONTACT, BOUNDARY CONDITIONS
# =============================================================================================
A = m.rootAssembly
A.Instance(name='DieInstance', part=p, dependent=ON)
A.Instance(name='BlanketInstance', part=s, dependent=ON)
sheetI = A.instances['BlanketInstance']
A.Surface(side1Faces=sheetI.faces, name='Sheet-Up')       # top face (+z): pressure, air cooling
A.Surface(side2Faces=sheetI.faces, name='Sheet-Down')     # bottom face: touches the mould
# Mould contact surface = the face of the die shell that points UP = the negative side (SNEG),
# since the die normals were oriented downwards in 4a.  (The one-sided Standard contact needs the
# right side: otherwise "facets facing the wrong direction" and no contact at all.)
die_elems = A.instances['DieInstance'].elements
A.Surface(side2Elements=die_elems, name='Die-Surface')
rp = A.instances['DieInstance'].referencePoints
A.Set(referencePoints=(rp[1],), name='RP-Die')
m.RigidBody(name='DieRigid', refPointRegion=A.sets['RP-Die'],
            bodyRegion=A.Set(faces=A.instances['DieInstance'].faces, name='Faces-Die'), isothermal=ON)

# contact property (used by both stages): normal stiffness, friction, heat transfer vs gap
cprop = m.ContactProperty('IntProp-1')
cprop.NormalBehavior(pressureOverclosure=LINEAR, contactStiffness=CONTACT_K_EXP)
cprop.TangentialBehavior(formulation=PENALTY, table=((FRICTION,),), maximumElasticSlip=FRACTION,
                         fraction=0.005)
cprop.ThermalConductance(clearanceDepTable=(       # [W/m2K] vs gap [m]: 10000 in contact, 0 at 50 um
    (10000, 0), (5000, 5e-6), (2500, 1e-5), (1660, 1.5e-5), (1250, 2e-5), (1000, 2.5e-5), (0, 5e-5)))
# Explicit general contact between mould and sheet bottom
m.ContactExp(name='Int-1', createStepName='Initial')
m.interactions['Int-1'].includedPairs.setValuesInStep(
    stepName='Initial', useAllstar=OFF, addPairs=((A.surfaces['Die-Surface'], A.surfaces['Sheet-Down']),))
m.interactions['Int-1'].contactPropertyAssignments.appendInStep(
    stepName='Initial', assignments=((GLOBAL, SELF, 'IntProp-1'),))
m.interactions['Int-1'].mainSecondaryAssignments.appendInStep(
    stepName='Initial', assignments=((A.surfaces['Die-Surface'], A.surfaces['Sheet-Down'], MAIN),))
# CONTACT CONVENTION: contact acts on the shell MID-SURFACES (thickness ignored) in both stages,
# i.e. the sheet mid-surface follows the mould.  Physically this equals forming on a mould offset
# by t/2 = 10 mm - account for it when comparing with a real mould (tools/extract notes).
m.interactions['Int-1'].surfaceThicknessAssignments.appendInStep(
    stepName='Initial', assignments=((A.surfaces['Sheet-Down'], ORIGINAL, 1e-3),     # 0 not allowed
                                     (A.surfaces['Die-Surface'], ORIGINAL, 1e-3)))

# boundary conditions and initial temperatures (Initial step: also inherited by stage 2)
m.EncastreBC(name='Die-Fixed', createStepName='Initial', region=A.sets['RP-Die'])
if EDGES == 'clamped':
    m.EncastreBC(name='Clamp', createStepName='Initial', region=sheetI.sets['Edges'])
m.Temperature(name='T-Sheet0', createStepName='Initial', region=sheetI.sets['Sheet'],
              magnitudes=(T_SHEET0,))
dieAll = A.Set(referencePoints=(rp[1],), faces=A.instances['DieInstance'].faces, name='Die-All')
m.Temperature(name='T-Die0', createStepName='Initial', region=dieAll, magnitudes=(T_DIE,))

# =============================================================================================
#  6. STAGE 1 - FORMING STEP AND JOB  (Abaqus/Explicit)
# =============================================================================================
# Real mass by default: with mass scaling the formed state depended on the mesh and the forming
# time; with real mass forming energies agree on all meshes (see report).
m.TempDisplacementDynamicsStep(name='FORM', previous='Initial', timePeriod=T_FORM, improvedDtMethod=ON)
if MASSSCALE:
    m.steps['FORM'].setValues(massScaling=((SEMI_AUTOMATIC, MODEL, THROUGHOUT_STEP, 0.0, MS_DT[MODE],
                                            BELOW_MIN, 100, 0, 0.0, 0.0, 0, None),))
m.steps['FORM'].Restart(numberIntervals=1, overlay=ON, timeMarks=OFF)  # needed for the import
m.SmoothStepAmplitude(name='Ramp', timeSpan=STEP, data=((0.0, 0.0), (T_RAMP, 1.0)))
m.TemperatureBC(name='Die-Temp', createStepName='FORM', region=A.sets['RP-Die'], magnitude=T_DIE)
m.Pressure(name='Forming-Pressure', createStepName='FORM', region=A.surfaces['Sheet-Up'],
           magnitude=PVAL, amplitude='Ramp')
m.fieldOutputRequests['F-Output-1'].setValues(numIntervals=10, variables=(
    'S', 'LE', 'PE', 'PEEQ', 'U', 'V', 'COORD', 'NT', 'HFL', 'CSTRESS', 'RF'))
mdb.Job(name=FORM, model=FORM, explicitPrecision=DOUBLE_PLUS_PACK,
        nodalOutputPrecision=FULL).writeInput(consistencyChecking=OFF)

# =============================================================================================
#  7. STAGE 2 MODEL - IMPORT, CONTACT, STEPS  (Abaqus/Standard)
# =============================================================================================
mc = mdb.Model(name=COOL, objectToCopy=m)       # same parts, materials, sets ...
del mc.steps['FORM']                            # ... without the Explicit step
del mc.interactions['Int-1']                    # Explicit general contact -> Standard pair below
if YIELD_FLOOR_COOL:                            # hot-yield floor in stage 2 (see section 2)
    _y0 = dict((r[2], r[0]) for r in ptab if r[1] == 0.0)
    mc.materials['Foam'].plastic.setValues(
        table=tuple((sg * max(1.0, YIELD_FLOOR_COOL / _y0[T]), ep, T) for sg, ep, T in ptab),
        temperatureDependency=ON)
A = mc.rootAssembly
sheetI = A.instances['BlanketInstance']
if not IMPLICIT:                                # formed sheet (shape, stresses, T) from stage 1
    del mc.predefinedFields['T-Sheet0']
    mc.InitialState(name='From-FORM', createStepName='Initial', instances=(sheetI,), fileName=FORM,
                    endStep=LAST_STEP, endIncrement=STEP_END, updateReferenceConfiguration=OFF)
# Standard contact: hard, penalty with an absolute stiffness; 'adjust' puts nodes left up to
# 2 mm off the mould by stage 1 onto it; automatic contact stabilization for the first increments
mc.interactionProperties['IntProp-1'].NormalBehavior(pressureOverclosure=HARD, allowSeparation=ON,
                                                      constraintEnforcementMethod=PENALTY,
                                                      contactStiffness=CONTACT_K_STD)
mc.StdContactControl(name='ContactStab', stabilizeChoice=AUTOMATIC)
mc.SurfaceToSurfaceContactStd(name='Die-Sheet', createStepName='Initial',
                              main=A.surfaces['Die-Surface'], secondary=A.surfaces['Sheet-Down'],
                              sliding=FINITE, thickness=OFF, interactionProperty='IntProp-1',
                              adjustMethod=TOLERANCE, adjustTolerance=2e-3)

def cstep(name, previous, period, inc0, maxinc, deltmx, stab, adaptive=None, maxnum=10000):
    """Coupled temperature-displacement step (transient heat transfer + static mechanics).
    deltmx = max temperature change per increment [C]; stab = dissipated-energy fraction of the
    automatic stabilization (None: off); adaptive = adaptive damping cap (None: constant)."""
    kw = dict(name=name, previous=previous, response=TRANSIENT, timePeriod=period, maxNumInc=maxnum,
              initialInc=inc0, minInc=1e-10, maxInc=maxinc, deltmx=deltmx, nlgeom=ON)
    if stab:
        kw.update(stabilizationMethod=DISSIPATED_ENERGY_FRACTION, stabilizationMagnitude=stab,
                  continueDampingFactors=False, adaptiveDampingRatio=adaptive)
    mc.CoupledTempDisplacementStep(**kw)

if IMPLICIT:   # research option: quasi-static forming in Standard (no temperature-change limit)
    cstep('FORM', 'Initial', T_FORM, 0.01, 0.05, 1000.0, OPTS.get('stabf', 2e-4), 0.05)
    FIRST = 'FORM'
    cstep('HOLD', 'FORM', T_HOLD, 0.01, T_HOLD / 20.0, 10.0, STAB_HOLD, 0.05)
else:
    # SEAT: no temperature-change limit, because where the bottom face was not yet cooled in
    # stage 1 the contact heat transfer switches on at once (-100 C at a node in one increment)
    cstep('SEAT', 'Initial', 1.0, 0.01, 0.1, 1000.0, STAB_HOLD, 0.05)
    FIRST = 'SEAT'
    cstep('HOLD', 'SEAT', T_HOLD - 1.0, 0.01, T_HOLD / 20.0, 10.0, STAB_HOLD, 0.05)
cstep('RELEASE', 'HOLD', 1.0, 0.05, 0.1, 10.0, STAB_FREE)      # pressure 1 -> 0 (part lifts off)
cstep('DEMOULD', 'RELEASE', 1.0, 0.05, 0.1, 10.0, STAB_FREE)   # contact removed
cstep('FREECOOL', 'DEMOULD', T_FREE, 0.1, T_FREE / 20.0, 10.0, STAB_FREE)
cstep('SETTLE', 'FREECOOL', 1.0, 0.1, 1.0, 10.0, None, maxnum=1000)   # no damping: equilibrium
for sn in ('RELEASE', 'DEMOULD', 'FREECOOL', 'SETTLE'):
    # off the mould the forces in the part are tiny and Newton converges slowly: more iterations
    mc.steps[sn].control.setValues(allowPropagation=OFF, discontinuous=ON)

# =============================================================================================
#  8. STAGE 2 - LOADS, CONTACT CHANGES, SUPPORTS, OUTPUT, JOB
# =============================================================================================
mc.interactions['Die-Sheet'].setValuesInStep(stepName=FIRST, contactControls='ContactStab')
mc.interactions['Die-Sheet'].deactivate('DEMOULD')               # demoulding = contact removed
mc.TabularAmplitude(name='On', timeSpan=STEP, data=((0.0, 1.0), (1.0, 1.0)))
mc.TabularAmplitude(name='Off', timeSpan=STEP, data=((0.0, 1.0), (1.0, 0.0)))
mc.TemperatureBC(name='Die-Temp', createStepName=FIRST, region=A.sets['RP-Die'], magnitude=T_DIE)
mc.Pressure(name='Hold-Pressure', createStepName=FIRST, region=A.surfaces['Sheet-Up'],
            magnitude=PVAL, amplitude='Ramp' if IMPLICIT else 'On')
if IMPLICIT:
    mc.loads['Hold-Pressure'].setValuesInStep(stepName='HOLD', amplitude='On')
    mc.DisplacementBC(name='Centre-Plane', createStepName='FORM', region=sheetI.sets['Centre'],
                      u1=0.0, u2=0.0, ur3=0.0)
    mc.boundaryConditions['Centre-Plane'].deactivate('HOLD')
mc.loads['Hold-Pressure'].setValuesInStep(stepName='RELEASE', amplitude='Off')
mc.loads['Hold-Pressure'].deactivate('DEMOULD')
mc.FilmCondition(name='Air', createStepName=FIRST, surface=A.surfaces['Sheet-Up'],
                 definition=EMBEDDED_COEFF, filmCoeff=H_AIR, sinkTemperature=T_AIR)
mc.FilmCondition(name='Air-Bottom', createStepName='DEMOULD', surface=A.surfaces['Sheet-Down'],
                 definition=EMBEDDED_COEFF, filmCoeff=10.0, sinkTemperature=T_AIR)   # off the mould

# SUPPORTS.  The part must not float away, but no support may carry load:
#  - while the mould is there, never restrain the vertical direction (the cooled sheet shrinks
#    onto the mould and is pushed up; a vertical pin carried 300-500 N on one node and dented the
#    foam).  Only the in-plane rigid-body motion is removed (centre node u1, u2, ur3).
#  - from RELEASE: in-plane part of a 3-2-1 support (centre u1,u2 + node AxisX u2)
#  - from FREECOOL (free part, no loads): vertical part as well (u3 at centre, AxisX, AxisY,
#    frozen at the value they have at that moment) -> statically determinate, zero reactions;
#    springback is relative to these three points (tools/springback.py removes that by a
#    best-fit alignment anyway). In DEMOULD the part is restrained only by the stabilization
#    damping: it carries no net force once the mould is gone. (Do NOT pin it vertically while
#    it is still relaxing: the pins then dent the panel.)
#  - NO vertical springs (SPRING_Z = 0). Weak springs to ground are anchored to the FLAT starting
#    position, so on a part that sits 0.3 m below it they pull with 300 N and threw large blanks
#    up by metres at demoulding (rows 38 and 94, production mesh).
mc.DisplacementBC(name='Centre-Pin', createStepName='HOLD' if IMPLICIT else FIRST,
                  region=sheetI.sets['Centre'], u1=SET, u2=SET, ur3=SET, fixed=ON)
mc.boundaryConditions['Centre-Pin'].deactivate('RELEASE')
for nm, lab in AXIS_NODES.items():
    A.SetFromNodeLabels(name=nm, nodeLabels=(('BlanketInstance', (lab,)),))
for nm, region, dofs in (('Centre', sheetI.sets['Centre'], dict(u1=SET, u2=SET)),
                         ('AxisX', A.sets['AxisX'], dict(u2=SET))):
    mc.DisplacementBC(name='Support-' + nm, createStepName='RELEASE', region=region, fixed=ON, **dofs)
for nm, region in (('Centre', sheetI.sets['Centre']), ('AxisX', A.sets['AxisX']),
                   ('AxisY', A.sets['AxisY'])):
    mc.DisplacementBC(name='SupportZ-' + nm, createStepName='FREECOOL', region=region, u3=SET, fixed=ON)
    if SPRING_Z:
        A.engineeringFeatures.SpringDashpotToGround(name='SoftZ-' + nm, region=region, dof=3,
                                                    orientation=None, springBehavior=ON,
                                                    springStiffness=SPRING_Z, dashpotBehavior=OFF,
                                                    dashpotCoefficient=0.0)
if EDGES == 'clamped':
    mc.boundaryConditions['Clamp'].deactivate('RELEASE')

mc.FieldOutputRequest(name='F-Output-1', createStepName=FIRST, numIntervals=10, variables=(
    'S', 'LE', 'PE', 'PEEQ', 'U', 'COORD', 'NT', 'HFL', 'CSTRESS', 'CDISP', 'RF'))
mc.HistoryOutputRequest(name='H-Output-1', createStepName=FIRST, variables=PRESELECT)
mdb.Job(name=COOL, model=COOL, nodalOutputPrecision=FULL).writeInput(consistencyChecking=OFF)   # the free part may drift as a rigid body

# =============================================================================================
#  9. OPTIONAL: save the CAE database to inspect the model in the GUI
# =============================================================================================
if SAVE_CAE:
    mdb.saveAs(pathName=TAG + '.cae')
    print('saved %s.cae' % TAG)
print('wrote %s.inp and %s.inp in %s' % (FORM, COOL, os.getcwd()))
try:                                  # in the graphical interface: show the stage-1 assembly
    session.viewports[session.currentViewportName].setValues(displayedObject=mdb.models[FORM].rootAssembly)
except Exception:
    pass
