#!/usr/bin/env python3
"""PET80 die-2 2400 s mesh study with STAB_FREE=0.2. Preparation supports Python 3.6.
ODB processing and comparison run with abq2025 python (NumPy/odbAccess).
"""
import argparse, ast, csv, hashlib, json, math, re, shutil, sys
from pathlib import Path

FILES = ('thermoform_model_family.py', 'PET80_elasticFoamEST.csv',
         'PET80_plasticFoamEST.csv', 'die_family.json', 'family_database.csv')
PHYSICAL = dict(T_SHEET0=150., T_DIE=23., T_AIR=23., T_FORM=60., T_HOLD=300.,
                T_BLANKET=.02, RHO=80., K_TH=.032, CP=2450., CTE=80e-6,
                PVAL=50000., FRICTION=.2, H_AIR=10.)
CONTROLS = dict(T_FREE=2400., T_DEMOULD=.01, STAB_FREE=.2,
                separated_steps=['DEMOULD', 'FREECOOL', 'SETTLE'],
                sequence=['SEAT', 'HOLD', 'RELEASE', 'DEMOULD', 'FREECOOL', 'SETTLE'])
STEP = re.compile(r'(?ims)^\*Step,\s*name=(\w+)[^\n]*\n.*?^\*End\s*Step[^\n]*\n?')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path, obj): Path(path).write_text(json.dumps(obj, indent=2, sort_keys=True)+'\n')
def read(path): return json.loads(Path(path).read_text())

def normalized_model(text):
    value, n = re.subn(r'(?m)^T_FREE\s*=\s*[0-9.eE+\-]+', 'T_FREE = 2400.0', text)
    if n != 1: raise ValueError('Expected exactly one literal T_FREE setting')
    return value


def literals(text):
    result = {}
    for node in ast.parse(text).body:
        if not isinstance(node, ast.Assign): continue
        try: value = ast.literal_eval(node.value)
        except (ValueError, TypeError): continue
        for target in node.targets:
            if isinstance(target, ast.Name): result[target.id] = value
            elif isinstance(target, ast.Tuple):
                result.update(zip([x.id for x in target.elts], value))
    return result


def intact(folder):
    cfg = read(folder/'case_selection.json')
    for name in FILES:
        if not (folder/name).is_file(): raise ValueError('Missing '+name)
        if cfg['source_sha256'].get(name) != sha(folder/name):
            raise ValueError('Snapshot source changed: '+str(folder/name))
    return cfg


def compatible(folder, mesh, canonical):
    try:
        cfg = intact(folder)
        if (cfg['material'], cfg['mesh'], cfg['die_row'], cfg['edges']) != ('PET80', mesh, 2, 'free'): return None
        if normalized_model((folder/FILES[0]).read_text()) != normalized_model((canonical/FILES[0]).read_text()): return None
        if any(sha(folder/f) != sha(canonical/f) for f in FILES[1:]): return None
        job = read(folder/'jobs.json')['FORM']
        if 'COMPLETED SUCCESSFULLY' not in (folder/(job+'.sta')).read_text().upper(): return None
        if not (folder/(job+'.odb')).is_file() or not (folder/(job+'.inp')).is_file(): return None
        return dict(folder=str(folder.resolve()), job=job)
    except (OSError, KeyError, ValueError, TypeError): return None


def stage(root, mesh, job_id):
    root = Path(root).resolve()
    canonical = root/'pet_mesh_runs/PET_R002_quick_214540'
    old_cfg = intact(canonical)
    if (old_cfg['material'], old_cfg['die_row'], old_cfg['edges']) != ('PET80',2,'free'):
        raise ValueError('Canonical snapshot is not the expected PET80 die-2 case')
    model = normalized_model((canonical/FILES[0]).read_text())
    settings = literals(model)
    for key, expected in PHYSICAL.items():
        if abs(float(settings[key])-expected) > max(1e-12,abs(expected)*1e-9):
            raise ValueError('Unexpected physical setting '+key)
    if settings.get('ELASTIC_CSV') != FILES[1] or settings.get('PLASTIC_CSV') != FILES[2]:
        raise ValueError('Expected PET80 material files')
    if settings.get('STAB_FREE') != .02: raise ValueError('Expected STAB_FREE = 0.02')
    candidates=[]
    for parent in (root/'pet_mesh_runs',root/'pet_mesh2400_runs',root/'pet_mesh2400_stab0p2_runs'):
        if parent.is_dir():
            candidates.extend(p for p in parent.iterdir() if p.is_dir())
    candidates.sort(key=lambda p:p.stat().st_mtime,reverse=True)
    reuse = next((r for r in (compatible(p,mesh,canonical) for p in candidates) if r),None)
    # All three meshes now have completed FORM. Require reuse for this cooling-only trial.
    if reuse is None:
        raise ValueError('No matching completed FORM for '+mesh+'. No simulation started.')
    target = root/'pet_mesh2400_stab0p2_runs'/('PET_R002_%s_%s'%(mesh,job_id))
    target.mkdir(parents=True,exist_ok=False)
    for name in FILES: shutil.copyfile(str(canonical/name),str(target/name))
    (target/FILES[0]).write_text(model)
    shutil.copyfile(str(Path(__file__).resolve()),str(target/'pet_mesh2400.py'))
    cfg=dict(material='PET80',die_row=2,edges='free',mesh=mesh,case=old_cfg['case'],
             settings=dict(PHYSICAL,T_FREE=2400.), numerical_controls=CONTROLS,
             source_sha256={f:sha(target/f) for f in FILES},
             analysis_sha256=sha(target/'pet_mesh2400.py'),FORM_reuse=reuse)
    save(target/'case_selection.json',cfg)
    print('FORM: '+('reuse '+reuse['folder'] if reuse else 'new solve'),file=sys.stderr)
    print(str(target))


def input_signature(path):
    # Comments and formatting are irrelevant; all keyword/data tokens must match.
    rows=[re.sub(r'\s+','',x).upper() for x in Path(path).read_text().splitlines()
          if x.strip() and not x.lstrip().startswith('**')]
    return hashlib.sha256('\n'.join(rows).encode()).hexdigest()


def patch_cool(text):
    found = {m.group(1):m.group(0) for m in STEP.finditer(text)}
    if list(found) != CONTROLS['sequence']: raise ValueError('Unexpected cooling process sequence')
    if re.search(r'(?im)^\*Dload\b',text): raise ValueError('Unexpected gravity/body loads')
    if text.count('Sheet-Down, F, 23., 10.') != 1: raise ValueError('Unexpected bottom-face air film')
    free=found['FREECOOL']
    match=re.search(r'(?im)^\*Coupled[^\n]*\n([^\n]+)',free)
    nums=[float(x) for x in match.group(1).split(',')]
    if len(nums)!=4 or abs(nums[1]-2400.)>1e-8 or abs(nums[3]-120.)>1e-8:
        raise ValueError('Generator did not apply T_FREE=2400 and its derived max increment 120 s')
    demo=found['DEMOULD']
    changed,n=re.subn(r'(?im)(^\*Coupled[^\n]*\n)[^\n]+',r'\g<1>0.01, 0.01, 1e-10, 0.01',demo)
    if n!=1: raise ValueError('Unexpected DEMOULD procedure')
    text=text.replace(demo,changed,1)
    for name in CONTROLS['separated_steps']:
        block=next(m.group(0) for m in STEP.finditer(text) if m.group(1)==name)
        if re.search(r'(?im)^\*Solution\s+Technique\b',block):
            if not re.search(r'(?im)^\*Solution\s+Technique,\s*type=SEPARATED\s*$',block):
                raise ValueError('Unexpected existing solution technique')
        else:
            replacement,n=re.subn(r'(?im)^\*End\s*Step', '*Solution Technique, type=SEPARATED\n*End Step',block)
            if n!=1: raise ValueError('Unexpected step end')
            text=text.replace(block,replacement,1)
    # Ensure no support/contact/pressure/material edits were made.
    stripped=lambda s:re.sub(r'(?im)^\*Solution Technique, type=SEPARATED\n','',s)
    expected=text
    original=found.copy()
    for name in ('SEAT','HOLD','RELEASE'):
        block=next(m.group(0) for m in STEP.finditer(text) if m.group(1)==name)
        if stripped(block)!=stripped(original[name]): raise ValueError('Unexpected '+name+' modification')
    # Keep the source generator at 0.02 so its FORM remains identical to the cache.
    # Apply the sole new numerical setting only to the generated COOL procedures.
    for name in ('RELEASE','DEMOULD','FREECOOL'):
        block=next(m.group(0) for m in STEP.finditer(expected) if m.group(1)==name)
        changed,n=re.subn(r'(?im)(^\*Coupled[^\n]*\bstabilize\s*=\s*)0\.02(?=\s*,|\s*$)',
                          r'\g<1>0.2',block)
        if n!=1: raise ValueError('Expected exactly one stabilize=0.02 in '+name)
        expected=expected.replace(block,changed,1)
    return expected


def prepare_inputs(folder):
    folder=Path(folder)
    forms=list(folder.glob('FORM_*.inp'));cools=list(folder.glob('COOL_*.inp'))
    if len(forms)!=1 or len(cools)!=1: raise ValueError('Expected one generated FORM/COOL input pair')
    form,cool=forms[0],cools[0]
    cfg=read(folder/'case_selection.json')
    reuse=cfg['FORM_reuse']
    if not reuse: raise ValueError('This cooling-only trial requires a completed matching FORM')
    if reuse:
        source=Path(reuse['folder'])
        old=source/(reuse['job']+'.inp')
        if reuse['job']!=form.stem or input_signature(old)!=input_signature(form):
            raise ValueError('Generated FORM differs from completed FORM; refusing to reuse its state')
        for p in source.glob(reuse['job']+'.*'):
            if p.name==form.name or p.name.endswith('.lck'):continue
            destination=folder/p.name
            if destination.exists() or destination.is_symlink():raise ValueError('Unexpected existing '+str(destination))
            destination.symlink_to(str(p.resolve()),target_is_directory=p.is_dir())
    original=cool.read_text()
    (folder/(cool.stem+'_generated_original.txt')).write_text(original)
    cool.write_text(patch_cool(original))
    save(folder/'jobs.json',dict(FORM=form.stem,COOL=cool.stem))
    save(folder/'input_receipt.json',dict(FORM_sha256=sha(form),COOL_sha256=sha(cool),
          FORM_reused=bool(reuse),FORM_source=reuse,numerical_controls=CONTROLS))
    print(form.stem,cool.stem,'yes' if reuse else 'no')


def field_value(v):
    try:return v.data
    except Exception:return v.dataDouble


def align_to(q,p):
    import numpy as np
    cq,cp=q.mean(0),p.mean(0)
    u,_,vt=np.linalg.svd((q-cq).T.dot(p-cp))
    d=np.ones(3)
    if np.linalg.det(u.dot(vt))<0:d[-1]=-1
    rotation=u.dot(np.diag(d)).dot(vt)
    return rotation,cq,cp


def postprocess(folder):
    import numpy as np
    from odbAccess import openOdb
    folder=Path(folder)
    cfg=read(folder/'case_selection.json');jobs=read(folder/'jobs.json')
    result=dict(mesh=cfg['mesh'],run_directory=str(folder.resolve()),completed=False)
    identity={k:cfg[k] for k in ('material','die_row','edges','case','settings','numerical_controls','source_sha256','analysis_sha256')}
    result['fingerprint']=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    form=openOdb(str(folder/(jobs['FORM']+'.odb')),readOnly=True)
    try:
        series={}
        for step in form.steps.values():
            for region in step.historyRegions.values():
                if 'ALLIE' not in region.historyOutputs:continue
                for key in ('ALLIE','ALLKE','ALLAE'):
                    if key not in region.historyOutputs:continue
                    for t,v in region.historyOutputs[key].data:
                        series.setdefault(round(step.totalTime+t,9),{})[key]=float(v)
        scale=max([abs(v.get('ALLIE',0.)) for v in series.values()] or [0.])
        for key in ('ALLKE','ALLAE'):
            ratios=[abs(v[key])/abs(v['ALLIE']) for t,v in series.items()
                    if key in v and abs(v.get('ALLIE',0.))>=max(1e-30,.01*scale) and t>=.1*cfg['settings']['T_FORM']]
            result['FORM_'+key+'_IE_max']=float(max(ratios)) if ratios else None
            result['FORM_'+key+'_IE_p95']=float(np.percentile(ratios,95)) if ratios else None
        with (folder/'forming_energy.csv').open('w',newline='') as fh:
            w=csv.writer(fh);w.writerow(['time','ALLIE','ALLKE','ALLAE'])
            for t,v in sorted(series.items()):w.writerow([t]+[v.get(k,'') for k in ('ALLIE','ALLKE','ALLAE')])
    finally:form.close()
    path=folder/(jobs['COOL']+'.odb')
    if not path.is_file():
        save(folder/'mesh_result.json',result)
        raise ValueError('No cooling ODB; forming energy was exported')
    odb=openOdb(str(path),readOnly=True)
    try:
        inst=odb.rootAssembly.instances['BLANKETINSTANCE']
        flat={n.label:np.asarray(n.coordinates,dtype=float) for n in inst.nodes}
        lows=[];highs=[];invalid_total=0;free_end=None;thermal_steps={};last_frame=None
        with (folder/'cooling_temperatures.csv').open('w',newline='') as fh:
            w=csv.writer(fh);w.writerow(['step','step_time','T_min','T_max','nonfinite'])
            for name,step in odb.steps.items():
                for frame in step.frames:
                    ts=[]
                    for key in frame.fieldOutputs.keys():
                        if not (key.startswith('NT') and key[2:].isdigit()):continue
                        for v in frame.fieldOutputs[key].getSubset(region=inst).values:
                            x=field_value(v)
                            ts.extend(float(t) for t in x) if isinstance(x,(tuple,list)) else ts.append(float(x))
                    finite=[x for x in ts if math.isfinite(x)]
                    bad=len(ts)-len(finite);invalid_total+=bad
                    if not finite:continue
                    lo,hi=min(finite),max(finite);lows.append(lo);highs.append(hi)
                    w.writerow([name,frame.frameValue,lo,hi,bad])
                    audit=thermal_steps.setdefault(name,dict(T_min=lo,T_max=hi))
                    audit.update(T_min=min(audit['T_min'],lo),T_max=max(audit['T_max'],hi),
                                 end_time=float(frame.frameValue),end_T_min=lo,end_T_max=hi)
                    last_frame=dict(step=name,step_time=float(frame.frameValue),T_min=lo,T_max=hi)
                    if name=='FREECOOL':free_end=(frame.frameValue,lo,hi,bad)
        result.update(T_global_min=min(lows) if lows else None,T_global_max=max(highs) if highs else None,
                      nonfinite_temperatures=invalid_total,thermal_steps=thermal_steps,last_temperature_frame=last_frame)
        if lows:
            print('Global temperature range: %.6f to %.6f C; nonfinite values %d'%
                  (result['T_global_min'],result['T_global_max'],invalid_total))
        for name,audit in thermal_steps.items():
            print('THERMAL %s: saved-frame range %.6f to %.6f C; last t=%.9g s, %.6f to %.6f C'%
                  (name,audit['T_min'],audit['T_max'],audit['end_time'],audit['end_T_min'],audit['end_T_max']))
        if free_end:
            t,lo,hi,bad=free_end
            result.update(FREECOOL_end_time=t,FREECOOL_T_min=lo,FREECOOL_T_max=hi,
                          temperature_target_met=bool(t>=2399.99 and lo>=22 and hi<=24 and bad==0 and invalid_total==0))
        else:result['temperature_target_met']=False
        complete='COMPLETED SUCCESSFULLY' in (folder/(jobs['COOL']+'.sta')).read_text().upper()
        if not complete or 'SETTLE' not in odb.steps or len(odb.steps['SETTLE'].frames)==0:
            save(folder/'mesh_result.json',result)
            raise ValueError('Cooling incomplete; available temperatures were exported')
        coords={}
        for name in ('HOLD','SETTLE'):
            frames=odb.steps[name].frames
            if len(frames)==0 or 'U' not in frames[-1].fieldOutputs:raise ValueError('Missing '+name+' coordinates')
            coords[name]={v.nodeLabel:flat[v.nodeLabel]+np.asarray(field_value(v),dtype=float)
                          for v in frames[-1].fieldOutputs['U'].getSubset(region=inst).values}
        ids=sorted(flat)
        if any(n not in coords['HOLD'] or n not in coords['SETTLE'] for n in ids):raise ValueError('Unmatched node IDs')
        lx,ly=float(cfg['case']['Lx']),float(cfg['case']['Ly'])
        part=[n for n in ids if abs(flat[n][0])<=lx/2+1e-6 and abs(flat[n][1])<=ly/2+1e-6]
        if len(part)<3:raise ValueError('Insufficient part nodes')
        p=np.array([coords['HOLD'][n] for n in part]);q=np.array([coords['SETTLE'][n] for n in part])
        rotation,cq,cp=align_to(q,p)
        with (folder/'springback_nodes.csv').open('w',newline='') as fh:
            w=csv.writer(fh);w.writerow(['node','x0','y0','dz_mm','hold_z','final_aligned_z'])
            for n in ids:
                final=(coords['SETTLE'][n]-cq).dot(rotation)+cp
                w.writerow([n,flat[n][0],flat[n][1],(final[2]-coords['HOLD'][n][2])*1000,coords['HOLD'][n][2],final[2]])
        dz=((q-cq).dot(rotation)+cp-p)[:,2]*1000
        result.update(completed=True,part_nodes=len(part),max_springback_mm=float(np.max(np.abs(dz))),
                      rms_springback_mm=float(np.sqrt(np.mean(dz**2))))
        for region in odb.steps['SETTLE'].historyRegions.values():
            if 'ALLIE' not in region.historyOutputs:continue
            for key in ('ALLSD','ALLIE','ALLSE','ALLAE','ALLPD','ALLCCDW'):
                if key in region.historyOutputs and len(region.historyOutputs[key].data):
                    result[key+'_final_J']=float(region.historyOutputs[key].data[-1][1])
            break
        save(folder/'mesh_result.json',result)
        print('%s: part springback max %.6f mm; RMS %.6f mm; nodes %d'%(cfg['mesh'],result['max_springback_mm'],result['rms_springback_mm'],len(part)))
        print('FREECOOL end: %.6f to %.6f C; 23 +/- 1 C target: %s'%(result['FREECOOL_T_min'],result['FREECOOL_T_max'],'MET' if result['temperature_target_met'] else 'NOT MET'))
        print('FORM energy ratios: KE/IE p95 %s; artificial/IE p95 %s'%(result['FORM_ALLKE_IE_p95'],result['FORM_ALLAE_IE_p95']))
        if not result['temperature_target_met']:print('Review cooling duration before accepting this case as room-temperature springback.')
    finally:odb.close()


def common_grid(path,lx,ly):
    import numpy as np
    with Path(path).open() as fh:data=list(csv.DictReader(fh))
    x=np.array([float(r['x0']) for r in data]);y=np.array([float(r['y0']) for r in data]);v=np.array([float(r['dz_mm']) for r in data])
    xr=np.round(x,6);yr=np.round(y,6);ux=np.unique(xr);uy=np.unique(yr)
    if len(ux)*len(uy)!=len(data):raise ValueError('Mesh is not a complete structured rectangular grid')
    xx=np.array([x[xr==a].mean() for a in ux]);yy=np.array([y[yr==a].mean() for a in uy])
    a=np.full((len(yy),len(xx)),np.nan)
    for n in range(len(data)):a[np.searchsorted(uy,yr[n]),np.searchsorted(ux,xr[n])]=v[n]
    if not np.all(np.isfinite(a)):raise ValueError('Missing grid nodes')
    gx,gy=np.meshgrid(np.linspace(-lx/2,lx/2,101),np.linspace(-ly/2,ly/2,51))
    if gx.min()<xx[0] or gx.max()>xx[-1] or gy.min()<yy[0] or gy.max()>yy[-1]:raise ValueError('Part is outside the mesh')
    i=np.clip(np.searchsorted(xx,gx)-1,0,len(xx)-2);j=np.clip(np.searchsorted(yy,gy)-1,0,len(yy)-2)
    tx=(gx-xx[i])/(xx[i+1]-xx[i]);ty=(gy-yy[j])/(yy[j+1]-yy[j])
    return (1-tx)*(1-ty)*a[j,i]+tx*(1-ty)*a[j,i+1]+(1-tx)*ty*a[j+1,i]+tx*ty*a[j+1,i+1]


def compare(root,relative,absolute):
    import numpy as np
    parent=Path(root)/'pet_mesh2400_stab0p2_runs';selected={};field_comparisons=[]
    for p in sorted(parent.glob('*/mesh_result.json'),key=lambda p:p.stat().st_mtime):
        r=read(p)
        if not r.get('completed'):continue
        selected[r['mesh']]=(p.parent,r)
    if not selected:raise ValueError('No completed, processed 2400 s mesh cases yet')
    if len({r['fingerprint'] for _,r in selected.values()})!=1:raise ValueError('Mixed material/model/control snapshots; compare only matching cases')
    print('PET80 die 2: T_FORM=60 s, T_HOLD=300 s, T_FREE=2400 s; DEMOULD=0.01 s; STAB_FREE=0.2')
    print('mesh,part_nodes,max_springback_mm,rms_springback_mm,FREECOOL_T_min,FREECOOL_T_max,target_met,FORM_KE_IE_p95')
    rows=[]
    for mesh in ('quick','full','fine'):
        if mesh not in selected:print(mesh+': no completed processed case yet');continue
        folder,r=selected[mesh];rows.append(r)
        print('%s,%d,%.6f,%.6f,%.6f,%.6f,%s,%s'%(mesh,r['part_nodes'],r['max_springback_mm'],r['rms_springback_mm'],r['FREECOOL_T_min'],r['FREECOOL_T_max'],r['temperature_target_met'],r['FORM_ALLKE_IE_p95']))
        print('  temperature history %.6f to %.6f C; FORM artificial/IE p95 %s'%(r['T_global_min'],r['T_global_max'],r['FORM_ALLAE_IE_p95']))
    keys=sorted(set(k for r in rows for k in r))
    with (parent/'mesh2400_summary.csv').open('w',newline='') as fh:
        w=csv.DictWriter(fh,fieldnames=keys);w.writeheader();w.writerows(rows)
    for first,second in (('quick','full'),('full','fine')):
        if first not in selected or second not in selected:continue
        a_folder,a=selected[first];b_folder,b=selected[second]
        print('%s -> %s; working criteria %.3g%% with %.3g mm floor:'%(first,second,relative*100,absolute))
        for key in ('max_springback_mm','rms_springback_mm'):
            delta=abs(a[key]-b[key]);tol=max(absolute,relative*abs(b[key]))
            print('  %s change %.6f mm, tolerance %.6f mm: %s'%(key,delta,tol,'WITHIN' if delta<=tol else 'OUTSIDE'))
        case=read(b_folder/'case_selection.json')['case']
        try:
            ga=common_grid(a_folder/'springback_nodes.csv',float(case['Lx']),float(case['Ly']))
            gb=common_grid(b_folder/'springback_nodes.csv',float(case['Lx']),float(case['Ly']))
            diff=ga-gb;mx=float(np.max(np.abs(diff)));rms=float(np.sqrt(np.mean(diff**2)))
            tm=max(absolute,relative*float(np.max(np.abs(gb))))
            tr=max(absolute,relative*float(np.sqrt(np.mean(gb**2))))
            print('  common 101x51 part grid: max difference %.6f mm (%s); RMS difference %.6f mm (%s)'%(mx,'WITHIN' if mx<=tm else 'OUTSIDE',rms,'WITHIN' if rms<=tr else 'OUTSIDE'))
            field_comparisons.append(dict(first=first,second=second,max_difference_mm=mx,rms_difference_mm=rms,
                 max_tolerance_mm=tm,rms_tolerance_mm=tr,max_within=mx<=tm,rms_within=rms<=tr))
            np.savetxt(str(parent/('%s_to_%s_dz_difference_mm.csv'%(first,second))),diff,delimiter=',')
        except ValueError as exc:print('  Field comparison unavailable: '+str(exc))
    if field_comparisons:
        with (parent/'mesh2400_field_comparison.csv').open('w',newline='') as fh:
            w=csv.DictWriter(fh,fieldnames=list(field_comparisons[0]));w.writeheader();w.writerows(field_comparisons)
    if any(not r.get('temperature_target_met') for r in rows):print('At least one mesh misses the temperature target. Review before accepting convergence.')
    if any(r['T_global_min']<22 or r['T_global_max']>151 for r in rows):print('Temperature history extends beyond ambient/initial bounds by over 1 C; inspect the thermal solution.')
    print('Scalar agreement alone does not establish mesh convergence. Review the field differences, forming energies and thermal histories.')
    print('Saved '+str(parent/'mesh2400_summary.csv'))


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command')
    q=sub.add_parser('stage');q.add_argument('root');q.add_argument('mesh',choices=('quick','full','fine'));q.add_argument('job_id')
    sub.add_parser('inputs')
    sub.add_parser('postprocess')
    q=sub.add_parser('compare');q.add_argument('root',nargs='?',default='.');q.add_argument('--relative-tolerance',type=float,default=.05);q.add_argument('--absolute-tolerance-mm',type=float,default=.1)
    a=p.parse_args()
    if a.command=='stage':stage(a.root,a.mesh,a.job_id)
    elif a.command=='inputs':prepare_inputs(Path('.'))
    elif a.command=='postprocess':postprocess(Path('.'))
    elif a.command=='compare':compare(a.root,a.relative_tolerance,a.absolute_tolerance_mm)
    else:p.error('Choose stage, inputs, postprocess or compare')

if __name__=='__main__':main()
