"""Non-destructive border detection for imported media. Coordinates are source fractions."""
import subprocess
from capture.ffmpeg_backend import process_options
from .imported_media import alpha_decoder

FULL = (0., 0., 1., 1.)


def detect_edges(raw, width, height):
    """Only count contiguous opaque black rows/columns touching the outer edge."""
    if len(raw) != width*height*4:
        raise ValueError('No readable overlay frame.')
    def black(i):
        return raw[i+3]>=248 and max(raw[i],raw[i+1],raw[i+2])<=22
    def depth(vertical, reverse):
        n,span=(width,height) if vertical else (height,width)
        for offset in range(n//2):
            edge=n-1-offset if reverse else offset
            first,step=(4*edge,4*width) if vertical else (4*width*edge,4)
            if not all(black(first+j*step) for j in range(span)):
                return offset
        return 0
    margins=[depth(v,r) for v,r in ((True,False),(False,False),(True,True),(False,True))]
    return tuple(d/n if d>=2 else 0 for d,n in zip(margins,(width,height,width,height)))


def find_bars(ffmpeg, clip):
    w,h=640,360
    samples=[]
    for fraction in ((.1,.5,.9) if clip.kind=='video' else (0,)):
        seek=['-ss',str(clip.source_in+max(0,clip.duration-.05)*fraction)] if clip.kind=='video' else []
        result=subprocess.run([str(ffmpeg),'-v','error','-nostdin',*alpha_decoder(clip.path),*seek,
            '-i',clip.path,'-frames:v','1','-vf',f'format=rgba,scale={w}:{h}:flags=neighbor',
            '-pix_fmt','rgba','-f','rawvideo','pipe:1'],capture_output=True,timeout=12,**process_options())
        if result.returncode:raise ValueError('Cannot read overlay. Drag the crop edges manually.')
        samples.append(detect_edges(result.stdout,w,h))
    left,top,right,bottom=(min(axis) for axis in zip(*samples))
    if left+right>.94 or top+bottom>.94:return FULL
    return (left,top,1-right,1-bottom)


def drag_edge(rect, edge, x, y):
    l,t,r,b=rect
    if edge=='left':l=max(0,min(r-.03,x))
    if edge=='right':r=min(1,max(l+.03,x))
    if edge=='top':t=max(0,min(b-.03,y))
    if edge=='bottom':b=min(1,max(t+.03,y))
    return l,t,r,b
