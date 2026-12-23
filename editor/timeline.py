"""Trim, removed sections, draft cut markers, and a separate playhead."""
import tkinter as tk
from ui import theme as t
from .models import TrimRange, format_time
from .timeline_alignment import block_edges, align_interval, nearest


class Timeline(tk.Canvas):
    """Source-clock trim row and output-clock draggable visual/audio tracks."""

    MOVEABLE = frozenset(('source', 'caption', 'overlay', 'sound', 'media', 'commentary', 'music', 'narration'))
    DELETABLE = frozenset(('source', 'caption', 'overlay', 'sound', 'media', 'commentary', 'music', 'narration', 'crop_key', 'zoom'))
    TRACK_TOP = 68
    TRACK_HEIGHT = 24
    TRACK_LABELS = ('VIDEO', 'MEDIA', 'CAPTIONS', 'EMOJIS / GIFS', 'SFX', 'VOICE', 'MUSIC', 'MOTION')

    def __init__(self, parent, on_seek, on_trim, on_clip_begin=None,
                 on_clip_change=None, on_clip_end=None, on_clip_delete=None):
        super().__init__(parent, height=273, bg=t.BG, highlightthickness=0, cursor='hand2')
        self.on_seek, self.on_trim = on_seek, on_trim
        self.on_clip_begin = on_clip_begin
        self.on_clip_change = on_clip_change
        self.on_clip_end = on_clip_end
        self.on_clip_delete = on_clip_delete
        self.selected_key = None
        self._delete_menu = tk.Menu(self, tearoff=0)
        self._delete_menu.add_command(label='Cut here', command=self.cut_selected)
        self._delete_menu.add_command(label='Delete from timeline', command=self.delete_selected)
        self.clip_blocks = ()
        self.output_duration = 0.0
        self.clip_drag = None
        self.alignment = None
        self.alignment_edges = ()
        self.on_trim_edges = None
        self.view_start = 0.0
        self.view_span = 0.0
        self.media = self.trim = None
        self.cuts = None
        self.privacy = None
        self.cut_draft = (None, None)
        self.crop_keyframes = ()
        self.reaction_markers = ()
        self.position = 0
        self.enabled = True
        self.drag = None
        self.bind('<Configure>', lambda _: self.draw())
        self.bind('<Button-1>', self.begin)
        self.bind('<B1-Motion>', self.move)
        self.bind('<ButtonRelease-1>', self.release)
        self.bind('<MouseWheel>', self.zoom_wheel)
        self.bind('<Button-3>', self.right_click)
        self.bind('<Delete>', self.delete_selected)
        self.bind('<BackSpace>', self.delete_selected)
        self.bind('<Escape>', self.clear_selection)

    def x(self, seconds):
        return 14 + seconds / self.media.duration * max(1, self.winfo_width() - 28)

    def seconds(self, x):
        return max(0, min(self.media.duration, (x - 14) / max(1, self.winfo_width() - 28) * self.media.duration))

    def visible_span(self):
        if not self.output_duration:return 1.0
        return min(self.output_duration,self.view_span or self.output_duration)

    def block_x(self, seconds):
        return 14 + (seconds-self.view_start) / self.visible_span() * max(1, self.winfo_width()-28)

    def block_seconds(self, x, clamp=True):
        value=self.view_start+(x-14)/max(1,self.winfo_width()-28)*self.visible_span()
        return max(0,min(self.output_duration,value)) if clamp else value

    def zoom_wheel(self,event):
        if not self.media or self.output_duration<=0:return
        old=self.visible_span()
        factor=.75 if event.delta>0 else 1/.75
        minimum=min(self.output_duration,2.0)
        updated=max(minimum,min(self.output_duration,old*factor))
        centre=self.block_seconds(event.x)
        ratio=max(0,min(1,(event.x-14)/max(1,self.winfo_width()-28)))
        self.view_start=max(0,min(self.output_duration-updated,centre-ratio*updated))
        self.view_span=updated
        self.draw()
        if hasattr(self,'on_select'):self.on_select()
        return 'break' 

    def block_at(self, x, y, allowed=None):
        """Hit-test only drawn blocks, never the source video/cut controls.

        Prefer a short motion keyframe over an overlapping whole-clip zoom bar.
        """
        if not self.media or self.output_duration <= 0:
            return None
        track = int((y-self.TRACK_TOP)//self.TRACK_HEIGHT)
        if track < 0 or track >= len(self.TRACK_LABELS):
            return None
        if not (14 <= x <= self.winfo_width()-14):
            return None
        choices = []
        for order, block in enumerate(self.clip_blocks):
            if block.track != track or (allowed is not None and block.kind not in allowed):
                continue
            if block.end < self.view_start or block.start > self.view_start+self.visible_span():
                continue
            left = max(14, self.block_x(block.start))
            right = max(left+4, min(self.winfo_width()-14, self.block_x(block.end)))
            if left-4 <= x <= right+4:
                choices.append((block.end-block.start, -order, block))
        return min(choices, default=(None, None, None), key=lambda v:(v[0], v[1]))[2]

    def block_hit(self, x, y):
        block = self.block_at(x, y, self.MOVEABLE)
        if block is None:
            return None
        left, right = self.block_x(block.start), self.block_x(block.end)
        edge = min(9, max(4, (right-left)/4))
        mode = ('left' if x <= left+edge else
                'right' if x >= right-edge else 'move')
        return block, mode

    def clear_selection(self, _event=None):
        if self.selected_key is not None:
            self.selected_key = None
            self.draw()
        return 'break'

    def right_click(self, event):
        if not self.enabled:
            return 'break'
        block = self.block_at(event.x, event.y, self.DELETABLE)
        if block is None:
            return 'break'
        self.selected_key = block.key
        if hasattr(self,'on_output_seek'):self.on_output_seek(self.block_seconds(event.x))
        self.focus_set()
        self.draw()
        try:
            self._delete_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._delete_menu.grab_release()
        return 'break'

    def cut_selected(self):
        if self.enabled and getattr(self,'on_cut',None):
            self.on_cut()
        return 'break'

    def delete_selected(self, _event=None):
        if not self.enabled or self.on_clip_delete is None:
            return 'break'
        key = self.selected_key
        if key is not None and any(block.key == key and block.kind in self.DELETABLE
                                   for block in self.clip_blocks):
            self.on_clip_delete(key)
        return 'break'

    def draw(self):
        self.delete('all')
        if not self.media:
            return
        if self.selected_key is not None and not any(
                block.key == self.selected_key and block.kind in self.DELETABLE
                for block in self.clip_blocks):
            self.selected_key = None
        right = self.winfo_width() - 14
        self.create_rectangle(14, 12, right, 36, fill=t.CONTROL, outline='')
        start, end = self.x(self.trim.start), self.x(self.trim.end)
        self.create_rectangle(start, 12, end, 36, fill='#17464f', outline=t.CYAN)

        if self.cuts:
            for cut in self.cuts.visible_ranges(self.trim):
                left, cut_right = self.x(cut.start), self.x(cut.end)
                self.create_rectangle(left, 12, cut_right, 36, fill='#4b2028',
                                      outline=t.RED, width=1, tags='cut')
                if cut_right-left > 32:
                    self.create_text((left+cut_right)/2, 24, text='CUT', fill=t.TEXT,
                                     font=(t.FONT, -9, 'bold'), tags='cut')

        if self.privacy:
            for mask in self.privacy.masks:
                self.create_line(self.x(mask.start), 46, self.x(mask.end), 46,
                                 fill=t.CYAN, width=2, tags='privacy-range')

        # Cyan diamonds mark source-time crop keys; click their position
        # to seek, then reposition the cyan crop frame.
        for key in self.crop_keyframes:
            if self.trim.start <= key.time <= self.trim.end:
                mark = self.x(key.time)
                self.create_polygon(mark, 41, mark+5, 46, mark, 51, mark-5, 46,
                                    fill=t.CYAN, outline=t.BG, tags='crop-keyframe')

        for seconds, label in self.reaction_markers:
            mark = self.x(seconds)
            self.create_line(mark, 12, mark, 38, fill='#ffd83d', width=2, tags='reaction-cue')
            self.create_text(mark, 43, text=label, fill='#ffd83d', font=(t.FONT, -8, 'bold'), tags='reaction-cue')

        # Output-time tracks have their own time scale (speed and removed cuts).
        # Keep the source-time trim handles above, unchanged.
        if self.output_duration > 0:
            right=max(15,self.winfo_width()-14)
            for track,label in enumerate(self.TRACK_LABELS):
                top=self.TRACK_TOP+track*self.TRACK_HEIGHT
                self.create_rectangle(14,top,right,top+self.TRACK_HEIGHT-1,
                                      fill=('#111e28' if track%2==0 else '#172430'),outline='')
                self.create_text(18,top+3,anchor='nw',text=label,fill='#667b89',
                                 font=(t.FONT,-8,'bold'))
            for block in self.clip_blocks:
                if not 0 <= block.track < len(self.TRACK_LABELS):continue
                if block.end < self.view_start or block.start > self.view_start+self.visible_span():continue
                a=max(14,self.block_x(block.start));b=min(right,self.block_x(block.end))
                y=self.TRACK_TOP+block.track*self.TRACK_HEIGHT
                if b-a < 4:b=a+4
                editable=block.kind in self.MOVEABLE
                selected=block.key==self.selected_key
                fill=('#185e70' if editable else '#344653')
                matched = self.alignment is not None and block.key == self.alignment.key
                stroke=('#ff5ca8' if matched else t.CYAN if selected else '#60e2ff' if editable else '#526474')
                self.create_rectangle(a,y+2,b,y+21,fill=fill,outline=stroke,
                                      width=2 if selected or matched else 1)
                if editable:
                    self.create_line(a+4,y+5,a+4,y+18,fill='#8aebff',width=2)
                    self.create_line(b-4,y+5,b-4,y+18,fill='#8aebff',width=2)
                if b-a > 40:
                    text=block.label[:max(1,int((b-a-13)/7))]
                    self.create_text(a+9,y+11,text=text,anchor='w',fill='#f0fbff',
                                     font=(t.FONT,-9,'bold'))
        draft_start, draft_end = self.cut_draft
        for value, label in ((draft_start, 'S'), (draft_end, 'E')):
            if value is not None:
                point = self.x(value)
                self.create_line(point, 7, point, 41, fill=t.RED, width=2, dash=(3, 2), tags='cut-draft')
                self.create_text(point, 5, text=label, anchor='s', fill=t.RED,
                                 font=(t.FONT, -9, 'bold'), tags='cut-draft')

        for point in (start, end):
            self.create_rectangle(point-5, 8, point+5, 40, fill=t.CYAN, outline='')
            self.create_line(point, 18, point, 30, fill=t.BG, width=2)
        point = self.x(self.position)
        self.create_line(point, 5, point, 43, fill=t.TEXT, width=2, tags='playhead-line')
        self.create_polygon(point-5, 2, point+5, 2, point, 8, fill=t.TEXT, tags='playhead-head')
        self.create_text(14, 55, text='0:00', anchor='w', fill=t.MUTED, font=(t.MONO, -11))
        self.create_text(right, 55, text=format_time(self.media.duration), anchor='e', fill=t.MUTED, font=(t.MONO, -11))
        self.draw_output_playhead()
        self.draw_alignment()

    def draw_output_playhead(self):
        self.delete('output-playhead')
        if not self.media or not self.output_duration:return
        elapsed=self.cuts.source_elapsed(self.position,self.trim) if self.cuts else max(0,self.position-self.trim.start)
        point=self.block_x(elapsed/getattr(self,'output_speed',1))
        if 14<=point<=self.winfo_width()-14:
            self.create_line(point,self.TRACK_TOP-4,point,self.TRACK_TOP+len(self.TRACK_LABELS)*self.TRACK_HEIGHT-2,
                             fill=t.TEXT,width=1,tags='output-playhead')

    def draw_alignment(self):
        self.delete('alignment')
        edge = self.alignment
        if edge is None or not self.media:
            return
        colour = '#ff5ca8'
        if self.drag in ('start', 'end'):
            handle = self.x(edge.time)
            self.create_line(handle, 6, handle, 43, fill=colour, width=3, tags='alignment')
            value = edge.output
            if value is None:
                speed = getattr(self, 'output_speed', 1)
                value = self.cuts.source_elapsed(edge.time, self.trim)/speed if self.cuts else 0
        else:
            value = edge.time
        point = self.block_x(value)
        if 14 <= point <= self.winfo_width()-14:
            for block in self.clip_blocks:
                if block.key == self.selected_key or not 0<=block.track<len(self.TRACK_LABELS):continue
                if any(abs(at-value)<1e-6 for at in (block.start,block.end)):
                    y=self.TRACK_TOP+block.track*self.TRACK_HEIGHT
                    self.create_line(point,y+2,point,y+21,fill=colour,width=4,tags='alignment')
            self.create_line(point, self.TRACK_TOP-4, point,
                             self.TRACK_TOP+len(self.TRACK_LABELS)*self.TRACK_HEIGHT-2,
                             fill=colour, width=2, tags='alignment')
            label=edge.label.replace(chr(10),' / ')[:26]
            message = f'{format_time(value)} · {label} {edge.side}'
            right = self.winfo_width()-14
            self.create_text(min(right-4,max(18,point+7)),self.TRACK_TOP-8,
                             text=message,anchor='se' if point>right/2 else 'sw',
                             fill=colour,font=(t.FONT,-10,'bold'),tags='alignment')


    def move_playhead(self, position):
        self.position=position
        if not self.media:return
        point=self.x(position)
        self.coords('playhead-line',point,5,point,43)
        self.coords('playhead-head',point-5,2,point+5,2,point,8)
        self.draw_output_playhead()

    def release(self, _event):
        self.alignment = None
        self.alignment_edges = ()
        if self.clip_drag is not None:
            key=self.clip_drag[0]
            self.clip_drag = None
            if self.on_clip_end:
                self.on_clip_end()
            if key[0]!='source' and not getattr(self,'clip_moved',False) and hasattr(self,'on_output_seek'):
                self.on_output_seek(self.clip_click_time)
        self.drag = None
        self.draw()

    def begin(self, event):
        if not self.media or not self.enabled:
            return
        self.alignment = None
        self.alignment_edges = ()
        selected=self.block_at(event.x,event.y,self.DELETABLE)
        self.selected_key=selected.key if selected else None
        if selected is not None:
            self.focus_set()
        self.draw()
        if hasattr(self,'on_select'):self.on_select()
        hit=self.block_hit(event.x,event.y)
        if hit is not None:
            block, mode=hit
            self.clip_drag=(block.key,mode,block.start,block.end,
                            block.start if mode=='left' else
                            block.end if mode=='right' else self.block_seconds(event.x))
            self.drag='clip'
            self.clip_moved=False
            self.clip_click_time=self.block_seconds(event.x)
            if block.kind=='source':
                self.source_click_time=self.block_seconds(event.x)
                # Use the actual pointer for edge drags as well as body drags.
                self.clip_drag=(block.key,mode,block.start,block.end,self.source_click_time)
            self.alignment_edges = block_edges(self.clip_blocks, block.key)
            if self.on_clip_begin:self.on_clip_begin(block.key)
            return
        if selected is not None:
            # Non-movable items also seek on click.
            if hasattr(self,'on_output_seek'):self.on_output_seek(self.block_seconds(event.x))
            return
        if event.y >= self.TRACK_TOP:
            # Clicking an empty track seeks on the output clock.
            self.drag = 'output_seek'
            self.move(event)
            return
        distances = {'start': abs(event.x-self.x(self.trim.start)), 'end': abs(event.x-self.x(self.trim.end))}
        nearest = min(distances, key=distances.get)
        self.drag = nearest if distances[nearest] <= 13 else 'seek'
        if self.drag in ('start','end') and self.on_trim_edges:
            self.alignment_edges = self.on_trim_edges(self.drag)
        self.move(event)

    def move(self, event):
        if not self.drag or not self.enabled:
            return
        if self.drag=='clip':
            if self.clip_drag is None or self.on_clip_change is None:return
            key,mode,start,end,anchor=self.clip_drag
            self.clip_moved=True
            delta=self.block_seconds(event.x)-anchor
            if key[0]=='source':
                # Source blocks ripple; preserve the actual pointer even when
                # moving a long clip or extending past the project boundary.
                minimum=max(.001,1/max(1,self.media.fps))/getattr(self,'output_speed',1)
                if mode=='move':
                    left=start+delta;right=end+delta
                    self.alignment=None
                else:
                    delta=self.block_seconds(event.x,clamp=False)-anchor
                    left=min(end-minimum,start+delta) if mode=='left' else start
                    right=max(start+minimum,end+delta) if mode=='right' else end
                    tolerance=7*self.visible_span()/max(1,self.winfo_width()-28)
                    targets=() if getattr(event,'state',0)&1 else self.alignment_edges
                    # Snap the moving edge, not the whole ripple clip.
                    edge=nearest(left if mode=='left' else right,targets,tolerance,
                                 -float('inf') if mode=='left' else left+minimum,
                                 right-minimum if mode=='left' else float('inf'))
                    if edge:
                        if mode=='left':left=edge.time
                        else:right=edge.time
                    self.alignment=edge
                self.on_clip_change(key,left,right)
                self.draw_alignment()
                return
            minimum=max(0.001,1/max(1,self.media.fps))
            if mode=='move':
                duration=end-start
                if key[0] in ('music','narration'):
                    new_start=max(0,min(self.output_duration-minimum,start+delta))
                    left,right=new_start,min(self.output_duration,new_start+duration)
                else:
                    new_start=max(0,min(self.output_duration-duration,start+delta))
                    left,right=new_start,new_start+duration
            elif mode=='left':
                left=max(0,min(end-minimum,start+delta));right=end
            else:
                left=start;right=max(start+minimum,min(self.output_duration,end+delta))
            tolerance = 7 * self.visible_span() / max(1,self.winfo_width()-28)
            targets = () if getattr(event,'state',0)&1 else self.alignment_edges
            left,right,self.alignment = align_interval(left,right,mode,targets,tolerance,
                                                       self.output_duration,minimum)
            self.on_clip_change(key,left,right)
            self.draw_alignment()
            return
        if self.drag=='output_seek':
            if self.on_clip_change is not None and hasattr(self,'on_output_seek'):
                self.on_output_seek(self.block_seconds(event.x))
            return
        value = self.seconds(event.x)
        gap = min(1 / self.media.fps, self.media.duration)
        if self.drag in ('start','end'):
            low,high = ((0,self.trim.end-gap) if self.drag=='start'
                        else (self.trim.start+gap,self.media.duration))
            value = max(low,min(high,value))
            targets = () if getattr(event,'state',0)&1 else self.alignment_edges
            self.alignment = nearest(value,targets,7*self.media.duration/max(1,self.winfo_width()-28),
                                     low,high)
            if self.alignment:value=self.alignment.time
            proposed = TrimRange(value,self.trim.end) if self.drag=='start' else TrimRange(self.trim.start,value)
            self.on_trim(proposed,self.drag)
            self.draw_alignment()
        else:
            self.on_seek(value)
