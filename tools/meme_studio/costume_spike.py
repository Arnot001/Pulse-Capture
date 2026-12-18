"""Isolated, CPU-only garment re-render spike. No source or installation writes."""
import argparse, json, subprocess, time
from pathlib import Path
import numpy as np

def mask(shape, points, x, y):
    inside=np.zeros(shape, bool)
    for (ax,ay),(bx,by) in zip(points, points[1:]+points[:1]):
        if ay != by:
            inside ^= ((ay>y)!=(by>y)) & (x < (bx-ax)*(y-ay)/(by-ay)+ax)
    return inside

def render(rgb, spec):
    h,w=rgb.shape[:2]
    if not spec.get("garment") or len(spec["garment"])<3:
        raise ValueError("A tracked garment outline needs at least three points.")
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    x=(xx+.5)*260/w; y=(yy+.5)*260/h
    shape=(h,w)
    a=np.zeros(shape,np.float32)
    for dx,dy in ((-.25,-.25),(.25,-.25),(-.25,.25),(.25,.25)):
        a+=mask(shape,spec["garment"],x+dx*260/w,y+dy*260/h)*.25
    for poly in spec.get("protect",[]):
        a[mask(shape,poly,x,y)]=0
    a=a[...,None]
    cx,cy,tilt=spec["neck"]
    v=y-cy; u=x-cx-tilt*v
    def g(z,s): return np.exp(-(z/s)**2)
    def col(rgb): return np.asarray(rgb,dtype=np.float32)
    light=(.80 + .20*g(u+28,83) - .17*g(u-100,32)
          -.12*g(u+.28*v+68+2*np.sin(v/11),5)*g(v-46,37)
          +.10*g(u+.28*v+73+2*np.sin(v/11),6)*g(v-48,36)
          -.11*g(u-.22*v-55,5)*g(v-68,26)
          +.09*g(u-.22*v-60,4)*g(v-67,30)
          -.09*g(v-.31*u-52,5)*g(u+62,43)
          +.06*g(v-.31*u-57,4)*g(u+62,40))
    weave=(np.sin(u*3.1)*np.cos(v*3.6)+np.sin(u*7.7+v*6.2)*.45)*1.8
    out=col([132,188,231])*light[...,None]+weave[...,None]
    def dye(amount,color):
        nonlocal out
        m=np.minimum(1,np.maximum(0,amount))[...,None]
        out=out*(1-m)+col(color)*m
    sleeve=(abs(u)+.30*v-67)
    dye(g(sleeve,1.15)*.57,[66,113,160])
    dye(g(sleeve-1.9,.65)*.45,[173,219,245])
    # Cotton terrycloth surface in the same torso coordinate system.
    # The upper cut follows the existing neckline; the sides roll into a sewn hem.
    z=((u+4)/(39+np.clip(v,0,20)*.25))**2+((v-25)/49)**2
    top= -2 + 9*g(u,15)
    band=np.clip((1-z)*20,0,1)*np.clip((v-top)*.9,0,1)
    dye(np.clip((1.064-z)*17,0,.30)*np.clip((v-top+1)*.7,0,1),[62,109,158])
    terry=3*np.sin(u*4.1+v*2.9)*np.sin(v*6.6-u*4.8)+weave
    highlight=.88+.18*g(u+15,48)-.07*g(v-31+.26*u,7)
    bib=col([240,228,201])*highlight[...,None]+terry[...,None]
    out=out*(1-band[...,None])+bib*band[...,None]
    dye(g(z-.936,.026)*band*.85,[99,157,198])
    dye(g(z-.885,.013)*band*.65*(.7+.3*np.sin(v*2+u*2)),[194,214,213])
    for sx,sy,sw,sh,opacity,color in [
        (-13,37,12,7,.69,[151,78,39]),(-18,42,4,10,.48,[164,72,28]),
        (17,51,8,11,.57,[123,79,43]),(11,57,5,5,.52,[143,79,31]),
        (-1,28,3,2,.50,[155,83,36]),(12,19,2.5,2,.56,[134,74,40])]:
        q=((u-sx+.22*(v-sy))/sw)**2+((v-sy)/sh)**2
        irregular=.20*np.sin(u*1.4+v*.9)+.16*np.cos(v*1.6-u*1.2)
        dye(np.clip((1.15-q+irregular)*1.5,0,1)*opacity*band,color)
    return np.rint(rgb*(1-a)+np.clip(out,0,255)*a).astype(np.uint8), a[...,0]

def decode(path,t,w,h):
    args=['ffmpeg','-nostdin','-v','error','-threads','1','-ss',str(t),'-i',str(path),
          '-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','pipe:1']
    data=subprocess.check_output(args)
    if len(data)!=w*h*3: raise ValueError(f"No complete frame at {t:g}s.")
    return np.frombuffer(data,np.uint8).reshape(h,w,3)

def png(path,rgb):
    h,w=rgb.shape[:2]
    subprocess.run(['ffmpeg','-nostdin','-n','-v','error','-f','rawvideo','-pixel_format','rgb24',
                    '-video_size',f'{w}x{h}','-i','pipe:0','-frames:v','1',str(path)],
                   input=rgb.tobytes(),check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path); p.add_argument('keyframes',type=Path); p.add_argument('output',type=Path)
    args=p.parse_args()
    frames=json.loads(args.keyframes.read_text(encoding='utf8'))
    times=[float(f['time']) for f in frames]
    if len(times)<3 or any(not np.isfinite(t) or t<0 for t in times) or times!=sorted(set(times)):
        p.error("Supply at least three distinct, increasing nonnegative timestamps.")
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
              '-show_entries','stream=width,height','-of','json',str(args.source)]))
    w,h=(probe['streams'][0][k] for k in ('width','height'))
    if w*h>2_100_000: p.error("Spike limited to 2.1 megapixels per frame.")
    args.output.mkdir(exist_ok=False)
    pairs=[]; report=[]; start=time.perf_counter(); cpu=time.process_time()
    for frame,t in zip(frames,times):
        source=decode(args.source,t,w,h)
        edited,a=render(source,frame)
        changed=np.any(source!=edited,axis=2)
        assert not np.any(changed & (a==0))
        png(args.output/f'{t:g}s-replacement.png',edited)
        pairs.append(np.concatenate((source,edited),axis=0))
        report.append({'time':t,'changed_pixels':int(changed.sum()),'protected_pixels_changed':0})
    png(args.output/'before-after.png',np.concatenate(pairs,axis=1))
    metrics={'frames':report,'width':w,'height':h,'wall_seconds':round(time.perf_counter()-start,3),
             'python_cpu_seconds':round(time.process_time()-cpu,3),'gpu_inference':False,
             'method':'Manually traced, procedural full-garment pixel synthesis'}
    (args.output/'metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
    print(json.dumps(metrics))

if __name__=='__main__':
    main()
