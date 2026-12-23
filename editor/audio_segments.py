"""Non-destructive soundtrack and narration pieces on independent clocks."""
import math


def unpack(piece):
    a,b=piece[:2]
    return a,b,piece[2] if len(piece)==3 else a


def validate_segments(segments, limit=86400):
    if segments is None:return
    if not isinstance(segments,tuple) or len(segments)>64:
        raise ValueError('Keep audio to at most 64 cut pieces.')
    prior=0.
    legacy=all(isinstance(piece,tuple) and len(piece)==2 for piece in segments)
    for piece in segments:
        if (not isinstance(piece,tuple) or len(piece) not in (2,3) or
            any(type(v) not in (int,float) or not math.isfinite(v) for v in piece)):
            raise ValueError('Invalid audio segment.')
        a,b,source=unpack(piece)
        if legacy and a<prior-1e-8:raise ValueError('Audio cut pieces must not overlap.')
        prior=b
        if a<0 or b>86400.001 or source<0 or source+b-a>limit+.001 or b-a<.01-1e-8:
            raise ValueError('Audio pieces must remain within their source and last at least 0.01 seconds.')


def clipped_segments(segments,end):
    values=((0.,end),) if segments is None else segments
    return tuple((a,min(b,end)) for a,b in (p[:2] for p in values) if min(b,end)-a>=.01-1e-8)


def split_segments(segments,index,at):
    piece=segments[index]
    a,b,source=unpack(piece)
    if not a+.01-1e-8<=at<=b-.01+1e-8:
        raise ValueError('Cut at least 10 ms inside the audio clip.')
    left,right=((a,at),(at,b)) if len(piece)==2 else ((a,at,source),(at,b,source+at-a))
    result=segments[:index]+(left,right)+segments[index+1:]
    validate_segments(result)
    return result


def positioned_segments(segments,index,start,end,mode,limit=86400):
    a,b,source=unpack(segments[index])
    if mode=='move':
        # Preserve hidden length when the project end clips a moved piece.
        end=start+b-a
    elif mode=='left':
        source+=start-a
        if source<0:
            start-=source
            source=0.
        end=b
    elif mode=='right':
        start=a
        end=min(end,a+limit-source)
    result=segments[:index]+((start,end,source),)+segments[index+1:]
    validate_segments(result,limit)
    return result


def interval_expr(segments, clock='t'):
    return '+'.join(f'gte({clock},{a:.9f})*lt({clock},{b:.9f})' for a,b in (p[:2] for p in segments)) or '0'


def gate_filters(segments,offset=0.):
    clock=f'(t+{offset:.9f})' if offset else 't'
    return ['aresample=48000','asetnsamples=n=480:p=0',
            f"volume='if({interval_expr(segments,clock)},1,0)':eval=frame"]


def place_audio(graph, base, output, segments, duration, offset=0.):
    """Read exactly the source offsets that intersect this playback window."""
    visible=[]
    for piece in segments:
        a,b,source=unpack(piece)
        left,right=max(a,offset),min(b,offset+duration)
        if right>left:
            visible.append((left-offset,right-left,source+left-a))
    if not visible:
        graph.append(f'[{base}]anullsink')
        graph.append(f'anullsrc=r=48000:cl=stereo,atrim=duration={duration:.9f}[{output}]')
        return
    labels=[f'{output}part{i}' for i in range(len(visible))]
    if len(labels)>1:
        graph.append(f'[{base}]asplit={len(labels)}'+''.join(f'[{tag}in]' for tag in labels))
    else:
        graph.append(f'[{base}]anull[{labels[0]}in]')
    for tag,(delay,length,source) in zip(labels,visible):
        graph.append(f'[{tag}in]aresample=48000,atrim=start={source:.9f}:duration={length:.9f},'
                     f'asetpts=PTS-STARTPTS,adelay={round(delay*48000)}S:all=1,'
                     f'asetpts=N/SR/TB,apad,atrim=duration={duration:.9f}[{tag}]')
    if len(labels)==1:
        graph.append(f'[{labels[0]}]anull[{output}]')
    else:
        graph.append(''.join(f'[{tag}]' for tag in labels)+
                     f'amix=inputs={len(labels)}:duration=longest:normalize=0:dropout_transition=0[{output}]')
