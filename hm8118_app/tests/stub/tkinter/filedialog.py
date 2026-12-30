NEXT = []
def asksaveasfilename(**k): return NEXT.pop(0) if NEXT else ""
def askopenfilename(**k): return NEXT.pop(0) if NEXT else ""
