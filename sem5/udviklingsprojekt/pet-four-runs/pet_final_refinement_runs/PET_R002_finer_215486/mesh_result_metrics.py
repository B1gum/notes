#!/usr/bin/env python3
"""Recheck existing PET mesh exports over the same physical trimming window.
Run: module load Abaqus/2025
     abq2025 python check_pet_mesh_results.py .

Reads pet_mesh2400_stab0p2_runs; writes no files and starts no analyses.
Requires existing springback_nodes.csv, case_selection.json and mesh_result.json.

Uses the already rigid-aligned vertical springback exports without refitting.
Interpolates on the original rectangular sheet coordinates. Absolute extrema are
computed on the clipped mesh knots; field-difference extrema on the union of both
meshes' knots. RMS is integrated over reference area using 2x2 Gauss quadrature
per interpolation cell. These calculations are exact for the piecewise bilinear
interpolants, up to floating-point and CSV-coordinate precision; they are not an
error estimate for the underlying FE solution or a validation of rigid alignment.
"""
import argparse
import csv
import json
from pathlib import Path
import numpy as np


def read_json(path):
    return json.loads(Path(path).read_text())


def load_surface(path):
    with Path(path).open() as fh:
        rows=list(csv.DictReader(fh))
    raw=np.array([[float(r[k]) for k in ('x0','y0','dz_mm')] for r in rows])
    if raw.ndim!=2 or len(raw)==0 or not np.all(np.isfinite(raw)):
        raise ValueError('Missing/nonfinite springback data: '+str(path))
    # Group coordinate repetitions across structured rows, allowing ODB precision.
    xr,yr=np.round(raw[:,0],6),np.round(raw[:,1],6)
    ux,uy=np.unique(xr),np.unique(yr)
    if len(ux)<2 or len(uy)<2 or len(ux)*len(uy)!=len(raw):
        raise ValueError('Expected a complete rectangular structured mesh')
    x=np.array([raw[xr==v,0].mean() for v in ux])
    y=np.array([raw[yr==v,1].mean() for v in uy])
    z=np.full((len(y),len(x)),np.nan)
    for row,rx,ry in zip(raw,xr,yr):
        i,j=np.searchsorted(ux,rx),np.searchsorted(uy,ry)
        if np.isfinite(z[j,i]):raise ValueError('Duplicate structured-grid node')
        z[j,i]=row[2]
    if not np.all(np.isfinite(z)):raise ValueError('Missing structured-grid value')
    return dict(x=x,y=y,z=z,raw=raw)


def evaluate(surface,x,y):
    ax,ay,z=surface['x'],surface['y'],surface['z']
    if (np.min(x)<ax[0]-1e-9 or np.max(x)>ax[-1]+1e-9 or
        np.min(y)<ay[0]-1e-9 or np.max(y)>ay[-1]+1e-9):
        raise ValueError('Requested point is outside exported blank; no extrapolation allowed')
    i=np.clip(np.searchsorted(ax,x)-1,0,len(ax)-2)
    j=np.clip(np.searchsorted(ay,y)-1,0,len(ay)-2)
    tx=(x-ax[i])/(ax[i+1]-ax[i]);ty=(y-ay[j])/(ay[j+1]-ay[j])
    return ((1-tx)*(1-ty)*z[j,i]+tx*(1-ty)*z[j,i+1]
            +(1-tx)*ty*z[j+1,i]+tx*ty*z[j+1,i+1])


def clipped_knots(axis,length):
    lo,hi=-length/2.,length/2.
    if axis[0]>lo+1e-9 or axis[-1]<hi-1e-9:
        raise ValueError('Trimming boundary lies outside exported blank')
    return np.unique(np.r_[lo,axis[(axis>lo)&(axis<hi)],hi])


def measure(field,x,y):
    gx,gy=np.meshgrid(x,y);values=field(gx,gy)
    j,i=np.unravel_index(np.argmax(np.abs(values)),values.shape)
    peak=dict(max_mm=float(abs(values[j,i])),signed_peak_mm=float(values[j,i]),
              peak_x_m=float(x[i]),peak_y_m=float(y[j]))
    hx,hy=np.diff(x)/2.,np.diff(y)/2.
    mx,my=(x[:-1]+x[1:])/2.,(y[:-1]+y[1:])/2.
    weights=np.outer(hy,hx);integral=0.
    for sx in (-1.,1.):
        for sy in (-1.,1.):
            qx,qy=np.meshgrid(mx+sx*hx/np.sqrt(3.),my+sy*hy/np.sqrt(3.))
            integral+=float(np.sum(weights*field(qx,qy)**2))
    peak['rms_mm']=float(np.sqrt(max(0.,integral)/((x[-1]-x[0])*(y[-1]-y[0]))))
    return peak


def compare(root,relative=.05,absolute=.1):
    parent=Path(root)/'pet_mesh2400_stab0p2_runs';selected={}
    for path in sorted(parent.glob('*/mesh_result.json'),key=lambda p:p.stat().st_mtime):
        result=read_json(path)
        if result.get('completed'):selected[result['mesh']]=(path.parent,result)
    if not selected:raise ValueError('No completed processed cases in '+str(parent))
    if len({r['fingerprint'] for _,r in selected.values()})!=1:
        raise ValueError('Mixed material/model/control snapshots; use matching cases')
    surfaces={};metrics={};dimensions={};targets=True
    print('EXISTING RESULTS ONLY: no solver launched; no files changed.')
    print('Same trimming window; existing per-case rigid alignment retained.')
    print('mesh,same_window_peak_mm,reference_area_rms_mm,peak_x_m,peak_y_m')
    for mesh in ('quick','full','fine'):
        if mesh not in selected:
            print(mesh+': no completed processed case');continue
        folder,result=selected[mesh];cfg=read_json(folder/'case_selection.json')
        lx,ly=float(cfg['case']['Lx']),float(cfg['case']['Ly']);dimensions[mesh]=(lx,ly)
        s=load_surface(folder/'springback_nodes.csv');surfaces[mesh]=s
        x,y=clipped_knots(s['x'],lx),clipped_knots(s['y'],ly)
        m=measure(lambda a,b:evaluate(s,a,b),x,y);metrics[mesh]=m
        print('%s,%.6f,%.6f,%.6f,%.6f'%(mesh,m['max_mm'],m['rms_mm'],m['peak_x_m'],m['peak_y_m']))
        raw=s['raw'];inside=(abs(raw[:,0])<=lx/2+1e-6)&(abs(raw[:,1])<=ly/2+1e-6)
        nodes=raw[inside]
        if len(nodes)!=result['part_nodes']:raise ValueError('Exported part-node count differs from stored result')
        peak=float(np.max(abs(nodes[:,2])));rms=float(np.sqrt(np.mean(nodes[:,2]**2)))
        if (abs(peak-result['max_springback_mm'])>1e-3 or
            abs(rms-result['rms_springback_mm'])>1e-3):
            raise ValueError('Exported nodal measures differ from stored result; inspect files')
        strips=[nodes[:,0].min()+lx/2,lx/2-nodes[:,0].max(),
                nodes[:,1].min()+ly/2,ly/2-nodes[:,1].max()]
        print('  Previous cropped-node peak %.6f mm; RMS %.6f mm; %d nodes'%(peak,rms,len(nodes)))
        print('  Boundary strips excluded by old node crop, left/right/bottom/top: '+
              ', '.join('%.3f mm'%(v*1000.) for v in strips))
        print('  Source: '+str(folder))
        print('  FREECOOL endpoint %.6f..%.6f C; target met %s; whole-history %.6f..%.6f C'%
              (result['FREECOOL_T_min'],result['FREECOOL_T_max'],result['temperature_target_met'],
               result['T_global_min'],result['T_global_max']))
        targets=targets and bool(result['temperature_target_met'])
        for name in ('SEAT','HOLD','RELEASE','DEMOULD','FREECOOL','SETTLE'):
            a=result.get('thermal_steps',{}).get(name)
            if a and (a['T_min']<22.95 or a['T_max']>150.5):
                print('  THERMAL REVIEW %s: saved-frame range %.6f..%.6f C; last t=%.9g s, %.6f..%.6f C'%
                      (name,a['T_min'],a['T_max'],a['end_time'],a['end_T_min'],a['end_T_max']))
    print('Working criteria: %.3g%% of finer result, %.3g mm floor (unchanged).'%(relative*100.,absolute))
    all_within=True;pairs=0
    for a,b in (('quick','full'),('full','fine')):
        if a not in metrics or b not in metrics:continue
        if not np.allclose(dimensions[a],dimensions[b],rtol=0.,atol=1e-10):
            raise ValueError('Different trimming dimensions')
        pairs+=1;print(a+' -> '+b+':')
        for key in ('max_mm','rms_mm'):
            change=abs(metrics[a][key]-metrics[b][key]);tol=max(absolute,relative*metrics[b][key])
            ok=change<=tol;all_within=all_within and ok
            print('  Same-window %s change %.6f mm; tolerance %.6f mm: %s'%
                  (key,change,tol,'WITHIN' if ok else 'OUTSIDE'))
        lx,ly=dimensions[b]
        x=clipped_knots(np.unique(np.r_[surfaces[a]['x'],surfaces[b]['x']]),lx)
        y=clipped_knots(np.unique(np.r_[surfaces[a]['y'],surfaces[b]['y']]),ly)
        diff=measure(lambda p,q:evaluate(surfaces[a],p,q)-evaluate(surfaces[b],p,q),x,y)
        for key in ('max_mm','rms_mm'):
            tol=max(absolute,relative*metrics[b][key]);ok=diff[key]<=tol;all_within=all_within and ok
            print('  Field-difference %s %.6f mm; tolerance %.6f mm: %s'%
                  (key,diff[key],tol,'WITHIN' if ok else 'OUTSIDE'))
        print('  Largest interpolated field difference at x=%.6f, y=%.6f m'%
              (diff['peak_x_m'],diff['peak_y_m']))
    print('All available adjacent comparisons within working criteria: %s (%d pairs)'%(all_within if pairs else 'not evaluated',pairs))
    print('FREECOOL endpoint target met on all selected cases: '+str(targets))
    print('Review thermal excursions and fine-mesh stabilization sensitivity separately.')
    print('This evaluates vertical springback of existing interpolated fields; it does not validate the physical model, stresses, or the per-case rigid fit.')


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('root',nargs='?',default='.')
    p.add_argument('--relative-tolerance',type=float,default=.05)
    p.add_argument('--absolute-tolerance-mm',type=float,default=.1)
    a=p.parse_args()
    if a.relative_tolerance<0 or a.absolute_tolerance_mm<0:p.error('Tolerances must be nonnegative')
    compare(a.root,a.relative_tolerance,a.absolute_tolerance_mm)


if __name__=='__main__':main()
