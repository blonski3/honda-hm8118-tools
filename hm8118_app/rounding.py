"""Lekko zaokraglone rogi jak w Windows 11 (plik identyczny w obu aplikacjach): przyciski, pola, listy, zakladki,
ramki, tabele, wykresy, kafelki, paski i slupki. Sam wyglad; bez dodatkowych pakietow.
Rounded corners for both apps. Looks only, no extra packages."""
import base64
import struct
import sys
import tkinter as tk
import weakref
import zlib
from tkinter import ttk

CONTROL, CARD = 6, 8        # promien w pikselach projektowych: kontrolki / karty i panele
_cache = {}


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _png(w, h, pixel):
    raw = b"".join(b"\0" + bytes(v for x in range(w) for v in pixel(x, y)) for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return base64.b64encode(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _cover(x, y, n, r, inset=0.0):
    """Czesc piksela (0..1) wewnatrz zaokraglonego kwadratu n x n."""
    hit = 0
    for i in range(4):
        for j in range(4):
            px_, py_ = x + (i + .5) / 4, y + (j + .5) / 4
            lo, hi, rr = inset, n - inset, max(r - inset, 0)
            if not (lo <= px_ <= hi and lo <= py_ <= hi):
                continue
            dx = max(lo + rr - px_, 0, px_ - (hi - rr))
            dy = max(lo + rr - py_, 0, py_ - (hi - rr))
            hit += dx * dx + dy * dy <= rr * rr
    return hit / 16


def box(root, fill, border, r):
    """Obraz dla elementu ttk (9 kawalkow, border=r). fill=None: puste wnetrze. Poza ksztaltem przezroczysty."""
    n = 2 * r + 48          # srodek jest kafelkowany: za maly spowalnia rysowanie duzych ramek
    b = _rgb(border or fill or "#000000")
    f = _rgb(fill) if fill else None

    def pixel(x, y):
        out = _cover(x, y, n, r)
        inn = _cover(x, y, n, r, 1.0) if border else out
        edge = out - inn
        a = edge + (inn if f else 0)
        if a <= 0:
            return (0, 0, 0, 0)
        return tuple(int(round((b[k] * edge + (f[k] if f else 0) * (inn if f else 0)) / a)) for k in range(3)) + (int(round(a * 255)),)
    return tk.PhotoImage(master=root, data=_png(n, n, pixel))


def style_controls(root, c, px):
    """Elementy ttk o jednym promieniu. c: bg, panel, field, hover, border, accent, accent_hover."""
    try:
        st = ttk.Style(root)
        r, rc = px(CONTROL), px(CARD)
        keep = root._round_imgs = []
        tag = f"R{len(_cache)}{c['bg'][1:]}"

        def element(name, normal, states, border):
            imgs = [box(root, *normal, border)] + [box(root, *look, border) for _, look in states]
            keep.extend(imgs)
            if name not in st.element_names():
                st.element_create(name, "image", imgs[0], *[(s, i) for (s, _), i in zip(states, imgs[1:])],
                                  border=border, sticky="nsew",
                                  width=2 * border + 4, height=2 * border + 4)
            return name

        def wrap(el, *children):
            return (el, {"sticky": "nsew", "children": list(children)})

        field, edge = c["field"], c["border"]
        btn = element(tag + ".btn", (field, edge),
                      [("disabled", (c["panel"], edge)), ("pressed", (edge, edge)), ("active", (c["hover"], edge))], r)
        acc = element(tag + ".acc", (c["accent"], c["accent"]),
                      [("disabled", (c["panel"], edge)), ("active", (c["accent_hover"], c["accent_hover"]))], r)
        label = ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})
        for style in ("TButton", "Danger.TButton", "Toggle.TButton"):
            st.layout(style, [wrap(btn, label)])
        for style in ("Accent.TButton", "Pause.TButton", "ToggleOn.TButton"):
            st.layout(style, [wrap(acc, label)])

        ent = element(tag + ".ent", (field, edge), [("focus", (field, c["accent"])), ("disabled", (c["panel"], edge))], r)
        st.layout("TEntry", [wrap(ent, ("Entry.padding", {"sticky": "nsew", "children": [
            ("Entry.textarea", {"sticky": "nsew"})]}))])
        st.layout("TCombobox", [wrap(ent, ("Combobox.arrow", {"side": "right", "sticky": "ns"}),
                                     ("Combobox.padding", {"expand": "1", "sticky": "nsew", "children": [
                                         ("Combobox.textarea", {"sticky": "nsew"})]}))])
        st.configure("TEntry", padding=(px(6), px(3)))
        st.configure("TCombobox", padding=(px(3), px(3)))

        tab = element(tag + ".tab", (c["bg"], None),
                      [("selected", (field, edge)), ("active", (c["panel"], None))], r)
        st.layout("TNotebook.Tab", [wrap(tab, ("Notebook.padding", {"sticky": "nsew", "children": [
            ("Notebook.label", {"sticky": ""})]}))])
        card = element(tag + ".card", (None, edge), [], rc)
        st.layout("TNotebook", [("Frame.padding", {"sticky": "nsew"})])
        st.layout("TLabelframe", [wrap(card)])
        st.configure("TNotebook", background=c["bg"], borderwidth=0, tabmargins=(0, 0, 0, px(4)))
    except Exception:  # noqa - tylko wyglad: zostaja elementy motywu
        pass


# ---------------------------------------------------------------- zwykle widzety Tk: nakladki w rogach
def _bg_of(w):
    try:
        return w.cget("bg")
    except tk.TclError:
        style = str(w.cget("style")) if "style" in w.keys() else ""
        st = ttk.Style(w)
        return st.lookup(style or w.winfo_class(), "background") or st.lookup(".", "background")


def _hex(w, color):
    return "#%02x%02x%02x" % tuple(v >> 8 for v in w.winfo_rgb(color))


def _corner(w, outer, r, sx, sy):
    key = (str(w.winfo_toplevel()), outer, r, sx, sy)
    img = _cache.get(key)
    if img is None:
        n, o = 4 * r, _rgb(outer)

        def pixel(x, y):
            x, y = (n - r + x if sx else x), (n - r + y if sy else y)
            return o + (int(round((1 - _cover(x, y, n, r)) * 255)),)
        img = _cache[key] = tk.PhotoImage(master=w, data=_png(r, r, pixel))
    return img


class _Rounder:
    def __init__(self, root, px):
        self.root, self.px = root, px
        self.items = weakref.WeakKeyDictionary()

    def inner(self, w, top):
        if isinstance(w, ttk.Treeview):
            st, s = ttk.Style(w), str(w.cget("style")) or "Treeview"
            return (st.lookup(s + ".Heading", "background") if top and "headings" in str(w.cget("show"))
                    else st.lookup(s, "fieldbackground")) or _bg_of(w.master)
        return w.cget("bg")

    def add(self, w):
        try:
            if w in self.items or not w.winfo_exists() or getattr(w, "_no_round", False):
                return
            is_tree = isinstance(w, ttk.Treeview)
            if isinstance(w, tk.Canvas) and str(w.cget("bg")) == "white":   # wykres matplotlib: tlo rysuje sam
                return
            outer = _hex(w, _bg_of(w.master))
            if not is_tree and _hex(w, w.cget("bg")) == outer:
                return
            r = self.px(CARD if isinstance(w, (tk.Canvas, tk.Text, tk.Frame, ttk.Treeview)) else CONTROL)
            r = min(r, w.winfo_height() // 2, w.winfo_width() // 2)
            if min(w.winfo_width(), w.winfo_height()) < 16 or r < 3:
                return
            labs = []
            for sx in (0, 1):
                for sy in (0, 1):
                    lb = tk.Label(w, bd=0, padx=0, pady=0, highlightthickness=0, image=_corner(w, outer, r, sx, sy),
                                  bg=self.inner(w, not sy))
                    lb._no_round = True
                    lb.bindtags((str(w),) + lb.bindtags())      # klikniecie w rogu dziala jak na widzecie
                    lb.place(relx=sx, rely=sy, anchor=("s" if sy else "n") + ("e" if sx else "w"), bordermode="outside")
                    labs.append((lb, sy))
            self.items[w] = labs
        except (tk.TclError, ValueError):
            pass

    def refresh(self):
        """Kolor wnetrza moze sie zmieniac (status, alarm): nakladki ida za nim."""
        for w, labs in list(self.items.items()):
            try:
                for lb, sy in labs:
                    col = self.inner(w, not sy)
                    if lb.cget("bg") != col:
                        lb.configure(bg=col)
            except tk.TclError:
                self.items.pop(w, None)
        self.root.after(250, self.refresh)


def round_widgets(root, px):
    """Raz po utworzeniu okna: kazdy nowy widzet (takze w oknach dodatkowych) dostaje rogi przy pokazaniu."""
    try:
        rd = root._rounder = _Rounder(root, px)
        for cls in ("Frame", "Label", "Canvas", "Text", "Treeview", "Button", "Listbox"):
            root.bind_class(cls, "<Map>", lambda e: root.after_idle(rd.add, e.widget), add="+")
        root.after(250, rd.refresh)
    except Exception:  # noqa - tylko wyglad
        pass


def round_window(win):
    """Okno bez ramki (dymek): Windows 11 zaokragla je tylko na zyczenie."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        h = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        v = ctypes.c_int(3)  # DWMWCP_ROUNDSMALL
        ctypes.windll.dwmapi.DwmSetWindowAttribute(h, 33, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:  # noqa
        pass


# ---------------------------------------------------------------- slupki na wykresach matplotlib
def round_bars(bars, radius=4):
    """Lekko zaokragla slupki (promien w pikselach przy 96 dpi); wysokosc, kolory i trafianie myszka bez zmian."""
    from matplotlib.patches import Rectangle
    from matplotlib.path import Path

    class Rounded(Rectangle):
        def get_path(self):
            p = self.get_transform().transform([(0, 0), (1, 1)])
            w, h = abs(p[1][0] - p[0][0]), abs(p[1][1] - p[0][1])
            if not (w > 0 and h > 0):
                return Path.unit_rectangle()
            r = min(radius * self.figure.dpi / 96, w / 2, h / 2)
            x, y = r / w, r / h
            verts = [(x, 0), (1 - x, 0), (1, 0), (1, y), (1, 1 - y), (1, 1), (1 - x, 1), (x, 1), (0, 1), (0, 1 - y),
                     (0, y), (0, 0), (x, 0), (x, 0)]
            m, l, c, z = Path.MOVETO, Path.LINETO, Path.CURVE3, Path.CLOSEPOLY
            return Path(verts, [m, l, c, c, l, c, c, l, c, c, l, c, c, z])

    for b in bars:
        b.__class__ = Rounded
        b.stale = True
    return bars
