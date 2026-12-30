LOG = []
def _m(name):
    def f(*a, **k): LOG.append((name,) + a); return True
    return f
showinfo = _m("info"); showwarning = _m("warn"); showerror = _m("error"); askyesno = _m("yesno"); askokcancel = _m("okcancel")
askyesnocancel = _m("yesnocancel")
