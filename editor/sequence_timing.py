"""Ripple trim and insertion on the existing source-clip timeline."""
from dataclasses import replace
from .sequence import positions


def output_bounds(clips, cuts, trim, speed):
    return tuple((cuts.source_elapsed(a,trim)/speed,
                  cuts.source_elapsed(b,trim)/speed)
                 for _,a,b in positions(clips))


def insertion_index(bounds,index,pointer):
    """Use the original visible clip centres (not a sequence with a gap removed)."""
    return sum(pointer>(a+b)/2 for i,(a,b) in enumerate(bounds) if i!=index)


def moved_clip(clips,index,destination):
    moved=list(clips)
    item=moved.pop(index)
    moved.insert(max(0,min(len(moved),destination)),item)
    return tuple(moved)


def trimmed_clip(clips,index,mode,pointer,cuts,trim,speed):
    """An inward drag maps across cuts; an outward drag adds source time."""
    clip,a,b=list(positions(clips))[index]
    old_left,old_right=output_bounds(clips,cuts,trim,speed)[index]
    minimum=min(1/clip.media.fps,clip.media.duration)
    start,end=clip.start,clip.end
    if mode=='left':
        if pointer>=old_left:
            elapsed=min(pointer,old_right)*speed
            start=clip.start+cuts.source_from_elapsed(elapsed,trim)-a
        else:
            start=clip.start+(pointer-old_left)*speed
        start=min(end-minimum,start)
        if not clip.is_still:start=max(0,start)
    elif mode=='right':
        if pointer<=old_right:
            elapsed=max(pointer,old_left)*speed
            end=clip.start+cuts.source_from_elapsed(elapsed,trim)-a
        else:
            end=clip.end+(pointer-old_right)*speed
        end=max(start+minimum,end)
        if not clip.is_still:end=min(clip.media.duration,end)
    else:raise ValueError('Choose a clip edge to trim.')
    changed=replace(clip,start=start,end=end)
    changed.validate()
    return clips[:index]+(changed,)+clips[index+1:]
