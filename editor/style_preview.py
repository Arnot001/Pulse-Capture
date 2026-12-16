"""A draft style preview through Quick Edit's actual asynchronous FFmpeg renderer."""
from queue import Empty
import tkinter as tk
from ui import theme as t
from .preview import Preview
from .typography import caption_layout,caption_anchor


def box_change(style,effective,bw,bh,width,sx,sy,dx,dy):
    if not sx:return {}
    if not sy:
        return dict(box_width=max(20,min(100,round(style.box_width+200*sx*dx/width))))
    # Scale about the centre using the dominant component of the drag.
    delta=max((sx*dx/bw,sy*dy/bh),key=abs)
    scale=max(.01,1+2*delta)
    return dict(box_width=max(20,min(100,round(style.box_width*scale))),
                font_size=max(16,min(240,round(effective*scale))))


class StylePreview(tk.Canvas):
    def __init__(self,parent,window,draft):
        super().__init__(parent,bg='#080e14',height=270,highlightthickness=1,highlightbackground=t.LINE,cursor='fleur')
        self.window,self.draft=window,draft
        self.worker=Preview(window.backend.ffmpeg,window.media)
        self.token=0;self.photo=None;self.pending=None;self.closed=False
        self.timer=self.after(60,self.poll)
        self.bind('<Configure>',lambda _:self.refresh())
        self.bind('<Destroy>',lambda e:self.close() if e.widget is self else None)

    def edit_box(self,controls,editor):
        self.controls,self.editor=controls,editor
        self.gesture=None
        self.rendering_drag=False
        self.box=None
        self.bind('<Button-1>',self.press_box)
        self.bind('<B1-Motion>',self.move_box)
        self.bind('<ButtonRelease-1>',self.release_box)
        self.bind('<Motion>',self.hover_box)

    def draw_box(self):
        if not hasattr(self,'controls') or self.photo is None:return
        self.delete('guides')
        self.box=None
        try:
            style=self.controls.read_style()
            if style is None:return
            width,height=self.window.edits.encoded_size(self.window.media)
            text=self.editor.get('1.0','end-1c').strip() or 'YOUR TEXT'
            if len(text)>160:return
            size,lines=caption_layout(width,height,text,style)
            x,y,anchor=caption_anchor(width,height,self.controls.position.get(),style,size,lines)
        except (ValueError,tk.TclError):
            return
        w,h=self.photo.width(),self.photo.height()
        cx=self.winfo_width()/2+(x/width-.5)*w
        cy=self.winfo_height()/2+(y/height-.5)*h
        bw=w*style.box_width/100
        bh=max(24,len(lines)*size*h/height+8)
        cx+=(1-(anchor-1)%3)*bw/2
        cy+=((anchor-1)//3-1)*bh/2
        self.box=(cx,cy,bw,bh,style,size*1080/min(width,height))
        self.create_rectangle(cx-bw/2,cy-bh/2,cx+bw/2,cy+bh/2,
                              outline=t.CYAN,dash=(4,3),tags='guides')
        for sx in (-1,1):
            for sy in (-1,0,1):
                px,py=cx+sx*bw/2,cy+sy*bh/2
                self.create_rectangle(px-4,py-4,px+4,py+4,outline=t.BG,
                                      fill=t.CYAN if sy else 'white',tags='guides')

    def handle(self,event):
        if self.box:
            cx,cy,bw,bh,*_=self.box
            for sx in (-1,1):
                for sy in (0,-1,1):
                    if abs(event.x-cx-sx*bw/2)<=7 and abs(event.y-cy-sy*bh/2)<=6:
                        return sx,sy
        return 0,0

    def hover_box(self,event):
        sx,sy=self.handle(event)
        cursor=('size_nw_se' if sx==sy else 'size_ne_sw') if sy else 'sb_h_double_arrow' if sx else 'fleur'
        try:self.configure(cursor=cursor)
        except tk.TclError:self.configure(cursor='sizing')

    def press_box(self,event):
        self.draw_box()
        if not self.box:return
        cx,cy,bw,bh,*_=self.box
        sx,sy=self.handle(event)
        if not sx and (abs(event.x-cx)>bw/2 or abs(event.y-cy)>bh/2):
            if not self.point(event):return
            cx,cy=event.x,event.y
        self.gesture=(event.x,event.y,sx,sy,cx,cy,self.box)
        if not sx and (cx,cy)!=self.box[:2]:self.move_box(event)

    def move_box(self,event):
        if not self.gesture:return
        px,py,sx,sy,cx,cy,box=self.gesture
        _,_,bw,bh,style,effective=box
        w,h=self.photo.width(),self.photo.height()
        dx,dy=event.x-px,event.y-py
        values=box_change(style,effective,bw,bh,w,sx,sy,dx,dy)
        if not sx:
            cx+=dx
            cy+=dy
        values.update(free_position=True,alignment='centre',
                      x_offset=round(max(-.5,min(.5,(cx-self.winfo_width()/2)/w)),5),
                      y_offset=round(max(-.5,min(.5,(cy-self.winfo_height()/2)/h)),5))
        controls=self.controls
        controls.loading=True
        try:
            controls.position.set('Centre')
            for key,value in values.items():controls.variables[key].set(value)
        finally:
            controls.loading=False
        controls.changed('box_width')
        self.draw_box()

    def release_box(self,event):
        if self.gesture:
            self.gesture=None
            self.rendering_drag=False
            self.token+=1
            if self.pending:self.after_cancel(self.pending)
            self.request()

    def watch_text(self,editor):
        # Includes paste, mouse edits, undo and redo without refreshing on arrow keys.
        def modified(_):
            if editor.edit_modified():
                editor.edit_modified(False)
                self.refresh()
        editor.edit_modified(False)
        editor.bind('<<Modified>>',modified,add='+')

    def refresh(self):
        if self.closed:return
        if getattr(self,'gesture',None):
            if self.rendering_drag or self.pending:return
            self.pending=self.after(50,self.request)
            return
        self.token+=1
        if self.pending:self.after_cancel(self.pending)
        self.pending=self.after(160,self.request)

    def request(self):
        self.pending=None
        if getattr(self,'gesture',None):
            self.token+=1
            self.rendering_drag=True
        try:
            edits,position=self.draft()
            edits.validate(self.window.media)
            if self.worker.media!=self.window.media:
                self.worker.close()
                self.worker=Preview(self.window.backend.ffmpeg,self.window.media)
            self.worker.request(self.token,position,max(2,self.winfo_width()-4),max(2,self.winfo_height()-4),
                                edits,False,self.window.trim,self.window.cuts)
        except (ValueError,tk.TclError) as exc:
            self.rendering_drag=False
            self.error(str(exc))

    def error(self,message):
        self.delete('warning')
        if self.photo is not None:
            self.create_rectangle(0,0,self.winfo_width(),42,fill=t.PANEL,outline='',tags='warning')
            self.create_text(10,21,text=message,fill=t.TEXT,anchor='w',width=max(120,self.winfo_width()-20),
                             font=(t.FONT,-12),tags='warning')
            return
        self.delete('all')
        self.create_text(self.winfo_width()/2,self.winfo_height()/2,text=message,fill=t.MUTED,
                         width=max(120,self.winfo_width()-24),font=(t.FONT,-12),tags='warning')

    def poll(self):
        self.timer=None
        if self.closed:return
        try:
            frame=self.worker.frames.get_nowait()
            if frame.token==self.token:
                self.rendering_drag=False
                if frame.error:self.error(frame.error)
                else:
                    self.photo=tk.PhotoImage(master=self,data=frame.ppm,format='PPM')
                    self.delete('all');self.create_image(self.winfo_width()/2,self.winfo_height()/2,image=self.photo)
                    self.draw_box()
        except Empty:pass
        self.timer=self.after(60,self.poll)

    def point(self,event):
        if self.photo is None:return None
        width,height=self.photo.width(),self.photo.height()
        left,top=(self.winfo_width()-width)/2,(self.winfo_height()-height)/2
        if left<=event.x<=left+width and top<=event.y<=top+height:
            return (event.x-left)/width,(event.y-top)/height

    def close(self):
        if self.closed:return
        self.closed=True
        for timer in (self.pending,self.timer):
            if timer:self.after_cancel(timer)
        self.worker.close()
