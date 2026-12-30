from tkinter import W
class Frame(W): pass
class LabelFrame(W): pass
class PanedWindow(W): pass
class Label(W): pass
class Button(W): pass
class Checkbutton(W): pass
class Scrollbar(W): pass
class Spinbox(W): _cls = "TSpinbox"
class Notebook(W):
    def __init__(s, *a, **k): super().__init__(*a, **k); s.tabs_ = []; s.sel = None
    def add(s, w, **k): s.tabs_.append(w)
    def select(s, *a): return s.sel
class Entry(W):
    _cls = "TEntry"
    def __init__(s, parent=None, *a, **k):
        super().__init__(*a, **k)
        if parent is not None and hasattr(parent, "_children"): parent._children.append(s)
class Combobox(Entry): _cls = "TCombobox"
class Treeview(W):
    def __init__(s, *a, **k): super().__init__(*a, **k); s.items = {}; s.order = []; s.sel = ()
    def insert(s, parent, idx, iid=None, **k):
        iid = iid or f"I{len(s.order)}_{id(k)}"; s.items[iid] = k; s.order.append(iid); return iid
    def delete(s, *ids):
        for i in ids: s.items.pop(i, None); s.order.remove(i)
    def get_children(s, *a): return tuple(s.order)
    def selection(s): return s.sel
    def selection_set(s, ids): s.sel = tuple([ids] if isinstance(ids, str) else ids)
    def exists(s, i): return i in s.items
    def identify_row(s, y): return s.order[0] if s.order else ""
