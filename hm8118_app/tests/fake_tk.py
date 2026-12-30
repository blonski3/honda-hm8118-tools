"""Minimal Tkinter stand-in so the GUI logic can be exercised headless (no display)."""
import sys, types


class Var:
    def __init__(self, master=None, value=None): self._v = value; self._cb = []
    def get(self): return self._v
    def set(self, v):
        self._v = v
        for cb in self._cb: cb()
    def trace_add(self, mode, cb): self._cb.append(cb)


class Widget:
    _n = 0
    def __init__(self, master=None, *a, **kw):
        Widget._n += 1; self._name = f".w{Widget._n}"; self.kw = kw; self.children_ = []
        self._mapped = False; self._cur = 0; self._tabs = []; self._rows = {}; self._sel = (); self.text = ""
        self._binds = {}
        if isinstance(master, Widget): master.children_.append(self)
    def __str__(self): return self._name
    def winfo_class(self): return type(self).__name__
    def __getattr__(self, n):
        return lambda *a, **k: None
    def pack(self, *a, **k): self._mapped = True
    def pack_forget(self): self._mapped = False
    def place(self, *a, **k): self._mapped = True
    def place_forget(self): self._mapped = False
    def grid(self, *a, **k): self._mapped = True
    def winfo_ismapped(self): return self._mapped
    def winfo_children(self): return list(self.children_)
    def destroy(self): pass
    def configure(self, **kw): self.kw.update(kw)
    config = configure
    def cget(self, k): return self.kw.get(k)
    # notebook
    def add(self, w=None, **k): self._tabs.append(str(w))
    def forget(self, w): self._tabs.remove(str(w))
    def tabs(self): return list(self._tabs)
    def index(self, what): return getattr(self, "_cur", 0)
    # treeview
    def insert(self, parent, idx, *a, values=(), tags=(), **k):
        iid = f"I{len(self._rows)+1:03d}"
        while iid in self._rows: iid += "x"
        self._rows[iid] = {"values": list(values), "tags": tags}
        return iid
    def delete(self, *items):
        for i in items: self._rows.pop(i, None)
    def get_children(self, *a): return list(self._rows)
    def item(self, iid): return self._rows[iid]
    def selection(self): return self._sel
    def get(self, *a): return self.text
    def bind(self, seq, fn=None, *a, **k): self._binds[seq] = fn


class Tk(Widget):
    def __init__(self):
        super().__init__(); self._after = []
    def after(self, ms, fn=None, *a):
        if fn: self._after.append((fn, a))
    def run_after(self, n=200):
        for _ in range(n):
            if not self._after: return
            fn, a = self._after.pop(0); fn(*a)


def install():
    tk = types.ModuleType("tkinter")
    for n in ("Text", "Label", "Toplevel", "Entry", "Frame", "Canvas", "Button"):
        setattr(tk, n, type(n, (Widget,), {}))
    tk.Tk = Tk; tk.StringVar = tk.BooleanVar = tk.IntVar = tk.DoubleVar = Var
    ttk = types.ModuleType("tkinter.ttk")
    for n in ("Frame", "Label", "Button", "Entry", "Combobox", "Checkbutton", "Radiobutton", "Notebook",
              "Treeview", "Scrollbar", "Progressbar", "LabelFrame", "PanedWindow"):
        setattr(ttk, n, type(n, (Widget,), {}))
    class Style:
        def __init__(self, *a): pass
        def __getattr__(self, n): return lambda *a, **k: None
    ttk.Style = Style
    fd = types.ModuleType("tkinter.filedialog"); fd.asksaveasfilename = fd.askopenfilename = lambda **k: ""
    mb = types.ModuleType("tkinter.messagebox")
    mb.askyesno = mb.askokcancel = lambda *a, **k: True; mb.showerror = lambda *a, **k: None
    mb.YNC = []  # answers for askyesnocancel (True / False / None); default True
    mb.YNC_LOG = []
    def _ync(*a, **k):
        mb.YNC_LOG.append(a)
        return mb.YNC.pop(0) if mb.YNC else True
    mb.askyesnocancel = _ync
    mb.WARN = []; mb.showwarning = lambda *a, **k: mb.WARN.append(a)
    tk.ttk, tk.filedialog, tk.messagebox = ttk, fd, mb
    sys.modules["sv_ttk"] = types.SimpleNamespace(set_theme=lambda *a: None)
    tk.PhotoImage = Widget
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.filedialog": fd, "tkinter.messagebox": mb})
    agg = types.ModuleType("matplotlib.backends.backend_tkagg")
    class Canvas:
        def __init__(self, fig, master=None): self.fig = fig; self.draws = 0
        def get_tk_widget(self): return Widget()
        def draw_idle(self): self.draws += 1
        def mpl_connect(self, *a): return 0
    agg.FigureCanvasTkAgg = Canvas
    sys.modules["matplotlib.backends.backend_tkagg"] = agg
    import matplotlib; matplotlib.use = lambda *a, **k: None
