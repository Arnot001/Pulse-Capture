"""Whole-clip text styling uses the same controls and renderer as timed captions."""
from dataclasses import replace
import tkinter as tk
from ui import theme as t
from .style_controls import StyleControls, scrollable_styles
from .style_preview import StylePreview
from .style_preferences import save_caption_preference
from .typography import CaptionStyle
from .text_overlay import TEXT_SIZES
from .edit_history import EditHistory, EditSnapshot


class TextStyleDialog(tk.Toplevel):
    def __init__(self,window):
        super().__init__(window)
        self.window=window;self.title('Text / style');self.configure(bg=t.BG);self.resizable(True,True)
        self.closed=False;window.auto_children.add(self)
        self.geometry(f'{min(900,self.winfo_screenwidth()-60)}x{min(840,self.winfo_screenheight()-90)}')
        self.minsize(800,540)
        footer=tk.Frame(self,bg=t.BG);footer.pack(side='bottom',fill='x',padx=14,pady=10)
        self.note=t.label(footer,'Type your text, style it, then add it directly to the video.',9,t.MUTED,wraplength=820)
        self.note.pack(fill='x',pady=(0,6))
        t.button(footer,'UPDATE TEXT' if window.edits.text.enabled else 'ADD TEXT TO VIDEO',
                 self.apply_and_close,accent=True).pack(side='left',fill='x',expand=True)
        if window.edits.text.enabled:
            t.button(footer,'REMOVE TEXT',self.remove).pack(side='left',padx=(8,0))
        t.button(footer,'TIMED CAPTIONS',self.open_captions).pack(side='left',padx=(8,0))
        t.button(footer,'CANCEL',self.destroy).pack(side='right',padx=(8,0))
        body=tk.Frame(self,bg=t.BG);body.pack(fill='both',expand=True,padx=14,pady=10)
        body.columnconfigure(0,weight=2,minsize=280);body.columnconfigure(1,weight=3,minsize=440);body.rowconfigure(0,weight=1)
        left=tk.Frame(body,bg=t.BG);left.grid(row=0,column=0,sticky='nsew',padx=(0,14))
        self.preview=StylePreview(left,window,self.preview_draft);self.preview.pack(fill='both',expand=True)
        self.preview.bind('<B1-Motion>',self.drag)
        hint='Drag within the bands' if window.edits.comedy_bands else 'Drag to move · sides wrap · corners scale'
        t.label(left,hint,9,t.MUTED).pack(anchor='w',pady=4)
        self.input=tk.Text(left,height=3,wrap='word',bg=t.CONTROL,fg=t.TEXT,insertbackground=t.CYAN,undo=True)
        self.input.pack(fill='x',pady=4);self.input.insert('1.0',window.edits.text.text)
        self.preview.watch_text(self.input)
        self.position=tk.StringVar(value=window.edits.text.position)
        panel,inner=scrollable_styles(body);panel.grid(row=0,column=1,sticky='nsew')
        initial=window.edits.text.style or CaptionStyle(font_family='Segoe UI',font_size=round(TEXT_SIZES[window.edits.text.size]*1080),
            bold=False,outline=0,shadow=0,animation='none',background_enabled=True,box_width=95,max_lines=4)
        self.styles=StyleControls(inner,self.position,self.preview.refresh,initial,bool(window.edits.comedy_bands))
        self.styles.pack(fill='x')
        if not window.edits.comedy_bands:
            self.preview.edit_box(self.styles,self.input)
        self.preview.refresh();self.protocol('WM_DELETE_WINDOW',self.destroy)
        self.input.focus_set()

    def draft_text(self):
        return replace(self.window.edits.text,text=self.input.get('1.0','end-1c'),
                       position=self.position.get(),style=self.styles.read_style())

    def preview_draft(self):
        text=self.draft_text()
        text=replace(text,enabled=True,text=text.text.strip() or 'YOUR TEXT')
        return replace(self.window.edits,text=text),self.window.position

    def drag(self,event):
        point=self.preview.point(event)
        if not point:return
        x,y=point
        if self.window.edits.comedy_bands:
            zone='Top' if y<.5 else 'Bottom';self.position.set(zone)
            band=self.window.edits.bands(self.window.media)[zone.lower()]
            _,height=self.window.edits.encoded_size(self.window.media)
            self.styles.variables['band_y'].set(max(0,min(1,(y*height-band.y)/band.height)))
        else:
            self.position.set('Centre');self.styles.variables['alignment'].set('centre')
            self.styles.variables['free_position'].set(True)
            self.styles.variables['x_offset'].set(f'{x-.5:.3f}')
            self.styles.variables['y_offset'].set(f'{y-.5:.3f}')

    def apply(self):
        try:
            return self.commit(replace(self.draft_text(),enabled=True))
        except (ValueError,tk.TclError) as exc:
            self.note.configure(text=str(exc),fg=t.RED)
            return False

    def commit(self,text):
        w=self.window
        try:
            if w.closing or w.exporter.busy:raise ValueError('Wait for export to finish.')
            # Whole-clip text changes never alter the timed captions.
            edits=replace(w.edits,text=text);edits.validate(w.media)
            before=EditSnapshot(w.trim,w.cuts,w.edits)
            if w.timeline_history is None or w.timeline_history.current!=before:w.timeline_history=EditHistory(before)
            w.stop_play();w.edits=edits;w.timeline_history.record(EditSnapshot(w.trim,w.cuts,edits))
            w.overlay_tools.sync_text()
            w.update_timeline();w.request_frame();save_caption_preference(text.style)
            message='Text added to video.' if text.enabled else 'Text removed from video.'
            w.note.configure(text=message+' Ctrl+Z to undo.',fg=t.GREEN)
            self.note.configure(text=message,fg=t.GREEN)
            return True
        except (ValueError,tk.TclError) as exc:
            self.note.configure(text=str(exc),fg=t.RED)
            return False

    def apply_and_close(self):
        if self.apply():self.destroy()

    def remove(self):
        if self.commit(replace(self.window.edits.text,enabled=False,text='')):self.destroy()

    def open_captions(self):
        # Preserve an unfinished whole-video draft rather than losing it on switch.
        self.window.overlay_tools.edit_captions()

    def close(self):
        self.destroy()

    def destroy(self):
        if self.closed:return
        self.closed=True
        self.window.auto_children.discard(self)
        self.preview.close()
        super().destroy()
