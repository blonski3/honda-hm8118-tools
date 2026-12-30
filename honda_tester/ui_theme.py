"""Wyglad Windows 11: ten sam zestaw kolorow co aplikacja HM8118 (motyw ciemny), ostry obraz przy 125-200 %,
ciemny pasek tytulu, ikona. Motyw 'sv-ttk' (Sun Valley); bez tego pakietu zostaje zwykly motyw 'clam'."""
import sys
import tkinter as tk
from tkinter import ttk

import fonts
import rounding

BG, PANEL, CARD, HOVER, BORDER = "#202020", "#2b2b2b", "#3a3a3a", "#454545", "#3d3d3d"
SURF, ZEBRA, GRID = "#272727", "#2d2d2d", "#3b3b3b"          # tlo wykresow i list, co drugi wiersz, siatka
FG, MUTED, OFF = "#f5f5f5", "#b8b8b8", "#808080"
ACC, ACC2, ON_ACC, SEL = "#57c8ff", "#7bd3ff", "#000000", "#1f4e6b"

_scale = [1.0]


def enable_dpi():
    """Przed pierwszym oknem: Windows nie rozciaga (nie rozmazuje) okna przy 125 % i wiecej."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("honda.d16y7.tester")  # wlasna ikona na pasku
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # juz ustawione / stary Windows
        pass


def px(n):
    """Piksele projektowe (100 %) -> piksele ekranu."""
    return int(round(n * _scale[0]))


def dark_title(win):
    """Ciemny pasek tytulu w kolorze okna (Windows 11; starsze systemy ignoruja)."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        win.update_idletasks()
        h = ctypes.windll.user32.GetParent(win.winfo_id())
        rgb = int(BG[5:7] + BG[3:5] + BG[1:3], 16)  # COLORREF = 0x00BBGGRR
        for attr, val in ((20, 1), (35, rgb)):  # DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_CAPTION_COLOR
            v = ctypes.c_int(val)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(h, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # tylko kosmetyka
        pass


def _icon(root):
    """Prosta ikona: wskazowka obrotomierza na kolorze akcentu."""
    n = 32
    img = tk.PhotoImage(master=root, width=n, height=n)
    for y in range(n):
        for x in range(n):
            d = ((x - 15.5) ** 2 + (y - 15.5) ** 2) ** 0.5
            if d <= 15.5:
                needle = y <= 17 and abs((x - 15.5) - (15.5 - y)) <= 2.2 and d <= 11
                img.put("#ffffff" if needle or 10 <= d <= 12.5 and y < 20 or d <= 3 else "#0f6cbd", (x, y))
    root._icon = img
    root.iconphoto(True, img)


def apply(root, font, small_bold):
    """Style ttk calej aplikacji. Zwraca True, gdy dziala sv-ttk."""
    _scale[0] = max(1.0, float(root.winfo_fpixels("1i")) / 96)
    root.configure(bg=BG)
    try:
        import sv_ttk
        sv_ttk.set_theme("dark", root)
        # wlasne procedury motywu nadpisalyby nasze kolory
        root.tk.eval("bind [winfo class .] <<ThemeChanged>> {}; foreach c {TEntry TCombobox TSpinbox} {bind $c <<ThemeChanged>> {}}")
        modern = True
    except ImportError:
        modern = False
    s = ttk.Style(root)
    if not modern:
        s.theme_use("clam")
        s.configure(".", fieldbackground=CARD, bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL, insertcolor=FG)
        s.configure("TButton", background=CARD, borderwidth=0)
        s.map("TButton", background=[("active", HOVER)])
        s.configure("Accent.TButton", background=ACC, foreground=ON_ACC)
        s.map("Accent.TButton", background=[("active", ACC2)])
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background=PANEL)
        s.map("TNotebook.Tab", background=[("selected", CARD)])
        s.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
    s.configure(".", background=BG, foreground=FG, font=font, selectbackground=SEL, selectforeground=FG)
    s.map(".", foreground=[("disabled", OFF)])
    s.configure("TFrame", background=BG); s.configure("Panel.TFrame", background=PANEL)
    s.configure("TLabel", background=BG, foreground=FG); s.configure("Panel.TLabel", background=PANEL)
    s.configure("Muted.TLabel", foreground=MUTED); s.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
    s.configure("Title.TLabel", background=PANEL, font=fonts.f(14, "semi"))
    s.configure("TButton", font=font, padding=(px(10), px(4)), width=-1)
    s.configure("Accent.TButton", font=small_bold, padding=(px(12), px(5)))
    if modern:  # przycisk kasowania: czerwony napis, zeby nie mylic ze zwyklym
        s.layout("Danger.TButton", s.layout("TButton"))
    s.configure("Danger.TButton", foreground="#ff8a80", padding=(px(10), px(4)))
    s.configure("TNotebook.Tab", font=small_bold, padding=(px(14), px(6)))
    for w in ("TCheckbutton", "TRadiobutton"):
        s.configure(w, background=BG, foreground=FG); s.configure("Panel." + w, background=PANEL, foreground=FG)
    s.configure("TLabelframe.Label", background=BG, foreground=MUTED, font=small_bold)
    s.configure("Treeview", background=SURF, fieldbackground=SURF, foreground=FG, rowheight=px(26), borderwidth=0, font=font)
    s.map("Treeview", background=[("selected", SEL)], foreground=[("selected", FG)])
    s.configure("Treeview.Heading", background=PANEL, foreground=MUTED, font=small_bold, padding=(px(4), px(4)))
    s.configure("TPanedwindow", background=BG); s.configure("Sash", sashthickness=px(6), background=PANEL)
    for k, v in (("background", CARD), ("foreground", FG), ("font", font), ("selectBackground", SEL)):
        root.option_add(f"*TCombobox*Listbox.{k}", v)
    for w in ("TEntry", "TCombobox"):
        root.option_add(f"*{w}.font", font)
    root.option_add("*Toplevel.background", BG)
    root.bind_class("Toplevel", "<Map>", lambda e: dark_title(e.widget), add="+")
    rounding.style_controls(root, {"bg": BG, "panel": PANEL, "field": CARD, "hover": HOVER, "border": BORDER,
                                   "accent": ACC, "accent_hover": ACC2}, px)
    rounding.round_widgets(root, px)
    _icon(root)
    dark_title(root)
    return modern


def scale_columns(widget):
    """Szerokosci kolumn list sa w pikselach - przy 150 % trzeba je powiekszyc razem z czcionka."""
    if _scale[0] == 1.0:
        return
    if isinstance(widget, ttk.Treeview):
        for c in ("#0",) + tuple(widget["columns"]):
            widget.column(c, width=px(widget.column(c, "width")))
    for child in widget.winfo_children():
        scale_columns(child)
