"""Bundled-font ASS captions: identical layout/animation in preview and export."""
from dataclasses import dataclass
from pathlib import Path
import re
from functools import lru_cache
import textwrap
from .reactions import finite
from .caption_fonts import safe_family, stage_family

FONT_DIR = Path(__file__).resolve().parent.parent/'assets'/'fonts'
THEMES = ('Comedy Bold', 'Cinematic', 'Meme / Reaction', 'Clean News',
          'Classic', 'Pulse Neon', 'Gaming', 'YouTube Shorts', 'Minimal')
# Only known system/bundled families may appear in an ASS style.
FONT_FAMILIES = ('DejaVu Sans', 'Arial', 'Segoe UI', 'Verdana', 'Impact', 'Georgia', 'Tahoma')


@dataclass(frozen=True)
class CaptionStyle:
    theme: str = 'Comedy Bold'
    font_size: int = 88
    outline: int = 5
    shadow: int = 3
    colour: str = '#FFFFFF'
    highlight: str = ''
    highlight_colour: str = '#FFD83D'
    alignment: str = 'centre'
    animation: str = 'pop'
    band_width: float = 1
    band_y: float = .5
    font_family: str = 'DejaVu Sans'
    bold: bool = True
    background_enabled: bool = False
    background_colour: str = '#000000'
    background_opacity: float = .65
    x_offset: float = 0.0
    y_offset: float = 0.0
    italic: bool = False
    underline: bool = False
    outline_colour: str = '#000000'
    shadow_colour: str = '#000000'
    shadow_opacity: float = 1.0
    shadow_x: int = 3
    shadow_y: int = 3
    free_position: bool = False
    box_width: int = 78
    max_lines: int = 9

    def validate(self):
        if self.theme not in THEMES or self.alignment not in ('left', 'centre', 'right') or self.animation not in ('none','fade','pop','shake'):
            raise ValueError('Unsupported caption theme, alignment or animation.')
        for value, low, high in ((self.font_size,16,240),(self.outline,0,10),(self.shadow,0,10)):
            if type(value) is not int:
                raise ValueError('Caption sizes must use whole pixels.')
            finite(value,low,high,'Caption size')
        if not safe_family(self.font_family) or any(type(v) is not bool for v in (self.bold, self.italic, self.underline, self.background_enabled)):
            raise ValueError('Unsupported caption font or background setting.')
        for colour in (self.colour, self.highlight_colour, self.background_colour, self.outline_colour, self.shadow_colour):
            if type(colour) is not str or not re.fullmatch('#[0-9a-fA-F]{6}',colour):
                raise ValueError('Caption colours must be #RRGGBB.')
        if type(self.highlight) is not str or len(self.highlight)>80 or any(ord(c)<32 or c in '{}\\' for c in self.highlight):
            raise ValueError('Highlight must be a plain phrase of at most 80 characters.')
        finite(self.band_width, .3, 1, 'Caption band width')
        finite(self.band_y, 0, 1, 'Caption position within band')
        finite(self.background_opacity, 0, 1, 'Caption background opacity')
        finite(self.shadow_opacity, 0, 1, 'Caption shadow opacity')
        for value in (self.shadow_x,self.shadow_y):
            if type(value) is not int: raise ValueError('Shadow offsets must use whole pixels.')
            finite(value,-20,20,'Shadow offset')
        if type(self.free_position) is not bool or type(self.box_width) is not int or type(self.max_lines) is not int:
            raise ValueError('Invalid caption placement.')
        finite(self.box_width,20,100,'Text width')
        finite(self.max_lines,1,9,'Maximum lines')
        limit=.5 if self.free_position else .4
        finite(self.x_offset, -limit, limit, 'Caption horizontal offset')
        finite(self.y_offset, -limit, limit, 'Caption vertical offset')


def theme_style(theme):
    if theme == 'Cinematic':
        return CaptionStyle(theme,80,3,2,animation='fade')
    if theme == 'Clean News':
        return CaptionStyle(theme,76,3,2,animation='none')
    if theme == 'Meme / Reaction':
        return CaptionStyle(theme,96,6,3,animation='shake')
    if theme == 'Classic':
        return CaptionStyle(theme=theme, font_family='Arial', font_size=76,
                            outline=3, shadow=2, animation='none')
    if theme == 'Pulse Neon':
        return CaptionStyle(theme=theme, font_family='Segoe UI', font_size=96,
                            outline=5, shadow=3, colour='#27DEF5', animation='pop')
    if theme == 'Gaming':
        return CaptionStyle(theme=theme, font_family='Impact', font_size=106,
                            outline=7, shadow=3, colour='#FFFFFF', animation='pop')
    if theme == 'YouTube Shorts':
        return CaptionStyle(theme=theme, font_family='Arial', font_size=96,
                            outline=6, shadow=2, colour='#FFFFFF', animation='pop')
    if theme == 'Minimal':
        return CaptionStyle(theme=theme, font_family='Segoe UI', font_size=68,
                            outline=1, shadow=0, animation='none')
    return CaptionStyle()


def ass_colour(colour):
    return '&H'+colour[5:7]+colour[3:5]+colour[1:3]+'&'


def ass_background_colour(colour, opacity):
    """ASS AABBGGRR; alpha 0 is opaque and 255 is transparent."""
    alpha = round((1-opacity)*255)
    return f'&H{alpha:02X}{colour[5:7]}{colour[3:5]}{colour[1:3]}&'


def ass_time(value):
    cs = round(value*100)
    return f'{cs//360000}:{cs//6000%60:02}:{cs//100%60:02}.{cs%100:02}'


def literal(value):
    # ASS treats these characters as markup even when passed through a file.
    return value.replace('\\','＼').replace('{','｛').replace('}','｝')


@lru_cache(maxsize=32)
def _metrics(family,bold,italic):
    from .caption_fonts import installed_fonts,resolve_family
    files=installed_fonts().get(resolve_family(family),())
    if not files:return None
    def score(item):
        name=item[1].lower()
        return (('bold' in name)==bold)+(('italic' in name or 'oblique' in name)==italic)
    try:
        from PIL import ImageFont
        return ImageFont.truetype(max(files,key=score)[0],128)
    except (ImportError,OSError,ValueError):
        return None


@lru_cache(maxsize=4096)
def _advance(font,char):
    return font.getlength(char)/sum(font.getmetrics())


def _wrap_pixels(text,font,limit):
    lines=[]
    for paragraph in text.split('\n'):
        row=''
        used=0
        space=_advance(font,' ')
        for word in paragraph.split():
            length=sum(_advance(font,c) for c in word)
            if row and used+space+length>limit:
                lines.append(row)
                row,used='',0
            if row:
                row+=' '
                used+=space
            for char in word:
                step=_advance(font,char)
                if row and used+step>limit+1e-6:
                    lines.append(row)
                    row,used='',0
                row+=char
                used+=step
        lines.append(row)
    return lines


def caption_layout(width, height, text, style):
    style.validate()
    if style.highlight and style.highlight not in text:
        raise ValueError('Caption highlight must occur in its text.')
    factor = min(width,height)/1080
    size = max(12,round(style.font_size*factor))
    # Keep explicit breaks. Automatic wrapping may use more than three
    # rows, especially on portrait footage. Fit the block to the frame.
    usable = width*style.box_width/100
    row_limit = max(style.max_lines, text.count(chr(10))+1)
    # Preserve legacy wrapping for unchanged styles. Wider boxes use the
    # average glyph advance rather than reserving a capital letter per space.
    advance = .72 if style.box_width==78 and style.max_lines==9 else (.56 if style.bold else .51)
    font=None if advance==.72 else _metrics(style.font_family,style.bold,style.italic)
    scale=.9 if style.theme in ('Cinematic','Clean News','Minimal') else 1
    while True:
        columns = max(4,int(usable/(size*advance)))
        if font:
            lines=_wrap_pixels(text,font,usable/(size*scale))
        else:
            lines = []
            for line in text.split('\n'):
                lines.extend(textwrap.wrap(line,columns,break_long_words=True) or [''])
        if len(lines)*size*1.3 <= height*.68 and len(lines)<=row_limit:
            return size,lines
        if size<=12:
            if len(lines)*size*1.3 <= height*.9:
                return size,lines
            raise ValueError('Text exceeds the frame height. Shorten the caption.')
        size -= 1


def caption_anchor(width,height,position,style,size,lines,bands=None):
    factor=min(width,height)/1080
    align = {'left':1,'centre':2,'right':3}[style.alignment]
    x = {'left':width*.11,'centre':width*.5,'right':width*.89}[style.alignment]
    y = height*.12 if position=='Top' else height*.78 if position=='Bottom' else height*.5
    anchor = align+6 if position=='Top' else align if position=='Bottom' else align+3
    # Offsets use frame fractions, so preview and export produce the same placement.
    x = max(width*.07, min(width*.93, x+width*style.x_offset))
    y = max(height*.07, min(height*.93, y+height*style.y_offset))
    # Account for the whole text block, stroke and animation travel at frame edges.
    padding = (max(style.outline, abs(style.shadow_x), abs(style.shadow_y), 8)+8)*factor
    text_w = min(width*.8, max(len(line) for line in lines)*size*.72)
    text_h = len(lines)*size*1.3
    left = x if style.alignment == 'left' else x-text_w if style.alignment == 'right' else x-text_w/2
    top = y if position == 'Top' else y-text_h if position == 'Bottom' else y-text_h/2
    x += max(padding, min(width-padding-text_w, left))-left
    y += max(padding, min(height-padding-text_h, top))-top
    if style.free_position and not bands:
        # The pointer sets the actual centre, including at the canvas edges.
        x,y=width*(.5+style.x_offset),height*(.5+style.y_offset)
        anchor=align+3
    return x,y,anchor


def styled_filter(width, height, caption, style, resources, intervals, sample_time=None, bands=None):
    from .text_overlay import filter_path
    size, lines = caption_layout(width, height, caption.text, style)
    factor = min(width,height)/1080
    rendered = r'\N'.join(literal(line) for line in lines)
    if style.highlight:
        # Highlight each word of a phrase even when the safe-area wrap splits it.
        phrase = [literal(word) for word in style.highlight.split()]
        pattern = r'(?:\s|\\N)+'.join(re.escape(word) for word in phrase)
        rendered = re.sub(pattern, lambda match: r'{\c'+ass_colour(style.highlight_colour)+'}'+match[0]+r'{\c'+ass_colour(style.colour)+'}', rendered)
    x,y,anchor = caption_anchor(width,height,caption.position,style,size,lines,bands)
    clip = ''
    if bands:
        from .comedy_layout import fit_caption
        if caption.position not in ('Top','Bottom'):
            raise ValueError('Comedy Layout captions must use the Top or Bottom band.')
        band = bands[caption.position.lower()]
        size, lines, block_h, padding = fit_caption(caption.text, style, band, width)
        rendered = r'\N'.join(literal(line) for line in lines)
        if style.highlight:
            rendered = re.sub(pattern, lambda match: r'{\c'+ass_colour(style.highlight_colour)+'}'+match[0]+r'{\c'+ass_colour(style.colour)+'}', rendered)
        x = {'left':band.x+padding, 'centre':band.x+band.width/2,
             'right':band.x+band.width-padding}[style.alignment]
        y = band.y+padding+(band.height-2*padding-block_h)*style.band_y+block_h/2
        anchor = align+3
        clip = f'\\clip({band.x},{band.y},{band.x+band.width},{band.y+band.height})'
    font_family, font_dir = stage_family(style.font_family, resources.temp.name)
    back_colour = ass_background_colour(style.shadow_colour, style.shadow_opacity)
    border_style = 1
    weight = -1 if style.bold else 0
    header = f'''[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Pulse,{font_family},{size},{ass_colour(style.colour)},&H00FFFFFF,{ass_colour(style.outline_colour)},{back_colour},{weight},{-1 if style.italic else 0},{-1 if style.underline else 0},0,{90 if style.theme in ('Cinematic','Clean News','Minimal') else 100},100,0,0,{border_style},{style.outline*factor},{style.shadow*factor},{anchor},0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
'''
    if style.background_enabled:
        row = next(line for line in header.splitlines() if line.startswith('Style: Pulse,'))
        fields = row.split(',')
        fields[0] = 'Style: PulseBox'
        fields[3] = '&HFF000000'
        fields[5] = fields[6] = ass_background_colour(style.background_colour, style.background_opacity)
        fields[15], fields[16], fields[17] = '3', str(8*factor), '0'
        header = header.replace('[Events]', ','.join(fields)+'\n[Events]')
    events = []
    for start,end in intervals:
        tags = f'\\an{anchor}\\pos({x:.2f},{y:.2f})'+clip
        if style.shadow:
            tags += f'\\xshad{style.shadow_x*factor:g}\\yshad{style.shadow_y*factor:g}'
        if style.animation=='pop':
            tags += r'\fscx75\fscy75\t(0,120,\fscx100\fscy100)'
        elif style.animation=='fade':
            tags += r'\fad(120,120)'
        elif style.animation=='shake':
            # Bounded impact jitter, then a steady hold.
            for i in range(6):
                a,b=start+i*.025,min(end,start+(i+1)*.025)
                if a<b:
                    jitter = (-1 if i%2 else 1)*width*.006
                    events.append(f'Dialogue: 0,{ass_time(a)},{ass_time(b)},Pulse,,0,0,0,,{{\\an{anchor}\\pos({x+jitter:.2f},{y:.2f}){clip}}}{rendered}')
            start = min(end,start+.15)
        if end>start:
            events.append(f'Dialogue: 0,{ass_time(start)},{ass_time(end)},Pulse,,0,0,0,,{{{tags}}}{rendered}')
    if style.background_enabled:
        boxes = [re.sub(r'\\[xy]shad-?[\d.]+', '', event).replace('Dialogue: 0,','Dialogue: -1,',1).replace(',Pulse,',',PulseBox,',1) for event in events]
        events = boxes + events
    path = Path(resources.temp.name)/f'style-{len(list(Path(resources.temp.name).glob("style-*.ass")))}.ass'
    path.write_text(header+'\n'.join(events)+'\n', encoding='utf-8')
    draw = f'ass=filename={filter_path(path)}:fontsdir={filter_path(font_dir)}'
    if sample_time is not None:
        draw = f'setpts={sample_time:.9f}/TB,{draw},setpts=PTS-STARTPTS'
    return draw
