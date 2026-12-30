"""HM8118 core: instrument I/O, simulator, capacitor evaluation, plots, HTML report.
GUI-independent (testable without Tk)."""
import base64, cmath, datetime, html, io, json, math, os, random, re, shutil, statistics, sys, threading, time
from rounding import round_bars

APP_VERSION = "0.14"
APP_AUTHOR = "project author"
APP_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))  # exe: next to it
if getattr(sys, "frozen", False) and not os.path.exists(os.path.join(APP_DIR, "esr_reference.json")):
    shutil.copy(os.path.join(sys._MEIPASS, "esr_reference.json"), APP_DIR)  # editable copy on first start
CONFIG_PATH = os.path.join(APP_DIR, "hm8118_config.json")
REF_PATH = os.path.join(APP_DIR, "esr_reference.json")
AUTOSAVE_PATH = os.path.join(APP_DIR, "autosave", "hm8118_autosave.json")

# 69 test frequencies of HM8118 (20 Hz .. 200 kHz)
HM_FREQS = [20, 24, 25, 30, 36, 40, 45, 50, 60, 72, 75, 80, 90, 100, 120, 150, 180, 200, 240, 250,
            300, 360, 400, 450, 500, 600, 720, 750, 800, 900, 1e3, 1.2e3, 1.5e3, 1.8e3, 2e3, 2.4e3,
            2.5e3, 3e3, 3.6e3, 4e3, 4.5e3, 5e3, 6e3, 7.2e3, 7.5e3, 8e3, 9e3, 10e3, 12e3, 15e3, 18e3,
            20e3, 24e3, 25e3, 30e3, 36e3, 40e3, 45e3, 50e3, 60e3, 72e3, 75e3, 80e3, 90e3, 100e3,
            120e3, 150e3, 180e3, 200e3]
# Nominal capacitance steps for the +/- buttons [uF] (E6 series, 0.1 uF .. 100 mF)
E6_UF = [round(m * 10 ** e, 6) for e in range(-1, 5) for m in (1.0, 1.5, 2.2, 3.3, 4.7, 6.8)] + [100000.0]
# Rated voltage steps for the +/- buttons [V]
VR_STEPS = [6.3, 10, 16, 25, 35, 50, 63, 80, 100, 160, 200, 250, 315, 350, 400, 450]

# Remote commands (editable in Advanced -> Commands; stored in config). Verify with HM8118 manual.
DEFAULT_COMMANDS = {
    "idn": "*IDN?",
    "freq": "FREQ {value}",
    "level": "VOLT {value}",
    "bias_mode": "BIAS {value}",      # 0 off, 1 internal, 2 external
    "bias_volt": "VBIA {value}",
    "pmod": "PMOD {value}",           # measurement function
    "circuit": "CIRC {value}",        # 0 series, 1 parallel, 2 auto (manual ch. 10); still checked on the first part
    "rate": "RATE {value}",           # 0 fast, 1 medium, 2 slow
    "trig_mode": "MMOD {value}",      # 0 continuous, 1 manual (*TRG / STRT), 2 external
    # v0.12, from the R&S HM8118 manual, chapter 10 "Command Reference"
    "cst_v": "CONV {value}",          # constant voltage 0 / 1 - must be on for the internal DC bias (VBIA)
    "range_hold": "RNGH {value}",     # 0 automatic range, 1 manual range
    "range": "RNGE {value}",          # 1..6
    "avg_mode": "AVGM {value}",       # 0 off, 1 average of NAVG readings, 2 MED (6 readings, middle 4 averaged)
    "avg_n": "NAVG {value}",          # 2..99
    "delay": "$STL {value}",          # trigger delay 0..40000 ms
    "save": "*SAV {value}",           # settings memory 0..9 (0 = power-on)
    "recall": "*RCL {value}",         # 9 = factory settings
    "start": "STRT",                  # start one measurement (manual trigger)
    "wait": "*WAI",                   # wait until measurement finished
    "read": "XALL?",
    "trigger": "",                    # legacy extra trigger before read (normally empty)
    "cal_open": "CROP",
    "cal_short": "CRSH",
    "local": "",
}
PMODES = {"AUTO": 0, "L-Q": 1, "L-R": 2, "C-D": 3, "C-R": 4, "R-Q": 5, "Z-THETA": 6,
          "Y-THETA": 7, "R-X": 8, "G-B": 9, "N-THETA": 10, "M": 11}

DEFAULT_CONFIG = {
    "first_run": True, "port": "", "baud": 9600, "simulator": False, "auto_connect": True,
    "eol": "\r", "timeout": 2.0, "settle_s": 0.35, "level_v": 1.0, "rate": 1, "circuit": 0, "circuit_verified": False,
    "meas_mode": "Z-THETA", "sync_read": True, "cont_interval_s": 3.0, "bias_settle_s": 1.5,
    "cal_prompted": False, "cal_date": "", "cal_wait_s": 10.0,
    "meter_mode": "dual", "f_c": 100.0, "f_esr": 10e3, "x_log": True, "defaults_rev": 11, "circuit_check": True,
    "contact_check": True, "contact_tol_c_pct": 1.0, "contact_tol_esr_pct": 5.0, "contact_tol_esr_abs": 0.002,
    "autosave": True,
    "sweep_top": "Cs [µF]", "sweep_bot": "ESR [Ω]",
    "open_ohm": 1e7, "short_ohm": 1e-3,
    "advanced": False, "commands": dict(DEFAULT_COMMANDS),
    "eval": {"tol_pct": 20.0, "show_band": True, "esr_med_warn": 1.5, "esr_med_reject": 2.5,
             "ref_warn": 1.0, "ref_reject": 2.0, "cap_type": "general",
             "esr_cat_warn": 1.5, "esr_cat_reject": 2.5},
    # --- v0.12
    "instrument": {"range": 0, "avg_mode": 0, "avg_n": 4, "delay": 0, "cst_v": 0},
    "bins": [{"name": "BIN1", "dc": 5.0, "esr": 1.0}, {"name": "BIN2", "dc": 10.0, "esr": 1.5},
             {"name": "BIN3", "dc": 20.0, "esr": 2.5}],
    "profiles": {}, "sound": False, "theme": "dark", "ui_zoom": 1.0, "ui_font": "", "window": {},
}

SI = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except (OSError, ValueError):
        pass
    cfg["commands"] = dict(DEFAULT_COMMANDS, **cfg.get("commands", {}))
    if cfg.get("defaults_rev", 0) < 7:  # v0.7: new defaults (C @100 Hz, ESR @10 kHz, Z-theta readout)
        cfg.update(f_c=100.0, f_esr=10e3, meas_mode="Z-THETA", defaults_rev=7)
        cfg.pop("meter_freq", None)
    if cfg.get("defaults_rev", 0) < 8:  # v0.8: bridge shows C-R series (Cs, Rs) - readout C-R, circuit series
        cfg.update(meas_mode="C-R", circuit=1, defaults_rev=8)
    if cfg.get("defaults_rev", 0) < 9:  # v0.9: measure in Z-theta (independent of SER/PAR), display C-R SER
        cfg.update(meas_mode="Z-THETA", defaults_rev=9)
    if cfg.get("defaults_rev", 0) < 10:  # v0.10: SER code must be (re)verified on a capacitor
        cfg.update(circuit_check=True, defaults_rev=10)
        cfg.setdefault("circuit_verified", False)
    if cfg.get("defaults_rev", 0) < 11:  # v0.11/0.12: ESR vs typical used part; CIRC 0 = series (manual, chapter 10)
        cfg["eval"].update(esr_cat_warn=1.5, esr_cat_reject=2.5)
        if not cfg.get("circuit_verified"):
            cfg["circuit"] = 0
        cfg["defaults_rev"] = 11
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def parse_si(s):
    """'470u' -> 4.7e-4, '1k' -> 1000, '2.2e-6' -> 2.2e-6, '100 kHz' -> 1e5"""
    s = str(s).strip().replace(",", ".")
    m = re.fullmatch(r"([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([pnuµmkKM]?)\s*(?:F|Hz|H|V|Ω|ohm|s)?", s)
    if not m:
        raise ValueError(f"bad number: {s!r}")
    return float(m.group(1)) * SI[m.group(2)]


def parse_uF(s):
    """Capacitance entered in uF: '470' -> 4.7e-4 F. SI suffixes still work: '2.2m' -> 2.2e-3 F."""
    t = str(s).strip().replace(",", ".").replace("µF", "").replace("uF", "").replace("µ", "").strip()
    if re.fullmatch(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", t):
        v = float(t) * 1e-6
    else:
        v = parse_si(t)
    if not v > 0:
        raise ValueError("capacitance must be > 0")
    return v


def parse_list(s):
    """Separators: comma, semicolon, whitespace. Use '.' as decimal point. Supports a:b:n (log steps)."""
    out = []
    for tok in re.split(r"[,;\s]+", str(s).strip()):
        if not tok:
            continue
        if tok.count(":") == 2:
            a, b, n = tok.split(":")
            a, b, n = parse_si(a), parse_si(b), int(n)
            out += [a * (b / a) ** (i / (n - 1)) for i in range(n)] if n > 1 else [a]
        else:
            out.append(parse_si(tok))
    return out


def _bad(v):
    return v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))


def fmt_si(v, unit="", digits=4):
    if _bad(v):
        return "—"
    if v == 0:
        return f"0 {unit}"
    for p, f in (("T", 1e12), ("G", 1e9), ("M", 1e6), ("k", 1e3), ("", 1), ("m", 1e-3), ("µ", 1e-6),
                 ("n", 1e-9), ("p", 1e-12)):
        if abs(v) >= f * 0.9995:
            return f"{v / f:.{digits}g} {p}{unit}"
    return f"{v:.{digits}g} {unit}"


def fmt_fixed(v, digits=5, max_dec=6):
    """Fixed number of significant digits WITHOUT dropping trailing zeros (83.180, 0.12340),
    but never more decimals than max_dec (= what the bridge can resolve)."""
    if _bad(v):
        return "—"
    if v == 0:
        return f"{0:.{min(max_dec, digits - 1)}f}"
    dec = max(0, min(max_dec, digits - 1 - math.floor(math.log10(abs(v)))))
    s = f"{v:.{dec}f}"
    if abs(float(s)) >= 10 ** (digits - dec):  # rounding 9.99995 -> 10.0000: one decimal less
        s = f"{v:.{max(0, dec - 1)}f}"
    return s


# HM8118 resolution: R, X, |Z| 0.01 mOhm; C 0.01 pF; D 0.0001 (data sheet). Display: 5 digits.
OHM_DEC = 5      # 0.00001 Ohm
UF_DEC = 8       # 0.01 pF = 1e-8 uF
D_DEC = 4


def fmt_ohm(v, unit=True, digits=5):
    """Resistance/impedance in plain ohms (no m/k prefix), 5 digits, max 5 decimals (0.01 mOhm).
    Above 100 kOhm SI prefixes are used."""
    if _bad(v):
        return "—"
    if abs(v) >= 1e5:
        return fmt_si(v, "Ω" if unit else "", digits).strip()
    return fmt_fixed(v, digits, OHM_DEC) + (" Ω" if unit else "")


def fmt_D(v):
    return "—" if _bad(v) else f"{v:.{D_DEC}f}"


def desktop_dir():
    """User's Desktop (also when redirected to OneDrive); falls back to the home folder."""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(520)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and os.path.isdir(buf.value):
                return buf.value
        except Exception:
            pass
    home = os.path.expanduser("~")
    for name in ("Desktop", "Pulpit"):
        if os.path.isdir(os.path.join(home, name)):
            return os.path.join(home, name)
    return home


def fmt_uF(v, digits=5, unit=True):
    """Capacitance always in uF."""
    if _bad(v):
        return "—"
    return fmt_fixed(v * 1e6, digits, UF_DEC) + (" µF" if unit else "")


def fmt_freq(f):
    return fmt_si(f, "Hz", 4).replace(" ", "")


def snap_freq(f):
    return min(HM_FREQS, key=lambda x: abs(math.log(x / max(f, 1e-9))))


def freqs_between(f1, f2):
    a, b = sorted((snap_freq(f1), snap_freq(f2)))
    return [f for f in HM_FREQS if a <= f <= b]


def tand_freq_ok(f):
    """Catalog tan delta is compared only when C is measured at ~100 Hz (catalog 120 Hz treated as the same)."""
    return f is not None and 90 <= f <= 130


def step_list(cur, steps, d):
    """Next/previous value of a sorted step list relative to an arbitrary current value."""
    if cur is None:
        return steps[0] if d > 0 else steps[-1]
    if d > 0:
        nxt = [s for s in steps if s > cur * (1 + 1e-9)]
        return nxt[0] if nxt else steps[-1]
    prv = [s for s in steps if s < cur * (1 - 1e-9)]
    return prv[-1] if prv else steps[0]


def params_from_z(z, f):
    """All series/parallel parameters from one complex impedance Z at frequency f."""
    w = 2 * math.pi * f
    R, X = z.real, z.imag
    zmag = abs(z)
    p = {"f": f, "Z": zmag, "theta": math.degrees(cmath.phase(z)) if zmag else 0.0, "R": R, "X": X, "ESR": R}
    p["Cs"] = -1 / (w * X) if X < 0 else float("nan")
    p["Ls"] = X / w if X > 0 else float("nan")
    p["D"] = abs(R / X) if X else float("inf")
    p["Q"] = abs(X / R) if R else float("inf")
    y = 1 / z if zmag else 0j
    p["G"], p["B"] = y.real, y.imag
    p["Cp"] = y.imag / w if y.imag > 0 else float("nan")
    p["Lp"] = -1 / (w * y.imag) if y.imag < 0 else float("nan")
    p["Rp"] = 1 / y.real if y.real else float("inf")
    return p


def z_params(zmag, theta_deg, f):
    """Compatibility wrapper: parameters from |Z| and theta."""
    return params_from_z(cmath.rect(zmag, math.radians(theta_deg)), f)


def contact_issue(p1, p2, cfg):
    """Two readings of the same part at the same frequency. Returns a short text when they disagree
    more than expected (poor contact / oxidized leads), else None."""
    msgs = []
    c1, c2 = p1.get("Cs", float("nan")), p2.get("Cs", float("nan"))
    if math.isfinite(c1) and math.isfinite(c2) and c1 > 0:
        d = abs(c2 / c1 - 1) * 100
        if d > cfg.get("contact_tol_c_pct", 1.0):
            msgs.append(f"ΔC {d:.1f} %")
    r1, r2 = p1.get("ESR", float("nan")), p2.get("ESR", float("nan"))
    if math.isfinite(r1) and math.isfinite(r2):
        da = abs(r2 - r1)
        if da > cfg.get("contact_tol_esr_abs", 0.002) and da > cfg.get("contact_tol_esr_pct", 5.0) / 100 * max(abs(r1), 1e-12):
            msgs.append(f"ΔESR {da / max(abs(r1), 1e-12) * 100:.0f} %")
    return ", ".join(msgs) or None


# ---------------------------------------------------------------- instruments
class InstrumentError(Exception):
    pass


class NoDut(InstrumentError):
    """Open / short / unusable reading. str() is short and meant for the status bar."""

    def __init__(self, kind, zmag, f, raw=""):
        self.kind, self.zmag, self.f, self.raw = kind, zmag, f, raw
        txt = {"open": "OPEN", "short": "SHORT"}.get(kind, "NO READING")
        todo = {"open": "connect the capacitor", "short": "separate the clips"}.get(kind, "check the clips")
        val = f" |Z| = {fmt_ohm(zmag)}" if not _bad(zmag) else (" (|Z| over range)" if kind == "open" else "")
        super().__init__(f"{txt}{val} @ {fmt_freq(f)} – {todo}")


def classify(z, cfg):
    """'open' / 'short' / None for a complex Z."""
    zm = abs(z) if z is not None else float("nan")
    if _bad(zm) or zm > cfg.get("open_ohm", 1e7):
        return "open"
    if z.real < -0.05 * zm and zm > 1e5:  # strongly negative R at high |Z| = no part, bridge out of range
        return "open"
    if zm < cfg.get("short_ohm", 1e-3):
        return "short"
    return None


def user_error(e):
    """Exception -> text for the user: what happened + what to do. The raw exception belongs in the Log."""
    if isinstance(e, NoDut):
        return str(e)
    t = str(e)
    if isinstance(e, InstrumentError) and "reply" not in t:
        return t[:1].upper() + t[1:]
    if isinstance(e, InstrumentError):
        return "The bridge did not answer – check cable and power, then ⚙ Setup → Connect"
    if type(e).__name__ in ("SerialException", "SerialTimeoutException", "PortNotOpenError"):
        busy = "denied" in t.lower() or "PermissionError" in t
        return ("The port is used by another program – close it, then press Connect" if busy else
                "Connection to the bridge lost – check the USB cable, then ⚙ Setup → Connect")
    if isinstance(e, PermissionError):
        return "File is open in another program or write-protected – close it and try again"
    return "Unexpected problem – try again; details are in Setup → Advanced → Log"


# HM8118 settings that can be changed from Setup. (key, label, kind, choices or (min, max), default, description)
# Source of all commands: R&S HM8118 manual, chapter 10 "Command Reference".
INSTRUMENT_SETTINGS = (
    ("range", "Range", "choice", {"Auto": 0, "1 (lowest |Z|)": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6 (highest |Z|)": 6}, 0,
     "Auto recommended. A fixed range can overload when C and ESR frequencies differ much."),
    ("avg_mode", "Averaging mode", "choice", {"Off": 0, "Average of N": 1, "MED (6 readings, middle 4)": 2}, 0,
     "Average inside the bridge; slower, less noise."),
    ("avg_n", "N for average", "int", (2, 99), 4, "Used only with 'Average of N'."),
    ("delay", "Trigger delay [ms]", "int", (0, 40000), 0, "Wait between trigger and measurement."),
    ("cst_v", "Constant voltage", "choice", {"Off": 0, "On": 1}, 0,
     "Switched on automatically during a DC bias sweep (the bridge requires it)."),
)
# shown in Setup so that the user sees why these cannot be changed there
INSTRUMENT_LOCKED = (
    ("Display C-R, SER", "set again after every measurement, so the front panel always shows Cs and Rs"),
    ("Readout Z-θ", "independent of series / parallel; all values are calculated in the app"),
    ("Park frequency", "always the C frequency (default 100 Hz)"),
    ("Sweep rate FAST", "fixed, to keep sweeps short"),
    ("DC bias", "only during a DC bias sweep, otherwise off (polarity!)"),
    ("Deviation display Δ% / ABS", "kept off: it would replace the readings that the app needs"),
)
INSTRUMENT_PANEL_ONLY = ("Guard", "VM / IM display", "Load correction", "Key beep", "Contrast", "Mains frequency", "Baud rate")


def instrument_time(cfg):
    """Rough time of one reading [s]: rate from the manual (about 14 / 8 / 1.5 per second), averaging, delay."""
    i = cfg.get("instrument", {})
    n = {1: int(i.get("avg_n", 4)), 2: 6}.get(int(i.get("avg_mode", 0)), 1)
    return n * {0: 0.07, 1: 0.125, 2: 0.67}.get(cfg.get("rate", 1), 0.67) + float(i.get("delay", 0)) / 1000


class BaseInstrument:
    name = "?"

    def __init__(self, cfg):
        self.cfg = cfg
        self.cmds = dict(DEFAULT_COMMANDS, **cfg.get("commands", {}))
        self.lock = threading.RLock()
        self.state = {}
        self.log = None  # callable(str)
        self.last_raw = ""
        self.continuous = False
        self._discard = 0

    def _log(self, s):
        if self.log:
            self.log(s)

    def cmd(self, key, value=None):
        t = self.cmds.get(key, "")
        if not t:
            return
        self.write(t.format(value=value) if value is not None else t)

    @property
    def sync(self):
        return bool(self.cfg.get("sync_read", True)) and bool(self.cmds.get("start"))

    def _set(self, key, value, wait=True):
        if self.state.get(key) == value:
            return False
        self.cmd(key, value)
        self.state[key] = value
        # with synchronous read (STRT + *WAI) a fresh measurement is started anyway -> no blind wait
        if wait and (not self.sync or self.continuous):
            time.sleep(self.cfg.get("settle_s", 0.35))
        if wait:
            self._discard = 1
        return True

    def set_freq(self, f):
        return self._set("freq", snap_freq(f))

    def set_level(self, v):
        return self._set("level", round(v, 3))

    def set_bias(self, v):
        """Returns True when something was changed on the bridge. VBIA needs constant voltage (CONV 1)."""
        if v > 0:
            self._set("cst_v", 1, wait=False)
        a = self._set("bias_mode", 1 if v > 0 else 0, wait=False)
        b = self._set("bias_volt", round(v, 2)) if v > 0 else False
        if not v > 0 and a:
            self._set("cst_v", int(self.cfg.get("instrument", {}).get("cst_v", 0)), wait=False)
        return bool(a or b)

    def apply_instrument(self, force=False):
        """Send cfg['instrument']. Without force only values that differ from the bridge defaults."""
        i = self.cfg.get("instrument", {})
        dft = {k: d for k, _, _, _, d, _ in INSTRUMENT_SETTINGS}
        with self.lock:
            rng = int(i.get("range", 0))
            if force or rng:
                self._set("range_hold", 1 if rng else 0, wait=False)
                if rng:
                    self._set("range", rng, wait=False)
            for k in ("avg_mode", "avg_n", "delay", "cst_v"):
                v = int(i.get(k, dft[k]))
                if k == "avg_n" and int(i.get("avg_mode", 0)) != 1:
                    continue
                if force or v != dft[k]:
                    self._set(k, v, wait=False)

    def read_instrument(self):
        """Current values from the bridge (query form of the commands)."""
        out = {}
        for k in ("range_hold", "range", "avg_mode", "avg_n", "delay", "cst_v"):
            r = self.query(self.cmds[k].split()[0] + "?")
            m = re.search(r"-?\d+", r)
            if not m:
                raise InstrumentError(f"no/invalid reply to {k}: {r!r}")
            out[k] = int(m.group())
        if not out.pop("range_hold"):
            out["range"] = 0
        return out

    def memory(self, action, slot):
        """'save' / 'recall' of the settings memory 0..9. After a recall DC bias is switched off for safety."""
        if not 0 <= int(slot) <= 9:
            raise InstrumentError("memory slot must be 0 to 9")
        with self.lock:
            self.cmd(action, int(slot))
            if action == "recall":
                self.state.clear()
                self.set_bias(0)

    def set_pmod(self, name):
        return self._set("pmod", PMODES[name])

    def set_circuit(self, c):
        self._set("circuit", c, wait=False)

    def force_series(self):
        """Send the SER code again even if the app believes it is already set (calibration, connect)."""
        self.state.pop("circuit", None)
        self.set_circuit(self.cfg.get("circuit", 1))

    def set_trigger(self, continuous):
        """continuous=True: instrument measures by itself (front panel live). False: manual (STRT)."""
        if self.cmds.get("trig_mode") and self._set("trig_mode", 0 if continuous else 1, wait=False) and continuous:
            self._discard = 1
        self.continuous = bool(continuous)

    # --- raw reading
    def read_pair(self, sync=None):
        sync = self.sync and not self.continuous if sync is None else sync
        with self.lock:
            if sync:
                self.cmd("start")
                self.cmd("wait")
            elif self.cmds.get("trigger"):
                self.cmd("trigger")
            r = self.query(self.cmds["read"])
        self.last_raw = r
        nums = re.findall(r"[-+]?(?:\d*\.?\d+(?:[eE][-+]?\d+)?|nan|inf)", r, re.I)
        if len(nums) < 2:
            raise InstrumentError(f"no/invalid reply to {self.cmds['read']}: {r!r}")
        return float(nums[0]), float(nums[1])

    def to_z(self, mode, a, b, f):
        w = 2 * math.pi * f
        if mode == "C-R":       # a = Cs [F], b = Rs [ohm]
            if a == 0 or _bad(a) or _bad(b):
                return complex(float("nan"), float("nan"))
            return complex(b, -1 / (w * a))
        if mode == "C-D":
            if a == 0 or _bad(a):
                return complex(float("nan"), float("nan"))
            x = -1 / (w * a)
            return complex(abs(x) * b, x)
        return cmath.rect(a, math.radians(b))  # Z-THETA

    def measure_z(self, f, avg=1, validate=True, live=False):
        """Measure complex Z at f. Raises NoDut for open/short when validate=True.
        live=True: bridge in continuous trigger, app only reads the latest value (no STRT)."""
        mode = self.cfg.get("meas_mode", "C-R")
        if mode not in ("C-R", "Z-THETA", "C-D"):
            mode = "C-R"
        f = snap_freq(f)
        with self.lock:
            self.set_trigger(True if live else not self.sync)
            self.set_pmod(mode)
            self.set_freq(f)
            if self._discard and (not self.sync or self.continuous):
                self.read_pair()  # first value after a change may be stale
            self._discard = 0
            zs = []
            for _ in range(max(1, avg)):
                try:
                    a, b = self.read_pair()
                except InstrumentError as e:  # timeout / empty reply: one retry after a short pause
                    self._log(f"! read retry: {e}")
                    time.sleep(0.5)
                    a, b = self.read_pair()
                zs.append(self.to_z(mode, a, b, f))
        good = [z for z in zs if not (_bad(z.real) or _bad(z.imag))]
        z = sum(good) / len(good) if good else complex(float("nan"), float("nan"))
        kind = classify(z, self.cfg)
        if kind and validate:
            self._log(f"! {kind}: raw {self.last_raw!r}")
            raise NoDut(kind, abs(z), f, self.last_raw)
        p = params_from_z(z, f) if kind is None else {"f": f, "Z": abs(z), "theta": float("nan")}
        p["state"] = kind or "part"
        return p

    def probe(self, f):
        """Never raises for open/short. Returns params dict with 'state' in part/open/short."""
        try:
            return self.measure_z(f, 1, validate=False)
        except InstrumentError:
            return {"f": f, "Z": float("nan"), "theta": float("nan"), "state": "open"}

    def measure_mode(self, mode, f):
        with self.lock:
            self.set_pmod(mode)
            self.set_freq(f)
            return self.read_pair()

    def calibrate(self, kind):
        """Open/short compensation, always with the bridge in C-R / SER (series circuit code from config)."""
        with self.lock:
            self.set_pmod("C-R")
            self.force_series()
            self.set_trigger(True)
            self._log(f"calibration {kind.upper()} with CIRC {self.cfg.get('circuit', 1)} (SER)")
            self.cmd("cal_open" if kind == "open" else "cal_short")
            time.sleep(self.cfg.get("cal_wait_s", 8.0))
            self.state.clear()
            self.apply_setup()

    def apply_setup(self):
        self.state.clear()
        self.set_level(self.cfg.get("level_v", 1.0))
        self._set("rate", self.cfg.get("rate", 1), wait=False)
        self.set_circuit(self.cfg.get("circuit", 1))  # SER at every connect / setup
        self.set_bias(0)
        self.apply_instrument()
        self.set_trigger(not self.sync)

    def park(self, f=100.0):
        """Leave the front panel readable: C-R, series circuit, f, bridge in its own continuous trigger."""
        with self.lock:
            self.set_pmod("C-R")
            self.set_circuit(self.cfg.get("circuit", 1))
            self._set("freq", snap_freq(f), wait=False)
            self.set_trigger(True)

    def verify_series(self, f, p, tol_r=0.25, tol_c=0.05):
        """p = Z-theta parameters of a capacitor at f. Reads the bridge in C-R and checks that it returns SERIES
        values (Cs, Rs = ESR). If not (bridge in PAR), the other CIRC codes are tried.
        Returns the CIRC code that gives series values, or None."""
        cs, esr = p.get("Cs", float("nan")), p.get("ESR", float("nan"))
        if not (math.isfinite(cs) and cs > 0 and math.isfinite(esr)):
            return None
        cur = self.cfg.get("circuit", 1)
        for c in [cur] + [x for x in (0, 1, 2) if x != cur]:
            with self.lock:
                self.set_trigger(not self.sync)
                self.set_pmod("C-R")
                self.state.pop("circuit", None)
                self._set("circuit", c)
                self.set_freq(f)
                try:
                    if not self.sync or self.continuous:
                        self.read_pair()
                    self._discard = 0
                    a, b = self.read_pair()
                except InstrumentError as e:
                    self._log(f"! verify_series CIRC {c}: {e}")
                    continue
            self._log(f"verify_series CIRC {c}: C {a:.6g} F, R {b:.6g} ohm (Z-theta: Cs {cs:.6g}, ESR {esr:.6g})")
            if a > 0 and abs(a / cs - 1) < tol_c and abs(b - esr) <= tol_r * abs(esr) + 0.005:
                return c
        self.state.pop("circuit", None)
        self.set_circuit(cur)
        return None

    def stable_measure(self, f, avg=1):
        """Two readings; if they disagree (contact) one more pair. Returns (params, issue or None)."""
        p1 = self.measure_z(f, avg)
        if not self.cfg.get("contact_check", True):
            return p1, None
        p2 = self.measure_z(f, avg)
        issue = contact_issue(p1, p2, self.cfg)
        if issue:
            self._log(f"! unstable reading @ {fmt_freq(f)}: {issue} - repeating")
            p1, p2 = p2, self.measure_z(f, avg)
            issue = contact_issue(p1, p2, self.cfg)
        return p2, issue

    def new_dut(self, nominal=None):
        pass

    def close(self):
        pass


class SerialHM8118(BaseInstrument):
    name = "HM8118"

    def __init__(self, cfg, port, baud):
        super().__init__(cfg)
        import serial  # pyserial
        self.port, self.baud = port, baud
        self.eol = cfg.get("eol", "\r")
        self.ser = serial.Serial(port, baud, timeout=cfg.get("timeout", 2.0), write_timeout=2)
        time.sleep(0.2)
        self.ser.reset_input_buffer()
        self.idn = self.query(self.cmds["idn"])
        if not self.idn:
            self.ser.close()
            raise InstrumentError("no reply to *IDN?")

    def write(self, s):
        with self.lock:
            self._log(f"> {s}")
            self.ser.write((s + self.eol).encode("ascii"))

    def query(self, s):
        with self.lock:
            self.ser.timeout = max(self.cfg.get("timeout", 2.0), 2.0 * instrument_time(self.cfg) + 1.0)
            self.ser.reset_input_buffer()
            self.write(s)
            raw = self.ser.read_until(self.eol.encode()[-1:] if self.eol else b"\n")
            r = raw.decode("ascii", "replace").strip()
            self._log(f"< {r}")
            return r

    def close(self):
        try:
            if self.cmds.get("trig_mode"):
                self.cmd("trig_mode", 0)  # leave the bridge measuring continuously
            self.cmd("local")
            self.ser.close()
        except Exception:
            pass


class SimHM8118(BaseInstrument):
    """Simulated bridge with an electrolytic capacitor model (Rs + dielectric loss + ESL).
    sim_state: 'part' / 'open' / 'short' (tests and demo of auto-measure / calibration)."""
    name = "SIMULATOR"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.idn = "HAMEG,HM8118,SIM000,1.0"
        self.rng = random.Random(1)
        self.vals = {"freq": 1000.0, "level": 1.0, "bias_volt": 0.0, "pmod": 4}
        self.sim_state = "part"
        self.noise = 0.001  # relative noise of a reading (tests raise it to simulate a poor contact)
        self.circ_map = {0: "ser", 1: "par", 2: "auto"}  # as in the manual
        self.memory_slots = {}
        self.cal_log = []  # (kind, circuit code, pmod) of every calibration - tests
        self.new_dut(470e-6)

    def new_dut(self, nominal=None):
        nominal = nominal or 470e-6
        r = self.rng
        aged = r.random() < 0.2
        c = nominal * (1 + r.gauss(-0.03, 0.06)) * (r.uniform(0.6, 0.8) if aged else 1)
        tand = 0.06 * (r.uniform(2.5, 5) if aged else r.uniform(0.7, 1.3))
        rs = 0.02 * math.sqrt(470e-6 / nominal) * (r.uniform(3, 8) if aged else r.uniform(0.7, 1.4))
        self.dut = {"C": c, "tand": tand, "Rs": rs, "L": 15e-9}

    def write(self, s):
        self._log(f"> {s}")
        if s.strip() in (self.cmds.get("cal_open"), self.cmds.get("cal_short")):
            self.cal_log.append((s.strip(), int(self.vals.get("circuit", -1)), int(self.vals.get("pmod", -1))))
        m = re.match(r"(\S+)\s+(\S+)", s)
        if m:
            key = {v.split()[0]: k for k, v in self.cmds.items() if v}.get(m.group(1))
            if key == "save":
                self.memory_slots[int(m.group(2))] = dict(self.vals)
            elif key == "recall":
                self.vals.update(self.memory_slots.get(int(m.group(2)), {}))
            elif key:
                try:
                    self.vals[key] = float(m.group(2))
                except ValueError:
                    pass
        time.sleep(0.002)

    def _z(self):
        f = self.vals["freq"]
        w = 2 * math.pi * f
        if self.sim_state == "open":
            return complex(-2.6e9 * self.rng.uniform(0.5, 1.5), -1 / (w * 1e-12))
        if self.sim_state == "short":
            return complex(2e-4, w * 20e-9)
        d = self.dut
        vb = self.vals.get("bias_volt", 0) if self.vals.get("bias_mode", 0) and self.vals.get("cst_v", 0) else 0
        c = d["C"] * (1 - 0.01 * vb) * (1 + 0.005 * (self.vals["level"] - 1))
        z = complex(d["Rs"] + d["tand"] / (w * c), w * d["L"] - 1 / (w * c))
        return z * (1 + self.rng.gauss(0, self.noise))

    def query(self, s):
        self._log(f"> {s}")
        time.sleep(0.003)
        if s.strip().upper().startswith("*IDN"):
            r = self.idn
        elif s.strip().endswith("?") and s.strip() != self.cmds["read"]:
            key = {v.split()[0]: k for k, v in self.cmds.items() if v}.get(s.strip()[:-1])
            r = f"{self.vals.get(key, 0):g}" if key else ""
        else:
            z = self._z()
            f = self.vals["freq"]
            w = 2 * math.pi * f
            p = params_from_z(z, f)
            p["Ls"] = z.imag / w
            p["Cs"] = -1 / (w * z.imag) if z.imag else 0.0  # raw signed values like a real bridge
            mode = int(self.vals.get("pmod", 4))
            a, b = {1: ("Ls", "Q"), 2: ("Ls", "R"), 3: ("Cs", "D"), 4: ("Cs", "R"), 5: ("R", "Q"),
                    6: ("Z", "theta"), 8: ("R", "X")}.get(mode, ("Z", "theta"))
            circ = self.circ_map.get(int(self.vals.get("circuit", 0)), "ser")
            if mode in (3, 4) and (circ == "par" or (circ == "auto" and abs(z) > 1e3)):
                y = 1 / z  # parallel model: Cp, Rp, Dp
                p["Cs"], p["R"], p["D"] = y.imag / w, 1 / y.real, abs(y.real / y.imag)
            r = f"{p[a]:.6E},{p[b]:.6E},09,99"
        self._log(f"< {r}")
        return r


def list_ports():
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    return [(p.device, p.description or "") for p in lp.comports()]


def autodetect(cfg, log=None, preferred=None, stop=None):
    """Try preferred port first, then all non-Bluetooth ports with common baud rates."""
    bauds = [cfg.get("baud", 9600)] + [b for b in (9600, 19200, 38400, 115200) if b != cfg.get("baud")]
    ports = list_ports()
    order = [p for p in ports if p[0] == preferred] + [p for p in ports if p[0] != preferred]
    for dev, desc in order:
        if "bluetooth" in desc.lower():
            continue
        for b in bauds:
            if stop is not None and stop.is_set():
                return None
            try:
                inst = SerialHM8118(dict(cfg, timeout=0.8), dev, b)
                if re.search(r"HM8118|HAMEG|ROHDE", inst.idn, re.I):
                    inst.ser.timeout = cfg.get("timeout", 2.0)
                    inst.cfg = cfg
                    return inst
                inst.close()
            except Exception as e:  # noqa
                if log:
                    log(f"{dev}@{b}: {e}")
    return None


# ---------------------------------------------------------------- reference
class Reference:
    def __init__(self, path=REF_PATH):
        with open(path, encoding="utf-8") as f:
            self.data = json.load(f)
        self.table = sorted(((float(k), v) for k, v in self.data["tan_delta_120Hz"].items()))
        self.c_uf = self.data.get("esr_100kHz_C_uF", [])
        self.z100 = sorted(((float(k), v) for k, v in self.data.get("esr_100kHz_low_esr_ohm", {}).items()))
        ff = self.data.get("hf_freq_factor") or {"1000": 2.0, "10000": 1.4, "100000": 1.0}
        self.ff = sorted((float(k), float(v)) for k, v in ff.items())
        # own points live in a separate file, so that unpacking a new version never overwrites them
        self.user_path = os.path.join(os.path.dirname(path), "esr_user_points.json")
        self.shipped = list(self.data.get("used_points", []))
        try:
            with open(self.user_path, encoding="utf-8") as f:
                u = json.load(f)
            gone = set(u.get("removed", []))
            self.data["used_points"] = [p for p in self.shipped if p.get("label") not in gone] + list(u.get("added", []))
        except (OSError, ValueError, AttributeError):
            pass
        self._trend = None

    # --- v0.11: typical ESR of USED parts (medians of the user's batches, ESR @10 kHz)
    USED_F = 1e4

    def used_points(self):
        return self.data.setdefault("used_points", [])

    def _save(self):
        self._trend = None
        pts = self.used_points()
        out = {"added": [p for p in pts if p not in self.shipped], "removed": [p.get("label") for p in self.shipped if p not in pts]}
        tmp = self.user_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.user_path)

    def add_used_point(self, c_nom, v, esr, n, label):
        """A point with the same label is replaced."""
        self.data["used_points"] = [p for p in self.used_points() if p.get("label") != label] + [
            {"C_uF": round(c_nom * 1e6, 6), "V": v, "ESR": float(f"{esr:.5g}"), "n": n, "label": label}]
        self._save()

    def remove_used_point(self, k):
        del self.used_points()[k]
        self._save()

    def _used_10k(self, uf, v):
        """Typical used ESR @10 kHz. Same C/V: geometric mean of the medians weighted by n. Other C/V: trend
        log ESR = a + b log C + c log V (weights sqrt n) + local correction of the residuals (Gauss kernel in C).
        None outside the measured region (C or V more than 2x beyond the points): no extrapolation."""
        pts = [p for p in self.used_points() if p.get("ESR", 0) > 0 and p.get("C_uF", 0) > 0 and p.get("V", 0) > 0]
        same = [p for p in pts if abs(p["C_uF"] / uf - 1) < 0.01 and abs(p["V"] / v - 1) < 0.01]
        if same:
            w = [max(1, p.get("n", 1)) for p in same]
            return math.exp(sum(a * math.log(p["ESR"]) for a, p in zip(w, same)) / sum(w))
        cs, vs = [p["C_uF"] for p in pts], [p["V"] for p in pts]
        if len(pts) < 4 or len(set(cs)) < 2 or len(set(vs)) < 2:
            return None
        if not (min(cs) / 2 <= uf <= max(cs) * 2 and min(vs) / 2 <= v <= max(vs) * 2):
            return None
        if self._trend is None:
            import numpy as np
            sw = np.array([max(1, p.get("n", 1)) ** 0.25 for p in pts])  # lstsq squares it -> weight sqrt(n)
            a = np.array([[1, math.log10(p["C_uF"]), math.log10(p["V"])] for p in pts])
            y = np.array([math.log10(p["ESR"]) for p in pts])
            k = np.linalg.lstsq(a * sw[:, None], y * sw, rcond=None)[0]
            self._trend = ([float(x) for x in k], [float(x) for x in y - a @ k], [float(x) ** 2 for x in sw])
        k, res, w = self._trend
        h = float(self.data.get("used_kernel_decades", 0.3))
        g = [wi * math.exp(-0.5 * (math.log10(p["C_uF"] / uf) / h) ** 2) for wi, p in zip(w, pts)]
        corr = sum(a * b for a, b in zip(g, res)) / (sum(g) + 1)  # +1: fades out far from the points
        return 10 ** (k[0] + k[1] * math.log10(uf) + k[2] * math.log10(v) + corr)

    def esr_ref(self, c_nom, v_rated, f, cap_type="general"):
        """(reference ESR, 'used') = typical used part, or (new-part limit, 'new') where no used data exist."""
        new = self.esr_max(c_nom, v_rated, f, cap_type) if c_nom and v_rated else None
        if not c_nom or not v_rated:
            return None, "new"
        u = self._used_10k(c_nom * 1e6, v_rated)
        base = self.esr_max(c_nom, v_rated, self.USED_F, cap_type) if u else None
        if not u or not new or not base:
            return new, "new"
        u *= new / base  # other test frequency: same shape as the new-part model
        return (u if cap_type != "low_esr" else u / self.data.get("general_purpose_factor", 3.0)), "used"

    def voltages(self):
        return [v for v, _ in self.table]

    def tan_delta(self, c_nom, v_rated):
        if not v_rated:
            return None
        # nearest rated voltage at or above v_rated (conservative), else highest
        cand = [t for v, t in self.table if v >= v_rated - 1e-9]
        td = cand[0] if cand else self.table[-1][1]
        uf = c_nom * 1e6
        add = self.data.get("add_per_1000uF_over_1000uF", 0.02)
        if uf > 1000:
            td += add * math.floor((uf - 1000) / 1000 + 1e-9)
        return td

    def esr_120(self, c_nom, v_rated):
        td = self.tan_delta(c_nom, v_rated)
        return td / (2 * math.pi * 120 * c_nom) if td else None

    def _interp_c(self, row, uf):
        xs = self.c_uf
        if uf <= xs[0]:
            i = 0
        elif uf >= xs[-1]:
            i = len(xs) - 2
        else:
            i = max(k for k in range(len(xs) - 1) if xs[k] <= uf)
        x0, x1, y0, y1 = (math.log(v) for v in (xs[i], xs[i + 1], row[i], row[i + 1]))
        return math.exp(y0 + (y1 - y0) * (math.log(uf) - x0) / (x1 - x0))

    def esr_100k(self, c_nom, v_rated, cap_type="general"):
        """ESR limit of a NEW part at 100 kHz. Below small_c_floor_uF the value rises only slowly (small cans)."""
        if not v_rated or not self.z100 or not self.c_uf:
            return None
        vs = [v for v, _ in self.z100]
        uf = c_nom * 1e6
        floor = float(self.data.get("small_c_floor_uF", 0) or 0)
        small = floor > 0 and uf < floor
        ue = floor if small else uf
        if v_rated <= vs[0]:
            val = self._interp_c(self.z100[0][1], ue)
        elif v_rated >= vs[-1]:
            val = self._interp_c(self.z100[-1][1], ue)
        else:
            i = max(k for k in range(len(vs) - 1) if vs[k] <= v_rated)
            a = self._interp_c(self.z100[i][1], ue); b = self._interp_c(self.z100[i + 1][1], ue)
            t = (math.log(v_rated) - math.log(vs[i])) / (math.log(vs[i + 1]) - math.log(vs[i]))
            val = math.exp(math.log(a) + t * (math.log(b) - math.log(a)))
        if small:
            val *= (floor / uf) ** float(self.data.get("small_c_slope", 0.2))
        if cap_type != "low_esr":
            val *= self.data.get("general_purpose_factor", 3.0)
        return val

    def freq_factor(self, f):
        """ESR(f) / ESR(100 kHz) above 1 kHz (log-f interpolation of hf_freq_factor)."""
        pts = self.ff
        if f <= pts[0][0]:
            return pts[0][1]
        if f >= pts[-1][0]:
            return pts[-1][1]
        for (f0, v0), (f1, v1) in zip(pts, pts[1:]):
            if f0 <= f <= f1:
                t = math.log(f / f0) / math.log(f1 / f0)
                return math.exp(math.log(v0) + t * (math.log(v1) - math.log(v0)))
        return 1.0

    def esr_max(self, c_nom, v_rated, f, cap_type="general"):
        """ESR limit for a NEW part at test frequency f.
        f >= 1 kHz: 100 kHz value x freq_factor(f). Below 1 kHz: log-f rise to the 120 Hz value from tan d."""
        e120, ehf = self.esr_120(c_nom, v_rated), self.esr_100k(c_nom, v_rated, cap_type)
        if not ehf:
            return e120 if f <= 1000 else None
        f_lo = self.ff[0][0]
        if f >= f_lo or not e120:
            return ehf * self.freq_factor(f)
        e_lo = ehf * self.freq_factor(f_lo)
        e120 = max(e120, e_lo)
        if f <= 120:
            return e120
        t = math.log(f / 120) / math.log(f_lo / 120)
        return math.exp(math.log(e120) + t * (math.log(e_lo) - math.log(e120)))


# ---------------------------------------------------------------- evaluation
def reasons_text(it):
    """Status reasons + information (tan delta mark) for tables."""
    r, i = it.get("reasons", ""), it.get("info", "")
    return r + ("  ·  " if r and i else "") + (f"ⓘ {i}" if i else "")


def needs_par_fix(it):
    """Parts measured before v0.9 with the C-R readout while the bridge was in PAR: D is inverted (D > 1)."""
    return not it.get("readout") and not it.get("par_fixed") and (it.get("D") or 0) > 1.0


def repair_parallel_item(it):
    """Convert a v0.8 item read in C-R while the bridge was in PARALLEL (C = Cp, ESR = Rp, D = 1/Dp = w Cp Rp)
    to series values. Returns True when changed."""
    if not needs_par_fix(it):
        return False

    def ser(rp, xp):
        y = complex(1 / rp, 0) + (1 / complex(0, xp) if xp else 0)
        return 1 / y
    fc, fe = it.get("f_c", 100.0), it.get("f_esr", 1e4)
    wc = 2 * math.pi * fc
    # stored D = series formula applied to (Cp, Rp) = w Cp Rp = 1 / Dp  ->  Rp = D / (w Cp)   (checked in v0.10 tests)
    rp_c = it.get("ESR_fc") or it["D"] / (wc * it["C"])
    zc = ser(rp_c, -1 / (wc * it["C"]))
    pc = params_from_z(zc, fc)
    old = {k: it.get(k) for k in ("C", "D", "ESR", "ESR_fc", "Z_fc", "Z_esr", "theta_esr")}
    it.update(C=pc["Cs"], D=pc["D"], ESR_fc=pc["ESR"], Z_fc=pc["Z"])
    rp, zm = it.get("ESR"), it.get("Z_esr")
    if rp and zm and zm > rp > 0:
        xp = math.sqrt(zm * zm - rp * rp) * (1 if (it.get("theta_esr") or -1) > 0 else -1)
        pe = params_from_z(ser(rp, xp), fe)
        it.update(ESR=pe["ESR"], Z_esr=pe["Z"], theta_esr=pe["theta"])
    elif fe == fc:
        it.update(ESR=pc["ESR"], Z_esr=pc["Z"])
    it["par_fixed"] = True
    it["par_raw"] = old
    return True


def esr_ref_name(src):
    return "typical used" if src == "used" else "new-part limit"


def evaluate(items, batch, ev, ref=None):
    """items: list of dicts with C, D (@cap freq), ESR (@esr freq). Adds dev, ratios, status, reasons, score."""
    nom, vr = batch.get("nominal"), batch.get("v_rated")
    tol = ev["tol_pct"]
    esrs = [i["ESR"] for i in items if i.get("ESR", 0) > 0]
    med = statistics.median(esrs) if esrs else None
    td = ref.tan_delta(nom, vr) if ref and nom and tand_freq_ok(batch.get("f_c", 100)) else None
    ctype = ev.get("cap_type", "general")
    emax = ref.esr_max(nom, vr, batch.get("f_esr", 1e4), ctype) if ref and vr and nom else None
    eref, src = ref.esr_ref(nom, vr, batch.get("f_esr", 1e4), ctype) if ref and vr and nom else (None, "new")
    rname = esr_ref_name(src)
    for it in items:
        reasons, worst = [], 0
        it["dev"] = (it["C"] / nom - 1) * 100 if nom and it.get("C", 0) > 0 else float("nan")
        s_c = abs(it["dev"]) / tol if tol and not math.isnan(it["dev"]) else 0
        if s_c > 1:
            reasons.append(f"C {it['dev']:+.1f}% out of ±{tol:g}%")
            worst = 2
        it["esr_med"] = it["ESR"] / med if med and it.get("ESR") else None
        s_m = (it["esr_med"] or 0) / ev["esr_med_reject"]
        if it["esr_med"] and it["esr_med"] >= ev["esr_med_reject"]:
            reasons.append(f"ESR {it['esr_med']:.1f}× batch median"); worst = 2
        elif it["esr_med"] and it["esr_med"] >= ev["esr_med_warn"]:
            reasons.append(f"ESR {it['esr_med']:.1f}× batch median"); worst = max(worst, 1)
        it["esr_cat"] = it["ESR"] / eref if eref and it.get("ESR") else None
        s_e = (it["esr_cat"] or 0) / ev.get("esr_cat_reject", 2.5)
        if it["esr_cat"] is not None:
            if it["esr_cat"] >= ev.get("esr_cat_reject", 2.5):
                reasons.append(f"ESR {it['esr_cat']:.1f}× {rname}"); worst = 2
            elif it["esr_cat"] >= ev.get("esr_cat_warn", 1.5):
                reasons.append(f"ESR {it['esr_cat']:.1f}× {rname}"); worst = max(worst, 1)
        # tan delta vs. new-part spec: information only (used parts) - marked, never WARN/REJECT
        it["ref_ratio"] = it["D"] / td if td and it.get("D") is not None else None
        info = []
        if it["ref_ratio"] is not None and it["ref_ratio"] >= ev["ref_reject"]:
            info.append(f"tanδ {it['ref_ratio']:.1f}× spec")
        it["info"] = "; ".join(info)
        if it.get("contact"):
            reasons.append(f"unstable reading - contact? ({it['contact']})"); worst = max(worst, 1)
        it["status"] = ("OK", "WARN", "REJECT")[worst]
        it["reasons"] = "; ".join(reasons)
        it["score"] = round(max(s_c, s_m, s_e), 3)
    return {"median_esr": med, "tan_delta_spec": td, "esr_max": emax, "esr_ref": eref, "esr_ref_src": src,
            "esr_ref_120": ref.esr_120(nom, vr) if ref and vr and nom else None,
            "n": len(items), "ok": sum(i["status"] == "OK" for i in items),
            "warn": sum(i["status"] == "WARN" for i in items),
            "reject": sum(i["status"] == "REJECT" for i in items),
            "c_mean": statistics.mean([i["C"] for i in items]) if items else None,
            "c_std": statistics.pstdev([i["C"] for i in items]) if len(items) > 1 else None}


# ---------------------------------------------------------------- plots
DARK = {"bg": "#272727", "ax": "#272727", "fg": "#e8e8e8", "grid": "#3d3d3d", "ok": "#6ccb5f",
        "warn": "#fcb827", "reject": "#ff7b72", "accent": "#57c8ff", "band": "#57c8ff"}
LIGHT = {"bg": "#ffffff", "ax": "#ffffff", "fg": "#222222", "grid": "#dddddd", "ok": "#2e7d32",
         "warn": "#ef8f00", "reject": "#d32f2f", "accent": "#0277bd", "band": "#0277bd"}
TRACE_COLORS = ["#57c8ff", "#ffb74d", "#81c784", "#e57373", "#ba68c8", "#fff176", "#4db6ac",
                "#f06292", "#a1887f", "#90a4ae"]

# severity gradient: very good -> own green; inside limit: light green -> yellow; outside: orange -> red (worst)
SEV_GOOD = "#5bb974"
SEV_IN = ("#a5c96a", "#f2cc4d")
SEV_OUT = ("#f2994a", "#e5534b")
SEV_NA = "#78909c"


def _mix(c1, c2, t):
    t = min(1.0, max(0.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def sev_colors(values, good, limit):
    """Colors for values where bigger = worse. <=good: SEV_GOOD; good..limit: green->yellow;
    >limit: orange..red, the largest value in the list is always red."""
    fin = [v for v in values if v is not None and math.isfinite(v)]
    vmax = max(fin) if fin else 0
    out = []
    for v in values:
        if v is None or not math.isfinite(v):
            out.append(SEV_NA)
        elif v <= good:
            out.append(SEV_GOOD)
        elif v <= limit:
            out.append(_mix(*SEV_IN, (v - good) / max(limit - good, 1e-12)))
        else:
            out.append(_mix(*SEV_OUT, (v - limit) / (vmax - limit) if vmax > limit else 1.0))
    return out


def _style(fig, pal, fs=10):
    fig.set_facecolor(pal["bg"])
    for ax in fig.axes:
        ax.set_facecolor(pal["ax"])
        ax.tick_params(which="both", colors=pal["fg"], labelsize=fs)
        ax.xaxis.get_offset_text().set_color(pal["fg"]); ax.yaxis.get_offset_text().set_color(pal["fg"])
        for s in ax.spines.values():
            s.set_color(pal["grid"])
        ax.title.set_color(pal["fg"])
        ax.xaxis.label.set_color(pal["fg"]); ax.yaxis.label.set_color(pal["fg"])
        ax.grid(True, color=pal["grid"], lw=0.6, alpha=0.8)
        ax.set_axisbelow(True)


def _legend(ax, pal, top=False):
    if top:  # compact: one row above the axes, right of the (left-aligned) title
        ax.legend(fontsize=7.5, labelcolor=pal["fg"], loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=4,
                  frameon=False, borderaxespad=0.0, borderpad=0.0, handlelength=1.6, columnspacing=1.0, handletextpad=0.4)
    else:
        ax.legend(fontsize=8, facecolor=pal["ax"], labelcolor=pal["fg"], edgecolor=pal["grid"], loc="upper right")


def _esr_ylim(ax, esr, lines, pal, fs):
    """Y range follows the bars; reference lines far above are not drawn into the range but listed as
    '↑ name value' at the top left (bars stay readable)."""
    vis = [v for v in esr if v is not None and math.isfinite(v) and v > 0]
    top = max(vis) if vis else 1.0
    ytop = top * 1.3
    for y, _, _ in lines:
        if y <= top * 1.8:
            ytop = max(ytop, y * 1.1)
    ax.set_ylim(0, ytop)
    k = 0
    for y, col, lab in lines:
        if y > ytop:
            ax.annotate(f"↑ {lab}", (0.005, 1.0), xycoords="axes fraction", xytext=(0, -3 - (fs + 4) * k), textcoords="offset points",
                    ha="left", va="top",
                    color=col, fontsize=fs - 0.5, zorder=20,
                    bbox=dict(boxstyle="round,pad=0.15", fc=pal["ax"], ec="none", alpha=0.8))
            k += 1


def draw_batch(fig, items, summary, ev, worst_first=False, pal=DARK, compact=True):
    """3 bar plots (ΔC, ESR, tanδ). Stores hit-test data in fig.hm (items, axes kinds, bars) for hover/click."""
    fig.clear()
    fig.hm = None
    fs = 8.5 if compact else 10
    if not items:
        ax = fig.add_subplot(111); _style(fig, pal)
        ax.set_xticks([]); ax.set_yticks([])
        ax.text(0.5, 0.5, "No measurements yet\nInsert a capacitor and press MEASURE (Space / F5)",
                ha="center", va="center", color=pal["fg"], fontsize=13, transform=ax.transAxes, alpha=0.7)
        return
    its = sorted(items, key=lambda i: -i["score"]) if worst_first else items
    n = len(its)
    slots = max(3, n)
    width = 0.55 if n < 8 else 0.7
    ids = [str(i["id"]) for i in its]
    x = list(range(n))
    a1, a2, a3 = fig.subplots(3, 1, sharex=True)
    tol = ev["tol_pct"]
    tkw = dict(fontsize=fs + 1, loc="left", pad=3, color=pal["fg"]) if compact else {}
    # --- capacitance deviation
    dev = [i["dev"] for i in its]
    col = sev_colors([abs(d) if math.isfinite(d) else None for d in dev], 5.0, tol)
    if ev.get("show_band", True):
        a1.axhspan(-tol, tol, color=pal["band"], alpha=0.08, lw=0)
        a1.axhline(tol, color=pal["band"], ls="--", lw=1); a1.axhline(-tol, color=pal["band"], ls="--", lw=1)
    a1.axhspan(-5, 5, color=SEV_GOOD, alpha=0.06, lw=0)
    b1 = a1.bar(x, [d if math.isfinite(d) else 0 for d in dev], width=width, color=col, edgecolor=pal["fg"], linewidth=0.3)
    round_bars(b1)
    for b, d in zip(b1, dev):
        if math.isfinite(d) and abs(d) > tol:
            b.set_hatch("///"); b.set_edgecolor(pal["reject"]); b.set_linewidth(1.2)
            a1.annotate("OUT", (b.get_x() + b.get_width() / 2, d), ha="center",
                        va="bottom" if d >= 0 else "top", color=pal["reject"], fontsize=fs, fontweight="bold")
    a1.axhline(0, color=pal["fg"], lw=0.8)
    fin = [d for d in dev if math.isfinite(d)] + [tol, -tol]
    span = max(fin) - min(fin)
    a1.set_ylim(min(fin) - 0.18 * span, max(fin) + 0.18 * span)
    a1.set_ylabel("ΔC [%]", fontsize=fs)
    a1.set_title(f"Capacitance deviation from nominal (tolerance ±{tol:g} %)" if any(math.isfinite(d) for d in dev)
                 else "Capacitance deviation - enter Nominal [µF]", **tkw)
    # --- ESR
    esr = [i["ESR"] for i in its]
    med, emax = summary.get("median_esr"), summary.get("esr_ref")
    rn = esr_ref_name(summary.get("esr_ref_src"))
    if emax:
        col2 = sev_colors([i.get("esr_cat") for i in its], ev.get("esr_cat_warn", 1.5), ev.get("esr_cat_reject", 2.5))
    else:
        col2 = sev_colors([i.get("esr_med") for i in its], 1.2, ev["esr_med_reject"])
    b2 = a2.bar(x, esr, width=width, color=col2, edgecolor=pal["fg"], linewidth=0.3)
    round_bars(b2)
    lines = []
    if med:
        a2.axhline(med, color=pal["accent"], lw=1.2, label=f"median {fmt_ohm(med)}")
        mr = med * ev["esr_med_reject"]
        a2.axhline(mr, color=pal["accent"], ls=":", lw=1, label=f"{ev['esr_med_reject']:g}× median")
        lines.append((mr, pal["accent"], f"{ev['esr_med_reject']:g}× median {fmt_ohm(mr)}"))
    if emax:
        ce = emax * ev.get("esr_cat_reject", 2.5)
        a2.axhline(emax, color=pal["warn"], ls="--", lw=1.2, label=f"{rn} {fmt_ohm(emax)}")
        a2.axhline(ce, color=pal["reject"], ls="--", lw=1.2, label=f"{ev.get('esr_cat_reject', 2.5):g}× {"typical" if rn == "typical used" else rn} (reject)")
        lines.append((emax, pal["warn"], f"{rn} {fmt_ohm(emax)}"))
        lines.append((ce, pal["reject"], f"{ev.get('esr_cat_reject', 2.5):g}× {"typical" if rn == "typical used" else rn} {fmt_ohm(ce)}"))
    _esr_ylim(a2, esr, lines, pal, fs)
    _legend(a2, pal, top=compact)
    a2.set_ylabel("ESR [Ω]", fontsize=fs)
    a2.set_title(f"ESR @ {fmt_freq(its[-1].get('f_esr', 0))}" + (f" vs {rn} & batch" if emax else " vs batch (set Rated V for the ESR reference)"), **tkw)
    # --- loss factor (information only)
    if summary.get("tan_delta_spec"):
        rr = [i["ref_ratio"] for i in its]
        b3 = a3.bar(x, rr, width=width, color=sev_colors(rr, ev["ref_warn"], ev["ref_reject"]), edgecolor=pal["fg"], linewidth=0.3)
        round_bars(b3)
        a3.axhline(ev["ref_warn"], color=pal["warn"], ls="--", lw=1, label=f"{ev['ref_warn']:g}× spec (new)")
        a3.axhline(ev["ref_reject"], color=pal["reject"], ls="--", lw=1, label=f"{ev['ref_reject']:g}× spec (end of life)")
        _legend(a3, pal, top=compact)
        a3.set_ylabel("tanδ / spec", fontsize=fs)
        a3.set_title(f"tanδ @ {fmt_freq(its[-1].get('f_c', 100))} vs new-part spec (≤ {summary['tan_delta_spec']:.2f}) — info only", **tkw)
        kind3 = "tan"
    else:
        ds = [i["D"] for i in its]
        md = statistics.median(ds) if ds else 1
        b3 = a3.bar(x, ds, width=width, color=sev_colors([d / md if md else None for d in ds], 1.2, 2.5),
                    edgecolor=pal["fg"], linewidth=0.3)
        round_bars(b3)
        a3.set_ylabel("D = tanδ", fontsize=fs)
        a3.set_title("Loss factor D = tanδ" + (" (spec only for C @100 Hz)" if not tand_freq_ok(its[-1].get("f_c", 100))
                                              else " (set Rated V for spec comparison)"), **tkw)
        kind3 = "D"
    a3.set_xticks(x); a3.set_xticklabels(ids, rotation=90 if n > 30 else 0, fontsize=fs)
    a3.set_xlim(-0.6, slots - 0.4)
    a3.set_xlabel("Capacitor ID" + ("  (worst first)" if worst_first else ""), fontsize=fs)
    _style(fig, pal, fs)
    if compact:
        for ax in (a1, a2, a3):
            ax.yaxis.set_major_locator(__import__("matplotlib.ticker", fromlist=["MaxNLocator"]).MaxNLocator(4))
        fig.tight_layout(pad=0.8, h_pad=0.5)
        try:  # a few px for the right end of the top legends
            fig.subplots_adjust(right=fig.subplotpars.right - 6 / (fig.get_figwidth() * fig.dpi))
        except Exception:
            pass
    else:
        fig.tight_layout()
    for bars in (b1, b2, b3):
        for b in bars:
            b.hm_orig = (b.get_edgecolor(), b.get_linewidth())
    fig.hm = {"items": its, "axes": {a1: "dev", a2: "esr", a3: kind3}, "bars": (b1, b2, b3), "width": width}


# label -> (key, scale)
SWEEP_PARAMS = {"|Z| [Ω]": ("Z", 1), "θ [°]": ("theta", 1), "Cs [µF]": ("Cs", 1e6), "ESR [Ω]": ("ESR", 1),
                "D": ("D", 1), "Q": ("Q", 1), "Ls [H]": ("Ls", 1), "Cp [µF]": ("Cp", 1e6), "Rp [Ω]": ("Rp", 1),
                "X [Ω]": ("X", 1)}
SWEEP_X = {"freq": "Frequency [Hz]", "level": "AC level [V]", "bias": "DC bias [V]", "time": "Time [s]"}


def _hz_axis(ax, pal):
    """Log frequency axis with readable labels: 20Hz 50Hz 100Hz 200Hz 500Hz 1kHz ..."""
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter, LogLocator
    lo, hi = ax.get_xlim()
    ticks = [m * 10 ** e for e in range(0, 7) for m in (1, 2, 5) if lo * 0.999 <= m * 10 ** e <= hi * 1.001]
    if len(ticks) >= 2:
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: fmt_freq(v)))
        ax.xaxis.set_minor_locator(LogLocator(subs=(3, 4, 6, 7, 8, 9)))
        ax.xaxis.set_minor_formatter(NullFormatter())


def draw_sweep(fig, traces, p_top, p_bot, pal=DARK, x_log=True, xkind=None, band_pct=None, ref=None):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.clear()
    a1, a2 = fig.subplots(2, 1, sharex=True)
    xkind = xkind or (traces[-1]["kind"] if traces else "freq")
    if ref and ref.get("points"):
        xs = [p["x"] for p in ref["points"]]
        for ax, pn in ((a1, p_top), (a2, p_bot)):
            key, sc = SWEEP_PARAMS[pn]
            ax.plot(xs, [p.get(key, float("nan")) * sc for p in ref["points"]], "--", color="#bdbdbd", lw=1.6,
                    label=f"REF: {ref.get('name', '')}", zorder=1)
    for k, tr in enumerate(traces):
        c = TRACE_COLORS[k % len(TRACE_COLORS)]
        xs = [p["x"] for p in tr["points"]]
        for ax, pn in ((a1, p_top), (a2, p_bot)):
            key, sc = SWEEP_PARAMS[pn]
            ys = [p.get(key, float("nan")) * sc for p in tr["points"]]
            ax.plot(xs, ys, "-o", color=c, ms=3, lw=1.4, label=tr["name"])
        for m in tr.get("markers", []):
            a1.axvline(m["x"], color=c, ls=":", lw=1)
            a1.annotate(" " + m["label"], (m["x"], 0.97 - 0.07 * (k % 10)), xycoords=("data", "axes fraction"),
                        color=c, fontsize=9, ha="left", va="top")
    if band_pct and traces:
        for ax, pn in ((a1, p_top), (a2, p_bot)):
            key, sc = SWEEP_PARAMS[pn]
            if key not in ("Cs", "Cp"):
                continue
            ys = [p.get(key) for p in traces[-1]["points"] if isinstance(p.get(key), (int, float)) and math.isfinite(p.get(key))]
            if ys:
                m = statistics.median(ys) * sc
                ax.axhspan(m * (1 - band_pct / 100), m * (1 + band_pct / 100), color=pal["band"], alpha=0.12, lw=0,
                           label=f"±{band_pct:g} % of median")
                for k_ in (-1, 1):
                    ax.axhline(m * (1 + k_ * band_pct / 100), color=pal["band"], ls="--", lw=0.8)
                lo, hi = min(min(ys) * sc, m * (1 - band_pct / 100)), max(max(ys) * sc, m * (1 + band_pct / 100))
                ax.set_ylim(lo - 0.12 * (hi - lo), hi + 0.12 * (hi - lo))
    for ax, pn in ((a1, p_top), (a2, p_bot)):
        ax.set_ylabel(pn)
        key, sc = SWEEP_PARAMS[pn]
        ys = [p.get(key) for t in traces for p in t["points"] if isinstance(p.get(key), (int, float)) and math.isfinite(p.get(key))]
        # log Y only when the data really span a decade or more (otherwise ugly 4.97x10^1 labels)
        if key in ("Z", "ESR", "D", "Q", "Rp") and ys and min(ys) > 0 and max(ys) / min(ys) >= 10:
            ax.set_yscale("log")
        else:
            f_ = ax.yaxis.get_major_formatter()
            if hasattr(f_, "set_useOffset"):
                f_.set_useOffset(False)
    xs_all = [p["x"] for t in traces + ([ref] if ref else []) for p in t["points"]]
    if x_log and xkind == "freq" and xs_all and min(xs_all) > 0:  # level / bias / time: always linear
        a2.set_xscale("log")
        a2.set_xlim(min(xs_all) / 1.12, max(xs_all) * 1.12)
        _hz_axis(a2, pal)
    else:
        f_ = a2.xaxis.get_major_formatter()
        if hasattr(f_, "set_useOffset"):
            f_.set_useOffset(False)
    a2.set_xlabel(SWEEP_X[xkind])
    if traces or ref:
        a1.legend(fontsize=8, facecolor=pal["ax"], labelcolor=pal["fg"], edgecolor=pal["grid"], loc="best")
    else:
        a1.text(0.5, 0.5, "Press ▶ Start", ha="center", va="center", color=pal["fg"], transform=a1.transAxes, alpha=0.7)
    _style(fig, pal)
    fig.tight_layout()


def sweep_analysis(points):
    """Self-resonance (θ crosses 0)."""
    out = []
    pts = [p for p in points if math.isfinite(p.get("theta", float("nan")))]
    for a, b in zip(pts, pts[1:]):
        if a["theta"] < 0 <= b["theta"]:
            t = -a["theta"] / (b["theta"] - a["theta"])
            f = a["x"] * (b["x"] / a["x"]) ** t if a["x"] > 0 else a["x"]
            out.append({"x": f, "label": f"SRF {fmt_si(f, 'Hz', 3)}"})
    return out


def ref_compare(tr, ref):
    """Median ratio trace/REF of Cs and ESR over the common x points."""
    if not ref:
        return []
    rp = {round(p["x"], 6): p for p in ref.get("points", [])}
    out = []
    for key, lab in (("Cs", "Cs"), ("ESR", "ESR")):
        rr = [p[key] / rp[round(p["x"], 6)][key] for p in tr["points"] if round(p["x"], 6) in rp
              and math.isfinite(p.get(key, float("nan"))) and math.isfinite(rp[round(p["x"], 6)].get(key, float("nan")))
              and rp[round(p["x"], 6)][key]]
        if rr:
            out.append(f"{lab} vs REF: {(statistics.median(rr) - 1) * 100:+.1f} % (median)")
    return out


def sweep_summary(tr, ref=None):
    pts = [p for p in tr["points"] if math.isfinite(p.get("Z", float("nan")))]
    if not pts:
        return ""
    lines = []
    zmin = min(pts, key=lambda p: p["Z"])
    xu = {"freq": "Hz", "level": "V", "bias": "V", "time": "s"}[tr["kind"]]
    lines.append(f"min |Z| = {fmt_ohm(zmin['Z'])} @ {fmt_si(zmin['x'], xu)}")
    if tr["kind"] == "freq":
        srf = sweep_analysis(pts)
        if srf:
            f0 = srf[0]["x"]
            lines.append(f"SRF ≈ {fmt_si(f0, 'Hz')}")
            low = pts[0]
            if math.isfinite(low.get("Cs", float("nan"))):
                lines.append(f"ESL ≈ {fmt_si(1 / ((2 * math.pi * f0) ** 2 * low['Cs']), 'H')}")
        else:
            ind = [p for p in pts if p["theta"] > 0]
            if ind:
                lines.append(f"ESL ≈ {fmt_si(ind[-1]['Ls'], 'H')} @ {fmt_si(ind[-1]['x'], 'Hz')}")
            else:
                lines.append("SRF above sweep range")
        for fx in (pts[0]["x"], 100, 1000, 10000):
            p = min(pts, key=lambda q: abs(math.log(q["x"] / fx)))
            if abs(p["x"] / fx - 1) < 0.05 and math.isfinite(p.get("Cs", float("nan"))):
                lines.append(f"Cs @ {fmt_si(p['x'], 'Hz')} = {fmt_uF(p['Cs'])}")
        e = min(pts, key=lambda p: p.get("ESR", float("inf")))
        lines.append(f"min ESR = {fmt_ohm(e['ESR'])} @ {fmt_si(e['x'], 'Hz')}")
    else:
        c = [p["Cs"] for p in pts if math.isfinite(p.get("Cs", float("nan")))]
        if len(c) > 1:
            lines.append(f"ΔCs over sweep: {(c[-1] / c[0] - 1) * 100:+.2f}%")
    if tr["kind"] == "freq":
        from hm8118_analysis import fit_rlc
        ft = fit_rlc(pts)
        if ft:
            lines.append(f"Fit Rs-C-ESL (±{ft['err_pct']:.0f} %):")
            lines.append(f" Rs {fmt_ohm(ft['Rs'])}  C {fmt_uF(ft['C'], 4)}")
            lines.append(f" ESL {fmt_si(ft['L'], 'H', 3)}" if ft["L"] else " ESL not visible in this range")
    e = [p["ESR"] for p in pts]
    lines.append(f"ESR: {fmt_ohm(e[0])} → {fmt_ohm(e[-1])}")
    if ref is not None and ref is not tr:
        lines += ref_compare(tr, ref)
    return "\n".join(lines)


def fig_png_b64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, facecolor=fig.get_facecolor())
    return base64.b64encode(buf.getvalue()).decode()


def render_png(draw, *args, size=(11, 8)):
    from matplotlib.figure import Figure
    fig = Figure(figsize=size)
    draw(fig, *args, pal=LIGHT)
    return fig_png_b64(fig)


# ---------------------------------------------------------------- report
REPORT_CSS = """
body{font-family:Segoe UI,Arial,sans-serif;margin:24px auto;max-width:1150px;color:#222;background:#fafafa}
h1{margin:0 0 4px}h2{border-bottom:2px solid #0277bd;padding-bottom:4px;margin-top:32px}
.meta{color:#666;font-size:13px}.cards{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}
.card{background:#fff;border-radius:8px;padding:10px 16px;box-shadow:0 1px 3px #0002;min-width:120px}
.card b{display:block;font-size:22px}.ok b{color:#2e7d32}.warn b{color:#ef8f00}.reject b{color:#d32f2f}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px;box-shadow:0 1px 3px #0002}
th,td{padding:6px 8px;border-bottom:1px solid #eee;text-align:right}th{background:#263238;color:#fff;position:sticky;top:0}
td:first-child,th:first-child,td.l{text-align:left}tr.REJECT{background:#ffebee}tr.WARN{background:#fff8e1}
.badge{padding:2px 8px;border-radius:10px;color:#fff;font-weight:600;font-size:12px}
.b-OK{background:#2e7d32}.b-WARN{background:#ef8f00}.b-REJECT{background:#d32f2f}
img{max-width:100%;background:#fff;border-radius:8px;box-shadow:0 1px 3px #0002}
pre{background:#fff;padding:10px;border-radius:6px}
.small{width:auto}.small td,.small th{padding:2px 10px}
@media print{.plist{break-before:page}body{background:#fff}.card,table,img{box-shadow:none}}
"""


def build_report(session, ref=None):
    import hm8118_analysis as A
    e = lambda x: html.escape("" if x is None else str(x))
    r2 = lambda v: "%.2f" % v if v else "—"
    dv = lambda v: f"{v:+.1f}" if v is not None and math.isfinite(v) else "—"
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>HM8118 report {now}</title>"
             f"<style>{REPORT_CSS}</style></head><body>",
             f"<h1>HM8118 measurement report</h1><div class='meta'>{now} · app v{APP_VERSION} · instrument: {e(session.get('idn') or '—')}"
             f"{' · open/short cal: ' + e(session.get('cal_date')) if session.get('cal_date') else ''}</div>"]
    ev = session["eval"]
    for b in session.get("batches", []):
        if not b["items"]:
            continue
        s = evaluate(b["items"], b, ev, ref)
        parts.append(f"<h2>Batch: {e(b['name'])}</h2><div class='meta'>Nominal {fmt_uF(b['nominal'])}"
                     f"{', ' + str(b['v_rated']) + ' V' if b.get('v_rated') else ''} · C @ {fmt_si(b['f_c'], 'Hz')}"
                     f" · ESR @ {fmt_si(b['f_esr'], 'Hz')} · tolerance ±{ev['tol_pct']:g}%"
                     f" · type: {'low-ESR' if ev.get('cap_type') == 'low_esr' else 'general purpose'}</div>")
        parts.append("<div class='cards'>" + "".join(
            f"<div class='card {c}'><b>{v}</b>{t}</div>" for c, v, t in (
                ("", s["n"], "measured"), ("ok", s["ok"], "OK"), ("warn", s["warn"], "WARN"),
                ("reject", s["reject"], "REJECT"),
                ("", fmt_uF(s["c_mean"]), "mean C"),
                ("", fmt_ohm(s["median_esr"]), "median ESR"),
                ("", fmt_ohm(s["esr_max"]), f"new-part ESR limit @{fmt_freq(b['f_esr'])}"),
                ("", fmt_ohm(s["esr_ref"]), f"ESR ref ({esr_ref_name(s['esr_ref_src'])})"),
                ("", f"{s['tan_delta_spec']:.2f}" if s["tan_delta_spec"] else "—", "tanδ spec (new part, info only)"))) + "</div>")
        parts.append(f"<img src='data:image/png;base64,{render_png(lambda fig, *a, pal: draw_batch(fig, *a, pal=pal, compact=False), b['items'], s, ev, False, size=(11, 9))}'>")
        st = A.batch_stats(b["items"], ev)
        parts.append(f"<img src='data:image/png;base64,{render_png(A.draw_histogram, b['items'], s, ev, size=(11, 4))}'>")
        parts.append("<h3>Statistics</h3><table><tr><th></th><th>n</th><th>min</th><th>median</th><th>mean</th><th>max</th><th>σ</th></tr>" + "".join(
            f"<tr><td>{t}</td><td>{q['n']}</td>" + "".join(f"<td>{fm(q[k])}</td>" for k in ("min", "median", "mean", "max", "std")) + "</tr>"
            for t, q, fm in (("C", st["C"], fmt_uF), ("ESR", st["ESR"], fmt_ohm)) if q["n"]) + "</table>"
            + (f"<div class='meta'>Cpk of C for ±{ev['tol_pct']:g} %: {st['cpk']:.2f}</div>" if st["cpk"] is not None else ""))
        parts.append("<h3>Results (measurement order)</h3><table><tr><th>ID</th><th>Status</th><th>C [µF]</th><th>ΔC %</th>"
                     "<th>D @f<sub>C</sub></th><th>tanδ/spec</th><th>ESR [Ω]</th><th>ESR/ref</th><th>ESR/median</th>"
                     "<th>|Z| @f<sub>ESR</sub> [Ω]</th><th>Score</th><th>Bin</th><th class='l'>Reasons</th><th class='l'>Note</th></tr>")
        for it in b["items"]:
            parts.append(
                f"<tr class='{it['status']}'><td>{e(str(it['id']))}</td><td><span class='badge b-{it['status']}'>{it['status']}</span></td>"
                f"<td>{fmt_uF(it['C'], unit=False)}</td><td>{dv(it['dev'])}</td><td>{fmt_D(it['D'])}</td>"
                f"<td>{'<b>' + r2(it.get('ref_ratio')) + ' ⓘ</b>' if it.get('info') else r2(it.get('ref_ratio'))}</td><td>{fmt_ohm(it['ESR'])}</td><td>{r2(it.get('esr_cat'))}</td>"
                f"<td>{r2(it.get('esr_med'))}</td><td>{fmt_ohm(it.get('Z_esr'))}</td>"
                f"<td>{it['score']:.2f}</td><td>{e(A.bin_of(it, session.get('bins')))}</td><td class='l'>{e(reasons_text(it))}</td><td class='l'>{e(it.get('note', ''))}</td></tr>")
        parts.append("</table>")
        parts.append(f"<h3 class='plist'>Print list: {e(b['name'])}</h3><table class='small'><tr><th>ID</th><th>Bin</th><th>Status</th><th>C</th><th>ESR</th><th class='l'>Note</th><th>☐</th></tr>"
                     + "".join(f"<tr><td>{e(it['id'])}</td><td>{e(A.bin_of(it, session.get('bins')))}</td><td>{it['status']}</td><td>{fmt_uF(it['C'], 4)}</td>"
                               f"<td>{fmt_ohm(it['ESR'], digits=4)}</td><td class='l'>{e(it.get('note', ''))}</td><td>☐</td></tr>" for it in b["items"]) + "</table>")
    traces = session.get("traces", [])
    if traces:
        parts.append("<h2>Sweeps</h2>")
        kinds = []
        for t in traces:
            if t["kind"] not in kinds:
                kinds.append(t["kind"])
        for k in kinds:
            tk = [t for t in traces if t["kind"] == k]
            for t in tk:
                t["markers"] = sweep_analysis(t["points"]) if k == "freq" else []
            pair = ("|Z| [Ω]", "θ [°]") if k == "freq" else ("Cs [µF]", "ESR [Ω]")
            band = 1.0 if k == "level" else None
            parts.append(f"<h3>{e(SWEEP_X[k])}</h3><img src='data:image/png;base64,"
                         f"{render_png(lambda fig, *a, pal: draw_sweep(fig, *a, pal=pal, band_pct=band), tk, *pair, size=(11, 7))}'>")
            if k == "freq":
                parts.append(f"<img src='data:image/png;base64,{render_png(draw_sweep, tk, 'Cs [µF]', 'ESR [Ω]', size=(11, 7))}'>")
            parts.append("<table><tr><th>Trace</th><th class='l'>Summary</th></tr>" + "".join(
                f"<tr><td>{e(t['name'])}</td><td class='l'><pre>{e(sweep_summary(t))}</pre></td></tr>" for t in tk) + "</table>")
    rlc = session.get("rlc", [])
    if rlc:
        parts.append("<h2>C / ESR meter readings</h2><table><tr><th>Time</th><th>f (C / ESR)</th><th>C [µF]</th><th>ESR [Ω]</th>"
                     "<th>D</th><th>|Z| [Ω]</th><th>θ [°]</th><th class='l'>Note</th></tr>")
        for r in rlc:
            if "C" in r:
                fe = r.get("f_esr", r["f"])
                fs = fmt_freq(r["f"]) + (f" / {fmt_freq(fe)}" if fe != r["f"] else "")
                parts.append(f"<tr><td>{e(r['t'])}</td><td>{fs}</td><td>{fmt_uF(r['C'], unit=False)}</td>"
                             f"<td>{fmt_ohm(r['ESR'])}</td><td>{fmt_D(r['D'])}</td><td>{fmt_ohm(r['Z'])}</td>"
                             f"<td>{r['theta']:.2f}</td><td class='l'>{e(r.get('note', ''))}</td></tr>")
            else:  # old sessions
                parts.append(f"<tr><td>{e(r.get('t'))}</td><td>{fmt_si(r.get('f'), 'Hz')}</td><td colspan='5' class='l'>"
                             f"{e(r.get('a'))} {e(r.get('b'))}</td><td class='l'>{e(r.get('note', ''))}</td></tr>")
        parts.append("</table>")
    if ref:
        parts.append(f"<h2>Reference</h2><div class='meta'>{e(ref.data.get('source', ''))}<br>{e(ref.data.get('note', ''))}"
                     f"<br>{e(ref.data.get('esr_100kHz_source', ''))}<br>{e(ref.data.get('general_purpose_note', ''))}"
                     f"<br>{e(ref.data.get('small_c_note', ''))}<br>{e(ref.data.get('hf_freq_note', ''))}<br>{e(ref.data.get('used_note', ''))}</div>")
    parts.append(f"<p class='meta' style='margin-top:30px'>Generated by HM8118 capacitor tester v{APP_VERSION} · author: {e(APP_AUTHOR)}</p>")
    parts.append("</body></html>")
    return "\n".join(parts)
