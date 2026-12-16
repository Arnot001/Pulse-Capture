"""Small, separate photo/video editor for Quick Edit's MEDIA timeline track."""
from dataclasses import replace
from pathlib import Path
import os
import re
import tkinter as tk
from tkinter import filedialog, ttk

from ui import theme as t
from .imported_media import create_clip, validate_clips, MAX_CLIPS, LAYOUTS, clip_has_audio
from .models import format_time, parse_time


def meme_library():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'PulseMemeStudio' / 'Library'


def latest_cutout(folder):
    candidates = []
    if folder.is_dir():
        for path in folder.iterdir():
            if not re.fullmatch(r'.+-cutout-[0-9a-f]{8}\.(webm|mov|png)', path.name, re.IGNORECASE):
                continue
            try:
                if path.is_file() and not path.is_symlink():
                    candidates.append((path.stat().st_mtime_ns, path.name, path))
            except FileNotFoundError:
                continue
    return max(candidates)[2] if candidates else None


class ImportedMediaDialog(tk.Toplevel):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.closed = False
        self.title('PULSE // CAPTURE — PHOTOS & VIDEO')
        self.geometry('790x630')
        self.minsize(650, 500)
        self.configure(bg=t.BG)
        self.transient(window)
        self.protocol('WM_DELETE_WINDOW', self.close)
        window.auto_children.add(self)

        top = tk.Frame(self, bg=t.BG)
        top.pack(fill='x', padx=18, pady=(14, 9))
        t.label(top, 'MEDIA TIMELINE', 18, t.TEXT, True).pack(side='left')
        t.button(top, 'ADD PHOTO', lambda: self.add('photo'), accent=True).pack(side='right', padx=(8, 0))
        t.button(top, 'ADD VIDEO', lambda: self.add('video')).pack(side='right')
        t.button(top, 'MEMES', lambda: self.add('meme')).pack(side='right', padx=6)
        t.label(self, 'Select media on the preview to move or resize it. The MEDIA track controls duration.',
                9, t.MUTED).pack(anchor='w', padx=18, pady=(0, 9))
        remover_row = tk.Frame(self, bg=t.BG)
        remover_row.pack(fill='x', padx=18, pady=(0, 8))
        t.button(remover_row, 'BACKGROUND REMOVER', self.open_remover).pack(side='left')
        t.button(remover_row, 'ADD LATEST CUTOUT', self.add_latest_cutout, accent=True).pack(side='left', padx=8)

        frame = tk.Frame(self, bg=t.BG)
        frame.pack(fill='both', expand=True, padx=18)
        self.items = tk.Listbox(frame, height=6, bg=t.CONTROL, fg=t.TEXT,
                                selectbackground='#285464', exportselection=False,
                                font=(t.FONT, -12), borderwidth=0)
        self.items.pack(fill='both', expand=True)
        self.items.bind('<<ListboxSelect>>', self.select_clip)

        controls = tk.Frame(self, bg=t.PANEL)
        controls.pack(fill='x', padx=18, pady=(10, 0))
        self.vars = {}
        for col, (key, caption) in enumerate((
            ('start', 'TIMELINE START'), ('duration', 'DURATION'),
            ('source_in', 'VIDEO SOURCE START'))):
            group = tk.Frame(controls, bg=t.PANEL)
            group.grid(row=0, column=col, padx=8, pady=8, sticky='ew')
            controls.columnconfigure(col, weight=1)
            t.label(group, caption, 9, t.MUTED, True).pack(anchor='w')
            var = tk.StringVar(value='0:00.000')
            self.vars[key] = var
            tk.Entry(group, textvariable=var, bg=t.CONTROL, fg=t.TEXT,
                     insertbackground=t.CYAN, relief='flat', font=(t.MONO, -14)).pack(fill='x', ipady=5, pady=(4, 0))
        group = tk.Frame(controls, bg=t.PANEL)
        group.grid(row=1, column=0, columnspan=3, sticky='ew', padx=8, pady=(0, 9))
        t.label(group, 'DISPLAY', 9, t.MUTED, True).pack(side='left', padx=(0, 10))
        self.layout = tk.StringVar(value=LAYOUTS[0])
        layout = ttk.Combobox(group, textvariable=self.layout, state='readonly', values=LAYOUTS, width=22)
        layout.pack(side='left')
        t.label(group, 'Cutaway fills the screen; PiP supports dragging.',
                9, t.MUTED).pack(side='left', padx=10)
        for col, (key, title, initial) in enumerate((
            ('x', 'X POSITION %', '100'), ('y', 'Y POSITION %', '0'),
            ('scale', 'SIZE %', '38'))):
            item = tk.Frame(controls, bg=t.PANEL)
            item.grid(row=2, column=col, sticky='ew', padx=8, pady=(0, 9))
            t.label(item, title, 9, t.MUTED, True).pack(anchor='w')
            var = tk.StringVar(value=initial)
            self.vars[key] = var
            tk.Entry(item, textvariable=var, bg=t.CONTROL, fg=t.TEXT,
                     insertbackground=t.CYAN, relief='flat',
                     font=(t.MONO, -14)).pack(fill='x', ipady=5, pady=(4, 0))

        audio_row = tk.Frame(controls, bg=t.PANEL)
        audio_row.grid(row=3, column=0, columnspan=3, sticky='ew', padx=8, pady=(0, 9))
        self.audio_enabled = tk.BooleanVar(value=True)
        self.audio_volume = tk.StringVar(value='100')
        self.audio_check = tk.Checkbutton(audio_row, text='OVERLAY SOUND ON',
            variable=self.audio_enabled, bg=t.PANEL, fg=t.TEXT, selectcolor=t.CONTROL,
            activebackground=t.PANEL, activeforeground=t.TEXT, font=(t.FONT, -11))
        self.audio_check.pack(side='left', padx=(0, 15))
        t.label(audio_row, 'VOLUME %', 9, t.MUTED, True).pack(side='left', padx=(0, 6))
        self.audio_entry = tk.Entry(audio_row, textvariable=self.audio_volume,
            bg=t.CONTROL, fg=t.TEXT, insertbackground=t.CYAN, relief='flat',
            font=(t.MONO, -14), width=6)
        self.audio_entry.pack(side='left', ipady=4)
        self.audio_check.configure(state='disabled')
        self.audio_entry.configure(state='disabled')

        buttons = tk.Frame(self, bg=t.BG)
        buttons.pack(fill='x', padx=18, pady=(11, 0))
        t.button(buttons, 'APPLY CHANGES', self.apply, accent=True).pack(side='left')
        t.button(buttons, 'REMOVE SELECTED', self.remove).pack(side='left', padx=8)
        t.button(buttons, 'SEEK TO CLIP', self.seek_clip).pack(side='left')
        t.button(buttons, 'CLOSE', self.close).pack(side='right')
        self.message = t.label(
            self, 'Video audio is on by default. Select a clip to mute or change its volume, then Apply Changes.',
            9, t.MUTED, wraplength=740, justify='left')
        self.message.pack(fill='x', padx=18, pady=(9, 14))
        self.refresh()

    def total(self):
        w = self.window
        return w.edits.output_duration(w.cuts.kept_duration(w.trim))

    def _set_clips(self, clips, selected=None):
        w = self.window
        if w.exporter.busy or w.closing:
            raise ValueError('Wait until export finishes before changing media.')
        total = self.total()
        validate_clips(clips, total)
        proposed = replace(w.edits, media_clips=tuple(clips))
        proposed.validate(w.media)
        w.stop_play()
        w.edits = proposed
        # Edits made in this dialog begin a new undo history. Earlier saved
        # timeline drags are never replayed over a separately changed clip list.
        w.timeline_history = None
        w.update_timeline()
        w.request_frame()
        self.refresh(selected)

    def refresh(self, selected=None):
        if self.closed or not self.winfo_exists():
            return
        current = selected
        if current is None:
            old = self.items.curselection()
            current = old[0] if old else None
        self.items.delete(0, 'end')
        for i, cue in enumerate(self.window.edits.media_clips):
            self.items.insert('end',
                f'{i + 1}. {cue.title}  |  {cue.kind.upper()}  |  '
                f'{format_time(cue.start)}–{format_time(cue.end)}  |  {cue.layout}')
        count = self.items.size()
        if count and current is not None:
            current = min(current, count - 1)
            self.items.selection_set(current)
            self.items.see(current)
            self.select_clip()
        else:
            self.window.video.select_media(None, notify=False)
            self.audio_check.configure(state='disabled')
            self.audio_entry.configure(state='disabled')

    def chosen_index(self):
        indices = self.items.curselection()
        if not indices:
            raise ValueError('Choose a clip from the list first.')
        return indices[0]

    def select_clip(self, _event=None):
        try:
            cue = self.window.edits.media_clips[self.chosen_index()]
        except (ValueError, IndexError):
            return
        self.vars['start'].set(format_time(cue.start))
        self.vars['duration'].set(format_time(cue.duration))
        self.vars['source_in'].set(format_time(cue.source_in))
        self.layout.set(cue.layout)
        self.audio_enabled.set(cue.audio_enabled)
        self.audio_volume.set(f'{cue.audio_volume * 100:g}')
        available = clip_has_audio(cue, self.window.backend.ffprobe)
        self.audio_check.configure(state='normal' if available else 'disabled',
                                   text='OVERLAY SOUND ON' if available else 'NO SOURCE AUDIO')
        self.audio_entry.configure(state='normal' if available else 'disabled')
        self.window.video.select_media(self.chosen_index(), notify=False)
        for key in ('x', 'y', 'scale'):
            self.vars[key].set(f'{getattr(cue, key) * 100:.1f}')

    def sync_from_canvas(self, index):
        if self.closed or not self.winfo_exists():
            return
        self.items.selection_clear(0, 'end')
        if index is not None and 0 <= index < self.items.size():
            self.items.selection_set(index)
            self.items.see(index)
            self.select_clip()

    def open_remover(self):
        try:
            from tools.meme_studio.studio import open_remover
            open_remover()
            self.message.configure(text='Remove the background, then click ADD LATEST CUTOUT here.', fg=t.CYAN)
        except (OSError, RuntimeError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def add(self, kind):
        try:
            w = self.window
            if w.exporter.busy:
                raise ValueError('Wait for export to finish.')
            choices = [('Photos', '*.png *.jpg *.jpeg *.webp')] if kind == 'photo' else [
                ('Video clips', '*.mp4 *.mov *.mkv *.webm')]
            options = {}
            if kind == 'meme':
                choices = [('Memes and cutouts', '*.png *.jpg *.jpeg *.webp *.mp4 *.mov *.mkv *.webm')]
                library = meme_library()
                if library.is_dir():
                    options['initialdir'] = str(library)
            paths = filedialog.askopenfilenames(parent=self, title='Choose your own or licensed media',
                                                 filetypes=choices, **options)
            if not paths:
                return
            self.insert_paths(paths, kind)
        except (ValueError, OSError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def add_latest_cutout(self):
        try:
            if self.window.exporter.busy or self.window.closing:
                raise ValueError('Wait until export finishes before changing media.')
            path = latest_cutout(meme_library())
            if path is None:
                raise ValueError('No saved cutout yet. Open Background Remover and remove a background first.')
            self.insert_paths((str(path),), 'meme')
            audio_note = ' Overlay sound is on if the file contains audio.' if path.suffix.lower() != '.png' else ''
            self.message.configure(text=f'Added {path.name}. Drag its MEDIA block to adjust timing.{audio_note}',
                                   fg=t.CYAN)
        except (ValueError, OSError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def insert_paths(self, paths, kind):
        w = self.window
        cues = list(w.edits.media_clips)
        at = w.cuts.source_elapsed(w.position, w.trim) / w.edits.speed
        total = self.total()
        for path in paths:
            if len(cues) >= MAX_CLIPS:
                raise ValueError(f'Maximum {MAX_CLIPS} media clips.')
            clip = create_clip(w.backend.ffprobe, path, at, total,
                               'Picture in picture' if kind == 'meme' else 'Cutaway')
            cues.append(clip)
            at = min(total, clip.end)
        self._set_clips(cues, len(cues)-1)
        self.message.configure(text=f'Imported {len(paths)} file(s). Drag their MEDIA blocks to change timing.',
                               fg=t.CYAN)

    def apply(self):
        try:
            index = self.chosen_index()
            cues = list(self.window.edits.media_clips)
            original = cues[index]
            start = parse_time(self.vars['start'].get())
            length = parse_time(self.vars['duration'].get())
            source_in = parse_time(self.vars['source_in'].get()) if original.kind == 'video' else 0
            try:
                x = float(self.vars['x'].get()) / 100
                y = float(self.vars['y'].get()) / 100
                size = float(self.vars['scale'].get()) / 100
                volume = float(self.audio_volume.get()) / 100
            except ValueError as exc:
                raise ValueError('Enter numeric X, Y, Size and Volume percentages.') from exc
            cues[index] = replace(original, start=start, end=start + length,
                                  source_in=source_in, layout=self.layout.get(),
                                  x=x, y=y, scale=size, audio_enabled=self.audio_enabled.get(),
                                  audio_volume=volume)
            self._set_clips(cues, index)
            self.message.configure(text='Media timing updated. The original file was not modified.', fg=t.CYAN)
        except (ValueError, IndexError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def remove(self):
        try:
            index = self.chosen_index()
            cues = list(self.window.edits.media_clips)
            cues.pop(index)
            self._set_clips(cues, min(index, len(cues)-1) if cues else None)
            self.message.configure(text='Clip removed from this edit. The source file is untouched.', fg=t.CYAN)
        except (ValueError, IndexError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def seek_clip(self):
        try:
            cue = self.window.edits.media_clips[self.chosen_index()]
            self.window.seek_output_time(cue.start)
        except (ValueError, IndexError) as exc:
            self.message.configure(text=str(exc), fg=t.RED)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.window.auto_children.discard(self)
        self.destroy()
