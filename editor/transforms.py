"""Immutable, UI-independent crop and optional branding settings."""
from dataclasses import dataclass, replace
import math
from pathlib import Path
from .privacy import Privacy, output_mask, privacy_filters, mask_intervals
from .music import Music
from .crop_motion import CropMotion, motion_crop_filter
from .models import TrimRange
from .text_overlay import TextOverlay, text_geometry, text_filter
from .polish import Fade, Zoom, fade_seconds, output_duration, validate_speed, zoom_filter

SHORTS_FORMAT = 'YouTube Shorts (9:16)'
FULL_FRAME_FORMAT = 'Shorts Full Frame'
SHORTS_RESOLUTION = (1080, 1920)
SHORTS_SCALE = 'scale=1080:1920:flags=lanczos,setsar=1'
FORMATS = {'Original': None, FULL_FRAME_FORMAT: None, '16:9 Landscape': (16, 9),
           '9:16 Vertical': (9, 16), SHORTS_FORMAT: (9, 16),
           '1:1 Square': (1, 1)}
CORNERS = ('Top left', 'Top right', 'Bottom left', 'Bottom right')
SIZES = {'Small': .12, 'Medium': .18, 'Large': .25}


def full_frame_geometry(media):
    """Chroma-safe fitted picture bounds on the portrait canvas (also for UI)."""
    width, height = (media.width+1)//2*2, (media.height+1)//2*2
    scale = min(1080/width, 1920/height)
    fitted_w, fitted_h = int(width*scale)//2*2, int(height*scale)//2*2
    return (1080-fitted_w)//4*2, (1920-fitted_h)//4*2, fitted_w, fitted_h


@dataclass(frozen=True)
class Crop:
    x: int
    y: int
    width: int
    height: int

    def validate(self, media):
        values = (self.x, self.y, self.width, self.height)
        if any(type(v) is not int for v in values):
            raise ValueError('Crop dimensions must be whole pixels.')
        if self.width < 2 or self.height < 2 or any(v % 2 for v in values):
            raise ValueError('Crop dimensions and position must use even pixels.')
        if self.x < 0 or self.y < 0 or self.x + self.width > media.width or self.y + self.height > media.height:
            raise ValueError('Keep the crop inside your video.')

    def moved(self, media, x, y):
        self.validate(media)
        if not all(math.isfinite(v) for v in (x, y)):
            raise ValueError('Choose a valid crop position.')
        def clamp(value, limit):
            return min(limit // 2 * 2, max(0, round(value / 2) * 2))
        return replace(self, x=clamp(x, media.width-self.width),
                       y=clamp(y, media.height-self.height))

    def resized(self, media, corner, x, y):
        """Resize from one corner, locking ratio and anchoring the opposite corner.

        The smaller of width/height drives the minimum useful crop size. Mouse
        movement in the dominant axis decides the size, so horizontal-only and
        vertical-only drags both work. Chroma-safe even source pixels throughout.
        """
        self.validate(media)
        if corner not in ('nw', 'ne', 'sw', 'se'):
            raise ValueError('Choose a valid crop resize handle.')
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y)):
            raise ValueError('Choose a valid crop size.')
        gcd = math.gcd(self.width, self.height)
        unit_w, unit_h = self.width // gcd * 2, self.height // gcd * 2
        west, north = 'w' in corner, 'n' in corner
        anchor_x = self.x + (self.width if west else 0)
        anchor_y = self.y + (self.height if north else 0)
        raw_w = (anchor_x-x) if west else (x-anchor_x)
        raw_h = (anchor_y-y) if north else (y-anchor_y)
        current = self.width / unit_w
        # Choose the dimension changed most, not the larger physical dimension.
        by_width, by_height = raw_w / unit_w, raw_h / unit_h
        requested = by_width if abs(by_width-current) >= abs(by_height-current) else by_height
        limit_w = anchor_x if west else media.width-anchor_x
        limit_h = anchor_y if north else media.height-anchor_y
        maximum = min(limit_w // unit_w, limit_h // unit_h)
        if maximum < 1:
            raise ValueError('The crop cannot fit inside your video.')
        minimum = min(maximum, max(1, math.ceil(64 / min(unit_w, unit_h))))
        units = min(maximum, max(minimum, round(requested)))
        width, height = units*unit_w, units*unit_h
        candidate = Crop(anchor_x-width if west else anchor_x,
                         anchor_y-height if north else anchor_y, width, height)
        candidate.validate(media)
        return candidate


def centered_crop(media, preset):
    media.validate()
    if preset not in FORMATS:
        raise ValueError('Choose Original, Landscape, Vertical, YouTube Shorts, or Square.')
    ratio = FORMATS[preset]
    if ratio is None:
        return None
    # Exact aspect ratio, even dimensions, no upscaling or stretching.
    unit_w, unit_h = ratio[0] * 2, ratio[1] * 2
    multiple = min(media.width // unit_w, media.height // unit_h)
    if multiple < 1:
        raise ValueError('This video is too small for that format. Choose Original.')
    width, height = unit_w * multiple, unit_h * multiple
    return Crop((media.width-width)//4*2, (media.height-height)//4*2, width, height)


@dataclass(frozen=True)
class Branding:
    enabled: bool = False
    position: str = 'Bottom right'
    size: str = 'Small'

    def validate(self):
        if type(self.enabled) is not bool or self.position not in CORNERS or self.size not in SIZES:
            raise ValueError('Choose a valid watermark corner and size.')


def watermark_geometry(width, height, branding):
    """Square Pulse asset sized relative to the shorter output edge."""
    branding.validate()
    edge = min(width, height)
    size = max(1, round(edge * SIZES[branding.size]))
    margin = min(max(1, round(edge * .025)), max(0, (edge-size)//2))
    x = margin if 'left' in branding.position else width-size-margin
    y = margin if 'Top' in branding.position else height-size-margin
    return x, y, size


@dataclass(frozen=True)
class EditOptions:
    preset: str = 'Original'
    crop: Crop | None = None
    branding: Branding = Branding()
    text: TextOverlay = TextOverlay()
    privacy: Privacy = Privacy()
    music: Music = Music()
    zoom: Zoom = Zoom()
    speed: float = 1.0
    fade: Fade = Fade()
    crop_motion: CropMotion = CropMotion()
    sounds: tuple = ()
    narration: object | None = None
    overlays: tuple = ()
    comedy_bands: tuple | None = None
    media_clips: tuple = ()
    commentary_clips: tuple = ()
    sequence: tuple = ()
    overlay_anchor: str = 'clips'

    def validate(self, media):
        if self.sequence:
            from .sequence import validate_sequence
            validate_sequence(self.sequence)
        if any(c.framing is not None for c in self.sequence):
            if not isinstance(self.crop,Crop):
                raise ValueError('Choose a crop format for individual clip framing.')
            if self.crop_motion.keyframes:
                raise ValueError('Clear moving crop keys before editing individual clip framing.')
            if self.privacy.masks:
                raise ValueError('Privacy masks cannot safely follow independent clip framing.')
            for clip in self.sequence:
                if clip.framing is not None:
                    if not isinstance(clip.framing, Crop):
                        raise ValueError('Invalid clip framing.')
                    clip.framing.validate(media)
                    if clip.framing.width*self.crop.height != clip.framing.height*self.crop.width:
                        raise ValueError('Keep the clip crop at the selected aspect ratio.')
        if self.overlay_anchor not in ('clips','project'):
            raise ValueError('Choose clip-attached or project-time overlays.')
        from .reactions import validate_cues
        validate_cues(self.sounds, self.overlays)
        from .imported_media import validate_clips
        validate_clips(self.media_clips)
        from .commentary import validate_commentary
        validate_commentary(self.commentary_clips)
        if self.narration is not None:
            from .narration import Narration
            if not isinstance(self.narration, Narration):
                raise ValueError('Choose a valid saved narration clip.')
            self.narration.validate()
        expected = centered_crop(media, self.preset)
        self.branding.validate()
        self.text.validate()
        self.privacy.validate(media)
        self.music.validate()
        self.zoom.validate()
        validate_speed(self.speed)
        self.fade.validate()
        bands = self.bands(media)
        if bands:
            from .comedy_layout import fit_caption
            from .typography import CaptionStyle
            if self.preset != FULL_FRAME_FORMAT and not (self.preset == 'Original' and
                    (media.width,media.height) == SHORTS_RESOLUTION):
                raise ValueError('Comedy Layout requires Full Frame Shorts or an assembled portrait plan.')
            entries = [(c.text,c.position,c.style) for c in self.text.captions]
            if self.text.enabled:entries.append((self.text.text,self.text.position,self.text.style))
            for value,position,style in entries:
                if position not in ('Top','Bottom'):
                    raise ValueError('Use Top or Bottom captions with Comedy Layout.')
                fit_caption(value,style or CaptionStyle(font_size=104),bands[position.lower()])
        from .comedy_layout import overlay_region
        for cue in self.overlays:
            overlay_region(cue,bands,1080,1920)
        if not isinstance(self.crop_motion, CropMotion):
            raise ValueError('Choose valid crop keyframes.')
        if self.crop_motion.keyframes:
            if self.preset != SHORTS_FORMAT:
                raise ValueError('Crop keyframes are available in YouTube Shorts format.')
            # A source-anchored privacy mask could conceal the wrong area once
            # the crop moves. Reject rather than silently expose source pixels.
            if self.privacy.masks:
                raise ValueError('Clear Privacy masks before using moving crop keyframes.')
            self.crop_motion.validate(media, self.crop)
        if expected is None:
            if self.crop is not None:
                raise ValueError('Original must keep the full frame.')
        else:
            if not isinstance(self.crop, Crop):
                raise ValueError('Choose a crop for this format.')
            self.crop.validate(media)
            ratio = FORMATS[self.preset]
            if (self.crop.width * ratio[1] != self.crop.height * ratio[0] or
                    self.crop.width > expected.width or self.crop.height > expected.height):
                raise ValueError('Keep the crop inside the frame and at the selected aspect ratio.')

        if self.text.enabled:
            width, height = self.output_size_unchecked(media)
            if self.text.style is None:
                text_geometry(width, height, self.text)
            else:
                from .typography import caption_layout
                caption_layout(width,height,self.text.text,self.text.style)
        for caption in self.text.captions:
            if caption.end > media.duration + .0005:
                raise ValueError('Keep captions inside the source video.')
            width, height = self.output_size_unchecked(media)
            if caption.style is not None:
                from .typography import caption_layout
                caption_layout(width,height,caption.text,caption.style)
                continue
            text_geometry(width, height, TextOverlay(True, caption.text, self.text.size,
                          caption.position, safe_area=self.text.safe_area))

    def output_size_unchecked(self, media):
        if self.preset == FULL_FRAME_FORMAT:
            return SHORTS_RESOLUTION
        return (self.crop.width, self.crop.height) if self.crop else (media.width, media.height)

    def with_format(self, media, preset):
        if self.comedy_bands and preset != FULL_FRAME_FORMAT and any(c.zone!='canvas' for c in self.overlays):
            raise ValueError('Move band overlays to Canvas before changing away from Comedy Layout.')
        return replace(self, preset=preset, crop=centered_crop(media, preset), crop_motion=CropMotion(),
                       comedy_bands=self.comedy_bands if preset==FULL_FRAME_FORMAT else None,
                       sequence=tuple(replace(c,framing=None) for c in self.sequence))

    def bands(self, media):
        if self.comedy_bands is None:
            return None
        from .comedy_layout import regions
        return regions(self.comedy_bands)

    def crop_at(self, media, source_time):
        """Preview and source-coordinate editing share one sampled crop."""
        self.validate(media)
        if self.sequence:
            from .sequence import locate
            clip,_=locate(self.sequence,source_time)
            if clip.framing is not None:
                return clip.framing
        return self.crop_motion.sample(media, self.crop, source_time)

    @property
    def independently_framed(self):
        return any(c.framing is not None for c in self.sequence)

    def with_clip_crop(self, media, source_time, crop):
        """Edit only the clip containing the playhead, retaining the output canvas."""
        from .sequence import locate
        clip,_=locate(self.sequence,source_time)
        proposed=replace(self,sequence=tuple(replace(c,framing=crop) if c.id==clip.id else c
                                              for c in self.sequence))
        proposed.validate(media)
        return proposed

    def output_size(self, media):
        self.validate(media)
        if self.preset == FULL_FRAME_FORMAT:
            return SHORTS_RESOLUTION
        if self.crop:
            return self.crop.width, self.crop.height
        return (media.width+1)//2*2, (media.height+1)//2*2

    def encoded_size(self, media):
        """Final encoded dimensions; output_size is the pre-resize editing canvas."""
        self.validate(media)
        return SHORTS_RESOLUTION if self.preset in (SHORTS_FORMAT, FULL_FRAME_FORMAT) else self.output_size(media)

    def output_duration(self, source_duration):
        return output_duration(source_duration, self.speed)


def video_filters(media, edits, asset=None, text_resources=None, duration=None, preview_time=None, input_label='0:v:0', trim=None, cuts=None, source_position=None, skip_crop=False, clock_offset=0, source_offset=None):
    """Shared visual order; preview_time samples output time without retiming a still."""
    edits.validate(media)
    trim = trim or TrimRange(0, media.duration)
    filters = []
    if edits.crop and not skip_crop:
        c = edits.crop
        if edits.crop_motion.keyframes:
            if source_position is None:
                filters.append(motion_crop_filter(c, edits.crop_motion, time_offset=trim.start if source_offset is None else source_offset))
            else:
                # A still preview is sought at absolute source time; rendering
                # the sampled crop is identical to the export on this frame.
                sampled = edits.crop_motion.sample(media, c, source_position)
                filters.append(f'crop={c.width}:{c.height}:{sampled.x}:{sampled.y}')
        else:
            filters.append(f'crop={c.width}:{c.height}:{c.x}:{c.y}')
    filters.append('pad=ceil(iw/2)*2:ceil(ih/2)*2')
    if clock_offset:
        filters.append(f'setpts=PTS+{clock_offset:.9f}/TB')
    base = ','.join(filters)
    privacy = []
    for mask in edits.privacy.masks:
        rect = output_mask(mask.rect, media, edits.crop)
        intervals = mask_intervals(mask, trim, cuts)
        if not rect or (source_position is None and not intervals):
            continue
        if source_position is not None:
            if not mask.active(source_position):
                continue
            enable = None
        else:
            enable = '+'.join(f'gte(t,{r.start:.9f})*lt(t,{r.end:.9f})' for r in intervals)
        privacy.append((mask, rect, enable))
    timed = duration is not None and (
        edits.speed != 1.0 or edits.fade.fade_in or edits.fade.fade_out
    )
    full_frame = ('scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,'
                  'pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x101820,setsar=1')
    if not (privacy or edits.zoom.enabled or edits.text.visible or edits.branding.enabled or timed):
        if edits.preset == FULL_FRAME_FORMAT:
            return base + ',' + full_frame, False
        # A fixed Shorts export size is optional; other formats retain source pixels.
        return (base + ',' + SHORTS_SCALE if edits.preset == SHORTS_FORMAT else base), False

    graph = [f'[{input_label}]{base}[base]']
    current = 'base'
    for index, (mask, rect, enable) in enumerate(privacy):
        label = f'private{index}'
        graph.extend(privacy_filters(rect, mask.mode, current, label, enable))
        current = label

    zoom = zoom_filter(media, edits.crop, edits.zoom, edits.speed, duration, preview_time, clock_offset)
    if zoom:
        graph.append(f'[{current}]{zoom}[zoomed]')
        current = 'zoomed'

    # Fit the entire picture before output-space titles, captions and branding.
    if edits.preset == FULL_FRAME_FORMAT:
        graph.append(f'[{current}]{full_frame}[fullframe]')
        current = 'fullframe'

    width, height = edits.output_size(media)
    if edits.text.visible and not (edits.media_clips or edits.overlays):
        graph.append(f'[{current}]{text_filter(width, height, edits.text, text_resources, trim, cuts, source_position, edits.bands(media))}[text]')
        current = 'text'

    if edits.branding.enabled:
        if asset is None or not Path(asset).is_file():
            raise ValueError('Pulse branding asset is missing. Turn branding off or reinstall Pulse Capture.')
        x, y, size = watermark_geometry(width, height, edits.branding)
        graph.extend([
            f'[1:v:0]scale={size}:{size},format=rgba,colorchannelmixer=aa=0.82[wm]',
            f'[{current}][wm]overlay={x}:{y}:eof_action=repeat:shortest=0:format=auto[brand]'
        ])
        current = 'brand'

    sample_fade = preview_time is not None and (edits.fade.fade_in or edits.fade.fade_out)
    if duration is not None and (preview_time is None or sample_fade):
        if preview_time is not None:
            graph.append(f'[{current}]setpts={max(0, preview_time):.9f}/TB[instant]')
            current = 'instant'
        elif edits.speed != 1.0:
            graph.append(f'[{current}]setpts=PTS/{edits.speed:g}[speed]')
            current = 'speed'
        out_duration = edits.output_duration(duration)
        fade = fade_seconds(out_duration)
        fades = []
        if edits.fade.fade_in:
            fades.append(f'fade=t=in:st=0:d={fade:.6f}')
        if edits.fade.fade_out:
            fades.append(f'fade=t=out:st={max(0, out_duration-fade):.6f}:d={fade:.6f}')
        if fades:
            graph.append(f'[{current}]{",".join(fades)}[faded]')
            current = 'faded'

    # Resize only after privacy, zoom, text and watermark so their source-space
    # positions and sizes stay correct when a landscape clip becomes a Short.
    if edits.preset == SHORTS_FORMAT:
        graph.append(f'[{current}]{SHORTS_SCALE}[shorts]')
        current = 'shorts'

    tail = 'setpts=PTS-STARTPTS' if sample_fade else 'null'
    graph.append(f'[{current}]{tail}[v]')
    return ';'.join(graph), True


def foreground_text(media, edits, resources, trim, cuts, position=None):
    """Draw captions last, restoring the kept-source clock for timed cues."""
    if not edits.text.visible or not (edits.media_clips or edits.overlays):
        return ''
    width,height=edits.encoded_size(media)
    draw=text_filter(width,height,edits.text,resources,trim,cuts,position,edits.bands(media))
    if position is None and edits.speed!=1:
        return f'setpts=PTS*{edits.speed:.9f},{draw},setpts=PTS/{edits.speed:.9f}'
    return draw
