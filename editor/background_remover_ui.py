"""Native Quick Edit background removal, using the existing local alpha engine."""
from dataclasses import replace
from pathlib import Path
from queue import Queue, Empty
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, ttk

from ui import theme as t
from .edit_history import EditHistory, EditSnapshot
from .imported_media import create_clip, validate_clips
from .imported_media_ui import meme_library
from .timeline_edits import duration, output_time
from .sequence import locate, project_media, positions
from .media import probe_media


def cutout_edits(window, path, at, original=None):
    """Build one non-destructive insert or replacement, preserving clip settings."""
    total = duration(window)
    clips = list(window.edits.media_clips)
    if original is not None:
        index, before = original
        if index >= len(clips) or clips[index] != before:
            raise ValueError('Selected media changed while removing the background.')
        fresh = create_clip(window.backend.ffprobe,path,before.start,total,before.layout)
        if fresh.kind != before.kind:
            raise ValueError('The cutout type does not match the selected clip.')
        # Source-in, position, duration and overlay volume are retained.
        end = min(before.end,before.start+fresh.source_duration-before.source_in) if fresh.kind=='video' else before.end
        clips[index] = replace(before,path=fresh.path,end=end,source_width=fresh.source_width,
                               source_height=fresh.source_height,source_duration=fresh.source_duration,
                               has_audio=fresh.has_audio)
    else:
        clip = create_clip(window.backend.ffprobe,path,at,total,'Picture in picture')
        if clip.kind == 'video':
            clip = replace(clip,end=at+min(total-at,clip.source_duration))
        index = len(clips)
        clips.append(clip)
    validate_clips(clips,total)
    edits = replace(window.edits,media_clips=tuple(clips))
    edits.validate(window.media)
    return edits,index


def current_target(window):
    """Default to the selected overlay, selected VIDEO clip, or playhead source.

    Never ask for a file on launch; another file is an explicit alternate action.
    """
    key=window.timeline.selected_key
    idx=key[1] if key and key[0]=='media' else (
        None if key and key[0]=='source' else getattr(window.video,'selected_media_index',None))
    if idx is not None and 0<=idx<len(window.edits.media_clips):
        cue=window.edits.media_clips[idx]
        at=output_time(window.position,window)
        elapsed=max(0,min(cue.duration,at-cue.start))
        return Path(cue.path),(idx,cue),None,cue.source_in+elapsed
    clips=window.sequence_ui.clips()
    if key and key[0]=='source' and 0<=key[1]<len(clips):
        idx=key[1]
        clip,a,b=list(positions(clips))[idx]
        at=clip.start+max(0,min(clip.duration,window.position-a))
    else:
        clip,at=locate(clips,max(0,min(window.position,sum(c.duration for c in clips))))
        idx=clips.index(clip)
    return clip.media.path,None,(idx,clip),at


def cutout_ranges(window,target):
    """Map visible portions of a timeline clip back to its source clock."""
    index,clip=target
    clips=window.sequence_ui.clips()
    if not 0<=index<len(clips) or clips[index]!=clip:
        raise ValueError('Video changed. Reopen Remove BG.')
    _,start,end=list(positions(clips))[index]
    return tuple((clip.start+max(start,r.start)-start,clip.start+min(end,r.end)-start)
                 for r in window.cuts.kept_segments(window.trim)
                 if min(end,r.end)>max(start,r.start))


def replace_source_cutout(window,path,target):
    """Swap only the source reference; keep project clock and edits intact."""
    index,before=target
    clips=window.sequence_ui.clips()
    if not 0<=index<len(clips) or clips[index]!=before:
        raise ValueError('The selected video changed while removing its background.')
    fresh=probe_media(window.backend.ffprobe,path)
    if (fresh.width,fresh.height,fresh.has_audio)!=(before.media.width,before.media.height,before.media.has_audio):
        raise ValueError('The cutout does not match the source dimensions or audio.')
    if abs(fresh.duration-before.media.duration)>max(.15,2/before.media.fps):
        raise ValueError('The cutout duration does not match the source.')
    replacement=replace(before,media=fresh,cutout=True)
    replacement.validate()
    seq=clips[:index]+(replacement,)+clips[index+1:]
    edits=replace(window.edits,sequence=seq)
    media=project_media(seq,window.media)
    edits.validate(media)
    window.cuts.validate_selection(media,window.trim)
    return edits,index


class BackgroundRemoverDialog(tk.Toplevel):
    MODES = {'Chroma key':'colour','AI people':'ai','Erase areas only':'region'}

    def __init__(self, window):
        super().__init__(window)
        from tools.meme_studio import removal
        self.engine = removal
        self.window = window
        self.title('PULSE // CAPTURE — REMOVE BACKGROUND')
        self.configure(bg=t.BG)
        # A transient Tk window has no native maximise button on Windows.
        # Keep the editor as parent, but give the remover a normal title bar.
        self.resizable(True,True)
        self.geometry(f'{min(1000,self.winfo_screenwidth()-60)}x{min(740,self.winfo_screenheight()-70)}')
        self.minsize(780,540)
        self.closed=False
        self.window.auto_children.add(self)
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.path=None;self.info=None;self.original=None;self.source_target=None
        self.regions=[];self.gesture=None;self.pick=False;self.erase=False
        self.picture=None;self.bounds=None
        self.job=removal.Job();self.running=False;self.closing_job=False;self.saved=None
        self.results=Queue();self.preview_token=0;self.preview_active=False
        self.debounce=None;self.timer=None
        self.mode=tk.StringVar(value='Chroma key')
        self.colour='#00ff00'
        self.original_view=tk.BooleanVar(value=False)
        self.format=tk.StringVar(value='WebM · VP9')
        self.values={k:tk.DoubleVar(value=v) for k,v in (('tolerance',18),('softness',12),('spill',50))}
        self.time=tk.DoubleVar(value=0)
        footer=tk.Frame(self,bg=t.BG);footer.pack(side='bottom',fill='x',padx=14,pady=10)
        self.note=t.label(footer,'Adjust the background of the current video.',9,t.MUTED,wraplength=900,justify='left')
        self.note.pack(fill='x',pady=(0,5))
        self.progress=ttk.Progressbar(footer,maximum=100,mode='determinate')
        self.progress.pack(fill='x',pady=(0,6))
        self.library_only=False
        self.trim_button=t.button(footer,'SAVE TRIMMED CUTOUT',lambda:self.start(True),accent=True)
        self.apply_button=t.button(footer,'REMOVE & ADD TO VIDEO',self.start,accent=True)
        self.apply_button.pack(side='left',fill='x',expand=True)
        self.cancel_button=t.button(footer,'CLOSE',self.close)
        self.cancel_button.pack(side='right',padx=(8,0))
        top=tk.Frame(self,bg=t.BG);top.pack(fill='x',padx=14,pady=(12,4))
        self.name=t.label(top,'No media selected',11,t.TEXT,True)
        self.name.pack(side='left',fill='x',expand=True)
        self.choose_button=t.button(top,'CHOOSE ANOTHER FILE',self.choose)
        self.choose_button.pack(side='right')
        body=tk.Frame(self,bg=t.BG);body.pack(fill='both',expand=True,padx=14,pady=4)
        body.columnconfigure(0,weight=1);body.columnconfigure(1,minsize=280)
        body.rowconfigure(0,weight=1)
        left=tk.Frame(body,bg=t.BG);left.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        self.canvas=tk.Canvas(left,bg='#090e14',highlightbackground=t.LINE,highlightthickness=1)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>',self.resize_preview)
        self.canvas.bind('<Button-1>',self.pointer_down)
        self.canvas.bind('<B1-Motion>',self.pointer_move)
        self.canvas.bind('<ButtonRelease-1>',self.pointer_up)
        transport=tk.Frame(left,bg=t.BG);transport.pack(fill='x',pady=(4,0))
        self.scrub=ttk.Scale(transport,from_=0,to=1,variable=self.time,command=lambda _:self.schedule_preview())
        self.scrub.pack(side='left',fill='x',expand=True)
        self.clock=t.label(transport,'0.00 s',9,t.MUTED);self.clock.pack(side='left',padx=6)
        self.show_button=tk.Checkbutton(transport,text='Show original',variable=self.original_view,command=self.schedule_preview,
            bg=t.BG,fg=t.TEXT,selectcolor=t.CONTROL,activebackground=t.BG,activeforeground=t.TEXT)
        self.show_button.pack(side='right')
        panel_host=tk.Frame(body,bg=t.PANEL)
        panel_host.grid(row=0,column=1,sticky='nsew')
        panel_view=tk.Canvas(panel_host,bg=t.PANEL,width=280,highlightthickness=0)
        scroll=ttk.Scrollbar(panel_host,orient='vertical',command=panel_view.yview)
        scroll.pack(side='right',fill='y')
        panel_view.configure(yscrollcommand=scroll.set)
        panel_view.pack(side='left',fill='both',expand=True)
        panel=tk.Frame(panel_view,bg=t.PANEL,padx=12,pady=12)
        panel_item=panel_view.create_window(0,0,window=panel,anchor='nw')
        panel.bind('<Configure>',lambda _:panel_view.configure(scrollregion=panel_view.bbox('all')))
        panel_view.bind('<Configure>',lambda event:panel_view.itemconfigure(panel_item,width=event.width))
        t.label(panel,'REMOVE BACKGROUND',12,t.CYAN,True).pack(anchor='w')
        self.picker=ttk.Combobox(panel,textvariable=self.mode,values=tuple(self.MODES),
                                 state='readonly',width=21)
        self.picker.pack(fill='x',pady=(6,10));self.picker.bind('<<ComboboxSelected>>',self.mode_changed)
        self.key_panel=tk.Frame(panel,bg=t.PANEL);self.key_panel.pack(fill='x')
        t.label(self.key_panel,'Screen colour',10,t.TEXT).pack(anchor='w')
        row=tk.Frame(self.key_panel,bg=t.PANEL);row.pack(fill='x',pady=(3,5))
        self.swatch=tk.Button(row,bg=self.colour,activebackground=self.colour,command=self.choose_colour,width=4,relief='flat')
        self.swatch.pack(side='left')
        self.pick_button=t.button(row,'PICK FROM FRAME',self.pick_colour)
        self.pick_button.pack(side='left',fill='x',expand=True,padx=(6,0))
        self.sliders=[]
        for key,label in (('tolerance','Colour tolerance'),('softness','Edge softness'),('spill','Spill removal')):
            r=tk.Frame(self.key_panel,bg=t.PANEL);r.pack(fill='x',pady=(3,0))
            t.label(r,label,9,t.TEXT).pack(side='left')
            shown=t.label(r,f'{self.values[key].get():.0f}%',9,t.CYAN);shown.pack(side='right')
            self.values[key].trace_add('write',lambda *_,k=key,w=shown:w.configure(text=f'{self.values[k].get():.0f}%'))
            slider=ttk.Scale(self.key_panel,from_=0,to=100,variable=self.values[key],command=lambda _:self.schedule_preview())
            slider.pack(fill='x',pady=(0,5));self.sliders.append(slider)
        t.label(panel,'Erase specific areas',10,t.TEXT).pack(anchor='w',pady=(8,3))
        self.erase_button=t.button(panel,'DRAW ERASE AREA',self.draw_area)
        self.erase_button.pack(fill='x')
        region_row=tk.Frame(panel,bg=t.PANEL);region_row.pack(fill='x',pady=(4,4))
        self.undo_button=t.button(region_row,'UNDO',self.undo_area);self.undo_button.pack(side='left',fill='x',expand=True)
        self.clear_button=t.button(region_row,'CLEAR',self.clear_areas);self.clear_button.pack(side='left',fill='x',expand=True,padx=(4,0))
        t.label(panel,'Transparent video format',9,t.MUTED).pack(anchor='w',pady=(9,3))
        self.format_picker=ttk.Combobox(panel,textvariable=self.format,values=('WebM · VP9','MOV · ProRes 4444'),state='readonly')
        self.format_picker.pack(fill='x')
        t.label(panel,'Checkerboard = transparent.\nAudio is kept in the cutout.',9,t.MUTED,justify='left').pack(anchor='w',pady=(8,0))
        self.widgets=(self.trim_button,self.choose_button,self.scrub,self.show_button,self.picker,self.swatch,self.pick_button,
                      *self.sliders,self.erase_button,self.undo_button,self.clear_button,self.format_picker,self.apply_button)
        self.apply_button.configure(state='disabled')
        self.timer=self.after(75,self.poll)
        self.load_current()

    def load_current(self):
        try:
            path,original,source,at=current_target(self.window)
            self.load(path,original,source,at)
        except (ValueError,OSError) as exc:self.note.configure(text=str(exc),fg=t.RED)

    def choose(self):
        if self.closed or self.running:return
        path=filedialog.askopenfilename(parent=self,title='Choose photo or video to cut out',
                 filetypes=[('Photos and videos','*.png *.jpg *.jpeg *.webp *.mp4 *.mov *.mkv *.webm')])
        if path:self.load(Path(path))

    def load(self,path,original=None,source_target=None,initial=0):
        try:
            if source_target is None and path.suffix.lower() not in self.engine.ASSET_FORMATS:raise ValueError('Choose supported photo or video media.')
            info=self.engine.media_info(path)
        except (ValueError,OSError,RuntimeError) as exc:
            self.note.configure(text=str(exc),fg=t.RED);return
        self.path=path;self.info=info;self.original=original;self.source_target=source_target;self.regions=[];self.picture=None;self.bounds=None;self.saved=None
        self.canvas.delete('all')
        self.pick=self.erase=False
        self.original_view.set(False)
        image=info['kind']=='image'
        self.picker.configure(values=('Chroma key','Erase areas only') if image else tuple(self.MODES))
        if image and self.mode.get()=='AI people':self.mode.set('Chroma key')
        self.scrub.configure(to=max(.001,info['duration']-1/max(info['fps'],1)))
        self.scrub.state(['disabled' if image else '!disabled'])
        self.time.set(max(0,min(float(self.scrub.cget('to')),initial)) if not image else 0)
        self.name.configure(text=path.name[:68])
        self.apply_button.configure(state='normal',text='REMOVE & REPLACE VIDEO' if source_target else 'REMOVE & REPLACE OVERLAY' if original else 'REMOVE & ADD TO VIDEO')
        self.format_picker.configure(state='disabled' if image else 'readonly')
        self.note.configure(text='Current video · transparent cutout will be saved and applied here.' if source_target else 'Adjust the mask, then add or replace the overlay directly.',fg=t.MUTED)
        self.trim_button.pack_forget()
        self.apply_button.configure(bg=t.CYAN,fg=t.BG)
        if source_target and not image:
            ranges=cutout_ranges(self.window,source_target)
            if ranges and (len(ranges)>1 or ranges[0][0]>.0005 or ranges[0][1]<info['duration']-.0005):
                self.trim_button.pack(side='left',before=self.apply_button,fill='x',expand=True,padx=(0,8))
                self.apply_button.configure(text='REPLACE FULL SOURCE',bg=t.CONTROL,fg=t.TEXT)
                seconds=sum(b-a for a,b in ranges)
                self.note.configure(text=f'Save {seconds:.2f}s to the meme library at original speed. Your timeline stays unchanged.')
                if source_target[1].cutout or (path.suffix.lower() in ('.webm','.mov') and '-cutout-' in path.stem):
                    self.mode.set('Erase areas only')
        self.mode_changed()

    def settings(self,preview=False):
        mode=self.MODES[self.mode.get()]
        if preview and (self.original_view.get() or self.pick):mode='original'
        return dict(mode=mode,colour=self.colour,regions=[list(r) for r in self.regions],
                    **{key:var.get() for key,var in self.values.items()},time=self.time.get(),
                    device='auto',format='png' if self.info['kind']=='image' else ('mov' if self.format.get().startswith('MOV') else 'webm'))

    def mode_changed(self,_=None):
        # Keep controls in place rather than reflowing the panel.
        state='normal' if self.mode.get()=='Chroma key' else 'disabled'
        for widget in (self.swatch,self.pick_button):widget.configure(state=state)
        for slider in self.sliders:slider.state(['disabled' if state=='disabled' else '!disabled'])
        self.schedule_preview()

    def schedule_preview(self):
        if self.closed or not self.path or self.running:return
        self.clock.configure(text=f'{self.time.get():.2f} s')
        self.preview_token+=1
        if self.debounce:self.after_cancel(self.debounce)
        self.debounce=self.after(140,self.request_preview)

    def request_preview(self):
        self.debounce=None
        if self.closed or self.running or self.preview_active or not self.path:return
        path,data,token=self.path,self.settings(True),self.preview_token
        size=(max(2,self.canvas.winfo_width()-4),max(2,self.canvas.winfo_height()-4))
        self.preview_active=True
        def work():
            try:self.results.put((token,self.engine.preview(path,data,size=size),None))
            except Exception as exc:self.results.put((token,None,str(exc)))
        threading.Thread(target=work,daemon=True,name='Pulse cutout preview').start()

    def resize_preview(self,_=None):
        # Show the last frame immediately, then request a correctly fitted
        # frame after resizing settles. The erase coordinates stay normalised.
        self.draw()
        self.schedule_preview()

    def draw(self):
        self.canvas.delete('all')
        if self.picture is None:return
        width,height=self.canvas.winfo_width(),self.canvas.winfo_height()
        factor=max(1,-(-self.picture.width()//max(1,width-4)),-(-self.picture.height()//max(1,height-4)))
        self.display=self.picture.subsample(factor)
        w,h=self.display.width(),self.display.height()
        left,top=(width-w)//2,(height-h)//2
        self.bounds=(left,top,w,h)
        for y in range(0,h,16):
            for x in range(0,w,16):
                self.canvas.create_rectangle(left+x,top+y,left+min(w,x+16),top+min(h,y+16),
                    fill='#2d3947' if (x//16+y//16)%2 else '#495769',outline='')
        self.canvas.create_image(left,top,image=self.display,anchor='nw')
        if self.erase or self.gesture:
            for x0,y0,x1,y1 in self.regions:
                self.canvas.create_rectangle(left+x0*w,top+y0*h,left+x1*w,top+y1*h,outline=t.CYAN,width=2)

    def point(self,event):
        if not self.bounds:return None
        x,y,w,h=self.bounds
        if not x<=event.x<x+w or not y<=event.y<y+h:return None
        return (event.x-x)/w,(event.y-y)/h

    def choose_colour(self):
        result=colorchooser.askcolor(self.colour,parent=self)
        if result[1]:self.set_colour(result[1])

    def set_colour(self,colour):
        self.colour=colour;self.swatch.configure(bg=colour,activebackground=colour)
        self.pick=False;self.original_view.set(False);self.schedule_preview()

    def pick_colour(self):
        self.pick=True;self.erase=False;self.original_view.set(True);self.picture=None;self.bounds=None
        self.note.configure(text='Click the background colour on the original image.',fg=t.CYAN)
        self.schedule_preview()

    def draw_area(self):
        self.erase=True;self.pick=False
        self.note.configure(text='Drag a rectangle over the area to erase. Repeat for more areas.',fg=t.CYAN)
        self.draw()

    def undo_area(self):
        if self.regions:self.regions.pop();self.schedule_preview()
        self.draw()

    def clear_areas(self):
        self.regions=[];self.schedule_preview();self.draw()

    def pointer_down(self,event):
        if self.running:return
        point=self.point(event)
        if point is None:return
        if self.pick and self.picture is not None:
            x,y=point;w,h=self.picture.width(),self.picture.height()
            rgb=self.picture.get(min(w-1,int(x*w)),min(h-1,int(y*h)))
            self.set_colour('#%02x%02x%02x'%tuple(rgb[:3]));return
        if self.erase:
            self.gesture=point

    def pointer_move(self,event):
        if self.gesture is None or self.bounds is None:return
        left,top,w,h=self.bounds;x,y=self.gesture
        self.canvas.delete('draft')
        self.canvas.create_rectangle(left+x*w,top+y*h,max(left,min(left+w,event.x)),
              max(top,min(top+h,event.y)),outline=t.CYAN,width=2,tags='draft')

    def pointer_up(self,event):
        if self.gesture is None or self.bounds is None:return
        left,top,w,h=self.bounds;a,b=self.gesture;self.gesture=None
        c=max(0,min(1,(event.x-left)/w));d=max(0,min(1,(event.y-top)/h))
        if abs(c-a)>2/w and abs(d-b)>2/h and len(self.regions)<self.engine.MAX_REGIONS:
            self.regions.append([min(a,c),min(b,d),max(a,c),max(b,d)])
            self.original_view.set(False);self.schedule_preview()
        self.draw()

    def set_busy(self,busy):
        self.running=busy
        for widget in self.widgets:
            if isinstance(widget,ttk.Scale):widget.state(['disabled' if busy else '!disabled'])
            else:widget.configure(state='disabled' if busy else 'normal')
        if not busy:
            self.picker.configure(state='readonly')
            self.format_picker.configure(state='disabled' if self.info['kind']=='image' else 'readonly')
            self.scrub.state(['disabled' if self.info['kind']=='image' else '!disabled'])
            self.mode_changed()
        self.cancel_button.configure(text='CANCEL PROCESSING' if busy else 'CLOSE')

    def start(self,library_only=False):
        if self.running or not self.path:return
        try:
            if self.saved:
                self.insert_at=output_time(self.window.position,self.window)
                self.insert(self.saved);return
            self.library_only=library_only
            ranges=cutout_ranges(self.window,self.source_target) if library_only else None
            if library_only and not ranges:raise ValueError('No part of this clip is inside the trim.')
            if not library_only and self.mode.get()=='Erase areas only' and not self.regions:raise ValueError('Draw an erase area first.')
            at=output_time(self.window.position,self.window)
            if self.original is None and self.source_target is None and duration(self.window)-at<.02:raise ValueError('Move the playhead earlier before adding the cutout.')
            from .imported_media import MAX_CLIPS
            if self.original is None and self.source_target is None and len(self.window.edits.media_clips)>=MAX_CLIPS:raise ValueError(f'Maximum {MAX_CLIPS} media clips.')
            self.insert_at=at
            self.job.start(self.path,self.settings(),destination=meme_library(),ranges=ranges)
            self.set_busy(True)
            self.note.configure(text='Removing background locally…',fg=t.CYAN)
        except (ValueError,OSError,RuntimeError) as exc:self.note.configure(text=str(exc),fg=t.RED)

    def insert(self,path):
        w=self.window
        if w.closing or w.exporter.busy:raise ValueError('Cutout saved; wait for the current export before adding.')
        if self.source_target is not None:
            proposed,index=replace_source_cutout(w,path,self.source_target)
        else:
            proposed,index=cutout_edits(w,path,self.insert_at,self.original)
        before=EditSnapshot(w.trim,w.cuts,w.edits)
        if w.timeline_history is None or w.timeline_history.current!=before:w.timeline_history=EditHistory(before)
        w.stop_play();w.edits=proposed
        w.timeline_history.record(EditSnapshot(w.trim,w.cuts,w.edits))
        if self.source_target is not None:
            w.sequence_ui.restore_media()
            w.timeline.selected_key=('source',index)
            w.video.select_media(None,notify=False)
            w.update_trim(w.trim)
            w.request_frame()
            w.note.configure(text=f'Background removed · meme library: {Path(path).name} · Ctrl+Z to undo.',fg=t.GREEN)
            self.destroy()
            return
        w.timeline.selected_key=('media',index)
        w.update_timeline()
        if w.media_dialog and not w.media_dialog.closed:w.media_dialog.refresh(index)
        w.video.select_media(index)
        w.seek_output_time(proposed.media_clips[index].start)
        w.note.configure(text='Cutout on timeline · saved in meme library · Ctrl+Z to undo.',fg=t.GREEN)
        self.destroy()

    def poll(self):
        self.timer=None
        if self.closed:return
        try:
            token,raw,error=self.results.get_nowait();self.preview_active=False
            if token==self.preview_token and not self.running:
                if error:self.note.configure(text=error,fg=t.RED)
                else:
                    try:
                        self.picture=tk.PhotoImage(master=self,data=raw,format='png');self.draw()
                    except tk.TclError as exc:self.note.configure(text=str(exc),fg=t.RED)
            elif not self.running and not self.debounce:self.request_preview()
        except Empty:pass
        if self.running:
            with self.job.lock:state=self.job.info.copy()
            self.progress['value']=state.get('progress',0)
            status=state['state']
            if status=='running':
                self.note.configure(text=f"{state.get('phase','Processing')} · {state.get('progress',0)}%",fg=t.CYAN)
            else:
                self.set_busy(False)
                if self.closing_job:self.destroy();return
                if status=='done':
                    self.saved=meme_library()/state['name']
                    if self.library_only:
                        self.window.note.configure(text=f'Saved {self.saved.name} · Use Add Latest Cutout on your background.',fg=t.GREEN)
                        self.destroy()
                        return
                    try:self.insert(self.saved);return
                    except (ValueError,OSError) as exc:
                        self.original=None;self.source_target=None
                        self.trim_button.pack_forget()
                        self.apply_button.configure(text='ADD SAVED CUTOUT')
                        self.note.configure(text=f'Saved: {self.saved.name}. {exc}',fg=t.RED)
                else:self.note.configure(text=state.get('error','Cancelled.'),fg=t.RED if status=='error' else t.MUTED)
        self.timer=self.after(75,self.poll)

    def close(self):
        if self.running:
            self.closing_job=True;self.job.cancel()
            self.note.configure(text='Cancelling…',fg=t.MUTED)
            return
        self.destroy()

    def destroy(self):
        if self.closed:return
        self.closed=True
        for timer in (self.timer,self.debounce):
            if timer:self.after_cancel(timer)
        self.window.auto_children.discard(self)
        super().destroy()
