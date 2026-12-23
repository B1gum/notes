#!/usr/bin/env python3
"""One additional PET80 die-2 sheet refinement; source preparation supports Python 3.6.
Stage: python3 pet_final_refinement.py stage ROOT JOBID
Compare: abq2025 python pet_final_refinement.py compare ROOT
Requires the existing root helpers pet_mesh2400_stab0p2.py and check_pet_mesh_results.py.
"""
import argparse, ast, csv, hashlib, importlib.util, json, re, shutil, sys
from pathlib import Path

FILES=('thermoform_model_family.py','PET80_elasticFoamEST.csv',
       'PET80_plasticFoamEST.csv','die_family.json','family_database.csv')
REFERENCE=Path('pet_mesh2400_stab0p2_runs/PET_R002_fine_215376')
PARENT='pet_final_refinement_runs'
HELPERS={
 'pet_mesh2400_stab0p2.py':('mesh2400_processing.py','86b85d5c0b73593850e8f3121912f3c6c9146f300b1f8d639c05106ed521cf7f'),
 'check_pet_mesh_results.py':('mesh_result_metrics.py','150145b3a1bd290d00f2f3a7daa97b3b3612d299e93776a2a8e2200e00bf5279')}
OLD_GRID=dict(n_sheet=50,die_seed=.03,n_tpts=9)
NEW_GRID=dict(n_sheet=84,die_seed=.03,n_tpts=9)


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def save(path,data):Path(path).write_text(json.dumps(data,indent=2,sort_keys=True)+'\n')
def module(path,name):
    s=importlib.util.spec_from_file_location(name,str(path));m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m


def root_helpers(root):
    for name,(_,expected) in HELPERS.items():
        if sha(root/name)!=expected:raise ValueError('Missing or changed existing helper: '+name)
    return module(root/'pet_mesh2400_stab0p2.py','processing')


def grid(text):
    for node in ast.parse(text).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='RES_TABLE' for t in node.targets):
            value=node.value
            if not isinstance(value,ast.Dict):break
            for key,entry in zip(value.keys,value.values):
                if ast.literal_eval(key)!='fine':continue
                if not isinstance(entry,ast.Call) or not isinstance(entry.func,ast.Name) or entry.func.id!='dict' or entry.args:
                    raise ValueError('Unexpected fine resolution definition')
                return {k.arg:ast.literal_eval(k.value) for k in entry.keywords}
    raise ValueError('Could not read the literal fine resolution definition')


def refine(text):
    if grid(text)!=OLD_GRID:raise ValueError('Reference is not the expected 30 mm fine configuration')
    pattern=r"(?m)(^\s*'fine'\s*:\s*dict\(\s*n_sheet\s*=\s*)50(?=\s*,)"
    changed,n=re.subn(pattern,r'\g<1>84',text)
    if n!=1 or grid(changed)!=NEW_GRID:raise ValueError('Fine mesh override failed')
    restored,n=re.subn(pattern.replace('50(?=','84(?='),r'\g<1>50',changed)
    if n!=1 or restored!=text:raise ValueError('Unexpected generator modification')
    return changed


def completed(path):
    return path.is_file() and 'ANALYSIS HAS COMPLETED SUCCESSFULLY' in path.read_text().upper()


def identity(cfg):
    fields=('material','die_row','edges','case','settings','numerical_controls','source_sha256','analysis_sha256')
    return hashlib.sha256(json.dumps({k:cfg[k] for k in fields},sort_keys=True).encode()).hexdigest()


def expected_mesh(case,n_sheet):
    hx=float(case['Lx'])/2.+float(case['margin']);hy=float(case['Ly'])/2.+float(case['margin'])
    h=1.5/n_sheet;nx=2*max(1,int(round(hx/h)));ny=2*max(1,int(round(hy/h)))
    return dict(elements_x=nx,elements_y=ny,elements=nx*ny,nodes=(nx+1)*(ny+1),spacing_x_m=2*hx/nx,spacing_y_m=2*hy/ny)


def part_block(text,name):
    pattern=r'(?ims)^\*Part,\s*name='+re.escape(name)+r'\s*\n(.*?)^\*End Part[^\n]*'
    found=re.findall(pattern,text)
    if len(found)!=1:raise ValueError('Expected exactly one part '+name)
    return found[0]


def check_generated_mesh(form,ref_form,cfg):
    text=form.read_text();block=part_block(text,'Blanket');counts=dict(nodes=0,elements=0);current=None
    for line in block.splitlines():
        if line.startswith('**') or not line.strip():continue
        if line.startswith('*'):
            keyword=line.split(',')[0].strip().lower()
            current='nodes' if keyword=='*node' else 'elements' if keyword=='*element' else None
            if current=='elements' and not re.search(r'(?i)type\s*=\s*S4RT(?:\s*,|\s*$)',line):
                raise ValueError('Expected S4RT sheet elements')
        elif current:counts[current]+=1
    expected=expected_mesh(cfg['case'],NEW_GRID['n_sheet'])
    if counts!={k:expected[k] for k in ('nodes','elements')}:raise ValueError('Generated sheet mesh did not match the intended refinement')
    normalize=lambda t:'\n'.join(re.sub(r'\s+','',line).upper() for line in t.splitlines() if line.strip() and not line.startswith('**'))
    if normalize(part_block(text,'Die'))!=normalize(part_block(ref_form.read_text(),'Die')):
        raise ValueError('Generated die part differs from the fine reference')
    return expected


def exported_mesh(folder,cfg):
    with (folder/'springback_nodes.csv').open() as fh:rows=list(csv.DictReader(fh))
    x={round(float(r['x0']),6) for r in rows};y={round(float(r['y0']),6) for r in rows}
    expected=expected_mesh(cfg['case'],NEW_GRID['n_sheet'])
    if (len(rows),len(x),len(y))!=(expected['nodes'],expected['elements_x']+1,expected['elements_y']+1):
        raise ValueError('Exported refined grid does not match the requested resolution')
    return expected


def reference(root,base,relative_path=REFERENCE,label='fine'):
    folder=root/relative_path;cfg=base.intact(folder)
    if (cfg['material'],cfg['mesh'],cfg['die_row'],cfg['edges'])!=('PET80',label,2,'free'):
        raise ValueError('Unexpected reference identity')
    if cfg['numerical_controls']!=base.CONTROLS:raise ValueError('Reference numerical controls changed')
    if cfg['settings']!=dict(base.PHYSICAL,T_FREE=2400.):raise ValueError('Reference physical settings changed')
    text=(folder/FILES[0]).read_text()
    if grid(text)!=OLD_GRID:raise ValueError('Reference resolution changed')
    values=base.literals(text)
    for key,expected in dict(base.PHYSICAL,T_FREE=2400.,STAB_FREE=.02).items():
        if abs(float(values[key])-expected)>max(1e-12,abs(expected)*1e-9):raise ValueError('Unexpected source setting '+key)
    if values['REF_WIDTH']!=1.5:raise ValueError('Unexpected reference mesh length scale')
    if values['ELASTIC_CSV']!=FILES[1] or values['PLASTIC_CSV']!=FILES[2]:raise ValueError('Unexpected material filenames')
    jobs=read(folder/'jobs.json');receipt=read(folder/'input_receipt.json')
    for name in ('FORM','COOL'):
        if not completed(folder/(jobs[name]+'.sta')):raise ValueError('Reference '+name+' did not complete')
        if sha(folder/(jobs[name]+'.inp'))!=receipt[name+'_sha256']:raise ValueError('Reference input changed: '+name)
    result=read(folder/'mesh_result.json')
    if not result.get('completed') or result['mesh']!=label:raise ValueError('Reference has not completed processing')
    if identity(cfg)!=result['fingerprint']:
        raise ValueError('Reference result does not match its case snapshot')
    if sha(folder/'pet_mesh2400.py')!=HELPERS['pet_mesh2400_stab0p2.py'][1]:raise ValueError('Reference processing code changed')
    return folder,cfg,text,result


def stage(root,jobid):
    root=Path(root).resolve();base=root_helpers(root)
    ref,cfg,text,_=reference(root,base)
    changed=refine(text)
    folder=root/PARENT/('PET_R002_finer_'+jobid)
    folder.mkdir(parents=True,exist_ok=False)
    for name in FILES:shutil.copyfile(str(ref/name),str(folder/name))
    (folder/FILES[0]).write_text(changed)
    for name,(local,_) in HELPERS.items():shutil.copyfile(str(root/name),str(folder/local))
    shutil.copyfile(str(Path(__file__).resolve()),str(folder/'pet_final_refinement.py'))
    new=dict(cfg)
    new.update(mesh='finer',FORM_reuse=None,source_sha256={f:sha(folder/f) for f in FILES},
               analysis_sha256=sha(folder/'pet_final_refinement.py'),
               auxiliary_sha256={local:sha(folder/local) for local,_ in HELPERS.values()},
               comparison_reference=str(ref.resolve()),reference_source_sha256=cfg['source_sha256'],
               mesh_override=dict(before=OLD_GRID,after=NEW_GRID,build_mode='fine'),
               expected_mesh=expected_mesh(cfg['case'],NEW_GRID['n_sheet']))
    save(folder/'case_selection.json',new)
    print('Reference: '+str(ref),file=sys.stderr)
    print('Only generator edit: fine n_sheet 50 -> 84; die seed 0.03 m; nine thickness points.',file=sys.stderr)
    print('New FORM and COOL solves are required for this mesh.',file=sys.stderr)
    print(str(folder))


def case_helper(folder):
    cfg=read(folder/'case_selection.json')
    if sha(folder/'pet_final_refinement.py')!=cfg['analysis_sha256']:raise ValueError('Staged analysis helper changed')
    for name,expected in cfg['auxiliary_sha256'].items():
        if sha(folder/name)!=expected:raise ValueError('Staged processing helper changed')
    base=module(folder/'mesh2400_processing.py','processing')
    base.intact(folder)
    return base,cfg


def inputs(folder):
    folder=Path(folder);base,cfg=case_helper(folder)
    if cfg['FORM_reuse'] is not None or cfg['mesh_override']['after']!=NEW_GRID:raise ValueError('Unexpected refinement case')
    forms=list(folder.glob('FORM_*.inp'));cools=list(folder.glob('COOL_*.inp'))
    if len(forms)!=1 or len(cools)!=1:raise ValueError('Expected one new FORM/COOL input pair')
    form,cool=forms[0],cools[0]
    if form.stem!='FORM_fine_free_fam002' or cool.stem!='COOL_fine_free_fam002':raise ValueError('Unexpected generated job name')
    ref=Path(cfg['comparison_reference']);ref_form=ref/(read(ref/'jobs.json')['FORM']+'.inp')
    mesh=check_generated_mesh(form,ref_form,cfg)
    original=cool.read_text();(folder/(cool.stem+'_generated_original.txt')).write_text(original)
    cool.write_text(base.patch_cool(original))
    save(folder/'jobs.json',dict(FORM=form.stem,COOL=cool.stem))
    save(folder/'input_receipt.json',dict(FORM_sha256=sha(form),COOL_sha256=sha(cool),FORM_reused=False,
         numerical_controls=base.CONTROLS,mesh_override=cfg['mesh_override'],verified_mesh=mesh))
    print(form.stem,cool.stem)


def compare(root,relative=.05,absolute=.1):
    import numpy as np
    root=Path(root).resolve();base=root_helpers(root)
    ref,reference_cfg,reference_text,ref_result=reference(root,base)
    metric=module(root/'check_pet_mesh_results.py','metrics')
    candidates=[]
    for path in (root/PARENT).glob('*/mesh_result.json'):
        result=read(path)
        if result.get('completed'):candidates.append((path.stat().st_mtime,path.parent,result))
    if not candidates:raise ValueError('No completed processed final-refinement case yet')
    _,folder,result=max(candidates,key=lambda x:x[0])
    _,cfg=case_helper(folder)
    if identity(cfg)!=result['fingerprint']:raise ValueError('Refined result does not match its case snapshot')
    exported_mesh(folder,cfg)
    if (cfg['mesh']!='finer' or cfg['numerical_controls']!=reference_cfg['numerical_controls'] or
        cfg['settings']!=reference_cfg['settings'] or cfg['case']!=reference_cfg['case']):
        raise ValueError('Different physical/numerical case')
    if (folder/FILES[0]).read_text()!=refine(reference_text):raise ValueError('Generator differs beyond the permitted sheet refinement')
    if any(sha(folder/f)!=sha(ref/f) for f in FILES[1:]):raise ValueError('Material/geometry snapshots differ')
    jobs=read(folder/'jobs.json');receipt=read(folder/'input_receipt.json')
    for name in ('FORM','COOL'):
        if not completed(folder/(jobs[name]+'.sta')):raise ValueError('Refined '+name+' did not complete')
        if sha(folder/(jobs[name]+'.inp'))!=receipt[name+'_sha256']:raise ValueError('Refined input changed: '+name)
    if cfg['reference_source_sha256']!=reference_cfg['source_sha256']:raise ValueError('Reference provenance differs')
    lx,ly=float(cfg['case']['Lx']),float(cfg['case']['Ly'])
    surfaces={label:metric.load_surface(p/'springback_nodes.csv') for label,p in [('fine',ref),('finer',folder)]}
    values={}
    print('PET80 die 2: sheet refinement only; die seed=30 mm, thickness points=9.')
    print('T_FORM=60 s; T_HOLD=300 s; T_FREE=2400 s; DEMOULD=0.01 s; STAB_FREE=0.2.')
    print('mesh,same_window_peak_mm,reference_area_rms_mm,FREECOOL_T_min,FREECOOL_T_max,target_met')
    for label,r in [('fine',ref_result),('finer',result)]:
        s=surfaces[label]
        v=metric.measure(lambda p,q:metric.evaluate(s,p,q),metric.clipped_knots(s['x'],lx),metric.clipped_knots(s['y'],ly));values[label]=v
        print('%s,%.6f,%.6f,%.6f,%.6f,%s'%(label,v['max_mm'],v['rms_mm'],r['FREECOOL_T_min'],r['FREECOOL_T_max'],r['temperature_target_met']))
        print('  Whole-history temperature %.6f..%.6f C; FORM artificial/IE p95 %s'%
              (r['T_global_min'],r['T_global_max'],r.get('FORM_ALLAE_IE_p95')))
        if r['T_global_min']<22 or r['T_global_max']>151:
            print('  THERMAL REVIEW: temperature history extends outside ambient/initial bounds by over 1 C.')
    knots_x=metric.clipped_knots(np.unique(np.r_[surfaces['fine']['x'],surfaces['finer']['x']]),lx)
    knots_y=metric.clipped_knots(np.unique(np.r_[surfaces['fine']['y'],surfaces['finer']['y']]),ly)
    diff=metric.measure(lambda p,q:metric.evaluate(surfaces['fine'],p,q)-metric.evaluate(surfaces['finer'],p,q),knots_x,knots_y)
    checks=[]
    for mode in ('scalar_change','field_difference'):
        for key in ('max_mm','rms_mm'):
            delta=abs(values['fine'][key]-values['finer'][key]) if mode=='scalar_change' else diff[key]
            tol=max(absolute,relative*values['finer'][key]);ok=delta<=tol
            checks.append(dict(mode=mode,quantity=key,difference_mm=delta,tolerance_mm=tol,within=bool(ok)))
            print('%s %s %.6f mm; tolerance %.6f mm: %s'%(mode,key,delta,tol,'WITHIN' if ok else 'OUTSIDE'))
    print('Working relative criteria passed: '+str(all(c['within'] for c in checks)))
    print('Earlier stricter dimensional field gate: max <=3 mm %s; RMS <=1 mm %s'%(diff['max_mm']<=3.,diff['rms_mm']<=1.))
    full_comparison=None
    full_path=Path('pet_mesh2400_stab0p2_runs/PET_R002_full_215375')
    if (root/full_path).is_dir():
        full_folder,full_cfg,full_text,full_result=reference(root,base,full_path,'full')
        if (full_text!=reference_text or full_cfg['settings']!=reference_cfg['settings'] or
            full_cfg['case']!=reference_cfg['case'] or full_cfg['numerical_controls']!=reference_cfg['numerical_controls'] or
            any(sha(full_folder/f)!=sha(ref/f) for f in FILES[1:])):
            raise ValueError('Full reference has different source/settings')
        sf=metric.load_surface(full_folder/'springback_nodes.csv')
        vf=metric.measure(lambda p,q:metric.evaluate(sf,p,q),metric.clipped_knots(sf['x'],lx),metric.clipped_knots(sf['y'],ly))
        xx=metric.clipped_knots(np.unique(np.r_[sf['x'],surfaces['finer']['x']]),lx)
        yy=metric.clipped_knots(np.unique(np.r_[sf['y'],surfaces['finer']['y']]),ly)
        fd=metric.measure(lambda p,q:metric.evaluate(sf,p,q)-metric.evaluate(surfaces['finer'],p,q),xx,yy)
        print('FULL -> FINER production-mesh cross-check (full also has a coarser 50 mm die):')
        full_checks=[]
        for mode in ('scalar_change','field_difference'):
            for key in ('max_mm','rms_mm'):
                delta=abs(vf[key]-values['finer'][key]) if mode=='scalar_change' else fd[key]
                tol=max(absolute,relative*values['finer'][key]);ok=delta<=tol
                full_checks.append(dict(mode=mode,quantity=key,difference_mm=delta,tolerance_mm=tol,within=bool(ok)))
                print('  %s %s %.6f mm; tolerance %.6f mm: %s'%(mode,key,delta,tol,'WITHIN' if ok else 'OUTSIDE'))
        print('Full -> finer working relative criteria passed: '+str(all(c['within'] for c in full_checks)))
        full_comparison=dict(directory=str(full_folder),same_window_metrics=vf,field_difference=fd,checks=full_checks)
    else:print('Full -> finer cross-check unavailable: reference folder is absent.')
    print('This is spatial springback evidence; review temperatures, forming histories and numerical sensitivity separately.')
    report=dict(reference=str(ref),refined=str(folder),settings=cfg['settings'],numerical_controls=cfg['numerical_controls'],
                mesh_override=cfg['mesh_override'],same_window_metrics=values,field_difference=diff,checks=checks,full_comparison=full_comparison,
                relative_tolerance=relative,absolute_floor_mm=absolute,
                both_temperature_targets_met=bool(ref_result['temperature_target_met'] and result['temperature_target_met']))
    save(root/PARENT/'final_refinement_comparison.json',report)
    print('Saved '+str(root/PARENT/'final_refinement_comparison.json'))


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command')
    q=sub.add_parser('stage');q.add_argument('root');q.add_argument('jobid')
    sub.add_parser('inputs');sub.add_parser('postprocess')
    q=sub.add_parser('compare');q.add_argument('root',nargs='?',default='.')
    q.add_argument('--relative-tolerance',type=float,default=.05);q.add_argument('--absolute-tolerance-mm',type=float,default=.1)
    a=p.parse_args()
    if a.command=='stage':stage(a.root,a.jobid)
    elif a.command=='inputs':inputs(Path('.'))
    elif a.command=='postprocess':
        base,cfg=case_helper(Path('.'));base.postprocess(Path('.'))
        actual=exported_mesh(Path('.'),cfg);print('Verified exported refined mesh: %d nodes, %d elements'%(actual['nodes'],actual['elements']))
    elif a.command=='compare':
        if a.relative_tolerance<0 or a.absolute_tolerance_mm<0:p.error('Tolerances must be nonnegative')
        compare(a.root,a.relative_tolerance,a.absolute_tolerance_mm)
    else:p.error('Choose stage, inputs, postprocess or compare')

if __name__=='__main__':main()
