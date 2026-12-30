"""
kline_core.py - K-line przez kabel KKL (VAG-COM 409.1, CH340/FTDI): ISO 9141-2 (5 baud, 10400), protokol Hondy (tylko odczyt),
emulator komend ELM327, symulator ECU, profil ECU P2E / P2P, mapa pamieci Hondy, testy i podsluch linii.
Protokol Hondy: inicjalizacja ISO + ramka AF z testerem F5, potem odczyty 20 05 adres ile suma (najwyzej 16 B w jednej stronie).
Kasowanie kodow (tryb 04) tylko po potwierdzeniu w oknie programu.
"""
import math, time

class LinkLost(OSError):
    """adapter/kabel przestal odpowiadac albo port zniknal (Bluetooth, odpiety USB)."""


class Aborted(Exception):
    """uzytkownik nacisnal Stop w trakcie dlugiego czekania (inicjalizacja, brak odpowiedzi)."""

# ------------------------------------------------------------------ helpers
def hx(b, spaces=True):
    return (" " if spaces else "").join(f"{x:02X}" for x in b)

def wait_ms(ms):
    end = time.perf_counter() + ms / 1000.0
    if ms > 20:
        time.sleep((ms - 16) / 1000.0)
    while time.perf_counter() < end:
        pass

def parse_hex(s):
    s = s.replace(" ", "").replace(",", "")
    if len(s) % 2 or not s or any(c not in "0123456789abcdefABCDEF" for c in s):
        return None
    return bytes.fromhex(s)

# ------------------------------------------------------------------ port detection
def list_ports_scored(kind="KKL"):
    """Return [(score, device, description)] sorted best first.
    KKL: CH340 (1A86) / FTDI (0403). ELM: Bluetooth SPP outgoing COM (non-zero MAC in hwid) or USB ELM."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        desc = f"{p.description} [{p.hwid}]"
        d = desc.upper(); score = 0
        if p.vid == 0x1A86 or "CH340" in d or "CH341" in d:
            score = 100
        elif p.vid == 0x0403 or "FTDI" in d:
            score = 90
        elif "USB" in d and "SERIAL" in d:
            score = 50
        elif "USB" in d:
            score = 30
        bt = "BLUETOOTH" in d or "BTHENUM" in d
        if kind == "KKL":
            score = 1 if bt else score
        else:
            if bt:
                score = 100 if ("000000000000" not in d and "_C0000" in d.replace("_C0000000", "_C0000")) else 70
                if "000000000000" in d:
                    score = 10          # incoming BT port, not usable for ELM
            elif p.vid == 0x1A86:
                score = 40              # may be USB ELM or KKL
        out.append((score, p.device, ("[BT] " if bt else "") + desc))
    return sorted(out, key=lambda x: -x[0])

# ------------------------------------------------------------------ simulator
class SimSerial:
    """ISO 9141-2 ECU simulator behaving like a KKL cable (echo).
    Protokol Hondy po ramce AF z naglowkiem 68 6A F5 (jak prawdziwe ECU w logach z 27.12.2026).
    Inicjalizacja 5 baud dziala tylko na adres 0x33. Reszta zachowan Hondy (F1, bez AF, dodatkowe 00) to
    ZALOZENIA symulatora, nie fakty o ECU."""
    SUPPORTED = [0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x11, 0x13, 0x14, 0x15, 0x1C]

    def __init__(self):
        self.baudrate = 10400; self.timeout = 0.005; self.port = "SIM"
        self._brk = False; self._brk_start = 0.0; self._seq_start = 0.0; self._last_rel = 0.0
        self.rx = bytearray(); self.pending = []; self.tx = bytearray()
        self.state = "idle"; self.t0 = time.time(); self.honda = False; self.init_addr = 0x33; sim_reset()
        self.accept_af_idle = True                           # ramka AF bez inicjalizacji (tak dziala P2P z hon-diy-data)

    @property
    def break_condition(self):
        return self._brk

    @break_condition.setter
    def break_condition(self, v):
        now = time.perf_counter()
        if v and not self._brk:
            self._brk_start = now; self.tx.clear()          # v4: init zaczyna nowa sesje, smieci w buforze kasowane
            if self.state == "session":
                self.state = "idle"
            if now - self._last_rel > 0.5:
                self._seq_start = now
        if not v and self._brk:
            dur = now - self._brk_start
            if 0.015 < dur < 0.040:
                self.state = "fastinit"
            elif now - self._seq_start > 1.2:
                self.honda = False
                if self.init_addr == 0x33:                 # inny adres inicjalizacji = cisza
                    self._queue(0.32, bytes([0x55, 0x08, 0x08])); self.state = "wait_kb2"
            self._last_rel = now
        self._brk = v

    def _queue(self, delay, data):
        self.pending.append((time.perf_counter() + delay, bytes(data)))

    def _pump(self):
        now = time.perf_counter(); keep = []
        for t, d in self.pending:
            if t <= now:
                self.rx += d
            else:
                keep.append((t, d))
        self.pending = keep

    @property
    def in_waiting(self):
        self._pump(); return len(self.rx)

    def read(self, n=1):
        self._pump()
        if not self.rx:
            time.sleep(self.timeout); self._pump()
        out = bytes(self.rx[:n]); del self.rx[:n]; return out

    def reset_input_buffer(self):
        self._pump(); self.rx.clear()

    def flush(self):
        pass

    def write(self, data):
        self.rx += data
        now = time.perf_counter()                            # sesja wygasa po 5 s ciszy (P3max)
        if self.state == "session" and now - getattr(self, "_last_w", now) > 5.0:
            self.state = "idle"; self.honda = False; self.tx.clear()
        self._last_w = now
        if self.state == "wait_kb2" and data == bytes([0xF7]):
            self._queue(0.03, bytes([0xCC])); self.state = "session"; return len(data)
        if self.state == "idle" and self.baudrate == 10400 and self.accept_af_idle:
            self.tx += data
            if bytes(self.tx).endswith(bytes.fromhex("686AF5AFBFB3B2C1DBB3E9")):
                self.tx.clear(); self.state = "session"; self.honda = True
                fr = bytes([0x48, 0x6B, 0x10, 0xEF]); self._queue(0.03, fr + bytes([sum(fr) & 0xFF]))
            return len(data)
        if self.state != "session" or self.baudrate != 10400:
            return len(data)
        self.tx += data
        while self.tx:
            while self.tx and self.tx[0] not in (0x68, 0x20):    # resynchronizacja (np. echo 55 AA, dodatkowe 00)
                del self.tx[:1]
            if self.tx[:1] == b"\x20":                        # ramka Hondy 20 05 adres ile suma
                if len(self.tx) < 5:
                    break
                fr = bytes(self.tx[:5]); del self.tx[:5]
                if self.honda and sum(fr) & 0xFF == 0 and fr[1] == 0x05:
                    self._honda_answer(fr[2], fr[3])
                continue
            if len(self.tx) < 5:
                break
            for L in range(5, min(len(self.tx), 12) + 1):
                if sum(self.tx[:L - 1]) & 0xFF == self.tx[L - 1]:
                    if self.tx[:3] == bytes([0x68, 0x6A, 0xF1]):
                        if not self.honda:                     # OBD w trybie Hondy milczy (log KKL 27.12, test [A])
                            self._answer(bytes(self.tx[3:L - 1]))
                    elif self.tx[:4] == bytes([0x68, 0x6A, 0xF5, 0xAF]):   # wejscie w tryb Hondy
                        self.honda = True
                        fr = bytes([0x48, 0x6B, 0x10, 0xEF]); self._queue(0.03, fr + bytes([sum(fr) & 0xFF]))
                    del self.tx[:L]; break                # ramka z innym naglowkiem (np. 6810F1) - ECU milczy
            else:
                if len(self.tx) >= 12:
                    del self.tx[:1]; continue
                break
        return len(data)

    def _honda_answer(self, addr, n):
        if n == 0 or n > 0x10 or (addr & 0x0F) + n > 0x10:   # najwyzej 16 B i w jednej stronie (benchmark 27.12)
            return
        mem = sim_honda_mem(time.time() - self.t0)
        fr = bytes([0x00, n + 3]) + bytes(mem[addr:addr + n]); fr += bytes([(0x100 - sum(fr)) & 0xFF])
        self._queue(0.02, fr)

    def _answer(self, req):
        resp = sim_ecu(req, time.time() - self.t0)
        if resp:
            fr = bytes([0x48, 0x6B, 0x10]) + resp
            self._queue(0.03, fr + bytes([sum(fr) & 0xFF]))

    def close(self):
        pass

SIM_FAULT = [False]         # "symuluj blad": kod wraca przy kazdym polaczeniu z symulatorem
SIM_DTC = []                # 5.15: kody tylko po wlaczeniu "symuluj blad" (P0133 + MIL); kasuje je tryb 04
SIM_SUPPORTED = [0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x11, 0x13, 0x14, 0x15, 0x1C]

SIM_DRIVE = None            # None = zwykla jazda (cykl nizej); "dyno" / "accel" / "coast" = jazda z fizyki auta do pomiarow
# 5.11: silnik zgaszony przez pierwsze SIM_ENGINE_OFF_S sekund (Ustawienia -> symulator). W tym czasie: RPM 0, predkosc 0,
# MAP = cisnienie atmosferyczne, a pedal gazu wciskany cyklicznie (3 s w podlodze co 8 s) - test odczytu MAP, kalibracji
# przepustnicy i startu Dojazdu bez auta. 0 = silnik pracuje od poczatku (jak dotad).
SIM_ENGINE_OFF_S = 0.0
SIM_BARO_KPA = 98           # 5.15: jak w aucie 28.12 (POMIAR)
SIM_TPS = (10.98, 92.2)     # zamknieta, pelna (POMIAR 28.12)
SIM_WARM = False            # True = start z rozgrzanym silnikiem
SIM_LOG = ""                # sciezka CSV: symulator odtwarza ten log zamiast jazdy
SIM_GRADE = 0.01            # nachylenie drogi w "dyno" / "coast": +1 % w jedna strone, -1 % w druga


def sim_reset():
    """Nowe polaczenie z symulatorem."""
    SIM_DTC[:] = [0x0133] if SIM_FAULT[0] else []


def sim_engine_off(t):
    """(silnik_zgaszony, TPS %) w chwili t symulatora."""
    if SIM_ENGINE_OFF_S and t < SIM_ENGINE_OFF_S:
        return True, (SIM_TPS[1] if 3.0 <= t % 8.0 < 6.0 else SIM_TPS[0])
    return False, None
_drive = {}


def sim_drive(mode, t):
    """Jazda symulowana: moc silnika z power_calc przy MAP 96 kPa, masa i opory z Ustawien. Zwraca (rpm, km/h, TPS %, MAP kPa).
    'dyno': 2. bieg, 2000 -> 6000 rpm z pelnym gazem, na zmiane pod gorke i z gorki (SIM_GRADE); 'accel': ruszanie, biegi 1-3,
    do 110 km/h, hamowanie; 'coast': wybieg na luzie 95 -> 45 km/h, na zmiane w obie strony."""
    import power_calc as P
    C = P.CFG; key = (mode, C["car_mass"], C["car_cda"], C["car_crr"], C["drive_loss"], C["ve_scale"], P.WHEEL_K, tuple(P.GEARS), SIM_GRADE)
    if key not in _drive:
        m = C["car_mass"]; dt = 0.02; L = []; lo, hi = SIM_TPS
        res = lambda v, gr: m * 9.81 * (C["car_crr"] + gr) + 0.5 * P.CFG_RHO * C["car_cda"] * v * v
        def acc(v, rpm, g, gr=0.0):
            r = P.WHEEL_K / P.GEARS[g - 1]; e = P.estimate(rpm, 96, 15, None, 0, 4, False, True, SIM_BARO_KPA)
            return (e["ps"] * 735.5 * (1 - C["drive_loss"] / 100) / max(v, 1.0) - res(v, gr)) / (m * (1.03 + 0.0016 * r * r))
        if mode == "dyno":
            k = P.GEARS[1]
            for gr in (SIM_GRADE, -SIM_GRADE):
                v = 2000 * k / 3600; L += [(2000, v, 20.0, 45)] * int(4 / dt)
                while v * 3600 / k < 6050:
                    rpm = v * 3600 / k; L.append((rpm, v, hi, 96)); v += acc(v, rpm, 2, gr) * dt
                while v * 3600 / k > 2000:
                    L.append((v * 3600 / k, v, lo, 20)); v -= 2.2 * dt
        elif mode == "coast":
            for gr in (SIM_GRADE, -SIM_GRADE):
                v = 95 / 3.6; L += [(95 / P.GEARS[4] * 1000, v, 20.0, 42)] * int(3 / dt)
                while v > 45 / 3.6:
                    L.append((800, v, lo, 28)); v -= res(v, gr) / (m * 1.03) * dt
                while v < 95 / 3.6:
                    L.append((v * 3600 / P.GEARS[2], v, 60.0, 80)); v += 2.0 * dt
        else:
            L += [(800, 0.0, lo, 28)] * int(5 / dt); v = 0.0
            for g in (1, 2, 3):
                k = P.GEARS[g - 1]
                while v * 3600 / k < 6200 and v < 111 / 3.6:
                    rpm = max(v * 3600 / k, 3000); L.append((rpm, v, hi, 96)); v += min(acc(v, rpm, g), 4.5) * dt
                L += [(4000, v, lo, 30)] * (int(0.4 / dt) if g < 3 else 0)
            while v > 0:
                L.append((max(v * 3600 / P.GEARS[2], 800), v, lo, 25)); v -= 5.0 * dt
        _drive.clear(); _drive[key] = (dt, L)
    dt, L = _drive[key]; r, v, tps, mp = L[int(t / dt) % len(L)]
    return r, v * 3.6, tps, mp


_cycle = []


def _sim_cycle():
    """5.15: cykl zwyklej jazdy co 0,1 s: (km/h, bieg, stan). Stany: jalowy, przyspieszanie, stala, pelny gaz, hamowanie silnikiem."""
    if _cycle:
        return _cycle
    L = []; v = 0.0; dt = 0.1
    def hold(v, g, st, s):
        L.extend([(v, g, st)] * int(s / dt))
    def ramp(v, to, a, g, st):
        while (v < to) if a > 0 else (v > to):
            L.append((v, g, st)); v += a * 3.6 * dt
        return to
    hold(0.0, 0, "idle", 25)
    for g, to, a in ((1, 24, 1.8), (2, 44, 1.4), (3, 52, 0.9)):
        v = ramp(v, to, a, g, "acc"); hold(v, g, "brake", 0.5)
    hold(50, 4, "cruise", 40); v = ramp(50, 72, 0.7, 3, "acc"); hold(70, 5, "cruise", 35)
    v = ramp(70, 92, 0.6, 4, "acc"); hold(90, 5, "cruise", 35)
    v = ramp(90, 29, -1.1, 3, "brake"); v = ramp(29, 84, 2.0, 2, "wot"); v = ramp(84, 66, -1.0, 3, "brake"); hold(66, 4, "cruise", 15)
    v = ramp(66, 29, -1.0, 3, "brake"); ramp(29, 0, -1.8, 0, "idle"); _cycle.extend(L)
    return _cycle


_simlog = {"path": None}


def _sim_from_log(t):
    """Odtwarzanie logu CSV: ostatni odczyt kazdej serii w chwili t (log w petli). None = brak pliku albo RPM."""
    if _simlog["path"] != SIM_LOG:
        import cs_csv as CS
        _simlog.update(path=SIM_LOG, s=None)
        try:
            log = CS.open_log(SIM_LOG); s = {}
            for k, n, h in (("rpm", CS.RPM, "RPM"), ("spd", CS.SPD, "Speed"), ("tps", CS.TPS, "TPS"), ("map", CS.MAP, "MAP"), ("ect", CS.ECT, "ECT"),
                            ("iat", CS.IAT, "IAT"), ("stft", CS.STFT, "STFT"), ("ltft", CS.LTFT, "LTFT"), ("adv", CS.ADV, "Zaplon"),
                            ("o2a", CS.O2A, "O2"), ("o2b", CS.O2B, "O2S2"), ("load", CS.LOAD, "Load"), ("volt", CS.VOLT, "Bateria"),
                            ("fs", CS.FUELSYS_NAME, "Petla")):
                d = log.get(n) or log.get(CS.HONDA_CSV[h][0])
                if d and d["t"]:
                    s[k] = (d["t"], d["v"])
            if "rpm" in s:
                _simlog.update(s=s, t0=min(x[0][0] for x in s.values()), t1=max(x[0][-1] for x in s.values()))
        except Exception:
            _simlog["s"] = None
    s = _simlog.get("s")
    if not s:
        return None
    x = _simlog["t0"] + t % max(_simlog["t1"] - _simlog["t0"], 1.0)
    import bisect
    return {k: v[max(bisect.bisect_right(tt, x) - 1, 0)] for k, (tt, v) in s.items()}


def sim_state(t):
    """5.15: stan symulowanego silnika i auta w chwili t [s] - wspolny dla OBD2, protokolu Hondy i napiecia ELM.
    Zakresy z logow 27-28.12 (plan P6): jalowy 750-850 rpm i MAP 27-29, jazda 1600-2500 rpm i MAP 35-50, pelny gaz MAP 93-97."""
    import power_calc as P
    lo, hi = SIM_TPS; sn = lambda p, f=0.0: math.sin(2 * math.pi * t / p + f)
    off, tps_off = sim_engine_off(t); run = max(0.0, t - SIM_ENGINE_OFF_S); warm = SIM_WARM or bool(SIM_DRIVE)
    if warm:
        ect = 80 + 2 * sn(90)
    else:                                                   # 22 -> 39 C w 1. minucie, 80 C po 7 min, 83 i termostat -> 78 C
        pts = ((0, 22), (60, 39), (426, 80), (520, 83), (580, 78), (1e9, 78))
        ect = next(a + (b - a) * (run - x) / (y - x) for (x, a), (y, b) in zip(pts, pts[1:]) if run <= y)
    s = {"off": off, "ect": ect, "iat": 15 if warm else 14 + 7 * math.cos(math.pi * min(run, 600) / 600), "ltft": 4.7, "baro": SIM_BARO_KPA}
    if off:
        s.update(rpm=0.0, spd=0.0, tps=tps_off, map=SIM_BARO_KPA, adv=0.0, stft=0.0, o2a=0.45, o2b=0.45, volt=12.0, fs=1, load=0.0, st="off")
        return s
    s["volt"] = 14.15 + 0.15 * sn(17); st = "idle"
    if SIM_DRIVE:
        rpm, spd, tps, mp = sim_drive(SIM_DRIVE, t)
        st = "wot" if tps > 80 else "idle" if rpm < 1000 else "brake" if tps < 12 else "acc" if tps > 30 else "cruise"
    else:
        L = _sim_cycle(); spd, g, st = L[int(run / 0.1) % len(L)]
        idle = 800 + 45 * sn(3.1) + (400 * (60 - ect) / 40 if ect < 60 else 0)
        rpm = spd / P.GEARS[g - 1] * 1000 if g else idle
        if g == 1:
            rpm = max(rpm, 2000)                            # sprzeglo przy ruszaniu
        w = 0.5 + 0.5 * sn(7.3, 1)
        tps, mp = {"idle": (lo, 28 + sn(4)), "acc": (32 + 34 * w, 55 + 32 * w), "cruise": (14 + (spd - 45) / 45 * 12 + 2 * w, 35 + (spd - 45) / 45 * 11 + 3 * w),
                   "wot": (hi, 96 - 2.5 * rpm / 6000), "brake": (lo, 15 + 12 * min(max((3000 - rpm) / 1700, 0), 1))}[st]
    cut = st == "brake" and rpm > 1300
    adv = {"idle": 12 + sn(5), "acc": 18 + 10 * (1 - (mp - 50) / 40), "cruise": 23 + 3 * sn(6), "wot": 15 + 15 * min(max((rpm - 2000) / 4000, 0), 1),
           "brake": 10 + 15 * min(max((rpm - 1300) / 1700, 0), 1)}[st]
    o2 = (t * 0.8) % 1                                      # sonda przed katalizatorem przelacza ok. 0,8 raza na sekunde
    s.update(rpm=rpm, spd=spd, tps=tps, map=mp, adv=adv, fs=4 if cut or st == "wot" else 2, load=min(100.0, mp / SIM_BARO_KPA * 100 * 0.95), st=st,
             stft=0.0 if cut or st == "wot" else 5 + 9 * sn(8) + 5 * sn(2.7), o2a=0.02 if cut else 0.88 if st == "wot" else (0.8 if o2 < 0.5 else 0.08),
             o2b=0.1 if cut else 0.74 + 0.06 * sn(11))
    if SIM_LOG and not SIM_DRIVE:
        x = _sim_from_log(run)
        if x:
            s.update(x); s["off"] = s["rpm"] < 50; s["st"] = "log"
    return s


def sim_ecu(req, t):
    """Symulowane ECU podobne do D16Y7: zwraca dane odpowiedzi (bez naglowka i sumy) albo None."""
    mode = req[0]; resp = None; b = lambda x: min(max(int(round(x)), 0), 255)
    if mode == 0x01 and len(req) == 2:
        pid = req[1]
        if pid == 0x00:
            mask = 0
            for p in SIM_SUPPORTED:
                mask |= 1 << (32 - p)
            return bytes([0x41, 0]) + mask.to_bytes(4, "big")
        s = sim_state(t); trim = lambda x: b(128 + x * 1.28)
        vals = {0x01: [0x81 if SIM_DTC else 0x00, 0x07, 0x65, 0x00], 0x03: [b(s["fs"]), 0x00], 0x04: [b(s["load"] * 2.55)], 0x05: [b(s["ect"] + 40)],
                0x06: [trim(s["stft"])], 0x07: [trim(s["ltft"])], 0x0B: [b(s["map"])],
                0x0C: list(min(int(s["rpm"] * 4), 65535).to_bytes(2, "big")), 0x0D: [b(s["spd"] - 0.5)], 0x0E: [b((s["adv"] + 64) * 2)],
                0x0F: [b(s["iat"] + 40)], 0x11: [b(s["tps"] * 2.55)], 0x13: [0x03], 0x14: [b(s["o2a"] * 200), 0xFF],
                0x15: [b(s["o2b"] * 200), 0xFF], 0x1C: [0x01]}
        if pid in vals:
            resp = bytes([0x41, pid] + vals[pid])
    elif mode in (0x03, 0x07):
        dt = SIM_DTC[0] if SIM_DTC else 0
        resp = bytes([0x43, dt >> 8, dt & 0xFF, 0, 0, 0, 0]) if mode == 0x03 else bytes([0x47, 0, 0, 0, 0, 0, 0])
    elif mode in (0x21, 0x22, 0x1A, 0x10, 0x27, 0x3E):
        resp = bytes([0x7F, mode, 0x11])            # symulacja: serwis nieobslugiwany (prawdziwe ECU moze milczec)
    elif mode == 0x04:
        SIM_DTC.clear(); resp = bytes([0x44])
    elif mode == 0x02 and len(req) == 3 and SIM_DTC:
        resp = bytes([0x42, 0x02, req[2], 0x01, 0x33]) if req[1] == 0x02 else (
            bytes([0x42, 0x05, req[2], 134]) if req[1] == 0x05 else (
            bytes([0x42, 0x0C, req[2], 0x0C, 0x80]) if req[1] == 0x0C else None))
    return resp

SIM_ECU = "P2E"             # "P2E" (jak skan 27.12) albo "P2P" (jak 2000 Civic EX z projektu hon-diy-data)
_sim_temp = {}


def _honda_temp_raw(c):
    """temperatura [C] -> bajt Hondy (odwrotnosc _honda_temp, z tabeli)."""
    c = int(round(c))
    if c not in _sim_temp:
        _sim_temp[c] = min(range(8, 248), key=lambda x: abs(_honda_temp(x) - c))
    return _sim_temp[c]


def sim_honda_mem(t):
    """Symulowana tablica danych ECU (00..FF). Stale bajty jak w skanie z 27.12.2026 (P2E?) albo w P2P z hon-diy-data;
    5.15: wartosci zmienne z sim_state, te same co w OBD2."""
    s = sim_state(t); m = bytearray(0x100); b = lambda x: min(max(int(round(x)), 0), 255); rpm = s["rpm"]
    v = min(int(rpm * 4), 65535); m[0], m[1] = v >> 8, v & 0xFF
    m[2] = b(s["spd"] - 0.5); m[0x08] = 0x04 | (0x08 if (t % 20) > 16 else 0)
    m[0x0B] = 0x41 | (0x02 if (t % 20) > 10 else 0); m[0x0C] = 0xA1; m[0x0F] = 0x01
    m[0x10] = _honda_temp_raw(s["ect"]); m[0x11] = _honda_temp_raw(s["iat"]); m[0x12] = b((s["map"] + 5) / 0.716); m[0x13] = b((s["baro"] + 5) / 0.716)
    m[0x14] = b(s["tps"] * 2.55); m[0x15] = b(s["o2a"] * 51.3); m[0x17] = b(s["volt"] * 10.45)
    m[0x18] = 0x67; m[0x19] = m[0x1C] = 0xA0 - (36 if (t % 20) > 10 else 0); m[0x20] = b(128 + s["stft"] * 1.28); m[0x22] = b(128 + s["ltft"] * 1.28)
    inj = 0 if s["off"] or s["fs"] == 4 and s["tps"] < 15 else int(min(max(0.6 + s["map"] * 0.115, 1.5), 20) * 250); m[0x24], m[0x25] = inj >> 8, inj & 0xFF
    m[0x26] = b(s["adv"] * HV["ign_div"] + HV["ign_off"]); m[0x28] = 0x21; m[0x29] = 0x30
    m[0x32:0x3B] = bytes.fromhex("2D37002D072D191919")
    m[0x76], m[0x77] = 0x0A, 0x78; m[0x78:0x80] = bytes.fromhex("0096070404000300"); m[0x3C] = 0xFF
    if SIM_ECU == "P2P":
        m[0x78:0x80] = bytes.fromhex("10990A0424000301"); m[0x3C] = 0x01; m[0x08] |= 0x80; m[0x0A] = 0x90; m[0x0C] = 0x01
    m[0x9A] = b(s["fs"]); m[0x9C] = b(s["load"] * 2.55); m[0xA0] = b(s["o2b"] * 51.3)
    return m


def open_serial(port, sim=False):
    if sim:
        return SimSerial()
    import serial
    ser = serial.Serial(port, 10400, timeout=0.005, write_timeout=2)   # zapis nie zawiesi sie po odpieciu USB
    ser.break_condition = False
    return ser

# ------------------------------------------------------------------ PID decoding
def _s8(a): return (a - 128) * 100 / 128
PIDS = {
    0x04: ("Load", "%", 1, lambda d: d[0] * 100 / 255),
    0x05: ("ECT", "C", 1, lambda d: d[0] - 40),
    0x06: ("STFT", "%", 1, lambda d: _s8(d[0])),
    0x07: ("LTFT", "%", 1, lambda d: _s8(d[0])),
    0x0A: ("FuelPress", "kPa", 1, lambda d: d[0] * 3),
    0x0B: ("MAP", "kPa", 1, lambda d: d[0]),
    0x0C: ("RPM", "rpm", 2, lambda d: (d[0] * 256 + d[1]) / 4),
    0x0D: ("Speed", "km/h", 1, lambda d: d[0]),
    0x0E: ("Timing", "deg", 1, lambda d: d[0] / 2 - 64),
    0x0F: ("IAT", "C", 1, lambda d: d[0] - 40),
    0x10: ("MAF", "g/s", 2, lambda d: (d[0] * 256 + d[1]) / 100),
    0x11: ("TPS", "%", 1, lambda d: d[0] * 100 / 255),
    0x1F: ("RunTime", "s", 2, lambda d: d[0] * 256 + d[1]),
    0x21: ("DistMIL", "km", 2, lambda d: d[0] * 256 + d[1]),
    0x2F: ("FuelLvl", "%", 1, lambda d: d[0] * 100 / 255),
    0x33: ("Baro", "kPa", 1, lambda d: d[0]),
    0x42: ("ModuleV", "V", 2, lambda d: (d[0] * 256 + d[1]) / 1000),
    0x46: ("Ambient", "C", 1, lambda d: d[0] - 40),
}
for _i, _p in enumerate(range(0x14, 0x1C)):
    PIDS[_p] = (f"O2_B{_i // 4 + 1}S{_i % 4 + 1}", "V", 2, lambda d: d[0] / 200)
FUEL_SYS = {1: "open loop (cold)", 2: "closed loop", 4: "open loop (load/decel)", 8: "open loop (fault)",
            16: "closed loop (O2 fault)"}
OBD_STD = {1: "OBD-II (CARB)", 2: "OBD (EPA)", 3: "OBD + OBD-II", 4: "OBD-I", 5: "not OBD", 6: "EOBD"}

# 5.11: liczba bajtow danych odpowiedzi na 01xx (koniec ramki po dlugosci, test P3 na KKL)
PID_LEN = {0x00: 4, 0x20: 4, 0x40: 4, 0x60: 4, 0x80: 4, 0xA0: 4, 0x01: 4, 0x03: 2, 0x13: 1, 0x1C: 1}
PID_LEN.update({p: v[2] for p, v in PIDS.items() if p not in PID_LEN})


def pid_name(p):
    return PIDS.get(p, ({1: "MonStatus", 3: "FuelSys", 0x13: "O2present", 0x1C: "OBDstd"}.get(p, f"PID{p:02X}"),))[0]

def decode(pid, d):
    if pid == 0x01 and d:
        return f"MIL={'ON' if d[0] & 0x80 else 'off'}, DTC count={d[0] & 0x7F}, raw {hx(d)}"
    if pid == 0x03 and d:
        return FUEL_SYS.get(d[0], hex(d[0]))
    if pid == 0x13 and d:
        return f"O2 mask {d[0]:08b}"
    if pid == 0x1C and d:
        return OBD_STD.get(d[0], f"code {d[0]}")
    if pid in PIDS and len(d) >= PIDS[pid][2]:
        return f"{PIDS[pid][3](d):.2f} {PIDS[pid][1]}"
    return f"raw {hx(d)}"

def pid_value(pid, d):
    if pid in PIDS and len(d) >= PIDS[pid][2]:
        return PIDS[pid][3](d)
    return None

def calc_sensors(v):
    """tylko TFT i IDC (bez podcisnienia wzgledem stalego cisnienia)."""
    out = {}
    if 0x06 in v and 0x07 in v:
        out["TFT"] = v[0x06] + v[0x07]
    if all(k in v for k in (0x0B, 0x0C, 0x0F)):
        try:                                              # VE z tabeli + wtryskiwacze z Ustawien
            import power_calc
            out["IDC"] = power_calc.idc_est(v[0x0B], v[0x0C], v[0x0F], out.get("TFT", 0))
        except ImportError:
            out["IDC"] = 0.02662 * v[0x0B] * v[0x0C] / (v[0x0F] + 273.15) * (1 + out.get("TFT", 0) / 100)
    return out

def decode_dtcs(payloads, marker):
    codes = []
    for fr in payloads:
        if not fr or fr[0] != marker:
            continue
        b = fr[1:]
        for i in range(0, len(b) - 1, 2):
            v = (b[i] << 8) | b[i + 1]
            if v:
                codes.append("PCBU"[v >> 14] + f"{(v >> 12) & 3}{v & 0xFFF:03X}")
    return codes

def parse_frames(raw):
    """Split raw bytes into checksum-valid frames (ISO 9141 / KWP)."""
    frames = []; i = 0
    while i < len(raw) - 3:
        b0 = raw[i]
        if (b0 & 0xC0) == 0x80 and (b0 & 0x3F):           # KWP with length in format byte
            L = 3 + (b0 & 0x3F) + 1
            if i + L <= len(raw) and sum(raw[i:i + L - 1]) & 0xFF == raw[i + L - 1]:
                frames.append(bytes(raw[i:i + L])); i += L; continue
        if b0 in (0x48, 0x41):
            for L in range(min(len(raw) - i, 11), 4, -1):   # ramka ISO ma max 11 B
                if sum(raw[i:i + L - 1]) & 0xFF == raw[i + L - 1]:
                    frames.append(bytes(raw[i:i + L])); i += L; break
            else:
                i += 1
            continue
        i += 1
    return frames

def payload(fr):
    return fr[3:-1]

# ------------------------------------------------------------------ link
class KLink:
    """K-line session manager on a KKL cable."""
    PROTO_NAMES = {"3": "ISO 9141-2", "4": "ISO 14230-4 (KWP 5BAUD)", "5": "ISO 14230-4 (KWP FAST)", "0": "AUTO"}

    def __init__(self, ser, cfg, out=print):
        self.ser = ser; self.cfg = cfg; self.out = out
        self.session = False; self.active = None; self.kb = None; self.last_io = 0.0
        self.last_bus = 0.0                                  # ostatni ruch na linii (nadawanie/odbior)
        self.abort = None                                    # funkcja zwracajaca True po nacisnieciu Stop
        self.mode = "obd"                                    # "obd" albo "honda" (po ramce AF z F5)
        self.quick_quiet_ms = None                           # krotsza cisza przed init (test)

    # --- low level
    def _read_silence(self, first_timeout=0.35, gap=None):
        gap = (gap if gap is not None else self.cfg.get("gap_ms", 60)) / 1000.0
        buf = bytearray(); start = time.perf_counter(); last = None
        while True:
            n = self.ser.in_waiting
            if n:
                buf += self.ser.read(n); last = time.perf_counter(); self.last_bus = last
            else:
                now = time.perf_counter()
                if last is None and now - start > first_timeout:
                    break
                if last is not None and now - last > gap:
                    break
                time.sleep(0.001)
        return bytes(buf)

    def _send(self, data, p4_ms=None):
        p4 = self.cfg.get("p4_ms", 5) if p4_ms is None else p4_ms
        for i, b in enumerate(data):
            self.ser.write(bytes([b]))
            if p4 and i < len(data) - 1:
                wait_ms(p4)
        echo = bytearray(); t = time.perf_counter()
        while len(echo) < len(data) and time.perf_counter() - t < 0.25:
            echo += self.ser.read(len(data) - len(echo))
        self.last_bus = time.perf_counter()
        if bytes(echo) != bytes(data):
            self.out(f"  ! echo: sent {hx(data)} got {hx(echo) or 'nothing'} (no 12 V on cable? collision?)")
            return False
        return True

    def _low(self, ms):
        """K-line low for ms. Method 'break' (default) or 'bytes' (0x00 at 1200 baud, fallback for CH340)."""
        if self.cfg.get("init_method", "break") == "bytes":
            old = self.ser.baudrate; self.ser.baudrate = 1200
            n = max(1, round(ms / (10 * 1000 / 1200)))
            self.ser.write(bytes(n)); self.ser.flush()
            self.ser.baudrate = old
        else:
            self.ser.break_condition = True; wait_ms(ms); self.ser.break_condition = False

    def close(self):
        self.session = False; self.active = None; self.mode = "obd"

    # --- inits
    def pause(self, ms):
        """czekanie przerywane przyciskiem Stop (co 50 ms sprawdza abort)."""
        end = time.perf_counter() + ms / 1000.0
        while True:
            left = end - time.perf_counter()
            if left <= 0:
                return
            if self.abort and self.abort():
                raise Aborted("Stop")
            time.sleep(min(0.05, left))

    def _quiet_before_init(self, min_ms):
        """ECU konczy sesje po P3max = 5 s ciszy. Init wyslany wczesniej jest ignorowany,
        wiec czekamy min_ms, ale nie krocej niz do 5.3 s od ostatniego ruchu na linii."""
        since = (time.perf_counter() - self.last_bus) * 1000 if self.last_bus else 1e9
        q = getattr(self, "quick_quiet_ms", None)                 # test szybkiego ponownego wejscia
        if q is not None:
            self.pause(max(0, q - since)); return
        self.pause(max(min_ms, 5300 - since))

    def init_5baud(self, addr=0x33):
        self.close(); s = self.ser; s.baudrate = 10400; s.break_condition = False
        self._quiet_before_init(2600)
        if hasattr(s, "honda"):                                  # tylko symulator: ktory adres wyslano
            s.init_addr = addr
        bits = [0] + [(addr >> i) & 1 for i in range(8)] + [1]
        if self.cfg.get("init_method", "break") == "bytes":
            i = 0
            while i < len(bits):
                j = i
                while j < len(bits) and bits[j] == bits[i]:
                    j += 1
                if bits[i] == 0:
                    self._low(200 * (j - i))
                else:
                    wait_ms(200 * (j - i))
                i = j
        else:
            for b in bits:
                s.break_condition = (b == 0); wait_ms(200)
            s.break_condition = False
        s.baudrate = 10400
        s.reset_input_buffer()
        got = bytearray(); t = time.perf_counter()
        while time.perf_counter() - t < 0.6:                 # pomija smieci (np. 00 po zwolnieniu break)
            got += s.read(4)
            if 0x55 in got and len(got) - got.index(0x55) >= 3:
                break
        if 0x55 not in got or len(got) - got.index(0x55) < 3:
            self.out(f"  5-baud init: no sync (got {hx(got) or 'nothing'})"); return None
        if got[0] != 0x55:
            self.out(f"  5-baud init: pominieto {hx(got[:got.index(0x55)])} przed 0x55")
        got = got[got.index(0x55):got.index(0x55) + 3]
        self.last_bus = time.perf_counter()
        self.kb = (got[1], got[2])
        wait_ms(30)
        self._send(bytes([got[2] ^ 0xFF]), 0)
        r = bytearray(); t = time.perf_counter()
        while not r and time.perf_counter() - t < 0.3:
            r += s.read(1)
        self.last_bus = time.perf_counter()
        if r != bytes([addr ^ 0xFF]):
            self.out(f"  5-baud init: KB {hx(got[1:])}, expected {addr ^ 0xFF:02X}, got {hx(r) or 'nothing'}"); return None
        wait_ms(60)
        self.session = True; self.last_io = time.perf_counter(); self.mode = "obd"
        self.active = "3"
        return self.kb

    def ensure(self, proto="3"):
        """tylko ISO 9141-2 (5 baud, adres 33, 10400). Po trybie Hondy - nowa inicjalizacja dla OBD."""
        if self.session and self.mode == "obd" and time.perf_counter() - self.last_io < 4.5:
            return True
        return bool(self.init_5baud())

    # --- protokol Hondy (tylko odczyt)
    def honda_alive(self):
        return self.session and self.mode == "honda" and time.perf_counter() - self.last_io < 4.0

    def honda_enter(self, wake=None, pause_ms=300, out=None):
        """Inicjalizacja ISO + ramka AF (68 6A F5 AF ...). Zwraca (ok, odpowiedz_na_AF).
        ok = ECU potwierdzilo EF (AF + 40). Sama inicjalizacja nie wystarcza."""
        wake = HONDA_WAKE_F5 if wake is None else wake
        if self.cfg.get("honda_fast") and wake == HONDA_WAKE_F5:    # najpierw sama ramka AF, bez 5 baud
            ok, r = self.honda_enter_direct(pause_ms)
            if ok:
                if out:
                    out(f"    TX {hx(wake)} (bez inicjalizacji 5 baud) -> {hx(r) or 'cisza'}   [wejscie potwierdzone]")
                return ok, r
        if not self.init_5baud():
            return False, b""
        if not self._send(wake, 5):
            return False, b""
        r = self._read_silence(0.3, 30); self.last_io = time.perf_counter()
        ok = any(payload(f)[:1] == b"\xEF" for f in parse_frames(r))
        if out:
            out(f"    TX {hx(wake)} -> {hx(r) or 'brak'}" + ("   [EF = wejscie potwierdzone]" if ok else ""))
        if ok:
            self.mode = "honda"; self.pause(pause_ms)
        return ok, r

    def honda_enter_direct(self, pause_ms=300, p4=5):
        """ramka AF przy 10400 BEZ inicjalizacji 5 baud. Na P2P (projekt olosnoks/hon-diy-data, log 25.11.2026) to
        wystarcza. Potwierdzenie: EF albo poprawny odczyt 20 05 00 01. Na tym aucie: sprawdza to 'Warianty ramki AF'."""
        s = self.ser; s.baudrate = 10400; s.break_condition = False; s.reset_input_buffer()
        if not self._send(HONDA_WAKE_F5, p4):
            return False, b""
        r = self._read_silence(0.12, 30); self.last_io = time.perf_counter()
        ok = any(payload(f)[:1] == b"\xEF" for f in parse_frames(r))
        self.pause(pause_ms)
        self.session = True; self.mode = "honda"
        if not ok:
            d, r2 = self.honda_read(0x00, 1); ok = d is not None; r = r or r2
        if not ok:
            self.close()
        return ok, r

    def honda_enter_now(self, wake=None, pause_ms=300):
        """ramka AF w juz otwartej sesji ISO (po zapytaniach OBD) - log 27.12 [B]: dziala."""
        wake = HONDA_WAKE_F5 if wake is None else wake
        if not self.session or not self._send(wake, 5):
            return False, b""
        r = self._read_silence(0.3, 30); self.last_io = time.perf_counter()
        ok = any(payload(f)[:1] == b"\xEF" for f in parse_frames(r))
        if ok:
            self.mode = "honda"; self.pause(pause_ms)
        return ok, r

    def honda_read(self, addr, n, pause_ms=None, timeout=0.3, tail=b""):
        """Jeden odczyt 20 05 adres ile suma. Konczy sie zaraz po kompletnej ramce (bez czekania na cisze).
        tail: dodatkowe bajty po ramce (test: tak wyslalby to ELM327). Zwraca (dane albo None, surowe bajty)."""
        pause = float(self.cfg.get("honda_pause_ms", 55)) if pause_ms is None else pause_ms
        since = (time.perf_counter() - self.last_bus) * 1000
        if since < pause:
            wait_ms(pause - since)
        s = self.ser
        if s.baudrate != 10400:
            s.baudrate = 10400
        s.reset_input_buffer()
        if not self._send(honda_frame(addr, n) + bytes(tail), 0):
            return None, b""
        buf = bytearray(); t = time.perf_counter()
        while time.perf_counter() - t < timeout:
            k = s.in_waiting
            if k:
                buf += s.read(k); self.last_bus = time.perf_counter()
                d = honda_reply(bytes(buf), n) if not tail else honda_reply_any(bytes(buf), n)[0]
                if d is not None:
                    self.last_io = self.last_bus
                    return d, bytes(buf)
            else:
                time.sleep(0.0005)
        return None, bytes(buf)

    def _p3_wait(self):
        """5.11 (tryb 'koniec ramki po dlugosci'): odstep P3 od konca poprzedniej odpowiedzi do nowego zapytania."""
        p3 = float(self.cfg.get("kkl_p3_ms", 55))
        since = (time.perf_counter() - self.last_bus) * 1000 if self.last_bus else 1e9
        if since < p3:
            wait_ms(p3 - since)

    def _read_frame(self, n_data, pid, first_timeout=0.35, max_s=0.6):
        """5.11: czyta do pierwszej kompletnej ramki 48 6B xx 41 pid + n_data bajtow + suma (bez czekania na cisze).
        Brak takiej ramki w max_s -> to, co przyszlo (jak przy ciszy)."""
        need = 3 + 2 + n_data + 1; buf = bytearray(); start = time.perf_counter(); last = None
        while True:
            k = self.ser.in_waiting
            if k:
                buf += self.ser.read(k); last = time.perf_counter(); self.last_bus = last
                i = buf.find(b"\x48\x6B")
                while 0 <= i <= len(buf) - need:
                    f = buf[i:i + need]
                    if f[3] == 0x41 and f[4] == pid and sum(f[:-1]) & 0xFF == f[-1]:
                        return bytes(buf[:i + need])
                    i = buf.find(b"\x48\x6B", i + 1)
            else:
                now = time.perf_counter()
                if (last is None and now - start > first_timeout) or now - start > max_s:
                    break
                if last is not None and now - last > 0.1:          # dluga cisza = ramka sie nie dokonczy
                    break
                time.sleep(0.001)
        return bytes(buf)

    def request(self, data, header=None):
        """Send OBD request (ISO 9141-2 framing). Returns (frames, raw)."""
        if header is None:
            header = bytes([0x68, 0x6A, 0xF1])
        fr = bytes(header) + bytes(data); fr += bytes([sum(fr) & 0xFF])
        n_data = PID_LEN.get(data[1]) if len(data) == 2 and data[0] == 0x01 and header == bytes([0x68, 0x6A, 0xF1]) else None
        if self.cfg.get("kkl_len_end") and n_data:          # 5.11: koniec ramki po dlugosci + osobne P3 (Ustawienia / test P3)
            self._p3_wait(); self._send(fr)
            raw = self._read_frame(n_data, data[1])
            self.last_io = time.perf_counter()
            return parse_frames(raw), raw
        self._send(fr)
        # mode 01 korzysta z ciszy z Ustawien (benchmark); 03/07/09 itd. moga miec kilka ramek
        # z przerwami do 50 ms, wiec tam cisza konca odpowiedzi to co najmniej 60 ms
        gap = None if data and data[0] == 0x01 else max(float(self.cfg.get("gap_ms", 60)), 60.0)
        raw = self._read_silence(0.35, gap)
        self.last_io = time.perf_counter()
        return parse_frames(raw), raw

    def raw(self, data, baud, p4=0, gap=30):
        try:
            self.ser.baudrate = baud
            self._send(bytes(data), p4)
            return self._read_silence(0.3, gap)
        finally:
            self.ser.baudrate = 10400                         # zawsze wraca na 10400, takze po bledzie

    def get_pid(self, pid):
        frames, _ = self.request([0x01, pid])
        for fr in frames:
            p = payload(fr)
            if len(p) >= 2 and p[0] == 0x41 and p[1] == pid:
                return p[2:]
        return None

# ------------------------------------------------------------------ ELM327-like emulator
EMU_ID = "KKL-ELM-EMU v1.0"
HELP = """Emulator komend ELM327 na kablu KKL (to NIE jest prawdziwy ELM327):
 ATZ ATWS ATD  reset emulatora     ATE0/1 ATH0/1 ATS0/1 ATL0/1 ATAL  ustawienia wyswietlania
 ATI AT@1      identyfikacja       ATDP ATDPN  protokol      ATKW  bajty kluczowe z inicjalizacji
 ATSP0/3       ISO 9141-2 (KB 08 08)   ATPC  zamknij sesje
 ATIB10/96/48  predkosc K-line     ATBI  pomin inicjalizacje      ATSHxxxxxx  wlasny naglowek (3 bajty)
 ATRV          brak (KKL nie mierzy napiecia)          STI  zwraca ? (brak ukladu STN)
 0100, 03 ...  zapytania OBD (04 = kasowanie DTC, wymaga potwierdzenia)
 !20 05 00 10 CB  surowe bajty bez ramki i bez sumy   !H 20 05 00 10  surowe + suma Hondy (0x100-suma)
 protokol Hondy (10400, tylko odczyt):
 !E            wejscie: inicjalizacja ISO + 68 6A F5 AF BF B3 B2 C1 DB B3 E9 (oczekiwane 48 6B 10 EF)
 !R 00 10      odczyt pamieci: adres 00, 0x10 bajtow (bez !E wejdzie sam)
 WAIT 6000     (w presetach) pauza w ms, np. zeby ECU zamknelo sesje przed nowa inicjalizacja"""

class ElmEmu:
    def __init__(self, link, out):
        self.link = link; self.out = out; self.allow_clear = False; self.reset()

    def reset(self):
        self.echo = True; self.headers = False; self.spaces = True
        self.proto = "0"; self.baud = 10400; self.bi = False; self.hdr = None
        self.link.close()

    def _fmt(self, b):
        return hx(b, self.spaces)

    def process(self, line):
        s = line.strip()
        if not s:
            return
        if self.echo:
            self.out(f">{s}")
        u = s.upper().replace(" ", "")
        if u in ("HELP", "?"):
            self.out(HELP); return
        if u == "!E":
            return self._honda_enter()
        if u.startswith("!R"):
            return self._honda_read(u[2:])
        if u.startswith("!"):
            return self._raw(u)
        if u.startswith("AT"):
            return self._at(u[2:])
        if u.startswith("ST"):
            self.out("?"); return
        data = parse_hex(u)
        if data is None:
            self.out("?"); return
        if data[0] == 0x04 and not self.allow_clear:
            self.out("04 wymaga potwierdzenia (przycisk Kasuj DTC lub okno potwierdzenia w terminalu)"); return
        self.allow_clear = False
        self._obd(data)

    def _raw(self, u):
        honda = u.startswith("!H")
        data = parse_hex(u[2:] if honda else u[1:])
        if data is None:
            self.out("?"); return
        if honda:
            data += bytes([(0x100 - sum(data)) & 0xFF])
        self.link.close()
        r = self.link.raw(data, self.baud)
        self.out(f"TX {self._fmt(data)} @ {self.baud} baud (bez inicjalizacji - ECU zwykle milczy, uzyj !E / !R)")
        self.out(f"RX {self._fmt(r)}" + ("   [suma Hondy OK]" if r and sum(r) & 0xFF == 0 else "") if r else "NO DATA")

    def _honda_enter(self):
        self.out("Wejscie w tryb Hondy (ISO 5 baud + ramka AF/F5)...")
        ok, _ = self.link.honda_enter(out=self.out)
        self.out("OK - tryb Hondy" if ok else "BRAK potwierdzenia EF - tryb Hondy niedostepny")

    def _honda_read(self, arg):
        b = parse_hex(arg)
        if not b or len(b) != 2 or not 0 < b[1] <= 0x40:
            self.out("? uzyj: !R adres ile, np. !R 00 10"); return
        L = self.link
        if not L.honda_alive():
            ok, _ = L.honda_enter(out=self.out)
            if not ok:
                self.out("BRAK wejscia w tryb Hondy"); return
        d, raw = L.honda_read(b[0], b[1])
        self.out(f"TX {self._fmt(honda_frame(b[0], b[1]))}")
        if d is None:
            self.out(f"RX {self._fmt(raw)}  (niepelna ramka)" if raw else "NO DATA"); return
        self.out(f"RX {self._fmt(raw)}   [suma Hondy OK]")
        for ln in decode_honda({b[0]: d}):
            self.out("   " + ln)

    def _at(self, a):
        L = self.link
        if a in ("Z", "WS", "D"):
            self.reset(); self.out(EMU_ID); return
        simple = {"E0": ("echo", False), "E1": ("echo", True), "H0": ("headers", False), "H1": ("headers", True),
                  "S0": ("spaces", False), "S1": ("spaces", True)}
        if a in simple:
            setattr(self, *simple[a]); self.out("OK"); return
        if a in ("L0", "L1", "AL", "NL", "AT0", "AT1", "AT2", "M0", "M1") or a.startswith("ST"):
            self.out("OK"); return
        if a == "I":
            self.out(EMU_ID); return
        if a == "@1":
            self.out("Kabel KKL 409.1 + emulator ELM w aplikacji (to nie jest ELM327)"); return
        if a == "DP":
            name = KLink.PROTO_NAMES.get(L.active if L.session else self.proto, "?")
            self.out(("AUTO, " if self.proto == "0" and L.session else "") + name); return
        if a == "DPN":
            self.out(("A" if self.proto == "0" else "") + (L.active if L.session else self.proto)); return
        if a == "RV":
            self.out("N/A (kabel KKL nie mierzy napiecia)"); return
        if a == "KW":
            self.out(f"1:{L.kb[0]:02X} 2:{L.kb[1]:02X}" if L.kb else "NO DATA"); return
        if a == "PC":
            L.close(); self.out("OK"); return
        if a == "BI":
            self.bi = True; self.out("OK"); return
        if a[:2] in ("SP", "TP"):
            p = a[2:].lstrip("A")
            if p in ("0", "3"):
                self.proto = "3"; self.bi = False; L.close(); self.out("OK")
            else:
                self.out("? (tylko ISO 9141-2: ECU odpowiada KB 08 08)")
            return
        if a.startswith("IB"):
            m = {"10": 10400, "96": 9600, "48": 4800}
            if a[2:] in m:
                self.baud = m[a[2:]]; L.close(); self.out("OK")
            else:
                self.out("?")
            return
        if a.startswith("SH"):
            h = parse_hex(a[2:])
            if h and len(h) <= 3:
                self.hdr = h; self.out("OK")
            else:
                self.out("?")
            return
        self.out("?")

    def _obd(self, data):
        L = self.link
        if self.bi or self.baud != 10400:
            hdr = self.hdr if self.hdr is not None else bytes([0x68, 0x6A, 0xF1])
            fr = hdr + data; fr += bytes([sum(fr) & 0xFF])      # ELM-style checksum (plain sum)
            L.close()
            r = L.raw(fr, self.baud)
            self.out(f"(bez inicjalizacji, {self.baud} baud) TX {self._fmt(fr)}")
            self.out(self._fmt(r) if r else "NO DATA"); return
        fresh = not (L.session and time.perf_counter() - L.last_io < 4.5)
        if fresh:
            self.out("BUS INIT: ...")
        if not L.ensure(self.proto):
            self.out("BUS INIT: ...ERROR / UNABLE TO CONNECT"); return
        if fresh:
            self.out(f"BUS INIT: OK ({KLink.PROTO_NAMES.get(L.active)}, KB {hx(L.kb) if L.kb else '-'})")
        frames, raw = L.request(data, self.hdr)
        if not raw:
            self.out("NO DATA"); return
        if not frames:
            self.out(f"? nieczytelna odpowiedz: {self._fmt(raw)}"); return
        for fr in frames:
            self.out(self._fmt(fr if self.headers else payload(fr)))

# ------------------------------------------------------------------ test procedures
def test_iso(link, out, stop=lambda: False):
    out("=== ISO 9141-2: inicjalizacja 5 baud (adres 33) ===")
    kb = link.init_5baud()
    if not kb:
        out("  init nieudany: zaplon ON? kabel na pinie 7? 12 V na pinie 16? metoda init w Ustawieniach?"); return None
    desc = "ISO 9141-2" if kb in ((8, 8), (0x94, 0x94)) else ("KWP2000" if kb[0] == 0x8F else "nieznane")
    out(f"  sync OK, KB1={kb[0]:02X} KB2={kb[1]:02X} -> {desc}")
    sup = []; base = 0
    out("Obslugiwane PID-y (mode 01):")
    while base <= 0xC0 and not stop():
        d = link.get_pid(base)
        if d is None or len(d) < 4:
            out(f"  01{base:02X}: NO DATA"); break
        out(f"  01{base:02X}: {hx(d[:4])}")
        mask = int.from_bytes(d[:4], "big")
        sup += [base + i + 1 for i in range(32) if mask & (1 << (31 - i))]
        if base + 0x20 not in sup:
            break
        base += 0x20
    sup = [p for p in sup if p % 0x20]
    out("  " + " ".join(f"{p:02X}" for p in sup))
    out("Odczyt wszystkich:")
    for p in sup:
        if stop():
            return sup
        t = time.perf_counter(); d = link.get_pid(p); dt = (time.perf_counter() - t) * 1000
        out(f"  01{p:02X} {pid_name(p):10s} {decode(p, d) if d is not None else 'NO DATA':30s} ({dt:.0f} ms)")
    for mode, marker, label in ((0x03, 0x43, "zapisane DTC (03)"), (0x07, 0x47, "oczekujace DTC (07)")):
        frames, _ = link.request([mode])
        codes = decode_dtcs([payload(f) for f in frames], marker)
        out(f"{label}: " + (", ".join(codes) if codes else ("brak" if frames else "NO DATA")))
    for req in ([0x09, 0x00], [0x09, 0x02], [0x05, 0x00], [0x06, 0x00]):
        frames, _ = link.request(req)
        out(f"{hx(req)}: " + (" | ".join(hx(payload(f)) for f in frames) if frames else "NO DATA"))
    return sup

# ------------------------------------------------------------------ protokol Hondy - TYLKO ODCZYT
# Potwierdzone na Twoim EJ6 1996 (KKL, 27.12.2026):
#   inicjalizacja ISO 5 baud (adres 33) -> KB 08 08 -> 68 6A F5 AF BF B3 B2 C1 DB B3 E9
#   -> ECU: 48 6B 10 EF B2 (EF = AF + 40, pozytywna odpowiedz) -> 20 05 adres ile suma @ 10400
#   -> ECU: 00 (ile+3) dane suma; suma wszystkich bajtow ramki = 0 (mod 256).
# Wzory adresow: github.com/kerpz/ArduinoHondaOBD, github.com/mr-sneezy/ArduinoHondaOBD1_to_OBD2_BT.
# Status "OK" = zgodne z OBD2 w Twoich logach, "?" = niezweryfikowane.
def _iso_frame(b):
    b = bytes(b)
    return b + bytes([sum(b) & 0xFF])


HONDA_WAKE_F5 = bytes.fromhex("686AF5AFBFB3B2C1DBB3E9")    # ramka ISO 9141, tester F5, serwis AF
HONDA_WAKE_F1 = _iso_frame(bytes.fromhex("686AF1AFBFB3B2C1DBB3"))   # to samo z testerem F1 (jak Car Scanner)


def honda_frame(addr, n, cmd=0x20):
    body = bytes([cmd, 0x05, addr & 0xFF, n & 0xFF])
    return body + bytes([(0x100 - sum(body)) & 0xFF])


def honda_reply(raw, n):
    """Szuka poprawnej ramki 00 (n+3) dane suma w odebranych bajtach. Zwraca dane albo None."""
    size = n + 3
    for i in range(len(raw) - size + 1):
        f = raw[i:i + size]
        if f[0] == 0 and f[1] == size and sum(f) & 0xFF == 0:
            return bytes(f[2:-1])
    return None


def honda_reply_any(raw, n, start=0):
    """jak honda_reply, ale rozpoznaje tez ramke bez pierwszego 00. Tak bylo w Twoim aucie przy odczycie
    z dodatkowym 00 na koncu (forma ELM): ECU zaczyna odpowiadac zaraz po 5. bajcie, wiec jego pierwsze 00
    naklada sie na nasze dodatkowe 00 i znika w echu. Suma sie zgadza, bo 00 nie zmienia sumy.
    Zwraca (dane, rodzaj) albo (None, '')."""
    raw = bytes(raw)
    size = n + 3
    for i in range(start, len(raw) - size + 1):
        f = raw[i:i + size]
        if f[0] == 0 and f[1] == size and sum(f) & 0xFF == 0:
            return bytes(f[2:-1]), "pelna ramka 00 13 ..."
    for i in range(start, len(raw) - size + 2):          # i == start: poprzedni bajt (00) zabralo echo
        f = raw[i:i + size - 1]
        if (i == start or raw[i - 1] == 0) and f[0] == size and sum(f) & 0xFF == 0:
            return bytes(f[1:-1]), "ramka bez pierwszego 00 (nalozone na dodatkowy bajt 00)"
    return None, ""


def _honda_temp(x):
    return (155.04149 - 3.0414878 * x + 0.03952185 * x ** 2 - 0.00029383913 * x ** 3
            + 0.0000010792568 * x ** 4 - 0.0000000015618437 * x ** 5)


# warianty z Ustawien. Zaplon: na P2P (hon-diy-data) (raw-46)/4 zgadza sie z PID 0E; w logu z 27.12 raw 2B przy
# zgaszonym silniku = OBD 0.0 st. IACV: 28 = wyjscie, 29 = zadana wartosc IAC.
HV = {"ign_off": 46.0, "ign_div": 4.0, "iacv_addr": 0x28}


def _honda_sensors():
    return {   # adres: (nazwa, jednostka, liczba bajtow, wzor, status)
        0x00: ("RPM", "rpm", 2, lambda d: (d[0] * 256 + d[1]) / 4, "OK"),
        0x02: ("Speed", "km/h", 1, lambda d: d[0], "OK P2P"),
        0x10: ("ECT", "C", 1, lambda d: _honda_temp(d[0]), "OK"),
        0x11: ("IAT", "C", 1, lambda d: _honda_temp(d[0]), "OK"),
        0x12: ("MAP", "kPa", 1, lambda d: d[0] * 0.716 - 5, "OK"),
        0x13: ("Baro", "kPa", 1, lambda d: d[0] * 0.716 - 5, "OK"),
        0x14: ("TPS", "%", 1, lambda d: d[0] * 100 / 255, "raw=OBD"),  # 5.7: surowy bajt jak PID 0111 (27.12: raw 1C = 10.98 %)
        0x15: ("O2", "V", 1, lambda d: d[0] / 51.3, "OK P2P"),         # 185-200 raw po wlaczeniu zaplonu = wartosc startowa ECU
        0x17: ("Bateria", "V", 1, lambda d: d[0] / 10.45, "OK"),
        0x18: ("ALTF", "%", 1, lambda d: d[0] / 2.55, "OK P2P"),
        0x19: ("ELD", "A", 1, lambda d: 77.06 - d[0] / 2.5371, "OK P2P"),
        0x20: ("STFT", "%", 1, lambda d: (d[0] / 128 - 1) * 100, "OK"),
        0x22: ("LTFT", "%", 1, lambda d: (d[0] / 128 - 1) * 100, "OK"),
        0x24: ("Wtrysk", "ms", 2, lambda d: (d[0] * 256 + d[1]) / 250, "OK P2P"),
        0x26: ("Zaplon", "deg", 1, lambda d: (d[0] - HV["ign_off"]) / HV["ign_div"], "?"),
        HV["iacv_addr"]: ("IACV", "%", 1, lambda d: d[0] / 2.55, "?"),
        0x76: ("CelJal", "rpm", 2, lambda d: (d[0] * 256 + d[1]) / 4, "P2P"),
        0x9A: ("Petla", "kod", 1, lambda d: d[0], "OK"),               # = PID 0103 (skan 27.12: 01 = otwarta, zimny)
        0x9C: ("Load", "%", 1, lambda d: d[0] / 2.55, "OK"),           # = PID 0104
        0xA0: ("O2S2", "V", 1, lambda d: d[0] / 51.3, "?"),
    }


HONDA_SENSORS = _honda_sensors()
HONDA_CANDIDATES = {0x1C: "kopia ELD (19)", 0x27: "pasmo obrotow (P2P)", 0x29: "IAC zadane / IACV wg mapy B",
                    0x2A: "wyuczone powietrze jalowego? (P2P)", 0x2F: "EVAP purge? (P2P)"}


def configure(cfg):
    """warianty z Ustawien -> wzory i profil ECU."""
    def num(k, dv, lo, hi):
        try:
            return min(max(float(str(cfg.get(k, dv)).replace(",", ".")), lo), hi)
        except (TypeError, ValueError):
            return dv
    HV["ign_off"] = num("honda_ign_off", 46.0, -255, 255)
    HV["ign_div"] = num("honda_ign_div", 4.0, 0.5, 20) or 4.0
    HV["iacv_addr"] = 0x29 if str(cfg.get("honda_iacv", "28")).strip().lower() in ("29", "0x29") else 0x28
    HONDA_SENSORS.clear(); HONDA_SENSORS.update(_honda_sensors())
    PROFILE["set"] = str(cfg.get("ecu_profile", "auto")).upper() if str(cfg.get("ecu_profile", "auto")).upper() in ("P2E", "P2P") else "AUTO"
    if cfg.get("ecu_detected") in ("P2E", "P2P"):
        PROFILE["detected"] = cfg["ecu_detected"]
    global SIM_ENGINE_OFF_S, SIM_WARM, SIM_LOG              # 5.11: symulator - silnik zgaszony przez pierwsze N s po polaczeniu
    SIM_ENGINE_OFF_S = num("sim_engine_off_s", 0.0, 0.0, 3600.0)
    SIM_FAULT[0] = bool(cfg.get("sim_fault")); SIM_WARM = bool(cfg.get("sim_warm")); SIM_LOG = str(cfg.get("sim_log") or "")


# ------------------------------------------------------------------ profil ECU (P2E / P2P), flagi, identyfikator
PROFILE = {"set": "AUTO", "detected": ""}


def ecu_profile():
    """'P2E' (bez VTEC) albo 'P2P' (VTEC). AUTO = wynik rozpoznania, a bez niego P2E (wniosek z logow 27.12)."""
    return PROFILE["set"] if PROFILE["set"] != "AUTO" else (PROFILE["detected"] or "P2E")


# flagi: klucz, opis, adres, bit, dla profilu ("oba" / "P2P"), pewnosc
# zrodla: hondamotor.ru + mr-sneezy (S2000), kerpz ArduinoHondaUNI, potwierdzenia na P2P: olosnoks/hon-diy-data (25-26.11.2026)
HONDA_FLAGS = (
    ("rozrusznik", "rozrusznik", 0x08, 0, "oba", "OK P2P"), ("ac_sw", "przycisk A/C", 0x08, 1, "oba", "OK P2P"),
    ("wspom", "wspomaganie (?)", 0x08, 2, "oba", "?"), ("hamulec", "hamulec", 0x08, 3, "oba", "OK P2P"),
    ("vtec_cis", "ciśnienie VTEC (?)", 0x08, 7, "P2P", "?"), ("scs", "zworka SCS", 0x09, 3, "oba", "?"),
    ("vtec_zaw", "zawór VTEC", 0x0A, 2, "P2P", "OK P2P"), ("pompa", "pompa paliwa", 0x0B, 0, "oba", "OK P2P"),
    ("ac_spr", "sprzęgło A/C", 0x0B, 1, "oba", "OK P2P"), ("mil", "MIL", 0x0B, 5, "oba", "OK P2P"),
    ("grz_o2", "grzałka O2 (?)", 0x0B, 6, "oba", "?"), ("altc", "pełne ładowanie ALTC (?)", 0x0C, 0, "oba", "?"),
    ("vtec_on", "VTEC włączony (?)", 0x0C, 3, "P2P", "?"), ("petla", "pętla zamknięta", 0x0F, 0, "oba", "OK P2P"))
FLAG_PREFIX = "Honda flaga: "


def honda_flags(mem, profile=None):
    """{klucz: 0/1} dla flag, ktorych bajt jest w mem i ktore maja sens dla profilu ECU."""
    pr = profile or ecu_profile()
    return {k: mem[a] >> b & 1 for k, _d, a, b, who, _s in HONDA_FLAGS if a in mem and (who == "oba" or who == pr)}


ECU_ID_ADDR, ECU_ID_LEN = 0x78, 8
KNOWN_IDS = {"10 99 0A 04 24 00 03 01": ("P2P", "2000 Civic EX, D16Y8 (github.com/olosnoks/hon-diy-data)"),
             "00 96 07 04 04 00 03 00": ("", "to samo ECU co w skanie z 27.12.2026")}


# 5.8: bajty 78-7C wg bazy HondaDiagnosticSuite (HIPOTEZA - baza moze nie dotyczyc rocznika 1996 po K-line; rozstrzyga naklejka 37820-...)
KNOWN_ID_PREFIX = {"00 96 07 04 04": "P2E-A010 (wg HondaDiagnosticSuite, niepotwierdzone)"}


def ecu_id_desc(i):
    """Opis identyfikatora 78-7F: znany caly identyfikator i/lub dopasowanie bajtow 78-7C do bazy."""
    d = KNOWN_IDS.get(i, ("", "nieznany"))[1]
    p = KNOWN_ID_PREFIX.get(i[:14]) if i else None
    return f"{p}; {d}" if p and d != "nieznany" else (p or d)


def ecu_id(mem):
    """Stale bajty 78..7F jako tekst hex (0x76-77 to cel biegu jalowego, nie identyfikator)."""
    if not all(ECU_ID_ADDR + i in mem for i in range(ECU_ID_LEN)):
        return ""
    return hx([mem[ECU_ID_ADDR + i] for i in range(ECU_ID_LEN)])


def ecu_detect(mem, dtcs=None, pid01=None, engine="D16Y7"):
    """Rozpoznanie ECU: zbiera poszlaki (nie dowod - numer czesci jest tylko na naklejce 37820-xxx).
    Zwraca (werdykt 'P2E'/'P2P'/'', punkty {..}, linie)."""
    sc = {"P2E": 0, "P2P": 0}; L = []

    def add(who, n, txt):
        sc[who] += n; L.append(f"  {who} +{n}: {txt}")

    i = ecu_id(mem)
    if i:
        who, _desc = KNOWN_IDS.get(i, ("", "nieznany"))
        L.append(f"  identyfikator 78-7F: {i}  ({ecu_id_desc(i)})")
        if who:
            add(who, 5, "identyfikator jak w znanym ECU")
        elif any(v[0] == "P2P" for v in KNOWN_IDS.values()):
            L.append("     inny niz jedyny znany P2P (10 99 0A 04 24 00 03 01) - samo to nie rozstrzyga")
    k = mem.get(0x3C)
    if k is not None:
        if k == 0xFF:
            add("P2E", 3, "0x3C = FF (kanal spalania stukowego bez sygnalu); dwa znane ECU D16Y8 podaja tu 01..0B")
        elif 1 <= k <= 0x20:
            add("P2P", 3, f"0x3C = {k:02X} jak w znanych ECU D16Y8 (01..0B)")
    f = mem.get(0x0A)
    if f is not None:
        if f >> 4 & 1:
            add("P2P", 1, f"0x0A bit 4 = 1 ({f:02X}) jak w dwoch znanych ECU D16Y8")
        else:
            add("P2E", 1, f"0x0A bit 4 = 0 ({f:02X}); w dwoch znanych ECU D16Y8 stale 1")
    if pid01 and len(pid01) >= 3:
        if pid01[2] & 0x04:
            add("P2P", 1, "monitor EVAP zgloszony w PID 01 (jak 2000 Civic EX)")
        else:
            L.append("  PID 01: brak monitora EVAP (P2P z 2000 r. go ma; dla rocznika 1996 nie rozstrzyga)")
    if dtcs is not None:
        bad = [c for c in dtcs if c in ("P0325", "P1253", "P1259", "P1508", "P1509")]
        if bad:
            add("P2P", 3, "kody " + ", ".join(bad) + " - ECU szuka czujnika stukowego / VTEC / zaworu IACV innego typu")
        elif engine == "D16Y7":
            add("P2E", 2, "brak kodow P0325 / P1259 / P1508 na silniku D16Y7 (P2P zglaszalby brak czujnika stukowego)")
    d = sc["P2E"] - sc["P2P"]
    v = "P2E" if d >= 3 else ("P2P" if d <= -3 else "")
    L.append("  WYNIK: " + (f"najpewniej {v} (P2E {sc['P2E']} : P2P {sc['P2P']} pkt) - wniosek z poszlak, potwierdza go tylko naklejka ECU"
                            if v else f"nierozstrzygniete (P2E {sc['P2E']} : P2P {sc['P2P']} pkt) - wybierz profil recznie w Ustawieniach"))
    return v, sc, L


HONDA_DEFAULT_BLOCKS = "00:10,10:10,20:10"
HONDA_SLOW_BLOCKS = "90:10,A0:01,76:0A"      # petla, obciazenie, B1S2, cel jalowego, identyfikator - co kilka cykli


def honda_name(addr):
    if addr in HONDA_SENSORS:
        return HONDA_SENSORS[addr][0]
    for a, v in HONDA_SENSORS.items():
        if a < addr < a + v[2]:
            return HONDA_SENSORS[a][0] + " (2. bajt)"
    if 0x08 <= addr <= 0x0F:
        return "flagi"
    return HONDA_CANDIDATES.get(addr, "")


def honda_values(mem):
    """mem: {adres: bajt} -> {nazwa: wartosc} dla znanych adresow."""
    out = {}
    for a, (name, _, n, fn, _) in HONDA_SENSORS.items():
        if all(a + i in mem for i in range(n)):
            out[name] = fn([mem[a + i] for i in range(n)])
    return out


def honda_calc(v):
    """Wartosci wyliczane z danych Hondy. IDC = czas wtrysku * RPM / 1200 (zalozenie: wtrysk sekwencyjny,
    1 wtrysk na 2 obroty walu) - to prawdziwe wypelnienie z czasu wtrysku ECU, nie szacunek z MAP."""
    out = {}
    if "STFT" in v and "LTFT" in v:
        out["TFT"] = v["STFT"] + v["LTFT"]
    if "Wtrysk" in v and "RPM" in v:
        out["IDC"] = v["Wtrysk"] * v["RPM"] / 1200
    return out


def decode_mem(mem):
    lines = []
    for a, (name, unit, n, fn, st) in HONDA_SENSORS.items():
        if all(a + i in mem for i in range(n)):
            d = [mem[a + i] for i in range(n)]
            lines.append(f"0x{a:02X} {name:8s} {fn(d):8.1f} {unit:5s} (raw {hx(d)})  [{st}]")
    for a, desc in HONDA_CANDIDATES.items():
        if a in mem and a != HV["iacv_addr"]:
            lines.append(f"0x{a:02X} {'?':8s} {mem[a]:8d}       (raw {mem[a]:02X}, bity {mem[a]:08b})  {desc}")
    pr = ecu_profile()                                          # 0x3C, flagi i identyfikator
    if 0x3C in mem:
        lines.append(f"0x3C {'Stuk?':8s} {mem[0x3C]:8d}       (raw {mem[0x3C]:02X})  "
                     + ("FF = brak kanalu czujnika stukowego" if mem[0x3C] == 0xFF else "D16Y8: indeks 1..11 rosnacy z obrotami, nie napiecie"))
    fl = honda_flags(mem, pr)
    if fl:
        lines.append(f"flagi ({pr}): " + ", ".join(f"{k}={v}" for k, v in fl.items()))
    if ecu_id(mem):
        lines.append(f"identyfikator ECU 78-7F: {ecu_id(mem)}  ({ecu_id_desc(ecu_id(mem))})")
    return lines


def decode_honda(rows):
    """rows: {adres poczatkowy: bajty danych} -> linie tekstu."""
    return decode_mem({base + i: b for base, data in rows.items() for i, b in enumerate(data)})


def parse_blocks(s):
    """'00:10,10:10,20:10' -> [(0x00, 0x10), ...]. ECU odpowiada tylko na bloki do 16 B w jednej stronie
    (benchmark 27.12: 0x20/0x30/0x40 = cisza), wiec wieksze bloki sa dzielone, np. 00:30 -> 00:10,10:10,20:10."""
    out = []
    for part in (s or HONDA_DEFAULT_BLOCKS).replace(" ", "").split(","):
        if not part:
            continue
        a, _, n = part.partition(":")
        a, n = int(a, 16), int(n or "10", 16)
        if not (0 <= a <= 0xFF and 0 < n <= 0x100 and a + n <= 0x100):
            raise ValueError(f"blok '{part}': adres 00..FF, razem do 100 hex")
        while n > 0:
            k = min(n, 0x10 - (a & 0x0F)); out.append((a, k)); a += k; n -= k
    return out or [(0, 0x10), (0x10, 0x10), (0x20, 0x10)]


def honda_read_blocks(link, blocks):
    """Czyta bloki w trybie Hondy. Zwraca (mem, liczba_bledow)."""
    mem = {}; fails = 0
    for a, n in blocks:
        d, _ = link.honda_read(a, n)
        if d is None:
            fails += 1; continue
        for i, b in enumerate(d):
            mem[a + i] = b
    return mem, fails


def probe_honda(link, out, stop=lambda: False):
    """Wejscie w tryb Hondy (sekwencja potwierdzona w Twoim aucie) + odczyt 00..2F."""
    out("=== Sonda protokolu Hondy (KKL, tylko odczyt) ===")
    out("  sekwencja: ISO 5 baud (33) -> ramka AF z F5 -> 20 05 adres 10 @ 10400")
    ok, _ = link.honda_enter(out=out)
    if not ok:
        out("  WYNIK: brak potwierdzenia EF. Zaplon ON? Kabel na pinie 7? (po tescie wylacz/wlacz zaplon)")
        link.close(); return False
    rows = {}
    for addr in (0x00, 0x10, 0x20):
        if stop():
            break
        t = time.perf_counter(); d, r = link.honda_read(addr, 0x10); ms = (time.perf_counter() - t) * 1000
        out(f"    {hx(honda_frame(addr, 0x10))} -> {hx(r) or 'brak'}  ({ms:.0f} ms)")
        if d is not None:
            rows[addr] = d
    for line in decode_honda(rows):
        out("      " + line)
    out("  WYNIK: " + ("ECU odpowiada w protokole Hondy." if rows else "wejscie OK, ale brak danych"))
    link.close()
    return bool(rows)


def _step_obd(link, out, req):
    frames, raw = link.request(bytes(req))
    ok = any(payload(f)[:1] == bytes([req[0] + 0x40]) for f in frames)
    txt = " | ".join(hx(payload(f)) for f in frames) if frames else (hx(raw) or "brak")
    if ok and req[0] == 1 and len(req) == 2:
        p = next(payload(f) for f in frames if payload(f)[:1] == bytes([0x41]))
        txt += f"  = {decode(req[1], p[2:])}"
    out(f"    OBD {hx(req)} -> {txt}")
    return ok


def honda_entry_analysis(link, out, stop=lambda: False):
    """Ktore elementy wejscia sa konieczne - odpowiedz na pytanie, czy ELM327/Car Scanner moga to powtorzyc."""
    out("=== Analiza wejscia w protokol Hondy (KKL, ok. 50 s, tylko odczyt) ===")
    out("  Kazdy wariant zaczyna od nowej inicjalizacji ISO (5.3 s ciszy przed kazdym).")
    R = {}

    def wake(fr, label):
        def f():
            ok = link._send(fr, 5)
            r = link._read_silence(0.3, 30); link.last_io = time.perf_counter()
            okk = ok and any(payload(x)[:1] == b"\xEF" for x in parse_frames(r))
            out(f"    {label} {hx(fr)} -> {hx(r) or 'brak'}" + ("   [EF]" if okk else ""))
            if okk:
                link.mode = "honda"; link.pause(300)
            return okk
        return f

    def hread(addr, n=0x10, tail=b"", label=""):
        def f():
            d, r = link.honda_read(addr, n, tail=tail)
            out(f"    Honda {hx(honda_frame(addr, n) + tail)}{label} -> "
                + (f"OK, dane {hx(d[:8])}{' ...' if len(d) > 8 else ''}" if d is not None else (hx(r) or "brak")))
            return d is not None
        return f

    def obd(req):
        return lambda: _step_obd(link, out, req)

    def gapread(p4, addr=0x00, n=0x10):
        """20 05 00 10 CB 00 z odstepem p4 ms miedzy bajtami - bez kontroli echa (kolizja jest mozliwa)."""
        def f():
            fr = honda_frame(addr, n) + b"\x00"
            s = link.ser; s.reset_input_buffer()
            for i, b in enumerate(fr):
                s.write(bytes([b]))
                if i < len(fr) - 1:
                    wait_ms(p4)
            raw = link._read_silence(0.3, 30); link.last_io = link.last_bus = time.perf_counter()
            d, kind = honda_reply_any(raw[len(fr) - 1:], n)
            echo_ok = raw[:len(fr) - 1] == fr[:-1]
            out(f"    Honda {hx(fr)} odstep {p4} ms -> {hx(raw) or 'brak'}")
            out(f"      echo pierwszych 5 B: {'OK' if echo_ok else 'ZNIEKSZTALCONE (kolizja)'}; "
                + (f"dane OK ({kind})" if d is not None else "brak poprawnej odpowiedzi"))
            if d is None:                                # czy sesja przezyla?
                alive = link.honda_read(0x00, 0x10)[0] is not None
                out(f"      sesja po probie: {'zyje' if alive else 'ZERWANA -> ponowne wejscie'}")
                if not alive:
                    link.honda_enter()
            return d is not None
        return f

    def idle_read(ms):
        def f():
            link.pause(ms)
            d, _ = link.honda_read(0x00, 0x10)
            out(f"    po {ms / 1000:.1f} s ciszy: odczyt Hondy -> {'OK' if d is not None else 'brak (sesja wygasla)'}")
            if d is None:
                link.honda_enter()                       # nowa sesja, zeby kolejny krok mial sens
            return d is not None
        return f

    def keepalive(ms):
        def f():
            link.pause(ms / 2); _step_obd(link, out, [0x01, 0x00]); link.pause(ms / 2)
            d, _ = link.honda_read(0x00, 0x10)
            out(f"    {ms / 1000:.0f} s z jednym 0100 w srodku: odczyt Hondy -> {'OK' if d is not None else 'brak'}")
            return d is not None
        return f

    variants = [
        ("A", "wzorzec: F5 -> odczyt -> 010C -> odczyt (czy OBD i Honda dzialaja w jednej sesji)",
         [("af", wake(HONDA_WAKE_F5, "AF/F5")), ("r1", hread(0x00)), ("obd", obd([0x01, 0x0C])), ("r2", hread(0x00))]),
        ("B", "najpierw 0100, potem F5 ",
         [("obd", obd([0x01, 0x00])), ("af", wake(HONDA_WAKE_F5, "AF/F5")), ("r1", hread(0x00))]),
        ("C", "ramka AF z testerem F1 (standardowy naglowek Car Scannera)",
         [("af", wake(HONDA_WAKE_F1, "AF/F1")), ("r1", hread(0x00))]),
        ("D", "bez ramki AF - od razu odczyt 20 05",
         [("r1", hread(0x00))]),
        ("E", "F5 -> odczyt z dodatkowym bajtem 00 na koncu (tak wysle ELM327) -> zwykly odczyt",
         [("af", wake(HONDA_WAKE_F5, "AF/F5")), ("r1", hread(0x00, tail=b"\x00", label=" (+00 jak ELM)")),
          ("r2", hread(0x10))]),
        ("F", "forma ELM z odstepami miedzy bajtami 1 / 2 / 5 ms (ELM nie nadaje bajtow jednym ciagiem)",
         [("af", wake(HONDA_WAKE_F5, "AF/F5")), ("g1", gapread(1)), ("g2", gapread(2)), ("g5", gapread(5)),
          ("r2", hread(0x10))]),
        ("G", "czas zycia sesji Hondy: cisza 2 s / 4.5 s; podtrzymanie zapytaniem OBD 0100 (jak keep-alive ELM)",
         [("af", wake(HONDA_WAKE_F5, "AF/F5")), ("r1", hread(0x00)), ("w2", idle_read(2000)),
          ("ka", keepalive(3000)), ("w45", idle_read(4500))]),
    ]
    for key, desc, steps in variants:
        if stop():
            break
        out(f"  [{key}] {desc}")
        link.close()
        if not link.init_5baud():
            out("    inicjalizacja ISO nieudana - pomijam"); R[key] = None; continue
        R[key] = {}
        for name, fn in steps:
            if stop():
                break
            R[key][name] = fn()
    link.close()
    g = lambda k, s: bool(R.get(k) and R[k].get(s))
    out("  WNIOSKI:")
    out(f"   - wejscie F5 (wzorzec): {'dziala' if g('A', 'r1') else 'NIE dziala w tej probie'}")
    if R.get("A"):
        out(f"   - OBD w trybie Hondy: {'TAK' if g('A', 'obd') else 'nie'}; Honda po zapytaniu OBD: "
            f"{'TAK' if g('A', 'r2') else 'nie'}")
    if R.get("B"):
        out(f"   - F5 po wczesniejszym 0100: {'dziala' if g('B', 'r1') else 'NIE (ramka AF musi byc pierwsza po inicjalizacji)'}")
    if R.get("C"):
        out(f"   - tester F1 zamiast F5: {'dziala (Car Scanner moze wejsc standardowym naglowkiem)' if g('C', 'r1') else 'nie - potrzebny naglowek 686AF5'}")
    if R.get("D"):
        out(f"   - bez ramki AF: {'odczyt dziala - ramka AF niepotrzebna' if g('D', 'r1') else 'brak - ramka AF jest konieczna'}")
    if R.get("E"):
        out(f"   - odczyt z dodatkowym 00 bez odstepow (forma ELM): {'ECU akceptuje' if g('E', 'r1') else 'ECU NIE akceptuje'}; "
            f"sesja potem: {'dziala' if g('E', 'r2') else 'nie dziala'}")
    if R.get("F"):
        ok_g = [p for p, k in ((1, "g1"), (2, "g2"), (5, "g5")) if g("F", k)]
        out(f"   - forma ELM z odstepami: dziala przy {', '.join(f'{p} ms' for p in ok_g) if ok_g else 'zadnym'} "
            "(ECU odpowiada juz po 5. bajcie; przy wiekszym odstepie dodatkowe 00 od ELM wpada w odpowiedz)")
    if R.get("G"):
        out(f"   - sesja Hondy po 2 s ciszy: {'zyje' if g('G', 'w2') else 'wygasa'}; podtrzymanie przez 0100: "
            f"{'TAK' if g('G', 'ka') else 'nie'}; po 4.5 s ciszy: {'zyje' if g('G', 'w45') else 'wygasa'}")
    out("  Dla ELM327/Car Scanner potrzebne sa jednoczesnie: wejscie (A lub C), akceptacja formy ELM (E)")
    out("  oraz to, ze ELM pokaze odpowiedz 00 13 ... (sprawdza to test 'Honda przez ELM v2').")
    return R


def _dump(link, out, stop, n=0x10, max_reenter=2):
    """Jeden pelny odczyt 00..FF blokami n. Zwraca (mem, brakujace_bloki)."""
    mem = {}; missing = []; reenter = 0
    for a in range(0, 0x100, n):
        if stop():
            break
        d, _ = link.honda_read(a, n)
        if d is None:
            chk, _ = link.honda_read(0x00, 1)           # czy sesja Hondy dalej zyje?
            if chk is None and reenter < max_reenter:
                reenter += 1
                if out:
                    out(f"    blok {a:02X}: brak, sesja zerwana -> ponowne wejscie")
                ok, _ = link.honda_enter()
                if ok:
                    d, _ = link.honda_read(a, n)
        if d is None:
            missing.append(a); continue
        for i, b in enumerate(d):
            mem[a + i] = b
    return mem, missing


def print_mem(mem, out):
    out("        " + " ".join(f"+{i:X}" for i in range(16)))
    for row in range(0, 0x100, 0x10):
        if not any(row + i in mem for i in range(16)):
            out(f"  {row:02X}:   (brak odpowiedzi)"); continue
        out(f"  {row:02X}:   " + " ".join(f"{mem[row + i]:02X}" if row + i in mem else "--" for i in range(16)))


def honda_mem_scan(link, out, snapshots=5, stop=lambda: False, csv_path=None, label="", verbose=True):
    """Skan pamieci 00..FF (tylko odczyt 20 05). Kilka zrzutow -> ktore bajty sa stale, a ktore sie zmieniaja.
    Zwraca liste zrzutow [(t, mem)]."""
    if verbose:
        out(f"=== Skan pamieci ECU (protokol Hondy, tylko odczyt, {snapshots} zrzut(y)){' - ' + label if label else ''} ===")
    if not link.honda_alive():
        ok, _ = link.honda_enter(out=out if verbose else None)
        if not ok:
            out("  brak wejscia w tryb Hondy - skan przerwany"); link.close(); return []
    snaps = []; t0 = time.perf_counter()
    for k in range(max(1, snapshots)):
        if stop():
            break
        mem, missing = _dump(link, out if verbose and k == 0 else None, stop)
        snaps.append((time.perf_counter() - t0, mem))
        if verbose and k == 0:
            out(f"  zrzut 1: {len(mem)} bajtow w {snaps[0][0]:.1f} s; bloki bez odpowiedzi: "
                + (" ".join(f"{a:02X}" for a in missing) or "brak"))
    if not snaps:
        return []
    first = snaps[-1][1]
    if verbose:
        print_mem(first, out)
        for ln in decode_mem(first):
            out("    " + ln)
    if len(snaps) > 1 and verbose:
        var = []
        for a in sorted(first):
            vs = [m[a] for _, m in snaps if a in m]
            if len(set(vs)) > 1:
                var.append(f"{a:02X}:{min(vs):02X}..{max(vs):02X}({len(set(vs))})")
        out(f"  bajty zmienne w {len(snaps)} zrzutach ({snaps[-1][0]:.0f} s): {len(var)}, stale: {len(first) - len(var)}")
        for i in range(0, len(var), 6):
            out("    " + "  ".join(var[i:i + 6]))
    if csv_path:
        import os
        new = not os.path.exists(csv_path)
        with open(csv_path, "a", encoding="utf-8") as f:
            if new:
                f.write("t_s;etykieta;" + ";".join(f"{a:02X}" for a in range(0x100)) + "\n")
            for t, m in snaps:
                f.write(f"{t:.2f};{label};" + ";".join(f"{m[a]:02X}" if a in m else "" for a in range(0x100)) + "\n")
        if verbose:
            out(f"  CSV zrzutow: {csv_path}")
    return snaps


def honda_diff(snaps_a, snaps_b, out, la="A", lb="B"):
    """Porownanie zrzutow A i B. 'Pewna zmiana' = zakresy wartosci w A i w B sie nie pokrywaja."""
    out(f"=== Roznice pamieci {la} -> {lb} ({len(snaps_a)} i {len(snaps_b)} zrzutow) ===")
    A = {}; B = {}
    for _, m in snaps_a:
        for k, v in m.items():
            A.setdefault(k, set()).add(v)
    for _, m in snaps_b:
        for k, v in m.items():
            B.setdefault(k, set()).add(v)
    sure, noisy = [], []
    for a in sorted(set(A) & set(B)):
        if A[a] == B[a] and len(A[a]) == 1:
            continue
        if A[a].isdisjoint(B[a]):
            sure.append(a)
        elif len(A[a] | B[a]) > 1:
            noisy.append(a)
    if not sure:
        out("  brak pewnych zmian (rozne wartosci tylko w bajtach, ktore zmieniaja sie same)")
    for a in sure:
        va, vb = sorted(A[a]), sorted(B[a])
        line = f"  0x{a:02X} {'/'.join(f'{x:02X}' for x in va)} -> {'/'.join(f'{x:02X}' for x in vb)}"
        if len(va) == 1 and len(vb) == 1:
            x = va[0] ^ vb[0]
            bits = [i for i in range(8) if x >> i & 1]
            line += f"   bity: {bits}" + ("  <- pojedynczy bit = prawdopodobnie przelacznik/flaga" if len(bits) == 1 else "")
        nm = honda_name(a)
        out(line + (f"   [{nm}]" if nm else ""))
    if noisy:
        out("  zmienne same z siebie (pomin): " + " ".join(f"{a:02X}" for a in noisy[:40]) + (" ..." if len(noisy) > 40 else ""))
    return sure


def err_upper(k, n, conf=0.95):
    """Gorna granica odsetka bledow (Clopper-Pearson, jednostronnie, 95 %) przy k bledach na n probach, w %.
    0 na 100 -> ok. 3 %, 0 na 10 -> ok. 26 %."""
    if n <= 0:
        return 100.0
    if k >= n:
        return 100.0
    a = 1.0 - conf

    def cdf(p):                                            # P(X <= k), X ~ Bin(n, p)
        s, term = 0.0, (1.0 - p) ** n
        for i in range(k + 1):
            if i:
                term *= (n - i + 1) / i * p / (1.0 - p)
            s += term
        return s
    lo, hi = k / n, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if cdf(mid) > a:
            lo = mid
        else:
            hi = mid
    return hi * 100.0


def err_txt(k, n):
    u = err_upper(k, n)
    return f"bledy {k}/{n} (odsetek {'ponizej' if k == 0 else 'do'} ok. {u:.1f} %, 95 %)" if u < 10 else \
        f"bledy {k}/{n} (odsetek {'ponizej' if k == 0 else 'do'} ok. {u:.0f} %, 95 %)"


HONDA_BENCH_REP = 100                                      # 5.8: 10 powtorzen ograniczalo odsetek bledow tylko do ok. 26 %


def honda_bench(link, out, stop=lambda: False):
    """Rozmiar bloku i najkrotsza stabilna przerwa miedzy zapytaniami Hondy."""
    out("=== Benchmark protokolu Hondy (KKL) ===")
    ok, _ = link.honda_enter(out=out)
    if not ok:
        out("  brak wejscia w tryb Hondy"); link.close(); return {}
    R = {"max_n": 0}
    out("1) Rozmiar bloku (jedno zapytanie, adres 00):")
    for n in (0x10, 0x20, 0x30, 0x40):
        if stop():
            break
        t = time.perf_counter(); d, r = link.honda_read(0x00, n, pause_ms=55); ms = (time.perf_counter() - t) * 1000
        out(f"   0x{n:02X} ({n:2d} B): {'OK' if d is not None else 'brak (' + (hx(r) or 'cisza') + ')'}  {ms:.0f} ms")
        if d is not None:
            R["max_n"] = n
        elif not link.honda_read(0x00, 1, pause_ms=55)[0] and not link.honda_enter()[0]:
            out("   sesja zerwana - koniec testu"); link.close(); return R
    d, r = link.honda_read(0x08, 0x10, pause_ms=55)           # czy blok moze przejsc przez granice 16 B (08..17)?
    out(f"   0x10 od adresu 08 (przez granice strony): {'OK' if d is not None else 'brak - czytaj tylko w obrebie x0..xF'}")
    R["cross"] = d is not None
    if d is None and link.honda_read(0x00, 1, pause_ms=55)[0] is None and not link.honda_enter()[0]:
        out("   sesja zerwana - koniec testu"); link.close(); return R
    out(f"2) Przerwa przed zapytaniem (blok 0x10, {HONDA_BENCH_REP} powtorzen; ok. 1 min):")
    res = []
    for pause in (55, 30, 15, 5, 0):
        if stop():
            break
        ts = []; f = 0
        for _ in range(HONDA_BENCH_REP):
            if stop():
                break
            t = time.perf_counter(); d, _ = link.honda_read(0x00, 0x10, pause_ms=pause)
            ts.append((time.perf_counter() - t) * 1000); f += d is None
        if not ts:
            break
        avg = sum(ts) / len(ts); res.append((pause, avg, f))
        R.setdefault("errors", {})[pause] = (f, len(ts))
        out(f"   przerwa {pause:2d} ms -> {avg:5.0f} ms/zapytanie  {err_txt(f, len(ts))}")
        if f and not link.honda_alive():
            if not link.honda_enter()[0]:
                out("   nie udalo sie wejsc ponownie - koniec"); break
    good = [r for r in res if r[2] == 0]
    if good:
        b = min(good, key=lambda r: r[1]); safe = min(55, max(b[0] + 15, 20)) if b[0] < 55 else 55
        R["pause"] = b[0]; R["safe_pause"] = safe
        out(f"  Najszybsza stabilna przerwa: {b[0]} ms ({b[1]:.0f} ms/zapytanie). Do Live z zapasem: {safe} ms "
            f"(Ustawienia -> 'Przerwa Hondy').")
    if R["max_n"]:
        R["blocks"] = HONDA_DEFAULT_BLOCKS                # parse_blocks i tak dzieli na 16 B
        out(f"  Live: bloki '{HONDA_DEFAULT_BLOCKS}' (3 zapytania).")
    link.close()
    return R


P3_STEPS = (("dziś: cisza 60 ms (koniec ramki = cisza)", False, 55), ("koniec ramki po długości, P3 55 ms (norma)", True, 55),
            ("koniec ramki po długości, P3 40 ms", True, 40), ("koniec ramki po długości, P3 25 ms", True, 25))


def p3_test(link, out, stop=lambda: False, n=100, pid=0x0C):
    """5.11: test do auta (KKL, OBD2). Ten sam PID n razy w 4 ustawieniach: dzisiejsze (cisza 60 ms) i koniec ramki po
    dlugosci z P3 55 / 40 / 25 ms. Norma ISO 9141-2: P3 >= 55 ms - nizsze wartosci to test tolerancji ECU (HIPOTEZA zysku
    ok. 30 % przy 25 ms). Ustawienia wracaja do poprzednich, wynik tylko w raporcie."""
    cfg = link.cfg; orig = {k: cfg.get(k) for k in ("kkl_len_end", "kkl_p3_ms")}; res = []
    out(f"=== Test P3 (KKL, OBD2 01{pid:02X}, {n} powtórzeń na ustawienie, ok. 1–2 min) ===")
    out("  Poniżej 55 ms to mniej niż wymaga norma ISO 9141-2 – sprawdzamy tylko, czy to ECU toleruje.")
    try:
        if not link.ensure("3"):
            out("  brak inicjalizacji ISO 9141-2 (zapłon ON?)"); return res
        for label, len_end, p3 in P3_STEPS:
            if stop():
                break
            cfg["kkl_len_end"] = len_end; cfg["kkl_p3_ms"] = p3
            ts = []; f = 0; reinit = 0
            for _ in range(n):
                if stop():
                    break
                t = time.perf_counter(); d = link.get_pid(pid); ts.append((time.perf_counter() - t) * 1000); f += d is None
                if d is None and not (link.session and time.perf_counter() - link.last_io < 4.5):
                    reinit += 1
                    if not link.ensure("3"):
                        out("  sesja zerwana, ponowna inicjalizacja nieudana - koniec"); break
            if not ts:
                break
            avg = sum(ts) / len(ts); res.append((label, len_end, p3, avg, f, len(ts)))
            out(f"  {label:44s} {avg:5.0f} ms/PID  {err_txt(f, len(ts))}" + (f", ponowne init {reinit}" if reinit else ""))
    finally:
        cfg.update(orig)
        if orig["kkl_len_end"] is None:
            cfg.pop("kkl_len_end", None)
        if orig["kkl_p3_ms"] is None:
            cfg.pop("kkl_p3_ms", None)
    base = next((r for r in res if not r[1]), None); good = [r for r in res if r[1] and r[4] == 0]
    out("  WNIOSEK (z tego pomiaru):")
    if base and good:
        b = min(good, key=lambda r: r[3])
        out(f"   - najszybsze bez błędów: {b[0]} = {b[3]:.0f} ms/PID wobec {base[3]:.0f} ms dziś (o {(1 - b[3] / base[3]) * 100:.0f} % krócej)")
        out("   - włączenie: Ustawienia → KKL 'koniec ramki po długości' + P3. Wartość < 55 ms tylko, jeśli kilka testów da 0 błędów.")
    elif base:
        out("   - żadne nowe ustawienie nie przeszło bez błędów – zostaw obecne.")
    out("  Ustawienia przywrócone.")
    return res


def _fit(pairs):
    n = len(pairs)
    if n < 3 or len({p[0] for p in pairs}) < 3:
        return None
    sx = sum(p[0] for p in pairs); sy = sum(p[1] for p in pairs)
    sxx = sum(p[0] ** 2 for p in pairs); sxy = sum(p[0] * p[1] for p in pairs)
    den = n * sxx - sx * sx
    if not den:
        return None
    a = (n * sxy - sx * sy) / den
    return a, (sy - a * sx) / n


def _obd_vals(link, pids=(0x0C, 0x05, 0x0B, 0x0E, 0x14)):
    o = {}
    for pid in pids:
        frames, _ = link.request(bytes([0x01, pid]))
        for fr in frames:
            p = payload(fr)
            if len(p) >= 3 and p[0] == 0x41 and p[1] == pid:
                o[pid] = pid_value(pid, p[2:])
    return o


def honda_vs_obd(link, out, n=6, stop=lambda: False):
    """OBD i Honda w trybie Hondy nie dzialaja razem (log 27.12: OBD w trybie Hondy = brak).
    Dlatego kazda para to osobna sesja: init ISO -> OBD (010C 0105 010B 010E 0114) -> ramka AF/F5 -> Honda 00..2F.
    Obie strony czytane w ok. 1 s. Najpierw sprawdzamy, czy ECU przyjmie nowa inicjalizacje juz po 0.5 s ciszy."""
    out(f"=== Porownanie Honda vs OBD2 ({n} par, osobna sesja na kazda pare) ===")
    out("  Trzymaj STALE obroty w czasie kazdej pary (np. jalowy, potem ok. 2500 rpm) - para trwa ok. 1 s.")
    ign = []; o2 = []; quick = None
    out("   RPM H/OBD     ECT H/OBD    MAP H/OBD    zaplon raw H/OBD     O2 raw H / OBD V")
    i = 0; fails = 0
    while i < n and fails < 3:
        if stop():
            break
        link.close()
        if quick is not False:                          # proba szybkiego ponownego wejscia
            link.quick_quiet_ms = 500
        try:
            kb = link.init_5baud()
        finally:
            link.quick_quiet_ms = None
        if quick is None:
            quick = bool(kb)
            out(f"  ponowna inicjalizacja po 0.5 s ciszy: {'DZIALA (para co ok. 4 s)' if quick else 'nie - czekam 5.3 s (para co ok. 9 s)'}")
        if not kb:
            if not link.init_5baud():
                fails += 1; continue
        t0 = time.perf_counter()
        o = _obd_vals(link)
        if not o:
            fails += 1; out("  OBD bez odpowiedzi"); continue
        ok, _ = link.honda_enter_now()
        if not ok:
            fails += 1; out("  brak EF po OBD"); continue
        mem, _ = honda_read_blocks(link, [(0x00, 0x10), (0x10, 0x10), (0x20, 0x10)])
        dt = time.perf_counter() - t0
        h = honda_values(mem)
        g = lambda d, k, fmt="{:.0f}": fmt.format(d[k]) if k in d and d[k] is not None else "-"
        out(f"   {g(h, 'RPM'):>5}/{g(o, 0x0C):<6}  {g(h, 'ECT'):>4}/{g(o, 0x05):<5}  {g(h, 'MAP'):>4}/{g(o, 0x0B):<5}  "
            f"{(f'{mem[0x26]:02X}' if 0x26 in mem else '-'):>3} {g(h, 'Zaplon', '{:.1f}'):>5}/{g(o, 0x0E, '{:.1f}'):<6}  "
            f"{(f'{mem[0x15]:02X}' if 0x15 in mem else '-'):>3} / {g(o, 0x14, '{:.2f}')}   ({dt:.1f} s)")
        if 0x26 in mem and 0x0E in o:
            ign.append((mem[0x26], o[0x0E]))
        if 0x15 in mem and 0x14 in o:
            o2.append((mem[0x15], o[0x14]))
        i += 1
    link.close()
    fit = _fit(ign)
    if fit:
        a, b = fit
        out(f"  Zaplon: OBD ~ {a:.3f} * raw {b:+.2f}  (obecny wzor: (raw - {HV['ign_off']:g}) / {HV['ign_div']:g})")
        if a > 0.05:
            out(f"  Ustawienia -> Warianty -> Zaplon Hondy: przesuniecie {-b / a:.0f}, dzielnik {1 / a:.1f} "
                "(wpisz, jesli obroty byly stale w kazdej parze)")
    elif ign:
        out(f"  Zaplon: za malo roznych wartosci raw ({len({p[0] for p in ign})}) - zmien obroty miedzy parami.")
    fit2 = _fit(o2)
    if fit2:
        out(f"  O2: OBD[V] ~ {fit2[0]:.4f} * raw {fit2[1]:+.3f}  (obecny wzor Hondy: raw/51.3 = 0.0195 * raw)")
        out("  Uwaga: O2 zmienia sie szybciej niz para odczytow (ok. 1 s) - dopasowanie orientacyjne.")
    return {"ign": ign, "o2": o2, "quick_reinit": quick}


INIT_ADDRS = (0x33, 0x13, 0x7A, 0x10, 0x11, 0x01)


def init_addr_scan(link, out, addrs=INIT_ADDRS, stop=lambda: False):
    """Inicjalizacja 5 baud na rozne adresy (33 = OBD2). Pokazuje, czy ECU ma inne 'wejscia'."""
    out("=== Skan adresow inicjalizacji 5 baud (ok. 8 s na adres) ===")
    found = []
    for a in addrs:
        if stop():
            break
        link.close()
        kb = link.init_5baud(a)
        if kb:
            frames, raw = link.request(bytes([0x01, 0x00]))
            out(f"  adres 0x{a:02X}: ODPOWIADA, KB {kb[0]:02X} {kb[1]:02X}; 0100 -> "
                + (" | ".join(hx(payload(f)) for f in frames) if frames else (hx(raw) or "brak")))
            found.append((a, kb))
        else:
            out(f"  adres 0x{a:02X}: brak odpowiedzi")
    link.close()
    out("  WYNIK: " + (", ".join(f"0x{a:02X} (KB {k[0]:02X} {k[1]:02X})" for a, k in found) or "zaden adres nie odpowiedzial"))
    out("  Tylko 0x33 = OBD2. Car Scanner i ELM327 inicjalizuja ISO 9141-2 zawsze na 0x33 (ELM: ATIIA zmienia adres).")
    return found


# ------------------------------------------------------------------ rozpoznanie ECU, warianty ramki AF, szybka sonda, podsluch
def ecu_probe(link, out, stop=lambda: False, engine="D16Y7"):
    """Rozpoznanie ECU (P2E / P2P) z OBD2 (kody, PID 01) i jednego odczytu 00..FF. Tylko odczyt. Zwraca werdykt."""
    out("=== Rozpoznanie ECU: P2E (bez VTEC) czy P2P (VTEC) - KKL, tylko odczyt ===")
    pid01 = None; codes = None
    if link.ensure("3"):
        pid01 = link.get_pid(0x01); codes = []
        for mode, mk in ((0x03, 0x43), (0x07, 0x47)):
            fr, _ = link.request([mode]); codes += decode_dtcs([payload(f) for f in fr], mk)
        out(f"  PID 01: {hx(pid01) if pid01 else 'brak'}; kody 03/07: {', '.join(codes) if codes else 'brak'}")
        ok, _ = link.honda_enter_now()
        if not ok:
            ok, _ = link.honda_enter(out=out)
    else:
        ok, _ = link.honda_enter(out=out)
    if not ok:
        out("  brak wejscia w tryb Hondy - rozpoznanie tylko z OBD2")
        mem = {}
    else:
        mem, _ = _dump(link, None, stop)
        out(f"  odczytano {len(mem)} bajtow; 08-0F: " + " ".join(f"{mem[a]:02X}" if a in mem else "--" for a in range(8, 16))
            + (f"; 3C: {mem[0x3C]:02X}" if 0x3C in mem else ""))
    link.close()
    v, _, lines = ecu_detect(mem, codes, pid01, engine)
    for ln in lines:
        out(ln)
    return v, mem


AF_GAPS = (0, 2, 5, 10, 15, 20)


def honda_af_variants(link, out, stop=lambda: False, gaps=AF_GAPS):
    """Bez rozgaleznika: ktore cechy ramki AF sa wazne dla ECU. Kazdy wariant = nowa sesja ISO, tylko odczyt.
    1) odstep miedzy bajtami (ELM nadaje z przerwami), 2) czy ECU odpowiada na OBD z testerem F5 (kontrola ATSH dla ELM),
    3) ramka AF bez inicjalizacji 5 baud (na P2P z hon-diy-data wystarcza - skraca wejscie o ok. 8 s)."""
    out("=== Warianty ramki AF (KKL, ok. 1-2 min, tylko odczyt) ===")
    R = {"gaps": {}, "f5": None, "direct": None}

    def fresh():
        link.close(); link.quick_quiet_ms = 600
        try:
            kb = link.init_5baud()
        finally:
            link.quick_quiet_ms = None
        return bool(kb or link.init_5baud())

    out("  1) OBD 0100 z naglowkiem testera F5 zamiast F1:")
    if fresh():
        fr, raw = link.request([0x01, 0x00], header=bytes([0x68, 0x6A, 0xF5]))
        R["f5"] = any(payload(f)[:2] == b"\x41\x00" for f in fr)
        out(f"     68 6A F5 01 00 C8 -> {hx(raw) or 'brak'}   => ECU {'ODPOWIADA' if R['f5'] else 'nie odpowiada'} testerowi F5")
        fr, raw = link.request([0x01, 0x00])
        out(f"     kontrola F1: {'OK' if any(payload(f)[:2] == bytes([0x41, 0]) for f in fr) else 'brak odpowiedzi'}")
    else:
        out("     inicjalizacja ISO nieudana - przerwano"); return R
    out("  2) Odstep miedzy bajtami ramki AF:")
    for g in gaps:
        if stop():
            break
        if not fresh():
            out(f"     {g:2d} ms: inicjalizacja nieudana"); continue
        link._send(HONDA_WAKE_F5, g); r = link._read_silence(0.35, 40); link.last_io = time.perf_counter()
        ok = any(payload(f)[:1] == b"\xEF" for f in parse_frames(r))
        R["gaps"][g] = ok
        out(f"     {g:2d} ms -> {hx(r) or 'brak'}   {'[EF]' if ok else ''}")
    out("  3) Ramka AF bez inicjalizacji 5 baud (po 5.5 s ciszy, zeby ECU zamknelo sesje):")
    dead = False
    for ms in (5500, 10000, 20000):                          # najpierw pewnosc, ze stara sesja wygasla (inaczej falszywe OK)
        if stop():
            break
        link.close(); link.pause(ms)
        if link.honda_read(0x00, 1)[0] is None:
            dead = True; break
        out(f"     po {ms / 1000:.1f} s ciszy ECU nadal jest w trybie Hondy - czekam dluzej")
    if dead and not stop():
        ok, r = link.honda_enter_direct()
        d = link.honda_read(0x00, 0x10)[0] if ok else None
        R["direct"] = d is not None
        out(f"     -> {hx(r) or 'brak'}; odczyt 00..0F: {'OK' if d is not None else 'brak'}")
    elif not dead:
        out("     nierozstrzygniete: sesja Hondy nie wygasla (wylacz i wlacz zaplon, powtorz)")
    link.close()
    good = [g for g, ok in R["gaps"].items() if ok]; bad = [g for g, ok in R["gaps"].items() if not ok]
    out("  WNIOSKI:")
    out(f"   - odstepy, przy ktorych ECU przyjmuje ramke AF: {', '.join(f'{g} ms' for g in good) or 'zadne'}"
        + (f"; odrzuca: {', '.join(f'{g} ms' for g in bad)}" if bad else ""))
    if good and bad and max(good) < min(bad):
        out(f"     => ramka AF musi isc szybciej niz ok. {min(bad)} ms/bajt. Porownaj z 'odstep ELM' z Diagnozy ELM.")
    elif good and not bad:
        out("     => odstep nie ma znaczenia: ELM nie przegrywa przez wolne nadawanie, tylko przez tresc ramki (naglowek / dlugosc).")
    out(f"   - OBD z testerem F5: {'dziala => w Diagnozie ELM ATSH686AF5 + 0100 musi dac odpowiedz' if R['f5'] else 'brak => jesli ELM z ATSH686AF5 dostaje odpowiedz na 0100, to klon ignoruje ATSH'}")
    out(f"   - wejscie bez 5 baud: {'DZIALA (opcja Szybkie wejscie w Ustawieniach)' if R['direct'] else ('nierozstrzygniete' if R['direct'] is None else 'nie - zostaje pelna inicjalizacja')}")
    return R


def o2_fast(link, out, seconds=20, csv_dir=None, stop=lambda: False, label=""):
    """Szybki test sondy B1S1 protokolem Hondy: sam bajt 0x15 (x/51.3 V) - ok. 20-30 probek/s zamiast 5-8 przez OBD2."""
    import cs_csv as CS
    out(f"=== Szybki test sondy O2 (Honda 0x15){' - ' + label if label else ''}: {seconds} s ===")
    if not link.honda_alive() and not link.honda_enter(out=out)[0]:
        out("  brak wejscia w tryb Hondy"); link.close(); return None
    w = CS.CsvWriter(csv_dir) if csv_dir else None
    pts = []; fails = 0; rpm = []; cl = []; t0 = time.perf_counter()
    try:
        while time.perf_counter() - t0 < seconds and not stop():
            d, _ = link.honda_read(0x15, 1)
            if d is None:
                fails += 1
                if fails >= 5:
                    if not link.honda_enter()[0]:
                        break
                    fails = 0
                continue
            fails = 0; v = d[0] / 51.3; pts.append((time.perf_counter() - t0, v))
            if w:
                w.write(CS.HONDA_CSV["O2"][0], v, "V")
            if len(pts) % 25 == 0:
                d, _ = link.honda_read(0x00, 0x10)
                if d:
                    rpm.append((d[0] * 256 + d[1]) / 4); cl.append(d[0x0F] & 1)
                    if w:
                        w.write(CS.HONDA_CSV["RPM"][0], rpm[-1], "rpm")
    finally:
        if w:
            w.close(); out(f"  CSV: {w.path}")
    if len(pts) < 20:
        out("  za malo probek"); return None
    if min(v for _, v in pts) > 2.0:
        out("  0x15 stoi na 3-4 V = wartosc startowa ECU (sonda zimna / silnik zgaszony) - powtorz na cieplym silniku"); return None
    r = o2_stats(pts); dur = r["dur"]
    out(f"  probek {r['n']} w {dur:.1f} s (co {r['dt'] * 1000:.0f} ms); {r['min']:.2f}..{r['max']:.2f} V, sr. {r['avg']:.2f} V")
    out(f"  pelnych cykli ubogo-bogato: {r['cycles']} = {r['hz']:.2f} Hz (okres {1 / r['hz']:.1f} s)" if r["hz"] else "  brak pelnych cykli ubogo-bogato")
    if r["t_lr"] is not None:
        out(f"  mediana czasu przejscia: ubogo->bogato {r['t_lr'] * 1000:.0f} ms, bogato->ubogo {r['t_rl'] * 1000:.0f} ms (progi 0.3/0.6 V)"
            if r["t_rl"] is not None else f"  przejscie ubogo->bogato {r['t_lr'] * 1000:.0f} ms")
    if rpm:
        out(f"  obroty sr. {sum(rpm) / len(rpm):.0f} rpm, petla zamknieta w {sum(cl) * 100 / len(cl):.0f} % odczytow")
    return r


def o2_stats(pts, lo=0.3, hi=0.6):
    """Cykle sondy z histereza lo/hi + czasy przejsc. pts: [(t, V)]."""
    vs = [v for _, v in pts]; dur = pts[-1][0] - pts[0][0]
    st = None; rich = 0; t_out = None; lr, rl = [], []
    for (t1, a), (t2, b) in zip(pts, pts[1:]):
        if a <= lo < b:
            t_out = ("lr", t1)
        elif a >= hi > b:
            t_out = ("rl", t1)
        if b >= hi:
            if st == "L":
                rich += 1
                if t_out and t_out[0] == "lr":
                    lr.append(t2 - t_out[1])
            st = "R"
        elif b <= lo:
            if st == "R" and t_out and t_out[0] == "rl":
                rl.append(t2 - t_out[1])
            st = "L"
    return {"n": len(pts), "dur": dur, "dt": dur / max(len(pts) - 1, 1), "min": min(vs), "max": max(vs), "avg": sum(vs) / len(vs),
            "cycles": rich, "hz": rich / dur if dur > 0 else 0.0, "t_lr": _median(lr), "t_rl": _median(rl)}


class Sniffer:
    """Bierny podsluch linii K przez KKL (nic nie nadaje). Wymaga rozgaleznika OBD, gdy linia nalezy do ELM / Car Scannera."""

    def __init__(self, ser, path=None):
        import threading
        self.ser = ser; self.path = path; self.data = []; self._stop = threading.Event(); self.err = ""
        self.th = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.t0 = time.perf_counter(); self.ser.reset_input_buffer(); self.th.start(); return self

    def _run(self):
        try:
            while not self._stop.is_set():
                n = self.ser.in_waiting
                if n:
                    t = time.perf_counter() - self.t0
                    self.data.append((t, bytes(self.ser.read(n))))
                else:
                    time.sleep(0.0005)
        except Exception as ex:
            self.err = f"{type(ex).__name__}: {ex}"

    def stop(self):
        self._stop.set(); self.th.join(timeout=1)
        if self.path:
            try:
                with open(self.path, "w", encoding="utf-8") as f:
                    f.write("t_ms;bajty_hex\n" + "".join(f"{t * 1000:.1f};{hx(b)}\n" for t, b in self.data))
            except OSError as ex:
                self.err = str(ex)
        return self.frames()

    def frames(self, gap_ms=25):
        """[(t_start_s, czas_ms, bajty)] - przerwa > gap_ms = nowa wiadomosc."""
        out = []
        for t, b in self.data:
            if out and (t - out[-1][3]) * 1000 <= gap_ms:
                f = out[-1]; f[2] += b; f[3] = t
            else:
                out.append([t, 0.0, bytearray(b), t])
        return [(f[0], (f[3] - f[0]) * 1000, bytes(f[2])) for f in out]


def explain_frame(b):
    """Opis podsluchanej wiadomosci: OBD zapytanie / odpowiedz / ramka AF / protokol Hondy / inicjalizacja."""
    b = bytes(b)
    if HONDA_WAKE_F5 in b:
        return "RAMKA AF z testerem F5 - poprawna" + (" + odpowiedz EF" if b"\x48\x6B\x10\xEF\xB2" in b else "")
    if len(b) >= 4 and b[:2] == b"\x68\x6A" and b[3] == 0xAF:
        return f"ramka AF ZMIENIONA: tester {b[2]:02X}, {len(b)} B (oczekiwane 11 B: {hx(HONDA_WAKE_F5)})"
    if len(b) >= 5 and b[0] == 0x20 and b[1] == 0x05:
        return "odczyt Hondy 20 05" + (" + odpowiedz" if len(b) > 8 else "")
    if b[:2] == b"\x68\x6A" and len(b) >= 5:
        k = next((n for n in range(5, min(len(b), 12) + 1) if sum(b[:n - 1]) & 0xFF == b[n - 1]), None)
        rest = parse_frames(b[k:]) if k else []
        return (f"OBD zapytanie tester {b[2]:02X}: {hx(b[3:k - 1])}" if k else "OBD zapytanie (zla suma)") + \
               (f" -> {hx(payload(rest[0]))}" if rest else "")
    if b[:3] == b"\x48\x6B\x10":
        fr = parse_frames(b)
        return "odpowiedz ECU: " + (hx(payload(fr[0])) if fr else "zla suma")
    if 0x55 in b and b"\x08\x08" in b:
        return "inicjalizacja: synchronizacja 55, klucze 08 08"
    if set(b) <= {0x00, 0xFF, 0xF0, 0xFE, 0x80, 0xE0, 0xFC, 0xF8, 0xC0}:
        return "stan niski linii (inicjalizacja 5 baud) albo zaklocenie"
    return "?"


def sniff_report(frames, out, limit=120):
    if not frames:
        out("  cisza - KKL nic nie uslyszal (12 V na pinie 16? wspolna linia K? rozgaleznik?)"); return
    for _, (t, ms, b) in enumerate(frames[:limit]):
        per = ms / (len(b) - 1) if len(b) > 1 else 0
        out(f"    {t:8.3f} s  {hx(b)[:110]}  [{len(b)} B, {per:.1f} ms/bajt]  {explain_frame(b)}")
    if len(frames) > limit:
        out(f"    ... i {len(frames) - limit} dalszych (pelny zapis w pliku)")


def test_honda(link, out, baud=10400, cmd=0x20, length=0x10, addrs=(0, 0x10, 0x20), wake=b"", iso=True,
               stop=lambda: False):
    """Reczny test. Domyslnie sekwencja, ktora dziala w Twoim aucie: ISO + ramka AF/F5 + 10400."""
    out(f"=== Protokol Hondy (recznie): {'ISO 5 baud + ' if iso else 'bez inicjalizacji, '}"
        f"wake {hx(wake) if wake else ('F5 (domyslny)' if iso else '-')}, {baud} baud, cmd {cmd:02X}, dlugosc {length:02X} ===")
    link.close()
    if iso:
        ok, _ = link.honda_enter(wake or None, out=out)
        if not ok:
            out("  brak potwierdzenia EF - probuje odczytow mimo to")
    else:
        link.pause(5500)
        if wake:
            r = link.raw(wake, baud, p4=5, gap=60); out(f"  wake TX {hx(wake)} @ {baud} -> {hx(r) or 'brak'}")
            wait_ms(300)
    hits = 0; rows = {}
    for a in addrs:
        if stop():
            break
        if cmd == 0x20 and baud == 10400:
            d, r = link.honda_read(a, length)
            req = honda_frame(a, length)
        else:
            req = honda_frame(a, length, cmd); r = link.raw(req, baud, gap=60); d = honda_reply(r, length)
        hits += d is not None
        out(f"  {hx(req)} -> {hx(r) or 'brak'}" + ("   [suma OK]" if d is not None else ""))
        if d is not None:
            rows[a] = d
    for line in decode_honda(rows):
        out("    " + line)
    out("  WYNIK: " + (f"ECU odpowiada ({hits}/{len(addrs)})" if hits else "brak odpowiedzi przy tych parametrach"))
    link.close()


def test_echo(link, out):
    out("=== Test kabla (echo) ===")
    link.close()
    ok = link._send(bytes([0x55, 0xAA]), 0)
    out("  echo OK: kabel zasilany i linia K dziala" if ok else
        "  brak echa: kabel KKL bez 12 V (pin 16) nie odbija bajtow - w domu to normalne")


# ------------------------------------------------------------------ dwie mapy adresow Hondy + test weryfikacyjny
# A = wzory uzywane w aplikacji (github.com/kerpz/ArduinoHondaOBD).
# B = lista adresow z forum hondamotor.ru zebrana w 'Honda OBD code.docx' (github.com/mr-sneezy/ArduinoHondaOBD1_to_OBD2_BT,
#     autor opisuje ja jako niekompletna i niezweryfikowana). B nie podaje wzorow - tam gdzie brak, wzor jak w A.
# Obie mapy zgadzaja sie co do 00/02/10-15/17/20/22/24/26. Roznice: IACV 28 (A) / 29 (B); tylko w B: flagi 08-0C,
# ALTF 18, limit zaplonu 27, spalanie stukowe 3C, kody bledow 40-5F. ELD 19 = kandydat spoza A/B.
def _u16(m, a):
    return m[a] * 256 + m[a + 1]


MAP_FIELDS = [
    # klucz, opis, jednostka, spec A, spec B, odniesienie
    # spec = (adres, liczba bajtow, wzor) albo None; odniesienie: ("obd", pid, tolerancja) / ("baro", tol) / ("bodziec", opis)
    ("RPM", "obroty", "rpm", (0x00, 2, lambda m: _u16(m, 0x00) / 4), (0x00, 2, lambda m: _u16(m, 0x00) / 4), ("obd", 0x0C, 120)),
    ("Speed", "predkosc", "km/h", (0x02, 1, lambda m: m[0x02]), (0x02, 1, lambda m: m[0x02]), ("obd", 0x0D, 3)),
    ("ECT", "temp. plynu", "C", (0x10, 1, lambda m: _honda_temp(m[0x10])), (0x10, 1, lambda m: _honda_temp(m[0x10])), ("obd", 0x05, 3)),
    ("IAT", "temp. powietrza", "C", (0x11, 1, lambda m: _honda_temp(m[0x11])), (0x11, 1, lambda m: _honda_temp(m[0x11])), ("obd", 0x0F, 3)),
    ("MAP", "cisnienie kolektora", "kPa", (0x12, 1, lambda m: m[0x12] * 0.716 - 5), (0x12, 1, lambda m: m[0x12] * 0.716 - 5), ("obd", 0x0B, 4)),
    ("Baro", "cisnienie atm.", "kPa", (0x13, 1, lambda m: m[0x13] * 0.716 - 5), (0x13, 1, lambda m: m[0x13] * 0.716 - 5), ("baro", 3)),
    ("TPS", "przepustnica (raw/2.55)", "%", (0x14, 1, lambda m: m[0x14] / 2.55), (0x14, 1, lambda m: m[0x14] / 2.55), ("obd", 0x11, 2)),
    ("O2", "sonda B1S1", "V", (0x15, 1, lambda m: m[0x15] / 51.3), (0x15, 1, lambda m: m[0x15] / 51.3), ("fit", 0x14)),
    ("STFT", "korekta krotka", "%", (0x20, 1, lambda m: (m[0x20] / 128 - 1) * 100), (0x20, 1, lambda m: (m[0x20] / 128 - 1) * 100), ("obd", 0x06, 2.5)),
    ("LTFT", "korekta dluga", "%", (0x22, 1, lambda m: (m[0x22] / 128 - 1) * 100), (0x22, 1, lambda m: (m[0x22] / 128 - 1) * 100), ("obd", 0x07, 1.6)),
    ("Zaplon", "wyprzedzenie", "deg", (0x26, 1, lambda m: (m[0x26] - HV["ign_off"]) / HV["ign_div"]), (0x26, 1, lambda m: (m[0x26] - HV["ign_off"]) / HV["ign_div"]), ("fit", 0x0E)),
    ("Bateria", "napiecie", "V", (0x17, 1, lambda m: m[0x17] / 10.45), (0x17, 1, lambda m: m[0x17] / 10.45), ("bodziec", "silnik pracuje > zgaszony (ladowanie)")),
    ("Wtrysk", "czas wtrysku", "ms", (0x24, 2, lambda m: _u16(m, 0x24) / 250), (0x24, 2, lambda m: _u16(m, 0x24) / 250), ("bodziec", "rosnie z obrotami, ~0 przy puszczeniu gazu")),
    ("IACV", "zawor biegu jalowego", "%", (0x28, 1, lambda m: m[0x28] / 2.55), (0x29, 1, lambda m: m[0x29] / 2.55), ("bodziec", "rosnie z A/C i swiatlami na jalowym")),
    ("ALTF", "sygnal FR alternatora", "%", None, (0x18, 1, lambda m: m[0x18] / 2.55), ("bodziec", "zmienia sie ze swiatlami")),
    ("IgnLim", "limit zaplonu", "raw", None, (0x27, 1, lambda m: m[0x27]), ("bodziec", "-")),
    ("Knock", "0x3C (FF = brak czujnika stukowego)", "raw", None, (0x3C, 1, lambda m: m[0x3C]), ("bodziec", "-")),
]
# kandydat spoza A/B (wzor z projektow Arduino, niepewny): ELD - prad odbiornikow
EXTRA_CANDIDATES = [("ELD", "prad odbiornikow (kandydat)", "A", 0x19, lambda m: 77.06 - m[0x19] / 2.5371,
                     "rosnie po wlaczeniu swiatel")]
# flagi wg B: (opis, adres, bit, krok, w ktorym bit powinien byc 1 / 'run' = gdy silnik pracuje)
# oczekiwania wg P2P (hon-diy-data) i skanu 27.12: 0B.0 = pompa (0 przy zgaszonym silniku, ok. 2 s po
#       wlaczeniu zaplonu), 0B.5 = MIL (nie 'silnik pracuje'), 0B.6 = grzalka O2, 0C.0 = sterowanie alternatorem (ALTC)
MAP_FLAGS_B = [("rozrusznik", 0x08, 0, "crank"), ("przelacznik A/C", 0x08, 1, "ac"), ("wspomaganie", 0x08, 2, None),
               ("hamulec", 0x08, 3, "brake"), ("cisnienie VTEC", 0x08, 7, None), ("SCS (autodiagnoza)", 0x09, 3, None),
               ("zawor VTEC (VTS)", 0x0A, 2, None), ("pompa paliwa", 0x0B, 0, "run"), ("sprzeglo A/C", 0x0B, 1, "ac"),
               ("MIL", 0x0B, 5, None), ("grzalka O2", 0x0B, 6, "run"), ("ALTC (alternator)", 0x0C, 0, None),
               ("VTEC wlaczony", 0x0C, 3, None), ("petla zamknieta", 0x0F, 0, None)]
MAP_OBD_PIDS = (0x0C, 0x05, 0x0F, 0x0B, 0x11, 0x06, 0x07, 0x0E, 0x14, 0x0D)
MAP_BLOCKS = [(a, 0x10) for a in range(0x00, 0x60, 0x10)]          # 00..5F (z kodami bledow wg B)
# kroki: klucz, polecenie, czas [s], para OBD na koncu, opcjonalny
MAP_STEPS = [
    ("off", "Zapłon ON, silnik ZGASZONY. Wszystkie odbiorniki wyłączone. Nic nie dotykaj.", 6, True, False),
    ("crank", "Po kliknięciu Tak/OK URUCHOM SILNIK w ciągu 5 s (zapis 15 s, łapie bit rozrusznika).", 15, False, False),
    ("idle", "Jałowy, wszystkie odbiorniki wyłączone. Nic nie dotykaj.", 20, True, False),
    ("lights", "Włącz światła mijania + drogowe (i dmuchawę na max, jeśli wygodnie). Trzymaj do następnego okna.", 15, True, False),
    ("brake", "Wyłącz światła i dmuchawę. Wciśnij i TRZYMAJ hamulec do następnego okna.", 10, False, False),
    ("ac", "Puść hamulec. Włącz klimatyzację (A/C). Trzymaj do następnego okna.", 20, True, True),
    ("steer", "Wyłącz A/C. Skręć kierownicę PRAWIE do oporu (nie trzymaj na ograniczniku), przytrzymaj 3 s.", 3, False, True),
    ("r2500", "Puść kierownicę. Luz + ręczny. Trzymaj STAŁE ok. 2500 rpm do następnego okna.", 12, True, False),
    ("r3500", "Trzymaj STAŁE ok. 3500 rpm do następnego okna.", 12, True, False),
    ("decel", "Trzymaj 3500 rpm, kliknij Tak/OK i od razu PUŚĆ gaz.", 8, False, False),
    ("idle2", "Jałowy, nic nie dotykaj (wentylator chłodnicy może się włączyć - to OK).", 15, True, False),
]
STEP_NAMES = {"off": "zgaszony", "crank": "rozruch", "idle": "jalowy", "lights": "swiatla", "brake": "hamulec",
              "ac": "A/C", "steer": "kierownica", "r2500": "2500 rpm", "r3500": "3500 rpm", "decel": "puszczenie gazu",
              "idle2": "jalowy 2"}


def _median(x):
    x = sorted(x)
    if not x:
        return None
    k = len(x) // 2
    return x[k] if len(x) % 2 else (x[k - 1] + x[k]) / 2


def _map_pair(link, out):
    """Para OBD -> Honda w jednej sesji (OBD nie dziala w trybie Hondy, wiec najpierw OBD, potem ramka AF)."""
    link.close(); link.quick_quiet_ms = 500
    try:
        kb = link.init_5baud()
    finally:
        link.quick_quiet_ms = None
    if not kb:
        kb = link.init_5baud()
    if not kb:
        out("    para: brak inicjalizacji ISO"); return {}, {}
    o = _obd_vals(link, MAP_OBD_PIDS)
    ok, _ = link.honda_enter_now()
    if not ok:
        ok, _ = link.honda_enter()
    mem = honda_read_blocks(link, MAP_BLOCKS)[0] if ok else {}
    return o, mem


def honda_map_test(link, out, ask, stop=lambda: False, csv_path=None, steps=None):
    """weryfikacja map A i B na pracujacym silniku (KKL, tylko odczyt).
    ask(tekst, opcjonalny, idle) -> True (wykonaj) / False (pomin) / None (przerwij); idle() = podtrzymanie sesji.
    Zwraca (zapis, pary): zapis = [(krok, t, mem)], pary = [(krok, obd, mem)]."""
    steps = steps or MAP_STEPS
    out("=== Mapa adresow Hondy: A (kerpz, obecna) vs B (hondamotor.ru / mr-sneezy) - KKL, tylko odczyt ===")
    out("  Auto stoi: luz, reczny zaciagniety. Kazdy krok: okno z poleceniem -> zapis -> (para OBD/Honda).")
    rec, pairs = [], []; t0 = time.perf_counter()

    def keep():
        if link.mode == "honda" and link.session:
            link.honda_read(0x00, 1)

    def enter():
        for _ in range(3):
            if stop():
                return False
            if link.honda_alive():
                return True
            if link.honda_enter()[0]:
                return True
        return False

    if not enter():
        out("  brak wejscia w tryb Hondy (zaplon ON? kabel KKL?) - test przerwany"); link.close(); return rec, pairs
    for key, prompt, dur, pair, optional in steps:
        if stop():
            break
        r = ask(f"Krok: {STEP_NAMES.get(key, key)}\n\n{prompt}\n\nZapis {dur} s.", optional, keep)
        if r is None:
            out("  przerwano"); break
        if r is False:
            out(f"  [{STEP_NAMES.get(key, key)}] pominiety"); continue
        blocks = [(0x00, 0x10)] if key == "crank" else MAP_BLOCKS
        end = time.perf_counter() + dur; n = 0; fails = 0; reent = 0
        while time.perf_counter() < end and not stop():
            if not link.honda_alive():
                if reent >= 4 or not enter():
                    break
                reent += 1
            mem, f = honda_read_blocks(link, blocks)
            if mem:
                rec.append((key, time.perf_counter() - t0, mem)); n += 1
            fails += f
        line = f"  [{STEP_NAMES.get(key, key)}] {n} odczytow" + (f", bledy blokow {fails}" if fails else "") + \
               (f", ponowne wejscia {reent}" if reent else "")
        if pair and not stop():
            o, mem = _map_pair(link, out)
            if o and mem:
                pairs.append((key, o, mem))
                line += (f"; para: OBD RPM {o.get(0x0C, '-')}, ECT {o.get(0x05, '-')}, MAP {o.get(0x0B, '-')}, "
                         f"zaplon {o.get(0x0E, '-')}")
            else:
                line += "; para nieudana"
            if not link.honda_alive():
                enter()
        out(line)
    link.close()
    if csv_path and rec:
        import os
        new = not os.path.exists(csv_path)
        with open(csv_path, "a", encoding="utf-8") as f:
            if new:
                f.write("t_s;etykieta;" + ";".join(f"{a:02X}" for a in range(0x60)) + "\n")
            for k, t, m in rec:
                f.write(f"{t:.2f};{k};" + ";".join(f"{m[a]:02X}" if a in m else "" for a in range(0x60)) + "\n")
            for k, o, m in pairs:
                f.write(f"para;{k}_obd;" + ";".join(f"{p:02X}={v:.2f}" for p, v in o.items()) + "\n")
                f.write(f"para;{k}_honda;" + ";".join(f"{m[a]:02X}" if a in m else "" for a in range(0x60)) + "\n")
        out(f"  CSV: {csv_path}")
    for ln in analyze_map_test(rec, pairs):
        out(ln)
    return rec, pairs


def load_map_csv(path):
    """Wczytuje CSV z honda_map_test (do ponownej analizy)."""
    rec, pairs, pend = [], [], {}
    with open(path, encoding="utf-8") as f:
        next(f, None)
        for ln in f:
            c = ln.rstrip("\n").split(";")
            if c[0] == "para":
                k, kind = c[1].rsplit("_", 1)
                if kind == "obd":
                    pend[k] = {int(x.split("=")[0], 16): float(x.split("=")[1]) for x in c[2:] if "=" in x}
                else:
                    m = {a: int(v, 16) for a, v in enumerate(c[2:]) if v}
                    pairs.append((k, pend.pop(k, {}), m))
                continue
            try:
                t = float(c[0])
            except ValueError:
                continue
            rec.append((c[1], t, {a: int(v, 16) for a, v in enumerate(c[2:]) if v}))
    return rec, pairs


def analyze_map_test(rec, pairs):
    """Wnioski z testu mapy. Zwraca linie tekstu."""
    L = ["", "=== ANALIZA MAPY ADRESOW ==="]
    if not rec:
        return L + ["  brak danych"]
    by = {}
    for k, _, m in rec:
        by.setdefault(k, []).append(m)

    def mean_addr(k, a, fn=None):
        ms = [m for m in by.get(k, []) if a in m and (fn is None or a + 1 in m)]
        if not ms:
            return None
        return sum((fn(m) if fn else m[a]) for m in ms) / len(ms)

    def has(spec, m):
        return spec and all(spec[0] + i in m for i in range(spec[1]))

    score = {"A": [0, 0], "B": [0, 0]}
    L.append("1) Pola z odniesieniem OBD (pary OBD/Honda w tej samej sesji, ok. 1.5 s roznicy):")
    off_map = next((o.get(0x0B) for k, o, m in pairs if k == "off"), None)
    for key, desc, unit, sa, sb, ref in MAP_FIELDS:
        if ref[0] not in ("obd", "baro", "fit"):
            continue
        res = {}
        for nm, spec in (("A", sa), ("B", sb)):
            if not spec:
                continue
            errs, pts = [], []
            for k, o, m in pairs:
                if not has(spec, m):
                    continue
                if ref[0] == "baro":
                    if k == "off" and off_map is not None:
                        errs.append(spec[2](m) - off_map)
                    continue
                if ref[1] not in o:
                    continue
                if ref[0] == "fit":
                    pts.append((m[spec[0]], o[ref[1]]))
                else:
                    errs.append(spec[2](m) - o[ref[1]])
            res[nm] = (errs, pts, spec)
        if not res:
            continue
        same = sa and sb and sa[0] == sb[0]
        for nm, (errs, pts, spec) in res.items():
            if same and nm == "B":
                continue
            who = "A i B" if same else nm
            tag = f"  {key:7s} 0x{spec[0]:02X} [{who}]"
            if ref[0] == "fit":
                fit = _fit(pts)
                if not fit:
                    L.append(f"{tag}: za malo roznych wartosci ({len({p[0] for p in pts})}) - brak wniosku"); continue
                a, b = fit
                _ = [o for _, o in pts]; _ = [r for r, _ in pts]
                res_err = _median([abs(a * x + b - y) for x, y in pts])
                cur = _median([abs(spec[2]({spec[0]: x}) - y) for x, y in pts])
                if key == "Zaplon":
                    L.append(f"{tag}: OBD = {a:.3f}*raw {b:+.2f} (rozrzut {res_err:.1f} st); obecny wzor (raw-{HV['ign_off']:g})/{HV['ign_div']:g} "
                             f"blad mediana {cur:.1f} st -> " + ("ZGODNY" if cur <= 2 else (f"wpisz w Ustawieniach: przesuniecie {-b / a:.0f}, dzielnik {1 / a:.1f}" if a > 0.05 else "do poprawy")))
                    ok = cur <= 2
                else:
                    L.append(f"{tag}: OBD[V] = {a:.4f}*raw {b:+.3f}; raw/51.3 blad mediana {cur:.2f} V (orientacyjnie - O2 zmienia sie szybko)")
                    ok = cur <= 0.25
                for w in (["A", "B"] if same else [nm]):
                    score[w][1] += 1; score[w][0] += ok
                continue
            if not errs:
                L.append(f"{tag}: brak par"); continue
            med = _median([abs(e) for e in errs]); tol = ref[2] if ref[0] == "obd" else ref[1]
            if key == "Speed" and all(o.get(0x0D, 0) == 0 for _, o, _ in pairs):
                L.append(f"{tag}: auto stoi (OBD 0 km/h, Honda {_median([e for e in errs]):+.0f}) - sprawdzi to trasa z KKL"); continue
            ok = med <= tol
            L.append(f"{tag}: blad mediana {med:.1f} {unit} (tolerancja {tol}) -> {'ZGODNE' if ok else 'NIEZGODNE'}  ({len(errs)} par)")
            for w in (["A", "B"] if same else [nm]):
                score[w][1] += 1; score[w][0] += ok

    L.append("")
    L.append("2) Pola bez odniesienia OBD - srednia wartosc w krokach (reakcja na bodziec):")
    steps = [k for k in STEP_NAMES if k in by and k != "crank"]
    L.append("  " + f"{'pole':18s}" + "".join(f"{STEP_NAMES[k][:9]:>10s}" for k in steps))
    rows = []
    for key, desc, unit, sa, sb, ref in MAP_FIELDS:
        if ref[0] != "bodziec":
            continue
        for nm, spec in (("A", sa), ("B", sb)):
            if not spec or (nm == "B" and sa and sa[0] == sb[0]):
                continue
            who = "A/B" if sa and sb and sa[0] == sb[0] else nm
            rows.append((f"{key} 0x{spec[0]:02X} {who}", spec, key, nm))
    for key, desc, unit, a, fn, _ in EXTRA_CANDIDATES:
        rows.append((f"{key} 0x{a:02X} kand.", (a, 1, fn), key, "C"))
    means = {}
    for label, spec, key, nm in rows:
        vals = {}
        for k in steps:
            ms = [m for m in by[k] if all(spec[0] + i in m for i in range(spec[1]))]
            if ms:
                vals[k] = sum(spec[2](m) for m in ms) / len(ms)
        means[(key, nm)] = vals
        L.append("  " + f"{label:18s}" + "".join(f"{vals[k]:10.1f}" if k in vals else f"{'-':>10s}" for k in steps))

    def d(key, nm, k1, k0="idle"):
        v = means.get((key, nm), {})
        return v[k1] - v[k0] if k1 in v and k0 in v else None

    L.append("  Ocena:")
    for nm in ("A", "B"):
        da, dl = d("IACV", nm, "ac"), d("IACV", nm, "lights")
        if da is None and dl is None:
            continue
        ok = (da is not None and da >= 2) or (dl is not None and dl >= 1)
        L.append(f"   IACV [{nm}]: A/C {('%+.1f' % da) if da is not None else '-'} %, swiatla {('%+.1f' % dl) if dl is not None else '-'} % "
                 f"-> {'reaguje (pasuje)' if ok else 'brak reakcji'}")
        score[nm][1] += 1; score[nm][0] += ok
    v = means.get(("Bateria", "A"), {})
    if "off" in v and "idle" in v:
        ok = v["idle"] - v["off"] > 0.5 and 12.5 < v["idle"] < 15.5
        L.append(f"   Bateria 0x17: zgaszony {v['off']:.1f} V, jalowy {v['idle']:.1f} V -> {'ladowanie widoczne (pasuje)' if ok else 'NIE pasuje'}")
        for w in ("A", "B"):
            score[w][1] += 1; score[w][0] += ok
    v = means.get(("Wtrysk", "A"), {})
    if all(k in v for k in ("idle", "r3500")):
        dec = [m for m in by.get("decel", [])]
        mn = min((_u16(m, 0x24) / 250 for m in dec if 0x24 in m and 0x25 in m), default=None)
        ok = 1.0 < v["idle"] < 6 and (mn is None or mn < v["idle"] * 0.5)
        L.append(f"   Wtrysk 0x24: jalowy {v['idle']:.2f} ms, 3500 {v['r3500']:.2f} ms, min przy puszczeniu gazu "
                 f"{('%.2f' % mn) if mn is not None else '-'} ms -> {'wiarygodny' if ok else 'podejrzany (wzor/adres?)'}")
        for w in ("A", "B"):
            score[w][1] += 1; score[w][0] += ok
    dl = d("ALTF", "B", "lights")
    if dl is not None:
        ok = abs(dl) >= 2
        L.append(f"   ALTF 0x18 [B]: swiatla {dl:+.1f} % -> {'reaguje (pasuje)' if ok else 'brak reakcji'}")
        score["B"][1] += 1; score["B"][0] += ok
    dl = d("ELD", "C", "lights")
    if dl is not None:
        L.append(f"   ELD 0x19 [kandydat]: swiatla {dl:+.1f} A -> " + ("reaguje - prawdopodobnie ELD" if abs(dl) >= 2 else "brak reakcji"))

    L.append("")
    L.append("3) Flagi wg B (udzial probek z bitem = 1 w kazdym kroku):")
    allk = [k for k in STEP_NAMES if k in by]
    L.append("  " + f"{'flaga':24s}" + "".join(f"{STEP_NAMES[k][:9]:>10s}" for k in allk) + "   ocena")

    def frac(k, a, b):
        ms = [m for m in by.get(k, []) if a in m]
        return sum(m[a] >> b & 1 for m in ms) / len(ms) if ms else None

    running = [k for k in allk if k not in ("off", "crank")]
    for desc, a, b, want in MAP_FLAGS_B:
        fr = {k: frac(k, a, b) for k in allk}
        verdict = "-"
        if want == "run":
            on = [fr[k] for k in running if fr[k] is not None]; off = fr.get("off")
            if on and off is not None:
                verdict = "PASUJE" if min(on) > 0.9 and off < 0.1 else "nie pasuje"
        elif want == "on":
            vals = [x for x in fr.values() if x is not None]
            verdict = "PASUJE" if vals and min(vals) > 0.9 else "nie pasuje"
        elif want in ("brake", "ac", "crank"):
            if fr.get(want) is not None:
                other = [fr[k] for k in allk if k != want and fr[k] is not None and k != "crank"]
                hit = fr[want] > (0.05 if want == "crank" else 0.8)
                verdict = "PASUJE" if hit and (not other or max(other) < 0.1) else "nie pasuje"
            else:
                verdict = "krok pominiety"
        if verdict in ("PASUJE", "nie pasuje"):
            score["B"][1] += 1; score["B"][0] += verdict == "PASUJE"
        L.append(f"  {desc[:17]:17s} {a:02X}.{b}  " + "".join(f"{fr[k] * 100:9.0f}%" if fr[k] is not None else f"{'-':>10s}" for k in allk)
                 + f"   {verdict}")
    errs = [a for a in range(0x40, 0x60) if any(m.get(a, 0) for ms in by.values() for m in ms)]
    L.append(f"  kody bledow 40-5F [B]: " + ("wszystkie 00 (zgodne z brakiem DTC w OBD; to nie dowod)" if not errs else
                                           "niezerowe: " + " ".join(f"{a:02X}" for a in errs)))

    L.append("")
    L.append("4) Samodzielne wyszukiwanie (00-5F): bity i bajty, ktore reaguja tylko na jeden bodziec:")
    found = 0
    base = [k for k in ("idle", "idle2") if k in by]
    for stim in ("crank", "lights", "brake", "ac", "steer", "decel"):
        if stim not in by or not base:
            continue
        for a in range(0x60):
            for b in range(8):
                f1 = frac(stim, a, b); f0 = [frac(k, a, b) for k in base]
                f0 = [x for x in f0 if x is not None]
                if f1 is None or not f0:
                    continue
                thr = 0.05 if stim in ("crank", "decel") else 0.8
                if f1 > thr and max(f0) < 0.05:
                    L.append(f"   bit {a:02X}.{b} = 1 przy '{STEP_NAMES[stim]}' ({f1 * 100:.0f}%), 0 na jalowym"); found += 1
                elif f1 < 0.2 and min(f0) > 0.95 and stim not in ("crank",):
                    L.append(f"   bit {a:02X}.{b} = 0 przy '{STEP_NAMES[stim]}' ({f1 * 100:.0f}% jedynek), 1 na jalowym"); found += 1
        if stim in ("lights", "ac", "steer"):
            for a in range(0x60):
                if a in (0x00, 0x01, 0x12, 0x15, 0x20, 0x24, 0x25, 0x26):        # zmienne same z siebie
                    continue
                v1 = mean_addr(stim, a); v0 = [mean_addr(k, a) for k in base]
                v0 = [x for x in v0 if x is not None]
                if v1 is None or not v0:
                    continue
                if abs(v1 - sum(v0) / len(v0)) >= 6 and max(v0) - min(v0) < 4:
                    nm = honda_name(a)
                    L.append(f"   bajt 0x{a:02X}: {sum(v0) / len(v0):.0f} -> {v1:.0f} przy '{STEP_NAMES[stim]}'"
                             + (f"  [{nm}]" if nm else "")); found += 1
    if not found:
        L.append("   nic jednoznacznego")

    L.append("")
    L.append("PODSUMOWANIE (punkty = sprawdzone pola zgodne / sprawdzone):")
    for nm, txt in (("A", "A (kerpz, obecna)"), ("B", "B (hondamotor.ru)")):
        ok, n = score[nm]
        L.append(f"  mapa {txt}: {ok}/{n}")
    L.append("  Wspolne adresy licza sie obu mapom. Rozstrzygaja: IACV 28/29, flagi 08-0B, ALTF 18.")
    L.append("  Wyslij ten raport + CSV honda_mapa_*.csv - na tej podstawie poprawie mape w aplikacji.")
    return L
