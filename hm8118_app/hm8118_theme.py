"""Windows 11 look (v0.13): colours, fonts, rounded cards, sharp rendering at 125-200 % scaling, dark title bar.
Uses the 'sv-ttk' theme (Sun Valley). Without that package the app still runs with the plain 'clam' theme."""
import base64, io, sys
from tkinter import ttk
import tkinter as tk

# one palette for windows and plots (hm8118_core.DARK is updated from it in apply_theme)
PALETTES = {
    "dark": {"bg": "#202020", "panel": "#2b2b2b", "field": "#3a3a3a", "fg": "#f5f5f5", "dim": "#b8b8b8",
             "accent": "#57c8ff", "ok": "#6ccb5f", "warn": "#fcb827", "reject": "#ff8a80", "sel": "#1f4e6b",
             "tile": "#2b2b2b", "border": "#3d3d3d", "grid": "#404040", "on_accent": "#000000", "hover": "#454545",
             "button_edge": "#4a4a4a", "accent_hover": "#7bd3ff"},
    "light": {"bg": "#f3f3f3", "panel": "#ffffff", "field": "#ebebeb", "fg": "#1b1b1b", "dim": "#5a5a5a",
              "accent": "#0067c0", "ok": "#0f7b0f", "warn": "#9d5d00", "reject": "#c42b1c", "sel": "#cce4f7",
              "tile": "#ffffff", "border": "#dcdcdc", "grid": "#e0e0e0", "on_accent": "#ffffff", "hover": "#e0e0e0",
              "button_edge": "#cfcfcf", "accent_hover": "#1a75c9"},
}
C = dict(PALETTES["dark"])

WIN11 = sys.platform == "win32" and sys.getwindowsversion().build >= 22000
UI = "Segoe UI Variable Text" if WIN11 else "Segoe UI"
UI_BIG = "Segoe UI Variable Display" if WIN11 else "Segoe UI"
FONT = (UI, 10)
FONT_B = (UI, 10, "bold")
FONT_H = (UI_BIG, 13, "bold")
FONT_MID = (UI, 12)
FONT_RES = (UI_BIG, 22, "bold")
FONT_TILE = (UI_BIG, 34, "bold")
FONT_HINT = (UI, 10)
FONT_TBL = (UI, 10)
FONT_TBL_B = (UI, 9, "bold")
MONO = ("Consolas", 10)

_scale = [1.0]
_mode = ["dark"]


def enable_dpi():
    """Before the first window: Windows must not stretch (blur) the window at 125 % and more."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("hm8118.capacitor.tester")  # own taskbar icon
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware
    except Exception:  # noqa - already set / old Windows
        pass


def px(n):
    """Design pixels (100 %) -> screen pixels."""
    return int(round(n * _scale[0]))


def dark_title(win):
    """Dark title bar in the window colour (Windows 11; older systems ignore it)."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        win.update_idletasks()
        h = ctypes.windll.user32.GetParent(win.winfo_id())
        rgb = int(C["bg"][5:7] + C["bg"][3:5] + C["bg"][1:3], 16)  # COLORREF = 0x00BBGGRR
        for attr, val in ((20, int(_mode[0] == "dark")), (35, rgb)):  # DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_CAPTION_COLOR
            v = ctypes.c_int(val)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # noqa - cosmetic only
        pass


def system_mode():
    """'light' / 'dark' as set in Windows; dark elsewhere."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except Exception:  # noqa
        return "dark"


def set_icon(root):
    """Simple icon: capacitor symbol on the accent colour."""
    try:
        from PIL import Image, ImageDraw
        im = Image.new("RGBA", (256, 256), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
        d.rounded_rectangle((8, 8, 248, 248), 56, fill="#0f6cbd")
        for box in ((40, 118, 100, 138), (156, 118, 216, 138), (92, 60, 112, 196), (144, 60, 164, 196)):
            d.rounded_rectangle(box, 8, fill="#ffffff")
        root._icon = []
        for n in (64, 32, 16):
            b = io.BytesIO(); im.resize((n, n), Image.LANCZOS).save(b, "PNG")
            root._icon.append(tk.PhotoImage(master=root, data=base64.b64encode(b.getvalue())))
        root.iconphoto(True, *root._icon)
    except Exception:  # noqa - cosmetic only
        pass


class Tooltip:
    """Text shown while the pointer rests on a widget (or one of its children)."""

    def __init__(self, widget, text):
        self.w, self.text, self.win, self.job = widget, text, None, None
        for x in [widget] + list(widget.winfo_children()):
            x.bind("<Enter>", self._enter, add="+"); x.bind("<Leave>", self.hide, add="+"); x.bind("<ButtonPress>", self.hide, add="+")

    def _enter(self, _e=None):
        self.hide(); self.job = self.w.after(350, self.show)

    def show(self):
        self.job = None
        t = self.win = tk.Toplevel(self.w); t.wm_overrideredirect(True); t.configure(bg=C["border"])
        tk.Label(t, text=self.text, bg=C["field"], fg=C["fg"], font=FONT, justify="left", wraplength=px(340),
                 padx=px(10), pady=px(7)).pack(padx=1, pady=1)
        t.update_idletasks()
        x = min(self.w.winfo_rootx(), self.w.winfo_screenwidth() - t.winfo_reqwidth() - 8)
        t.wm_geometry(f"+{max(0, x)}+{self.w.winfo_rooty() + self.w.winfo_height() + 4}")

    def hide(self, _e=None):
        if self.job:
            self.w.after_cancel(self.job); self.job = None
        if self.win:
            self.win.destroy(); self.win = None


def _card_image(root, fill, back, radius=8, border=None):
    """Rounded rectangle, 9-patch source for a ttk image element."""
    from PIL import Image, ImageDraw
    r, k = px(radius), 4
    n = 2 * r + 4
    im = Image.new("RGB", (n * k, n * k), back)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, n * k - 1, n * k - 1), r * k, fill=fill, outline=border or C["border"], width=k)
    buf = io.BytesIO()
    im.resize((n, n), Image.LANCZOS).save(buf, "PNG")
    return tk.PhotoImage(master=root, data=base64.b64encode(buf.getvalue())), r


def apply_theme(root, mode="dark", zoom=1.0):
    """mode: dark / light / system. zoom: size of the whole user interface."""
    mode = system_mode() if mode == "system" else mode if mode in PALETTES else "dark"
    _mode[0] = mode
    C.update(PALETTES[mode])
    import hm8118_core as core
    core.DARK.update({k: C[k] for k in ("fg", "grid", "ok", "warn", "reject", "accent")}, bg=C["panel"], ax=C["panel"], band=C["accent"])
    try:
        _scale[0] = max(1.0, float(root.winfo_fpixels("1i")) / 96)
    except (TypeError, ValueError):  # headless tests
        _scale[0] = 1.0
    try:
        zoom = min(2.0, max(0.8, float(zoom)))
        root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * zoom)
    except (TypeError, ValueError, AttributeError):
        zoom = 1.0
    _scale[0] *= zoom
    root.configure(bg=C["bg"])
    try:
        import sv_ttk
        sv_ttk.set_theme(mode, root)
        # the theme's own handlers would put its colours into the option database and override the styles below
        if hasattr(root.tk, "eval"):  # not in the headless tests
            root.tk.eval("bind [winfo class .] <<ThemeChanged>> {}; foreach c {TEntry TCombobox TSpinbox} {bind $c <<ThemeChanged>> {}}")
        modern = True
    except ImportError:
        modern = False
    st = ttk.Style(root)
    if not modern:
        st.theme_use("clam")
        st.configure(".", fieldbackground=C["field"], bordercolor=C["panel"], lightcolor=C["panel"], darkcolor=C["panel"],
                     troughcolor=C["panel"], insertcolor=C["fg"])
        st.configure("TButton", background=C["field"], borderwidth=0)
        st.map("TButton", background=[("active", "#4a4a4a"), ("disabled", C["panel"])], foreground=[("disabled", "#777")])
        st.configure("Accent.TButton", background=C["accent"], foreground="#000")
        st.map("Accent.TButton", background=[("active", "#7bd3ff"), ("disabled", C["field"])])
        st.configure("TNotebook", background=C["bg"], borderwidth=0)
        st.configure("TNotebook.Tab", background=C["panel"])
        st.map("TNotebook.Tab", background=[("selected", C["field"])])
        st.map("TCombobox", fieldbackground=[("readonly", C["field"])], foreground=[("readonly", C["fg"])])
        for w in ("TCheckbutton", "TRadiobutton"):
            st.map(w, background=[("active", C["panel"])], indicatorcolor=[("selected", C["accent"]), ("!selected", C["field"])])
    st.configure(".", background=C["bg"], foreground=C["fg"], font=FONT, selectbackground=C["sel"], selectforeground=C["fg"],
                 insertcolor=C["fg"], insertwidth=1, borderwidth=0, relief="flat", troughcolor=C["bg"], fieldbackground=C["bg"])
    st.map(".", foreground=[("disabled", "#808080")])
    # surfaces
    st.configure("TFrame", background=C["bg"])
    st.configure("Panel.TFrame", background=C["panel"])
    st.configure("Tile.TFrame", background=C["tile"])
    for name, fill, back in (("Card.TFrame", C["panel"], C["bg"]), ("Big.TFrame", C["tile"], C["bg"]), ("TileCard.TFrame", C["tile"], C["bg"])):
        style = "HM" + name
        st.configure(style, background=fill)
        try:
            img, r = _card_image(root, fill, back)
            root._card_imgs = getattr(root, "_card_imgs", []) + [img]  # keep a reference
            st.element_create(style + ".bg", "image", img, border=r, sticky="nsew")
            st.layout(style, [(style + ".bg", {"sticky": "nsew"})])
        except Exception:  # noqa - without Pillow: square cards
            pass
    try:  # buttons with a visible surface on the cards, scaled with the display (theme images are not)
        im = {n: _card_image(root, C[f], C["panel"], 5, C[b])[0] for n, f, b in (
            ("n", "field", "button_edge"), ("h", "hover", "button_edge"), ("p", "border", "border"), ("d", "panel", "border"),
            ("an", "accent", "accent"), ("ah", "accent_hover", "accent_hover"))}
        root._card_imgs += list(im.values())
        for style, imgs in (("TButton", ("n", ("disabled", "d"), ("pressed", "p"), ("active", "h"))),
                            ("Accent.TButton", ("an", ("disabled", "d"), ("pressed", "an"), ("active", "ah")))):
            el = "HM" + style + ".bg"
            st.element_create(el, "image", im[imgs[0]], *[(state, im[n]) for state, n in imgs[1:]], border=px(5), sticky="nsew")
            st.layout(style, [(el, {"sticky": "nsew", "children": [("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})]})]})])
        st.layout("Toggle.TButton", st.layout("TButton"))
        st.map("Accent.TButton", foreground=[("disabled", "#808080")])
        st.configure("Accent.TButton", foreground=C["on_accent"])
    except Exception:  # noqa - the theme's own buttons
        pass
    # text
    st.configure("TLabel", background=C["bg"], foreground=C["fg"], font=FONT)
    for name, bg, fg, font in (
            ("Panel", "panel", "fg", FONT), ("Dim", "panel", "dim", FONT), ("Hint", "panel", "dim", FONT_HINT),
            ("H", "panel", "fg", FONT_H), ("Mid", "panel", "fg", FONT_MID), ("Bar", "bg", "dim", FONT),
            ("TileName", "tile", "dim", FONT_B), ("TileVal", "tile", "fg", FONT_TILE), ("TileUnit", "tile", "dim", (UI_BIG, 18)),
            ("TileSub", "tile", "dim", FONT_MID), ("BigStat", "tile", "fg", FONT_RES), ("BigRes", "tile", "fg", FONT_RES),
            ("Grid", "tile", "fg", ("Consolas", 11)), ("GridDim", "tile", "dim", FONT), ("GridH", "tile", "dim", FONT_B)):
        st.configure(name + ".TLabel", background=C[bg], foreground=C[fg], font=font)
    # controls
    st.configure("TButton", font=FONT, padding=(px(10), px(4)))
    st.configure("Accent.TButton", font=FONT_B, padding=(px(12), px(6)))
    st.configure("Step.TButton", font=FONT_B, padding=(px(4), px(3)))
    st.configure("Quick.TButton", font=FONT, padding=(px(2), px(3)))
    st.configure("Sect.TButton", font=FONT_B, anchor="w", padding=(px(8), px(5)))
    st.configure("Toggle.TButton", font=FONT_B, padding=(px(10), px(5)))
    for s in ("Pause.TButton", "ToggleOn.TButton"):  # active state = accent button
        try:
            st.layout(s, st.layout("Accent.TButton"))
        except Exception:  # noqa
            pass
        st.configure(s, font=FONT_B, foreground=C["on_accent"], background=C["accent"], padding=(px(10), px(5)))
        st.map(s, foreground=[("disabled", "#777"), ("!disabled", C["on_accent"])])
    for w in ("TCheckbutton", "TRadiobutton"):
        st.configure(w, background=C["panel"], foreground=C["fg"], font=FONT)
    st.configure("TNotebook.Tab", font=FONT_B, padding=(px(16), px(6)))
    # tables
    st.configure("Treeview", background=C["panel"], fieldbackground=C["panel"], foreground=C["fg"], rowheight=px(26), font=FONT)
    st.configure("Batch.Treeview", rowheight=px(21), font=FONT_TBL)
    for s in ("Treeview", "Batch.Treeview"):  # without the theme's field image the empty part has the card colour
        try:
            st.layout(s, [("Treeview.treearea", {"sticky": "nswe"})])
        except Exception:  # noqa - cosmetic only
            pass
    for s in ("Treeview.Heading", "Batch.Treeview.Heading"):
        st.configure(s, font=FONT_TBL_B, foreground=C["dim"], background=C["panel"])
    st.map("Treeview", background=[("selected", C["sel"])], foreground=[("selected", C["fg"])])
    for k, v in (("background", C["field"]), ("foreground", C["fg"]), ("font", FONT), ("selectBackground", C["sel"])):
        root.option_add(f"*TCombobox*Listbox.{k}", v)
    if sys.platform == "win32":
        import matplotlib
        matplotlib.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    for w in ("TCombobox", "TEntry"):
        root.option_add(f"*{w}.font", FONT)
    set_icon(root)
    dark_title(root)
