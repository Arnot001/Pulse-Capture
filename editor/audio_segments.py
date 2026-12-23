"""Non-destructive partitions of a soundtrack or narration's output clock."""
import math

def validate_segments(segments, limit=86400):
    if segments is None:return
    if not isinstance(segments,tuple) or len(segments)>64:
        raise ValueError('Keep audio to at most 64 cut pieces.')
    last=0.
    for pair in segments:
        if (not isinstance(pair,tuple) or len(pair)!=2 or
            any(type(v) not in (int,float) or not math.isfinite(v) for v in pair)):
            raise ValueError('Invalid audio segment.')
        a,b=pair
        if a<last-1e-8 or a<0 or b>limit+.001 or b-a<.01-1e-8:
            raise ValueError('Audio pieces must not overlap and must last at least 0.01 seconds.')
        last=b

def clipped_segments(segments,end):
    values=((0.,end),) if segments is None else segments
    return tuple((a,min(b,end)) for a,b in values if min(b,end)-a>=.01-1e-8)

def split_segments(segments,index,at):
    a,b=segments[index]
    if not a+.01-1e-8<=at<=b-.01+1e-8:
        raise ValueError('Cut at least 10 ms inside the audio clip.')
    result=segments[:index]+((a,at),(at,b))+segments[index+1:]
    validate_segments(result)
    return result

def interval_expr(segments, clock='t'):
    return '+'.join(f'gte({clock},{a:.9f})*lt({clock},{b:.9f})' for a,b in segments) or '0'

def gate_filters(segments,offset=0.):
    # Ten-millisecond blocks keep cuts responsive without per-sample expression
    # work; use the original audio clock, so the right piece never restarts.
    clock=f'(t+{offset:.9f})' if offset else 't'
    return ['aresample=48000','asetnsamples=n=480:p=0',
            f"volume='if({interval_expr(segments,clock)},1,0)':eval=frame"]
