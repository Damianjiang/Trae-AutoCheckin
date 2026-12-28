# -*- coding: utf-8 -*-
"""Trae / WorkBuddy 签到面板的界面组件库（纯 tkinter 自绘，零第三方依赖）。

提供浅色 / 深色两套主题令牌，以及圆角卡片、按钮、开关、状态胶囊、账号列表、
对话框等自绘控件，供 trae_gui.py 使用。所有控件通过 app._stylers 注册，
切换主题时统一重绘。
"""
import math
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

UI_FONT = 'Microsoft YaHei UI'
MONO_FONT = 'Consolas'
ICON_FONT = 'Segoe MDL2 Assets'
LOGO_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAL+klEQVR42uWba4xcVR3Af/9z7p3Zmdlua7Y8IhCNSnyg1kYsYVUeJqIY6yOwlSgiPiJIEUz8YLSaZj9YH4mJxYgvBG0JSjcaeRgU/SCwFCwtpQlWFIwiClEpSru7nZl7z/n74dy79+7szO52bbvtOslk7r1z78z5/d//c+4VeryGh9WOjorL9z+wXs/zcKHCkHhOxzMIRJJ9L4BoaRtAs885jpWvI9vvdV2P/0uNsA/h8Qi2G+Gur3xfftOLpfyS2eDP3ajRKfu4VJUrVVkTWcR7UAfqSz9QGlwZgi7HZhXYPI91E6QVsCa8nUONsCOCb8encfPIiKTbhtWu6yIE6QU/vF7PjoTrrOVM7yFNAI8TkMiGtzUgMhOMeQy4m1bn0HJXQaJBGS5FvUMBNYKtWIgspCk7Sbnmy1vlgW6WIN3gL16vn4yEr4kQuzapKsYaTF8MlUr4YSMzB8v/CH8o13UKSBW8g6QNSQvU4UXw1ZgIJXEpn/7KVvlGpxBkhuav0s9VKnwxaaKAR7HVGOo1iEz3wfbSfDez76Zl5uMKs1jH1H5mjd5B62AQhoATMLUq0m6z4UtbZFPZHaQMv+4TelWlyjfbTVJVrIA06lCrTDfRGZqaJ3w3c+6l+TmtQWeacX4st852E5oT4V9EcPUqUavF+k1b5fpcCDKl+at1jVXuV4+oYgDprwV43036hwp/CGa/UPhOdzQS3OHgOCCoBW8NapQ3jmyRHcPDaoWNaob3ErGSHXHEqjTBodh6HzT6ArzpCBrHOnw5sFkDzUloTYAIrhphE8eeqMkaXkVqGBEvJ3FJtcqqNCFFsZUI6n0hsByv8Pm2eujrgzgGFNtOSWsVVrkal4yMiJeNGzV67J/81lhW+zQEveX9EEdBAHIcw0+dI+BSmNgfgmIcY1re76682JxlHv8XQwirfQqq2DiCaKnAl34vyrlQ2/JAxOr0GYaMh7VRhIjiRaEaB7NfEvA6vciLq4o34I33NjaS4tcaPEM4UEWMBNPvLG2XAjwopkJIBaKSCjjRoQjhZd6BgBgDxswMeksB3gvBtK2igjjAWXlZlHV1QQBSRP2lBK8GvAE1QATei4BHxQ9GEhoplPnV9sczvJqwr4BaxYvYiB6l6rEMb0zI76phO8/3s8F7U+x7ybYlVIvHFbwIHJwIDU8lDqVu62AGMhu8gEppO7OIaEZHlbWWxyp80oKzzofVQ1Dvh+f+AQ/+Gv70O6j2gWoPzUsWAG3YVlG8hYgOP9Jj2Ownx+HtF8Mb31Zcs2IQXvJKuPVb8Mc9SqUBnumaDxkgqwEyK8CGc4wc45oHsBYmD8CacwO8d0UMcGk48fx3g62A64Q3BfyUC+SxwJRcZyqQ6LGleWuCz59+BrzjkjBGMdlbIA/jLzgBlq2E1Ctqu8BbcKI4KbtG6PuLwXjwvvs832KZfdKCwRPhoo9msBLGNzUEDe80gVYCGuVmXjJ7E3w+1WAhPjP/kAU6on/a7jLVtEgBz6UQV+B9V0BjINN+xzRufmzvHuU/+xUTT/f5cv5v+zw4Ft+ZzgEn7aITXOwiJ23Dez8MJ52aWaaZDu89GAtPPwW/vF2J+joCXmbq3kAq0HLT4b3VIgjmf+odtFtZcNDFgbcmTGNdcBG8YlUG2gGfF0EHnocf3+RpJmTaL5m9yXoAG+BTQhrUkmBM52BEoNkMguic+j4q8BYmDsAbzoOhC3rDA6QpbPuhZ99zENfATSuAArxaSBUm21kZXIIv0mBn6vEh56KLoPmOiG+6rF1pNstz+zblicehrx9S7Q6vBsZbWfS30+G9AUOPefs0hYnxjoF3gJpsKcpky1JzzdvPBm9McL2VHRG/c+0qt4h7fqXseECpLQenhXZVCrNXAweaStuH/enwmpXCvTorgSSB8f1Qb0BsC9NDA3RzskhXLgmTj1GUReZDCXgCPg2rTsPliG+6wz+6R7n750ptGXidnurUBthUYXxSaWs3+OIzmm3RwhBS0fj+AFetht5ZDLSa8JrXweozodGAJ/8MD96bnVsNMWS+8EIQ9kUfg5NP7e73+bGnn4Kf3BIifjmik8E7oNmGg0lhCTPhQx+gki1v95pNLQ+wdRCSZhCCS+DCd8Hb1hYDfOnLYdXrYcv18M9noFbPhCBdrCGffMjcaGJ/8Pk5I/5+uOUmT+KVuBpSmydYQeqhnUDLF8FQe8GXyuJI5lv/Z68D++HU0+CCdxZVmBAWUAZPgMuvhm9+Gf7xd6jXg2nnQpz229lM7fjz8Ka3w9lvnT3iJwnceL3yl78qfctgIil6e2dK1Z/tHu07CyCfnWfm2/yQrcG7BF7xqgA1NSFhQvryHl4wCOs/AyeeHBoYI8X9BPmnd+H68efh5a+F91w+d8S/dYvy+997qg1IHKQETee1ffD96UFuVngpNUPzgZeSQ7u0+10lxmRCWAlXb4CTTwmB0kbTM0hkQ8Q/6YVw6afmjvh336mM3etprAjBTW02pWUp+ntziPCZe5j5wufdYrUCjz0amg9jSpmhUwiDcNUGOOkUaI4Xpi0SUmy1Apd9Gvp71Pg5/MMPwW0/VeoDQeu52U8BSSaMBcAXLjAP+LxAqlaCf9/6gwJ+NiF8IhfCRNC8AK4N7/8kvPBFs9T4JmSWrTc64loRuKYi+GGADy7Qo/PrVeF5H+qCe+6GGzcXPjqbEK78fOEOzQlY+0E448ys3O4R8f/zb7jhW55UQeJwl4M/zPAqHTNC8y1v1cHAADw0BjddV8whzCaEKz4fPs96C5y7tujkekb873iefU6Ja8H0D5vmpVwLaKkQOsTa3jsYWA47x8Kxy68tYkLZn/Mp7BWDcO0mqNaKSrJbxDcGfrTF89gflP4VkOhhhreUhFAuhA4BPv/eZZawcyzsf6iHECQ7tmwFPV+53//iTmVs7AjCm84YsED4PHjmlrBrDLZsLnJ8pztMHdPe8LseUm77mae+/AiYfRd4bzR0gwuFz7e9g2XLYdd9sHVz75ggs+T6J/+sbP2BJ66VUt0Rhp8xLb4Q+Py4TzMhjMHNm4s+QLW32Zcj/ve+40myiO85OvB+Rim8QPipFJm5w8P3ws1fD9mipxBKEf+G73qeLc3qHBV4G643nbepLhS+0xJ2j8EtuRC6FEsuc5Nbtnr+8MfQ26d69DSvWTUZzbhTe4Hw09whiwkPj4WUc+mnQiZwrsgO1sIv7/Lcd38e8Y8ifGmxJDqs8CUtewf9K5Rd20GqwsUfgb5a8f1vH1RuvyOv8RcH3stc9/svEF4yn0oV6itg5wOeJ5+CV75OqDXgiT8pex+bOatzdOGL1WEnYA83fBhYiHXVfvjXs/C3XyhOws1K1UZYq1sU+GJx1EVG2CfKiRrcVQ4rfD4IwFah3iiWqBcVXrwSRaLCPoPnCWvCTRVHBL50W0q+OOlYTM0ralCtxqjVJ4wYtmdPfuiRgu/me4sBr0U3qMQRamS7McIdzqGiYW5gKcP7qevUpMmkEsd3mP7T2K6e3ZVwo4H7P4B30mjgRXfXz4m3m5ERSUXZHFkkjwNLGB6HqvZFQmw33yOSysaNathLNFkLD0wkSZYWlyK8eGf6+22aHNzTWrlszd5RUrN3LzIyKm2J+bgqadYc6FKD9+JV4wiHS33Ffnzvq6U9fAZiRkfFbRtW+9Xvyw5NubZWCesfWV2wNOBR9dY4M9BvvXPX7hlq7BjepnZ0nbipZjB/iuqzl+nnqhW+2MoemxOwx7fZq8OKkRUDkk4e2PDIOQObhlXtqITH5qYmpdeNihseVvulLbKp1eKa2JJWIqxq6FWmw+sxCe9L8F68d2hqGg1LrZq6yfFrHjlnYNPwtgJ+1kdnv/BBPVsM11Uizkw8tJ3irToviFoVNSIzIBY6h1eapFhoV+eNVzWoN6gatdQbUItwSWunV3/N7jfVH8jNfs6Hp3N32HiuRvbFXNq2XOmENTZGUskXJn2HBrSHa8zxnZ0DcD7wViGyaKWCViwumVStRDt8FH17WdPefM/5knaD7ymAbo+cb7hCz3PiL3TCkBc93QmD3hAtuuat4o2kxHafN/q4VqLt3pi7dr05/k2h0W2Wdeu6Pj7/XxaxL2cBj3i5AAAAAElFTkSuQmCC'


class Icons:
    """Segoe MDL2 Assets 图标字符（Windows 10 / 11 自带）。"""
    ADD = '\uE710'
    DELETE = '\uE74D'
    EDIT = '\uE70F'
    RENAME = '\uE8AC'
    REFRESH = '\uE72C'
    DOWNLOAD = '\uE896'
    UPLOAD = '\uE898'
    PLAY = '\uE768'
    SAVE = '\uE74E'
    SETTINGS = '\uE713'
    CHECK = '\uE73E'
    CANCEL = '\uE711'
    WARNING = '\uE7BA'
    ERROR = '\uE783'
    INFO = '\uE946'
    SUN = '\uE706'
    MOON = '\uE708'
    FOLDER = '\uE8B7'
    COPY = '\uE8C8'
    POWER = '\uE7E8'
    DOCUMENT = '\uE8A5'
    CHEVRON = '\uE76C'
    PERSON = '\uE77B'
    PEOPLE = '\uE716'
    CLOCK = '\uE823'
    LINK = '\uE71B'
    LIST = '\uE8FD'
    GLOBE = '\uE774'
    KEY = '\uE8D7'
    MORE = '\uE712'
    SYNC = '\uE895'
    SHIELD = '\uE83D'
    SEND = '\uE724'


# 浅色 / 深色两套配色：保留旧键名（muted/header_bg/...）兼容旧代码
THEMES = {
    'light': {
        'bg': '#F2F5FB', 'bg_soft': '#E8EEF8', 'card': '#FFFFFF', 'card_alt': '#F6F9FD',
        'border': '#E2E8F3', 'border_strong': '#D0DAEB', 'separator': '#EDF1F8',
        'text': '#101828', 'text_muted': '#667085', 'text_faint': '#98A2B3',
        'accent': '#4F6BFF', 'accent_hover': '#3E59EE', 'accent_pressed': '#344BD0',
        'accent_fg': '#FFFFFF', 'accent_soft': '#EEF2FF', 'accent_soft_fg': '#3E59EE',
        'ok': '#12B76A', 'ok_soft': '#E7F8F0', 'ok_fg': '#067647',
        'warn': '#F79009', 'warn_soft': '#FFF3E3', 'warn_fg': '#B54708',
        'err': '#F04438', 'err_soft': '#FEECEB', 'err_fg': '#B42318',
        'off': '#98A2B3', 'off_soft': '#F1F3F7', 'off_fg': '#667085',
        'info': '#0EA5E9', 'info_soft': '#E6F6FE', 'purple': '#7C5CFF',
        'purple_soft': '#F1EDFF',
        'hero': '#0F1A33', 'hero_2': '#1A2B55', 'hero_fg': '#FFFFFF',
        'hero_muted': '#A7B6D6', 'hero_chip': '#1C2A4C', 'hero_chip_fg': '#DCE6FF',
        'hero_border': '#2B3C63',
        'input_bg': '#F8FAFD', 'input_fg': '#101828', 'input_border': '#DCE3F0',
        'row_hover': '#F5F8FE', 'row_sel': '#EEF2FF',
        'log_bg': '#0B1220', 'log_fg': '#D7E2F4', 'log_dim': '#7C8CA6',
        # 旧键名兼容
        'muted': '#667085', 'btn_bg': '#FFFFFF', 'btn_fg': '#101828', 'btn_hover': '#F6F9FD',
        'danger_hover': '#FEECEB', 'tree_head': '#F6F9FD', 'tree_sel': '#EEF2FF',
        'row_alt': '#FAFCFF', 'header_bg': '#0F1A33', 'header_fg': '#FFFFFF',
        'header_sub': '#A7B6D6', 'chip_bg': '#1C2A4C', 'chip_fg': '#DCE6FF',
        'chip_hover': '#2B3C63',
    },
    'dark': {
        'bg': '#0A101B', 'bg_soft': '#0F1726', 'card': '#121B2C', 'card_alt': '#182334',
        'border': '#1F2C43', 'border_strong': '#2C3C59', 'separator': '#1A2538',
        'text': '#E8EEFA', 'text_muted': '#8EA2BF', 'text_faint': '#5F7391',
        'accent': '#6C8CFF', 'accent_hover': '#7E9BFF', 'accent_pressed': '#5B7AF0',
        'accent_fg': '#FFFFFF', 'accent_soft': '#1B2A4E', 'accent_soft_fg': '#A5B8FF',
        'ok': '#34D399', 'ok_soft': '#102E27', 'ok_fg': '#6EE7B7',
        'warn': '#FBBF24', 'warn_soft': '#33270F', 'warn_fg': '#FCD34D',
        'err': '#F87171', 'err_soft': '#35191C', 'err_fg': '#FCA5A5',
        'off': '#64748B', 'off_soft': '#1A2334', 'off_fg': '#94A3B8',
        'info': '#38BDF8', 'info_soft': '#0E2A3B', 'purple': '#B39CFF',
        'purple_soft': '#241D42',
        'hero': '#0D1628', 'hero_2': '#13203A', 'hero_fg': '#F4F8FF',
        'hero_muted': '#8EA2BF', 'hero_chip': '#16223A', 'hero_chip_fg': '#CFE0FF',
        'hero_border': '#22314E',
        'input_bg': '#0E1726', 'input_fg': '#E8EEFA', 'input_border': '#24324B',
        'row_hover': '#162134', 'row_sel': '#1B2A4E',
        'log_bg': '#060B14', 'log_fg': '#CFE0F5', 'log_dim': '#6E819C',
        # 旧键名兼容
        'muted': '#8EA2BF', 'btn_bg': '#121B2C', 'btn_fg': '#E8EEFA', 'btn_hover': '#182334',
        'danger_hover': '#35191C', 'tree_head': '#182334', 'tree_sel': '#1B2A4E',
        'row_alt': '#141E30', 'header_bg': '#070C16', 'header_fg': '#F4F8FF',
        'header_sub': '#8EA2BF', 'chip_bg': '#16223A', 'chip_fg': '#CFE0FF',
        'chip_hover': '#22314E',
    },
}

_FONTS = {}


def font(size=10, weight='normal', family=UI_FONT):
    key = (family, size, weight)
    if key not in _FONTS:
        _FONTS[key] = tkfont.Font(family=family, size=size, weight=weight)
    return _FONTS[key]


def measure(text, fnt):
    try:
        return fnt.measure(str(text))
    except Exception:
        return len(str(text)) * 8


def ellipsize(text, fnt, max_width):
    text = str(text or '')
    if max_width <= 0 or measure(text, fnt) <= max_width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid] + '…', fnt) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + '…') if lo > 0 else '…'


def rounded_rect_points(x1, y1, x2, y2, radius, steps=6):
    """返回圆角矩形的多边形顶点，供 Canvas.create_polygon 使用。"""
    radius = max(0, min(float(radius), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if radius <= 0:
        return [x1, y1, x2, y1, x2, y2, x1, y2]
    pts = []
    corners = (
        (x1 + radius, y1 + radius, 180, 270),
        (x2 - radius, y1 + radius, 270, 360),
        (x2 - radius, y2 - radius, 0, 90),
        (x1 + radius, y2 - radius, 90, 180),
    )
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            ang = math.radians(a0 + (a1 - a0) * i / steps)
            pts.extend([cx + radius * math.cos(ang), cy + radius * math.sin(ang)])
    return pts


def draw_round_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    return canvas.create_polygon(rounded_rect_points(x1, y1, x2, y2, radius), **kwargs)


class _ThemedCanvas(tk.Canvas):
    """跟随主题重绘背景的 Canvas 基类。"""

    def __init__(self, parent, app, bg_key=None, **kw):
        self.app = app
        self._bg_key = bg_key
        bg = app.t[bg_key] if bg_key else parent.cget('bg')
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, **kw)
        app._stylers.append((self, self._apply_bg))

    def _apply_bg(self, t):
        try:
            self.configure(bg=t[self._bg_key] if self._bg_key else self.master.cget('bg'))
        except tk.TclError:
            pass


BUTTON_KINDS = {
    'primary': dict(bg='accent', fg='accent_fg', hover='accent_hover', press='accent_pressed', border='accent'),
    'secondary': dict(bg='card', fg='text', hover='card_alt', press='bg_soft', border='border_strong'),
    'soft': dict(bg='accent_soft', fg='accent_soft_fg', hover='row_sel', press='accent_soft', border='accent_soft'),
    'ghost': dict(bg=None, fg='text_muted', hover='card_alt', press='bg_soft', border=None),
    'danger': dict(bg='card', fg='err', hover='err_soft', press='err_soft', border='border_strong'),
    'danger_solid': dict(bg='err', fg='#ffffff', hover='err', press='err', border='err'),
    'hero': dict(bg='hero_chip', fg='hero_chip_fg', hover='hero_border', press='hero_border', border='hero_border'),
    'hero_ghost': dict(bg=None, fg='hero_muted', hover='hero_chip', press='hero_chip', border=None),
    'tab': dict(bg=None, fg='text_muted', hover='card_alt', press='card_alt', border=None),
    'tab_active': dict(bg='accent_soft', fg='accent_soft_fg', hover='accent_soft', press='accent_soft',
                       border='accent_soft'),
}


class RoundButton(_ThemedCanvas):
    """圆角按钮：支持图标、悬停 / 按下 / 禁用状态，宽度随文字自适应。"""

    def __init__(self, parent, app, text='', command=None, kind='secondary', icon='',
                 font_size=10, weight='normal', height=34, padx=14, radius=9,
                 min_width=0, bg_key=None):
        super().__init__(parent, app, bg_key=bg_key, height=height, width=max(20, min_width),
                         cursor='hand2')
        self.text = text
        self.icon = icon
        self.command = command
        self.kind = kind
        self.font_size = font_size
        self.weight = weight
        self.padx = padx
        self.radius = radius
        self.min_width = min_width
        self._hover = False
        self._pressed = False
        self._disabled = False
        self._last_click = 0
        self._measure()
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<Button-1>', self._on_press)
        self.bind('<ButtonRelease-1>', self._on_release)
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def _measure(self):
        f = font(self.font_size, self.weight)
        w = measure(self.text, f) if self.text else 0
        if self.icon:
            fi = font(self.font_size + 1, 'normal', ICON_FONT)
            w += measure(self.icon, fi) + (6 if self.text else 0)
        self._width = max(self.min_width, int(w + self.padx * 2))
        self.configure(width=self._width)

    def _on_enter(self, _e=None):
        if self._disabled:
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e=None):
        if self._disabled:
            return
        self._pressed = True
        self._draw()

    def _on_release(self, e=None):
        if self._disabled:
            return
        was = self._pressed
        self._pressed = False
        self._draw()
        inside = True
        if e is not None:
            inside = 0 <= e.x <= self._width and 0 <= e.y <= int(self.cget('height'))
        if was and inside and self.command is not None:
            self.command()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = dict(cnf, **kw)
            cnf = None
        redraw = False
        if 'text' in kw:
            self.text = kw.pop('text')
            redraw = True
        if 'command' in kw:
            self.command = kw.pop('command')
        if 'state' in kw:
            state = kw.pop('state')
            self._disabled = (state == 'disabled')
            self.configure(cursor='arrow' if self._disabled else 'hand2')
            redraw = True
        if 'kind' in kw:
            self.kind = kw.pop('kind')
            redraw = True
        if 'icon' in kw:
            self.icon = kw.pop('icon')
            redraw = True
        if kw:
            return super().configure(cnf, **kw)
        if redraw:
            self._measure()
            self._draw()
        return None

    config = configure

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self._draw()

    def _draw(self):
        t = self.app.t
        self.delete('all')
        w = self._width
        h = int(self.cget('height'))
        spec = BUTTON_KINDS.get(self.kind, BUTTON_KINDS['secondary'])
        if self._disabled:
            bg = t['card_alt'] if spec['bg'] else None
            fg = t['text_faint']
            border = t['border'] if spec['border'] else None
        elif self._pressed:
            bg = t[spec['press']] if spec['bg'] else t[spec['press']]
            fg = t[spec['fg']]
            border = t[spec['border']] if spec['border'] else None
        elif self._hover:
            bg = t[spec['hover']] if spec['bg'] else t[spec['hover']]
            fg = t[spec['fg']]
            border = t[spec['border']] if spec['border'] else None
        else:
            bg = t[spec['bg']] if spec['bg'] else None
            fg = t[spec['fg']]
            border = t[spec['border']] if spec['border'] else None
        if bg or border:
            draw_round_rect(self, 1, 1, w - 1, h - 1, self.radius,
                            fill=bg or '', outline=border or '', width=1)
        f = font(self.font_size, self.weight)
        fi = font(self.font_size + 1, 'normal', ICON_FONT)
        tw = measure(self.text, f) if self.text else 0
        iw = measure(self.icon, fi) if self.icon else 0
        gap = 6 if (self.icon and self.text) else 0
        total = iw + gap + tw
        x = (w - total) / 2.0
        cy = h / 2.0 - 1
        if self.icon:
            self.create_text(x + iw / 2.0, cy, text=self.icon, fill=fg, font=fi)
            x += iw + gap
        if self.text:
            self.create_text(x, cy, text=self.text, fill=fg, font=f, anchor='w')


PILL_KINDS = {
    'neutral': ('off_soft', 'off_fg', None),
    'ok': ('ok_soft', 'ok_fg', 'ok'),
    'warn': ('warn_soft', 'warn_fg', 'warn'),
    'err': ('err_soft', 'err_fg', 'err'),
    'accent': ('accent_soft', 'accent_soft_fg', 'accent'),
    'info': ('info_soft', 'info', 'info'),
    'purple': ('purple_soft', 'purple', 'purple'),
    'hero': ('hero_chip', 'hero_chip_fg', 'ok'),
    'hero_warn': ('hero_chip', 'hero_chip_fg', 'warn'),
    'hero_plain': ('hero_chip', 'hero_chip_fg', None),
    'solid': ('accent', 'accent_fg', None),
}


class Pill(_ThemedCanvas):
    """胶囊标签：状态、版本号、头部信息条。"""

    def __init__(self, parent, app, text='', kind='neutral', dot=False, font_size=9,
                 height=26, padx=10, bg_key=None, weight='normal'):
        super().__init__(parent, app, bg_key=bg_key, height=height, width=40)
        self.text = text
        self.kind = kind
        self.dot = dot
        self.font_size = font_size
        self.height = height
        self.padx = padx
        self.weight = weight
        self._measure()
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def _measure(self):
        f = font(self.font_size, self.weight)
        w = measure(self.text, f) + self.padx * 2
        if self.dot:
            w += 12
        self._width = int(w + 2)
        self.configure(width=self._width)

    def set(self, text=None, kind=None, dot=None):
        if text is not None:
            self.text = text
        if kind is not None:
            self.kind = kind
        if dot is not None:
            self.dot = dot
        self._measure()
        self._draw()

    def _draw(self):
        t = self.app.t
        self.delete('all')
        w = self._width
        h = self.height
        bg_k, fg_k, dot_k = PILL_KINDS.get(self.kind, PILL_KINDS['neutral'])
        draw_round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0,
                        fill=t[bg_k], outline=t[bg_k], width=1)
        f = font(self.font_size, self.weight)
        x = self.padx
        cy = h / 2.0 - 1
        if self.dot:
            dx = x + 4
            if dot_k:
                self.create_oval(dx - 3, cy - 3, dx + 3, cy + 3, fill=t[dot_k], outline='')
            x += 12
        self.create_text(x, cy, text=self.text, fill=t[fg_k], font=f, anchor='w')


class IconTile(_ThemedCanvas):
    """圆角图标底座：弹窗标题、设置分组标题用。"""

    def __init__(self, parent, app, icon=Icons.CHECK, size=38, kind='accent', bg_key=None):
        super().__init__(parent, app, bg_key=bg_key, width=size, height=size)
        self.icon = icon
        self.size = size
        self.kind = kind
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def _draw(self):
        t = self.app.t
        self.delete('all')
        s = self.size
        bg_k, fg_k, _ = PILL_KINDS.get(self.kind, PILL_KINDS['accent'])
        draw_round_rect(self, 1, 1, s - 1, s - 1, s * 0.28, fill=t[bg_k], outline=t[bg_k])
        self.create_text(s / 2.0, s / 2.0 - 1, text=self.icon, fill=t[fg_k],
                         font=font(max(10, int(s * 0.36)), 'normal', ICON_FONT))


class ToggleSwitch(_ThemedCanvas):
    """开关控件：绑定 BooleanVar，点击切换并触发 command。"""

    def __init__(self, parent, app, variable, command=None, bg_key=None, width=42, height=24):
        super().__init__(parent, app, bg_key=bg_key, width=width, height=height, cursor='hand2')
        self.variable = variable
        self.command = command
        self._sw = width
        self._sh = height
        self.bind('<Button-1>', self._toggle)
        try:
            self.variable.trace_add('write', self._on_var)
        except Exception:
            pass
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def _on_var(self, *_args):
        try:
            self._draw()
        except tk.TclError:
            pass

    def _toggle(self, _e=None):
        self.variable.set(not bool(self.variable.get()))
        if self.command is not None:
            self.command()

    def _draw(self):
        t = self.app.t
        self.delete('all')
        w, h = self._sw, self._sh
        on = bool(self.variable.get())
        track = t['accent'] if on else t['border_strong']
        draw_round_rect(self, 1, 1, w - 1, h - 1, (h - 2) / 2.0, fill=track, outline=track)
        r = h / 2.0 - 4
        cx = (w - h / 2.0) if on else (h / 2.0)
        self.create_oval(cx - r, h / 2.0 - r, cx + r, h / 2.0 + r, fill='#FFFFFF', outline='')


class Card(tk.Canvas):
    """圆角卡片容器：内容放进 card.body；expand=True 时撑满父容器并随高度伸缩。"""

    def __init__(self, parent, app, padding=16, radius=14, fill_key='card',
                 border_key='border', bg_key='bg', expand=False):
        self.app = app
        t = app.t
        super().__init__(parent, bg=t[bg_key], highlightthickness=0, bd=0)
        self.padding = padding
        self.radius = radius
        self.fill_key = fill_key
        self.border_key = border_key
        self.bg_key = bg_key
        self.expand = expand
        self.body = tk.Frame(self, bg=t[fill_key], bd=0, highlightthickness=0)
        self._win = self.create_window(padding, padding, window=self.body, anchor='nw')
        self.bind('<Configure>', self._on_canvas)
        self.body.bind('<Configure>', self._on_body)
        app._stylers.append((self, self._apply_theme))
        self._sync_height()

    def _apply_theme(self, t):
        try:
            self.configure(bg=t[self.bg_key])
            self.body.configure(bg=t[self.fill_key])
            self._redraw()
        except tk.TclError:
            pass

    def _on_canvas(self, event):
        width = max(1, event.width - self.padding * 2)
        if self.expand:
            height = max(1, event.height - self.padding * 2)
            self.itemconfigure(self._win, width=width, height=height)
        else:
            self.itemconfigure(self._win, width=width)
        self._redraw()

    def _on_body(self, _event=None):
        if not self.expand:
            self._sync_height()
        self._redraw()

    def _sync_height(self):
        try:
            want = self.body.winfo_reqheight() + self.padding * 2 + 2
            if int(self.cget('height') or 0) != want:
                self.configure(height=want)
        except tk.TclError:
            pass

    def _redraw(self):
        try:
            w = self.winfo_width()
            h = self.winfo_height()
            if w <= 2 or h <= 2:
                return
            t = self.app.t
            self.delete('bgshape')
            draw_round_rect(self, 1, 1, w - 1, h - 1, self.radius,
                            fill=t[self.fill_key], outline=t[self.border_key], width=1,
                            tags='bgshape')
            self.tag_lower('bgshape')
        except tk.TclError:
            pass

    def refresh(self):
        self._sync_height()
        self._redraw()


class ScrollFrame(tk.Frame):
    """竖向滚动容器：内容超出高度时可滚动，滚动条自动显隐。"""

    def __init__(self, master, app=None, bg_key='bg'):
        self.app = app
        self._bg_key = bg_key
        bg = app.t[bg_key] if app is not None else master.cget('bg')
        super().__init__(master, bg=bg, bd=0, highlightthickness=0)
        self.canvas = tk.Canvas(self, bg=bg, bd=0, highlightthickness=0, takefocus=0)
        self.vsb = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor='nw')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.inner.bind('<Configure>', self._on_inner)
        self.canvas.bind('<Configure>', self._on_canvas)
        self.canvas.bind('<Enter>', self._bind_wheel)
        self.canvas.bind('<Leave>', self._unbind_wheel)
        if app is not None:
            app._stylers.append((self, lambda t: self.set_background(t[bg_key])))

    def _on_inner(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        self._update_scrollbar()

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        self._update_scrollbar()

    def _update_scrollbar(self):
        try:
            need = self.inner.winfo_reqheight() > self.canvas.winfo_height() + 1
            if need and not self.vsb.winfo_ismapped():
                self.vsb.pack(side='right', fill='y')
            elif not need and self.vsb.winfo_ismapped():
                self.vsb.pack_forget()
                self.canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def _bind_wheel(self, _event=None):
        self.canvas.bind_all('<MouseWheel>', self._on_wheel)

    def _unbind_wheel(self, _event=None):
        self.canvas.unbind_all('<MouseWheel>')

    def _on_wheel(self, event):
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return
        self.canvas.yview_scroll(int(-event.delta / 120) or -1, 'units')

    def set_background(self, color):
        self.configure(bg=color)
        self.canvas.configure(bg=color)
        self.inner.configure(bg=color)


class FlowFrame(tk.Frame):
    """自动换行的流式布局：按钮多 / 窗口窄时自动折到下一行。"""

    def __init__(self, master, app, hgap=8, vgap=8, bg_key='card'):
        super().__init__(master, bg=app.t[bg_key], height=1)
        self.app = app
        self.hgap = hgap
        self.vgap = vgap
        self.bg_key = bg_key
        self._items = []
        self.bind('<Configure>', self._on_configure)
        app._stylers.append((self, lambda t: self.configure(bg=t[bg_key])))

    def add(self, widget):
        self._items.append(widget)
        self.after_idle(self.reflow)
        return widget

    def _on_configure(self, event):
        self.reflow(event.width)

    def reflow(self, width=None):
        try:
            if width is None:
                width = self.winfo_width()
            if width <= 1:
                return
            x = y = 0
            row_h = 0
            for widget in self._items:
                if not widget.winfo_exists():
                    continue
                ww = widget.winfo_reqwidth()
                hh = widget.winfo_reqheight()
                if x > 0 and x + ww > width:
                    x = 0
                    y += row_h + self.vgap
                    row_h = 0
                widget.place(x=x, y=y)
                x += ww + self.hgap
                row_h = max(row_h, hh)
            total = y + row_h
            if int(float(self.cget('height'))) != total:
                self.configure(height=total)
        except tk.TclError:
            pass


class TabBar:
    """胶囊式 Tab 栏：选中项为浅色胶囊，跟随主题重绘。"""

    def __init__(self, app, parent, bg_key='bg', pad=(0, 4), height=34, font_size=10):
        self.app = app
        self.bg_key = bg_key
        self.bar = tk.Frame(parent, bg=app.t[bg_key])
        self.bar.pack(fill='x', padx=16, pady=(8, 0))
        self.pages = tk.Frame(parent, bg=app.t[bg_key])
        self.pages.pack(fill='both', expand=True)
        self.pages.grid_rowconfigure(0, weight=1)
        self.pages.grid_columnconfigure(0, weight=1)
        self.items = {}
        self.current = None
        self._pad = pad
        self._height = height
        self._font_size = font_size
        app._stylers.append((self.bar, lambda t: self.bar.configure(bg=t[bg_key])))
        app._stylers.append((self.pages, lambda t: self.pages.configure(bg=t[bg_key])))
        app._tabbars.append(self)

    def add(self, key, text, icon=''):
        holder = tk.Frame(self.bar, bg=self.app.t[self.bg_key])
        holder.pack(side='left', padx=self._pad)
        btn = RoundButton(holder, self.app, text, lambda k=key: self.select(k),
                          kind='tab', icon=icon, font_size=self._font_size,
                          height=self._height, padx=13, radius=9, bg_key=self.bg_key)
        btn.pack()
        self.app._stylers.append((holder, lambda t, h=holder: h.configure(bg=t[self.bg_key])))
        page = tk.Frame(self.pages, bg=self.app.t[self.bg_key])
        page.grid(row=0, column=0, sticky='nsew')
        self.app._stylers.append((page, lambda t, p=page, k=self.bg_key: p.configure(bg=t[k])))
        self.items[key] = {'page': page, 'btn': btn, 'text': text}
        return page

    def select(self, key):
        if key not in self.items:
            return
        self.current = key
        self.items[key]['page'].tkraise()
        self.restyle()

    def restyle(self):
        for key, item in self.items.items():
            item['btn'].set_kind('tab_active' if key == self.current else 'tab')


class InputBox(tk.Frame):
    """带边框与聚焦高亮的输入框，.entry 是内部 tk.Entry。"""

    def __init__(self, parent, app, variable, width=20, show='', font_size=10,
                 mono=False, bg_key=None):
        self.app = app
        t = app.t
        super().__init__(parent, bg=t['input_bg'], highlightthickness=1,
                         highlightbackground=t['input_border'], highlightcolor=t['accent'])
        family = MONO_FONT if mono else UI_FONT
        self.entry = tk.Entry(self, textvariable=variable, width=width, show=show,
                              font=(family, font_size), relief='flat', bd=0,
                              bg=t['input_bg'], fg=t['input_fg'],
                              insertbackground=t['input_fg'], highlightthickness=0,
                              disabledbackground=t['card_alt'],
                              disabledforeground=t['text_faint'])
        self.entry.pack(fill='x', padx=9, pady=6)
        self.entry.bind('<FocusIn>', self._focus_in)
        self.entry.bind('<FocusOut>', self._focus_out)
        app._stylers.append((self, self._apply_theme))

    def _focus_in(self, _e=None):
        t = self.app.t
        self.configure(highlightbackground=t['accent'], highlightcolor=t['accent'])

    def _focus_out(self, _e=None):
        t = self.app.t
        self.configure(highlightbackground=t['input_border'], highlightcolor=t['accent'])

    def _apply_theme(self, t):
        try:
            self.configure(bg=t['input_bg'], highlightbackground=t['input_border'],
                           highlightcolor=t['accent'])
            self.entry.configure(bg=t['input_bg'], fg=t['input_fg'],
                                 insertbackground=t['input_fg'],
                                 disabledbackground=t['card_alt'],
                                 disabledforeground=t['text_faint'])
        except tk.TclError:
            pass

    def get(self):
        return self.entry.get()

    def focus(self):
        self.entry.focus_set()


class SegmentedControl(_ThemedCanvas):
    """分段切换控件（Trae / WorkBuddy）。"""

    def __init__(self, parent, app, options, value, command=None, bg_key='hero',
                 height=36, seg_width=104, font_size=9, chip_key='hero_chip',
                 chip_fg_key='hero_chip_fg', border_key='hero_border'):
        self.options = list(options)
        self.value = value
        self.command = command
        self.height = height
        self.seg_width = seg_width
        self.font_size = font_size
        self.chip_key = chip_key
        self.chip_fg_key = chip_fg_key
        self.border_key = border_key
        self._hover_idx = -1
        width = seg_width * len(self.options) + 8
        super().__init__(parent, app, bg_key=bg_key, width=width, height=height, cursor='hand2')
        self.bind('<Button-1>', self._on_click)
        self.bind('<Motion>', self._on_motion)
        self.bind('<Leave>', self._on_leave)
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def set_value(self, value):
        self.value = value
        self._draw()

    def _index_at(self, x):
        idx = int((x - 4) // self.seg_width)
        if 0 <= idx < len(self.options):
            return idx
        return -1

    def _on_motion(self, e):
        idx = self._index_at(e.x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._draw()

    def _on_leave(self, _e=None):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self._draw()

    def _on_click(self, e):
        idx = self._index_at(e.x)
        if idx < 0:
            return
        value = self.options[idx][0]
        if value != self.value:
            self.value = value
            self._draw()
            if self.command is not None:
                self.command(value)

    def _draw(self):
        t = self.app.t
        self.delete('all')
        w = self.seg_width * len(self.options) + 8
        h = self.height
        draw_round_rect(self, 1, 1, w - 1, h - 1, 11,
                        fill=t[self.chip_key], outline=t[self.border_key])
        f = font(self.font_size, 'bold')
        for i, (value, label) in enumerate(self.options):
            x1 = 4 + i * self.seg_width
            x2 = x1 + self.seg_width
            active = value == self.value
            if active:
                draw_round_rect(self, x1, 4, x2, h - 4, 8, fill=t['accent'], outline=t['accent'])
                fg = t['accent_fg']
            else:
                if i == self._hover_idx:
                    draw_round_rect(self, x1, 4, x2, h - 4, 8,
                                    fill=t[self.border_key], outline=t[self.border_key])
                fg = t[self.chip_fg_key]
            self.create_text((x1 + x2) / 2.0, h / 2.0 - 1, text=label, fill=fg, font=f)


class ChoiceTile(_ThemedCanvas):
    """可点击的大号选项卡片（添加账号弹窗用）。"""

    def __init__(self, parent, app, title, subtitle='', icon=Icons.CHECK, command=None,
                 kind='accent', width=236, height=92, bg_key='bg', primary=False,
                 badge=''):
        super().__init__(parent, app, bg_key=bg_key, width=width, height=height,
                         cursor='hand2')
        self.title = title
        self.subtitle = subtitle
        self.icon = icon
        self.command = command
        self.kind = kind
        self.primary = primary
        self.badge = badge
        self._hover = False
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        self.bind('<Button-1>', lambda e: self.command() if self.command else None)
        app._stylers.append((self, lambda t: self._draw()))
        self._draw()

    def _on_enter(self, _e=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._draw()

    def _draw(self):
        t = self.app.t
        self.delete('all')
        w = int(self.cget('width'))
        h = int(self.cget('height'))
        if self.primary:
            fill = t['accent_hover'] if self._hover else t['accent']
            border = fill
            title_fg = t['accent_fg']
            sub_fg = t['accent_fg']
            tile_bg, tile_fg = None, t['accent_fg']
        else:
            fill = t['accent_soft'] if self._hover else t['card']
            border = t['accent'] if self._hover else t['border_strong']
            title_fg = t['text']
            sub_fg = t['text_muted']
            tile_bg, tile_fg, _ = PILL_KINDS.get(self.kind, PILL_KINDS['accent'])
        draw_round_rect(self, 1, 1, w - 1, h - 1, 12, fill=fill, outline=border)
        if tile_bg:
            draw_round_rect(self, 14, h / 2 - 17, 48, h / 2 + 17, 9,
                            fill=t[tile_bg], outline=t[tile_bg])
            self.create_text(31, h / 2 - 1, text=self.icon, fill=t[tile_fg],
                             font=font(14, 'normal', ICON_FONT))
        else:
            draw_round_rect(self, 14, h / 2 - 17, 48, h / 2 + 17, 9,
                            fill=t['accent_hover'], outline=t['accent_hover'])
            self.create_text(31, h / 2 - 1, text=self.icon, fill=t['accent_fg'],
                             font=font(14, 'normal', ICON_FONT))
        tx = 60
        self.create_text(tx, h / 2 - 12, text=self.title, anchor='w', fill=title_fg,
                         font=font(10, 'bold'))
        if self.subtitle:
            self.create_text(tx, h / 2 + 11, text=self.subtitle, anchor='w', fill=sub_fg,
                             font=font(8))
        if self.badge:
            bw = measure(self.badge, font(7, 'bold')) + 14
            bx2 = w - 12
            bx1 = bx2 - bw
            if self.primary:
                draw_round_rect(self, bx1, 10, bx2, 26, 8, fill=t['accent_fg'], outline=t['accent_fg'])
                self.create_text((bx1 + bx2) / 2.0, 17, text=self.badge, fill=t['accent'],
                                 font=font(7, 'bold'))
            else:
                draw_round_rect(self, bx1, 10, bx2, 26, 8, fill=t['accent_soft'], outline=t['accent_soft'])
                self.create_text((bx1 + bx2) / 2.0, 17, text=self.badge, fill=t['accent_soft_fg'],
                                 font=font(7, 'bold'))


# ══════════════════════════════════════════════════════════════
# 账号列表（自绘行：状态胶囊 / 头像 / 名称 / 备注 / 积分）
# ══════════════════════════════════════════════════════════════
class AccountRow(tk.Canvas):
    def __init__(self, parent, app, data, on_click, on_double, on_context):
        self.app = app
        self.data = data
        self.selected = False
        self.hover = False
        t = app.t
        super().__init__(parent, bg=t['card'], height=66, highlightthickness=0, bd=0,
                         cursor='hand2')
        self.bind('<Configure>', lambda e: self._draw())
        self.bind('<Button-1>', lambda e: on_click(self))
        self.bind('<Double-1>', lambda e: on_double(self))
        self.bind('<Button-3>', lambda e: on_context(e, self))
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)
        app._stylers.append((self, lambda t: self._draw()))

    def _on_enter(self, _e=None):
        self.hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self.hover = False
        self._draw()

    def _draw(self):
        t = self.app.t
        try:
            self.delete('all')
            w = self.winfo_width()
            h = self.winfo_height()
        except tk.TclError:
            return
        if w <= 1 or h <= 1:
            return
        d = self.data
        bg = t['row_sel'] if self.selected else (t['row_hover'] if self.hover else t['card'])
        try:
            self.configure(bg=bg)
        except tk.TclError:
            pass
        self.create_line(16, h - 1, w - 16, h - 1, fill=t['separator'])
        if self.selected:
            draw_round_rect(self, 0, 14, 4, h - 14, 2, fill=t['accent'], outline=t['accent'])
        cy = h / 2.0
        kind = str(d.get('status_kind') or 'neutral')
        # 头像
        cx, r = 42, 18
        palettes = {
            'ok': ('ok_soft', 'ok_fg'), 'warn': ('warn_soft', 'warn_fg'),
            'err': ('err_soft', 'err_fg'), 'info': ('info_soft', 'info'),
            'accent': ('accent_soft', 'accent_soft_fg'), 'neutral': ('off_soft', 'off_fg'),
            'purple': ('purple_soft', 'purple'),
        }
        bg_k, fg_k = palettes.get(kind, palettes['neutral'])
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=t[bg_k], outline='')
        initial = (str(d.get('name') or '?').strip()[:1] or '?').upper()
        self.create_text(cx, cy - 1, text=initial, fill=t[fg_k], font=font(12, 'bold'))
        # 右侧积分
        right = w - 18
        credits = str(d.get('credits') if d.get('credits') not in (None, '') else '-')
        credit_fg = t['text_faint'] if d.get('disabled') else t['text']
        self.create_text(right, cy - 9, text=credits, anchor='e', fill=credit_fg,
                         font=font(12, 'bold'))
        label = str(d.get('credits_label') or '积分')
        self.create_text(right, cy + 11, text=label, anchor='e', fill=t['text_faint'],
                         font=font(8))
        cred_w = max(measure(credits, font(12, 'bold')), measure(label, font(8))) + 16
        # 状态胶囊
        status = str(d.get('status') or '')
        pill_font = font(8, 'bold')
        pill_w = max(46, measure(status, pill_font) + 30)
        px2 = right - cred_w
        px1 = px2 - pill_w
        pill_bg, pill_fg, dot_fg = PILL_KINDS.get(kind, PILL_KINDS['neutral'])
        draw_round_rect(self, px1, cy - 12, px2, cy + 12, 12,
                        fill=t[pill_bg], outline=t[pill_bg])
        self.create_oval(px1 + 9, cy - 3, px1 + 15, cy + 3, fill=t[dot_fg or pill_fg], outline='')
        self.create_text(px1 + 20, cy - 1, text=status, anchor='w', fill=t[pill_fg],
                         font=pill_font)
        # 中间文字
        x0 = 70
        avail = max(50, px1 - 14 - x0)
        name_font = font(10, 'bold')
        sub_font = font(8)
        name = ellipsize(str(d.get('name') or '账号'), name_font, avail)
        self.create_text(x0, cy - 10, text=name, anchor='w',
                         fill=t['text_faint'] if d.get('disabled') else t['text'],
                         font=name_font)
        sub = str(d.get('sub') or '')
        if sub:
            self.create_text(x0, cy + 10, text=ellipsize(sub, sub_font, avail), anchor='w',
                             fill=t['text_muted'], font=sub_font)


class AccountList(tk.Frame):
    """账号列表：内部可滚动，支持单选、双击、右键与上下键。"""

    def __init__(self, parent, app, on_activate=None, on_context=None, bg_key='card'):
        super().__init__(parent, bg=app.t[bg_key])
        self.app = app
        self.bg_key = bg_key
        self.on_activate = on_activate
        self.on_context = on_context
        self._rows = []
        self._widgets = []
        self._headers = []
        self._selected = None
        self._empty = ('还没有账号', '点上方「读取本机账号」自动读取，或手动添加')
        t = app.t
        self.canvas = tk.Canvas(self, bg=t[bg_key], highlightthickness=0, bd=0, takefocus=1)
        self.vsb = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.inner = tk.Frame(self.canvas, bg=t[bg_key])
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.inner.bind('<Configure>', self._on_inner)
        self.canvas.bind('<Configure>', self._on_canvas)
        self.canvas.bind('<Enter>', self._bind_wheel)
        self.canvas.bind('<Leave>', self._unbind_wheel)
        self.canvas.bind('<Up>', lambda e: self._move(-1))
        self.canvas.bind('<Down>', lambda e: self._move(1))
        self.canvas.bind('<Return>', lambda e: self._activate_selected())
        self.canvas.bind('<Button-1>', lambda e: self.canvas.focus_set())
        app._stylers.append((self, lambda t: self._apply_theme(t)))

    def _apply_theme(self, t):
        try:
            self.configure(bg=t[self.bg_key])
            self.canvas.configure(bg=t[self.bg_key])
            self.inner.configure(bg=t[self.bg_key])
            self._draw_empty()
        except tk.TclError:
            pass

    def _on_inner(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        self._update_scrollbar()

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        self._draw_empty()
        self._update_scrollbar()

    def _update_scrollbar(self):
        try:
            need = len(self._rows) > 0 and self.inner.winfo_reqheight() > self.canvas.winfo_height() + 1
            if need and not self.vsb.winfo_ismapped():
                self.vsb.pack(side='right', fill='y')
            elif not need and self.vsb.winfo_ismapped():
                self.vsb.pack_forget()
                self.canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def _bind_wheel(self, _e=None):
        self.canvas.bind_all('<MouseWheel>', self._on_wheel)

    def _unbind_wheel(self, _e=None):
        self.canvas.unbind_all('<MouseWheel>')

    def _on_wheel(self, event):
        if self.inner.winfo_reqheight() <= self.canvas.winfo_height():
            return
        self.canvas.yview_scroll(int(-event.delta / 120) or -1, 'units')

    # ---------- 数据 ----------
    def set_rows(self, rows, empty=None):
        if empty is not None:
            self._empty = empty
        self._rows = list(rows or [])
        for widget in self._widgets + self._headers:
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self._widgets = []
        self._headers = []
        keys = [str(r.get('key')) for r in self._rows]
        if self._selected not in keys:
            self._selected = None
        t = self.app.t
        last_group = None
        for row in self._rows:
            group = row.get('group')
            if group and group != last_group:
                hdr = tk.Frame(self.inner, bg=t[self.bg_key])
                tk.Label(hdr, text=group, bg=t[self.bg_key], fg=t['text_muted'],
                         font=font(9, 'bold'), anchor='w').pack(fill='x', padx=(10, 0), pady=(8, 3))
                tk.Frame(hdr, bg=t['separator'], height=1).pack(fill='x', padx=(10, 10))
                hdr.pack(fill='x')
                self._headers.append(hdr)
                last_group = group
            widget = AccountRow(self.inner, self.app, row, self._on_row_click,
                                self._on_row_double, self._on_row_context)
            widget.selected = (str(row.get('key')) == self._selected)
            widget.pack(fill='x')
            self._widgets.append(widget)
        self._draw_empty()
        self.after_idle(self._update_scrollbar)
        if self._selected is not None:
            self.select_key(self._selected)

    def _draw_empty(self):
        try:
            self.canvas.delete('empty')
            if self._rows:
                return
            w = max(self.canvas.winfo_width(), 200)
            h = max(self.canvas.winfo_height(), 180)
            t = self.app.t
            cy = h * 0.40
            self.canvas.create_oval(w / 2 - 30, cy - 30, w / 2 + 30, cy + 30,
                                    fill=t['accent_soft'], outline='', tags='empty')
            self.canvas.create_text(w / 2, cy - 1, text=Icons.PEOPLE,
                                    fill=t['accent_soft_fg'],
                                    font=font(22, 'normal', ICON_FONT), tags='empty')
            self.canvas.create_text(w / 2, cy + 58, text=self._empty[0], fill=t['text'],
                                    font=font(11, 'bold'), tags='empty')
            self.canvas.create_text(w / 2, cy + 84, text=self._empty[1], fill=t['text_muted'],
                                    font=font(9), justify='center', width=max(200, w - 80),
                                    tags='empty')
        except tk.TclError:
            pass

    # ---------- 选择 ----------
    def get_selected(self):
        return self._selected

    def select_key(self, key):
        key = str(key) if key is not None else None
        if key is not None and key not in [str(r.get('key')) for r in self._rows]:
            return
        self._selected = key
        for widget, row in zip(self._widgets, self._rows):
            widget.selected = (str(row.get('key')) == self._selected)
            widget._draw()

    def _key_of(self, widget):
        for w, row in zip(self._widgets, self._rows):
            if w is widget:
                return str(row.get('key'))
        return None

    def _on_row_click(self, widget):
        try:
            self.canvas.focus_set()
        except tk.TclError:
            pass
        self.select_key(self._key_of(widget))

    def _on_row_double(self, widget):
        key = self._key_of(widget)
        self.select_key(key)
        if key is not None and self.on_activate is not None:
            self.on_activate(key)

    def _on_row_context(self, event, widget):
        key = self._key_of(widget)
        self.select_key(key)
        if key is not None and self.on_context is not None:
            self.on_context(event, key)

    def _move(self, delta):
        keys = [str(r.get('key')) for r in self._rows]
        if not keys:
            return 'break'
        if self._selected in keys:
            idx = max(0, min(len(keys) - 1, keys.index(self._selected) + delta))
        else:
            idx = 0
        self.select_key(keys[idx])
        try:
            self._widgets[idx].focus_set()
        except Exception:
            pass
        return 'break'

    def _activate_selected(self):
        if self._selected is not None and self.on_activate is not None:
            self.on_activate(self._selected)
        return 'break'


# ══════════════════════════════════════════════════════════════
# 弹窗基类与输入提示框
# ══════════════════════════════════════════════════════════════
class DialogBase(tk.Toplevel):
    """统一风格的模态弹窗基类：标题区 + 内容区 + 底部按钮。"""

    def __init__(self, master, title):
        super().__init__(master)
        self.app = master
        self.t = master.t
        self.result = None
        self.title(title)
        self.configure(bg=self.t['bg'])
        self.resizable(False, False)
        self.transient(master)
        self.container = tk.Frame(self, bg=self.t['bg'])
        self.container.pack(fill='both', expand=True, padx=24, pady=22)
        self._built = False

    def build_header(self, title, subtitle='', icon=Icons.CHECK, kind='solid'):
        head = tk.Frame(self.container, bg=self.t['bg'])
        head.pack(fill='x')
        IconTile(head, self.app, icon, size=42, kind=kind, bg_key='bg').pack(side='left', padx=(0, 13))
        col = tk.Frame(head, bg=self.t['bg'])
        col.pack(side='left', fill='x', expand=True)
        tk.Label(col, text=title, bg=self.t['bg'], fg=self.t['text'],
                 font=(UI_FONT, 13, 'bold'), anchor='w').pack(fill='x')
        if subtitle:
            tk.Label(col, text=subtitle, bg=self.t['bg'], fg=self.t['text_muted'],
                     font=(UI_FONT, 9), justify='left', anchor='w', wraplength=560).pack(
                fill='x', pady=(3, 0))
        return head

    def build_footer(self, buttons, top_pad=18):
        """buttons: [(text, command, kind)]，靠右排列，最后一个为主按钮。"""
        bar = tk.Frame(self.container, bg=self.t['bg'])
        bar.pack(fill='x', pady=(top_pad, 0))
        for text, command, kind in reversed(buttons):
            RoundButton(bar, self.app, text, command, kind=kind, height=34, padx=16,
                        bg_key='bg').pack(side='right', padx=(8, 0))
        return bar

    def add_form_row(self, parent, label, variable, hint='', show='', width=34, row=0):
        """竖排表单行：标签在上、输入框在下、提示在最后，窄屏 / 高 DPI 下也不会撑爆弹窗。"""
        t = self.t
        holder = tk.Frame(parent, bg=t['bg'])
        holder.pack(fill='x', pady=(6, 0))
        tk.Label(holder, text=label, bg=t['bg'], fg=t['text_muted'],
                 font=(UI_FONT, 8), anchor='w').pack(fill='x')
        box = InputBox(holder, self.app, variable, width=width, show=show, bg_key='bg')
        box.pack(fill='x', pady=(3, 0))
        if hint:
            tk.Label(holder, text=hint, bg=t['bg'], fg=t['text_muted'],
                     font=(UI_FONT, 8), anchor='w', justify='left').pack(fill='x', pady=(3, 0))
        return box

    def finish(self, master, focus_widget=None, modal=True):
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
        self.geometry('+%d+%d' % (x, y))
        if modal:
            self.grab_set()
        if focus_widget is not None:
            try:
                focus_widget.focus_set()
            except Exception:
                pass


class PromptDialog(DialogBase):
    """替代 simpledialog 的单行输入弹窗。"""

    def __init__(self, master, title, prompt, initial='', hint='', ok_text='确定'):
        super().__init__(master, title)
        self.build_header(title, prompt, icon=Icons.EDIT)
        body = tk.Frame(self.container, bg=self.t['bg'])
        body.pack(fill='x', pady=(16, 0))
        self.var = tk.StringVar(value=str(initial or ''))
        self.box = InputBox(body, self.app, self.var, width=42, bg_key='bg')
        self.box.pack(fill='x')
        if hint:
            tk.Label(body, text=hint, bg=self.t['bg'], fg=self.t['text_muted'],
                     font=(UI_FONT, 8), justify='left', anchor='w', wraplength=460).pack(
                fill='x', pady=(6, 0))
        self.build_footer([('取消', self._cancel, 'secondary'),
                           (ok_text, self._ok, 'primary')])
        self.bind('<Return>', lambda e: self._ok())
        self.bind('<Escape>', lambda e: self._cancel())
        self.protocol('WM_DELETE_WINDOW', self._cancel)
        self.finish(master, self.box.entry)
        self.wait_window(self)

    def _ok(self):
        self.result = self.var.get().strip()
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    @classmethod
    def ask(cls, master, title, prompt, initial='', hint='', ok_text='确定'):
        dlg = cls(master, title, prompt, initial, hint, ok_text)
        return dlg.result


def style_ttk_scrollbars(style, t):
    """把 ttk 滚动条刷成主题色（细条、无边框）。"""
    for orient in ('Vertical', 'Horizontal'):
        style.configure('%s.TScrollbar' % orient,
                        background=t['border_strong'], troughcolor=t['bg'],
                        bordercolor=t['bg'], arrowcolor=t['text_muted'], width=9,
                        darkcolor=t['border_strong'], lightcolor=t['border_strong'],
                        relief='flat', borderwidth=0)
        style.map('%s.TScrollbar' % orient,
                  background=[('active', t['text_faint']), ('pressed', t['accent'])],
                  arrowcolor=[('active', t['text'])])
    style.configure('TCombobox', fieldbackground=t['input_bg'], background=t['card'],
                    foreground=t['text'], arrowcolor=t['text_muted'],
                    bordercolor=t['input_border'], lightcolor=t['input_border'],
                    darkcolor=t['input_border'], padding=5)
    style.map('TCombobox', fieldbackground=[('readonly', t['input_bg'])],
              foreground=[('readonly', t['text'])],
              selectbackground=[('readonly', t['input_bg'])],
              selectforeground=[('readonly', t['text'])])
