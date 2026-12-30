"""Czcionka interfejsu i wykresow do wyboru (plik identyczny w obu aplikacjach). Widzety dostaja nazwy czcionek Tk,
wiec zmiana dziala od razu. UI font chosen by the user; widgets use named Tk fonts, so a change applies at once."""
import sys
import tkinter as tk
from tkinter import ttk
try:
    import tkinter.font as tkfont
except ImportError:                          # testy bez okna (zastepczy tkinter)
    tkfont = None

WIN11 = sys.platform == "win32" and sys.getwindowsversion().build >= 22000
_root, _family = None, ""
_specs = {}                                  # nazwa -> (rozmiar, "normal" / "bold" / "semi", cyfry, duza)
_fams = set()


def f(size, weight="normal", num=False):
    """Nazwa czcionki Tk o danym rozmiarze. num=True: odczyt liczbowy, cyfry musza miec rowna szerokosc."""
    name = f"app{size}{weight[0]}{'n' if num else ''}"
    if name not in _specs:
        _specs[name] = (size, weight, num)
        _make(name)
    return name


def default_family(size=10):
    if WIN11:
        return "Segoe UI Variable Display" if size >= 13 else "Segoe UI Variable Text"
    return "Segoe UI"


def families(root):
    return sorted({n for n in tkfont.families(root) if not n.startswith("@")}, key=str.lower)


def tabular(root, family):
    """Czy wszystkie cyfry maja te sama szerokosc."""
    font = tkfont.Font(root=root, family=family, size=40)
    return len({font.measure(d * 8) for d in "0123456789"}) == 1


def _spec(name):
    size, weight, num = _specs[name]
    fam = _family
    if fam and num and not tabular(_root, fam):
        fam = ""                             # liczby nie moga skakac: zostaje czcionka domyslna
    fam = fam or default_family(size)
    if weight == "semi":
        semi = "Segoe UI Semibold" if not _family else fam + " Semibold"
        if semi in _fams:
            return {"family": semi, "size": size, "weight": "normal"}
        weight = "bold"
    return {"family": fam, "size": size, "weight": weight}


def _make(name):
    if _root is None:
        return
    try:
        if name in tkfont.names(_root):
            tkfont.nametofont(name, root=_root).configure(**_spec(name))
        else:                                # tk.call: czcionka nie znika razem z obiektem Pythona
            opts = [x for k, v in _spec(name).items() for x in ("-" + k, v)]
            _root.tk.call("font", "create", name, *opts)
    except Exception:  # noqa - testy bez okna
        pass


def init(root, family=""):
    """Przed budowa okna. Brak wybranej czcionki w systemie = domyslna."""
    global _root
    _root = root
    use(family)


def use(family):
    global _family, _fams
    try:
        _fams = set(families(_root))
    except Exception:  # noqa - testy bez okna
        _fams = set()
    _family = family if family in _fams else ""
    for name in list(_specs):
        _make(name)
    try:                                     # czcionki standardowe Tk i motywu
        fam = _family or default_family()
        for n in tkfont.names(_root):
            if n.startswith("SunValley") or n in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont", "TkTooltipFont"):
                tkfont.nametofont(n, root=_root).configure(family=fam)
    except Exception:  # noqa
        pass


def mpl():
    """Lista rodzin dla matplotlib (brakujace znaki bierze z kolejnych)."""
    from matplotlib import font_manager
    have = {x.name for x in font_manager.fontManager.ttflist}
    return [n for n in (_family, "Segoe UI") if n in have] + ["DejaVu Sans"]


def picker(parent, current, on_save, texts, hint_style="TLabel", wrap=420):
    """Lista zainstalowanych czcionek, podglad, zapis i powrot do domyslnej. texts: default, save, reset, note."""
    box = ttk.Frame(parent, style=parent.cget("style") or "TFrame")
    if not _fams:                            # testy bez okna
        return box
    values = [texts["default"]] + families(_root)
    var = tk.StringVar(value=current if current in values else texts["default"])
    cb = ttk.Combobox(box, textvariable=var, values=values, state="readonly", width=30)
    cb.pack(anchor="w")
    sample = tk.StringVar(value="Zażółć gęślą jaźń · Abc Ω δ\n0123456789   1111111   0000000")
    preview = tkfont.Font(root=_root, size=14)
    ttk.Label(box, textvariable=sample, font=preview, style=hint_style).pack(anchor="w", pady=8)
    note = ttk.Label(box, text="", style=hint_style, wraplength=wrap, justify="left")
    note.pack(anchor="w")

    def show(*_):
        fam = var.get() if var.get() in _fams else ""
        preview.configure(family=fam or default_family())
        note.configure(text="" if not fam or tabular(_root, fam) else texts["note"])

    def save(value):
        var.set(value or texts["default"]); show()
        use(value)
        on_save(_family)

    cb.bind("<<ComboboxSelected>>", show)
    row = ttk.Frame(box, style=box.cget("style"))
    row.pack(anchor="w", pady=(6, 0))
    ttk.Button(row, text=texts["save"], style="Accent.TButton",
               command=lambda: save(var.get() if var.get() in _fams else "")).pack(side="left")
    ttk.Button(row, text=texts["reset"], command=lambda: save("")).pack(side="left", padx=6)
    box._keep = (preview, var, sample)
    show()
    return box
