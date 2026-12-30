# Minimal tkinter stub - only for headless logic tests (tests/test_gui_logic.py)
class TclError(Exception): pass
class _Var:
    def __init__(self, value=None, **k): self._v = value if value is not None else self._d
    def get(self): return self._v
    def set(self, v): self._v = v
class StringVar(_Var): _d = ""
class BooleanVar(_Var): _d = False
class W:
    _cls = "Frame"
    def __init__(self, *a, **k): self._kw = dict(k); self._children = []
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        return lambda *a, **k: None
    def __setitem__(self, k, v): self._kw[k] = v
    def __getitem__(self, k): return self._kw.get(k)
    def configure(self, **k): self._kw.update(k)
    config = configure
    def winfo_children(self): return self._children
    def winfo_class(self): return self._cls
    def __str__(self): return f".w{id(self)}"
class Tk(W):
    def after(self, ms, fn=None, *a): return "after#1"
class Toplevel(W): pass
class Label(W): pass
class Text(W):
    _cls = "Text"
    def __init__(self, *a, **k): super().__init__(*a, **k); self.buf = ""
    def insert(self, idx, s): self.buf += s
    def delete(self, a, b=None):
        if a == "1.0" and b == "end": self.buf = ""
    def get(self, a, b=None): return self.buf
    def index(self, i): return f"{self.buf.count(chr(10))+1}.0"
