"""Cross-track alignment on Quick Edit's two distinct timeline clocks."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import json
import math
import subprocess

from .models import TrimRange
from .reaction_library import ReactionLibrary


@dataclass(frozen=True)
class Edge:
    time: float
    key: tuple
    label: str
    side: str
    # The output clock is separate from the source trim ruler.
    output: float | None = None


def block_edges(blocks, exclude=None):
    """Only real, independently positioned edges are alignment candidates."""
    return tuple(Edge(at, block.key, block.label, side)
                 for block in blocks if block.key != exclude
                 and block.kind not in ('video', 'scene', 'zoom')
                 for side, at in (('start', block.start), ('end', block.end)))


def nearest(value, edges, tolerance, low, high):
    candidates = [edge for edge in edges
                  if low-1e-9 <= edge.time <= high+1e-9 and abs(edge.time-value) <= tolerance]
    return min(candidates, key=lambda edge: abs(edge.time-value), default=None)


def align_interval(left, right, mode, edges, tolerance, total, minimum):
    """Snap the moving edge(s), keeping a moved clip's duration unchanged."""
    if mode == 'left':
        edge = nearest(left, edges, tolerance, 0, right-minimum)
        return (edge.time if edge else left), right, edge
    if mode == 'right':
        edge = nearest(right, edges, tolerance, left+minimum, total)
        return left, (edge.time if edge else right), edge
    length = right-left
    a = nearest(left, edges, tolerance, 0, total-length)
    b = nearest(right, edges, tolerance, length, total)
    if a and (not b or abs(a.time-left) <= abs(b.time-right)):
        return a.time, a.time+length, a
    if b:
        return b.time-length, b.time, b
    return left, right, None


@lru_cache(maxsize=64)
def _audio_duration(ffprobe,path,mtime,size):
    from capture.ffmpeg_backend import run
    result=run([ffprobe,'-v','error','-show_entries','format=duration',
                '-of','json',path],timeout=10)
    try:
        value=float(json.loads(result.stdout)['format']['duration'])
        return value if not result.returncode and math.isfinite(value) and value>0 else None
    except (KeyError,ValueError,TypeError):return None


def music_end(state):
    music = state.edits.music
    if not music.enabled or music.loop:return None
    from .music import IMPORT_LABEL, music_duration
    full = None
    if music.track != IMPORT_LABEL:
        full=music_duration(music.track)
    elif music.imported and getattr(state,'backend',None):
        try:
            path=Path(music.imported);stat=path.stat()
            full=_audio_duration(str(state.backend.ffprobe),str(path),stat.st_mtime_ns,stat.st_size)
        except (OSError,ValueError,subprocess.TimeoutExpired):pass
    end=music.trim_end if full is None else min(full,music.trim_end if music.trim_end is not None else full)
    return max(0,end-music.trim_start) if end is not None else None


def trim_edges(state, bound, blocks):
    """Map fixed caption/source and independent output cue edges to the trim ruler.

    A looping/unbounded soundtrack ends with the video, so its moving end
    is not an independent trim target. A finite, non-looping selected section is.
    """
    trim, cuts, speed = state.trim, state.cuts, state.edits.speed
    edges = [Edge(at, ('caption', index), cue.text, side)
             for index, cue in enumerate(state.edits.text.captions)
             for side, at in (('start', cue.start), ('end', cue.end))]
    edges += [Edge(key.time, ('crop_key', index), 'Crop', 'start')
              for index, key in enumerate(state.edits.crop_motion.keyframes)]
    output_edges = [edge for edge in block_edges(blocks)
                    if edge.key[0] not in ('source','caption','crop_key','music','sound')]
    for index, cue in enumerate(state.edits.sounds):
        output_edges.extend((Edge(cue.at, ('sound',index), cue.asset_id, 'start'),
                             Edge(cue.at+cue.length(ReactionLibrary()), ('sound',index), cue.asset_id, 'end')))
    end=music_end(state)
    if end is not None:output_edges.append(Edge(end,('music',0),state.edits.music.track,'end'))
    extent = TrimRange(trim.start,state.media.duration) if bound=='end' else TrimRange(0,trim.end)
    full = cuts.kept_duration(extent)
    for edge in output_edges:
        elapsed = edge.time * speed
        if elapsed <= 0 or elapsed > full+1e-9:
            continue
        # Right handle keeps the start fixed; left handle keeps the end fixed.
        kept = elapsed if bound=='end' else full-elapsed
        source = cuts.source_from_elapsed(kept, extent)
        edges.append(Edge(source,edge.key,edge.label,edge.side,edge.time))
    return tuple(edges)
