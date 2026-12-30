"""HM8118 LCR bridge - C/ESR meter, capacitor sorting, sweeps, HTML report.  Run:  run_app.bat  (or python hm8118_app.py)"""
import datetime, json, math, os, queue, re, sys, threading, time, traceback, webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
except ImportError:
    print("Missing matplotlib. Run setup_venv.bat, or install for THIS interpreter:\n  " + sys.executable + " -m pip install -r requirements.txt")
    raise

import hm8118_core as core
from hm8118_core import fmt_si, fmt_uF, fmt_freq, fmt_ohm
import hm8118_analysis as ana
import reform_dp832 as reform
from hm8118_ui import BIN_COLORS, C, UiExt

FONT = ("Segoe UI", 11)
FONT_B = ("Segoe UI", 11, "bold")
FONT_BIG = ("Segoe UI", 22, "bold")
FONT_MID = ("Segoe UI", 14)
FONT_TILE = ("Segoe UI", 34, "bold")
MONO = ("Consolas", 11)
FONT_TBL = ("Segoe UI", 10)
FONT_TBL_B = ("Segoe UI", 10, "bold")
FREQ_LABELS = [fmt_freq(f) for f in core.HM_FREQS]
QUICK_FC = (100, 1e3, 10e3)               # C / D (C at 100 kHz is meaningless for electrolytics)
QUICK_FE = (100, 1e3, 10e3, 100e3)        # ESR
CAP_TYPES = {"General purpose": "general", "Low-ESR": "low_esr"}
NO_V = "—"


def apply_dark_theme(root):
    root.configure(bg=C["bg"])
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=C["bg"], foreground=C["fg"], fieldbackground=C["field"], font=FONT,
                 bordercolor=C["panel"], lightcolor=C["panel"], darkcolor=C["panel"], troughcolor=C["panel"],
                 selectbackground=C["sel"], selectforeground="#fff", insertcolor=C["fg"])
    st.configure("TFrame", background=C["bg"])
    st.configure("Panel.TFrame", background=C["panel"])
    st.configure("Tile.TFrame", background=C["tile"])
    st.configure("TLabel", background=C["bg"], foreground=C["fg"])
    st.configure("Panel.TLabel", background=C["panel"])
    st.configure("Dim.TLabel", foreground=C["dim"], background=C["panel"])
    st.configure("Hint.TLabel", foreground=C["dim"], background=C["panel"], font=("Segoe UI", 9))
    st.configure("Sect.TButton", anchor="w", font=FONT_B, padding=(8, 5), foreground=C["accent"])
    st.configure("BigRes.TLabel", font=("Segoe UI", 22, "bold"), background=C["tile"])
    st.configure("H.TLabel", font=("Segoe UI", 12, "bold"), foreground=C["accent"], background=C["panel"])
    st.configure("Big.TLabel", font=FONT_BIG, background=C["panel"])
    st.configure("Mid.TLabel", font=FONT_MID, background=C["panel"])
    st.configure("TileName.TLabel", font=("Segoe UI", 12, "bold"), foreground=C["dim"], background=C["tile"])
    st.configure("TileVal.TLabel", font=FONT_TILE, foreground=C["fg"], background=C["tile"])
    st.configure("TileUnit.TLabel", font=("Segoe UI", 20, "bold"), foreground=C["dim"], background=C["tile"])
    st.configure("TileSub.TLabel", font=("Segoe UI", 12), foreground=C["dim"], background=C["tile"])
    st.configure("Grid.TLabel", font=("Consolas", 12), background=C["tile"], foreground=C["fg"])
    st.configure("GridDim.TLabel", font=("Segoe UI", 10), background=C["tile"], foreground=C["dim"])
    st.configure("GridH.TLabel", font=FONT_B, background=C["tile"], foreground=C["accent"])
    st.configure("TLabelframe", background=C["panel"], bordercolor=C["field"])
    st.configure("TLabelframe.Label", background=C["panel"], foreground=C["accent"], font=FONT_B)
    st.configure("TButton", background=C["field"], foreground=C["fg"], padding=(10, 5), borderwidth=0)
    st.map("TButton", background=[("active", "#4a4d55"), ("disabled", C["panel"])],
           foreground=[("disabled", "#666")])
    st.configure("Step.TButton", padding=(6, 3), font=("Segoe UI", 12, "bold"))
    st.configure("Quick.TButton", padding=(2, 5), font=("Segoe UI", 10, "bold"))
    st.configure("Accent.TButton", background="#0277bd", foreground="#fff", font=FONT_B, padding=(12, 8))
    st.map("Accent.TButton", background=[("active", "#0288d1"), ("disabled", "#37474f")])
    st.configure("Pause.TButton", background="#ef6c00", foreground="#fff", font=FONT_B, padding=(12, 8))
    st.map("Pause.TButton", background=[("active", "#f57c00")])
    st.configure("Toggle.TButton", background=C["field"], foreground=C["fg"], font=FONT_B, padding=(10, 6))
    st.configure("ToggleOn.TButton", background="#2e7d32", foreground="#fff", font=FONT_B, padding=(10, 6))
    st.map("ToggleOn.TButton", background=[("active", "#388e3c")])
    st.configure("TCheckbutton", background=C["panel"], foreground=C["fg"])
    st.map("TCheckbutton", background=[("active", C["panel"])], indicatorcolor=[("selected", C["accent"]), ("!selected", C["field"])])
    st.configure("TRadiobutton", background=C["panel"], foreground=C["fg"])
    st.map("TRadiobutton", background=[("active", C["panel"])], indicatorcolor=[("selected", C["accent"]), ("!selected", C["field"])])
    st.configure("TEntry", fieldbackground=C["field"], foreground=C["fg"], padding=4)
    st.configure("TCombobox", fieldbackground=C["field"], foreground=C["fg"], background=C["field"],
                 arrowcolor=C["fg"], padding=4)
    st.map("TCombobox", fieldbackground=[("readonly", C["field"])], foreground=[("readonly", C["fg"])],
           selectbackground=[("readonly", C["field"])])
    root.option_add("*TCombobox*Listbox.background", C["field"])
    root.option_add("*TCombobox*Listbox.foreground", C["fg"])
    root.option_add("*TCombobox*Listbox.font", FONT)
    root.option_add("*TCombobox*Listbox.selectBackground", C["sel"])
    st.configure("TNotebook", background=C["bg"], borderwidth=0)
    st.configure("TNotebook.Tab", background=C["panel"], foreground=C["dim"], padding=(16, 7), font=FONT_B)
    st.map("TNotebook.Tab", background=[("selected", C["field"])], foreground=[("selected", C["accent"])])
    st.configure("Treeview", background=C["panel"], fieldbackground=C["panel"], foreground=C["fg"],
                 rowheight=26, font=FONT)
    st.configure("Treeview.Heading", background=C["field"], foreground=C["fg"], font=FONT_B)
    st.configure("Batch.Treeview", background=C["panel"], fieldbackground=C["panel"], foreground=C["fg"],
                 rowheight=20, font=FONT_TBL)
    st.configure("Batch.Treeview.Heading", background=C["field"], foreground=C["fg"], font=FONT_TBL_B, padding=(2, 2))
    st.map("Treeview", background=[("selected", C["sel"])])
    st.configure("Vertical.TScrollbar", background=C["field"], arrowcolor=C["fg"])
    st.configure("Horizontal.TProgressbar", background=C["accent"], troughcolor=C["panel"])


def text_widget(parent, **kw):
    return tk.Text(parent, bg=C["panel"], fg=C["fg"], insertbackground=C["fg"], font=MONO, relief="flat",
                   selectbackground=C["sel"], **kw)


def _fnum(v, fmt=".4f"):
    return "—" if v is None or not math.isfinite(v) else format(v, fmt)


class App(UiExt, tk.Tk):
    CAP_TYPES = CAP_TYPES

    def __init__(self):
        super().__init__()
        self.title(f"HM8118 LCR — capacitor tester   v{core.APP_VERSION}   ·   {core.APP_AUTHOR}")
        self.geometry("1500x920")
        self.minsize(1100, 720)
        apply_dark_theme(self)
        self.cfg = core.load_config()
        self.ev = self.cfg["eval"]
        try:
            self.ref = core.Reference()
        except Exception as e:
            self.ref = None
            print("esr_reference.json:", e)
        self.inst = None
        self.busy = False
        self.stop_flag = threading.Event()
        self.uiq = queue.Queue()
        self.batches = [self._new_batch("Batch 1")]
        self.batch = self.batches[0]
        self._desc_pending = False  # nominal / rated V in the UI differ from a batch that already has parts
        self.traces = []
        self.rlc_log = []
        self.rlc_ref = None
        self._rlc_last = None
        self._cont = False
        self._cont_after = None
        self._auto_on = False
        self._cal = None  # calibration wizard state
        self._redraw_pending = {}
        self._discharge_warned = False
        self._cal_offered = False
        self.sweep_ref = {}  # sweep kind -> reference trace
        self._circ_checked = False  # bridge display SER verified this session
        self._iid_of = {}  # batch part id -> tree row
        self._tip = None  # hover tooltip on the batch plot
        self._tip_key = None
        self.op_name = None  # running operation, for messages
        self._after_reform = False  # a part was charged by the DP832A: ask before the next measurement
        self._reform = None
        self._sort = (None, False)  # table sorting (column, descending); None = measurement order
        self._build()
        self.bind_shortcuts()
        self.restore_window()
        self.after(50, self._poll)
        self.after(250, self._offer_restore)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.cfg.get("first_run", True):
            self.show_drawer(True)
        if self.cfg.get("auto_connect", True):
            self.after(300, self.auto_connect)
        self.refresh_batch()

    # ---------------------------------------------------------------- infra
    def _new_batch(self, name):
        return {"name": name, "nominal": None, "v_rated": None, "f_c": float(self.cfg.get("f_c", 100.0)),
                "f_esr": float(self.cfg.get("f_esr", 10e3)), "items": []}

    def ui(self, fn, *a):
        self.uiq.put((fn, a))

    def _poll(self):
        try:
            while True:
                fn, a = self.uiq.get_nowait()
                try:
                    fn(*a)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(40, self._poll)

    def busy_text(self):
        return f"{self.op_name or 'A measurement'} is running – wait, or press Esc to stop it"

    def run_job(self, fn, *a, need_inst=True, done=None, wait=False, name="Measurement", long=None):
        """name: for messages. long: 'bar' = running progress bar, 'steps' = the job sets the progress itself."""
        if self.busy:
            if wait:
                self.after(100, lambda: self.run_job(fn, *a, need_inst=need_inst, done=done, wait=True, name=name, long=long))
            else:
                self.status(self.busy_text(), C["warn"])
            return False
        if need_inst and not self.inst:
            self.status("Not connected – open ⚙ Setup or enable Simulator", C["reject"]); self.show_drawer(True); return False
        self.busy = True
        self.op_name = name
        if long:
            self.op_begin(name, long == "bar")
        self.stop_flag.clear()

        def w():
            try:
                fn(*a)
            except core.NoDut as e:
                self.ui(self.status, str(e), C["warn"])
                self.ui(self.log, f"{e}  raw: {e.raw!r}")
            except Exception as e:
                self.ui(self.status, core.user_error(e), C["reject"])
                self.ui(self.log, traceback.format_exc())
            finally:
                self.busy = False
                if long:
                    self.ui(self.op_end)
                if done:
                    self.ui(done)
        threading.Thread(target=w, daemon=True).start()
        return True

    def status(self, s, color=None):
        s = str(s).replace("\n", " ")
        if len(s) > 110:
            self.log(s); s = s[:107] + "…"
        self.status_lbl.configure(text=s, foreground=color or C["fg"])

    def log(self, s):
        if hasattr(self, "log_txt"):
            self.log_txt.insert("end", s.rstrip() + "\n"); self.log_txt.see("end")

    def inst_log(self, s):
        if self.cfg.get("advanced"):
            self.ui(self.log, s)

    def schedule_redraw(self, key, fn, delay=700):
        if self._redraw_pending.get(key):
            return
        self._redraw_pending[key] = True

        def go():
            self._redraw_pending[key] = False
            fn()
        self.after(delay, go)

    def _tab(self):
        try:
            return self.nb.index("current")
        except Exception:
            return 0

    # ---------------------------------------------------------------- layout
    def _build(self):
        top = ttk.Frame(self, style="Panel.TFrame", padding=(10, 6))
        top.pack(side="top", fill="x")
        self.conn_dot = tk.Label(top, text="●", font=("Segoe UI", 16), bg=C["panel"], fg=C["reject"])
        self.conn_dot.pack(side="left")
        self.conn_lbl = ttk.Label(top, text="Disconnected", style="Panel.TLabel", font=FONT_B)
        self.conn_lbl.pack(side="left", padx=(4, 20))
        ttk.Label(top, text="⚠ Discharge capacitors before connecting", style="Panel.TLabel",
                  foreground=C["warn"], font=FONT_B).pack(side="right", padx=(10, 10))
        ttk.Label(top, text=f"v{core.APP_VERSION} · {core.APP_AUTHOR}", style="Dim.TLabel").pack(side="right", padx=(10, 2))
        ttk.Button(top, text="⚙ Setup", command=lambda: self.show_drawer(None)).pack(side="right", padx=3)
        ttk.Button(top, text="\U0001F4C4 HTML report", command=self.make_report).pack(side="right", padx=3)
        ttk.Button(top, text="Load session", command=self.load_session).pack(side="right", padx=3)
        ttk.Button(top, text="Save session", command=self.save_session).pack(side="right", padx=3)
        # second row: Stop and progress first, so that a long status text never pushes them out
        row = ttk.Frame(self, style="Panel.TFrame", padding=(14, 0, 10, 6)); row.pack(side="top", fill="x")
        self.btn_stop = ttk.Button(row, text="■ Stop (Esc)", command=self.stop_all, state="disabled")
        self.btn_stop.pack(side="right", padx=3)
        self.prog = ttk.Progressbar(row, length=260, mode="determinate")
        self.prog.pack(side="right", padx=10)
        self.status_lbl = ttk.Label(row, text="", style="Panel.TLabel")
        self.status_lbl.pack(side="left", fill="x", expand=True)

        # shared capacitor description (meter + batch)
        self.v_nom = tk.StringVar(value=NO_V)  # no default - user enters the part under test
        self.v_vr = tk.StringVar(value=NO_V)
        self.v_ctype = tk.StringVar(value=next(k for k, v in CAP_TYPES.items() if v == self.ev.get("cap_type", "general")))
        # test frequencies for C/D and ESR (shared by meter and batch; default 100 Hz / 10 kHz)
        self.v_fc = tk.StringVar(value=fmt_freq(core.snap_freq(self.cfg.get("f_c", 100))))
        self.v_fesr = tk.StringVar(value=fmt_freq(core.snap_freq(self.cfg.get("f_esr", 10e3))))

        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.nb = ttk.Notebook(self.body)
        self.nb.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        # Setup drawer slides OVER the content (place), it does not push the tabs aside
        self.drawer = ttk.Frame(self.body, style="Panel.TFrame", padding=10)
        self._drawer_on = False
        self._build_drawer(self.drawer)
        self._tab_rlc()
        self._tab_batch()
        self._tab_sweep()
        self._adv_tabs = []
        self._build_advanced()
        self.set_advanced(self.cfg.get("advanced", False))
        self.nb.select(0)
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())
        self.bind("<F5>", lambda e: self.on_f5())
        for v in (self.v_nom, self.v_vr, self.v_ctype):
            v.trace_add("write", lambda *a: self.schedule_redraw("capdesc", self._capdesc_changed, 400))
        for v in (self.v_fc, self.v_fesr):
            v.trace_add("write", lambda *a: self.schedule_redraw("freqs", self._freqs_changed, 300))

    def on_f5(self):
        t = self._tab()
        if t == 0:
            self.rlc_once()
        elif t == 1:
            self.measure_next()

    def _tab_changed(self):
        if self._tab() != 0 and self._cont:
            self.stop_cont()

    def _freqs_changed(self):
        try:
            self.cfg["f_c"], self.cfg["f_esr"] = self._fc(), self._fesr()
        except ValueError:
            return
        core.save_config(self.cfg)
        self.read_batch_params()
        self._rlc_clear_values(); self._rlc_ref_info()

    def show_drawer(self, show):
        vis = self._drawer_on
        if show is None:
            show = not vis
        if show and not vis:
            self.drawer.place(relx=1.0, rely=0.0, anchor="ne", relheight=1.0, width=420)
            self.drawer.lift()
            self._drawer_on = True
        elif not show and vis:
            self.drawer.place_forget()
            self._drawer_on = False
            if self.cfg.get("first_run", True):
                self.cfg["first_run"] = False; core.save_config(self.cfg)

    def _row(self, parent, label, widget_fn, **kw):
        f = ttk.Frame(parent, style="Panel.TFrame")
        f.pack(fill="x", pady=2)
        ttk.Label(f, text=label, style="Panel.TLabel", width=kw.pop("lw", 14)).pack(side="left")
        w = widget_fn(f)
        w.pack(side="left", fill="x", expand=True)
        return w

    def _stepper(self, parent, label, var, on_step, lw=12, width=8):
        """[label]  [ - ] [ entry ] [ + ]"""
        f = ttk.Frame(parent, style="Panel.TFrame"); f.pack(fill="x", pady=2)
        ttk.Label(f, text=label, style="Panel.TLabel", width=lw).pack(side="left")
        ttk.Button(f, text="−", style="Step.TButton", width=3, command=lambda: on_step(-1)).pack(side="left")
        en = ttk.Entry(f, textvariable=var, width=width, justify="center", font=FONT_B)
        en.pack(side="left", fill="x", expand=True, padx=3)
        ttk.Button(f, text="+", style="Step.TButton", width=3, command=lambda: on_step(+1)).pack(side="left")
        en.bind("<Up>", lambda e: on_step(+1)); en.bind("<Down>", lambda e: on_step(-1))
        en.bind("<MouseWheel>", lambda e: on_step(+1 if e.delta > 0 else -1))
        return en

    def _build_drawer(self, d):
        hdr = ttk.Frame(d, style="Panel.TFrame"); hdr.pack(fill="x")
        ttk.Label(hdr, text="Setup", style="H.TLabel").pack(side="left")
        ttk.Button(hdr, text="✕", width=3, command=lambda: self.show_drawer(False)).pack(side="right")
        ttk.Button(hdr, text="Shortcuts (F1)", command=self.show_shortcuts).pack(side="right", padx=4)
        d = self.build_scrolled_drawer(d)

        g = self.section(d, "Connection", True)
        self.v_port = tk.StringVar(value=self.cfg.get("port", ""))
        self.cb_port = self._row(g, "Port", lambda f: ttk.Combobox(f, textvariable=self.v_port, width=22), lw=8)
        self.v_baud = tk.StringVar(value=str(self.cfg.get("baud", 9600)))
        self._row(g, "Baud", lambda f: ttk.Combobox(f, textvariable=self.v_baud, values=["9600", "19200", "38400", "115200"],
                                                    state="readonly", width=10), lw=8)
        self.v_sim = tk.BooleanVar(value=self.cfg.get("simulator", False))
        ttk.Checkbutton(g, text="Simulator (no instrument)", variable=self.v_sim).pack(anchor="w", pady=2)
        self.v_auto = tk.BooleanVar(value=self.cfg.get("auto_connect", True))
        ttk.Checkbutton(g, text="Connect automatically at start", variable=self.v_auto,
                        command=self._save_conn).pack(anchor="w", pady=2)
        bf = ttk.Frame(g, style="Panel.TFrame"); bf.pack(fill="x", pady=4)
        ttk.Button(bf, text="Connect", style="Accent.TButton", command=self.connect).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf, text="Auto-detect", command=lambda: self.auto_connect(force_scan=True)).pack(side="left", expand=True, fill="x", padx=1)
        bf2 = ttk.Frame(g, style="Panel.TFrame"); bf2.pack(fill="x")
        ttk.Button(bf2, text="Refresh ports", command=self.refresh_ports).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf2, text="Disconnect", command=self.disconnect).pack(side="left", expand=True, fill="x", padx=1)
        self.refresh_ports()

        m = self.section(d, "Measurement", True)
        self.v_level = tk.StringVar(value=str(self.cfg.get("level_v", 1.0)))
        self._row(m, "AC level [V]", lambda f: ttk.Combobox(f, textvariable=self.v_level, values=["0.05", "0.1", "0.25", "0.5", "1.0", "1.5"], width=8))
        self.hint(m, "AC test level, 0.05–1.5 V. Default 1.0")
        self.v_rate = tk.StringVar(value=["Fast", "Medium", "Slow"][self.cfg.get("rate", 1)])
        self._row(m, "Rate", lambda f: ttk.Combobox(f, textvariable=self.v_rate, values=["Fast", "Medium", "Slow"], state="readonly", width=8))
        self.hint(m, "About 14 / 8 / 1.5 readings per second. Default Medium; sweeps always use Fast.")
        self.v_avg = tk.StringVar(value="1")
        self._row(m, "Averaging", lambda f: ttk.Combobox(f, textvariable=self.v_avg, values=["1", "2", "4", "8"], width=8))
        self.hint(m, "Readings averaged in the app. Default 1")
        self.v_mmode = tk.StringVar(value={"Z-THETA": "Z-θ"}.get(self.cfg.get("meas_mode", "C-R"), "C-R"))
        self._row(m, "Bridge readout", lambda f: ttk.Combobox(f, textvariable=self.v_mmode, values=["Z-θ", "C-R"], state="readonly", width=8))
        self.hint(m, "Default Z-θ: independent of the bridge's series / parallel setting; all values are calculated in the app.")
        self.lbl_circ = ttk.Label(m, text="", style="Dim.TLabel", justify="left"); self.lbl_circ.pack(anchor="w", pady=(2, 0))
        self._circ_info()
        self.v_sync = tk.BooleanVar(value=self.cfg.get("sync_read", True))
        ttk.Checkbutton(m, text="Synchronous read (STRT + *WAI)", variable=self.v_sync).pack(anchor="w", pady=2)
        self.hint(m, "A new measurement is started and awaited for every reading. Default on")
        self.v_xlog = tk.StringVar(value="Log" if self.cfg.get("x_log", True) else "Linear")
        xc = self._row(m, "Freq. sweep X", lambda f: ttk.Combobox(f, textvariable=self.v_xlog, values=["Log", "Linear"], state="readonly", width=8))
        xc.bind("<<ComboboxSelected>>", lambda e: self._xlog_changed())
        ttk.Button(m, text="Apply to instrument", command=self.apply_meas).pack(fill="x", pady=(6, 2))
        ttk.Button(m, text="Open / Short calibration wizard…", command=self.open_cal_wizard).pack(fill="x", pady=2)
        ttk.Button(m, text="Reset to tested defaults", command=self.reset_meas).pack(fill="x", pady=2)

        e = self.section(d, "Capacitor evaluation (used parts)", True)
        self.v_ev = {}
        for key, lab, desc in (("tol_pct", "C tolerance ±%", "REJECT outside"), ("esr_cat_warn", "ESR/ref WARN ×", "vs typical used part"),
                               ("esr_cat_reject", "ESR/ref REJECT ×", "vs typical used part"),
                               ("esr_med_warn", "ESR/median WARN ×", "vs this batch"), ("esr_med_reject", "ESR/median REJECT ×", "vs this batch"),
                               ("ref_reject", "tanδ/spec mark ⓘ ×", "vs new part, information only")):
            v = tk.StringVar(value=f"{self.ev[key]:g}")
            self.v_ev[key] = v
            ent = self._row(e, lab, lambda f, v=v: ttk.Entry(f, textvariable=v, width=7), lw=21)
            ent.bind("<Return>", lambda ev_: self.apply_eval()); ent.bind("<FocusOut>", lambda ev_: self.apply_eval())
            self.hint(e, f"{desc}. Default {core.DEFAULT_CONFIG['eval'][key]:g}")
        ttk.Button(e, text="Reset to tested defaults", command=self.reset_eval).pack(fill="x", pady=2)
        ttk.Button(e, text="Repair data measured with v0.8 (PAR)…", command=self.repair_v08).pack(fill="x", pady=(6, 0))

        self.build_setup_v12(d)
        a = ttk.Frame(d, style="Panel.TFrame"); a.pack(fill="x", pady=8)
        self.v_adv = tk.BooleanVar(value=self.cfg.get("advanced", False))
        ttk.Checkbutton(a, text="Advanced (Terminal, Commands, Log)", variable=self.v_adv,
                        command=lambda: self.set_advanced(self.v_adv.get())).pack(anchor="w")

    def _circ_text(self):
        c = self.cfg.get("circuit", 1)
        if self.cfg.get("circuit_verified"):
            return "Bridge display: series (SER) – verified on a capacitor"
        return f"Bridge display: SER (CIRC {c}) – not verified yet,\nchecked automatically on the first capacitor"

    def _circ_info(self):
        if hasattr(self, "lbl_circ"):
            self.lbl_circ.configure(text=self._circ_text(),
                                    foreground=C["ok"] if self.cfg.get("circuit_verified") else C["warn"])
        if self._cal and "l_circ" in self._cal:
            self._cal["l_circ"].configure(text=self._circ_text(),
                                          foreground=C["ok"] if self.cfg.get("circuit_verified") else C["warn"])

    def _build_advanced(self):
        t = ttk.Frame(self.nb, padding=8)
        bar = ttk.Frame(t); bar.pack(fill="x")
        self.v_term = tk.StringVar()
        en = ttk.Entry(bar, textvariable=self.v_term, font=MONO); en.pack(side="left", fill="x", expand=True)
        en.bind("<Return>", lambda e: self.term_send(True))
        ttk.Button(bar, text="Query", command=lambda: self.term_send(True)).pack(side="left", padx=3)
        ttk.Button(bar, text="Write", command=lambda: self.term_send(False)).pack(side="left")
        self.term_txt = text_widget(t); self.term_txt.pack(fill="both", expand=True, pady=6)
        cm = ttk.Frame(self.nb, padding=8)
        ttk.Label(cm, text="Command templates ({value} = parameter). Source: R&S HM8118 manual, chapter 10.").pack(anchor="w")
        self.cmd_txt = text_widget(cm); self.cmd_txt.pack(fill="both", expand=True, pady=6)
        self.cmd_txt.insert("1.0", json.dumps(dict(core.DEFAULT_COMMANDS, **self.cfg.get("commands", {})), indent=2))
        cb = ttk.Frame(cm); cb.pack(fill="x")
        ttk.Button(cb, text="Save", command=self.save_cmds).pack(side="left")
        ttk.Button(cb, text="Reset defaults", command=self.reset_cmds).pack(side="left", padx=4)
        lg = ttk.Frame(self.nb, padding=8)
        self.log_txt = text_widget(lg); self.log_txt.pack(fill="both", expand=True)
        ttk.Button(lg, text="Clear", command=lambda: self.log_txt.delete("1.0", "end")).pack(anchor="e", pady=4)
        self._adv_tabs = [(t, "Terminal"), (cm, "Commands"), (lg, "Log")]

    def _xlog_changed(self):
        self.cfg["x_log"] = self.v_xlog.get() == "Log"; core.save_config(self.cfg)
        self.redraw_sweep()

    def set_advanced(self, on):
        self.cfg["advanced"] = bool(on); core.save_config(self.cfg)
        for w, name in self._adv_tabs:
            if on and str(w) not in self.nb.tabs():
                self.nb.add(w, text=name)
            elif not on and str(w) in self.nb.tabs():
                self.nb.forget(w)

    # ---------------------------------------------------------------- shared capacitor description
    def cap_nominal(self):
        s = self.v_nom.get().strip()
        if not s or s == NO_V:
            return None
        try:
            return core.parse_uF(s)
        except ValueError:
            return None

    def cap_vr(self):
        s = self.v_vr.get().strip().replace(",", ".")
        if not s or s == NO_V:
            return None
        try:
            v = float(s)
            return v if v > 0 else None
        except ValueError:
            return None

    def cap_type(self):
        return CAP_TYPES.get(self.v_ctype.get(), "general")

    def step_nominal(self, d):
        cur = self.cap_nominal()
        if cur is None:  # empty: "+" starts at 100 uF, "-" keeps it empty
            if d > 0:
                self.v_nom.set("100")
            return
        if d < 0 and cur * 1e6 <= core.E6_UF[0] * (1 + 1e-9):
            self.v_nom.set(NO_V); return
        self.v_nom.set(f"{core.step_list(cur * 1e6, core.E6_UF, d):g}")

    def step_vr(self, d):
        cur = self.cap_vr()
        if cur is None:
            self.v_vr.set(f"{core.VR_STEPS[0]:g}" if d > 0 else NO_V); return
        if d < 0 and cur <= core.VR_STEPS[0] * (1 + 1e-9):
            self.v_vr.set(NO_V); return
        self.v_vr.set(f"{core.step_list(cur, core.VR_STEPS, d):g}")

    def _capdesc_changed(self):
        self.ev["cap_type"] = self.cap_type()
        self.read_batch_params()
        self._rlc_ref_info()
        if self._rlc_last:
            self._rlc_compare(self._rlc_last)

    # ================================================================ C / ESR meter tab
    # rows of the parameter table: key, label, short meaning
    METER_ROWS = (("Cs", "Cs  [µF]", "series capacitance - the value catalogs specify"),
                  ("ESR", "ESR = Rs  [Ω]", "series loss resistance -> heating, ripple"),
                  ("D", "D = tanδ", "ESR·ωC = losses relative to reactance"),
                  ("Q", "Q", "1 / D"),
                  ("Z", "|Z|  [Ω]", "magnitude of the impedance"),
                  ("theta", "θ  [°]", "phase; ideal capacitor −90°"),
                  ("X", "Xs  [Ω]", "reactance (negative = capacitive)"),
                  ("Ls", "Ls", "only above self-resonance (θ > 0)"),
                  ("Cp", "Cp  [µF]", "parallel-model C = Cs / (1 + D²)"),
                  ("Rp", "Rp  [Ω]", "parallel-model loss R (not DC leakage)"))

    def _tab_rlc(self):
        t = ttk.Frame(self.nb)
        self.nb.add(t, text="C / ESR meter")
        left = ttk.Frame(t, style="Panel.TFrame", padding=10, width=340)
        left.pack(side="left", fill="y", padx=(0, 6)); left.pack_propagate(False)
        ttk.Label(left, text="Test frequencies", style="H.TLabel").pack(anchor="w")
        self.v_same = tk.BooleanVar(value=self.cfg.get("meter_mode", "dual") == "single")
        self.cb_fc = self._freq_row(left, "C, D", self.v_fc, QUICK_FC)
        self.cb_fesr, self.q_fesr = self._freq_row(left, "ESR", self.v_fesr, QUICK_FE, ret_quick=True)
        ttk.Checkbutton(left, text="One frequency only (ESR at the C frequency)", variable=self.v_same,
                        command=self._same_changed).pack(anchor="w", pady=(2, 0))
        ttk.Frame(left, style="Panel.TFrame", height=6).pack(fill="x")
        self.btn_rmeas = ttk.Button(left, text="▶  Measure  (F5)", style="Accent.TButton", command=self.rlc_once)
        self.btn_rmeas.pack(fill="x", pady=(4, 3))
        cf = ttk.Frame(left, style="Panel.TFrame"); cf.pack(fill="x")
        self.btn_cont = ttk.Button(cf, text="Continuous", style="Toggle.TButton", command=self.toggle_cont)
        self.btn_cont.pack(side="left", fill="x", expand=True)
        ttk.Label(cf, text=" every ", style="Panel.TLabel").pack(side="left")
        self.v_cint = tk.StringVar(value=f"{self.cfg.get('cont_interval_s', 3.0):g} s")
        ci = ttk.Combobox(cf, textvariable=self.v_cint, values=["1 s", "2 s", "3 s", "5 s", "10 s"], state="readonly", width=5)
        ci.pack(side="left"); ci.bind("<<ComboboxSelected>>", lambda e: self._save_cint())
        ttk.Label(left, text="Continuous: the bridge runs in its own continuous\ntrigger; the app only reads the latest value.",
                  style="Dim.TLabel").pack(anchor="w", pady=(2, 10))
        ttk.Label(left, text="Compare with", style="H.TLabel").pack(anchor="w")
        self._stepper(left, "Nominal [µF]", self.v_nom, self.step_nominal)
        self._stepper(left, "Rated V", self.v_vr, self.step_vr)
        self._row(left, "Type", lambda f: ttk.Combobox(f, textvariable=self.v_ctype, values=list(CAP_TYPES), state="readonly", width=14), lw=12)
        self.lbl_rrefinfo = ttk.Label(left, text="", style="Dim.TLabel", justify="left"); self.lbl_rrefinfo.pack(anchor="w", pady=(2, 8))
        rb = ttk.Frame(left, style="Panel.TFrame"); rb.pack(fill="x")
        ttk.Button(rb, text="Set as REF", command=self.rlc_setref).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(rb, text="Clear REF", command=self.rlc_clearref).pack(side="left", expand=True, fill="x", padx=1)
        self.lbl_rref = ttk.Label(left, text="", style="Dim.TLabel"); self.lbl_rref.pack(anchor="w", pady=4)
        # ---- right side: readout
        right = ttk.Frame(t, style="Panel.TFrame", padding=12); right.pack(side="left", fill="both", expand=True)
        self.lbl_rstate = ttk.Label(right, text="Press Measure (F5) or start Continuous", style="Panel.TLabel",
                                    font=("Segoe UI", 16, "bold"), foreground=C["dim"])
        self.lbl_rstate.pack(anchor="w", pady=(0, 8))
        tiles = ttk.Frame(right, style="Panel.TFrame"); tiles.pack(fill="x")
        self.tiles = {}
        for i, key in enumerate(("C", "ESR", "D")):
            tf = ttk.Frame(tiles, style="Tile.TFrame", padding=(14, 8))
            tf.grid(row=0, column=i, sticky="nsew", padx=4)
            tiles.columnconfigure(i, weight=1, uniform="tile")
            name = ttk.Label(tf, text="", style="TileName.TLabel"); name.pack(anchor="w")
            vr_ = ttk.Frame(tf, style="Tile.TFrame"); vr_.pack(anchor="w")
            val = ttk.Label(vr_, text="—", style="TileVal.TLabel"); val.pack(side="left")
            unit = ttk.Label(vr_, text={"C": "µF", "ESR": "Ω", "D": ""}[key], style="TileUnit.TLabel")
            unit.pack(side="left", anchor="s", padx=(6, 0), pady=(0, 8))
            sub = ttk.Label(tf, text=" ", style="TileSub.TLabel"); sub.pack(anchor="w")
            self.tiles[key] = (val, sub, name, unit)
        self.lbl_rdev = ttk.Label(right, text="", font=("Segoe UI", 14), style="Panel.TLabel", foreground=C["warn"])
        self.lbl_rdev.pack(anchor="w", pady=(6, 0))
        # ---- all parameters, one column per test frequency
        gf = ttk.Frame(right, style="Tile.TFrame", padding=(14, 8)); gf.pack(fill="x", pady=8, padx=4)
        ttk.Label(gf, text="All parameters (calculated from the same impedance readings)", style="TileName.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))
        ttk.Label(gf, text="Parameter", style="GridH.TLabel").grid(row=1, column=0, sticky="w")
        self.col_hdr = (ttk.Label(gf, text="", style="GridH.TLabel", width=14, anchor="e"),
                        ttk.Label(gf, text="", style="GridH.TLabel", width=14, anchor="e"))
        self.col_hdr[0].grid(row=1, column=1, sticky="e", padx=(10, 10)); self.col_hdr[1].grid(row=1, column=2, sticky="e", padx=(10, 10))
        ttk.Label(gf, text="Meaning", style="GridH.TLabel").grid(row=1, column=3, sticky="w", padx=(20, 0))
        self.grid_lbl = {}
        for ri, (k, lab, mean) in enumerate(self.METER_ROWS):
            ttk.Label(gf, text=lab, style="Grid.TLabel").grid(row=2 + ri, column=0, sticky="w")
            a = ttk.Label(gf, text="—", style="Grid.TLabel", width=14, anchor="e"); a.grid(row=2 + ri, column=1, sticky="e", padx=(10, 10))
            b = ttk.Label(gf, text="", style="Grid.TLabel", width=14, anchor="e"); b.grid(row=2 + ri, column=2, sticky="e", padx=(10, 10))
            ttk.Label(gf, text=mean, style="GridDim.TLabel").grid(row=2 + ri, column=3, sticky="w", padx=(20, 0))
            self.grid_lbl[k] = (a, b)
        gf.columnconfigure(3, weight=1)
        # ---- reading log
        lh = ttk.Frame(right, style="Panel.TFrame"); lh.pack(fill="x", pady=(8, 2))
        ttk.Label(lh, text="Reading log", style="H.TLabel").pack(side="left")
        ttk.Button(lh, text="Clear", command=self.rlc_clearlog).pack(side="right", padx=2)
        ttk.Button(lh, text="+ Log reading  (L)", command=self.rlc_logit).pack(side="right", padx=2)
        self.v_autolog = tk.BooleanVar(value=False)
        ttk.Checkbutton(lh, text="Log every reading", variable=self.v_autolog).pack(side="right", padx=8)
        self.log_area = ttk.Frame(right, style="Panel.TFrame"); self.log_area.pack(fill="both", expand=True)
        self.lbl_logempty = ttk.Label(self.log_area, style="Dim.TLabel", justify="left",
                                      text="Nothing logged yet. Press “+ Log reading” (or L) to keep the current value;\n"
                                           "logged readings go into the HTML report.")
        cols = ("t", "f", "C", "ESR", "D", "Z", "th", "note")
        heads = ("Time", "f (C / ESR)", "C [µF]", "ESR [Ω]", "D", "|Z| [Ω]", "θ [°]", "Note")
        widths = (80, 130, 110, 100, 80, 100, 80, 200)
        self.rlc_tree = ttk.Treeview(self.log_area, columns=cols, show="headings", height=6)
        for c_, h, w in zip(cols, heads, widths):
            self.rlc_tree.heading(c_, text=h); self.rlc_tree.column(c_, width=w, anchor="w" if c_ == "note" else "e")
        self.bind("<KeyPress-l>", lambda e: self.rlc_logit() if self._tab() == 0 and
                  not isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)) else None)
        self._rlc_log_refresh()
        self._same_changed(save=False)

    def _freq_row(self, parent, label, var, quick, ret_quick=False):
        """[label @] [combo]  +  quick buttons below."""
        f = ttk.Frame(parent, style="Panel.TFrame"); f.pack(fill="x", pady=(2, 0))
        ttk.Label(f, text=f"{label} @", style="Panel.TLabel", width=7).pack(side="left")
        cb = ttk.Combobox(f, textvariable=var, values=FREQ_LABELS, state="readonly", width=10, font=FONT_B)
        cb.pack(side="left", fill="x", expand=True)
        qf = ttk.Frame(parent, style="Panel.TFrame"); qf.pack(fill="x", pady=(2, 4))
        btns = []
        for i, fq in enumerate(quick):
            b = ttk.Button(qf, text=fmt_freq(fq), style="Quick.TButton", width=5,
                           command=lambda fq=fq, var=var: self._quick_freq(var, fq))
            b.grid(row=0, column=i, sticky="ew", padx=1); btns.append(b)
            qf.columnconfigure(i, weight=1, uniform="q" + label)
        return (cb, btns) if ret_quick else cb

    def _quick_freq(self, var, f):
        var.set(fmt_freq(f))
        if self.inst and not self._cont and not self.busy and self._tab() == 0:
            self.after(350, self.rlc_once)  # after the frequency change has been applied

    def _same_changed(self, save=True):
        same = bool(self.v_same.get())
        st = ["disabled"] if same else ["!disabled"]
        for w in [self.cb_fesr] + self.q_fesr:
            try:
                w.state(st)
            except Exception:
                pass
        if save:
            self.cfg["meter_mode"] = "single" if same else "dual"; core.save_config(self.cfg)
        self._rlc_clear_values()
        self._rlc_ref_info()

    def _fc(self):
        return core.HM_FREQS[FREQ_LABELS.index(self.v_fc.get())]

    def _fesr(self):
        return core.HM_FREQS[FREQ_LABELS.index(self.v_fesr.get())]

    def _meter_freqs(self):
        """(f for C and D, f for ESR) of the meter tab."""
        fc = self._fc()
        return (fc, fc) if self.v_same.get() else (fc, self._fesr())

    def _save_cint(self):
        try:
            self.cfg["cont_interval_s"] = float(self.v_cint.get().split()[0]); core.save_config(self.cfg)
        except ValueError:
            pass

    def _rlc_ref_info(self):
        if not hasattr(self, "lbl_rrefinfo"):
            return
        nom, vr = self.cap_nominal(), self.cap_vr()
        if not self.ref or not nom:
            self.lbl_rrefinfo.configure(text="Enter nominal C to see ΔC"); return
        fc, fe = self._meter_freqs()
        lines = [f"Nominal {fmt_uF(nom)}  (±{self.ev['tol_pct']:g} %)"]
        if vr:
            em, src = self.ref.esr_ref(nom, vr, fe, self.cap_type())
            lines.append(f"ESR ref ({core.esr_ref_name(src)}) @{fmt_freq(fe)}: {fmt_ohm(em)}")
            lines.append(f"tanδ max {self.ref.tan_delta(nom, vr):.2f} (new part)")
        else:
            lines.append("Set Rated V for the ESR reference")
        self.lbl_rrefinfo.configure(text="\n".join(lines))

    # --- single / continuous measurement
    def _meter_measure(self, avg, live, fc=None, fe=None):
        """Measure C/D frequency and (if different) ESR frequency. Returns (p_c, p_esr, contact issue) or None.
        Single measurement: two readings per frequency (contact check). Afterwards the bridge shows C-R @ f(C)."""
        if fc is None:
            fc, fe = self._meter_freqs()
        issues = []
        try:
            if live:
                pc = self.inst.measure_z(fc, avg, live=True)
                pe = pc if fe == fc else self.inst.measure_z(fe, avg, live=True)
            else:
                pc, i1 = self.inst.stable_measure(fc, avg)
                pe, i2 = (pc, None) if fe == fc else self.inst.stable_measure(fe, avg)
                issues = [f"{x} @ {fmt_freq(f)}" for x, f in ((i1, fc), (i2, fe)) if x]
                self._check_circuit(fc, pc)
        except core.NoDut as e:
            self.ui(self._rlc_nodut, e); return None
        finally:
            self.inst.park(fc)
        return pc, pe, "; ".join(issues) or None

    def _check_circuit(self, f, p):
        """Once per session (worker thread), on the first capacitor: make sure the bridge display shows SERIES
        values (C-R SER). The Z-theta readout itself does not depend on it."""
        if self._circ_checked or not self.cfg.get("circuit_check", True):
            return
        if not (p.get("theta", 0) < 0 and math.isfinite(p.get("Cs", float("nan")))):
            return
        self._circ_checked = True
        old = self.cfg.get("circuit", 1)
        c = self.inst.verify_series(f, p)
        if c is None:
            self.cfg["circuit_verified"] = False; core.save_config(self.cfg)
            self.ui(self.status, "⚠ Look at the bridge display: if it does not show SER, press the SER key. Values in the app are correct", C["warn"])
        elif c != old:
            self.cfg["circuit"] = c; self.cfg["circuit_verified"] = True; core.save_config(self.cfg)
            self.ui(self.log, f"Bridge circuit: CIRC {old} gave parallel values, CIRC {c} = series (saved)")
            self.ui(self.status, "Bridge display switched to series (SER) – check that it shows SER, then repeat Open/Short calibration",
                    C["warn"] if self.cfg.get("cal_date") else C["ok"])
        else:
            self.cfg["circuit_verified"] = True; core.save_config(self.cfg)
        self.ui(self._circ_info)

    def rlc_once(self):
        if self._cont:
            self.stop_cont(); return
        if not self.inst:
            self.run_job(lambda: None); return
        if self.busy:
            self.status(self.busy_text(), C["warn"]); return
        if not self.discharge_ok():
            return
        avg = max(1, int(self.v_avg.get() or 1))
        fc, fe = self._meter_freqs()

        def job():
            r = self._meter_measure(avg, live=False, fc=fc, fe=fe)
            if r:
                self.ui(self._rlc_show, *r)
        self.run_job(job)

    def toggle_cont(self):
        if self._cont:
            self.stop_cont()
        else:
            self.start_cont()

    def start_cont(self):
        if not self.inst:
            self.status("Not connected – open ⚙ Setup or enable Simulator", C["reject"]); self.show_drawer(True); return
        if not self.discharge_ok():
            return
        self._cont = True
        self.btn_rmeas.configure(text="Pause  (F5)", style="Pause.TButton")
        self.btn_cont.configure(text="● Continuous ON", style="ToggleOn.TButton")
        self.status("Continuous measurement – F5 or Esc to pause", C["accent"])
        self.btn_stop.configure(state="normal")
        self._cont_step()

    def stop_cont(self):
        self._cont = False
        if self._cont_after:
            try:
                self.after_cancel(self._cont_after)
            except Exception:
                pass
            self._cont_after = None
        self.btn_rmeas.configure(text="▶  Measure  (F5)", style="Accent.TButton")
        self.btn_cont.configure(text="Continuous", style="Toggle.TButton")
        self.status("Continuous measurement paused – F5 measures once", C["dim"])
        self.btn_stop.configure(state="disabled")

    def _cont_step(self):
        self._cont_after = None
        if not self._cont or not self.inst:
            return
        try:
            interval = float(self.v_cint.get().split()[0])
        except ValueError:
            interval = 3.0
        fc, fe = self._meter_freqs()

        def job():
            r = self._meter_measure(1, live=True, fc=fc, fe=fe)
            if r:
                self.ui(self._rlc_show, *r)

        def again():
            if self._cont:
                self._cont_after = self.after(int(interval * 1000), self._cont_step)
        if not self.run_job(job, done=again):
            again()

    # --- display
    def _rlc_clear_values(self):
        if not hasattr(self, "tiles"):
            return
        fc, fe = self._meter_freqs()
        dual = fc != fe
        self.tiles["C"][2].configure(text=f"C @ {fmt_freq(fc)}")
        self.tiles["ESR"][2].configure(text=f"ESR @ {fmt_freq(fe)}")
        self.tiles["D"][2].configure(text=f"D = tanδ @ {fmt_freq(fc)}")
        self.col_hdr[0].configure(text=f"@ {fmt_freq(fc)}")
        self.col_hdr[1].configure(text=f"@ {fmt_freq(fe)}" if dual else "")
        for val, sub, *_ in self.tiles.values():
            val.configure(text="—", foreground=C["dim"]); sub.configure(text=" ")
        for a, b in self.grid_lbl.values():
            a.configure(text="—"); b.configure(text="—" if dual else "")

    @staticmethod
    def _fmt_param(k, p):
        v = p.get(k, float("nan"))
        if k in ("Cs", "Cp"):
            return fmt_uF(v, unit=False)
        if k in ("ESR", "Z", "X", "Rp"):
            return fmt_ohm(v, unit=False)
        if k == "theta":
            return _fnum(v, ".2f")
        if k == "D":
            return core.fmt_D(v)
        if k == "Ls":
            return fmt_si(v, "H")
        return _fnum(v, ".4f" if k == "D" else ".2f")

    def _rlc_nodut(self, e):
        self._rlc_last = None
        self._rlc_clear_values()
        self.lbl_rstate.configure(text=str(e), foreground=C["warn"])
        self.lbl_rdev.configure(text="")
        self.status(str(e), C["warn"])

    def _rlc_show(self, pc, pe=None, issue=None):
        pe = pe or pc
        fc, fe = pc["f"], pe["f"]
        dual = fc != fe
        self._rlc_clear_values()
        cap = pc["theta"] < 0 and math.isfinite(pc.get("Cs", float("nan")))
        cap_e = pe["theta"] < 0
        st = "capacitive" if cap else "inductive (above self-resonance?)"
        if dual and not cap_e:
            st += f"  ·  inductive @ {fmt_freq(fe)} (ESR still valid)"
        txt = (f"C, D @ {fmt_freq(fc)}  ·  ESR @ {fmt_freq(fe)}   ·   " if dual else f"@ {fmt_freq(fc)}   ·   ") + st
        if issue:
            txt = f"⚠ Unstable reading — check contact ({issue})"
        self.lbl_rstate.configure(text=txt, foreground=C["accent"] if cap and not issue else C["warn"])
        self.tiles["C"][0].configure(text=fmt_uF(pc["Cs"], 5, unit=False) if cap else "—", foreground=C["fg"])
        self.tiles["ESR"][0].configure(text=fmt_ohm(pe["ESR"], unit=False), foreground=C["fg"])
        self.tiles["D"][0].configure(text=core.fmt_D(pc["D"]), foreground=C["fg"])
        for k, (a, b) in self.grid_lbl.items():
            a.configure(text=self._fmt_param(k, pc))
            b.configure(text=self._fmt_param(k, pe) if dual else "")
        self._rlc_last = {"t": datetime.datetime.now().strftime("%H:%M:%S"), "f": fc, "f_esr": fe, "C": pc["Cs"],
                          "ESR": pe["ESR"], "D": pc["D"], "Z": pe["Z"], "theta": pe["theta"], "Cp": pc["Cp"], "Rp": pc["Rp"],
                          "ESR_fc": pc["ESR"], "Z_fc": pc["Z"], "note": "contact?" if issue else ""}
        self._rlc_compare(self._rlc_last)
        if self.rlc_ref and self.rlc_ref.get("C") and cap:
            d = (pc["Cs"] / self.rlc_ref["C"] - 1) * 100
            de = (pe["ESR"] / self.rlc_ref["ESR"] - 1) * 100 if self.rlc_ref.get("ESR") else float("nan")
            self.lbl_rdev.configure(text=f"Δ vs REF:  C {d:+.3f} %   ESR {de:+.1f} %")
        else:
            self.lbl_rdev.configure(text="")
        if not self._cont:
            self.status("Measured " + (f"@ {fmt_freq(fc)} + {fmt_freq(fe)}" if dual else f"@ {fmt_freq(fc)}"), C["ok"])
        if self.v_autolog.get():
            self.rlc_logit()

    def _rlc_compare(self, r):
        nom, vr = self.cap_nominal(), self.cap_vr()
        tol = self.ev["tol_pct"]
        fe = r.get("f_esr", r["f"])
        sc, se, sd = " ", " ", " "
        cc, ce, cd = C["fg"], C["fg"], C["fg"]
        if nom and r.get("C") and math.isfinite(r["C"]):
            dev = (r["C"] / nom - 1) * 100
            col = core.sev_colors([abs(dev)], 5.0, tol)[0]
            sc, cc = f"{dev:+.1f} % vs {fmt_uF(nom)}" + ("   OUT" if abs(dev) > tol else ""), col
        if nom and vr and self.ref:
            em, src = self.ref.esr_ref(nom, vr, fe, self.cap_type())
            if em:
                ratio = r["ESR"] / em
                ce = core.sev_colors([ratio], self.ev.get("esr_cat_warn", 1.5), self.ev.get("esr_cat_reject", 2.5))[0]
                se = f"{ratio:.2f}× {core.esr_ref_name(src)} ({fmt_ohm(em)})"
            if core.tand_freq_ok(r["f"]):
                td = self.ref.tan_delta(nom, vr)
                ratio = r["D"] / td
                cd = core.sev_colors([ratio], self.ev["ref_warn"], self.ev["ref_reject"])[0]
                sd = f"{ratio:.2f}× spec (tanδ ≤ {td:.2f})"
            else:
                sd = "spec only for C @100 Hz"
        self.tiles["C"][1].configure(text=sc, foreground=cc)
        self.tiles["ESR"][1].configure(text=se, foreground=ce)
        self.tiles["D"][1].configure(text=sd, foreground=cd)

    def rlc_setref(self):
        if self._rlc_last:
            self.rlc_ref = dict(self._rlc_last)
            self.lbl_rref.configure(text=f"REF: C {fmt_uF(self.rlc_ref['C'])}, ESR {fmt_ohm(self.rlc_ref['ESR'])}")

    def rlc_clearref(self):
        self.rlc_ref = None
        self.lbl_rref.configure(text=""); self.lbl_rdev.configure(text="")

    def _rlc_row(self, r):
        if "C" in r:
            fe = r.get("f_esr", r["f"])
            fs = fmt_freq(r["f"]) + (f" / {fmt_freq(fe)}" if fe != r["f"] else "")
            return (r["t"], fs, fmt_uF(r["C"], unit=False), fmt_ohm(r["ESR"], unit=False), _fnum(r["D"]),
                    fmt_ohm(r["Z"], unit=False), _fnum(r["theta"], ".2f"), r.get("note", ""))
        return (r.get("t", ""), fmt_si(r.get("f"), "Hz"), r.get("a", ""), r.get("b", ""), "", "", "", r.get("note", ""))

    def rlc_logit(self):
        if self._rlc_last:
            r = dict(self._rlc_last); self.rlc_log.append(r)
            self.rlc_tree.insert("", "end", values=self._rlc_row(r))
            self._rlc_log_refresh()
            self.autosave_soon()

    def rlc_clearlog(self):
        self.rlc_log.clear(); self.rlc_tree.delete(*self.rlc_tree.get_children()); self._rlc_log_refresh()
        self.autosave_soon()

    def _rlc_log_refresh(self):
        if self.rlc_log:
            self.lbl_logempty.pack_forget()
            self.rlc_tree.pack(fill="both", expand=True)
            ch = self.rlc_tree.get_children()
            if ch:
                self.rlc_tree.see(ch[-1])
        else:
            self.rlc_tree.pack_forget()
            self.lbl_logempty.pack(anchor="w", pady=6)

    # ================================================================ batch tab
    def _tab_batch(self):
        t = ttk.Frame(self.nb)
        self.nb.add(t, text="Capacitor batch")
        left = ttk.Frame(t, style="Panel.TFrame", padding=10, width=340)
        left.pack(side="left", fill="y", padx=(0, 6)); left.pack_propagate(False)
        ttk.Label(left, text="Batch", style="H.TLabel").pack(anchor="w")
        self.v_bname = tk.StringVar(value=self.batch["name"])
        self.cb_batch = self._row(left, "Name", lambda f: ttk.Combobox(f, textvariable=self.v_bname, width=16), lw=12)
        self.cb_batch.bind("<<ComboboxSelected>>", lambda e: self.select_batch(self.v_bname.get()))
        bb = ttk.Frame(left, style="Panel.TFrame"); bb.pack(fill="x", pady=2)
        ttk.Button(bb, text="New batch", command=self.new_batch).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bb, text="Rename", command=self.rename_batch).pack(side="left", expand=True, fill="x", padx=1)
        self.build_profiles(left)
        self._stepper(left, "Nominal [µF]", self.v_nom, self.step_nominal)
        self._stepper(left, "Rated V", self.v_vr, self.step_vr)
        self._row(left, "Type", lambda f: ttk.Combobox(f, textvariable=self.v_ctype, values=list(CAP_TYPES), state="readonly", width=14), lw=12)
        self._row(left, "f for C, D", lambda f: ttk.Combobox(f, textvariable=self.v_fc, values=FREQ_LABELS, state="readonly", width=10), lw=12)
        self._row(left, "f for ESR", lambda f: ttk.Combobox(f, textvariable=self.v_fesr, values=FREQ_LABELS, state="readonly", width=10), lw=12)
        self.lbl_bref = ttk.Label(left, text="", style="Dim.TLabel", justify="left"); self.lbl_bref.pack(anchor="w", pady=(2, 6))

        self.v_nextid = tk.StringVar(value="1")
        self._row(left, "Next ID", lambda f: ttk.Entry(f, textvariable=self.v_nextid, width=8), lw=12)
        self.v_note = tk.StringVar()
        self._row(left, "Note", lambda f: ttk.Entry(f, textvariable=self.v_note, width=14), lw=12)
        self.btn_meas = ttk.Button(left, text="▶  MEASURE  (Space / F5)", style="Accent.TButton", command=self.measure_next)
        self.btn_meas.pack(fill="x", pady=(8, 3))
        rb = ttk.Frame(left, style="Panel.TFrame"); rb.pack(fill="x")
        ttk.Button(rb, text="Re-measure sel.", command=self.remeasure).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(rb, text="Delete sel. (Del)", command=self.delete_sel).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(left, text="Clear batch", command=self.clear_batch).pack(fill="x", pady=2)

        self.v_autonext = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Auto-measure when part inserted", variable=self.v_autonext,
                        command=self.toggle_autonext).pack(anchor="w", pady=(6, 0))
        self.lbl_det = ttk.Label(left, text="", style="Panel.TLabel", font=FONT_B); self.lbl_det.pack(anchor="w")
        self.lbl_detz = ttk.Label(left, text="", style="Dim.TLabel"); self.lbl_detz.pack(anchor="w")

        self.btn_addref = ttk.Button(left, text="Add batch median to ESR reference", command=self.add_median_ref)
        self.btn_addref.pack(fill="x", pady=(6, 2))
        self.v_band = tk.BooleanVar(value=self.ev.get("show_band", True))
        ttk.Checkbutton(left, text="Show tolerance band", variable=self.v_band, command=self.apply_eval).pack(anchor="w")
        self.lbl_last_why = ttk.Label(left, text="", style="Panel.TLabel", justify="left", wraplength=310,
                                      font=("Segoe UI", 10)); self.lbl_last_why.pack(anchor="w", pady=(2, 0))
        self.lbl_sum = ttk.Label(left, text="", style="Dim.TLabel", justify="left"); self.lbl_sum.pack(anchor="w", pady=6)

        right = ttk.Frame(t); right.pack(side="left", fill="both", expand=True)
        self.build_batch_bar(right)
        pw = self.pw = ttk.PanedWindow(right, orient="vertical"); pw.pack(fill="both", expand=True)
        pf = ttk.Frame(pw); pw.add(pf, weight=3)
        self.fig_b = Figure(figsize=(9, 6), dpi=96)
        self.can_b = FigureCanvasTkAgg(self.fig_b, master=pf)
        self.can_b.get_tk_widget().pack(fill="both", expand=True)
        tf = ttk.Frame(pw); pw.add(tf, weight=2)
        cols = ("id", "status", "C", "dev", "D", "ref", "ESR", "cat", "med", "Z", "score", "bin", "reasons", "note")
        heads = ("ID", "Status", "C [µF]", "ΔC %", "D", "tanδ/spec", "ESR [Ω]", "ESR/ref", "ESR/med", "|Z| [Ω]", "Score", "Bin", "Reasons", "Note")
        self._bcols, self._bheads = cols, heads
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="extended", style="Batch.Treeview")
        for c_, h in zip(cols, heads):
            self.tree.heading(c_, text=h, command=lambda c_=c_: self.sort_by(c_))
            self.tree.column(c_, width=60, minwidth=30, stretch=c_ in ("reasons", "note"),
                             anchor="w" if c_ in ("reasons", "note") else "e")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview); self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True); sb.pack(side="left", fill="y")
        for s in ("OK", "WARN", "REJECT"):
            self.tree.tag_configure(s, foreground=C[s.lower()])
        self.tree.bind("<Double-1>", self.edit_note)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._b_mark())
        self.tree.bind("<Delete>", lambda e: self.delete_sel())  # Delete key: only when the table has the focus
        self.can_b.mpl_connect("motion_notify_event", self._b_hover)
        self.can_b.mpl_connect("axes_leave_event", lambda e: self._b_tip(None))
        self.can_b.mpl_connect("button_press_event", self._b_click)
        self.bind("<space>", lambda e: self.measure_next() if self._tab() == 1 and
                  not isinstance(e.widget, (tk.Entry, ttk.Entry, ttk.Combobox, tk.Text)) else None)

    @staticmethod
    def _same_val(a, b):
        if a is None or b is None:
            return a is None and b is None
        return abs(a / b - 1) < 1e-9

    def read_batch_params(self, need_nominal=False):
        """UI -> current batch. A batch that already has parts keeps its nominal / rated V when the UI differs:
        the change is confirmed at the next MEASURE (new batch or change this one) - parts are never mixed silently."""
        b = self.batch
        nom, vr = self.cap_nominal(), self.cap_vr()
        if b["items"] and b.get("nominal") and not (self._same_val(nom, b["nominal"]) and self._same_val(vr, b.get("v_rated"))):
            self._desc_pending = True
        else:
            self._desc_pending = False
            b["nominal"], b["v_rated"] = nom, vr
        if not b.get("nominal") and need_nominal:
            self.refresh_batch()
            self.status("Enter Nominal [µF] of the batch first (e.g. 470)", C["reject"]); return False
        b["f_c"] = core.HM_FREQS[FREQ_LABELS.index(self.v_fc.get())]
        b["f_esr"] = core.HM_FREQS[FREQ_LABELS.index(self.v_fesr.get())]
        self.refresh_batch()
        return bool(b.get("nominal"))

    def _confirm_desc(self):
        """Batch with parts + different nominal / rated V in the UI: new batch, change this batch, or cancel."""
        self.read_batch_params()
        if not self._desc_pending:
            return True
        b = self.batch
        nom, vr = self.cap_nominal(), self.cap_vr()
        if not nom:
            self.status("Enter Nominal [µF] first", C["reject"]); return False
        old = fmt_uF(b["nominal"]) + (f" / {b['v_rated']:g} V" if b.get("v_rated") else "")
        new = fmt_uF(nom) + (f" / {vr:g} V" if vr else "")
        ans = messagebox.askyesnocancel(
            "Different capacitor",
            f"'{b['name']}' has {len(b['items'])} parts measured as {old}.\nNow set: {new}.\n\n"
            f"Yes = start a NEW batch for {new}\nNo = change '{b['name']}' to {new} (all parts re-evaluated)\n"
            "Cancel = do not measure")
        if ans is None:
            self.batch_to_ui(); return False
        if ans:
            self.new_batch()
        else:
            b["nominal"], b["v_rated"] = nom, vr
            self._desc_pending = False
            self.refresh_batch(); self.autosave_soon()
        return True

    def batch_to_ui(self):
        b = self.batch
        self._desc_pending = False
        self.v_bname.set(b["name"]); self.v_nom.set(f"{b['nominal'] * 1e6:g}" if b.get("nominal") else NO_V)
        self.v_vr.set(f"{b['v_rated']:g}" if b.get("v_rated") else NO_V)
        self.v_fc.set(fmt_freq(b["f_c"])); self.v_fesr.set(fmt_freq(b["f_esr"]))
        ids = [int(m.group()) for m in (re.match(r"\d+", str(i["id"])) for i in b["items"]) if m]
        self.v_nextid.set(str(max(ids) + 1 if ids else 1))
        self.cb_batch.configure(values=[x["name"] for x in self.batches])
        self._desc_pending = False
        self.refresh_batch()

    def new_batch(self):
        """New, empty batch with a unique name; nominal / rated V / frequencies = what the UI shows now."""
        names = {x["name"] for x in self.batches}
        k = len(self.batches) + 1
        while f"Batch {k}" in names:
            k += 1
        nb = self._new_batch(f"Batch {k}")
        nb.update(nominal=self.cap_nominal(), v_rated=self.cap_vr())
        try:
            nb.update(f_c=self._fc(), f_esr=self._fesr())
        except ValueError:
            pass
        self.batches.append(nb); self.batch = nb; self.batch_to_ui(); self.autosave_soon()
        self.lbl_last_status.configure(text="—", foreground=C["fg"]); self.lbl_last.configure(text="")
        self.lbl_last_why.configure(text=""); self.lbl_last_bin.configure(text="")
        self.status(f"{nb['name']} started", C["ok"])

    def rename_batch(self):
        new = self.v_bname.get().strip()
        if new and new not in [b["name"] for b in self.batches]:
            self.batch["name"] = new; self.batch_to_ui()
        elif new != self.batch["name"]:
            self.status("This batch name is already used – enter another one", C["warn"]); self.v_bname.set(self.batch["name"])

    def select_batch(self, name):
        idx = None
        try:
            idx = self.cb_batch.current()
        except Exception:
            pass
        if isinstance(idx, int) and 0 <= idx < len(self.batches):
            self.batch = self.batches[idx]; self.batch_to_ui(); return
        for b in self.batches:
            if b["name"] == name:
                self.batch = b; self.batch_to_ui(); return

    def _measure_part(self, b, new_dut=True):
        avg = max(1, int(self.v_avg.get() or 1))
        if new_dut:
            self.inst.new_dut(b["nominal"])
        pc, i1 = self.inst.stable_measure(b["f_c"], avg)
        if not (pc["theta"] < 0 and math.isfinite(pc.get("Cs", float("nan")))):
            raise core.InstrumentError(f"Not a capacitor at {fmt_freq(b['f_c'])} (θ = {pc['theta']:.1f}°) – check the part and the clips")
        pe, i2 = (pc, None) if b["f_esr"] == b["f_c"] else self.inst.stable_measure(b["f_esr"], avg)
        contact = "; ".join(f"{x} @ {fmt_freq(f)}" for x, f in ((i1, b["f_c"]), (i2, b["f_esr"])) if x)
        self._check_circuit(b["f_c"], pc)
        return {"readout": self.cfg.get("meas_mode", "Z-THETA"), "C": pc["Cs"], "D": pc["D"], "ESR_fc": pc["ESR"], "Z_fc": pc["Z"], "ESR": pe["ESR"],
                "Z_esr": pe["Z"], "theta_esr": pe["theta"], "f_c": b["f_c"], "f_esr": b["f_esr"], "contact": contact,
                "t": datetime.datetime.now().strftime("%H:%M:%S"), "date": datetime.date.today().isoformat()}

    def measure_next(self, item_id=None):
        """item_id given: re-measure that part; the result replaces it in place with ID 'n*'."""
        if self.v_autonext.get() and self.busy:
            self.status("Auto-measure is running — insert the next part", C["accent"]); return
        if item_id is None and not self._confirm_desc():
            return
        if not self.read_batch_params(need_nominal=True):
            return
        if self.busy:
            self.status(self.busy_text(), C["warn"]); return
        if self.inst and not self.discharge_ok():
            return
        b = self.batch
        pid = item_id or self.v_nextid.get().strip() or str(len(b["items"]) + 1)
        note = self.v_note.get() or ""

        def job():
            self.ui(self.status, f"{'Re-measuring' if item_id else 'Measuring'} #{pid}…", C["accent"])
            try:
                r = self._measure_part(b)
            finally:
                self.inst.park(b["f_c"])
            r.update(id=pid, note=note)
            self.ui(self._store_part, b, r, item_id is not None)
        self.run_job(job)

    def _store_part(self, b, r, replace):
        if b is not self.batch:
            self.batch = b; self.batch_to_ui()
        if replace:  # re-measure: same position, ID gets a '*', old values kept in 'prev'
            old_id = str(r["id"])
            for k, it in enumerate(b["items"]):
                if str(it["id"]) == old_id:
                    r["id"] = old_id.rstrip("*") + "*"
                    r["note"] = r.get("note") or it.get("note", "")
                    r["prev"] = {x: it.get(x) for x in ("C", "ESR", "D", "t")}
                    b["items"][k] = r
                    break
            else:
                b["items"].append(r)
        else:
            b["items"] = [i for i in b["items"] if str(i["id"]) != str(r["id"])] + [r]
            try:
                self.v_nextid.set(str(int(r["id"]) + 1))
            except ValueError:
                pass
            self.v_note.set("")
        self.refresh_batch(focus=r["id"])
        st = r.get("status", "?")
        self.lbl_last_status.configure(text=f"#{r['id']}  {st}", foreground=C[st.lower()] if st in ("OK", "WARN", "REJECT") else C["fg"])
        dv = f"  ({r['dev']:+.1f} %)" if math.isfinite(r.get("dev", float("nan"))) else ""
        self.lbl_last.configure(text=f"C {fmt_uF(r['C'], 4)}{dv}   ESR {fmt_ohm(r['ESR'], digits=4)}")
        bn = ana.bin_of(r, self.cfg["bins"])
        k = int(bn[3:]) - 1 if bn[3:].isdigit() else 0
        self.lbl_last_bin.configure(text=bn if bn != "—" else "", foreground=BIN_COLORS[min(k, len(BIN_COLORS) - 1)])
        self.beep(st)
        self.lbl_last_why.configure(text="\n".join(["• " + x for x in r.get("reasons", "").split("; ") if x]
                                                  + ["ⓘ " + x for x in r.get("info", "").split("; ") if x]),
                                    foreground=C[st.lower()] if st in ("OK", "WARN", "REJECT") else C["fg"])
        self.status(f"#{r['id']} " + ("re-measured (replaces the old value)" if replace else "measured")
                    + f" → {b['name']}"
                    + ("  ·  ⚠ unstable reading – check the clips and re-measure" if r.get("contact") else ""),
                    C["warn"] if r.get("contact") else C["ok"])
        self.autosave_soon()

    def remeasure(self):
        sel = self.tree.selection()
        if sel:
            self.measure_next(item_id=str(self.tree.item(sel[0])["values"][0]))
        else:
            self.status("Select a part in the table first", C["warn"])

    def delete_sel(self):
        ids = [str(self.tree.item(s)["values"][0]) for s in self.tree.selection()]
        if not ids:
            self.status("Select a part in the table first", C["warn"]); return
        txt = ", ".join("#" + i for i in ids[:8]) + (" …" if len(ids) > 8 else "")
        if not messagebox.askyesno("Delete", f"Delete {txt} from '{self.batch['name']}'?"):
            return
        ids = set(ids)
        self.batch["items"] = [i for i in self.batch["items"] if str(i["id"]) not in ids]
        self.refresh_batch(); self.autosave_soon()
        self.status(f"Deleted {txt}", C["dim"])

    def clear_batch(self):
        if self.batch["items"] and messagebox.askyesno("Clear", f"Delete all {len(self.batch['items'])} results of '{self.batch['name']}'?"):
            self.batch["items"] = []; self.v_nextid.set("1"); self.read_batch_params(); self.autosave_soon()

    def edit_note(self, e):
        sel = self.tree.selection()
        if not sel:
            return
        pid = str(self.tree.item(sel[0])["values"][0])
        it = next(i for i in self.batch["items"] if str(i["id"]) == pid)
        win = tk.Toplevel(self); win.configure(bg=C["panel"]); win.title(f"Note #{pid}")
        self._center(win, 420, 110)
        v = tk.StringVar(value=it.get("note", ""))
        en = ttk.Entry(win, textvariable=v, width=40); en.pack(padx=10, pady=10); en.focus()

        def ok(*_):
            it["note"] = v.get(); win.destroy(); self.refresh_batch()
        en.bind("<Return>", ok); ttk.Button(win, text="OK", command=ok).pack(pady=(0, 10))

    # --- auto-measure: detect insertion (stable C near nominal) -> measure -> wait for removal (open)
    def toggle_autonext(self):
        self._auto_on = bool(self.v_autonext.get())
        if self._auto_on:
            if (not self._confirm_desc() or not self.read_batch_params(need_nominal=True)
                    or (self.inst and not self.discharge_ok())):
                self.v_autonext.set(False); self._auto_on = False; return
            if not self.run_job(self._auto_job, done=self._auto_end, name="Auto-measure", long="bar"):
                self.v_autonext.set(False)
        else:
            self.stop_flag.set()

    def _auto_end(self):
        self._auto_on = False
        if self.inst:
            if isinstance(self.inst, core.SimHM8118):
                self.inst.sim_state = "part"  # simulator: a part is in the clips again
            self.run_job(self.inst.park, self.batch["f_c"], wait=True)
        self.v_autonext.set(False)
        self.lbl_det.configure(text="● Auto-measure off", foreground=C["dim"]); self.lbl_detz.configure(text="")

    def _part_state(self, p, nom):
        if p["state"] != "part":
            return p["state"]
        cs = p.get("Cs", float("nan"))
        if p.get("theta", 0) < 0 and math.isfinite(cs) and (not nom or 0.05 * nom < cs < 20 * nom):
            return "part"
        return "other"

    def _auto_job(self):
        """v0.10: the batch is read again in every loop - a part always goes to the batch shown at that moment
        (v0.9 kept the batch from the start of auto-measure, so 'New batch' did not separate the results)."""
        sim = isinstance(self.inst, core.SimHM8118)
        phase, stable, last = "insert", 0, None
        while self._auto_on and not self.stop_flag.is_set():
            b = self.batch
            p = self.inst.probe(b["f_c"])
            st = self._part_state(p, b["nominal"])
            if phase == "insert":
                if st == "part":
                    stable = stable + 1 if last and abs(p["Cs"] / last - 1) < 0.03 else 1
                    last = p["Cs"]
                    self.ui(self._auto_show, "contact" if stable < 2 else "measuring", st, p)
                    if stable >= 2:
                        if self._desc_pending:  # nominal changed in the UI - wait for the user's decision
                            self.ui(self._auto_desc_stop); return
                        b = self.batch
                        try:
                            r = self._measure_part(b, new_dut=False)
                        except core.InstrumentError as e:
                            self.ui(self.status, core.user_error(e), C["warn"]); self.ui(self.log, f"auto-measure: {e}  raw: {self.inst.last_raw!r}"); stable = 0; continue
                        self.ui(self._auto_store, b, r)
                        phase, stable, last = "remove", 0, None
                        if sim:
                            self.inst.sim_state = "open"
                else:
                    stable, last = 0, None
                    self.ui(self._auto_show, "insert", st, p)
            else:
                stable = stable + 1 if st == "open" else 0
                self.ui(self._auto_show, "remove", st, p)
                if stable >= 2:
                    phase, stable = "insert", 0
                    if sim:
                        self.inst.new_dut(self.batch["nominal"]); self.inst.sim_state = "part"
            time.sleep(0.25)

    def _auto_desc_stop(self):
        self.status("Auto-measure stopped: Nominal / Rated V changed – switch it on again and confirm the change", C["warn"])

    def _auto_store(self, b, r):
        if b is not self.batch:  # batch was switched while measuring: store into the batch now shown
            b = self.batch
        r.update(id=self.v_nextid.get().strip() or str(len(b["items"]) + 1), note=self.v_note.get() or "")
        self._store_part(b, r, False)

    def _auto_show(self, phase, st, p):
        txt = {"open": "OPEN", "short": "SHORT", "other": "unexpected value", "part": "part"}.get(st, st)
        msg, col = {
            "insert": ("● Waiting for part…", C["dim"]),
            "contact": ("● Part detected — checking contact…", C["accent"]),
            "measuring": ("● Measuring…", C["accent"]),
            "remove": ("● Done — remove the part", C["ok"]),
        }[phase]
        if phase == "insert" and st == "short":
            msg, col = "● SHORT – separate the clips", C["warn"]
        elif phase == "insert" and st == "other":
            msg, col = "● C far from Nominal – check part / Nominal", C["warn"]
        self.lbl_det.configure(text=msg, foreground=col)
        cs = p.get("Cs", float("nan"))
        self.lbl_detz.configure(text=(f"{txt}:  |Z| {fmt_ohm(p.get('Z'))}" if math.isfinite(p.get("Z", float("nan"))) else f"{txt}: no reading (|Z| over range)")
                                + (f"   C {fmt_uF(cs, 4)}" if st in ("part", "other") and math.isfinite(cs) else "")
                                + f"  @ {fmt_freq(p['f'])}")

    def refresh_batch(self, focus=None):
        """focus: part id to scroll to; default = the last row (newest part always visible)."""
        b = self.batch
        s = core.evaluate(b["items"], b, self.ev, self.ref)
        try:
            sel = {str(self.tree.item(x)["values"][0]) for x in self.tree.selection()}
        except Exception:
            sel = set()
        self.tree.delete(*self.tree.get_children())
        self._iid_of = {}
        its = self.table_items(b["items"])  # default: measurement order; sorting / filter only in the table
        r2 = lambda v: f"{v:.2f}" if v else "—"
        rows = []
        for i in its:
            vals = (i["id"], i["status"], fmt_uF(i["C"], unit=False), f"{i['dev']:+.1f}" if math.isfinite(i["dev"]) else "—",
                    core.fmt_D(i["D"]), r2(i.get("ref_ratio")) + (" ⓘ" if i.get("info") else ""),
                    fmt_ohm(i["ESR"], unit=False), r2(i.get("esr_cat")), r2(i.get("esr_med")),
                    fmt_ohm(i.get("Z_esr"), unit=False), f"{i['score']:.2f}", ana.bin_of(i, self.cfg["bins"]), core.reasons_text(i), i.get("note", ""))
            self._iid_of[str(i["id"])] = self.tree.insert("", "end", tags=(i["status"],), values=vals)
            rows.append(vals)
        self._fit_columns(rows)
        keep = [self._iid_of[k] for k in sel if k in self._iid_of]
        if keep:
            try:
                self.tree.selection_set(keep)
            except Exception:
                pass
        ch = self.tree.get_children()
        tgt = self._iid_of.get(str(focus)) if focus is not None else (ch[-1] if ch else None)
        if tgt:
            self.tree.see(tgt)
        (ana.draw_histogram if self.v_hist.get() else core.draw_batch)(self.fig_b, b["items"], s, self.ev)
        self._tip, self._tip_key = None, None
        self._b_mark(draw=False)
        self.can_b.draw_idle()
        ref = []
        if s["esr_ref"]:
            ref.append(f"ESR ref ({core.esr_ref_name(s['esr_ref_src'])}) @{fmt_freq(b['f_esr'])}: {fmt_ohm(s['esr_ref'])}")
        if s["tan_delta_spec"]:
            ref.append(f"tanδ ≤ {s['tan_delta_spec']:.2f} (new part)")
        if not b.get("nominal"):
            ref = ["Enter Nominal [µF] (needed for ΔC and ESR ref)"]
        elif s["tan_delta_spec"] is None and b.get("v_rated") and not core.tand_freq_ok(b["f_c"]):
            ref.append("tanδ spec only for C @100 Hz")
        if self._desc_pending:
            ref.insert(0, f"⚠ UI differs from '{b['name']}' ({fmt_uF(b['nominal'])}"
                          + (f" / {b['v_rated']:g} V" if b.get("v_rated") else "") + ") — asked at next MEASURE")
        self.lbl_bref.configure(text="\n".join(ref) if ref else "Set Rated V for ESR ref and tanδ spec",
                                foreground=C["warn"] if self._desc_pending else C["dim"])
        st = ana.batch_stats(b["items"], self.ev)
        sig = fmt_ohm(st["ESR"]["std"]) if st["ESR"]["std"] else "—"
        self.lbl_sum.configure(text=(f"n = {s['n']}:  OK {s['ok']}   WARN {s['warn']}   REJECT {s['reject']}\n"
                                     f"C  median {fmt_uF(st['C']['median'], 4)}, σ {fmt_uF(st['C']['std'], 3) if st['C']['std'] else '—'}\n"
                                     f"    {fmt_uF(st['C']['min'], 4)} … {fmt_uF(st['C']['max'], 4)}\n"
                                     f"ESR  median {fmt_ohm(st['ESR']['median'], digits=4)}, σ {sig}\n"
                                     f"    {fmt_ohm(st['ESR']['min'], digits=4)} … {fmt_ohm(st['ESR']['max'], digits=4)}") if s["n"] else "")

    def _fit_columns(self, rows):
        """Columns as wide as their numbers/header; Reasons and Note take the rest."""
        try:
            import tkinter.font as tkfont
            fb, fh = tkfont.Font(font=FONT_TBL), tkfont.Font(font=FONT_TBL_B)
        except Exception:
            return
        for k, (c_, h) in enumerate(zip(self._bcols, self._bheads)):
            w = max([fh.measure(h)] + [fb.measure(str(r[k])) for r in rows]) + 14
            if c_ == "reasons":
                w = min(max(w, 160), 520)
            elif c_ == "note":
                w = min(max(w, 80), 240)
            try:
                self.tree.column(c_, width=w)
            except Exception:
                pass

    # --- batch plot: hover tooltip, click -> table row, selected part highlighted
    def _b_hit(self, ev_):
        hm = getattr(self.fig_b, "hm", None)
        if not hm or ev_.inaxes not in hm["axes"] or ev_.xdata is None:
            return None
        k = int(round(ev_.xdata))
        if 0 <= k < len(hm["items"]) and abs(ev_.xdata - k) <= max(0.45, hm["width"] / 2):
            return hm["axes"][ev_.inaxes], k
        return None

    def _b_text(self, kind, it):
        st = f"#{it['id']}  {it['status']}"
        if kind == "dev":
            dv = f"ΔC {it['dev']:+.1f} %" if math.isfinite(it.get("dev", float("nan"))) else "ΔC —"
            lines = [st, f"C  {fmt_uF(it['C'])}", dv]
        elif kind == "esr":
            lines = [st, f"ESR  {fmt_ohm(it['ESR'])} @ {fmt_freq(it.get('f_esr', 0))}"]
            if it.get("esr_med"):
                lines.append(f"{it['esr_med']:.2f}× median" + (f",  {it['esr_cat']:.2f}× ESR ref" if it.get("esr_cat") else ""))
        else:
            lines = [st, f"D = tanδ  {core.fmt_D(it['D'])} @ {fmt_freq(it.get('f_c', 100))}"]
            if it.get("ref_ratio"):
                lines.append(f"{it['ref_ratio']:.2f}× new-part spec")
        if it.get("reasons"):
            lines.append(it["reasons"])
        return "\n".join(lines)

    def _b_tip(self, hit, ev_=None):
        key = None if hit is None else (hit, ev_.inaxes)
        if key == self._tip_key and (hit is None or self._tip is not None):
            return  # same bar: no redraw (keeps the GUI fast)
        if self._tip is not None:
            try:
                self._tip.remove()
            except Exception:
                pass
            self._tip = None
        self._tip_key = key
        if hit is not None:
            kind, k = hit
            it = self.fig_b.hm["items"][k]
            right = k > len(self.fig_b.hm["items"]) * 0.6
            ylo, yhi = ev_.inaxes.get_ylim()
            low = (ev_.ydata - ylo) < 0.5 * (yhi - ylo)
            self._tip = ev_.inaxes.annotate(
                self._b_text(kind, it), xy=(ev_.xdata, ev_.ydata), xytext=(-14 if right else 14, 10 if low else -10),
                textcoords="offset points", ha="right" if right else "left", va="bottom" if low else "top",
                fontsize=9, color=C["fg"], zorder=50, annotation_clip=False,
                bbox=dict(boxstyle="round,pad=0.4", fc="#111316", ec=C["accent"], lw=0.8, alpha=0.96))
        self.can_b.draw_idle()

    def _b_hover(self, ev_):
        self._b_tip(self._b_hit(ev_), ev_)

    def _b_click(self, ev_):
        hit = self._b_hit(ev_)
        if hit is None:
            return
        pid = str(self.fig_b.hm["items"][hit[1]]["id"])
        iid = self._iid_of.get(pid)
        if iid:
            self.tree.selection_set(iid); self.tree.focus(iid); self.tree.see(iid)
            try:
                self.tree.focus_set()  # so that the Delete key works right after a click on a bar
            except Exception:
                pass
            self._b_mark()

    def _b_mark(self, draw=True):
        """Selected table rows -> white outline on their bars."""
        hm = getattr(self.fig_b, "hm", None)
        if not hm:
            return
        try:
            sel = {str(self.tree.item(x)["values"][0]) for x in self.tree.selection()}
        except Exception:
            sel = set()
        for bars in hm["bars"]:
            for b, it in zip(bars, hm["items"]):
                if str(it["id"]) in sel:
                    b.set_edgecolor("#ffffff"); b.set_linewidth(2.2)
                else:
                    ec, lw = getattr(b, "hm_orig", (C["fg"], 0.3))
                    b.set_edgecolor(ec); b.set_linewidth(lw)
        if draw:
            self.can_b.draw_idle()

    # ================================================================ sweep tab
    def _tab_sweep(self):
        t = ttk.Frame(self.nb)
        self.nb.add(t, text="Sweeps")
        left = ttk.Frame(t, style="Panel.TFrame", padding=10, width=340)
        left.pack(side="left", fill="y", padx=(0, 6)); left.pack_propagate(False)
        ttk.Label(left, text="Sweep type", style="H.TLabel").pack(anchor="w")
        self.v_skind = tk.StringVar(value="freq")
        self._sweep_epoch = 0
        for k, lab in (("freq", "Frequency (impedance spectrum)"), ("level", "AC test level"),
                       ("bias", "DC bias voltage"), ("time", "Time / drift (warm-up, stability)")):
            ttk.Radiobutton(left, text=lab, value=k, variable=self.v_skind, command=self._skind_changed).pack(anchor="w")
        self.sw_opts = ttk.Frame(left, style="Panel.TFrame"); self.sw_opts.pack(fill="x", pady=6)
        self.v_f1 = tk.StringVar(value="20Hz"); self.v_f2 = tk.StringVar(value="200kHz")
        self.v_lvls = tk.StringVar(value="0.05 0.1 0.25 0.5 0.75 1 1.25 1.5")
        self.v_bias = tk.StringVar(value="0 0.5 1 1.5 2 2.5 3 3.5 4 4.5 5")
        self.v_sfix = tk.StringVar(value="1kHz")
        self.v_tint = tk.StringVar(value="1"); self.v_tdur = tk.StringVar(value="60")
        self._sweep_opts()
        self.v_sname = tk.StringVar(value="")
        self._row(left, "Trace name", lambda f: ttk.Entry(f, textvariable=self.v_sname, width=14), lw=11)
        sb = ttk.Frame(left, style="Panel.TFrame"); sb.pack(fill="x", pady=6)
        ttk.Button(sb, text="▶ Start", style="Accent.TButton", command=self.start_sweep).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(sb, text="■ Stop", command=self.stop_all).pack(side="left", expand=True, fill="x", padx=1)
        cb = ttk.Frame(left, style="Panel.TFrame"); cb.pack(fill="x")
        ttk.Button(cb, text="Remove last", command=self.remove_trace).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(cb, text="Clear all", command=self.clear_traces).pack(side="left", expand=True, fill="x", padx=1)

        rf = ttk.Frame(left, style="Panel.TFrame"); rf.pack(fill="x", pady=(4, 0))
        ttk.Button(rf, text="★ Set last as REF", command=self.set_sweep_ref).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(rf, text="Clear REF", command=self.clear_sweep_ref).pack(side="left", expand=True, fill="x", padx=1)
        self.v_showref = tk.BooleanVar(value=self.cfg.get("show_sweep_ref", True))
        ttk.Checkbutton(left, text="Show reference trace (golden part)", variable=self.v_showref,
                        command=self._showref_changed).pack(anchor="w", pady=(2, 0))
        self.lbl_sref = ttk.Label(left, text="", style="Dim.TLabel"); self.lbl_sref.pack(anchor="w")
        ttk.Label(left, text="Plot", style="H.TLabel").pack(anchor="w", pady=(10, 0))
        names = list(core.SWEEP_PARAMS)
        top0, bot0 = self.cfg.get("sweep_top", "Cs [µF]"), self.cfg.get("sweep_bot", "ESR [Ω]")
        self.v_ptop = tk.StringVar(value=top0 if top0 in names else "Cs [µF]")
        self.v_pbot = tk.StringVar(value=bot0 if bot0 in names else "ESR [Ω]")
        for lab, v in (("Top", self.v_ptop), ("Bottom", self.v_pbot)):
            w = self._row(left, lab, lambda f, v=v: ttk.Combobox(f, textvariable=v, values=names, state="readonly", width=12), lw=8)
            w.bind("<<ComboboxSelected>>", lambda e: self._plot_pair())
        pr = ttk.Frame(left, style="Panel.TFrame"); pr.pack(fill="x", pady=2)
        for lab, a, b in (("C/ESR", "Cs [µF]", "ESR [Ω]"), ("|Z|/θ", "|Z| [Ω]", "θ [°]"), ("D/Ls", "D", "Ls [H]")):
            ttk.Button(pr, text=lab, command=lambda a=a, b=b: self._plot_pair(a, b)).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Label(left, text="Analysis (last trace)", style="H.TLabel").pack(anchor="w", pady=(10, 0))
        self.lbl_sw = ttk.Label(left, text="", style="Panel.TLabel", justify="left", font=MONO); self.lbl_sw.pack(anchor="w")

        right = ttk.Frame(t); right.pack(side="left", fill="both", expand=True)
        self.fig_s = Figure(figsize=(9, 7), dpi=96)
        self.can_s = FigureCanvasTkAgg(self.fig_s, master=right)
        self.can_s.get_tk_widget().pack(fill="both", expand=True)
        self.redraw_sweep()

    def _sweep_opts(self):
        for w in self.sw_opts.winfo_children():
            w.destroy()
        k = self.v_skind.get()
        o = self.sw_opts
        if k == "freq":
            for lab, v in (("Start", self.v_f1), ("Stop", self.v_f2)):
                w = self._row(o, lab, lambda f, v=v: ttk.Combobox(f, textvariable=v, values=FREQ_LABELS, state="readonly", width=10), lw=11)
                w.bind("<<ComboboxSelected>>", lambda e: self._sweep_count())
            self.lbl_npts = ttk.Label(o, text="", style="Dim.TLabel"); self.lbl_npts.pack(anchor="w")
            self._sweep_count()
        else:
            if k == "level":
                ttk.Label(o, style="Dim.TLabel", justify="left", wraplength=300,
                          text="C and ESR vs. measuring voltage. Jumps or scatter = poor contact or damaged part. "
                               "Band on the plot: ±1 % around the median.").pack(anchor="w", pady=(0, 4))
            elif k == "bias":
                ttk.Label(o, style="Dim.TLabel", justify="left", wraplength=300,
                          text="C vs. internal DC bias. Mind polarity: + to the HIGH side.").pack(anchor="w", pady=(0, 4))
            else:
                self._row(o, "Interval [s]", lambda f: ttk.Entry(f, textvariable=self.v_tint, width=8), lw=11)
                self._row(o, "Duration [s]", lambda f: ttk.Entry(f, textvariable=self.v_tdur, width=8), lw=11)
            self._row(o, "Frequency", lambda f: ttk.Combobox(f, textvariable=self.v_sfix, values=FREQ_LABELS, state="readonly", width=10), lw=11)

    def _sweep_count(self):
        try:
            n = len(self._sweep_points()) if self.v_skind.get() == "freq" else 0
            self.lbl_npts.configure(text=f"Points: {n}")
        except (ValueError, IndexError, AttributeError):
            pass

    def _sweep_points(self):
        k = self.v_skind.get()
        if k == "freq":
            f1 = core.HM_FREQS[FREQ_LABELS.index(self.v_f1.get())]; f2 = core.HM_FREQS[FREQ_LABELS.index(self.v_f2.get())]
            return core.freqs_between(f1, f2)  # always every available HM8118 frequency
        if k == "level":
            return [min(1.5, max(0.05, v)) for v in core.parse_list(self.v_lvls.get())]
        if k == "bias":
            return [min(5.0, max(0.0, v)) for v in core.parse_list(self.v_bias.get())]
        n = int(float(self.v_tdur.get()) / max(0.2, float(self.v_tint.get()))) + 1
        return list(range(n))

    def start_sweep(self):
        try:
            pts = self._sweep_points()
        except (ValueError, IndexError) as e:
            self.log(repr(e)); self.status("Sweep: enter numbers separated by spaces, e.g. 0.5 1 1.5", C["reject"]); return
        if not pts:
            self.status("Sweep: no points in this range – change Start / Stop or the list", C["reject"]); return
        if self.busy:
            self.status(self.busy_text(), C["warn"]); return
        if self._cont:
            self.stop_cont()
        k = self.v_skind.get()
        name = self.v_sname.get().strip() or f"{k} #{len(self.traces) + 1}"
        tr = {"name": name, "kind": k, "points": [], "t": datetime.datetime.now().isoformat(timespec="seconds")}
        ffix = core.HM_FREQS[FREQ_LABELS.index(self.v_sfix.get())]
        if not self.inst:
            self.run_job(lambda: None); return
        if not self.discharge_ok():
            return
        f_home = self._fc()  # afterwards the bridge goes back to the C frequency (default 100 Hz)
        interval = max(0.2, float(self.v_tint.get() or 1))
        avg = max(1, int(self.v_avg.get() or 1))
        tr["epoch"] = self._sweep_epoch
        bias_settle = float(self.cfg.get("bias_settle_s", 1.5))
        self.traces.append(tr)

        def job():
            t0 = time.time()
            fails, err = 0, None
            self.inst._set("rate", 0, wait=False)  # sweeps always at FAST rate
            try:
                for n, x in enumerate(pts):
                    if self.stop_flag.is_set():
                        break
                    try:
                        if k == "freq":
                            p = self.inst.measure_z(x, avg)
                        elif k == "level":
                            self.inst.set_level(x); p = self.inst.measure_z(ffix, avg)
                        elif k == "bias":
                            if self.inst.set_bias(x):
                                time.sleep(bias_settle)  # electrolytic is charged through the bias source
                            p = self.inst.measure_z(ffix, avg)
                        else:
                            while time.time() - t0 < n * interval and not self.stop_flag.is_set():
                                time.sleep(0.05)
                            p = self.inst.measure_z(ffix, avg); x = round(time.time() - t0, 2)
                    except core.InstrumentError as e:  # NoDut, timeout, invalid reply
                        fails += 1
                        self.ui(self.log, f"sweep point {n + 1}/{len(pts)}, x = {x}: {e}  raw: {self.inst.last_raw!r}")
                        if fails >= 3:
                            at = {"freq": fmt_freq(x), "time": f"{x:g} s"}.get(k, f"{x:g} V")
                            err = f"Sweep stopped at point {n + 1}/{len(pts)} ({at}): 3 failed readings – check clips and cable"
                            break
                        continue
                    fails = 0
                    p["x"] = x
                    tr["points"].append(p)
                    self.ui(self._sweep_progress, n + 1, len(pts))
            finally:
                self.inst._set("rate", self.cfg.get("rate", 1), wait=False)
                if k == "level":
                    self.inst.set_level(float(self.v_level.get() or 1))
                elif k == "bias":
                    self.inst.set_bias(0)
                try:
                    self.inst.park(f_home)
                except Exception as e:  # noqa
                    self.ui(self.log, f"park: {e}")
                self.ui(self._sweep_done, tr, err)
        self.run_job(job, name="Sweep", long="steps")

    def _sweep_progress(self, n, tot):
        self.prog.configure(maximum=tot, value=n)
        self.status(f"Sweep: point {n} of {tot} – Esc to stop", C["accent"])
        self.schedule_redraw("sweep", self.redraw_sweep)

    def _sweep_done(self, tr, err=None):
        if not tr["points"] and tr in self.traces:
            self.traces.remove(tr)
        self.prog.configure(value=0)
        if err:
            self.status(err, C["warn"])
        elif tr["points"]:
            self.status("Sweep stopped – the measured points are kept" if self.stop_flag.is_set() else "Sweep finished", C["ok"])
        self.redraw_sweep()
        self.autosave_soon()

    def _skind_changed(self):
        """New sweep type -> options for that type and a fresh, empty plot (old traces stay in the report)."""
        self._sweep_epoch += 1
        self._sweep_opts()
        self.redraw_sweep()

    def _plot_pair(self, top=None, bot=None):
        if top:
            self.v_ptop.set(top); self.v_pbot.set(bot)
        self.cfg["sweep_top"], self.cfg["sweep_bot"] = self.v_ptop.get(), self.v_pbot.get(); core.save_config(self.cfg)
        self.redraw_sweep()

    def _shown_traces(self):
        k = self.v_skind.get()
        return [t for t in self.traces if t["kind"] == k and t.get("epoch", 0) == self._sweep_epoch]

    def redraw_sweep(self):
        tk_ = self._shown_traces()
        for t in tk_:
            t["markers"] = core.sweep_analysis(t["points"]) if t["kind"] == "freq" else []
        ref = self._sweep_ref_shown()
        core.draw_sweep(self.fig_s, tk_, self.v_ptop.get(), self.v_pbot.get(), x_log=self.cfg.get("x_log", True),
                        xkind=self.v_skind.get(), band_pct=1.0 if self.v_skind.get() == "level" else None, ref=ref)
        self.can_s.draw_idle()
        self.lbl_sw.configure(text=core.sweep_summary(tk_[-1], ref) if tk_ else "")
        r = self.sweep_ref.get(self.v_skind.get())
        self.lbl_sref.configure(text=f"REF: {r['name']}" if r else "REF: none (measure a good part, then ★)")

    def _sweep_ref_shown(self):
        return self.sweep_ref.get(self.v_skind.get()) if self.v_showref.get() else None

    def set_sweep_ref(self):
        k = self.v_skind.get()
        tk_ = [t for t in self.traces if t["kind"] == k and t["points"]]
        if not tk_:
            self.status("No trace of this sweep type yet – run a sweep first", C["warn"]); return
        t = tk_[-1]
        self.sweep_ref[k] = json.loads(json.dumps({x: v for x, v in t.items() if x not in ("markers", "epoch")}, default=str))
        self.status(f"Reference for {core.SWEEP_X[k]}: {t['name']}", C["ok"])
        self.redraw_sweep(); self.autosave_soon()

    def clear_sweep_ref(self):
        self.sweep_ref.pop(self.v_skind.get(), None); self.redraw_sweep(); self.autosave_soon()

    def _showref_changed(self):
        self.cfg["show_sweep_ref"] = bool(self.v_showref.get()); core.save_config(self.cfg); self.redraw_sweep()

    def remove_trace(self):
        tk_ = self._shown_traces()
        if tk_:
            self.traces.remove(tk_[-1]); self.redraw_sweep(); self.autosave_soon()

    def clear_traces(self):
        self.traces = []; self.redraw_sweep(); self.autosave_soon()

    # ================================================================ calibration wizard
    def open_cal_wizard(self):
        self._cal_offered = True
        if self._cal:
            return
        if self._cont:
            self.stop_cont()
        w = tk.Toplevel(self); w.configure(bg=C["panel"]); w.title("Open / Short calibration")
        w.transient(self)
        fr = ttk.Frame(w, style="Panel.TFrame", padding=16); fr.pack(fill="both", expand=True)
        ttk.Label(fr, text="Open / Short calibration (recommended)", style="H.TLabel").pack(anchor="w")
        ttk.Label(fr, style="Panel.TLabel", justify="left", wraplength=520,
                  text="Removes the influence of the test leads/clips. Do it after power-on and whenever you change leads. "
                       "The wizard watches the clips and starts each step by itself when the condition is stable. "
                       "No test frequency has to be chosen. Keep the leads in the same position as when measuring. "
                       "The bridge is set to C-R / SER before every step.").pack(anchor="w", pady=(4, 4))
        cal = self.cfg.get("cal_date")
        ttk.Label(fr, text=f"Last open/short calibration: {cal}" if cal else "Not calibrated yet with this program.",
                  style="Dim.TLabel").pack(anchor="w", pady=(0, 4))
        st = {"win": w, "step": "open", "cnt": 0, "running": False, "auto": tk.BooleanVar(value=True)}
        st["l_circ"] = ttk.Label(fr, text="", style="Dim.TLabel", justify="left"); st["l_circ"].pack(anchor="w", pady=(0, 10))
        st["l_open"] = ttk.Label(fr, text="", style="Panel.TLabel", font=FONT_B); st["l_open"].pack(anchor="w")
        st["l_short"] = ttk.Label(fr, text="", style="Panel.TLabel", font=FONT_B); st["l_short"].pack(anchor="w", pady=(4, 0))
        st["l_live"] = ttk.Label(fr, text="Live: —", style="Mid.TLabel"); st["l_live"].pack(anchor="w", pady=10)
        ttk.Checkbutton(fr, text="Start automatically when detected", variable=st["auto"]).pack(anchor="w")
        bf = ttk.Frame(fr, style="Panel.TFrame"); bf.pack(fill="x", pady=(12, 0))
        ttk.Button(bf, text="Run OPEN now", command=lambda: self._cal_run("open")).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf, text="Run SHORT now", command=lambda: self._cal_run("short")).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf, text="Close", command=self._cal_close).pack(side="left", expand=True, fill="x", padx=1)
        w.protocol("WM_DELETE_WINDOW", self._cal_close)
        self._cal = st
        self._circ_info()
        self._cal_labels()
        self._center(w, 620, 520)  # middle of the screen
        self.after(300, self._cal_poll)

    def _cal_labels(self):
        st = self._cal
        if not st:
            return
        icon = {"todo": "○", "now": "▶", "run": "…", "done": "✔"}
        so = "done" if st["step"] in ("short", "done") else ("run" if st["running"] else "now")
        ss = "done" if st["step"] == "done" else ("todo" if st["step"] == "open" else ("run" if st["running"] else "now"))
        st["l_open"].configure(text=f"{icon[so]}  1. OPEN — leave the clips apart (nothing connected)",
                               foreground=C["ok"] if so == "done" else (C["accent"] if so != "todo" else C["dim"]))
        st["l_short"].configure(text=f"{icon[ss]}  2. SHORT — clip both clips together / to a shorting bar",
                                foreground=C["ok"] if ss == "done" else (C["accent"] if ss != "todo" else C["dim"]))

    def _cal_poll(self):
        st = self._cal
        if not st or st["step"] == "done":
            return
        if st["running"] or not self.inst or self.busy:
            self.after(500, self._cal_poll); return
        f = 1000.0

        def job():
            p = self.inst.probe(f)
            self.ui(self._cal_seen, p)
        self.run_job(job, done=lambda: self.after(600, self._cal_poll), name="Checking the clips")

    def _cal_seen(self, p):
        st = self._cal
        if not st or st["running"]:
            return
        z, th = p.get("Z", float("nan")), p.get("theta", float("nan"))
        is_open = p["state"] == "open"
        is_short = p["state"] == "short" or (p["state"] == "part" and math.isfinite(z) and z < 0.5 and not th < -30)
        state = "OPEN" if is_open else ("SHORT" if is_short else "part / other")
        st["l_live"].configure(text=f"Live: {state}   |Z| = {fmt_ohm(z)} @ 1 kHz")
        want = is_open if st["step"] == "open" else is_short
        st["cnt"] = st["cnt"] + 1 if want else 0
        if want and st["cnt"] >= 3 and st["auto"].get():
            self._cal_run(st["step"])

    def _cal_run(self, kind):
        st = self._cal
        if not st or not self.inst:
            self.status("Not connected – open ⚙ Setup or enable Simulator", C["reject"]); return
        st["running"] = True; st["step"] = kind; self._cal_labels()
        st["l_live"].configure(text=f"{kind.upper()} calibration running (≈{self.cfg.get('cal_wait_s', 10):g} s) — do not touch the clips")
        self.status(f"{kind.upper()} calibration running – do not touch the clips", C["accent"])

        def fin():
            if not self._cal:
                return
            st["running"] = False; st["cnt"] = 0
            st["step"] = "short" if kind == "open" else "done"
            self._cal_labels()
            self.status("OPEN calibration done – now clip both clips together" if kind == "open" else "Calibration finished – insert a capacitor", C["ok"])
            if st["step"] == "done":
                self.cfg["cal_date"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
                self.cfg["cal_circuit"] = self.cfg.get("circuit", 1); core.save_config(self.cfg)
                st["l_live"].configure(text="Calibration finished ✔  — you can close this window")
        fc = self._fc()

        def job():
            self.inst.calibrate(kind)
            self.inst.park(fc)
        if not self.run_job(job, done=fin, wait=True, name="Calibration", long="bar") and not self.busy:
            st["running"] = False

    def _center(self, win, w, h):
        """Place a window in the middle of the screen."""
        try:
            win.update_idletasks()
            x = max(0, (int(win.winfo_screenwidth()) - w) // 2)
            y = max(0, (int(win.winfo_screenheight()) - h) // 2)
            win.geometry(f"{w}x{h}+{x}+{y}")
            win.lift(); win.focus_force()
        except Exception:
            pass

    def _cal_close(self):
        st, self._cal = self._cal, None
        if st:
            try:
                st["win"].destroy()
            except Exception:
                pass

    # ================================================================ connection
    def refresh_ports(self):
        ports = core.list_ports()
        self.cb_port.configure(values=[f"{d}  —  {desc}" for d, desc in ports])

    def _port_dev(self):
        return self.v_port.get().split("—")[0].strip()

    def _save_conn(self):
        try:
            baud = int(self.v_baud.get())
        except ValueError:
            baud = 9600
        self.cfg.update(port=self._port_dev(), baud=baud, simulator=self.v_sim.get(), auto_connect=self.v_auto.get())
        core.save_config(self.cfg)

    def _connected(self, inst):
        self.inst = inst
        if inst:
            inst.log = self.inst_log
            self.conn_dot.configure(fg=C["ok"])
            self.conn_lbl.configure(text=f"{inst.idn}" + (f"  ({inst.port} @ {inst.baud})" if hasattr(inst, "port") else ""))
            cal = self.cfg.get("cal_date")
            self.status("Connected" + (f" · last Open/Short calibration {cal}" if cal else " · Open/Short calibration not done yet – recommended"), C["ok"])
            if hasattr(inst, "port"):
                self.v_port.set(inst.port); self.v_baud.set(str(inst.baud))
            self._save_conn()
            if self.cfg.get("first_run"):
                self.cfg["first_run"] = False; core.save_config(self.cfg)
                self.after(800, lambda: self.show_drawer(False))
            if not self._cal_offered:  # calibration window at every program start
                self._cal_offered = True
                self.after(900, self.open_cal_wizard)
        else:
            self.conn_dot.configure(fg=C["reject"]); self.conn_lbl.configure(text="Disconnected")

    def connect(self):
        self.disconnect(); self._save_conn(); self.apply_meas(send=False)
        dev = self._port_dev()

        def job():
            if self.v_sim.get():
                inst = core.SimHM8118(self.cfg)
            else:
                if not dev:
                    raise core.InstrumentError("No port selected – select one or press Auto-detect")
                self.ui(self.status, f"Connecting {dev}…", C["accent"])
                inst = core.SerialHM8118(self.cfg, dev, int(self.v_baud.get()))
            inst.apply_setup()  # sends CIRC (SER), level, rate, bias off
            inst.park(fc)
            self.ui(self._connected, inst)
        fc = self._fc()
        self.run_job(job, need_inst=False, name="Connecting", long="bar")

    def auto_connect(self, force_scan=False):
        if self.v_sim.get() and not force_scan:
            return self.connect()
        self.disconnect()
        pref = self._port_dev()
        fc = self._fc()

        def job():
            self.ui(self.status, "Searching for HM8118…", C["accent"])
            inst = core.autodetect(self.cfg, log=self.inst_log, preferred=pref, stop=self.stop_flag)
            if inst:
                inst.apply_setup()
                inst.park(fc)
                self.ui(self._connected, inst)
            else:
                self.ui(self.status, "HM8118 not found – check cable and power, or enable Simulator in ⚙ Setup", C["warn"])
                self.ui(self.show_drawer, True)
        self.run_job(job, need_inst=False, name="Connecting", long="bar")

    def disconnect(self):
        if self._cont:
            self.stop_cont()
        if self.inst:
            self.v_autonext.set(False); self._auto_on = False
            self.inst.close(); self.inst = None
        self._connected(None)

    def apply_meas(self, send=True):
        try:
            self.cfg["level_v"] = min(1.5, max(0.05, float(self.v_level.get().replace(",", "."))))
        except ValueError:
            self.status("AC level: enter a number from 0.05 to 1.5", C["reject"]); return
        self.cfg["rate"] = ["Fast", "Medium", "Slow"].index(self.v_rate.get())
        self.cfg["meas_mode"] = "Z-THETA" if self.v_mmode.get().startswith("Z") else "C-R"
        self.cfg["sync_read"] = bool(self.v_sync.get())
        core.save_config(self.cfg)
        if send and self.inst:
            self.inst.cfg.update(self.cfg)
            fc = self._fc()
            self.run_job(lambda: (self.inst.apply_setup(), self.inst.park(fc)), done=lambda: self.status("Settings sent to the bridge", C["ok"]), name="Applying settings")

    def apply_eval(self):
        try:
            for k, v in self.v_ev.items():
                x = float(v.get().replace(",", "."))
                if not (math.isfinite(x) and x > 0):
                    raise ValueError
                self.ev[k] = x
        except ValueError:
            self.status("Capacitor evaluation: enter numbers only, e.g. 20 or 1.5", C["reject"]); return
        self.ev["show_band"] = self.v_band.get()
        self.ev["cap_type"] = self.cap_type()
        core.save_config(self.cfg); self.refresh_batch(); self._rlc_ref_info()

    # ================================================================ advanced
    def term_send(self, query):
        s = self.v_term.get().strip()
        if not s:
            return

        def job():
            r = self.inst.query(s) if query else (self.inst.write(s) or "")
            self.ui(lambda: (self.term_txt.insert("end", f"> {s}\n" + (f"< {r}\n" if query else "")), self.term_txt.see("end")))
        self.run_job(job)

    def save_cmds(self):
        try:
            d = json.loads(self.cmd_txt.get("1.0", "end"))
        except json.JSONDecodeError as e:
            messagebox.showerror("Commands", f"The list is not valid JSON – correct line {e.lineno} or press Reset defaults."); return
        self.cfg["commands"] = d; core.save_config(self.cfg)
        if self.inst:
            self.inst.cmds = dict(core.DEFAULT_COMMANDS, **d); self.inst.state.clear()
        self.status("Commands saved", C["ok"])

    def reset_cmds(self):
        self.cmd_txt.delete("1.0", "end"); self.cmd_txt.insert("1.0", json.dumps(core.DEFAULT_COMMANDS, indent=2))

    # ================================================================ session / report
    def session(self):
        return {"version": 5, "app_version": core.APP_VERSION, "idn": self.inst.idn if self.inst else None, "eval": dict(self.ev), "bins": self.cfg["bins"],
                "cal_date": self.cfg.get("cal_date", ""),
                "batches": self.batches, "traces": [{k: v for k, v in t.items() if k not in ("markers", "epoch")} for t in self.traces],
                "sweep_ref": self.sweep_ref, "rlc": self.rlc_log,
                "saved": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    def save_session(self):
        p = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Session", "*.json")],
                                         initialfile=f"hm8118_{datetime.datetime.now():%Y%m%d_%H%M}.json")
        if p:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self.session(), f, indent=1, ensure_ascii=False, default=str)
            self.status(f"Saved {os.path.basename(p)}", C["ok"])

    def load_session(self):
        p = filedialog.askopenfilename(filetypes=[("Session", "*.json")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8") as f:
                s = json.load(f)
            if not isinstance(s, dict) or "batches" not in s:
                raise ValueError("no batches")
        except (OSError, ValueError) as e:
            self.log(f"load session: {e!r}")
            self.status("This file is not an HM8118 session – choose a .json saved by this program", C["reject"]); return
        self.apply_session(s)
        self.status(f"Loaded {os.path.basename(p)}", C["ok"])

    def apply_session(self, s):
        self.batches = s.get("batches") or [self._new_batch("Batch 1")]
        seen = set()  # older sessions could contain two batches with the same name
        for k, b in enumerate(self.batches):
            if b["name"] in seen:
                b["name"] = f"{b['name']} ({k + 1})"
            seen.add(b["name"])
        self.batch = self.batches[0]
        self.traces = s.get("traces", [])
        self._sweep_epoch += 1
        for t in self.traces:
            t["epoch"] = self._sweep_epoch  # sessions < v4 stored no Cp/G/B in points -> fine, missing keys are skipped
            for pt in t.get("points", []):
                pt.setdefault("Cp", float("nan"))
        self.rlc_log = s.get("rlc", [])
        self.rlc_tree.delete(*self.rlc_tree.get_children())
        for r in self.rlc_log:
            self.rlc_tree.insert("", "end", values=self._rlc_row(r))
        self._rlc_log_refresh()
        self.batch_to_ui()
        self.sweep_ref = s.get("sweep_ref") or {}
        if self.traces:
            self.v_skind.set(self.traces[-1]["kind"]); self._sweep_opts()
        self.redraw_sweep()

    # --- autosave: after every stored result; offered for restore at the next start
    def _has_data(self, s):
        return any(b.get("items") for b in s.get("batches", [])) or s.get("traces") or s.get("rlc")

    def autosave_soon(self):
        if self.cfg.get("autosave", True):
            self.schedule_redraw("autosave", self.autosave, 1000)

    def autosave(self):
        if not self.cfg.get("autosave", True):
            return
        s = self.session()
        if not self._has_data(s) and not os.path.exists(core.AUTOSAVE_PATH):
            return
        try:
            os.makedirs(os.path.dirname(core.AUTOSAVE_PATH), exist_ok=True)
            tmp = core.AUTOSAVE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(s, f, indent=1, ensure_ascii=False, default=str)
            os.replace(tmp, core.AUTOSAVE_PATH)
        except OSError as e:
            self.log(f"autosave: {e}")

    def _offer_restore(self):
        try:
            with open(core.AUTOSAVE_PATH, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            return
        if not self._has_data(s):
            return
        nb = sum(len(b.get("items", [])) for b in s.get("batches", []))
        if messagebox.askyesno("Restore", f"Restore the autosaved session from {s.get('saved', '?')}?\n\n"
                               f"{nb} batch parts, {len(s.get('traces', []))} sweeps, {len(s.get('rlc', []))} meter readings.\n"
                               "No = start empty (the old autosave is kept as .bak)."):
            self.apply_session(s)
            self.status("Autosaved session restored", C["ok"])
        else:
            try:
                os.replace(core.AUTOSAVE_PATH, core.AUTOSAVE_PATH + ".bak")
            except OSError:
                pass

    def repair_v08(self):
        its = [i for b in self.batches for i in b["items"] if core.needs_par_fix(i)]
        if not its:
            self.status("Nothing to repair (no part with inverted D > 1 from an older version)", C["dim"]); return
        if not messagebox.askyesno("Repair v0.8 data",
                                   f"{len(its)} part(s) have D > 1 and no readout mark: v0.8 read them in C-R while the bridge "
                                   "was in PAR, so C = Cp, ESR = Rp and D = 1/D.\n\nConvert them to series values "
                                   "(Cs, ESR, D)? The raw values are kept in the session."):
            return
        for i in its:
            core.repair_parallel_item(i)
        self.refresh_batch(); self.autosave_soon()
        self.status(f"{len(its)} part(s) converted to series values", C["ok"])

    # --- safety: charged capacitors can damage the bridge input
    def discharge_ok(self):
        if self._after_reform:
            if not messagebox.askyesno("Reformed capacitor", reform.DISCHARGE_TEXT + "\n\nIs it discharged and checked with a voltmeter?"):
                self.status("Not measured – discharge the reformed capacitor first", C["warn"]); return False
            self._after_reform = False
            self._discharge_warned = True
        if self._discharge_warned:
            return True
        self._discharge_warned = True
        nom = self.cap_nominal()
        ex = (f"\nFor {fmt_uF(nom)} that is max {math.sqrt(2 / nom):.0f} V." if nom else
              "\nExamples: 100 µF → 141 V, 1000 µF → 45 V, 10000 µF → 14 V.")
        messagebox.showwarning("Discharge capacitors",
                               "Discharge every capacitor before connecting it to the bridge "
                               "(resistor, e.g. 100 Ω – 1 kΩ, then check with a voltmeter).\n\n"
                               "HM8118 input protection (data sheet): max 1 J stored energy, V < √(2/C)." + ex)
        return True

    def make_report(self):
        self.read_batch_params()
        p = os.path.join(core.desktop_dir(), f"hm8118_report_{datetime.datetime.now():%Y%m%d_%H%M%S}.html")
        self.status("Generating report…", C["accent"]); self.update_idletasks()
        with open(p, "w", encoding="utf-8") as f:
            f.write(core.build_report(json.loads(json.dumps(self.session(), default=str)), self.ref))
        self.status(f"Report saved on Desktop: {os.path.basename(p)}", C["ok"])
        webbrowser.open("file://" + os.path.abspath(p))

    def on_close(self):
        if self._reform and self._reform.running:
            self._reform.close()
            if self._reform.running:  # user cancelled or the supply does not answer
                return
        self.save_window()
        self.autosave()
        self._cont = False
        self.stop_flag.set(); self.v_autonext.set(False); self._auto_on = False
        try:
            if self.inst:
                self.inst.close()
        finally:
            self.destroy()


if __name__ == "__main__":
    App().mainloop()
