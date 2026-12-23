# -*- coding: mbcs -*-
#
# Abaqus/CAE Release 2025.HF11 replay file
# Internal Version: 2026_12_04-11.53.39 RELr427 199644
# Run by au761714 on Sat Dec 12 17:21:15 2026
#

# from driverUtils import executeOnCaeGraphicsStartup
# executeOnCaeGraphicsStartup()
#: Executing "onCaeGraphicsStartup()" in the site directory ...
from abaqus import *
from abaqusConstants import *
session.Viewport(name='Viewport: 1', origin=(1.36719, 1.36719), width=201.25, 
    height=135.625)
session.viewports['Viewport: 1'].makeCurrent()
from driverUtils import executeOnCaeStartup
executeOnCaeStartup()
execfile('thermoform_model_family.py', __main__.__dict__)
#: family row 2 (5 modes): part 2.05 x 0.96 m, margin 0.100 m   mesh fine   edges free   ->  FORM_fine_free_fam002.inp, COOL_fine_free_fam002.inp
#: The model "FORM_fine_free_fam002" has been created.
#: mould depth over the part 323 mm (real panels: median 63 mm, 95 % below 347 mm)
#: The interaction property "IntProp-1" has been created.
#: The interaction "Int-1" has been created.
#: The model "COOL_fine_free_fam002" has been created.
#: Warning: Missing .odb file FORM_fine_free_fam002.odb. Some consistency checks will not be performed until the analysis job is submitted.
#: The interaction "Die-Sheet" has been created.
#: The interaction "Air" has been created.
#: The interaction "Air-Bottom" has been created.
#: wrote FORM_fine_free_fam002.inp and COOL_fine_free_fam002.inp in /home/au761714/kwfe-prime/PET_R002_form60_hold300_cte80/pet_final_refinement_runs/PET_R002_finer_215486
print('RT script done')
#: RT script done
