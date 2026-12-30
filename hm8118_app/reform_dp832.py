"""Reforming of electrolytic capacitors with a Rigol DP832A (v0.11 / v0.12).

Stepped profile: voltage rises by dv at a current limit; the next step starts when the current has dropped below
i_step; at the target voltage it is held for hold_min. NOT a standard procedure (JIS C 5101-4 / IEC 60384-4 only
gave the idea of applying rated voltage before a measurement).
SCPI source: Rigol DP800 Programming Guide (:APPLy, :OUTPut, :MEASure:ALL?, :OUTPut:OVP/OCP).
The output is switched off on Stop, error, timeout and when the window is closed."""
import sys, csv, datetime, json, math, os, threading, time

HERE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "reform_config.json")
V_MAX = {"CH1": 30.0, "CH2": 30.0, "CH3": 5.0}

# key, label, default, min, max, description
FIELDS = (
    ("dv", "Voltage step [V]", 1.0, 0.1, 10.0, "Voltage added per step"),
    ("i_lim_ma", "Current limit [mA]", 5.0, 1.0, 100.0, "Charging current of every step"),
    ("i_step_ma", "Next step below [mA]", 0.5, 0.1, 50.0, "The current must fall below this value"),
    ("hold_min", "Hold at target [min]", 5.0, 0.0, 120.0, "Time at the target voltage"),
    ("stall_min", "Abort step after [min]", 10.0, 0.1, 60.0, "No progress: short or high leakage"),
    ("total_min", "Total limit [min]", 90.0, 1.0, 600.0, "The whole run ends at the latest here"),
)
DEFAULTS = dict({k: d for k, _, d, _, _, _ in FIELDS}, resource="", channel="CH1", simulator=False)

DISCHARGE_TEXT = ("The capacitor is still CHARGED – the DP832A does not discharge it.\n\n"
                  "1. Disconnect it from the power supply.\n2. Discharge it through 100 Ω – 1 kΩ.\n"
                  "3. Check with a voltmeter that it is below 0.1 V.\n\nOnly then connect it to the HM8118.")


def load_cfg():
    d = dict(DEFAULTS)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            d.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return d


def save_cfg(d):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump({k: d[k] for k in DEFAULTS if k in d}, f, indent=2)
    except OSError:
        pass


class ReformError(Exception):
    """Text is meant for the user."""


def check_params(p, target, rated=None):
    """Raises ReformError with a clear text when a value is not allowed."""
    ch = p.get("channel")
    if ch not in V_MAX:
        raise ReformError("Select channel CH1, CH2 or CH3")
    if not (isinstance(target, (int, float)) and math.isfinite(target) and target > 0):
        raise ReformError("Enter the target voltage")
    if target > V_MAX[ch]:
        raise ReformError(f"{ch} delivers max {V_MAX[ch]:g} V – lower the target voltage (no series mode)")
    if rated and target > rated * 1.0001:
        raise ReformError(f"Target is above the rated voltage ({rated:g} V) – lower it")
    for k, lab, _, lo, hi, _ in FIELDS:
        if not (math.isfinite(p[k]) and lo <= p[k] <= hi):
            raise ReformError(f"{lab}: allowed {lo:g} to {hi:g}")
    if p["i_step_ma"] >= p["i_lim_ma"]:
        raise ReformError("'Next step below' must be smaller than the current limit")


def leakage_limit_uA(c_uF, v):
    """Guide value 0.01 x C[uF] x V, at least 3 uA. Not verified against a standard."""
    return max(3.0, 0.01 * c_uF * v)


# ---------------------------------------------------------------- power supply
class DP832:
    def __init__(self, resource=""):
        try:
            import pyvisa
        except ImportError:
            raise ReformError("Python package 'pyvisa' is missing – run setup_venv.bat again")
        self.dev, err = None, None
        for backend in ("", "@py"):  # NI-VISA / UltraSigma first, then pyvisa-py
            rm = None
            try:
                rm = pyvisa.ResourceManager(backend)
                res = resource or next((r for r in rm.list_resources("?*INSTR") if "DP8" in r.upper()), None)
                if not res:
                    continue
                self.dev = rm.open_resource(res)
                self.dev.timeout = 3000
                self.dev.read_termination = self.dev.write_termination = "\n"
                self.idn, self.resource = self.query("*IDN?"), res
                if "DP8" not in self.idn.upper():
                    raise ReformError(f"This is not a DP800 power supply: {self.idn[:40]}")
                return
            except ReformError:
                self.close(); raise
            except Exception as e:  # noqa - try the next backend
                err = e; self.close()
        raise ReformError("DP832A not found – check USB and power, or select the VISA resource in Setup" + (f"  ({type(err).__name__})" if err else ""))

    def write(self, s):
        self.dev.write(s)

    def query(self, s):
        return self.dev.query(s).strip()

    def close(self):
        try:
            if self.dev is not None:
                self.dev.close()
        except Exception:
            pass
        self.dev = None

    # --- shared with the simulator
    def prepare(self, ch, target, i_lim):
        """Output off, 0 V, limits; the setting is read back before the output is switched on."""
        self.write(f":OUTP {ch},OFF")
        self.set_v(ch, 0.0, i_lim)
        self.write(f":OUTP:OVP:VAL {ch},{min(target * 1.05 + 0.5, V_MAX[ch] * 1.1):.3f}")
        self.write(f":OUTP:OVP {ch},ON")
        self.write(f":OUTP:OCP:VAL {ch},{max(2 * i_lim, 0.02):.4f}")
        self.write(f":OUTP:OCP {ch},ON")
        v, i = (float(self.query(f":APPL? {ch},{q}")) for q in ("VOLT", "CURR"))
        if v > 0.05 or i > i_lim * 1.2 + 1e-3:
            raise ReformError("The power supply did not accept the settings – check its remote / lock state")

    def set_v(self, ch, v, i):
        self.write(f":APPL {ch},{v:.3f},{i:.4f}")

    def on(self, ch):
        self.write(f":OUTP {ch},ON")

    def measure(self, ch):
        a = self.query(f":MEAS:ALL? {ch}").split(",")
        return float(a[0]), float(a[1])

    def is_on(self, ch):
        return self.query(f":OUTP? {ch}").upper() in ("ON", "1")

    def off(self, ch):
        """Switch off and verify. Raises when the output cannot be confirmed as off."""
        err = None
        for _ in range(3):
            try:
                self.write(f":OUTP {ch},OFF")
                if not self.is_on(ch):
                    return
            except Exception as e:  # noqa
                err = e
            time.sleep(0.1)
        raise ReformError("OUTPUT MAY STILL BE ON – switch it off on the power supply now") from err


class SimDP832(DP832):
    """Simulated supply + capacitor. Time runs 'speed' times faster than the clock that the caller sees."""

    def __init__(self, c_uF=470.0, clock=time.monotonic, leak_uA=20.0, short=False):
        self.idn, self.resource = "RIGOL TECHNOLOGIES,DP832A,SIM", "SIM"
        self.c, self.leak, self.short, self.clock = c_uF * 1e-6, leak_uA * 1e-6, short, clock
        self.v = self.vs = self.il = self.i = 0.0
        self.out, self.t, self.log, self.fail = False, clock(), [], False

    def close(self):
        pass

    def _run(self):
        t = self.clock(); dt, self.t = t - self.t, t
        if not self.out:
            self.i = 0.0; return
        if self.short:
            self.v, self.i = 0.0, self.il; return
        need = self.c * (self.vs - self.v)
        q = self.il * dt
        if need > q:
            self.v += q / self.c; self.i = self.il
        else:
            self.v = max(self.v, self.vs)
            self.i = self.leak * (1 + 4 * math.exp(-self.t / 600)) * self.v / 25

    def write(self, s):
        if self.fail:
            raise OSError("USB error (simulated)")
        self._run(); self.log.append(s)
        cmd, _, arg = s.partition(" ")
        a = arg.split(",")
        if cmd == ":APPL":
            self.vs, self.il = float(a[1]), float(a[2])
        elif cmd == ":OUTP":
            self.out = a[1] == "ON"

    def query(self, s):
        if self.fail:
            raise OSError("USB error (simulated)")
        self._run()
        if s.startswith(":MEAS"):
            return f"{self.v:.4f},{self.i:.4f},{self.v * self.i:.3f}"
        if s.startswith(":APPL?"):
            return f"{self.vs if s.endswith('VOLT') else self.il:.4f}"
        if s.startswith(":OUTP?"):
            return "ON" if self.out else "OFF"
        return self.idn


# ---------------------------------------------------------------- profile
def run_profile(psu, p, target, c_uF, on_sample=lambda *a: None, stop=None, clock=time.monotonic, sleep=time.sleep,
                csv_path=None, dt=0.5):
    """Runs the whole profile. Returns {"result": done/stopped/stall/timeout, "v", "i", "limit_uA", "text"}.
    The output is always switched off at the end; exceptions of the supply are passed on after that."""
    stop = stop or threading.Event()
    ch, ilim, istep = p["channel"], p["i_lim_ma"] / 1e3, p["i_step_ma"] / 1e3
    f = open(csv_path, "w", encoding="utf-8-sig", newline="") if csv_path else None
    out = csv.writer(f, delimiter=";") if f else None
    res, v, i, touched = None, 0.0, 0.0, False
    try:
        if out:
            out.writerow(["time [s]", "phase", "V set [V]", "V [V]", "I [A]"])
        touched = True
        psu.prepare(ch, target, ilim)
        t0 = clock()
        vset = min(p["dv"], target)
        psu.set_v(ch, vset, ilim); psu.on(ch)
        t_step, hold0 = clock(), None
        while res is None:
            sleep(dt)
            v, i = psu.measure(ch)
            now = clock()
            phase = "hold" if hold0 is not None else "step"
            on_sample(now - t0, phase, vset, v, i)
            if out:
                out.writerow([f"{now - t0:.1f}", phase, f"{vset:.3f}", f"{v:.4f}", f"{i:.5f}"]); f.flush()
            settled = i < istep and abs(v - vset) <= max(0.1, 0.02 * vset)
            if stop.is_set():
                res = "stopped"
            elif now - t0 > p["total_min"] * 60:
                res = "timeout"
            elif hold0 is not None:
                if v < 0.9 * vset:
                    res = "stall"
                elif now - hold0 >= p["hold_min"] * 60:
                    res = "done"
            elif settled and now - t_step >= 1.0:
                if vset >= target - 1e-9:
                    hold0 = now
                else:
                    vset = min(target, vset + p["dv"]); psu.set_v(ch, vset, ilim); t_step = now
            elif now - t_step > p["stall_min"] * 60:
                res = "stall"
    finally:
        try:
            if touched:
                psu.off(ch)
        finally:
            if f:
                f.close()
    lim = leakage_limit_uA(c_uF, target) if c_uF else None
    text = {"stopped": f"Stopped at {v:.1f} V",
            "timeout": f"Total time limit reached at {v:.1f} V – increase the limit or discard the part",
            "stall": f"No progress at {vset:.1f} V ({i * 1e3:.2f} mA) – short circuit or high leakage"}.get(res)
    if res == "done":
        text = f"Finished at {v:.1f} V, final current {i * 1e6:.0f} µA"
        if lim:
            text += (f" ≤ guide value {lim:.0f} µA" if i * 1e6 <= lim else f" > guide value {lim:.0f} µA") + " (indication only)"
    return {"result": res, "v": v, "i": i, "limit_uA": lim, "text": text}


def csv_name(c_uF, v):
    return f"reform_{c_uF or 0:g}uF_{v:g}V_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv"
