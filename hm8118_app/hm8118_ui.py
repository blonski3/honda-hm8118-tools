"""HM8118 GUI, part 2 (v0.12): Setup sections, batch tools, export, ESR reference window, reforming window.
Mixed into App (hm8118_app.py)."""
import datetime, math, os, re, threading, time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import hm8118_analysis as ana
import hm8118_core as core
import fonts
import reform_dp832 as reform
from hm8118_core import fmt_freq, fmt_ohm, fmt_uF
from hm8118_theme import C, FONT_B, Tooltip, px

NO_V = "—"
BIN_COLORS = ("ok", "accent", "warn", "reject")  # palette names

SHORTCUTS = (("F5", "Measure (meter: also Pause; batch: next part)"), ("Space", "Next part (batch)"),
             ("L", "Log reading (meter)"), ("Delete", "Delete the selected parts (batch table)"),
             ("Esc", "Stop the running operation"), ("Ctrl+S", "Save session"), ("Ctrl+R", "HTML report"),
             ("Ctrl+N", "New batch"), ("F1", "This list"))

# Setup -> "Timing & contact check": config key, label with unit, min, max, description, how the default was tested
PARAMS = (
    ("contact_tol_c_pct", "Contact ΔC [%]", 0.01, 100, "Two readings must agree, otherwise \"contact?\"", "tested"),
    ("contact_tol_esr_pct", "Contact ΔESR [%]", 0.1, 500, "Same check for ESR …", "tested"),
    ("contact_tol_esr_abs", "… and more than [Ω]", 0, 10, "Smaller ESR differences are ignored", "tested"),
    ("bias_settle_s", "DC bias settle [s]", 0, 60, "The part is charged through the bias source", "tested"),
    ("cal_wait_s", "Calibration step [s]", 1, 60, "Duration of OPEN / SHORT", "tested"),
    ("open_ohm", "OPEN above [Ω]", 1e3, 1e12, "Detection of empty clips", "sim-tested"),
    ("short_ohm", "SHORT below [Ω]", 0, 1, "Detection of shorted clips", "sim-tested"),
    ("settle_s", "Settle, async mode [s]", 0, 10, "Wait after a change when synchronous read is off", "sim-tested"),
)
SORT_KEYS = {"id": None, "status": lambda i: ("OK", "WARN", "REJECT").index(i["status"]), "C": lambda i: i["C"], "dev": lambda i: i["dev"],
             "D": lambda i: i["D"], "ref": lambda i: i.get("ref_ratio"), "ESR": lambda i: i["ESR"], "cat": lambda i: i.get("esr_cat"),
             "med": lambda i: i.get("esr_med"), "Z": lambda i: i.get("Z_esr"), "score": lambda i: i["score"]}


def num(s):
    return float(str(s).strip().replace(",", "."))


class UiExt:
    # ================================================================ operations: progress, Stop, shortcuts
    def op_begin(self, name, busy_bar=True):
        """Long operation started: name for messages, progress bar, Stop button enabled."""
        self.op_name = name
        self.btn_stop.configure(state="normal")
        if busy_bar:
            self.prog.configure(mode="indeterminate"); self.prog.start(15)

    def op_end(self):
        self.op_name = None
        self.btn_stop.configure(state="disabled")
        self.prog.stop(); self.prog.configure(mode="determinate", value=0)

    def stop_all(self):
        """Esc / Stop button."""
        r = getattr(self, "_reform", None)
        if r and r.running:
            r.stop(); return
        if self._cont:
            self.stop_cont(); return
        if self._auto_on:
            self.v_autonext.set(False); self.toggle_autonext(); self.status("Auto-measure stopping…", C["accent"]); return
        if self._cal and self._cal["running"]:
            self._cal["auto"].set(False)
            self.status("Calibration stops after this step (the bridge cannot be interrupted)", C["warn"]); return
        if self.busy:
            self.stop_flag.set()
            self.status(f"Stopping {self.op_name or 'the measurement'}…", C["accent"])
        else:
            self.status("Nothing is running", C["dim"])

    def bind_shortcuts(self):
        self.bind("<Escape>", lambda e: self.stop_all())
        self.bind("<F1>", lambda e: self.show_shortcuts())
        for k, fn in (("s", self.save_session), ("r", self.make_report), ("n", self._ctrl_n)):
            for x in (k, k.upper()):
                self.bind(f"<Control-{x}>", lambda e, fn=fn: fn())

    def _ctrl_n(self):
        self.nb.select(1); self.new_batch()

    def show_shortcuts(self):
        w = tk.Toplevel(self); w.configure(bg=C["panel"]); w.title("Shortcuts")
        f = ttk.Frame(w, style="Panel.TFrame", padding=16); f.pack(fill="both", expand=True)
        for r, (k, t) in enumerate(SHORTCUTS):
            ttk.Label(f, text=k, style="Panel.TLabel", font=FONT_B, foreground=C["accent"], width=9).grid(row=r, column=0, sticky="w", pady=2)
            ttk.Label(f, text=t, style="Panel.TLabel").grid(row=r, column=1, sticky="w")
        w.bind("<Escape>", lambda e: w.destroy())
        self._center(w, 520, 330)
        return w

    def beep(self, status):
        """OK: one short tone, WARN: two, REJECT: three low ones (Windows; elsewhere the system bell)."""
        if not self.cfg.get("sound"):
            return
        seq = {"OK": [(1200, 120)], "WARN": [(800, 150)] * 2, "REJECT": [(400, 250)] * 3}.get(status, [])

        def play():
            try:
                import winsound
                for f, d in seq:
                    winsound.Beep(f, d)
            except Exception:  # noqa - not Windows / no sound device
                self.ui(self.bell)
        threading.Thread(target=play, daemon=True).start()

    # ================================================================ window size / position
    def restore_window(self):
        w = self.cfg.get("window") or {}
        try:
            g = w.get("geometry", "")
            size, x, y = g.replace("+-", "+").split("+") if g.count("+") == 2 else ("", 0, 0)
            ww, hh = (int(v) for v in size.split("x"))
            if 600 <= ww <= self.winfo_screenwidth() + 40 and 400 <= hh <= self.winfo_screenheight() + 40 \
                    and "-" not in g and int(x) < self.winfo_screenwidth() - 100 and int(y) < self.winfo_screenheight() - 100:
                self.geometry(g)
            if w.get("zoomed"):
                self.state("zoomed")
        except Exception:  # noqa - missing or invalid: default size
            pass
        if w.get("sash"):
            self.after(600, self._restore_sash)

    def _restore_sash(self):
        try:
            if 80 < self.cfg["window"]["sash"] < self.pw.winfo_height() - 60:
                self.pw.sashpos(0, self.cfg["window"]["sash"])
        except Exception:  # noqa
            pass

    def save_window(self):
        try:
            z = self.state() == "zoomed"
            w = dict(self.cfg.get("window") or {}, zoomed=z)
            if not z and "x" in str(self.geometry()):
                w["geometry"] = self.geometry()
            if self.pw.winfo_height() > 200:
                w["sash"] = int(self.pw.sashpos(0))
            self.cfg["window"] = w; core.save_config(self.cfg)
        except Exception:  # noqa
            pass

    # ================================================================ Setup sections
    def section(self, parent, title, opened=False):
        """Collapsible section. Returns the body frame."""
        box = ttk.Frame(parent, style="Panel.TFrame"); box.pack(fill="x", pady=(4, 0))
        body = ttk.Frame(box, style="Panel.TFrame", padding=(10, 4, 4, 8))
        btn = ttk.Button(box, style="Sect.TButton")
        btn.pack(fill="x")

        def show(on):
            btn.configure(text=("▾  " if on else "▸  ") + title)
            body.pack(fill="x") if on else body.pack_forget()
            st["on"] = on
        st = {"on": opened}
        btn.configure(command=lambda: show(not st["on"]))
        show(opened)
        return body

    def hint(self, parent, text, plain=False):
        """Description of the field above: tooltip on the whole row + its default value next to the field.
        plain=True: normal text."""
        rows = parent.winfo_children()
        if plain or not rows or rows[-1].winfo_class() not in ("TFrame", "Frame"):
            ttk.Label(parent, text=text, style="Hint.TLabel", justify="left", wraplength=px(350)).pack(anchor="w", pady=(0, px(6)))
            return
        m = re.search(r"Default:? ([^;.]*(?:\.\d+)?)", text)
        ttk.Label(rows[-1], text="ⓘ " + (f"default {m.group(1).split(' (')[0].split(':')[0]}" if m else ""), style="Hint.TLabel").pack(side="right", padx=(px(6), 0))
        Tooltip(rows[-1], text)

    def build_scrolled_drawer(self, d):
        """Setup is longer than the window: canvas + scrollbar. Returns the inner frame."""
        cv = tk.Canvas(d, bg=C["panel"], highlightthickness=0)
        sb = ttk.Scrollbar(d, orient="vertical", command=cv.yview); cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(cv, style="Panel.TFrame")
        win = cv.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))

        def wheel(e):
            if self._drawer_on and str(e.widget).startswith(str(cv)) and inner.winfo_height() > cv.winfo_height():
                cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        self.bind_all("<MouseWheel>", wheel, add="+")
        return inner

    def build_setup_v12(self, d):
        # ---- appearance
        s = self.section(d, "Appearance")
        self.v_theme = tk.StringVar(value=str(self.cfg.get("theme", "dark")).capitalize())
        self._row(s, "Theme", lambda f: ttk.Combobox(f, textvariable=self.v_theme, values=["Dark", "Light", "System"], state="readonly", width=9), lw=14)
        self.hint(s, "System = as set in Windows. Default Dark")
        self.v_zoom = tk.StringVar(value=f"{float(self.cfg.get('ui_zoom', 1.0)) * 100:.0f} %")
        self._row(s, "Size", lambda f: ttk.Combobox(f, textvariable=self.v_zoom, values=["90 %", "100 %", "110 %", "125 %", "150 %"], state="readonly", width=9), lw=14)
        self.hint(s, "Size of text and controls, in addition to the Windows display scaling. Default 100 %")
        ttk.Button(s, text="Save (used at the next start)", command=self.save_look).pack(fill="x", pady=2)
        self.hint(s, "Font of the program and the plots", plain=True)
        fonts.picker(s, self.cfg.get("ui_font", ""), self.save_font, {
            "default": "Default (Segoe UI)", "save": "Use this font", "reset": "Back to default",
            "note": "This font has digits of different widths, so the large readings stay in the default font."},
            "Hint.TLabel", px(360)).pack(anchor="w", fill="x")
        # ---- timing and contact
        s = self.section(d, "Timing & contact check")
        self.v_par = {}
        for key, lab, lo, hi, desc, conf in PARAMS:
            v = self.v_par[key] = tk.StringVar(value=f"{self.cfg.get(key, core.DEFAULT_CONFIG[key]):g}")
            e = self._row(s, lab, lambda f, v=v: ttk.Entry(f, textvariable=v, width=9), lw=21)
            e.bind("<Return>", lambda ev: self.apply_params()); e.bind("<FocusOut>", lambda ev: self.apply_params())
            self.hint(s, f"{desc}. Default {core.DEFAULT_CONFIG[key]:g}" + (" (sim-tested)" if conf == "sim-tested" else ""))
        ttk.Button(s, text="Reset to tested defaults", command=self.reset_params).pack(fill="x", pady=2)

        # ---- instrument
        s = self.section(d, "HM8118 instrument")
        self.v_ins = {}
        ins = self.cfg.setdefault("instrument", {})
        for key, lab, kind, opt, dft, desc in core.INSTRUMENT_SETTINGS:
            v = self.v_ins[key] = tk.StringVar()
            if kind == "choice":
                self._row(s, lab, lambda f, v=v, opt=opt: ttk.Combobox(f, textvariable=v, values=list(opt), state="readonly", width=18), lw=18)
                shown = next(k for k, x in opt.items() if x == dft)
            else:
                self._row(s, lab, lambda f, v=v: ttk.Entry(f, textvariable=v, width=8), lw=18)
                shown = str(dft)
            self.hint(s, f"{desc} Default: {shown}" + (f" ({opt[0]}–{opt[1]})" if kind == "int" else ""))
        self._ins_to_ui(ins)
        self.lbl_instime = ttk.Label(s, text="", style="Panel.TLabel"); self.lbl_instime.pack(anchor="w")
        bf = ttk.Frame(s, style="Panel.TFrame"); bf.pack(fill="x", pady=2)
        for t, fn in (("Apply", self.apply_ins), ("Read from bridge", self.read_ins), ("Reset", self.reset_ins)):
            ttk.Button(bf, text=t, command=fn).pack(side="left", expand=True, fill="x", padx=1)
        mf = ttk.Frame(s, style="Panel.TFrame"); mf.pack(fill="x", pady=2)
        self.v_slot = tk.StringVar(value="1")
        ttk.Label(mf, text="Memory", style="Panel.TLabel").pack(side="left")
        ttk.Combobox(mf, textvariable=self.v_slot, values=[str(i) for i in range(10)], state="readonly", width=3).pack(side="left", padx=4)
        ttk.Button(mf, text="Save to slot", command=lambda: self.ins_memory("save")).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(mf, text="Recall slot", command=lambda: self.ins_memory("recall")).pack(side="left", expand=True, fill="x", padx=1)
        self.hint(s, "Bridge memory: 0 = settings at power-on, 9 recalls factory settings.")
        self.hint(s, "Fixed by the app:\n" + "\n".join(f"• {a} – {b}" for a, b in core.INSTRUMENT_LOCKED), plain=True)
        self.hint(s, "Front panel only (no remote command found in the manual): " + ", ".join(core.INSTRUMENT_PANEL_ONLY) + ".", plain=True)
        self._ins_time()

        # ---- ESR reference, bins
        s = self.section(d, "ESR ref (typical used) & bins")
        self.hint(s, "Medians of your own used parts @10 kHz. Without points near the C / V in use, the new-part limit is used.", plain=True)
        ttk.Button(s, text="Reference points and curve…", command=self.open_esr_ref).pack(fill="x", pady=2)
        self.v_bins = []
        hd = ttk.Frame(s, style="Panel.TFrame"); hd.pack(fill="x")
        ttk.Label(hd, text="Bin", style="Panel.TLabel", width=8).pack(side="left")
        ttk.Label(hd, text="|ΔC| ≤ %", style="Panel.TLabel", width=11).pack(side="left")
        ttk.Label(hd, text="ESR/ref ≤", style="Panel.TLabel").pack(side="left")
        for b in self.cfg["bins"]:
            f = ttk.Frame(s, style="Panel.TFrame"); f.pack(fill="x", pady=1)
            ttk.Label(f, text=b["name"], style="Panel.TLabel", width=8).pack(side="left")
            vs = (tk.StringVar(value=f"{b['dc']:g}"), tk.StringVar(value=f"{b['esr']:g}"))
            for v in vs:
                e = ttk.Entry(f, textvariable=v, width=8); e.pack(side="left", padx=(0, 14))
                e.bind("<Return>", lambda ev: self.apply_bins()); e.bind("<FocusOut>", lambda ev: self.apply_bins())
            self.v_bins.append(vs)
        self.hint(s, "First bin with both limits met; the rest goes to the next bin. Bins never change OK / WARN / REJECT.", plain=True)
        ttk.Button(s, text="Reset to defaults", command=self.reset_bins).pack(fill="x", pady=2)

        # ---- DP832A
        s = self.section(d, "Rigol DP832A (reforming)")
        rc = self.rcfg = reform.load_cfg()
        self.v_rf = {"resource": tk.StringVar(value=rc["resource"]), "channel": tk.StringVar(value=rc["channel"])}
        self._row(s, "VISA resource", lambda f: ttk.Entry(f, textvariable=self.v_rf["resource"], width=22), lw=14)
        self.hint(s, "Empty = first DP800 found on USB.")
        self._row(s, "Channel", lambda f: ttk.Combobox(f, textvariable=self.v_rf["channel"], values=list(reform.V_MAX), state="readonly", width=6), lw=14)
        self.hint(s, "CH1 / CH2 max 30 V, CH3 max 5 V.")
        for k, lab, dft, lo, hi, desc in reform.FIELDS:
            v = self.v_rf[k] = tk.StringVar(value=f"{rc[k]:g}")
            self._row(s, lab, lambda f, v=v: ttk.Entry(f, textvariable=v, width=8), lw=21)
            self.hint(s, f"{desc}. Default {dft:g} (sim-tested)")
        self.v_rfsim = tk.BooleanVar(value=rc["simulator"])
        ttk.Checkbutton(s, text="Simulator (no power supply)", variable=self.v_rfsim).pack(anchor="w")
        bf = ttk.Frame(s, style="Panel.TFrame"); bf.pack(fill="x", pady=2)
        ttk.Button(bf, text="Save", command=self.save_rf).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf, text="Test connection", command=self.test_rf).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(bf, text="Reset to defaults", command=self.reset_rf).pack(side="left", expand=True, fill="x", padx=1)

    def save_look(self):
        self.cfg["theme"] = self.v_theme.get().lower()
        self.cfg["ui_zoom"] = int(self.v_zoom.get().split()[0]) / 100
        self.cfg["window"] = dict(self.cfg.get("window") or {}, sash=None)
        core.save_config(self.cfg)
        self.status("Appearance saved – close and start the program again to use it", C["ok"])

    def save_font(self, family):
        self.cfg["ui_font"] = family; core.save_config(self.cfg)
        import matplotlib
        matplotlib.rcParams["font.family"] = fonts.mpl()
        self.refresh_batch()
        self.status("Font saved", C["ok"])

    def _read_fields(self, rows):
        """rows: (label, text, lo, hi). Returns numbers; shows a message and returns None on the first invalid one."""
        out = []
        for lab, t, lo, hi in rows:
            try:
                v = num(t)
                if not lo <= v <= hi:
                    raise ValueError
            except ValueError:
                self.status(f"{lab}: enter a number from {lo:g} to {hi:g}", C["reject"]); return None
            out.append(v)
        return out

    def apply_params(self):
        vals = self._read_fields([(lab, self.v_par[k].get(), lo, hi) for k, lab, lo, hi, _, _ in PARAMS])
        if vals is None:
            return
        self.cfg.update({p[0]: v for p, v in zip(PARAMS, vals)}); core.save_config(self.cfg)

    def reset_params(self):
        for k, *_ in PARAMS:
            self.v_par[k].set(f"{core.DEFAULT_CONFIG[k]:g}")
        self.apply_params(); self.status("Timing & contact check: tested defaults restored", C["ok"])

    def reset_meas(self):
        d = core.DEFAULT_CONFIG
        self.v_level.set(str(d["level_v"])); self.v_rate.set("Medium"); self.v_avg.set("1"); self.v_mmode.set("Z-θ")
        self.v_sync.set(True)
        self.v_fc.set(fmt_freq(d["f_c"])); self.v_fesr.set(fmt_freq(d["f_esr"]))
        self.apply_meas(); self.status("Measurement: tested defaults restored", C["ok"])

    def reset_eval(self):
        for k, v in self.v_ev.items():
            v.set(f"{core.DEFAULT_CONFIG['eval'][k]:g}")
        self.apply_eval(); self.status("Evaluation: tested defaults restored", C["ok"])

    # --- instrument section
    def _ins_to_ui(self, ins):
        for key, _, kind, opt, dft, _ in core.INSTRUMENT_SETTINGS:
            v = ins.get(key, dft)
            self.v_ins[key].set(next((k for k, x in opt.items() if x == v), next(iter(opt))) if kind == "choice" else str(v))

    def _ins_time(self):
        t = core.instrument_time(self.cfg)
        self.lbl_instime.configure(text=f"Estimated time per reading: about {t:.2g} s" if t < 10 else f"Estimated time per reading: about {t:.0f} s",
                                   foreground=C["warn"] if t > 5 else C["fg"])

    def apply_ins(self):
        ints = [(lab, self.v_ins[k].get(), *opt) for k, lab, kind, opt, _, _ in core.INSTRUMENT_SETTINGS if kind == "int"]
        vals = self._read_fields(ints)
        if vals is None:
            return
        vals = iter(vals)
        self.cfg["instrument"] = {k: opt[self.v_ins[k].get()] if kind == "choice" else int(next(vals))
                                  for k, _, kind, opt, _, _ in core.INSTRUMENT_SETTINGS}
        core.save_config(self.cfg); self._ins_time()
        if not self.inst:
            self.status("Saved – will be sent to the bridge at the next connection", C["ok"]); return
        self.inst.cfg.update(self.cfg)
        self.run_job(lambda: (self.inst.apply_instrument(force=True), self.ui(self.status, "Settings sent to the bridge", C["ok"])),
                     name="Applying settings")

    def read_ins(self):
        def job():
            r = self.inst.read_instrument()
            self.ui(self._ins_to_ui, r)
            self.ui(self.status, "Values read from the bridge – press Apply to keep them", C["ok"])
        self.run_job(job, name="Reading settings")

    def reset_ins(self):
        self._ins_to_ui({}); self.apply_ins()

    def ins_memory(self, action):
        n = int(self.v_slot.get())
        if action == "save" and not messagebox.askyesno(
                "Bridge memory", f"Overwrite memory slot {n} of the bridge with its present settings?"
                + ("\n\nSlot 0 is loaded at every power-on." if n == 0 else "")):
            return
        fc = self._fc()

        def job():
            self.inst.memory(action, n)
            if action == "recall":
                self.inst.park(fc)
            self.ui(self.status, f"Bridge settings saved to slot {n}" if action == "save" else
                    f"Slot {n} recalled (DC bias off, display C-R) – 'Apply to instrument' restores the app settings", C["ok"])
        self.run_job(job, name="Bridge memory")

    # --- bins, DP832A
    def apply_bins(self):
        vals = self._read_fields([(f"{b['name']} {t}", v.get(), 0.01, 1e4) for b, vs in zip(self.cfg["bins"], self.v_bins)
                                  for t, v in zip(("|ΔC|", "ESR/ref"), vs)])
        if vals is None:
            return
        for k, b in enumerate(self.cfg["bins"]):
            b["dc"], b["esr"] = vals[2 * k], vals[2 * k + 1]
        core.save_config(self.cfg); self.refresh_batch()

    def reset_bins(self):
        for b, vs in zip(core.DEFAULT_CONFIG["bins"], self.v_bins):
            vs[0].set(f"{b['dc']:g}"); vs[1].set(f"{b['esr']:g}")
        self.apply_bins()

    def save_rf(self):
        vals = self._read_fields([(lab, self.v_rf[k].get(), lo, hi) for k, lab, _, lo, hi, _ in reform.FIELDS])
        if vals is None:
            return False
        self.rcfg.update({f[0]: v for f, v in zip(reform.FIELDS, vals)}, resource=self.v_rf["resource"].get().strip(),
                         channel=self.v_rf["channel"].get(), simulator=bool(self.v_rfsim.get()))
        reform.save_cfg(self.rcfg); self.status("DP832A settings saved", C["ok"]); return True

    def reset_rf(self):
        for k, _, d, *_ in reform.FIELDS:
            self.v_rf[k].set(f"{d:g}")
        self.v_rf["channel"].set("CH1"); self.save_rf()

    def test_rf(self):
        if not self.save_rf():
            return
        rc = dict(self.rcfg)
        self.status("Looking for the DP832A…", C["accent"])

        def w():
            try:
                p = reform.SimDP832() if rc["simulator"] else reform.DP832(rc["resource"])
                p.close(); msg, col = f"DP832A found: {p.idn}", C["ok"]
            except Exception as e:  # noqa
                msg, col = str(e) if isinstance(e, reform.ReformError) else "DP832A test failed – check USB and power", C["reject"]
                self.ui(self.log, f"DP832A: {e!r}")
            self.ui(self.status, msg, col)
        threading.Thread(target=w, daemon=True).start()

    # ================================================================ batch tools
    def build_batch_bar(self, right):
        """Big result of the last part (readable from a distance) + tools above the plots."""
        big = ttk.Frame(right, style="HMBig.TFrame", padding=(px(18), px(8))); big.pack(fill="x", pady=(0, px(8)))
        self.lbl_last_bin = ttk.Label(big, text="", style="BigRes.TLabel"); self.lbl_last_bin.pack(side="right")
        self.lbl_last_status = ttk.Label(big, text="—", style="BigStat.TLabel"); self.lbl_last_status.pack(side="left")
        self.lbl_last = ttk.Label(big, text="", style="BigRes.TLabel"); self.lbl_last.pack(side="left", padx=(24, 0))
        bar = ttk.Frame(right, style="HMCard.TFrame", padding=(px(8), px(5))); bar.pack(fill="x", pady=(0, px(8)))
        self.v_hist = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Histogram", variable=self.v_hist, command=self.refresh_batch).pack(side="left", padx=4)
        self.v_band = tk.BooleanVar(value=self.ev.get("show_band", True))
        ttk.Checkbutton(bar, text="Tolerance band", variable=self.v_band, command=self.apply_eval).pack(side="left", padx=4)
        self.v_onlybad = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Only WARN / REJECT", variable=self.v_onlybad, command=self.refresh_batch).pack(side="left", padx=4)
        self.v_sound = tk.BooleanVar(value=bool(self.cfg.get("sound")))
        ttk.Checkbutton(bar, text="Sound", variable=self.v_sound, command=self._sound_changed).pack(side="left", padx=4)
        for t, fn in (("Reform capacitor…", self.open_reform), ("Compare batches…", self.open_compare),
                      ("Median → ESR ref", self.add_median_ref), ("Export…", self.export_dialog)):
            ttk.Button(bar, text=t, command=fn).pack(side="right", padx=2)

    def _sound_changed(self):
        self.cfg["sound"] = bool(self.v_sound.get()); core.save_config(self.cfg); self.beep("OK")

    def build_profiles(self, left):
        self.v_prof = tk.StringVar(value="")
        self.cb_prof = self._row(left, "Profile", lambda f: ttk.Combobox(f, textvariable=self.v_prof, values=sorted(self.cfg["profiles"]), width=14), lw=12)
        self.cb_prof.bind("<<ComboboxSelected>>", lambda e: self.apply_profile())
        f = ttk.Frame(left, style="Panel.TFrame"); f.pack(fill="x", pady=(0, 2))
        ttk.Button(f, text="Save profile", command=self.save_profile).pack(side="left", expand=True, fill="x", padx=1)
        ttk.Button(f, text="Delete profile", command=self.delete_profile).pack(side="left", expand=True, fill="x", padx=1)

    def save_profile(self):
        nom, vr = self.cap_nominal(), self.cap_vr()
        if not nom:
            self.status("Enter Nominal [µF] first, then save the profile", C["warn"]); return
        n = self.v_prof.get().strip() or f"{nom * 1e6:g}/{vr or 0:g} {'LE' if self.cap_type() == 'low_esr' else 'GP'}"
        self.cfg["profiles"][n] = {"nominal_uF": round(nom * 1e6, 6), "v_rated": vr, "type": self.cap_type(), "tol_pct": self.ev["tol_pct"]}
        core.save_config(self.cfg); self.v_prof.set(n); self.cb_prof.configure(values=sorted(self.cfg["profiles"]))
        self.status(f"Profile '{n}' saved", C["ok"])

    def apply_profile(self):
        p = self.cfg["profiles"].get(self.v_prof.get())
        if not p:
            return
        self.v_ctype.set(next(k for k, v in self.CAP_TYPES.items() if v == p.get("type", "general")))
        self.v_nom.set(f"{p['nominal_uF']:g}"); self.v_vr.set(f"{p['v_rated']:g}" if p.get("v_rated") else NO_V)
        self.v_ev["tol_pct"].set(f"{p.get('tol_pct', 20):g}")
        self.apply_eval(); self.read_batch_params()

    def delete_profile(self):
        n = self.v_prof.get()
        if n in self.cfg["profiles"] and messagebox.askyesno("Delete profile", f"Delete the profile '{n}'?"):
            del self.cfg["profiles"][n]; core.save_config(self.cfg)
            self.v_prof.set(""); self.cb_prof.configure(values=sorted(self.cfg["profiles"]))

    def sort_by(self, col):
        """Header click: ascending → descending → measurement order. View only."""
        c, d = self._sort
        self._sort = (col, False) if c != col else ((col, True) if not d else (None, False))
        if col == "id" or col not in SORT_KEYS and col not in ("bin", "reasons", "note"):
            self._sort = (None, False)  # ID = measurement order
        for c_, h in zip(self._bcols, self._bheads):
            self.tree.heading(c_, text=h + ({False: " ▲", True: " ▼"}[self._sort[1]] if c_ == self._sort[0] else ""))
        self.refresh_batch()

    def table_items(self, its):
        """Items in the order shown in the table (filter + sorting)."""
        if self.v_onlybad.get():
            its = [i for i in its if i["status"] != "OK"]
        col, desc = self._sort
        if not col:
            return its
        key = SORT_KEYS.get(col) or {"bin": lambda i: ana.bin_of(i, self.cfg["bins"]), "reasons": core.reasons_text,
                                     "note": lambda i: i.get("note", "")}[col]
        bad = lambda v: v is None or (isinstance(v, float) and not math.isfinite(v))
        good = sorted((i for i in its if not bad(key(i))), key=key, reverse=desc)
        return good + [i for i in its if bad(key(i))]

    def add_median_ref(self):
        b = self.batch
        s = core.evaluate(b["items"], b, self.ev, self.ref)
        why = ("the reference file esr_reference.json could not be read" if not self.ref else
               "at least 5 parts are needed" if s["n"] < 5 else
               "enter Nominal and Rated V first" if not (b.get("nominal") and b.get("v_rated")) else
               "ESR must be measured at 10 kHz" if b["f_esr"] != core.Reference.USED_F else
               "only for type General purpose" if self.cap_type() != "general" else None)
        if why:
            self.status(f"Median not added to ESR ref – {why}", C["warn"]); return
        day = next((i["date"] for i in b["items"] if i.get("date")), datetime.date.today().isoformat())
        label = f"{b['name']} {day}"
        self.ref.add_used_point(b["nominal"], b["v_rated"], s["median_esr"], s["n"], label)
        self.refresh_batch(); self._rlc_ref_info()
        self.status(f"ESR ref: {fmt_uF(b['nominal'])} / {b['v_rated']:g} V = {fmt_ohm(s['median_esr'])} (n = {s['n']}) saved as '{label}'", C["ok"])

    # --- export
    def export_dialog(self):
        tabs = [ana.batch_table(b, self.ev, self.ref, self.cfg) for b in self.batches if b["items"]]
        tabs += [ana.sweep_table(t, self.cfg) for t in self.traces if t["points"]]
        if not tabs:
            self.status("Nothing to export yet – measure a part or run a sweep first", C["warn"]); return
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")],
                                         initialfile=f"hm8118_{datetime.datetime.now():%Y%m%d_%H%M}.xlsx")
        if p:
            self._export(p, tabs)

    def _export(self, p, tabs):
        try:
            ana.export(p, tabs)
        except ImportError:
            self.status("Package 'openpyxl' is missing – run setup_venv.bat again, or export as CSV", C["reject"]); return
        except OSError as e:
            self.log(repr(e)); self.status(core.user_error(e) if isinstance(e, PermissionError) else "File could not be written – choose another folder", C["reject"]); return
        self.status(f"Exported {len(tabs)} table(s): {os.path.basename(p)}", C["ok"])

    # --- compare
    def open_compare(self):
        full = [b for b in self.batches if b["items"]]
        if len(full) < 2:
            self.status("Two batches with parts are needed – measure the same IDs again in a new batch", C["warn"]); return
        w = tk.Toplevel(self); w.configure(bg=C["panel"]); w.title("Compare batches (e.g. before / after reforming)")
        f = ttk.Frame(w, style="Panel.TFrame", padding=12); f.pack(fill="both", expand=True)
        names = [b["name"] for b in full]
        va, vb = tk.StringVar(value=names[-2]), tk.StringVar(value=names[-1])
        top = ttk.Frame(f, style="Panel.TFrame"); top.pack(fill="x")
        cols = ("ID", "C before", "C after", "ΔC %", "ESR before", "ESR after", "ΔESR %")
        tr = ttk.Treeview(f, columns=cols, show="headings", style="Batch.Treeview")
        info = ttk.Label(f, text="", style="Dim.TLabel")
        st = {"rows": []}

        def show(*_):
            a, b = (next(x for x in full if x["name"] == v.get()) for v in (va, vb))
            st["rows"] = ana.compare_batches(a, b)
            tr.delete(*tr.get_children())
            p1 = lambda v: f"{v:+.1f}" if math.isfinite(v) else "—"
            for r in st["rows"]:
                tr.insert("", "end", values=(r["id"], fmt_uF(r["C1"]), fmt_uF(r["C2"]), p1(r["dC"]), fmt_ohm(r["ESR1"]), fmt_ohm(r["ESR2"]), p1(r["dESR"])))
            info.configure(text=f"{len(st['rows'])} parts with the same ID" + ("" if st["rows"] else " – IDs must match in both batches"))

        def save():
            p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx"), ("CSV", "*.csv")], initialfile="hm8118_compare.xlsx")
            if p:
                self._export(p, [("Compare", [("Before", va.get()), ("After", vb.get())],
                                  ["ID", "C before [F]", "C after [F]", "dC [%]", "ESR before [ohm]", "ESR after [ohm]", "dESR [%]"],
                                  [[ana._num(x) for x in r.values()] for r in st["rows"]])])
        for t, v in (("Before", va), ("After", vb)):
            ttk.Label(top, text=t + " ", style="Panel.TLabel").pack(side="left")
            c = ttk.Combobox(top, textvariable=v, values=names, state="readonly", width=20); c.pack(side="left", padx=(0, 12))
            c.bind("<<ComboboxSelected>>", show)
        ttk.Button(top, text="Export…", command=save).pack(side="right")
        for c in cols:
            tr.heading(c, text=c); tr.column(c, width=px(100), anchor="e")
        info.pack(side="bottom", anchor="w"); tr.pack(fill="both", expand=True, pady=8)
        show(); self._center(w, 820, 520)
        self._cmp = {"win": w, "rows": st, "tree": tr}
        return w

    # ================================================================ ESR reference window
    def open_esr_ref(self):
        if not self.ref:
            self.status("esr_reference.json could not be read – restore the file from the package", C["reject"]); return
        w = tk.Toplevel(self); w.configure(bg=C["panel"]); w.title("ESR ref (typical used), 10 kHz")
        f = ttk.Frame(w, style="Panel.TFrame", padding=12); f.pack(fill="both", expand=True)
        left = ttk.Frame(f, style="Panel.TFrame"); left.pack(side="left", fill="y")
        cols = ("C [µF]", "V", "ESR [Ω]", "n", "Label")
        tr = ttk.Treeview(left, columns=cols, show="headings", style="Batch.Treeview", height=18)
        for c, wd in zip(cols, (70, 50, 80, 45, 170)):
            tr.heading(c, text=c); tr.column(c, width=px(wd), anchor="w" if c == "Label" else "e")
        tr.pack(fill="y", expand=True)
        fig = Figure(figsize=(6, 4.5), dpi=px(96)); can = FigureCanvasTkAgg(fig, master=f)
        vv = tk.StringVar(value=f"{self.cap_vr() or 25:g}")
        bf = ttk.Frame(left, style="Panel.TFrame"); bf.pack(fill="x", pady=6)

        def show(*_):
            tr.delete(*tr.get_children())
            for p in self.ref.used_points():
                tr.insert("", "end", values=(f"{p['C_uF']:g}", f"{p['V']:g}", f"{p['ESR']:.4g}", p.get("n", 1), p.get("label", "")))
            v = num(vv.get())
            fig.clear(); ax = fig.add_subplot(111)
            xs = [10 ** (k / 20) for k in range(0, 81)]
            r = [(x, *self.ref.esr_ref(x * 1e-6, v, 1e4)) for x in xs]
            u = [(x, y) for x, y, s in r if s == "used"]
            if u:
                ax.plot(*zip(*u), color=C["accent"], lw=2, label=f"typical used, {v:g} V")
            ax.plot(xs, [self.ref.esr_max(x * 1e-6, v, 1e4) for x in xs], "--", color=C["warn"], lw=1, label="new-part limit (model)")
            for p in self.ref.used_points():
                ax.plot(p["C_uF"], p["ESR"], "o", ms=5, color=C["ok"] if abs(p["V"] - v) < 0.1 else C["dim"])
            ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlabel("C [µF]"); ax.set_ylabel("ESR @ 10 kHz [Ω]")
            ax.legend(fontsize=8, facecolor=core.DARK["ax"], labelcolor=C["fg"], edgecolor=core.DARK["grid"])
            core._style(fig, core.DARK, 9); fig.tight_layout(); can.draw_idle()

        def delete():
            sel = tr.selection()
            if not sel:
                self.status("Select a reference point in the list first", C["warn"]); return
            k = list(tr.get_children()).index(sel[0]); p = self.ref.used_points()[k]
            if messagebox.askyesno("Delete reference point", f"Delete {p['C_uF']:g} µF / {p['V']:g} V ({p.get('label', '')})?"):
                self.ref.remove_used_point(k); show(); self.refresh_batch(); self._rlc_ref_info()
        ttk.Button(bf, text="Delete point", command=delete).pack(side="left")
        ttk.Label(bf, text="  Curve for V: ", style="Panel.TLabel").pack(side="left")
        cb = ttk.Combobox(bf, textvariable=vv, values=[f"{x:g}" for x in core.VR_STEPS], state="readonly", width=6); cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", show)
        can.get_tk_widget().pack(side="left", fill="both", expand=True, padx=(10, 0))
        show(); self._center(w, 1050, 560)
        self._eref = {"win": w, "tree": tr, "delete": delete}
        return w

    # ================================================================ reforming
    def open_reform(self):
        r = getattr(self, "_reform", None)
        if r and r.win:
            r.win.lift(); return r
        self._reform = ReformWindow(self, self.cap_nominal(), self.cap_vr())
        return self._reform


class ReformWindow:
    """Own worker thread for the power supply; results come back through app.ui()."""

    def __init__(self, app, nominal, vr):
        self.app, self.running, self.stop_ev, self.data, self.thread = app, False, threading.Event(), [], None
        w = self.win = tk.Toplevel(app); w.configure(bg=C["panel"]); w.title("Reform capacitor – Rigol DP832A")
        f = ttk.Frame(w, style="Panel.TFrame", padding=12); f.pack(fill="both", expand=True)
        left = ttk.Frame(f, style="Panel.TFrame", width=px(330)); left.pack(side="left", fill="y")
        self.v_c = tk.StringVar(value=f"{nominal * 1e6:g}" if nominal else "")
        self.v_r = tk.StringVar(value=f"{vr:g}" if vr else "")
        self.v_t = tk.StringVar(value=f"{vr:g}" if vr else "")
        for lab, v in (("Nominal [µF]", self.v_c), ("Rated V", self.v_r), ("Target V", self.v_t)):
            app._row(left, lab, lambda p, v=v: ttk.Entry(p, textvariable=v, width=9), lw=14)
        self.v_sim = tk.BooleanVar(value=app.rcfg["simulator"])
        ttk.Checkbutton(left, text="Simulator (no power supply)", variable=self.v_sim).pack(anchor="w", pady=4)
        rc = app.rcfg
        ttk.Label(left, style="Dim.TLabel", justify="left", wraplength=px(310),
                  text=f"{rc['channel']}: +{rc['dv']:g} V steps at max {rc['i_lim_ma']:g} mA; next step below {rc['i_step_ma']:g} mA; "
                       f"hold {rc['hold_min']:g} min. Change in Setup → Rigol DP832A.\n\n"
                       "This is a practical profile, not a standard procedure. The DP832A reads current too coarsely "
                       "for µA: the final current is an indication, not a leakage measurement.").pack(anchor="w", pady=6)
        self.b_start = ttk.Button(left, text="▶ Start", style="Accent.TButton", command=self.start); self.b_start.pack(fill="x", pady=2)
        self.b_stop = ttk.Button(left, text="■ Stop (output off)", command=self.stop, state="disabled"); self.b_stop.pack(fill="x", pady=2)
        self.lbl = ttk.Label(left, text="Ready", style="Mid.TLabel", wraplength=px(310), justify="left"); self.lbl.pack(anchor="w", pady=8)
        self.b_meas = ttk.Button(left, text="Measure this part now…", command=self.measure, state="disabled"); self.b_meas.pack(fill="x", pady=2)
        self.fig = Figure(figsize=(6, 4.5), dpi=px(96)); self.can = FigureCanvasTkAgg(self.fig, master=f)
        self.can.get_tk_widget().pack(side="left", fill="both", expand=True, padx=(10, 0))
        w.protocol("WM_DELETE_WINDOW", self.close); w.bind("<Escape>", lambda e: self.stop())
        self._plot(); app._center(w, 980, 540)

    def start(self):
        if self.running:
            return
        try:
            c = num(self.v_c.get()) if self.v_c.get().strip() else None
            rated = num(self.v_r.get()) if self.v_r.get().strip() else None
            target = num(self.v_t.get())
            p = dict(self.app.rcfg, simulator=bool(self.v_sim.get()))
            if c is not None and not (math.isfinite(c) and c > 0):
                raise ValueError
            if not rated:
                raise reform.ReformError("Enter the rated voltage of the capacitor")
            reform.check_params(p, target, rated)
        except reform.ReformError as e:
            self._msg(str(e), C["reject"]); return
        except ValueError:
            self._msg("Enter Nominal, Rated V and Target V as numbers", C["reject"]); return
        if not messagebox.askokcancel("Reform capacitor",
                                      f"Apply up to {target:g} V to the capacitor?\n\n"
                                      "• The capacitor is NOT connected to the HM8118\n"
                                      f"• + of the capacitor on + of {p['channel']}, – on –\n• Eye protection: a bad part can vent"):
            return
        if self.app._auto_on or self.app._cont:  # nothing may be measured without the discharge question
            self.app.stop_all()
        self.running, self.data, self.energised = True, [], False
        self.stop_ev.clear(); self.target = target
        self.b_start.configure(state="disabled"); self.b_stop.configure(state="normal"); self.b_meas.configure(state="disabled")
        self._msg("Connecting to the power supply…", C["accent"])
        path = os.path.join(core.desktop_dir(), reform.csv_name(c, target))
        self.thread = threading.Thread(target=self._work, args=(p, target, c, path), daemon=True)
        self.thread.start()

    def _work(self, p, target, c, path):
        psu, r = None, None
        ui = self.app.ui
        try:
            if p["simulator"]:
                t0 = time.monotonic()
                clock = lambda: (time.monotonic() - t0) * 60  # 1 s = 1 min
                psu = reform.SimDP832(c or 470, clock); dt = 0.05
            else:
                psu, clock, dt = reform.DP832(p["resource"]), time.monotonic, 0.5
            self.energised = self.app._after_reform = True  # from now on the part may be charged
            r = reform.run_profile(psu, p, target, c, lambda *a: ui(self._sample, *a), self.stop_ev, clock, csv_path=path, dt=dt)
        except Exception as e:  # noqa
            ui(self.app.log, f"reform: {e!r}")
            txt = str(e) if isinstance(e, reform.ReformError) else "Connection to the DP832A lost – check that its output is OFF"
            r = {"result": "error", "text": txt}
        finally:
            if psu:
                psu.close()
            self.running = False
            ui(self._done, r, path if self.data else None)

    def _sample(self, t, phase, vset, v, i):
        self.data.append((t / 60, v, i * 1e3))
        self._msg(f"{'Holding' if phase == 'hold' else 'Rising'}: {v:.2f} V of {self.target:g} V\n{i * 1e3:.2f} mA   ·   {t / 60:.1f} min", C["accent"])
        self.app.schedule_redraw("reform", self._plot, 500)

    def _done(self, r, path):
        if self.win is None:
            return
        self.b_start.configure(state="normal"); self.b_stop.configure(state="disabled")
        ok = r["result"] == "done"
        self._msg(r["text"] + (f"\nCurve saved on the Desktop: {os.path.basename(path)}" if path else ""),
                  C["ok"] if ok else C["warn"] if r["result"] == "stopped" else C["reject"])
        self._plot()
        if self.energised:
            self.app._after_reform = True
            self.b_meas.configure(state="normal" if ok else "disabled")
            messagebox.showwarning("Capacitor is charged", r["text"] + "\n\n" + reform.DISCHARGE_TEXT)

    def _msg(self, t, col):
        if self.win is not None:
            self.lbl.configure(text=t, foreground=col)

    def _plot(self):
        if self.win is None:
            return
        self.fig.clear(); a = self.fig.add_subplot(111); b = a.twinx()
        if self.data:
            t, v, i = zip(*self.data)
            a.plot(t, v, color=C["accent"]); b.plot(t, i, color=C["warn"])
        a.set_xlabel("Time [min]"); a.set_ylabel("Voltage [V]"); b.set_ylabel("Current [mA]")
        core._style(self.fig, core.DARK, 9); b.grid(False)
        a.yaxis.label.set_color(C["accent"]); b.yaxis.label.set_color(C["warn"])
        self.fig.tight_layout(); self.can.draw_idle()

    def stop(self):
        if self.running:
            self.stop_ev.set(); self._msg("Stopping – switching the output off…", C["accent"])

    def measure(self):
        """To the batch tab with note 'reformed'; discharge_ok() asks for the discharge confirmation."""
        a = self.app
        if a.busy:
            a.status(a.busy_text(), C["warn"]); return
        if not a.inst:
            a.run_job(lambda: None); return
        a.nb.select(1); a.v_note.set("reformed"); a.measure_next()

    def close(self):
        if self.running:
            if not messagebox.askyesno("Reforming is running", "Stop reforming, switch the output off and close?"):
                return
            self.stop()
            self.thread.join(8)
            if self.thread.is_alive():
                messagebox.showwarning("DP832A", "The power supply does not answer. Switch its output OFF by hand."); return
        w, self.win = self.win, None
        w.destroy()
        if self.app._after_reform:
            self.app.status("Reformed part is charged – discharge it before connecting it to the bridge", C["warn"])
