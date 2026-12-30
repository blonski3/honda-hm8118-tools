class FigureCanvasTkAgg:
    def __init__(self, fig, master=None): self.fig = fig
    def draw_idle(self): self.fig.canvas.draw()
    def get_tk_widget(self):
        from tkinter import W; return W()
class NavigationToolbar2Tk:
    def __init__(self, *a, **k): pass
    def update(self): pass
    def pack(self, **k): pass
