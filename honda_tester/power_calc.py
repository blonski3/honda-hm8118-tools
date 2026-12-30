"""
power_calc.py - SZACUNEK mocy, momentu, przeplywu paliwa i spalania dla silnikow D16 (bez czujnika MAF) + hamownia drogowa.
Moc wszedzie w KM, moment w Nm. Dwie niezalezne metody:
  1) z MAP (speed-density): powietrze = VE(rpm) * 1.590 L * rpm/120 * gestosc(MAP, IAT); paliwo = powietrze / AFR;
     moc = paliwo * 43 kJ/g * 0.40 - tarcie (FMEP) - pompowanie (105 kPa - MAP).
  2) z rozpedzania auta (road_dyno): moc na kolach = (masa * d * a + toczenie + powietrze) * v; moc silnika = moc na kolach
     / (1 - straty napedu). Predkosc liczona z RPM i przelozenia (dokladniej niz PID 0D co 1 km/h).
Porownanie na trasie 27.12.2026 (3. bieg, 1800-3480 rpm, pelny gaz): roznica metod do ok. 10 %.
Przepustnica: w logach surowa skala PID 0111 (u Hondy ok. 11-93 %). Do analiz pelna skala 0-100 % z kalibracji
(min = pedal puszczony, max = pedal w podlodze; kalibracja przed uruchomieniem silnika) i pole otwarcia okraglej tarczy 1 - cos(kat).
Opony 185/60 R14 -> obwod kola (geometryczny) do przelozen calkowitych.
Nie zalezy od innych plikow projektu (testowalne osobno).
"""
import bisect, math

DISP_L = 1.590            # pojemnosc [L]
N_CYL = 4
R_AIR = 287.05            # J/(kg K)
AFR_ST = 14.7
RHO_FUEL = 0.745          # g/cm3 benzyna
LHV = 43.0                # kJ/g
ETA_I = 0.40              # sprawnosc indykowana (szacunek)
P_EXH_OVER = 3.7         # kPa - nadcisnienie w wydechu ponad atmosferyczne (szacunek do strat pompowania)
P_EXH = 101.3 + P_EXH_OVER   # tylko do opisu; liczone z cisnienia odniesienia sesji (p_atm)
KM = 1.35962              # 1 kW = 1.35962 KM
RATED_PS, RATED_RPM, RATED_NM, RATED_NM_RPM = 106.0, 6200, 140.0, 4600
# VE(rpm) - szacunek dla SOHC 16V bez VTEC (dobrany tak, by przy 6200 rpm dawal ok. 79 kW, przy 4600 ok. 130-140 Nm)
VE_TAB = [(600, 0.60), (1000, 0.66), (1500, 0.74), (2500, 0.84), (3500, 0.90), (4600, 0.93), (5500, 0.90),
          (6200, 0.86), (7000, 0.78)]
# masa: Civic EJ6 sedan DX, manual - masa wlasna 2319 lb = 1052 kg (dane USA) + 90 kg kierowca = ok. 1150 kg
CFG = {"inj_ccmin": 190.0, "ve_scale": 1.0, "fuel_corr": 1.0, "tps_min": 11.0, "tps_max": 93.0,
       "car_mass": 1150.0, "car_cda": 0.62, "car_crr": 0.012, "drive_loss": 13.0,
       "map_ref": 101.3}     # map_ref: MAP przy zgaszonym silniku z ostatniej kalibracji [kPa] = cisnienie atmosferyczne sesji     # masa z kierowca [kg], Cd*A [m2], toczenie, straty [%]
TYRE = "185/60R14"
TPS_ANGLE = 90.0          # obrot tarczy od zamknietej do pelnego otwarcia [deg] - HIPOTEZA (nie zmierzone dla D16Y7)
# profile silnika. VE dobrane do mocy i momentu katalogowego przy MAP 100 kPa i 25 C - szacunek.
# D16Y8: 127 KM (94 kW) @ 6600, 145 Nm @ 5500, wtryskiwacze ok. 240 cm3/min. 'Y7+VTEC' = blok D16Y7 z glowica VTEC (mini-me).
ENGINES = {
    "D16Y7": {"rated": (106.0, 6200, 140.0, 4600), "inj": 190.0, "ve": VE_TAB, "label": "D16Y7 (bez VTEC, 106 KM)"},
    "D16Y8": {"rated": (127.0, 6600, 145.0, 5500), "inj": 240.0, "label": "D16Y8 (VTEC, 127 KM)",
              "ve": [(600, 0.60), (1000, 0.66), (1500, 0.74), (2500, 0.84), (3500, 0.90), (4600, 0.94), (5500, 0.98), (6600, 0.96), (7200, 0.88)]},
    "Y7+VTEC": {"rated": (122.0, 6600, 142.0, 5400), "inj": 240.0, "label": "blok D16Y7 + głowica VTEC (mini-me, szacunek)",
                "ve": [(600, 0.60), (1000, 0.66), (1500, 0.74), (2500, 0.84), (3500, 0.90), (4600, 0.93), (5500, 0.96), (6600, 0.93), (7200, 0.86)]},
}
ENGINE = "D16Y7"

N_POWER = "Engine power (est.)"
N_TORQUE = "Engine torque (est.)"
N_RATE = "Fuel rate (est.)"
N_ECON = "Fuel economy (est.)"
N_IDC = "Injector duty cycle (est.)"
NAMES = (N_POWER, N_TORQUE, N_RATE, N_ECON)          # IDC liczy cs_csv / Live (idc_est)
UNITS = {N_POWER: "KM", N_TORQUE: "Nm", N_RATE: "L/h", N_ECON: "L/100km", N_IDC: "%"}

# nazwy serii jak w Car Scannerze (i ich odpowiedniki z protokolu Hondy)
RPM, SPD, MAP, IAT = "Engine RPM", "Vehicle speed", "Intake manifold absolute pressure", "Intake air temperature"
TPS, STFT, LTFT, FS = "Throttle position", "Short term fuel % trim - Bank 1", "Long term fuel % trim - Bank 1", "Fuel system 1 status"
HONDA_ALIAS = {RPM: "Honda: Engine RPM", SPD: "Honda: Vehicle speed", MAP: "Honda: Intake manifold absolute pressure",
               IAT: "Honda: Intake air temperature", STFT: "Honda: Short term fuel trim", LTFT: "Honda: Long term fuel trim",
               TPS: "Honda: Throttle position"}
HONDA_TPS_OLD = "Honda: Throttle position (rel.)"         # logi do 5.6 (skala wzgledna)
LTFT_HOLD = 1e9                                           # LTFT w CSV tylko z odczytu - przedluzany do konca logu


def configure(cfg):
    """Ustawienia z kkl_gui_config.json (klucze jak w CFG + engine)."""
    global VE_TAB, ENGINE, RATED_PS, RATED_RPM, RATED_NM, RATED_NM_RPM, TYRE, WHEEL_K
    ENGINE = cfg.get("engine") if cfg.get("engine") in ENGINES else "D16Y7"
    VE_TAB = ENGINES[ENGINE]["ve"]; RATED_PS, RATED_RPM, RATED_NM, RATED_NM_RPM = ENGINES[ENGINE]["rated"]
    for k, dv in list(CFG.items()):
        try:
            CFG[k] = float(cfg.get(k, dv))
        except (TypeError, ValueError):
            CFG[k] = dv
    CFG["inj_ccmin"] = min(max(CFG["inj_ccmin"], 50.0), 2000.0)
    CFG["ve_scale"] = min(max(CFG["ve_scale"], 0.5), 1.5)
    CFG["fuel_corr"] = min(max(CFG["fuel_corr"], 0.5), 1.5)
    for k, lo, hi in (("car_mass", 700, 2500), ("car_cda", 0.3, 1.5), ("car_crr", 0.005, 0.03), ("drive_loss", 0, 30),
                      ("tps_min", 0, 40), ("tps_max", 40, 100), ("map_ref", 60, 110)):
        CFG[k] = min(max(CFG[k], lo), hi)
    if CFG["tps_max"] - CFG["tps_min"] < 30:                # bledna kalibracja - wartosci z logow 27.12
        CFG["tps_min"], CFG["tps_max"] = 11.0, 93.0
    c = tyre_circ(cfg.get("tyre", TYRE))
    if c:
        TYRE = str(cfg.get("tyre", TYRE)).upper().replace(" ", ""); WHEEL_K = c * 60.0


def p_atm(patm=None):
    """Cisnienie atmosferyczne [kPa]: podane (np. z logu), inaczej odczyt referencyjny MAP z Ustawien."""
    return float(patm) if patm else CFG["map_ref"]


def tyre_circ(s):
    """'185/60R14' -> obwod kola [m] (geometryczny, bez ugiecia opony) albo None."""
    import re
    m = re.match(r"^\s*(\d{3})\s*/\s*(\d{2})\s*R?\s*(\d{2})\s*$", str(s or "").upper())
    if not m:
        return None
    w, a, rim = (int(x) for x in m.groups())
    return math.pi * (rim * 25.4 + 2 * w * a / 100.0) / 1000.0


def tps_full(raw):
    """TPS surowy (skala PID 0111) -> 0-100 % miedzy przepustnica zamknieta i pelna (kalibracja z Ustawien)."""
    if raw is None:
        return None
    lo, hi = CFG["tps_min"], CFG["tps_max"]
    return min(100.0, max(0.0, (raw - lo) / max(hi - lo, 1.0) * 100.0))


def tps_area(full):
    """Pole otwarcia [%] okraglej tarczy w okraglym kanale: 1 - cos(kat), kat = full % x TPS_ANGLE.
    Cienka tarcza bez walka i szczeliny - przyblizenie geometryczne, nie przeplyw."""
    if full is None:
        return None
    return (1.0 - math.cos(math.radians(full / 100.0 * TPS_ANGLE))) * 100.0


def tps_closed_raw():
    """Prog 'przepustnica zamknieta' w skali surowej (min + 2 %)."""
    return CFG["tps_min"] + 2.0


def tps_check(vals):
    """Porownanie zakresu TPS z logu z kalibracja. Zwraca (lo, hi, tekst ostrzezenia albo '')."""
    v = sorted(x for x in vals if x is not None)
    if len(v) < 20:
        return None, None, ""
    lo = v[int(len(v) * 0.01)]; hi = v[min(len(v) - 1, int(len(v) * 0.99))]
    a, b = CFG["tps_min"], CFG["tps_max"]; msg = []
    if abs(lo - a) > 2:
        msg.append(f"zamknięta w logu {lo:.1f} %, w kalibracji {a:.1f} %")
    if hi > b + 2:
        msg.append(f"max w logu {hi:.1f} % > kalibracja {b:.1f} %")
    txt = ("! Kalibracja TPS: " + "; ".join(msg) + " – powtórz kalibrację (Testy)") if msg else ""
    if not msg and hi < b - 2:
        txt = f"pełny gaz w logu nie wystąpił (max {hi:.1f} % z {b:.1f} %)"
    return lo, hi, txt


def ve(rpm):
    t = VE_TAB
    if rpm <= t[0][0]:
        return t[0][1]
    for (r0, v0), (r1, v1) in zip(t, t[1:]):
        if rpm <= r1:
            return v0 + (v1 - v0) * (rpm - r0) / (r1 - r0)
    return t[-1][1]


def idc_est(map_kpa, rpm, iat_c, tft=0.0):
    """szacunek wypelnienia wtrysku przy AFR 14.7 (VE z tabeli, wtryskiwacze z Ustawien).
    Uzywany przez Live / Trase / Logi zamiast stalej 0.02662 (ta odpowiadala VE = 0.80 przy 190 cm3/min)."""
    if rpm is None or map_kpa is None or iat_c is None or rpm <= 0:
        return 0.0
    air = ve(rpm) * CFG["ve_scale"] * DISP_L * rpm / 120.0 * map_kpa * 1000.0 / (R_AIR * (iat_c + 273.15))
    fuel = air / AFR_ST * (1.0 + max(-30.0, min(30.0, tft or 0.0)) / 100.0)
    return fuel / RHO_FUEL * 60.0 / (N_CYL * CFG["inj_ccmin"]) * 100.0


def fmep_kpa(rpm):
    k = rpm / 1000.0
    return (0.75 + 0.06 * k + 0.025 * k * k) * 100.0


# 5.8: odciecie bez PID 03 tylko przy MAP < 22 kPa (27.12: zimny bieg jalowy MAP 24-29 kPa, przy 30 liczyl sie jako odciecie).
# Prog do sprawdzenia na logu hamowania silnikiem.
CUT_MAP_KPA = 22.0


def estimate(rpm, map_kpa, iat_c=None, speed=None, tft=0.0, fs=None, closed=None, wot=False, patm=None):
    """Zwraca dict (air g/s, fuel g/s, lph, l100, idc %, ps = moc KM, nm, afr, cut) albo None, gdy brak danych / silnik stoi."""
    if rpm is None or map_kpa is None or rpm < 300 or map_kpa <= 0:
        return None
    t_k = (25.0 if iat_c is None else float(iat_c)) + 273.15
    rho = map_kpa * 1000.0 / (R_AIR * t_k)                       # kg/m3 = g/L
    air = ve(rpm) * CFG["ve_scale"] * DISP_L * rpm / 120.0 * rho  # g/s
    fs = None if fs is None else int(fs)
    cut = bool(closed) and rpm > 1300 and (fs == 4 or (fs is None and map_kpa < CUT_MAP_KPA))
    if cut:
        afr, fuel = None, 0.0
    else:
        if wot or (fs == 4 and not closed):
            afr = 12.8
        elif fs == 1:
            afr = 13.5
        else:
            afr = AFR_ST
        fuel = air / afr
        if afr == AFR_ST and tft:
            fuel *= 1.0 + max(-30.0, min(30.0, tft)) / 100.0
        fuel *= CFG["fuel_corr"]
    lph = fuel * 3600.0 / (RHO_FUEL * 1000.0)
    l100 = lph / speed * 100.0 if speed is not None and speed >= 5 else None
    idc = fuel / RHO_FUEL * 60.0 / (N_CYL * CFG["inj_ccmin"]) * 100.0
    vd = DISP_L / 1000.0; n = rpm / 120.0
    if cut:
        kw = 0.0
    else:
        burn = min(fuel / CFG["fuel_corr"], air / AFR_ST)        # nadmiar paliwa (bogata mieszanka) nie daje mocy
        kw = burn * LHV * ETA_I - fmep_kpa(rpm) * vd * n - max(0.0, p_atm(patm) + P_EXH_OVER - map_kpa) * vd * n
        kw = max(0.0, kw)
    nm = kw * 1000.0 / (2 * math.pi * rpm / 60.0)
    return {"air": air, "fuel": fuel, "lph": lph, "l100": l100, "idc": idc, "ps": kw * KM, "nm": nm, "afr": afr, "cut": cut}


FS_FRESH_S = 3.0        # po tylu sekundach odczyt 0103 uznajemy za nieaktualny


def fs_for_cut(fs, age, closed, rpm, map_kpa):
    """Status petli do szacunku spalania; None = pomin go (odciecie wg MAP, mieszanka 14,7).
    Stary kod 4 jest chwilowy (odciecie / wzbogacenie), a stary inny kod nie moze blokowac odciecia wg MAP."""
    if fs is None or age <= FS_FRESH_S:
        return fs
    if int(fs) == 4:
        return None
    if closed and rpm is not None and map_kpa is not None and rpm > 1300 and map_kpa < CUT_MAP_KPA:
        return None
    return fs


def from_obd(v):
    """v: {pid: wartosc} jak w Live / Trasie (0x03 = kod petli paliwa, opcjonalnie)."""
    tps = tps_full(v.get(0x11))
    closed = None if tps is None else tps <= 2.5
    tft = (v.get(0x06) or 0.0) + (v.get(0x07) or 0.0)
    fs = v.get(0x03)
    return estimate(v.get(0x0C), v.get(0x0B), v.get(0x0F), v.get(0x0D), tft, fs, closed, tps is not None and tps >= 70)


def from_honda(v):
    """v: wartosci z protokolu Hondy (TPS w skali PID 0111, od 5.7)."""
    tps = tps_full(v.get("TPS"))
    closed = None if tps is None else tps <= 2.5
    tft = v.get("TFT", (v.get("STFT") or 0.0) + (v.get("LTFT") or 0.0))
    return estimate(v.get("RPM"), v.get("MAP"), v.get("IAT"), v.get("Speed"), tft, None, closed, tps is not None and tps >= 70)


# ------------------------------------------------------------------ serie z logu CSV (zakladka Logi, wykresy, raport)
class _Hold:
    """Sample-and-hold jak cs_csv.Hold (power_calc nie importuje innych plikow projektu). 5.11: dziala tez wstecz."""
    def __init__(self, d, max_age):
        self.t = d["t"] if d else []; self.v = d["v"] if d else []; self.i = 0; self.max_age = max_age

    def at(self, t):
        if not self.t:
            return None
        if self.t[self.i] > t:
            self.i = max(bisect.bisect_right(self.t, t) - 1, 0)
        while self.i + 1 < len(self.t) and self.t[self.i + 1] <= t:
            self.i += 1
        if self.t[self.i] > t or t - self.t[self.i] > self.max_age:
            return None
        return self.v[self.i]


def distance_km(t, v, max_gap=5.0):
    """Dystans [km] z odczytow predkosci (trapezy). Przerwy > max_gap s nie sa calkowane (jak licznik Trasy).
    5.11: jedna funkcja dla raportu trasy, historii i spalania."""
    return sum((a + b) / 2 * (t2 - t1) / 3600.0 for t1, t2, a, b in zip(t, t[1:], v, v[1:]) if 0 < t2 - t1 <= max_gap)


def _view(log):
    v = dict(log)
    if HONDA_ALIAS[TPS] not in v and HONDA_TPS_OLD in v:
        o = v[HONDA_TPS_OLD]; v[HONDA_ALIAS[TPS]] = {"unit": "%", "t": o["t"], "v": [(x * 2 + 24) * 100 / 255 for x in o["v"]]}
    for obd, h in HONDA_ALIAS.items():
        if obd not in v and h in v:
            v[obd] = v[h]
    return v


def _fs_fix(fs, fs_closed, closed):
    """kod 4 odczytany przy ZAMKNIETEJ przepustnicy = odciecie. Po otwarciu gazu jest nieaktualny do nastepnego 0103."""
    return None if fs is not None and int(fs) == 4 and fs_closed and closed is False else fs


MAP_REF_TEST = "Trasa: MAP odniesienia (test przed jazda)"   # 5.12: ta sama nazwa co cs_csv.MAP_REF_TEST


def map_ref_source(log):
    """5.12: (kPa, zrodlo) cisnienia odniesienia. Kolejnosc: MAP przy zgaszonym silniku w tym logu,
    potem odczyt z testu przed jazda zapisany w logu, inaczej (wartosc z Ustawien, 'Ustawienia')."""
    m = _map_ref_engine_off(log)
    if m:
        return m, "MAP przy zgaszonym silniku"
    s = (log or {}).get(MAP_REF_TEST)
    if s and s.get("v"):
        v = sorted(x for x in s["v"] if 60 <= x <= 110)
        if v:
            return v[len(v) // 2], "test przed jazdą"
    return None, "Ustawienia"


def map_ref_from_log(log):
    """Cisnienie odniesienia sesji z logu (zgaszony silnik albo test przed jazda). None, gdy brak."""
    return map_ref_source(log)[0]


def _map_ref_engine_off(log):
    """Mediana MAP odczytanego przy zgaszonym silniku (RPM < 300). None, gdy brak."""
    lg = _view(log)
    if MAP not in lg or RPM not in lg:
        return None
    hr = _Hold(lg[RPM], 5); v = []
    for t, m in zip(lg[MAP]["t"], lg[MAP]["v"]):
        r = hr.at(t)
        if r is not None and r < 300 and 60 <= m <= 110:
            v.append(m)
    if len(v) < 2:
        return None
    v.sort(); return v[len(v) // 2]


def series_from_log(log):
    """Serie wyliczane (IDC, moc, moment, L/h, L/100km) w chwilach odczytu RPM. log: {nazwa: {'unit','t','v'}}."""
    lg = _view(log)
    if RPM not in lg or MAP not in lg:
        return {}
    pa = map_ref_from_log(log)                             # cisnienie odniesienia tej sesji (silnik zgaszony), inaczej z Ustawien
    h = {n: _Hold(lg.get(n), a) for n, a in ((MAP, 5), (IAT, 180), (SPD, 5), (TPS, 5), (STFT, 8), (LTFT, LTFT_HOLD), (FS, 60))}
    out = {n: {"unit": UNITS[n], "t": [], "v": []} for n in NAMES}
    if not lg[RPM]["t"]:
        return {}
    fs_cl = {}                                             # czy w chwili odczytu 0103 przepustnica byla zamknieta
    if FS in lg and TPS in lg:
        ht = _Hold(lg[TPS], 5)
        for t in lg[FS]["t"]:
            x = ht.at(t); fs_cl[t] = x is not None and x <= tps_closed_raw()
    for t, rpm in zip(lg[RPM]["t"], lg[RPM]["v"]):
        m = h[MAP].at(t)
        if m is None:
            continue
        tps = tps_full(h[TPS].at(t))
        closed = None if tps is None else tps <= 2.5
        tft = (h[STFT].at(t) or 0.0) + (h[LTFT].at(t) or 0.0)
        fs = h[FS].at(t)
        if fs is not None:
            ft = h[FS].t[h[FS].i]
            if fs_cl:
                fs = _fs_fix(fs, fs_cl.get(ft), closed)
            fs = fs_for_cut(fs, t - ft, closed, rpm, m)
        r = estimate(rpm, m, h[IAT].at(t), h[SPD].at(t), tft, fs, closed, tps is not None and tps >= 70, pa)
        if r is None:
            continue
        for n, k in ((N_POWER, "ps"), (N_TORQUE, "nm"), (N_RATE, "lph")):
            out[n]["t"].append(t); out[n]["v"].append(round(r[k], 3))
        if r["l100"] is not None:
            out[N_ECON]["t"].append(t); out[N_ECON]["v"].append(round(min(r["l100"], 99.0), 2))
    return {n: d for n, d in out.items() if d["t"]}


def trip_totals(log):
    """Paliwo [L], dystans [km], srednie L/100km, max moc - z serii RPM/predkosci. Przerwy > 5 s nie sa calkowane."""
    ser = series_from_log(log)
    lg = _view(log)
    if N_RATE not in ser:
        return None
    t, v = ser[N_RATE]["t"], ser[N_RATE]["v"]
    fuel = sum(a * min(t2 - t1, 5.0) / 3600.0 for (t1, a), t2 in zip(zip(t, v), t[1:]))
    dist = distance_km(lg[SPD]["t"], lg[SPD]["v"]) if SPD in lg else 0.0
    cut = sum(1 for x in v if x == 0) * 100.0 / max(len(v), 1)
    p = ser.get(N_POWER, {"v": [0]})["v"]
    tq = ser.get(N_TORQUE, {"v": [0]})["v"]
    return {"fuel_l": fuel, "dist_km": dist, "l100": fuel / dist * 100.0 if dist > 1 else None,
            "ps_max": max(p), "nm_max": max(tq), "cut_pct": cut}


FORMULAS = (
    ("Powietrze [g/s]", "VE(rpm) × 1,59 × RPM/120 × MAP / (0,287 × (IAT + 273))"),
    ("Paliwo [g/s]", "powietrze / 14,7 × (1 + TFT/100);  12,8 przy pełnym gazie;  0 przy odcięciu (gaz zamknięty, > 1300 rpm, kod pętli 4 albo bez świeżego 0103 (≤ 3 s): MAP < 22 kPa)"),
    ("Spalanie", "L/h = paliwo × 4,83;  L/100 km = L/h ÷ km/h × 100"),
    ("IDC [%]", "czas otwarcia wtryskiwacza ÷ czas cyklu = paliwo × 8054 / (4 × wtryskiwacz cm³/min)"),
    ("Moc z MAP [KM]", "(paliwo × 17,2 − tarcie − pompowanie) × 1,36"),
    ("Moc z rozpędzania [KM]", "(masa × δ × a + masa × 9,81 × 0,012 + 0,61 × Cd·A × v²) × v ÷ 735,5 ÷ (1 − straty)"),
    ("Moment [Nm]", "moc [KM] × 7023,5 / RPM  (= moc [W] ÷ (2π × RPM/60); 7023,5 = 735,5 × 60 / 2π)"),
    ("Ciśnienie odniesienia [kPa]", "MAP przy zgaszonym silniku (kalibracja przed startem); z niego wydech (+3,7 kPa) i gęstość powietrza w oporze. Bez odczytu: 101,3"),
    ("Przepustnica 0–100 [%]", "(TPS − min) / (max − min) × 100; min i max z kalibracji (pedał puszczony / w podłodze, silnik zgaszony)"),
    ("Pole otwarcia [%]", "(1 − cos(przepustnica 0–100 × 0,9°)) × 100 – okrągła tarcza, obrót 90° (hipoteza); geometria, nie przepływ"),
    ("Przełożenie całkowite", "obwód koła × 60 ÷ (km/h na 1000 rpm); opona 185/60 R14 = 1,815 m (bez ugięcia)"),
)


# ------------------------------------------------------------------ hamownia drogowa i przyspieszenie
GEARS = (7.8, 14.2, 22.3, 29.0, 37.6)      # km/h na 1000 rpm, zmierzone na trasie 27.12.2026
WHEEL_K = 108.9                            # km/h na 1000 rpm przy przelozeniu 1:1: opona 185/60 R14, obwod 1.815 m (configure)


def overall_ratio(k):
    """Przelozenie calkowite (skrzynia x przekladnia glowna) z km/h na 1000 rpm i obwodu kola."""
    return WHEEL_K / k if k else None


def _fit_line(x, y):
    n = len(x); mx = sum(x) / n; my = sum(y) / n; d = sum((a - mx) ** 2 for a in x)
    k = sum((a - mx) * (b - my) for a, b in zip(x, y)) / d if d > 0 else 0.0
    return k, my - k * mx


def _interp(t, ts, vs):
    if not ts:
        return None
    if t <= ts[0]:
        return vs[0]
    for (t0, v0), (t1, v1) in zip(zip(ts, vs), zip(ts[1:], vs[1:])):
        if t <= t1:
            return v0 + (v1 - v0) * (t - t0) / max(t1 - t0, 1e-9)
    return vs[-1]


def gear_from(k):
    """Bieg 1-5 najblizszy zmierzonemu k [km/h na 1000 rpm] albo None."""
    if not k:
        return None
    g = min(range(5), key=lambda i: abs(GEARS[i] / k - 1))
    return g + 1 if abs(GEARS[g] / k - 1) <= 0.13 else None


def find_pulls(rpm, tps, tps_min=60.0, min_gain=900.0, max_gap=2.6, min_n=6):
    """Odcinki pelnego gazu z rosnacymi obrotami. rpm, tps: (lista t, lista v). Zwraca [(i0, i1)] - indeksy RPM."""
    tt, rv = rpm; out = []; a = None; peak = 0.0; ti, tv = tps
    j = 0
    def close(b):
        if a is not None and b - a + 1 >= min_n and rv[b] - rv[a] >= min_gain:
            out.append((a, b))
    last = None
    for i, (t, r) in enumerate(zip(tt, rv)):
        while j + 1 < len(ti) and ti[j + 1] <= t:
            j += 1
        wide = bool(ti) and ti[j] <= t and t - ti[j] <= 3.0 and tv[j] >= tps_min
        if wide and a is not None and r >= peak - 40 and t - tt[last] <= max_gap:
            peak = max(peak, r); last = i
        else:
            if a is not None:
                close(last)
            a, peak, last = (i, r, i) if wide else (None, 0.0, None)
    if a is not None:
        close(last)
    return out


def road_dyno(rpm, spd, mapp=None, iat=None, tft=0.0, gear=None, step=50.0, patm=None):
    """Krzywa mocy i momentu z jednego rozpedzania na jednym biegu. rpm, spd, mapp: (lista t, lista v).
    Zwraca {gear, k, pts: [(rpm, KM z rozpedzania, Nm, KM z MAP albo None)], dur, n, ps, ps_rpm, nm, nm_rpm} albo None."""
    tt, rv = rpm
    if len(tt) < 5 or tt[-1] - tt[0] < 1.5:
        return None
    ks = sorted(v / max(_interp(t, tt, rv), 1) * 1000 for t, v in zip(*spd) if tt[0] <= t <= tt[-1] and v > 8) if spd else []
    k = ks[len(ks) // 2] if ks else None
    g = gear or gear_from(k)
    if g is None:
        return None
    kc = GEARS[g - 1]; ratio = WHEEL_K / kc; delta = 1.03 + 0.0016 * ratio * ratio      # masy wirujace
    m, cda, crr, loss = CFG["car_mass"], CFG["car_cda"], CFG["car_crr"], CFG["drive_loss"] / 100.0
    t_c = 20.0 if iat is None else iat; rho = p_atm(patm) * 1000.0 / (R_AIR * (t_c + 273.15))   # gestosc powietrza z cisnienia sesji
    dt = (tt[-1] - tt[0]) / (len(tt) - 1); half = max(0.45, 2.2 * dt); raw = []
    t = tt[0] + half * 0.5
    while t <= tt[-1] - half * 0.5:
        w = [i for i, x in enumerate(tt) if abs(x - t) <= half]
        if len(w) >= 3:
            a, b = _fit_line([tt[i] - t for i in w], [rv[i] for i in w])
            v = kc * b / 3600.0; acc = kc / 3600.0 * a
            f = m * delta * acc + m * 9.81 * crr + 0.5 * rho * cda * v * v
            ps = max(0.0, f * v / 735.5 / (1 - loss)); pm = None
            if mapp and mapp[0]:
                e = estimate(b, _interp(t, *mapp), iat, None, tft, 4, False, True, patm); pm = e["ps"] if e else None
            raw.append((b, ps, pm))
        t += max(dt / 2, 0.05)
    if len(raw) < 3:
        return None
    raw.sort(); pts = []; r = math.ceil(raw[0][0] / step) * step; win = max(160.0, (raw[-1][0] - raw[0][0]) / 14)
    while r <= raw[-1][0]:                                  # srednia wazona w oknie obrotow
        ws = [(max(0.0, 1 - abs(x[0] - r) / win), x) for x in raw]; sw = sum(w for w, _ in ws)
        if sw > 0:
            ps = sum(w * x[1] for w, x in ws) / sw
            mm = [(w, x[2]) for w, x in ws if x[2] is not None and w > 0]
            pm = sum(w * x for w, x in mm) / sum(w for w, _ in mm) if mm else None
            pts.append((r, ps, ps * 7023.5 / r, pm))
        r += step
    if not pts:
        return None
    bp = max(pts, key=lambda x: x[1]); bn = max(pts, key=lambda x: x[2])
    return {"gear": g, "k": k, "pts": pts, "dur": tt[-1] - tt[0], "n": len(tt), "ps": bp[1], "ps_rpm": bp[0], "nm": bn[2], "nm_rpm": bn[0],
            "ps_map": max((x[3] for x in pts if x[3] is not None), default=None)}


def pulls_from_log(log, min_gain=900.0):
    """Hamownia z dowolnego logu CSV: kazde rozpedzanie z pelnym gazem na jednym biegu -> road_dyno (+ 't0')."""
    lg = _view(log)
    if any(n not in lg for n in (RPM, SPD, TPS)):
        return []
    S = lambda n: (lg[n]["t"], lg[n]["v"]) if n in lg else ([], [])
    rt, rv = S(RPM); out = []; pa = map_ref_from_log(log)
    tpsf = (lg[TPS]["t"], [tps_full(x) for x in lg[TPS]["v"]])         # pelny gaz = pelna skala >= 60 %
    for a, b in find_pulls((rt, rv), tpsf, min_gain=min_gain):
        cut = lambda s: tuple(list(x) for x in zip(*[(t, v) for t, v in zip(*s) if rt[a] - 1.0 <= t <= rt[b] + 0.3])) or ([], [])
        im = cut(S(MAP)); isp = cut(S(SPD)); ia = _Hold(lg.get(IAT), 300).at(rt[a]) if IAT in lg else None
        tf = (_Hold(lg.get(STFT), 20).at(rt[a]) or 0.0) + (_Hold(lg.get(LTFT), LTFT_HOLD).at(rt[a]) or 0.0)
        d = road_dyno((rt[a:b + 1], rv[a:b + 1]), isp, im, ia, tf, patm=pa)
        if d:
            d["t0"] = rt[a]; out.append(d)
    return out


def dyno_reason(log, min_gain=900.0, tps_min=60.0):
    """5.14: dlaczego w logu nie ma przejazdu do hamowni i co zrobic (jedno-dwa zdania)."""
    lg = _view(log); c = lambda x, p=1: f"{x:.{p}f}".replace(".", ",")
    miss = [lab for n, lab in ((RPM, "RPM"), (SPD, "prędkości"), (TPS, "przepustnicy")) if n not in lg or len(lg[n]["t"]) < 2]
    if miss:
        return f"W logu brakuje odczytów: {', '.join(miss)}. Nagraj jazdę z profilem „Moc”."
    top = max(tps_full(x) for x in lg[TPS]["v"])
    if top < tps_min:
        return f"Nie było pełnego gazu: najwyżej {top:.0f} % (potrzeba co najmniej {tps_min:.0f} %)."
    med = lambda s: (lambda d: d[len(d) // 2] if d else 0.0)(sorted(b - a for a, b in zip(s["t"], s["t"][1:])))
    dr, dt = med(lg[RPM]), med(lg[TPS]); slow = max(dr, dt)
    if slow > 1.5:
        return (f"Próbki są za rzadkie: RPM co {c(dr)} s, przepustnica co {c(dt)} s, a rozpędzanie trwa zwykle 5–10 s. "
                "W Car Scannerze zostaw na ekranie 4 czujniki (RPM, prędkość, MAP, przepustnica) albo użyj Testy → Hamownia.")
    ht = _Hold(lg[TPS], 3.0); best = 0.0; lo = None; pk = 0.0
    for t, r in zip(lg[RPM]["t"], lg[RPM]["v"]):
        x = ht.at(t)
        if x is not None and tps_full(x) >= tps_min and (lo is None or r >= pk - 40):
            lo = r if lo is None else lo; pk = max(pk, r); best = max(best, pk - lo)
        else:
            lo = None; pk = 0.0
    if best < min_gain:
        return f"Pełny gaz był, ale obroty wzrosły najwyżej o {best:.0f} rpm (potrzeba {min_gain:.0f} rpm na jednym biegu). Zacznij od ok. 2000 rpm i trzymaj gaz dłużej."
    return "Było rozpędzanie, ale nie da się rozpoznać biegu albo próbek jest za mało. Jedź na 2. lub 3. biegu bez zmiany biegu i bez ruszania sprzęgłem."


ACC_TARGETS = ((0, 50), (0, 60), (0, 80), (0, 100), (60, 100), (80, 120))


def accel_times(spd, targets=ACC_TARGETS):
    """Czasy rozpedzania z serii predkosci (t, km/h). Start od 0 = ostatni odczyt 0 km/h przed ruszeniem, poprawiony
    ekstrapolacja pierwszych odczytow. Zwraca {(od, do): sekundy}, plus 'dist' {100, 402}: (s, km/h)."""
    t, v = list(spd[0]), list(spd[1]); out = {}
    if len(t) < 4:
        return out
    t0 = None
    for i in range(1, len(t)):
        if v[i - 1] < 1 <= v[i]:
            t0 = t[i - 1]
            if i + 1 < len(t) and v[i + 1] > v[i]:         # chwila v = 0 z prostej przez dwa pierwsze odczyty
                t0 = min(max(t[i] - v[i] * (t[i + 1] - t[i]) / (v[i + 1] - v[i]), t[i - 1]), t[i])
            i0 = i
            break
    def cross(lim, start):
        for a in range(start, len(t)):
            if v[a] >= lim and a > 0 and v[a - 1] < lim:
                return t[a - 1] + (lim - v[a - 1]) * (t[a] - t[a - 1]) / max(v[a] - v[a - 1], 1e-9)
        return None
    for lo, hi in targets:
        if lo == 0:
            x = cross(hi, i0) if t0 is not None else None
            if x is not None:
                out[(lo, hi)] = x - t0
        else:
            a = cross(lo, 1); b = cross(hi, 1)
            if a is not None and b is not None and b > a:
                out[(lo, hi)] = b - a
    if t0 is not None:
        d = 0.0; dd = {}; pt, pv = t0, 0.0
        for i in range(i0, len(t)):
            nd = d + (pv + v[i]) / 7.2 * (t[i] - pt)
            for goal in (100.0, 402.3):
                if goal not in dd and nd >= goal:
                    f = (goal - d) / max(nd - d, 1e-9); dd[goal] = (pt + f * (t[i] - pt) - t0, pv + f * (v[i] - pv))
            d, pt, pv = nd, t[i], v[i]
        out["dist"] = dd; out["t0"] = t0
    return out
