"""
cs_csv.py - logi w formacie CSV Car Scanner 2.2.52: zapis, odczyt, statystyki, wartosci wyliczane, analiza.
Format odtworzony z oryginalnych plikow Car Scanner:
  naglowek: "SECONDS";"PID";"VALUE";"UNITS";  + LF
  wiersze : "55423.1427341";"Engine RPM";"726";"rpm";  + CRLF
  SECONDS = sekundy od polnocy czasu lokalnego (7 miejsc), UTF-8 bez BOM, nazwa 'RRRR-MM-DD GG-MM-SS.csv'
"""
import bisect, csv, datetime, os, time

HEADER = '"SECONDS";"PID";"VALUE";"UNITS";\n'
C = "\u2103"   # ℃ jak w Car Scanner
DEG = "\u00b0"

# PID mode 01 -> (nazwa Car Scanner, jednostka)
CS_NAMES = {
    0x04: ("Calculated engine load value", "%"),
    0x05: ("Engine coolant temperature", C),
    0x06: ("Short term fuel % trim - Bank 1", "%"),
    0x07: ("Long term fuel % trim - Bank 1", "%"),
    0x0B: ("Intake manifold absolute pressure", "kPa"),
    0x0C: ("Engine RPM", "rpm"),
    0x0D: ("Vehicle speed", "km/h"),
    0x0E: ("Timing advance", DEG),
    0x0F: ("Intake air temperature", C),
    0x10: ("MAF air flow rate", "g/s"),
    0x11: ("Throttle position", "%"),
    0x14: ("Oxygen sensor 1 Bank 1 Voltage", "V"),
    0x15: ("Oxygen sensor 2 Bank 1 Voltage", "V"),
}
O2_STFT = {0x14: "Oxygen sensor 1 Bank 1 Short term fuel trim", 0x15: "Oxygen sensor 2 Bank 1 Short term fuel trim"}
VOLT = "OBD Module Voltage"
# 5.12: odniesienie z testu przed jazda (zapisywane do CSV trasy, gdy silnik juz pracuje na starcie trasy)
MAP_REF_TEST = "Trasa: MAP odniesienia (test przed jazda)"
VOLT_PRE_TEST = "Trasa: napiecie przed rozruchem (test)"
# wartosci wyliczane: dwie pierwsze maja nazwy jak w Car Scanner, reszta to wlasne PID-y (zgodne z formulami z CS)
D_RPMK = ("Engine RPM x1000", "rpm")
D_BOOST = ("Calculated boost", "bar")
D_TFT = ("Total fuel trim - Bank 1", "%")
D_VAC = ("Intake vacuum", "kPa")
D_IDC = ("Injector duty cycle (est.)", "%")

# protokol Hondy (KKL) - wlasne nazwy, zeby nie mieszac z PID-ami OBD2 Car Scannera
HONDA_PREFIX = "Honda: "
HONDA_CSV = {
    "RPM": ("Honda: Engine RPM", "rpm"), "Speed": ("Honda: Vehicle speed", "km/h"),
    "ECT": ("Honda: Engine coolant temperature", C), "IAT": ("Honda: Intake air temperature", C),
    "MAP": ("Honda: Intake manifold absolute pressure", "kPa"), "Baro": ("Honda: Barometric pressure", "kPa"),
    "TPS": ("Honda: Throttle position", "%"), "O2": ("Honda: Oxygen sensor voltage (?)", "V"),
    "Bateria": ("Honda: Battery voltage", "V"), "STFT": ("Honda: Short term fuel trim", "%"),
    "LTFT": ("Honda: Long term fuel trim", "%"), "Wtrysk": ("Honda: Injector pulse width", "ms"),
    "Zaplon": ("Honda: Ignition advance (?)", DEG), "IACV": ("Honda: IACV duty", "%"),
    "TFT": ("Honda: Total fuel trim", "%"), "IDC": ("Honda: Injector duty cycle", "%"),
    "VAC": ("Honda: Intake vacuum", "kPa"),
    # dodatkowe adresy (18, 19, 76, 9A, 9C, A0)
    "ALTF": ("Honda: Alternator FR", "%"), "ELD": ("Honda: Electrical load (ELD)", "A"),
    "CelJal": ("Honda: Idle target", "rpm"), "Petla": ("Honda: Fuel system status", "code"),
    "Load": ("Honda: Calculated load", "%"), "O2S2": ("Honda: Oxygen sensor 2 voltage (?)", "V"),
}
HONDA_TPS_OLD = "Honda: Throttle position (rel.)"   # logi do 5.6: (raw - 24) / 2 -> przeliczane na skale PID 0111
# wartosci tylko do analiz (nie trafiaja do CSV): przepustnica w pelnej skali i pole otwarcia (okragla tarcza)
D_TPSF = ("Throttle position 0-100 (calibrated)", "%")
D_TPSA = ("Throttle open area (geom.)", "%")
LTFT_HOLD = 1e9                             # LTFT w CSV tylko z odczytu; analizy przedluzaja ostatnia wartosc do konca logu
MARKER = "Znacznik"
TRIP_PREFIX = "Trasa: "                     # serie loggera trasy (faza, odcinek, dystans)
FUELSYS_NAME = "Fuel system 1 status"
# skroty uzywane w analizie
N = {k: v[0] for k, v in CS_NAMES.items()}
RPM, SPD, TPS, MAP, ECT, IAT = N[0x0C], N[0x0D], N[0x11], N[0x0B], N[0x05], N[0x0F]
STFT, LTFT, ADV, O2A, O2B, LOAD = N[0x06], N[0x07], N[0x0E], N[0x14], N[0x15], N[0x04]


def fmt_value(v):
    if v is None or v == "":
        return ""
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v)


def seconds_since_midnight(ts=None):
    dt = datetime.datetime.fromtimestamp(ts if ts is not None else time.time())
    return (dt - dt.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()


APP_TAG = ""                                  # 5.13: wersja aplikacji w nazwie CSV (ustawia okno: CS.APP_TAG = APP_VER)


class CsvWriter:
    def __init__(self, folder, start=None):
        os.makedirs(folder, exist_ok=True)
        dt = datetime.datetime.fromtimestamp(start or time.time())
        base = os.path.join(folder, dt.strftime("%Y-%m-%d %H-%M-%S") + (f" v{APP_TAG}" if APP_TAG else ""))
        self.path = base + ".csv"; k = 1
        while os.path.exists(self.path):
            self.path = f"{base} {k}.csv"; k += 1
        self.f = open(self.path, "w", encoding="utf-8", newline="")
        self.f.write(HEADER); self.rows = 0

    def write(self, name, value, unit, ts=None):
        if self.f is None:
            return
        self.f.write('"%.7f";"%s";"%s";"%s";\r\n' % (seconds_since_midnight(ts), name, fmt_value(value), unit))
        self.rows += 1
        if self.rows % 20 == 0:
            self.f.flush()

    def close(self):
        if self.f:
            self.f.close(); self.f = None


def derived_for(pid, vals):
    """Wartosci wyliczane po odczycie 'pid'. vals: {pid: wartosc}. Zwraca [(nazwa, wartosc, jednostka)].
    MAP zapisywany tylko jako odczyt z czujnika [kPa]."""
    out = []
    if pid in (0x06, 0x07) and 0x06 in vals and 0x07 in vals:
        out.append((D_TFT[0], vals[0x06] + vals[0x07], D_TFT[1]))
    if pid == 0x0C and all(k in vals for k in (0x0B, 0x0F, 0x06)):        # 5.9.1: bez STFT nie liczymy
        tft = vals[0x06] + vals.get(0x07, 0)
        out.append((D_IDC[0], idc(vals[0x0B], vals[0x0C], vals[0x0F], tft), D_IDC[1]))
    return out


def idc(map_kpa, rpm, iat_c, tft=0.0):
    """Szacunek wypelnienia wtrysku: VE z tabeli i wtryskiwacze z Ustawien (power_calc.idc_est);
    bez power_calc - stara formula (VE 0.80, 190 cm3/min). Odczyt CSV bez zmian."""
    try:
        import power_calc
        return power_calc.idc_est(map_kpa, rpm, iat_c, tft)
    except ImportError:
        return 0.02662 * map_kpa * rpm / (iat_c + 273.15) * (1 + tft / 100)


# ------------------------------------------------------------------ odczyt
def read_log(path):
    """dict: nazwa -> {'unit', 't': [s], 'v': [float]} ; tylko wartosci liczbowe."""
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.reader(f, delimiter=";")
        head = next(r, None)
        if not head or head[0].strip() != "SECONDS":
            raise ValueError("To nie jest log Car Scanner (brak naglowka SECONDS;PID;VALUE;UNITS)")
        for row in r:
            if len(row) < 4:
                continue
            try:
                t = float(row[0]); v = float(row[2].replace(",", "."))
            except ValueError:
                continue
            d = out.setdefault(row[1], {"unit": row[3], "t": [], "v": []})
            d["t"].append(t); d["v"].append(v)
    for d in out.values():                       # przejscie przez polnoc
        off = 0.0; prev = None; tt = []
        for t in d["t"]:
            if prev is not None and t + off < prev - 43200:
                off += 86400
            prev = t + off; tt.append(prev)
        d["t"] = tt
    return out


# ------------------------------------------------------------------ 5.14: uklad pliku i pokrycie serii
END_OK_S = 30.0                             # "koniec" tylko, gdy ostatnia probka jest najwyzej tyle przed koncem logu


def wide_layout(path):
    """5.14: czy to uklad poziomy (Car Scanner CSV #2 / #3: kolumna czasu i po kolumnie na czujnik)?
    Zwraca '' dla CSV #1 i plikow nierozpoznanych, 'CSV #2' (puste pola), 'CSV #3' (pola wypelnione) dla poziomych.
    Rozroznienie #2 / #3 po pustych polach to HIPOTEZA - komunikat dla uzytkownika jest ten sam."""
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        lines = [x for _, x in zip(range(60), f)]
    if len(lines) < 2:
        return ""
    head = lines[0]; sep = max(";,\t", key=head.count)
    rows = list(csv.reader(lines, delimiter=sep)); h = [c.strip() for c in rows[0]]
    while h and not h[-1]:                                  # CSV #1 konczy wiersz srednikiem
        h.pop()
    if h[:4] == ["SECONDS", "PID", "VALUE", "UNITS"] or len(h) < 2:
        return ""
    if h[0].lower() not in ("seconds", "time", "timestamp", "date", "datetime", "czas"):
        return ""
    body = [r[1:len(h)] for r in rows[1:] if any(c.strip() for c in r)]
    return "CSV #2" if any(not c.strip() for r in body for c in r) else "CSV #3"


def open_log(path):
    """5.14: read_log z czytelnym komunikatem (ValueError), gdy plik ma inny uklad albo nie jest logiem."""
    if wide_layout(path):
        raise ValueError("Ten plik ma układ poziomy (jedna kolumna na czujnik, CSV #2 albo #3). Wyeksportuj jako CSV #1: "
                         "w Car Scannerze otwórz nagranie, wybierz eksport i format CSV #1. CSV #3 wypełnia luki starymi wartościami, więc nie nadaje się do analizy.")
    try:
        log = read_log(path)
    except (ValueError, UnicodeDecodeError, csv.Error) as ex:
        raise ValueError("To nie jest log Car Scannera ani tej aplikacji. Wybierz plik CSV z folderu logs albo eksport CSV #1 z Car Scannera.") from ex
    if not log:
        raise ValueError("Plik nie zawiera żadnych odczytów. Nagranie było puste albo przerwane na starcie – wybierz inny plik.")
    return log


def _pl(x, p=1):
    return f"{x:.{p}f}".replace(".", ",")


def coverage(log):
    """{seria: {'n', 'dt' (mediana odstepu), 'first', 'last' [s od poczatku logu], 'share' (0-1 czasu logu), 'ends' (czy siega konca)}}"""
    t0, t1 = span(log); T_ = max(t1 - t0, 1e-9)
    return {n: {"n": len(d["t"]), "dt": stats(d)["dt_med"], "first": d["t"][0] - t0, "last": d["t"][-1] - t0,
                "share": (d["t"][-1] - d["t"][0]) / T_, "ends": t1 - d["t"][-1] <= END_OK_S} for n, d in log.items() if d["t"]}


def part_note(log, name, t0=None, t1=None):
    """Dopisek do sredniej: '' gdy seria obejmuje co najmniej polowe logu, inaczej ' (z pierwszych 1,1 min)' albo ' (z 12,0–14,5 min)'."""
    d = log.get(name)
    if not d or not d["t"]:
        return ""
    if t0 is None:
        t0, t1 = span(log)
    a, b = d["t"][0] - t0, d["t"][-1] - t0
    if b - a >= (t1 - t0) / 2:
        return ""
    return f" (z pierwszych {_pl(b / 60)} min)" if a <= END_OK_S else f" (z {_pl(a / 60)}–{_pl(b / 60)} min)"


def end_text(log, name, fmt, t0=None, t1=None):
    """(czy koniec znany, tekst): 'koniec 63 °C' albo 'ostatni odczyt 63 °C w 1,1 min'."""
    d = log[name]
    if t0 is None:
        t0, t1 = span(log)
    ok = t1 - d["t"][-1] <= END_OK_S
    return ok, (f"koniec {fmt(d['v'][-1])}" if ok else f"ostatni odczyt {fmt(d['v'][-1])} w {_pl((d['t'][-1] - t0) / 60)} min")


def coverage_lines(log):
    """Tabela pokrycia i ostrzezenia (karta Logi po otwarciu pliku). Najpierw ostrzezenia."""
    raw = [n for n in log if n in set(N.values()) | {VOLT, FUELSYS_NAME} or (n.startswith("Honda: "))]
    names = raw or [n for n in log if n != MARKER]
    cov = coverage(log); t0, t1 = span(log); W = []; full = t1 - t0
    short = lambda n: n.replace(" - Bank 1", "").replace("Intake manifold absolute pressure", "MAP")
    early = [n for n in names if not cov[n]["ends"]]; late = [n for n in names if cov[n]["first"] > max(END_OK_S, full * 0.05)]
    single = [n for n in names if cov[n]["n"] == 1]
    if full < 60:
        W.append(f"! Log trwa tylko {full:.0f} s – średnie mogą być przypadkowe.")
    if early:
        W.append("! Kończą się przed końcem logu: " + ", ".join(f"{short(n)} ({_pl(cov[n]['last'] / 60)} min)" for n in early)
                 + ". Car Scanner nagrywa tylko czujniki widoczne na ekranie – zostaw jeden ekran na całą jazdę.")
    if late:
        W.append("! Zaczynają się później: " + ", ".join(f"{short(n)} (od {_pl(cov[n]['first'] / 60)} min)" for n in late) + ".")
    slow = [n for n in (RPM, HONDA_CSV["RPM"][0]) if n in cov and cov[n]["dt"] > 1.5]
    if slow:
        W.append(f"! RPM co {_pl(cov[slow[0]]['dt'])} s – za rzadko na hamownię i szybkie zmiany. Zmniejsz liczbę czujników na ekranie.")
    if single:
        W.append("! Tylko jeden odczyt: " + ", ".join(short(n) for n in single) + ".")
    L = ["## Pokrycie danych"] + (W or ["  Wszystkie serie sięgają od początku do końca logu."])
    L += ["", f"  {'seria':38s} {'próbek':>6s} {'co [s]':>7s} {'od min':>7s} {'do min':>7s}"]
    for n in sorted(names, key=lambda n: (cov[n]["ends"], cov[n]["dt"])):
        c = cov[n]; L.append(f"  {short(n)[:38]:38s} {c['n']:6d} {_pl(c['dt']):>7s} {_pl(c['first'] / 60):>7s} {_pl(c['last'] / 60):>7s}" + ("" if c["ends"] else "  !"))
    return L


def span(log):
    return min(d["t"][0] for d in log.values()), max(d["t"][-1] for d in log.values())


def stats(d):
    v = d["v"]; t = d["t"]
    if not v:
        return {}
    dts = sorted(b - a for a, b in zip(t, t[1:]) if b > a)
    return {"n": len(v), "min": min(v), "max": max(v), "avg": sum(v) / len(v),
            "dt_med": dts[len(dts) // 2] if dts else 0.0}   # mediana - przerwy nie zawyzaja


class Hold:
    """Ostatnia znana wartosc serii w chwili t (sample-and-hold). Dla rosnacych t idzie do przodu (szybko);
    5.11: zapytanie o wczesniejsza chwile szuka binarnie od nowa (dawniej zwracalo None - blad historii 5.10)."""
    def __init__(self, d, max_age=10.0):
        self.d = d; self.i = 0; self.max_age = max_age

    def at(self, t):
        if not self.d or not self.d["t"]:
            return None
        tt = self.d["t"]
        if tt[self.i] > t:                                 # cofniecie w czasie: od nowa (bisect)
            self.i = max(bisect.bisect_right(tt, t) - 1, 0)
        while self.i + 1 < len(tt) and tt[self.i + 1] <= t:
            self.i += 1
        if tt[self.i] > t or t - tt[self.i] > self.max_age:
            return None
        return self.d["v"][self.i]


def _alias(log):
    """widok logu, w ktorym brakujace serie OBD2 zastepuja serie z protokolu Hondy (tylko zgodne skale)."""
    v = dict(log)
    if HONDA_CSV["TPS"][0] not in v and HONDA_TPS_OLD in v:   # stary log Hondy: skala wzgledna -> skala PID 0111
        o = v[HONDA_TPS_OLD]; v[HONDA_CSV["TPS"][0]] = {"unit": "%", "t": o["t"], "v": [(x * 2 + 24) * 100 / 255 for x in o["v"]]}
    for obd, key in ((RPM, "RPM"), (SPD, "Speed"), (MAP, "MAP"), (ECT, "ECT"), (IAT, "IAT"), (STFT, "STFT"), (LTFT, "LTFT"),
                     (TPS, "TPS")):
        h = HONDA_CSV[key][0]
        if obd not in v and h in v:
            v[obd] = v[h]
    return v


def add_virtual(log):
    """Dodaje do logu serie wyliczane (jesli brak): Total fuel trim, IDC (est.). Zwraca liste dodanych."""
    added = []
    tps = _alias(log).get(TPS)
    if tps and tps["v"] and D_TPSF[0] not in log:            # przepustnica 0-100 % i pole otwarcia (kalibracja z Ustawien)
        try:
            import power_calc
            f = [power_calc.tps_full(x) for x in tps["v"]]
            log[D_TPSF[0]] = {"unit": "%", "t": list(tps["t"]), "v": [round(x, 2) for x in f]}
            log[D_TPSA[0]] = {"unit": "%", "t": list(tps["t"]), "v": [round(power_calc.tps_area(x), 2) for x in f]}
            added += [D_TPSF[0], D_TPSA[0]]
        except ImportError:
            pass
    if HONDA_CSV["RPM"][0] in log and RPM not in log:     # log z Hondy ma wlasne TFT/IDC/VAC z ECU
        return added
    if D_TFT[0] not in log and STFT in log and LTFT in log:
        h = Hold(log[LTFT], LTFT_HOLD); d = {"unit": "%", "t": [], "v": []}
        for t, s in zip(log[STFT]["t"], log[STFT]["v"]):
            l = h.at(t)
            if l is not None:
                d["t"].append(t); d["v"].append(s + l)
        if d["t"]:
            log[D_TFT[0]] = d; added.append(D_TFT[0])
    if D_IDC[0] not in log and all(k in log for k in (RPM, MAP, IAT)):
        hm, hi = Hold(log[MAP], 5), Hold(log[IAT], 120)
        ht = Hold(log[D_TFT[0]], 60) if D_TFT[0] in log else None
        d = {"unit": "%", "t": [], "v": []}
        for t, r in zip(log[RPM]["t"], log[RPM]["v"]):
            m, i = hm.at(t), hi.at(t)
            if m is None or i is None:
                continue
            d["t"].append(t); d["v"].append(idc(m, r, i, (ht.at(t) or 0) if ht else 0))
        if d["t"]:
            log[D_IDC[0]] = d; added.append(D_IDC[0])
    return added


def export_wide(log, path, step=0.5):
    """Szeroka tabela (Excel): czas co 'step' s, ostatnia znana wartosc kazdego PID."""
    names = sorted(log); t0, t1 = span(log)
    idx = {n: 0 for n in names}; last = {n: "" for n in names}
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["t_s"] + ["%s [%s]" % (n, log[n]["unit"]) for n in names])
        t = t0
        while t <= t1 + 1e-9:
            for n in names:
                d = log[n]
                while idx[n] < len(d["t"]) and d["t"][idx[n]] <= t:
                    last[n] = d["v"][idx[n]]; idx[n] += 1
            w.writerow(["%.2f" % (t - t0)] + [("%g" % last[n]) if last[n] != "" else "" for n in names])
            t += step


# ------------------------------------------------------------------ analiza
def _avg(x):
    return sum(x) / len(x) if x else None


def analyze(log):
    """Zwiezle obserwacje z logu (nie diagnoza). Zwraca linie tekstu ('## ' = naglowek sekcji)."""
    L = []; t0, t1 = span(log); row = lambda k, v: L.append(f"  {k:30s} {v}")
    honda = HONDA_CSV["RPM"][0] in log and RPM not in log
    raw = log; log = _alias(log)
    L.append("## Log")
    row("Czas / serie", f"{(t1 - t0) / 60:.1f} min / {len(raw)}" + (" (protokół Hondy)" if honda else ""))
    if MARKER in log:
        row("Znaczniki", ", ".join(f"M{v:.0f} {(t - t0) / 60:.1f} min" for t, v in zip(log[MARKER]["t"], log[MARKER]["v"])))
    obd = [n for n in raw if n in N.values() or n == VOLT or n in {v[0] for v in HONDA_CSV.values()}]
    if obd:
        sh = {RPM: "RPM", SPD: "prędkość", TPS: "TPS", MAP: "MAP", ECT: "ECT", IAT: "IAT", STFT: "STFT", LTFT: "LTFT", ADV: "zapłon", O2A: "O2 B1S1", O2B: "O2 B1S2", LOAD: "obciążenie", VOLT: "napięcie"}
        sh.update({v[0]: k for k, v in HONDA_CSV.items()})
        row("Odstęp próbek [s]", ", ".join(f"{sh.get(n, n)} {stats(raw[n])['dt_med']:.2g}" for n in sorted(obd, key=lambda n: stats(raw[n])["dt_med"])[:9]))
    idle_t = []                                            # bieg jalowy: RPM < 1100 i predkosc 0
    if RPM in log:
        hs = Hold(log[SPD], 15) if SPD in log else None
        for t, r in zip(log[RPM]["t"], log[RPM]["v"]):
            sp = hs.at(t) if hs else 0
            if 300 < r < 1100 and sp is not None and sp < 1:
                idle_t.append(t)

    def at_idle(name, max_age=10):
        if name not in log or not idle_t:
            return []
        h = Hold(log[name], LTFT_HOLD if name == LTFT else max_age); return [v for v in (h.at(t) for t in idle_t) if v is not None]
    if len(idle_t) >= 5:
        L.append(""); L.append(f"## Bieg jałowy ({len(idle_t)} próbek)")
        for n, u, d in ((RPM, "rpm", 0), (MAP, "kPa", 0), (ADV, DEG, 1), (STFT, "%", 1), (LTFT, "%", 1), (LOAD, "%", 1), (TPS, "%", 1)):
            x = at_idle(n)
            if x:
                row(n.split(" - ")[0], f"średnio {_avg(x):.{d}f} {u}  ({min(x):.{d}f} … {max(x):.{d}f})")
    L.append(""); L.append("## Cały log")
    for n, lab in ((STFT, "STFT"), (LTFT, "LTFT"), (D_TFT[0], "TFT = STFT + LTFT"), (HONDA_CSV["TFT"][0], "TFT = STFT + LTFT"), (D_IDC[0], "IDC (szacunek)"), (HONDA_CSV["IDC"][0], "IDC z czasu wtrysku")):
        if n in log:
            s = stats(log[n]); row(lab, f"średnio {s['avg']:+.1f} %  ({s['min']:+.1f} … {s['max']:+.1f})" + part_note(log, n, t0, t1))
    if ECT in log:
        s = stats(log[ECT]); deg = lambda x: f"{x:.0f} °C"
        row("Ciecz", f"{'start' if log[ECT]['t'][0] - t0 <= END_OK_S else 'pierwszy odczyt'} {deg(log[ECT]['v'][0])}, max {deg(s['max'])}, {end_text(log, ECT, deg, t0, t1)[1]}")
    if IAT in log:
        s = stats(log[IAT]); row("Powietrze", f"{s['min']:.0f}–{s['max']:.0f} {C}" + part_note(log, IAT, t0, t1))
    for n, lab in ((O2A, "Sonda B1S1 (ECT ≥ 70)"), (O2B, "Sonda B1S2 (ECT ≥ 70)")):
        if n in log and len(log[n]["v"]) > 3:
            hot = Hold(log[ECT], 120) if ECT in log else None
            pts = [(t, v) for t, v in zip(log[n]["t"], log[n]["v"]) if not hot or (hot.at(t) or 0) >= 70]
            if len(pts) >= 4:
                vs = [v for _, v in pts]; dt = _avg([b[0] - a[0] for a, b in zip(pts, pts[1:])])
                row(lab, f"{min(vs):.2f}–{max(vs):.2f} V, średnio {_avg(vs):.2f} V, próbka co {dt:.1f} s" + (" (za rzadko do oceny przełączania)" if dt > 0.6 else "") + part_note(log, n, t0, t1))
    if VOLT in log:
        s = stats(log[VOLT]); row("Napięcie", f"{s['min']:.1f}–{s['max']:.1f} V" + part_note(log, VOLT, t0, t1))
    return L
