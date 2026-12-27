"""画面の部品(光沢ボタン・スライダー)と配色。"""
import tkinter as tk
from PIL import Image, ImageTk, ImageDraw, ImageFilter

APP_BG = '#f3f4f6'
CARD_BG = '#ffffff'
BORDER = '#e1e3e7'
TEXT = '#33363b'
MUTED_TEXT = '#6b6f76'
PRIMARY = '#4c9a6b'
ACCENT_BLUE = '#5b7fa6'
DANGER = '#c1666b'
NEUTRAL = '#9aa0a6'
SHADOW = '#d5d7db'


class RoundedButton(tk.Canvas):
    SHADOW_H = 3

    def __init__(self, parent, text, command, *, radius=10, bg, fg='#ffffff',
                 hover_bg=None, disabled_bg=None, disabled_fg=None, font=None,
                 padx=14, pady=8, fixed_width=None, border=None, stretch_y=False):
        self._text = text
        self._command = command
        self._radius = radius
        self._border = border
        self._bg_color = bg
        self._hover_bg = hover_bg or self._shade(bg, -12)
        self._disabled_bg = disabled_bg or self._shade(bg, 30)
        self._fg = fg
        self._disabled_fg = disabled_fg or self._shade(fg, -40) if fg.startswith('#') else fg
        self._font = font or ('', 11, 'bold')
        self._state = 'normal'

        import tkinter.font as tkfont
        f = tkfont.Font(font=self._font)
        lines = text.split('\n')
        text_w = max(f.measure(line) for line in lines)
        text_h = f.metrics('linespace') * len(lines)

        self._bw = fixed_width if fixed_width is not None else text_w + padx * 2
        self._bh = text_h + pady * 2 + self.SHADOW_H
        super().__init__(parent, width=self._bw, height=self._bh, highlightthickness=0, bd=0)

        try:
            self.configure(bg=parent.cget('bg'))
        except tk.TclError:
            try:
                self.configure(bg=parent.winfo_toplevel().cget('bg'))
            except Exception:
                pass

        self._make_photos()
        self._render('normal')
        if stretch_y:
            self.bind('<Configure>', self._on_stretch)
        self.bind('<Button-1>', self._on_click)
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)

    def _make_photos(self):
        self._photo_normal = ImageTk.PhotoImage(self._make_button_image(self._bg_color))
        self._photo_hover = ImageTk.PhotoImage(self._make_button_image(self._hover_bg))
        self._photo_disabled = ImageTk.PhotoImage(self._make_button_image(self._disabled_bg))

    def _on_stretch(self, event):
        """割り当てられた高さに合わせて、ボタンの画像を作り直す。"""
        if event.height > self.SHADOW_H + 2 and event.height != self._bh:
            self._bh = event.height
            self._make_photos()
            self._render('disabled' if self._state == 'disabled' else 'normal')

    def _shade(self, hex_color, amount):
        hex_color = hex_color.lstrip('#')
        r = int(hex_color[0:2], 16)
        g = int(hex_color[2:4], 16)
        b = int(hex_color[4:6], 16)
        r = max(0, min(255, r + amount))
        g = max(0, min(255, g + amount))
        b = max(0, min(255, b + amount))
        return f'#{r:02x}{g:02x}{b:02x}'

    def _lerp_color(self, c1, c2, t):
        r1 = int(c1[1:3], 16)
        g1 = int(c1[3:5], 16)
        b1 = int(c1[5:7], 16)
        r2 = int(c2[1:3], 16)
        g2 = int(c2[3:5], 16)
        b2 = int(c2[5:7], 16)
        r = int(r1 + (r2 - r1) * t)
        g = int(g1 + (g2 - g1) * t)
        b = int(b1 + (b2 - b1) * t)
        return f'#{r:02x}{g:02x}{b:02x}'

    def _make_button_image(self, base_color):
        """光沢感のあるボタン画像を作る。上を明るく・下を暗くした縦グラデーションの
        本体に、ぼかしを入れた柔らかい影を敷く(PILでラスタライズしてCanvasに貼る)。"""
        h = self._bh
        w = self._bw
        sh = self.SHADOW_H
        r = min(self._radius, (w - 2) / 2, (h - 2) / 2)
        img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        shadow_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(shadow_layer).rounded_rectangle(
            [1, 1 + sh, w - 1, h - 1], radius=r, fill=(0, 0, 0, 70))
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(1.2))
        img.alpha_composite(shadow_layer)

        body_h = max(1, h - 1 - sh)
        lighter = self._shade(base_color, 45)
        darker = self._shade(base_color, -35)
        grad = Image.new('RGB', (w, body_h))
        for y in range(body_h):
            t = y / max(1, body_h - 1)
            if t < 0.45:
                c = self._lerp_color(lighter, base_color, t / 0.45)
            else:
                c = self._lerp_color(base_color, darker, (t - 0.45) / 0.55)
            grad.paste(Image.new('RGB', (w, 1), c), (0, y))

        mask = Image.new('L', (w, body_h), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            [1, 0, w - 1, body_h - 1], radius=r, fill=255)
        body_rgba = Image.new('RGBA', (w, body_h), (0, 0, 0, 0))
        body_rgba.paste(grad, (0, 0), mask)
        img.alpha_composite(body_rgba, (0, 1))
        if self._border:
            ImageDraw.Draw(img).rounded_rectangle(
                [1, 1, w - 1, body_h], radius=r, outline=self._border, width=1)
        return img

    def _render(self, state):
        self.delete('all')
        photo = {
            'normal': self._photo_normal,
            'hover': self._photo_hover,
            'disabled': self._photo_disabled,
        }[state]
        self.create_image(0, 0, anchor='nw', image=photo)
        fg = self._fg if state != 'disabled' else self._disabled_fg
        self.create_text(self._bw / 2, (self._bh - self.SHADOW_H) / 2, text=self._text,
                          fill=fg, font=self._font, justify='center')

    def _on_click(self, _event):
        if self._state == 'disabled':
            return
        if self._command:
            self._command()

    def _on_enter(self, _event):
        if self._state != 'disabled':
            self._render('hover')
            self.configure(cursor='hand2')

    def _on_leave(self, _event):
        if self._state != 'disabled':
            self._render('normal')
            self.configure(cursor='')

    def configure(self, **kwargs):
        if 'state' in kwargs:
            self._state = kwargs.pop('state')
            self._render('disabled' if self._state == 'disabled' else 'normal')
        if kwargs:
            super().configure(**kwargs)

    config = configure

    def cget(self, key):
        if key == 'state':
            return self._state
        return super().cget(key)


class RoundedSlider(tk.Canvas):

    def __init__(self, parent, from_, to, variable, command, length,
                 track_h=6, thumb_r=9, track_color='#e1e3e7', fill_color=PRIMARY,
                 thumb_color='#ffffff', thumb_border=PRIMARY):
        self.from_ = from_
        self.to = to
        self.length = length
        self.thumb_r = thumb_r
        self.track_h = track_h
        self.variable = variable
        self.command = command
        self.track_color = track_color
        self.fill_color = fill_color
        self.thumb_color = thumb_color
        self.thumb_border = thumb_border
        self._dragging = False
        w = length + thumb_r * 2
        h = thumb_r * 2 + 6
        super().__init__(parent, width=w, height=h, highlightthickness=0, bd=0)

        try:
            self.configure(bg=parent.cget('bg'))
        except tk.TclError:
            try:
                self.configure(bg=parent.winfo_toplevel().cget('bg'))
            except Exception:
                pass

        self.bind('<Button-1>', self._on_press)
        self.bind('<B1-Motion>', self._on_drag)
        self.bind('<ButtonRelease-1>', self._on_release)
        self.bind('<Enter>', lambda e: self.configure(cursor='hand2'))
        self.bind('<Leave>', lambda e: self.configure(cursor=''))
        self._redraw()

    def _value_to_x(self, value):
        span = self.to - self.from_
        frac = (value - self.from_) / span if span else 0
        return self.thumb_r + frac * self.length

    def _x_to_value(self, x):
        frac = (x - self.thumb_r) / self.length
        frac = max(0, min(1, frac))
        return round(self.from_ + frac * (self.to - self.from_))

    def _redraw(self):
        self.delete('all')
        y = self.thumb_r + 2
        x0 = self.thumb_r
        x1 = self.thumb_r + self.length
        self.create_line(x0, y, x1, y, width=self.track_h, capstyle='round', fill=self.track_color)
        val = self.variable.get()
        thumb_x = self._value_to_x(val)
        self.create_line(x0, y, thumb_x, y, width=self.track_h, capstyle='round', fill=self.fill_color)
        r = self.thumb_r
        self.create_oval(thumb_x - r, (y - r) + 2, thumb_x + r, y + r + 2, fill=SHADOW, outline=SHADOW)
        self.create_oval(thumb_x - r, y - r, thumb_x + r, y + r, fill=self.thumb_color,
                          outline=self.thumb_border, width=1)

    def _set_from_x(self, x):
        val = self._x_to_value(x)
        if val != self.variable.get():
            self.variable.set(val)
            if self.command:
                self.command(val)
        self._redraw()

    def _on_press(self, event):
        self._dragging = True
        self._set_from_x(event.x)

    def _on_drag(self, event):
        if self._dragging:
            self._set_from_x(event.x)

    def _on_release(self, _event):
        self._dragging = False
