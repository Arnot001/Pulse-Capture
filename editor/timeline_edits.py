"""Output-time timeline operations on the existing immutable Quick Edit models."""
from dataclasses import dataclass, replace
import math

from .edit_history import EditSnapshot
from .pulse_plan import timeline_positions
from .reaction_library import ReactionLibrary
from .audio_segments import split_segments, positioned_segments, unpack


TRACKS=('VIDEO','MEDIA','CAPTIONS','EMOJIS / GIFS','SOUND EFFECTS','VOICE','MUSIC','MOTION')


@dataclass(frozen=True)
class TimelineBlock:
    kind: str
    index: int
    track: int
    start: float
    end: float
    label: str

    @property
    def key(self):return self.kind,self.index


def output_time(source, state):
    return state.cuts.source_elapsed(source,state.trim)/state.edits.speed


def source_time(output, state):
    return state.cuts.source_from_elapsed(output*state.edits.speed,state.trim)


def duration(state):
    return state.edits.output_duration(state.cuts.kept_duration(state.trim))


def blocks(state, plan=None, library=None):
    """All displayed times use the final output clock, including assembled plans."""
    values=[];edits=state.edits;total=duration(state)
    for index,cue in enumerate(edits.text.captions):
        a,b=output_time(cue.start,state),output_time(cue.end,state)
        if b>a:values.append(TimelineBlock('caption',index,2,a,b,cue.text.replace('\n',' / ')))
    for index,cue in enumerate(edits.media_clips):
        values.append(TimelineBlock('media',index,1,cue.start,cue.end,cue.title))
    library=library or ReactionLibrary()
    for index,cue in enumerate(edits.overlays):
        end=cue.end
        if cue.kind=='gif' and not cue.loop:
            end=min(end,cue.start+max(0,library.metadata(cue.asset_id,cue.kind)['duration']-cue.source_in))
        if end>cue.start:values.append(TimelineBlock('overlay',index,3,cue.start,end,cue.asset_id))
    for index,cue in enumerate(edits.commentary_clips):
        values.append(TimelineBlock('commentary',index,5,cue.start,cue.end,'🎙 '+cue.title[:32]))
    for index,cue in enumerate(edits.sounds):
        voice=getattr(cue,'track','sfx')=='voice'
        values.append(TimelineBlock('sound',index,5 if voice else 4,cue.at,min(total,cue.at+cue.length(library)),cue.asset_id))
    if edits.narration:
        cue=edits.narration
        length=cue.validate()
        for i,piece in enumerate(cue.segments if cue.segments is not None else ((0.,length),)):
            a,b,_=unpack(piece)
            if min(total,cue.start+b)>cue.start+a:
                values.append(TimelineBlock('narration',i,5,cue.start+a,min(total,cue.start+b),'Narration'))
    if edits.music.enabled:
        from .timeline_alignment import music_end
        endpoint=music_end(state)
        stop=total if endpoint is None else min(total,endpoint)
        for i,piece in enumerate(edits.music.segments if edits.music.segments is not None else ((0.,stop),)):
            a,b,source=unpack(piece)
            actual_end=min(total,b,a+max(0,endpoint-source)) if endpoint is not None else min(total,b)
            if actual_end>a:values.append(TimelineBlock('music',i,6,a,actual_end,edits.music.track))
    for index,key in enumerate(edits.crop_motion.keyframes):
        at=output_time(key.time,state)
        values.append(TimelineBlock('crop_key',index,7,at,at,'Crop'))
    if edits.zoom.enabled:values.append(TimelineBlock('zoom',0,7,0,total,f'Zoom {edits.zoom.factor:g}×'))
    if plan:
        for index,(item,(a,b)) in enumerate(zip(plan['timeline'],timeline_positions(plan))):
            a,b=output_time(a,state),output_time(b,state)
            if b>a:
                detail=f'{item.get("speed",1):g}×' if item['kind']=='shot' else item['kind']
                values.append(TimelineBlock('scene',index,0,a,b,f'{index+1} · {detail}'))
    else:
        for index,segment in enumerate(state.cuts.kept_segments(state.trim)):
            values.append(TimelineBlock('video',index,0,output_time(segment.start,state),output_time(segment.end,state),f'Video · {edits.speed:g}×'))
    return values


def snap_time(value, fps, targets=(), tolerance=0):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('Timeline time must be finite.')
    nearest=min(targets,key=lambda x:abs(x-value)) if targets else None
    if nearest is not None and abs(nearest-value)<=tolerance:value=nearest
    return max(0,round(value*fps)/fps)


def change_timing(state, key, start, end, media, mode=None, visible_block=None):
    total=duration(state)
    if not all(type(x) in (int,float) and math.isfinite(x) for x in (start,end)) or not 0<=start<end<=total+1e-8:
        raise ValueError('Keep the clip inside the output timeline.')
    kind,index=key;edits=state.edits
    if kind=='caption':
        cues=list(edits.text.captions);cue=cues[index]
        cues[index]=replace(cue,start=source_time(start,state),end=source_time(end,state))
        edits=replace(edits,text=replace(edits.text,captions=tuple(cues)))
    elif kind=='overlay':
        cues=list(edits.overlays);cues[index]=replace(cues[index],start=start,end=end)
        edits=replace(edits,overlays=tuple(cues))
    elif kind=='media':
        cues=list(edits.media_clips);cue=cues[index]
        skip=cue.source_in
        if cue.kind=='video' and abs(end-cue.end)<1e-4:skip+=start-cue.start
        cues[index]=replace(cue,start=start,end=end,source_in=skip)
        from .imported_media import validate_clips
        validate_clips(cues,total)
        edits=replace(edits,media_clips=tuple(cues))
    elif kind=='commentary':
        from .commentary import adjust_timing, validate_commentary
        cues=list(edits.commentary_clips)
        cues[index]=adjust_timing(cues[index],start,end)
        validate_commentary(cues,total)
        edits=replace(edits,commentary_clips=tuple(cues))
    elif kind=='sound':
        cues=list(edits.sounds);cue=cues[index]
        skip=cue.source_in
        if cue.asset_id!='silence.pause' and abs(end-(cue.at+cue.length()))<1e-4:skip+=start-cue.at
        cues[index]=replace(cue,at=start,duration=end-start,source_in=skip)
        edits=replace(edits,sounds=tuple(cues))
    elif kind=='music':
        from .timeline_alignment import music_end
        music=edits.music
        endpoint=music_end(state)
        limit=endpoint if endpoint is not None else 86400
        block=visible_block or next(b for b in blocks(state) if b.key==key)
        pieces=music.segments if music.segments is not None else ((0.,block.end),)
        actual_mode=mode or ('move' if abs((end-start)-(block.end-block.start))<1e-6 else 'left' if abs(end-block.end)<1e-6 else 'right')
        edits=replace(edits,music=replace(music,segments=positioned_segments(pieces,index,start,end,actual_mode,limit)))
    elif kind=='narration':
        cue=edits.narration;length=cue.validate()
        block=visible_block or next(b for b in blocks(state) if b.key==key)
        pieces=cue.segments if cue.segments is not None else ((0.,length),)
        # Convert the legacy cue-relative destination to project time;
        # the source offset remains relative to the original WAV.
        pieces=tuple((a+cue.start,b+cue.start,source) for a,b,source in map(unpack,pieces))
        actual_mode=mode or ('move' if abs((end-start)-(block.end-block.start))<1e-6 else 'left' if abs(end-block.end)<1e-6 else 'right')
        edits=replace(edits,narration=replace(cue,start=0.,segments=positioned_segments(pieces,index,start,end,actual_mode,length)))
    else:raise ValueError('Open clip properties to adjust this item.')
    edits.validate(media)
    from .reactions import validate_cues
    validate_cues(edits.sounds,edits.overlays,total)
    return replace(state,edits=edits)


SPLITTABLE = frozenset(('caption','overlay','media','commentary','sound','music','narration'))

def split_timed_block(state, key, at, media, visible_block=None):
    """Cut the chosen track only; keep source offsets after the cut."""
    kind,index=key;edits=state.edits
    if kind not in SPLITTABLE:
        raise ValueError('Choose a timed audio, caption or overlay clip to cut.')
    block=visible_block or next((b for b in blocks(state) if b.key==key),None)
    if not block or not block.start+.01-1e-8<=at<=block.end-.01+1e-8:
        raise ValueError('Click inside the selected timeline clip before cutting.')
    def divided(items,left,right):
        return items[:index]+(left,right)+items[index+1:]
    if kind=='caption':
        cues=edits.text.captions;cue=cues[index];cut=source_time(at,state)
        edits=replace(edits,text=replace(edits.text,captions=divided(cues,replace(cue,end=cut),replace(cue,start=cut))))
    elif kind=='media':
        cues=edits.media_clips;cue=cues[index]
        skip=cue.source_in+(at-cue.start) if cue.kind=='video' else 0.
        edits=replace(edits,media_clips=divided(cues,replace(cue,end=at),replace(cue,start=at,source_in=skip)))
    elif kind=='overlay':
        cues=edits.overlays;cue=cues[index]
        skip=cue.source_in+(at-cue.start) if cue.kind=='gif' else 0.
        edits=replace(edits,overlays=divided(cues,replace(cue,end=at),replace(cue,start=at,source_in=skip)))
    elif kind=='commentary':
        from .commentary import split_clip
        cues=edits.commentary_clips;left,right=split_clip(cues[index],at)
        edits=replace(edits,commentary_clips=divided(cues,replace(left,fade_out=0.),replace(right,fade_in=0.)))
    elif kind=='sound':
        cues=edits.sounds;cue=cues[index];length=cue.length()
        span=at-cue.at
        left=replace(cue,duration=span,fade_out=0.)
        right=replace(cue,at=at,duration=length-span,fade_in=0.,
                      source_in=cue.source_in+span if cue.asset_id!='silence.pause' else 0.)
        edits=replace(edits,sounds=divided(cues,left,right))
    elif kind=='music':
        segments=edits.music.segments
        if segments is None:segments=((0.,block.end),)
        edits=replace(edits,music=replace(edits.music,segments=split_segments(segments,index,at)))
    elif kind=='narration':
        cue=edits.narration;segments=cue.segments if cue.segments is not None else ((0.,cue.validate()),)
        edits=replace(edits,narration=replace(cue,segments=split_segments(segments,index,at-cue.start)))
    edits.validate(media)
    from .reactions import validate_cues
    from .commentary import validate_commentary
    validate_cues(edits.sounds,edits.overlays,duration(state))
    validate_commentary(edits.commentary_clips,duration(state))
    return replace(state,edits=edits),(kind,index+1)


def remove_blocks(state, keys, media):
    """Delete editable output-track items only; never remove original footage.

    Non-destructive: the source recordings, imported images/audio and media
    library remain untouched. This function is shared by menu and keyboard
    deletion so Ctrl+Z can restore the exact immutable EditSnapshot.
    """
    keys = set(keys)
    edits = state.edits
    allowed = ({('caption', i) for i in range(len(edits.text.captions))}
               | {('sound', i) for i in range(len(edits.sounds))}
               | {('overlay', i) for i in range(len(edits.overlays))}
               | {('media', i) for i in range(len(edits.media_clips))}
               | {('commentary', i) for i in range(len(edits.commentary_clips))}
               | {('crop_key', i) for i in range(len(edits.crop_motion.keyframes))})
    if edits.music.enabled:
        allowed.update(('music',i) for i in range(len(edits.music.segments) if edits.music.segments is not None else 1))
    if edits.narration:
        allowed.update(('narration',i) for i in range(len(edits.narration.segments) if edits.narration.segments is not None else 1))
    if edits.zoom.enabled:
        allowed.add(('zoom', 0))
    if not keys or not keys.issubset(allowed):
        raise ValueError('Select an editable timeline item to delete. Original video is protected.')

    music=edits.music
    if any(k[0]=='music' for k in keys):
        kept=tuple(c for i,c in enumerate(music.segments or ()) if ('music',i) not in keys)
        music=replace(music,segments=kept if kept else None,enabled=bool(kept))
    narration=edits.narration
    if narration and any(k[0]=='narration' for k in keys):
        kept=tuple(c for i,c in enumerate(narration.segments or ()) if ('narration',i) not in keys)
        narration=replace(narration,segments=kept) if kept else None
    edits = replace(
        edits,
        text=replace(edits.text, captions=tuple(
            c for i, c in enumerate(edits.text.captions) if ('caption', i) not in keys)),
        sounds=tuple(c for i, c in enumerate(edits.sounds) if ('sound', i) not in keys),
        commentary_clips=tuple(c for i, c in enumerate(edits.commentary_clips)
                               if ('commentary', i) not in keys),
        overlays=tuple(c for i, c in enumerate(edits.overlays) if ('overlay', i) not in keys),
        media_clips=tuple(c for i, c in enumerate(edits.media_clips) if ('media', i) not in keys),
        crop_motion=replace(edits.crop_motion, keyframes=tuple(
            c for i, c in enumerate(edits.crop_motion.keyframes) if ('crop_key', i) not in keys)),
        music=music,narration=narration,
        zoom=(replace(edits.zoom, enabled=False) if ('zoom', 0) in keys else edits.zoom),
    )
    edits.validate(media)
    from .reactions import validate_cues
    validate_cues(edits.sounds, edits.overlays, duration(state))
    return replace(state, edits=edits)
