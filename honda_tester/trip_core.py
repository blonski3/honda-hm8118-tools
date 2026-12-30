"""
trip_core.py - logger trasy (OBD2 przez ELM327 albo KKL) z adaptacyjnym harmonogramem PID-ow + analiza trasy.
Harmonogram: kazdy PID ma docelowy odstep zalezny od fazy silnika (COLD / WARM / HOT) i trybu jazdy (IDLE / ACC / CRU / EB / VAR);
czytany jest PID najbardziej spozniony wzgledem odstepu. PID-y z odstepem >= 10 s po terminie ida pierwsze.
Zapis: CSV w formacie Car Scanner + serie 'Trasa: ...', surowe odpowiedzi *_surowe.csv, na KKL migawki pamieci Hondy *_honda.csv.
Na starcie i po Stop: odczyt wszystkich PID-ow zgloszonych przez ECU, MIL i kody 03/07. Zerwane polaczenie: laczenie do skutku.
Start przy zgaszonym silniku: odczyt referencyjny MAP (cisnienie atmosferyczne sesji), potem kalibracja przepustnicy (komunikat 'wcisnij pedal' / 'pusc pedal').
LTFT w CSV tylko z prawdziwych odczytow (rzadko); analizy przedluzaja ostatnia wartosc.
"""
import collections, datetime, os, time
import kline_core as K
import elm_core as E
import cs_csv as CS
try:
    import power_calc as P
except ImportError:                                 # raport bez mocy/spalania, reszta dziala
    P = None

PHASES = ("zimny (COLD)", "dogrzewanie (WARM)", "ciepły (HOT)")       # kody jak na wykresach
# odcinki predkosci (dolna, gorna, nazwa)
BANDS = ((0, 2, "postój"), (2, 50, "<50 km/h"), (50, 90, "50-90 km/h"), (90, 120, "90-120 km/h"),
         (120, 999, ">120 km/h"))
# PID: (nazwa w GUI, odstep [s] w fazach zimny / dogrzewanie / cieply)
SCHED = {
    0x05: ("ECT", (2.0, 3.0, 20.0)),
    0x03: ("Petla paliwa", (2.0, 3.0, 4.0)),
    0x0C: ("RPM", (0.6, 0.7, 0.5)),
    0x0D: ("Predkosc", (0.7, 0.6, 0.4)),
    0x0B: ("MAP", (1.0, 1.0, 0.7)),
    0x11: ("TPS", (1.2, 1.2, 0.8)),
    0x06: ("STFT", (1.0, 0.8, 0.6)),          # 5.9.1: STFT tak czesto jak sonda B1S1
    0x14: ("O2 B1S1", (1.0, 0.8, 0.6)),
    0x0E: ("Zaplon", (3.0, 3.0, 2.0)),
    0x04: ("Obciazenie", (3.0, 3.0, 2.0)),
    0x0F: ("IAT", (5.0, 5.0, 10.0)),
    0x07: ("LTFT", (20.0, 20.0, 30.0)),
    0x15: ("O2 B1S2", (30.0, 20.0, 20.0)),    # 5.9.1: zawsze, co 20-30 s; checkbox B1S2 = co 5 s
    0x01: ("MIL / DTC", (300.0, 300.0, 300.0)),
}
VOLT_IV = (3.0, 3.0, 3.0)                  # ATRV (tylko ELM) - koszt samego Bluetooth, bez K-line
FAST = {0x0C, 0x0D, 0x0B, 0x11}
SLOW = {0x0F, 0x07, 0x15, 0x05, 0x03}
B1S2_FAST = (5.0, 5.0, 5.0)                # checkbox "sonda B1S2" w Ustawieniach / Trasie
# wartosci wyliczane (TFT, IDC) tylko ze swiezych odczytow: maks. wiek skladnika [s]; LTFT bez limitu (zmienia sie wolno)
FRESH_MAX = {0x0C: 2.0, 0x0B: 2.0, 0x06: 3.0, 0x0F: 30.0}
FUELSYS = ("Fuel system 1 status", "code")
FUELSYS2 = ("Fuel system 2 status", "code")
EXTRA_IV = 60.0                            # PID-y spoza SCHED zgloszone przez ECU (np. 13, 1C) - wartosci stale
EXTRA_IV_STATIC = {0x13: 300.0, 0x1C: 300.0}
DTC_IV = 300.0                             # 5.14: co 5 min (bylo 10) odczyt 07 (oczekujace) i 03 (zapisane), nawet bez zmiany MIL
HONDA_BLOCKS = [(a, 0x10) for a in range(0x00, 0x60, 0x10)]
HONDA_EXTRA = [(0x90, 0x10), (0xA0, 0x01)]    # 9A petla, 9C obciazenie, A0 B1S2 (do CSV; plik _honda.csv zostaje 00-5F)
SLOW_DEADLINE = 10.0                       # PID z odstepem >= 10 s po terminie jest czytany przed szybkimi (koszt < 0.3 zapytania/s)

# ====================================================================== 5.14: sygnaly, grupy i profile odczytu (Live i Trasa)
# id: (etykieta, PID OBD2 albo None, nazwa w protokole Hondy albo None). "volt" = ATRV na ELM, bajt 0x17 Hondy na KKL.
SIGNALS = {
    "rpm": ("RPM", 0x0C, "RPM"), "spd": ("Prędkość", 0x0D, "Speed"), "map": ("MAP", 0x0B, "MAP"), "tps": ("TPS", 0x11, "TPS"),
    "ect": ("ECT", 0x05, "ECT"), "iat": ("IAT", 0x0F, "IAT"), "stft": ("STFT", 0x06, "STFT"), "ltft": ("LTFT", 0x07, "LTFT"),
    "loop": ("Pętla paliwa", 0x03, "Petla"), "o2a": ("O2 B1S1", 0x14, "O2"), "o2b": ("O2 B1S2", 0x15, "O2S2"),
    "adv": ("Zapłon", 0x0E, "Zaplon"), "load": ("Obciążenie", 0x04, "Load"), "volt": ("Napięcie", None, "Bateria"),
    "iacv": ("IACV (KKL)", None, "IACV"), "eld": ("ELD (KKL)", None, "ELD"), "altf": ("ALTF (KKL)", None, "ALTF"),
}
KKL_ONLY = ("iacv", "eld", "altf")
# wybrany sygnal -> towarzysze (dolaczani automatycznie)
COMPANIONS = {"map": ("iat", "rpm", "tps"), "stft": ("o2a", "loop", "ltft", "ect"), "o2b": ("o2a", "stft"), "adv": ("rpm", "map", "iat", "ect"),
              "spd": ("rpm",), "ect": ("iat", "rpm")}
# grupy do wielkosci liczonych: (glowne, towarzyszace)
GROUPS = {"Spalanie": (("rpm", "map", "spd"), ("iat", "stft", "ltft", "loop")), "Moc i moment": (("rpm", "spd", "map"), ("tps", "iat"))}
# nazwa: glowne, towarzyszace, do czego, serie wykresu, uklad, okno czasu, dodatki tylko dla protokolu Hondy
PROFILES = {
    "Jazda": dict(main=("rpm", "spd", "map", "tps"), side=("ect", "iat", "stft", "o2a", "ltft"), use="codzienna trasa",
                  chart=("rpm", "spd", "map", "tps"), layout="osobno", win="2 min"),
    "Dolot": dict(main=("map", "rpm", "tps"), side=("iat", "ect", "spd", "adv"), use="podciśnienie, nieszczelności, wykres MAP(RPM)",
                  chart=("rpm", "map"), layout="X–Y", win="5 min"),
    "Mieszanka": dict(main=("stft", "o2a", "rpm"), side=("ltft", "loop", "map", "ect"), use="filtr paliwa, korekty",
                      chart=("stft", "ltft", "o2a", "rpm"), layout="osobno", win="2 min"),
    "Sondy i katalizator": dict(main=("o2a", "o2b", "rpm"), side=("stft", "loop", "ect"), use="porównanie sond",
                                chart=("o2a", "o2b", "rpm"), layout="osobno", win="1 min"),
    "Bieg jałowy": dict(main=("rpm", "map", "adv"), side=("ect", "tps", "load", "volt"), use="falowanie obrotów",
                        chart=("rpm", "map", "adv"), layout="osobno", win="1 min", honda=("iacv", "eld", "altf")),
    "Zapłon i obciążenie": dict(main=("adv", "rpm", "map"), side=("tps", "load", "iat", "ect"), use="kąt zapłonu",
                                chart=("adv", "map", "rpm"), layout="osobno", win="1 min"),
    "Rozgrzewanie": dict(main=("ect", "rpm"), side=("iat", "stft", "loop", "spd"), use="termostat, czujniki",
                         chart=("ect", "iat", "rpm"), layout="osobno", win="całość"),
    "Elektryka": dict(main=("volt", "rpm"), side=("ect", "tps"), use="ładowanie",
                      chart=("volt", "rpm"), layout="osobno", win="2 min", honda=("iacv", "eld", "altf")),
    "Spalanie": dict(main=("rpm", "map", "spd"), side=("iat", "stft", "ltft", "loop"), use="L/100 km",
                     chart=("spd", "map", "rpm"), layout="osobno", win="5 min"),
    # RPM 9 z 12 odczytow, reszta po jednym - jak elm_core.PerfReader
    "Moc": dict(main=("rpm", "spd", "map"), side=("tps",), use="hamownia (pełny gaz na jednym biegu)",
                chart=("rpm", "spd", "map"), layout="osobno", win="30 s",
                seq=("rpm", "rpm", "rpm", "spd", "rpm", "rpm", "rpm", "map", "rpm", "rpm", "rpm", "tps")),
}
PROF_AUTO = "Automatyczny"                 # harmonogram Trasy sprzed 5.14: zalezny od temperatury i trybu jazdy
T_ELM, T_KKL, T_VOLT, HONDA_MS = 0.19, 0.118, 0.03, 26.0       # czas zapytania [s] (POMIAR 27-28.12); ATRV nie idzie do ECU; blok Hondy [ms]
GUARD = {"ect": 20.0, "volt": 20.0, "ltft": 30.0}               # gwarancje minimum [s]; kody co DTC_IV
TRIP_KEEP = {"rpm": 2.0, "spd": 3.0}       # Trasa: bez nich nie ma dystansu, trybu jazdy ani konca Dojazdu
REST_IV = 60.0                             # Trasa: PID-y spoza profilu


def clean_profile(p):
    """Poprawny profil uzytkownika {'main': [...], 'side': [...]} albo None."""
    if not isinstance(p, dict):
        return None
    main = [s for s in dict.fromkeys(p.get("main") or ()) if s in SIGNALS]
    side = [s for s in dict.fromkeys(p.get("side") or ()) if s in SIGNALS and s not in main]
    if not main:
        return None
    lay = p.get("layout") if p.get("layout") in ("osobno", "razem", "X–Y") else "osobno"
    return dict(main=tuple(main), side=tuple(side), use=str(p.get("use") or "własny"), layout=lay, win=str(p.get("win") or "2 min"),
                chart=tuple(s for s in (p.get("chart") or main) if s in main or s in side)[:4])


def all_profiles(cfg):
    """Profile wbudowane + wlasne (Ustawienia 'profiles')."""
    out = dict(PROFILES)
    for n, p in (cfg.get("profiles") or {}).items():
        q = clean_profile(p)
        if q and n not in PROFILES and n != PROF_AUTO:
            out[str(n)] = q
    return out


def with_companions(main, side=()):
    """Towarzysze sygnalow glownych dopisani do towarzyszacych."""
    side = list(side)
    for s in main:
        side += [c for c in COMPANIONS.get(s, ()) if c not in main and c not in side]
    return [s for s in side if s not in main]


def honda_groups(sigs):
    """Bloki protokolu Hondy (adres, ile) dla sygnalow: jeden na strone 16 B."""
    pg = {}
    for s in sigs:
        nm = SIGNALS[s][2]
        for a, v in K.HONDA_SENSORS.items():
            if v[0] == nm:
                lo, hi = pg.get(a & 0xF0, (a, a + v[2])); pg[a & 0xF0] = (min(lo, a), max(hi, a + v[2]))
    return [(lo, hi - lo) for _, (lo, hi) in sorted(pg.items())]


def profile_signals(p, mode):
    """(glowne, towarzyszace) dla mode 'ELM' / 'KKL' (OBD2 przez KKL) / 'HONDA' (protokol Hondy)."""
    side = list(p["side"])
    if mode == "HONDA":
        side += [s for s in p.get("honda", ()) if s not in side and s not in p["main"]]
        return list(p["main"]), side
    ok = lambda s: SIGNALS[s][1] is not None or (s == "volt" and mode == "ELM")
    return [s for s in p["main"] if ok(s)], [s for s in side if ok(s)]


def honda_split(main, side):
    """Bloki co cykl i bloki czytane na zmiane. Sygnal towarzyszacy z tej samej strony dolacza do bloku glownego (nic nie kosztuje)."""
    pages = {a & 0xF0 for a, _ in honda_groups(main)}
    page = {s: honda_groups([s])[0][0] & 0xF0 for s in side if honda_groups([s])}
    return honda_groups(list(main) + [s for s in side if page.get(s) in pages]), honda_groups([s for s in side if s in page and page[s] not in pages])


def forecast(p, mode, pause_ms=20.0):
    """Przewidywane odstepy [s] {sygnal: s}. Glowny = (liczba glownych + 1) x t, towarzyszacy = liczba towarzyszacych x glowny.
    Protokol Hondy: liczone od blokow (26 ms + przerwa)."""
    main, side = profile_signals(p, mode)
    if mode == "HONDA":
        fast, slow = honda_split(main, side); tb = (HONDA_MS + pause_ms) / 1000.0; cyc = (len(fast) + (1 if slow else 0)) * tb
        pages = {a & 0xF0 for a, _ in fast}; out = {}
        for s in main + side:
            g = honda_groups([s])
            if g:
                out[s] = cyc if g[0][0] & 0xF0 in pages else cyc * len(slow)
        return out
    t = T_ELM if mode == "ELM" else T_KKL
    if p.get("seq"):
        q = [s for s in p["seq"] if s in main or s in side]; tot = len(q) * t
        return {s: tot / q.count(s) for s in dict.fromkeys(q)}
    m = (sum(1 for s in main if s != "volt") + (1 if side else 0)) * t + (T_VOLT if "volt" in main else 0.0)
    return {**{s: m for s in main}, **{s: m * max(len(side), 1) for s in side}}


def forecast_text(p, mode, pause_ms=20.0):
    """Jedna linia: co i jak czesto bedzie czytane."""
    f = forecast(p, mode, pause_ms); sec = lambda x: (f"{x:.2f}" if x < 1 else f"{x:.1f}").replace(".", ",") + " s"; grp = {}
    for s, x in f.items():
        grp.setdefault(sec(x), []).append(SIGNALS[s][0].replace(" (KKL)", ""))
    return " · ".join(f"{', '.join(v)} co {k}" for k, v in grp.items())


def trip_intervals(p, kind):
    """Docelowe odstepy PID-ow w Trasie dla profilu: {pid: s}, odstep napiecia [s]. Gwarancje minimum zawsze dzialaja."""
    f = forecast(p, kind); iv = {pid: REST_IV for pid in SCHED}
    for s, x in f.items():
        if SIGNALS[s][1] is not None:
            iv[SIGNALS[s][1]] = x
    for s, x in {**GUARD, **TRIP_KEEP}.items():
        if SIGNALS[s][1] is not None:
            iv[SIGNALS[s][1]] = min(iv[SIGNALS[s][1]], x)
    iv[0x01] = DTC_IV
    return iv, min(f.get("volt", GUARD["volt"]), GUARD["volt"])


def fresh_limits(p, mode):
    """Maks. wiek skladnika TFT / IDC / mocy dla profilu: jak FRESH_MAX, a dla sygnalow towarzyszacych 1,3 x ich odstep (najwyzej 10 s)."""
    out = dict(FRESH_MAX); f = forecast(p, mode) if p else {}
    for s, x in f.items():
        pid = SIGNALS[s][1]
        if pid in out:
            out[pid] = max(out[pid], min(1.3 * x, 10.0))
    return out


ALARM_HOLD = 5.0                           # napiecie i TFT: przekroczenie musi trwac tyle sekund


def alarms(v, cfg):
    """5.14: przekroczone progi. v: {'rpm','ect','volt','tft','mil','dtc','dtc0'} - brak klucza = brak swiezego odczytu.
    Zwraca [(klucz, tekst, czas trwania wymagany [s])]."""
    out = []; g = lambda k, d: float(cfg.get(k, d)); n = lambda x: f"{x:.1f}".replace(".", ",")
    run = (v.get("rpm") or 0) >= 400
    if v.get("ect") is not None and v["ect"] > g("al_ect", 100):
        out.append(("ect", f"Ciecz {v['ect']:.0f} °C – zatrzymaj się i sprawdź chłodzenie", 0.0))
    if run and v.get("volt") is not None and v["volt"] < g("al_volt", 13.2):
        out.append(("volt", f"Napięcie {n(v['volt'])} V przy pracującym silniku – słabe ładowanie", ALARM_HOLD))
    if run and v.get("tft") is not None and abs(v["tft"]) > g("al_tft", 20):
        out.append(("tft", f"Korekta paliwa {v['tft']:+.0f} % – mieszanka poza zakresem", ALARM_HOLD))
    if v.get("mil"):
        out.append(("mil", "Kontrolka silnika świeci – odczytaj kody w karcie Testy", 0.0))
    if v.get("dtc") is not None and v.get("dtc0") is not None and v["dtc"] > v["dtc0"]:
        out.append(("dtc", f"Nowy kod błędu (zapisane: {v['dtc']:.0f}) – odczytaj kody w karcie Testy", 0.0))
    return out


T_PEND = ("Trasa: oczekujace DTC (07)", "")  # 1 OL zimny, 2 CL, 4 OL obciazenie/hamowanie silnikiem, 8 OL blad, 16 CL blad O2
T_PHASE = ("Trasa: faza silnika", "")
T_BAND = ("Trasa: odcinek predkosci", "")
T_ALT = ("Trasa: ladowanie alternatora (ELD)", "")       # 0 = silnik nie pracuje (bez ladowania), 1 = LO, 2 = HI (ELM: ATRV, KKL: bajt Hondy 0x17)
# krotkie opisy wartosci kodowych - wykresy w zakladce Logi (wartosci w CSV zostaja liczbami)
CAT_LABELS = {
    "Trasa: tryb jazdy": {0: "OFF", 1: "IDLE", 2: "ACC", 3: "CRU", 4: "EB", 5: "VAR"},
    "Trasa: odcinek": {0: "STOP", 1: "<50", 2: "50-90", 3: "90-120", 4: ">120"},
    "Trasa: faza": {0: "COLD", 1: "WARM", 2: "HOT"},
    "Trasa: MIL": {0: "OFF", 1: "ON"},
    "Trasa: ladowanie": {0: "OFF", 1: "LO", 2: "HI"},
    "Trasa: kalibracja": {0: "-", 1: "KAL"},
    "Fuel system 1 status": {0: "-", 1: "OL", 2: "CL", 4: "OL-drv", 8: "OL-flt", 16: "CL-flt"},
    "Fuel system 2 status": {0: "-", 1: "OL", 2: "CL", 4: "OL-drv", 8: "OL-flt", 16: "CL-flt"},
    "Honda: Fuel system status": {0: "-", 1: "OL", 2: "CL", 4: "OL-drv", 8: "OL-flt", 16: "CL-flt"},
    "Honda flaga: ": {0: "0", 1: "1"},
}
CAT_HELP = ("Tryb: OFF silnik off, IDLE postoj, ACC przyspieszanie, CRU stala jazda, EB hamowanie silnikiem, VAR zmienna. "
            "Petla: OL otwarta (zimny), CL zamknieta (O2), OL-drv otwarta (obciazenie / odciecie), OL-flt otwarta (blad), "
            "CL-flt zamknieta z bledem O2. Ladowanie (silnik pracuje): HI ok. 13.8-14.5 V, LO ok. 12.5-13.4 V (ELD: male "
            "obciazenie). Bateria bez ladowania (silnik stoi): ok. 12.0-12.7 V - bez stanu.")
# Alternator z ELD: dwa poziomy ladowania. Progi z histereza [V], do zmiany w Ustawieniach.
# zrodla: Honda two-stage ELD - ok. 12.6 V (male obciazenie) / 14.5 V (duze), decyzja PCM (ELD, RPM, predkosc,
#       ECT, IAT). Na OBD pin 16 napiecie jest troche nizsze niz na alternatorze. Stan liczony tylko, gdy RPM > 400.
ALT_LO_BELOW = 13.45
ALT_HI_ABOVE = 13.75


def configure(cfg):
    """Progi ladowania z Ustawien. LO musi byc nizej niz HI."""
    global ALT_LO_BELOW, ALT_HI_ABOVE, COMMUTE_SPLIT_H, NOSTART_S
    try:
        NOSTART_S = 60.0 * min(max(float(cfg.get("commute_nostart_min", 20)), 2.0), 240.0)
    except (TypeError, ValueError):
        NOSTART_S = 20 * 60.0
    try:
        COMMUTE_SPLIT_H = min(max(int(cfg.get("commute_split_h", 12)), 0), 24)
    except (TypeError, ValueError):
        COMMUTE_SPLIT_H = 12
    try:
        lo, hi = (float(str(cfg.get(k, d)).replace(",", ".")) for k, d in (("alt_lo", 13.45), ("alt_hi", 13.75)))
        if 12.0 <= lo < hi <= 15.0:
            ALT_LO_BELOW, ALT_HI_ABOVE = lo, hi
    except (TypeError, ValueError):
        pass


def cat_labels(name):
    """Opis wartosci kodowej serii (lub None, gdy seria jest zwykla liczba). Rozpoznaje tez nazwy z opisem w nawiasie."""
    for k, v in CAT_LABELS.items():
        if name.startswith(k):
            return v
    return None


def alt_state(v, prev):
    """1 = LO, 2 = HI. Miedzy progami zostaje poprzedni stan."""
    if v is None:
        return prev
    if v >= ALT_HI_ABOVE:
        return 2
    if v <= ALT_LO_BELOW:
        return 1
    return prev if prev is not None else (2 if v >= 13.6 else 1)


def alt_spans(t, v, rpm=None):
    """Odcinki czasu [(t_od, t_do, stan)] stanu ladowania z serii napiecia.
    rpm = seria {'t','v'} obrotow (opcjonalnie) - stan tylko, gdy silnik pracuje (RPM > 400)."""
    out = []; st = None
    hr = CS.Hold(rpm, 15) if rpm else None
    for tt, vv in zip(t, v):
        r = hr.at(tt) if hr else None
        if vv < 11.5 or (hr and (r is None or r < 400)) or (not hr and vv < 12.9):   # silnik nie pracuje - bez stanu
            st2 = None
        else:
            st2 = alt_state(vv, st)
        if out and out[-1][2] == st2:
            out[-1] = (out[-1][0], tt, st2)
        else:
            if out:
                out[-1] = (out[-1][0], tt, out[-1][2])
            out.append((tt, tt, st2))
        st = st2
    return [x for x in out if x[2] is not None]
T_DIST = ("Trasa: dystans", "km")
T_DTC = ("Trasa: liczba DTC", "")
T_MIL = ("Trasa: MIL", "")
# tryby jazdy. Mnoznik odstepu PID-u w danym trybie (<1 = czesciej). PID-y spoza listy: 1.0
MODES = ("silnik off (OFF)", "postoj (IDLE)", "przyspieszanie (ACC)", "stala jazda (CRU)", "ham. silnikiem (EB)",
         "jazda zmienna (VAR)")
MODE_PL = ("silnik wyłączony (OFF)", "postój (IDLE)", "przyspieszanie (ACC)", "stała jazda (CRU)",
           "hamowanie silnikiem (EB)", "jazda zmienna (VAR)")
MODE_MUL = {
    0: {0x0C: 1.0, 0x0D: 3.0, 0x0B: 3.0, 0x11: 3.0, 0x06: 3.0, 0x14: 3.0, 0x0E: 3.0, 0x04: 3.0, 0x15: 3.0},
    1: {0x0D: 1.5, 0x11: 1.5, 0x0E: 0.7, 0x06: 0.8, 0x14: 0.8, 0x0B: 0.9},
    2: {0x0C: 0.6, 0x0B: 0.6, 0x11: 0.6, 0x0D: 0.8, 0x0E: 0.6, 0x04: 0.7, 0x06: 1.5, 0x07: 2.0, 0x05: 1.5, 0x0F: 1.5},
    3: {0x06: 0.7, 0x14: 0.6, 0x07: 0.6, 0x15: 0.6, 0x11: 1.3, 0x0C: 1.2},
    4: {0x03: 0.3, 0x14: 0.8, 0x0C: 0.8, 0x0D: 0.8, 0x06: 1.5},
    5: {},
}
T_MODE = ("Trasa: tryb jazdy", "")
T_CAL = ("Trasa: kalibracja startowa", "")   # 5.11: 1 = odczyt MAP / kalibracja TPS trwa, 0 = koniec (raport: przerwa 'start')
NOSTART_S = 20 * 60.0                     # 5.11: Dojazd konczy sie, gdy silnik nie ruszyl przez tyle sekund (Ustawienia dojazdu)
DROP_RETRY = 120.0                         # pominiety PID - ponowna proba po 2 min
FS_TXT = {1: "otwarta (zimny)", 2: "zamknięta", 4: "otwarta (obciążenie / odcięcie)",
          8: "otwarta (błąd)", 16: "zamknięta (błąd O2)"}


def band_of(spd):
    for i, (lo, hi, _) in enumerate(BANDS):
        if lo <= spd < hi:
            return i
    return len(BANDS) - 1


def supported_pids(be, raw=None, stop=None):
    """5.11: lista PID-ow z 0100/0120/... (jedna funkcja dla odczytu startowego i Trasy). Zwraca (zbior, czy_0100_odpowiedzialo)."""
    raw = raw or (lambda req, d: None); stop = stop or (lambda: False)
    sup = set(); base = 0x00; first_ok = False
    while base <= 0xA0 and not stop():
        d = be.get_pid(base); raw(f"01{base:02X}", d)
        if d is None or len(d) < 4:
            break
        first_ok = first_ok or base == 0
        m = int.from_bytes(d[:4], "big")
        sup |= {base + i + 1 for i in range(32) if m & (1 << (31 - i))}
        if not m & 1:                                     # bit 'kolejne 32 PID-y'
            break
        base += 0x20
    return sup, first_ok


def read_codes(be, modes=(0x03, 0x07), raw=None):
    """5.11: kody 03 (zapisane) i 07 (oczekujace) - jedna petla dla Trasy (start, co 10 min, koniec). Zwraca {tryb: [kody]}."""
    out = {}
    for mode in modes:
        p = be.request([mode]) or []
        if raw:
            raw(f"{mode:02X}", " | ".join(" ".join(f"{b:02X}" for b in x) for x in p) if p else None)
        out[mode] = K.decode_dtcs(p, mode + 0x40)
    return out


def full_obd_read(be, w, out, pids=None, limit_s=25.0, raw=None, stop=None):
    """jednorazowy odczyt WSZYSTKIEGO, co ECU udostepnia w OBD2 (Live i Trasa na starcie).
    pids=None -> lista z 0100/0120/...; zapis do CSV (nazwy Car Scannera + serie Trasa: MIL / liczba DTC, petla paliwa).
    Zwraca (vals {pid: wartosc}, sup {pid}, ile_ok). raw(req, d) - opcjonalny zapis surowych odpowiedzi."""
    raw = raw or (lambda req, d: None); stop = stop or (lambda: False)
    t_end = time.perf_counter() + limit_s; vals = {}; n_ok = 0
    if pids is None:
        sup, _ok = supported_pids(be, raw, stop)
        pids = sorted(p for p in sup if p % 0x20)
    else:
        sup = set(pids)
    for pid in pids:
        if stop() or time.perf_counter() > t_end:
            break
        d = be.get_pid(pid); raw(f"01{pid:02X}", d)
        if d is None:
            continue
        ts = time.time(); n_ok += 1
        if pid == 0x01:
            mil = bool(d[0] & 0x80); n = d[0] & 0x7F
            w.write(T_MIL[0], int(mil), "", ts); w.write(T_DTC[0], n, "", ts)
            vals[pid] = float(n); continue
        if pid == 0x03:
            w.write(FUELSYS[0], float(d[0]), FUELSYS[1], ts)
            vals[pid] = float(d[0]); continue          # 5.9.1: bank 2 nie istnieje (D16Y7) - bez zapisu
        v = K.pid_value(pid, d)
        if v is None:
            w.write(f"PID 01{pid:02X} {K.pid_name(pid)} (A)", float(d[0]) if d else 0.0, "", ts)
            continue
        vals[pid] = v
        if pid in CS.CS_NAMES:
            name, unit = CS.CS_NAMES[pid]; w.write(name, float(v), unit, ts)
            if pid in CS.O2_STFT and len(d) >= 2 and d[1] != 0xFF:
                w.write(CS.O2_STFT[pid], (d[1] - 128) * 100 / 128, "%", ts)
        else:
            w.write(f"PID 01{pid:02X} {K.pid_name(pid)}", float(v), "", ts)
    for name, val, unit in CS.derived_for(0x06, vals) + CS.derived_for(0x0C, vals):
        w.write(name, float(val), unit)
    if be.kind == "ELM" and not stop():
        try:
            lines = be.link.cmd("ATRV", 2.0)[0]; rv = " ".join(lines).strip()
            raw("ATRV", rv or None)
            v = E.atrv_volts(lines)
            if v is not None:
                w.write(CS.VOLT, v, "V")
        except AttributeError:
            pass
    return vals, sup, n_ok


class TripLogger:
    """Petla odczytu trasy. Wywolywana w watku roboczym. GUI czyta stan przez snapshot()."""

    def __init__(self, be, out, csv_dir, stop, flush_marks=None, reconnect=None, b1s2=False, tps_cal=None, map_cal=None,
                 profile=None, auto_end_s=None, session_ref=None):
        # 5.12: session_ref = {"map": kPa, "volt": V, "age_s": s} z testu przed jazda (silnik zgaszony), gdy swiezy
        self.session_ref = session_ref or {}
        self.be = be; self.out = out; self.csv_dir = csv_dir; self.stop = stop; self.b1s2 = bool(b1s2)
        # 5.14: profil odczytu (slownik z PROFILES / wlasny) ustala docelowe odstepy; None = harmonogram automatyczny
        self.profile = profile; self.prof_iv, self.volt_iv = trip_intervals(profile, be.kind) if profile else ({}, None)
        self.fresh_max = fresh_limits(profile, be.kind); self.alt_cap = max(10.0, 1.5 * (self.volt_iv or 0))
        self.auto_end_s = auto_end_s; self.engine_seen = False; self.t_engine_off = None; self.auto_ended = False
        self.alt = None; self.alt_time = collections.Counter(); self.alt_t = None
        self.map_cal = map_cal; self.map_ref = None         # map_cal(kPa) - odczyt referencyjny MAP do Ustawien
        self.tps_cal = tps_cal; self.notice = ""            # tps_cal((min, max)) - zapis kalibracji w Ustawieniach
        self.final = []; self.final_limit_s = 20.0
        self.flush_marks = flush_marks or (lambda w: None); self.reconnect = reconnect
        self.phase = None; self.boost_until = 0.0; self.vals = {}; self.raw = {}
        self.last_t = {}; self.hist = collections.defaultdict(lambda: collections.deque(maxlen=25))
        self.nreq = collections.Counter(); self.fail = collections.Counter(); self.dropped = set()
        self.dist = 0.0; self.spd_prev = None; self.t_start = time.perf_counter(); self.req_times = collections.deque(maxlen=60)
        self.pids = list(SCHED); self.volt = None; self.last_volt = -1e9; self.mil0 = None; self.path = ""
        self.rows = 0; self.loop = None; self._snap = {}; self.events = 0
        self.sched = dict(SCHED); self._dtc_seen = {}; self.raw_f = None; self.last_dtc = time.perf_counter()
        self.honda_every = 0.0; self.last_honda = time.perf_counter(); self.honda_f = None; self.honda_n = 0
        self.honda_fail = 0; self.honda_vals = {}
        # tryby jazdy i stan polaczenia dla GUI
        self.mode = None; self.mode_cand = None; self.mode_cand_t = 0.0; self.mode_time = collections.Counter()
        self.mode_t = None; self.spd_hist = collections.deque(maxlen=40); self.tps_min = None
        self.dropped_t = {}; self.last_ok = None; self.state = "start"; self.err_n = 0; self.reconnects = 0
        self.force = []; self.sup = set(); self.loop_closed = False       # PID-y do odczytu od razu; 0103 przy zamknietym gazie

    # ------------------------------------------------------------ harmonogram
    def iv(self, pid, now):
        if self.profile:                                   # 5.14: odstepy z profilu, bez mnoznikow fazy i trybu jazdy
            v = self.prof_iv.get(pid, self.sched[pid][1][0])
            v = min(v, B1S2_FAST[0]) if pid == 0x15 and self.b1s2 else v
            return v * 0.88 if v < 2.0 else v               # glowne: maly zapas na czekanie za innym zapytaniem
        ph = 0 if self.phase is None else self.phase
        v = self.sched[pid][1][ph]
        if pid in SCHED and self.mode is not None:
            v *= MODE_MUL[self.mode].get(pid, 1.0)
        if now < self.boost_until:
            v = v * 0.5 if pid in FAST else (v * 2 if pid in SLOW else v)
        return v

    def pick(self, now):
        best = None; score = -1.0
        while self.force:                                  # np. 0103 zaraz po zmianie trybu jazdy
            p = self.force.pop(0)
            if p in self.pids and p not in self.dropped and now - self.last_t.get(p, -1e9) > 1.0:
                return p, 1e6
        for p in self.pids:
            if p in self.dropped:
                if now - self.dropped_t.get(p, now) < DROP_RETRY:
                    continue
                self.dropped.discard(p); self.fail[p] = 3          # 2 kolejne bledy = znow pominiety
            last = self.last_t.get(p)
            iv = self.iv(p, now)
            s = 1e9 - self.pids.index(p) if last is None else (now - last) / iv
            if last is not None and iv >= SLOW_DEADLINE and s >= 1.0:
                s += 1000.0                                # wolny PID po terminie nie czeka na szybkie
            if s > score:
                best, score = p, s
        return best, score

    def _phase_update(self, ect):
        old = self.phase
        if old is None:
            new = 2 if ect >= 80 else (1 if ect >= 50 else 0)
        elif old == 0:
            new = 1 if ect >= 50 else 0
        elif old == 1:
            new = 2 if ect >= 80 else (0 if ect < 45 else 1)
        else:
            new = 2 if ect >= 75 else 1
        if new != old:
            self.phase = new
            el = time.perf_counter() - self.t_start
            self.out(f"  [{el / 60:5.1f} min] Silnik {PHASES[new].split(' (')[0]}: {ect:.0f} °C")
            return True
        return False

    def _transient(self, pid, v):
        prev = self.vals.get(pid)
        if prev is None:
            return
        lim = {0x11: 4.0, 0x0D: 5.0, 0x0C: 400.0}.get(pid)
        if lim and abs(v - prev) >= lim:
            self.boost_until = time.perf_counter() + 4.0

    # ------------------------------------------------------------ tryb jazdy
    def _mode_calc(self, now):
        rpm = self.vals.get(0x0C); spd = self.vals.get(0x0D); tps = self.vals.get(0x11)
        if rpm is None:
            return None
        if rpm < 300:
            return 0
        if spd is None:
            return None
        if spd < 2:
            return 1
        # nachylenie prostej z ostatnich 4 s (odporne na rozdzielczosc 1 km/h i szum)
        h = [x for x in self.spd_hist if now - x[0] <= 4.0]
        dv = 0.0
        if len(h) >= 3 and h[-1][0] - h[0][0] >= 2.0:
            n = len(h); mt = sum(x[0] for x in h) / n; mv = sum(x[1] for x in h) / n
            den = sum((x[0] - mt) ** 2 for x in h)
            dv = sum((x[0] - mt) * (x[1] - mv) for x in h) / den if den > 0 else 0.0
        closed = tps is not None and self.tps_min is not None and tps <= self.tps_min + 1.5
        opened = tps is not None and self.tps_min is not None and tps - self.tps_min >= 15
        if dv >= 1.5 or (opened and dv >= 0.7):
            return 2
        if closed and dv <= -1.0 and rpm > 1200:
            return 4
        if abs(dv) < 1.0 and not closed:
            return 3
        return 5

    def _mode_update(self, w, now, ts):
        m = self._mode_calc(now)
        if m is None:
            return
        if self.mode_t is not None and self.mode is not None:
            self.mode_time[self.mode] += min(now - self.mode_t, 5.0)
        self.mode_t = now
        if m == self.mode:
            self.mode_cand = None; return
        if m != self.mode_cand:
            self.mode_cand = m; self.mode_cand_t = now
        hold = 0.0 if m in (0, 1) or self.mode is None else 2.0   # 2 s potwierdzenia
        if now - self.mode_cand_t >= hold:
            self.mode = m; self.mode_cand = None
            w.write(T_MODE[0], m, "", ts)
            if m != 0:
                self.force.append(0x03)                    # petla paliwa od razu (odciecie / powrot do CL)

    # ------------------------------------------------------------ zapis
    def _write(self, w, pid, d, v, ts):
        if pid in CS.CS_NAMES:
            name, unit = CS.CS_NAMES[pid]; w.write(name, float(v), unit, ts)
            if pid in CS.O2_STFT and len(d) >= 2 and d[1] != 0xFF:
                w.write(CS.O2_STFT[pid], (d[1] - 128) * 100 / 128, "%", ts)
        now = time.perf_counter()
        fresh = {p: x for p, x in self.vals.items() if p not in self.fresh_max or now - self.last_t.get(p, -1e9) <= self.fresh_max[p]}
        for name, val, unit in CS.derived_for(pid, fresh):   # brak swiezego skladnika = brak wpisu (bez kopii)
            w.write(name, float(val), unit, ts)

    def _supported(self):
        sup, ok = supported_pids(self.be, self._raw)
        if not ok:
            self.out("  ECU nie odpowiedziało na 0100 (lista PID-ów) - używam listy zapisanej w programie")
            return set(SCHED) | {0x13, 0x1C}
        return sup

    # ------------------------------------------------------------ surowe odpowiedzi
    def _raw(self, req, d, ms=None, src="OBD"):
        if not self.raw_f:
            return
        try:
            self.raw_f.write(f"{datetime.datetime.now():%H:%M:%S.%f}"[:-3] + f";{time.perf_counter() - self.t_start:.2f};{src};{req};"
                             + ("NO DATA" if d is None else (" ".join(f"{b:02X}" for b in d) if not isinstance(d, str) else d))
                             + (f";{ms:.0f}" if ms is not None else ";") + "\n")
        except (OSError, ValueError):
            pass

    def _dtc_periodic(self, w):
        now = time.perf_counter()
        if now - self.last_dtc < DTC_IV:
            return
        self.last_dtc = now
        for mode, c in read_codes(self.be, (0x07, 0x03), self._raw).items():
            if mode == 0x07:
                w.write(T_PEND[0], len(c), "")
            new = set(c) - self._dtc_seen.get(mode, set())
            if mode in self._dtc_seen and new:                 # pierwszy odczyt = stan ze startu (juz wypisany)
                self.out(f"! [{(now - self.t_start) / 60:5.1f} min] NOWY KOD BŁĘDU - "
                         f"{'oczekujący (07)' if mode == 0x07 else 'zapisany (03)'}: {', '.join(sorted(new))}")
            self._dtc_seen[mode] = set(c)

    # ------------------------------------------------------------ migawka pamieci Hondy (tylko KKL)
    def _honda_snap(self, w):
        if self.be.kind != "KKL" or not self.honda_every or self.honda_fail >= 5:
            return
        now = time.perf_counter()
        if now - self.last_honda < self.honda_every:
            return
        self.last_honda = now
        link = self.be.link; t = time.perf_counter(); ts = time.time()
        ok, _ = link.honda_enter_now() if link.session and link.mode == "obd" else (False, b"")
        mem = {}
        if ok:
            mem, _f = K.honda_read_blocks(link, HONDA_BLOCKS + HONDA_EXTRA)
        link.close(); link.quick_quiet_ms = 500             # powrot do OBD: init po 0.5 s ciszy (test 27.12: dziala)
        try:
            back = link.init_5baud()
        finally:
            link.quick_quiet_ms = None
        if not back:
            back = link.ensure("3")
        dt = time.perf_counter() - t
        if not mem:
            self.honda_fail += 1
            self._raw("HONDA 00-5F", None, dt * 1000, "HONDA")
            if self.honda_fail == 5:
                self.out("  Migawki Hondy: 5 nieudanych z rzędu - wyłączam do końca trasy (OBD2 działa dalej)")
            return
        self.honda_fail = 0; self.honda_n += 1
        self._raw("HONDA 00-5F", " ".join(f"{mem[a]:02X}" if a in mem else "--" for a in range(0x60)), dt * 1000, "HONDA")
        vals = K.honda_values(mem); self.honda_vals = vals
        for nm, v in vals.items():
            if nm in CS.HONDA_CSV:
                w.write(CS.HONDA_CSV[nm][0], round(float(v), 3), CS.HONDA_CSV[nm][1], ts)
        if "Bateria" in vals:                              # KKL nie ma ATRV - napiecie i stan HI/LO z bajtu ECU 0x17
            self.volt = float(vals["Bateria"]); self._alt_update(w, now, vals.get("RPM"))
        for a in (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x18, 0x19, 0x27, 0x28, 0x29, 0x3C):
            if a in mem:
                w.write(f"Honda raw 0x{a:02X}", mem[a], "", ts)
        for k, v in K.honda_flags(mem).items():            # flagi wg profilu ECU
            w.write(K.FLAG_PREFIX + k, v, "", ts)
        if self.honda_f:
            spd = self.vals.get(0x0D); lab = f"{PHASES[self.phase] if self.phase is not None else '?'}/{'-' if spd is None else int(spd)}"
            self.honda_f.write(f"{now - self.t_start:.2f};{lab};" + ";".join(f"{mem[a]:02X}" if a in mem else "" for a in range(0x60)) + "\n")
        if self.honda_n == 1:
            self.out(f"  migawka Hondy OK ({dt:.1f} s z powrotem do OBD) - kolejne co {self.honda_every:.0f} s")

    def _read_volt(self, w, now):
        if self.be.kind != "ELM":
            return
        ph = 0 if self.phase is None else self.phase
        if now - self.last_volt < (self.volt_iv if self.profile else VOLT_IV[ph]):
            return
        self.last_volt = now
        lines = self.be.link.cmd("ATRV", 2.0)[0]; rv = " ".join(lines).strip()
        self._raw("ATRV", rv or None, src="ELM")
        v = E.atrv_volts(lines)
        if v is None:
            return
        self.volt = v; w.write(CS.VOLT, self.volt, "V")
        self._alt_update(w, now)

    def _alt_update(self, w, now, rpm=None):
        """stan ladowania alternatora z ELD (HI / LO) - tylko przy pracujacym silniku.
        5.9.1: silnik pracuje = swiezy odczyt RPM (< 5 s) >= 400 i ECU odpowiada. Gdy ECU milczy (silnik / zaplon off),
        a ELM dalej czyta ATRV: stan 0 = bez ladowania (napiecie akumulatora), bez oceny HI / LO."""
        if self.volt is None:
            return
        if rpm is not None:                                  # KKL: RPM z tej samej migawki Hondy co napiecie
            running = rpm >= 400
        else:
            running = (self.state == "ok" and (self.vals.get(0x0C) or 0) >= 400
                       and now - self.last_t.get(0x0C, -1e9) <= 5.0)
        if not running:
            if self.alt in (1, 2):
                self.out(f"  [{(now - self.t_start) / 60:5.1f} min] Ładowanie: brak – silnik nie pracuje ({self.volt:.2f} V, akumulator)")
                if self.alt_t is not None:
                    self.alt_time[self.alt] += min(now - self.alt_t, self.alt_cap)
            self.alt = None; self.alt_t = None
            w.write(T_ALT[0], 0, "")
            return
        if self.alt is not None and self.alt_t is not None:
            self.alt_time[self.alt] += min(now - self.alt_t, self.alt_cap)
        self.alt_t = now
        st = alt_state(self.volt, self.alt)
        if st != self.alt and self.alt is not None:
            el = (now - self.t_start) / 60
            self.out(f"  [{el:5.1f} min] Ładowanie: {'HI' if st == 2 else 'LO'} ({self.volt:.2f} V)"
                     + (""))
        self.alt = st
        w.write(T_ALT[0], st, "")

    def _dtc_check(self, d):
        mil = bool(d[0] & 0x80); n = d[0] & 0x7F
        if self.mil0 is None:
            self.mil0 = (mil, n)
            self.out(f"  Kontrolka MIL (Check Engine): {'ŚWIECI' if mil else 'zgaszona'}, zapisanych kodów: {n}")
            return mil, n
        if (mil, n) != self.mil0:
            self.out(f"! ZMIANA: kontrolka MIL {'ŚWIECI' if mil else 'zgaszona'}, kodów {n} (było {self.mil0[1]}) - odczytuję kody")
            for mode, c in read_codes(self.be, raw=self._raw).items():
                self.out(f"  {'zapisane (03)' if mode == 3 else 'oczekujące (07)'}: {', '.join(c) if c else 'brak'}")
            self.mil0 = (mil, n)
        return mil, n

    # ------------------------------------------------------------ stan ECU na starcie / koncu
    def _ecu_state(self, label):
        """Jedna linia stanu ECU; pelny opis kodow i zamrozonej ramki tylko, gdy sa kody."""
        try:
            d = self.be.get_pid(0x01); self._raw("0101", d)
            codes = read_codes(self.be, raw=self._raw)
            txt = []
            if d:
                mon = [x for x in E.decode_monitors(d) if x.split()[-1] in ("gotowy", "NIEGOTOWY")]; ok = sum(1 for x in mon if x.endswith(" gotowy"))
                txt.append(f"MIL {'ŚWIECI' if d[0] & 0x80 else 'zgaszona'}"); txt.append(f"monitory gotowe {ok}/{len(mon)}")
            txt.append("kody: " + (", ".join(codes[3]) or "brak")); txt.append("oczekujące: " + (", ".join(codes[7]) or "brak"))
            self.out(f"  Stan ECU ({label}): " + " · ".join(txt))
            self._dtc_seen = {m: set(c) for m, c in codes.items()}
            if codes[3]:
                E.read_dtc(self.be, lambda s: self._raw("DTC", s.strip(), src="OPIS") if s.strip() else None)
        except K.Aborted:
            return
        except Exception as ex:                            # takze OSError: petla glowna polaczy sie ponownie
            self.out(f"  (stan ECU pominięty: {ex})")

    # ------------------------------------------------------------ odczyt koncowy po Stop
    def _final_read(self, w, limit_s=None):
        """Po Stop: jeszcze raz MIL, kody 03/07, napiecie i kazdy PID z listy (jeden odczyt). Stop jest tu ignorowany,
        bo wlasnie zostal nacisniety; calosc ograniczona do limit_s (domyslnie self.final_limit_s = 20 s;
        5.11: przy zamykaniu programu GUI skraca do ok. 4 s albo pomija, zeby CSV zamknal sie przed wyjsciem)."""
        limit_s = self.final_limit_s if limit_s is None else limit_s
        if limit_s <= 0:
            self.out("Odczyt końcowy pominięty (zamykanie programu)."); return
        if self.last_ok is None or time.perf_counter() - self.last_ok > 10.0 or self.be is None:
            self.out("Odczyt końcowy pominięty: ECU nie odpowiada."); return
        self.out("Odczyt końcowy (kilka sekund)…")
        try:
            self.be.set_abort(None)
        except Exception as ex:
            self.out(f"  (odczyt końcowy: set_abort: {ex})")
        t_end = time.perf_counter() + limit_s; ts = None
        try:
            d = self.be.get_pid(0x01); self._raw("0101", d)
            if d:
                mil = bool(d[0] & 0x80); n = d[0] & 0x7F; ts = time.time()
                w.write(T_MIL[0], int(mil), "", ts); w.write(T_DTC[0], n, "", ts)
                self.final.append(f"MIL (Check Engine): {'ŚWIECI' if mil else 'zgaszona'}, zapisanych kodów: {n}")
            for mode, c in read_codes(self.be, raw=self._raw).items():
                self.final.append(f"kody {'zapisane (03)' if mode == 3 else 'oczekujące (07)'}: {', '.join(c) if c else 'brak'}")
            if self.be.kind == "ELM":
                v = E.atrv_volts(self.be.link.cmd("ATRV", 2.0)[0])
                if v is not None:
                    w.write(CS.VOLT, v, "V"); self.final.append(f"napięcie: {v:.2f} V")
            n_ok = 0
            for pid in self.pids + sorted(self.sup - set(self.pids)):   # takze PID-y spoza harmonogramu (np. 0115)
                if pid == 0x01 or pid in self.dropped or time.perf_counter() > t_end:
                    continue
                d = self.be.get_pid(pid); self._raw(f"01{pid:02X}", d)
                if d is None:
                    continue
                ts = time.time(); n_ok += 1
                if pid == 0x03:
                    w.write(FUELSYS[0], float(d[0]), FUELSYS[1], ts)
                    self.final.append(f"pętla paliwa: {FS_TXT.get(d[0], d[0])}")
                    continue
                v = K.pid_value(pid, d)
                if v is None:
                    w.write(f"PID 01{pid:02X} {K.pid_name(pid)} (A)", float(d[0]) if d else 0.0, "", ts); continue
                self.vals[pid] = v; self._write(w, pid, d, v, ts)
            self.final.append(f"odczytano końcowo {n_ok} PID-ów"
                              + (" (przerwano po limicie czasu)" if time.perf_counter() > t_end else ""))
        except Exception as ex:
            self.final.append(f"odczyt końcowy przerwany: {type(ex).__name__}: {ex}")
        finally:
            try:
                self.be.set_abort(self.stop)
            except Exception as ex:
                self.out(f"  (odczyt końcowy: set_abort: {ex})")
        for ln in self.final:
            self.out("  " + ln)

    # ------------------------------------------------------------ Dojazd: koniec po zgaszeniu silnika
    def _engine_track(self, now):
        """Silnik pracuje = ECU odpowiada i swiezy RPM (< 5 s) >= 400. Liczy czas od zgaszenia."""
        rpm_ok = now - self.last_t.get(0x0C, -1e9) <= 5.0 and (self.vals.get(0x0C) or 0) >= 400
        if self.state == "ok" and rpm_ok:
            self.engine_seen = True; self.t_engine_off = None
        elif self.t_engine_off is None:
            ref = self.last_t.get(0x0C) if self.state != "ok" and self.last_t.get(0x0C) else now
            self.t_engine_off = min(ref, now)

    def _auto_end_due(self, now=None):
        """True, gdy tryb Dojazd i silnik nie pracuje od auto_end_s (liczone po pierwszym uruchomieniu).
        5.11: gdy silnik w ogole nie ruszyl (zaplon ON i OFF bez rozruchu) - koniec po NOSTART_S od startu trasy."""
        if not self.auto_end_s:
            return False
        now = time.perf_counter() if now is None else now
        if not self.engine_seen:
            if now - self.t_start >= NOSTART_S:
                if not self.auto_ended:
                    self.auto_ended = True
                    self.out(f"  [{(now - self.t_start) / 60:5.1f} min] Dojazd: silnik nie został uruchomiony od "
                             f"{NOSTART_S / 60:.0f} min – kończę trasę.")
                return True
            return False
        if self.t_engine_off is None:
            if self.state in ("link", "ecu") and self.last_ok is not None:
                self.t_engine_off = self.last_ok
            else:
                return False
        if now - self.t_engine_off >= self.auto_end_s:
            if not self.auto_ended:
                self.auto_ended = True
                self.out(f"  [{(now - self.t_start) / 60:5.1f} min] Dojazd: silnik nie pracuje od "
                         f"{(now - self.t_engine_off) / 60:.1f} min – kończę trasę i zapisuję raport.")
            return True
        return False

    def _wait(self, s):
        end = time.perf_counter() + s
        while time.perf_counter() < end and not self.stop():
            time.sleep(0.1)

    def _flush_all(self, w):
        for fh in (w.f, self.raw_f, self.honda_f):
            if fh:
                try:
                    fh.flush()
                except (OSError, ValueError):
                    pass

    def _relink(self, w, ex):
        """Zerwane polaczenie z adapterem: laczy do skutku albo do Stop. False = koniec trasy."""
        self._flush_all(w); self.state = "link"
        self.out(f"! [{(time.perf_counter() - self.t_start) / 60:5.1f} min] UTRACONO POŁĄCZENIE Z ADAPTEREM ({ex}). "
                 "Łączę ponownie - dane do tej chwili są zapisane.")
        be = None
        while not self.stop():
            if self._auto_end_due():                       # Dojazd: po zgaszeniu silnika nie laczymy sie bez konca
                return False
            be = self.reconnect() if self.reconnect else None
            if be is not None:
                break
            if self._auto_end_due():
                return False
            self.out("  Kolejna próba za 15 s. Sprawdź adapter i Bluetooth. Stop = koniec trasy.")
            self._wait(15.0)
        if be is None:
            return False
        self.be = be; self.reconnects += 1; self.state = "ok"
        self.out("  Połączenie przywrócone - nagrywanie trwa dalej w tym samym pliku.")
        return True

    def _loop_for_fuel(self, now):
        """Status petli do szacunku spalania albo None, gdy nieaktualny (wtedy odciecie wg MAP)."""
        closed = self._throttle_closed()
        if self.loop == 4 and self.loop_closed and not closed:
            return None
        if P is None or self.loop is None:
            return self.loop
        return P.fs_for_cut(self.loop, now - self.last_t.get(0x03, 0.0), closed, self.vals.get(0x0C), self.vals.get(0x0B))

    def _throttle_closed(self):
        tps = self.vals.get(0x11)
        lim = P.tps_closed_raw() if P is not None else 13.0
        return tps is not None and (self.tps_min is not None and tps <= self.tps_min + 1.5 or tps <= lim)

    def _raw_start(self, req, d):
        """surowy zapis odczytu startowego; 0101 ze startu = punkt odniesienia dla zmian MIL / liczby kodow."""
        self._raw(req, d)
        if req == "0101" and d and self.mil0 is None:
            self.mil0 = (bool(d[0] & 0x80), d[0] & 0x7F)

    # ------------------------------------------------------------ start
    def _startup(self, w, base):
        sup = self._supported(); self.sup = {p for p in sup if p % 0x20}
        for p in sorted(sup):
            if p in self.sched or p % 0x20 == 0:
                continue
            iv = EXTRA_IV_STATIC.get(p, EXTRA_IV)
            self.sched[p] = (K.pid_name(p) + " *", (iv, iv, iv))
        if self.b1s2 and 0x15 in self.sched:
            self.sched[0x15] = (self.sched[0x15][0], B1S2_FAST)
        self.pids = [p for p in self.sched if p in sup or p == 0x01]
        miss = [p for p in SCHED if p not in self.pids]
        self.out("  Odczytywane PID-y: " + " ".join(f"{p:02X}" for p in self.pids) + (f"  (ECU nie ma: {' '.join(f'{p:02X}' for p in miss)})" if miss else ""))
        self.out("  Sonda B1S2: " + ("co 5 s" if self.b1s2 else f"co {self.iv(0x15, 0.0):.1f} s" if self.profile else "co 20–30 s") + ("" if 0x15 in self.pids else " (ECU nie ma 0115)"))
        if self.be.kind == "KKL" and self.honda_every and not self.honda_f:
            self.honda_f = open(base + "_honda.csv", "w", encoding="utf-8")
            self.honda_f.write("t_s;etykieta;" + ";".join(f"{a:02X}" for a in range(0x60)) + "\n")
            self.out(f"  KKL: migawka pamięci Hondy 00..5F co {self.honda_every:.0f} s (każda to ok. 3-4 s przerwy w OBD2)")
        # pierwszy zapis = wszystko, co ECU udostepnia (kazdy PID raz + MIL + napiecie)
        try:
            t = time.perf_counter()
            # WSZYSTKIE PID-y zgloszone przez ECU w 0100/0120..., nie lista harmonogramu
            v0, _s, n0 = full_obd_read(self.be, w, self.out, pids=sorted(p for p in self.sup | {0x01} if p % 0x20),
                                       raw=self._raw_start, stop=self.stop)
            now = time.perf_counter()
            for p, v in v0.items():
                if p not in (0x01, 0x03):
                    self.vals[p] = v
                self.last_t[p] = now
            if 0x03 in v0:
                self.loop = int(v0[0x03]); self.loop_closed = self._throttle_closed()
            if 0x05 in v0 and self._phase_update(v0[0x05]):
                w.write(T_PHASE[0], self.phase, "")
            self.out(f"  Odczyt startowy: {n0} PID-ów w {now - t:.1f} s")
        except (K.Aborted, OSError):                       # OSError = zerwane polaczenie -> ponowne laczenie w run()
            raise
        except Exception as ex:                            # bez odczytu startowego trasa i tak rusza
            self.out(f"  (odczyt startowy pominięty: {type(ex).__name__}: {ex})")
        off = (self.vals.get(0x0C) or 0) < 300
        if off and (0x0B in self.sup or 0x11 in self.sup):          # 5.11: znacznik okna kalibracji (raport: przerwa 'start')
            w.write(T_CAL[0], 1, "")
        try:
            if 0x0B in self.sup and off:                   # silnik zgaszony: odczyt referencyjny MAP
                self._map_reference(w)
            if 0x11 in self.sup and off:                   # silnik zgaszony: kalibracja przepustnicy
                self._tps_calibrate(w)
        finally:
            if off and (0x0B in self.sup or 0x11 in self.sup):
                w.write(T_CAL[0], 0, "")
        if not off:
            self._session_ref_write(w)
        if self.be.kind == "KKL" and self.honda_every:
            self.last_honda = -1e9                         # pierwsza migawka Hondy od razu
        self._ecu_state("start")

    def _session_ref_write(self, w):
        """5.12: silnik pracuje juz na starcie trasy - odniesienie (MAP, napiecie) z testu przed jazda do CSV."""
        sr = self.session_ref
        m, u = sr.get("map"), sr.get("volt")
        if not (m or u):
            return
        if m:
            w.write(CS.MAP_REF_TEST, round(float(m), 1), "kPa"); self.map_ref = float(m)
        if u:
            w.write(CS.VOLT_PRE_TEST, round(float(u), 2), "V")
        self.out(f"  Silnik już pracuje – odniesienie z testu przed jazdą ({sr.get('age_s', 0) / 60:.0f} min temu): "
                 + ", ".join(x for x in (f"MAP {m:.0f} kPa" if m else "", f"napięcie {u:.1f} V" if u else "") if x))

    def _map_reference(self, w):
        def wr(v):
            w.write(CS.N[0x0B], v, "kPa")                     # prawdziwe odczyty MAP - do CSV jak zwykle
        self.notice = "Odczyt referencyjny MAP (silnik zgaszony) – chwilę…"
        try:
            r = E.map_reference(self.be, self.out, self.stop, wr)
        finally:
            self.notice = ""
        if r:
            self.map_ref = r
            if P:
                P.CFG["map_ref"] = r
            if self.map_cal:
                self.map_cal(r)

    def _tps_calibrate(self, w):
        def note(s):
            self.notice = s
        def wr(v):
            w.write(CS.N[0x11], round(v, 2), "%")             # prawdziwe odczyty TPS - do CSV jak zwykle
        try:
            r = E.tps_calibrate(self.be, self.out, self.stop, note, wr)
        finally:
            self.notice = ""
        if r:
            self.tps_min = r[0]
            if self.tps_cal:
                self.tps_cal(r)

    # ------------------------------------------------------------ petla
    def run(self):
        self.out(f"=== TRASA · {datetime.datetime.now():%H:%M:%S} · {self.be.kind} ===")
        w = CS.CsvWriter(self.csv_dir); self.path = w.path
        base = os.path.splitext(w.path)[0]
        try:
            self.raw_f = open(base + "_surowe.csv", "w", encoding="utf-8")
            self.raw_f.write("czas;t_s;zrodlo;zapytanie;odpowiedz_hex;ms\n")
        except OSError:
            self.raw_f = None
        self.state = "start"; self._publish()
        fails_row = 0; last_aux = 0.0; t_flush = time.perf_counter(); bugs_row = 0; ecu_lost = False; t_lost_msg = 0.0
        try:
            while not self.stop():                         # start tez przetrwa zerwanie Bluetooth
                try:
                    self._startup(w, base); break
                except K.Aborted:
                    raise
                except OSError as ex:
                    if not self._relink(w, ex):
                        break
            self.out("Nagrywanie trwa. Poniżej tylko zmiany.")
            self.state = "ok"; self.last_ok = time.perf_counter() if self.last_ok is None else self.last_ok
            while not self.stop():
                try:
                    now = time.perf_counter()
                    if self.auto_end_s:
                        self._engine_track(now)
                        if self._auto_end_due(now):
                            break
                    self._read_volt(w, now)
                    self._dtc_periodic(w)
                    self._honda_snap(w)
                    now = time.perf_counter()
                    pid, score = self.pick(now)
                    if pid is None:
                        self.out("! brak PID-ow do odczytu"); break
                    if score < (0.6 if self.profile else 1.0):   # 5.14: profil nie marnuje wolnego czasu adaptera; pauza, gdy wszystko swieze
                        time.sleep(0.02); continue
                    t = time.perf_counter(); d = self.be.get_pid(pid); dt = time.perf_counter() - t
                    self.req_times.append(time.perf_counter())
                    self._raw(f"01{pid:02X}", d, dt * 1000)
                    ts = time.time()
                    if d is None:
                        fails_row += 1; self.last_t[pid] = time.perf_counter()
                        others_ok = self.last_ok is not None and time.perf_counter() - self.last_ok < 3.0
                        if others_ok:                         # liczymy tylko, gdy inne PID-y dzialaja
                            self.fail[pid] += 1
                        if self.fail[pid] >= 5 and len(self.nreq) > 3 and pid not in FAST and pid not in self.dropped:
                            self.dropped.add(pid); self.dropped_t[pid] = time.perf_counter()
                            self.out(f"  PID {pid:02X} ({self.sched[pid][0]}): ECU nie odpowiada na ten PID - pomijam, ponowna próba za 2 min")
                        if fails_row >= 3:
                            tl = time.perf_counter()
                            if not ecu_lost:
                                ecu_lost = True; self.state = "ecu"; t_lost_msg = tl
                                self.out(f"! [{(tl - self.t_start) / 60:5.1f} min] ECU NIE ODPOWIADA (zgaszony silnik / zapłon OFF?). "
                                         "Ponawiam co kilka sekund - zapis trwa, nic nie klikaj.")
                            elif tl - t_lost_msg > 60:
                                t_lost_msg = tl; self.out(f"  ...nadal brak odpowiedzi ECU ({(tl - self.last_ok) / 60:.1f} min)")
                            self.be.set_out(lambda s: None)          # bez powtarzanych komunikatow adaptera
                            try:
                                ok = self.be.reinit()
                            finally:
                                self.be.set_out(self.out)
                            fails_row = 0
                            if not ok:
                                self._wait(3.0)
                        continue
                    if ecu_lost:
                        ecu_lost = False
                        self.out(f"  [{(time.perf_counter() - self.t_start) / 60:5.1f} min] ECU znowu odpowiada - nagrywanie wznowione "
                                 f"(przerwa {time.perf_counter() - self.last_ok:.0f} s)")
                    fails_row = 0; self.fail[pid] = 0; self.nreq[pid] += 1; bugs_row = 0
                    self.last_ok = time.perf_counter(); self.state = "ok"
                    tt = time.perf_counter(); self.last_t[pid] = tt; self.hist[pid].append(tt)
                    self.raw[pid] = bytes(d)
                    if pid == 0x03:
                        v = float(d[0]); self.loop = d[0]; w.write(*FUELSYS[:1], v, FUELSYS[1], ts)
                        self.loop_closed = self._throttle_closed()
                    elif pid == 0x01:
                        mil, n = self._dtc_check(d); v = float(n)
                        w.write(T_DTC[0], n, "", ts); w.write(T_MIL[0], int(mil), "", ts)
                    elif pid not in CS.CS_NAMES and K.pid_value(pid, d) is None:
                        v = float(d[0]) if d else 0.0       # np. 0113 / 011C - zapis pierwszego bajtu
                        w.write(f"PID 01{pid:02X} {K.pid_name(pid)} (A)", v, "", ts)
                    else:
                        v = K.pid_value(pid, d)
                        if v is None:
                            continue
                        self._transient(pid, v)
                        if pid == 0x11 and (self.vals.get(0x0C) or 0) > 400:
                            self.tps_min = v if self.tps_min is None else min(self.tps_min, v)
                        if pid == 0x0D:
                            self.spd_hist.append((tt, v))
                            if self.spd_prev is not None:
                                st, sv = self.spd_prev
                                if tt - st <= 5.0:          # dluga przerwa (ponowne laczenie) - nie calkuj
                                    self.dist += (sv + v) / 2 * (tt - st) / 3600
                            self.spd_prev = (tt, v)
                        self.vals[pid] = v
                        self._write(w, pid, d, v, ts)
                        if pid == 0x05 and self._phase_update(v):
                            w.write(T_PHASE[0], self.phase, "", ts)
                    self.vals[pid] = v
                    if pid in (0x0C, 0x0D, 0x11, 0x03):
                        self._mode_update(w, tt, ts)
                    if tt - last_aux >= 5.0:              # co 5 s: dystans, faza, odcinek
                        last_aux = tt
                        w.write(T_DIST[0], round(self.dist, 3), T_DIST[1], ts)
                        if self.phase is not None:
                            w.write(T_PHASE[0], self.phase, "", ts)
                        if 0x0D in self.vals:
                            w.write(T_BAND[0], band_of(self.vals[0x0D]), "", ts)
                        if self.mode is not None:
                            w.write(T_MODE[0], self.mode, "", ts)
                    self.flush_marks(w)
                    if tt - t_flush > 5:
                        self._flush_all(w); t_flush = tt
                    self.rows = w.rows
                    self._publish()
                except K.Aborted:
                    raise
                except OSError as ex:
                    if not self._relink(w, ex):
                        break
                    fails_row = 0
                except Exception as ex:                    # blad programu w jednym odczycie nie konczy trasy
                    bugs_row += 1; self.err_n += 1
                    if self.err_n <= 5 or self.err_n % 100 == 0:
                        self.out(f"! Błąd programu przy odczycie nr {self.err_n} (pomijam, nagrywanie trwa): {type(ex).__name__}: {ex}"
                                 + ("  [kolejne pokażę co 100]" if self.err_n == 5 else ""))
                    if bugs_row >= 200:
                        self.out("! Za dużo błędów programu z rzędu - kończę trasę (dane zapisane)."); break
                    time.sleep(0.05)
        finally:
            self.state = "koniec"
            self.flush_marks(w)
            self._final_read(w)
            w.write(T_DIST[0], round(self.dist, 3), T_DIST[1])
            w.close()
            for fh in (self.raw_f, self.honda_f):
                if fh:
                    try:
                        fh.close()
                    except OSError:
                        pass
            if self.honda_f:
                self.out(f"  migawki Hondy: {self.honda_n}")
            km = self.dist                                # 5.12: dystans jak w raporcie i historii (trip_distance z CSV)
            try:
                km = trip_distance(_alias_trip(CS.read_log(w.path)))
            except Exception:
                pass
            why = ("Dojazd: auto" if self.auto_ended else "Stop" if self.stop() else "koniec pętli odczytu")
            self.out(f"=== TRASA KONIEC ({why}) · {(time.perf_counter() - self.t_start) / 60:.1f} min · {km:.1f} km · "
                     f"{w.rows} wpisów · ponownych połączeń: {self.reconnects} ===")
        return w.path

    # ------------------------------------------------------------ dla GUI
    def _publish(self):
        now = time.perf_counter()
        rq = self.req_times
        rate = (len(rq) - 1) / (rq[-1] - rq[0]) if len(rq) > 2 and rq[-1] > rq[0] else 0.0
        pids = {}
        for p in self.pids:
            h = list(self.hist[p]); act = (h[-1] - h[0]) / (len(h) - 1) if len(h) > 2 else None
            pids[p] = (self.sched[p][0], self.vals.get(p), self.prof_iv.get(p) or self.iv(p, now), act, self.nreq[p], p in self.dropped)
        v = self.vals
        tft = v[0x06] + v[0x07] if 0x06 in v and 0x07 in v else None
        self._snap = {"phase": self.phase, "el": now - self.t_start, "dist": self.dist, "rate": rate, "rows": self.rows,
                      "loop": self.loop, "volt": self.volt, "tft": tft, "vals": dict(v), "pids": pids,
                      "boost": now < self.boost_until, "honda_n": self.honda_n, "mode": self.mode, "state": self.state,
                      "ok_age": None if self.last_ok is None else now - self.last_ok, "reconnects": self.reconnects,
                      "err_n": self.err_n, "alt": self.alt,
                      # petla do szacunku spalania - kod 4 z zamknietej przepustnicy nie dotyczy otwartego gazu
                      "loop_p": self._loop_for_fuel(now)}

    def snapshot(self):
        s = dict(self._snap)
        if s:                                              # stan i wiek danych aktualne takze w czasie przerwy
            s["state"] = self.state; s["el"] = time.perf_counter() - self.t_start; s["dist"] = self.dist
            s["ok_age"] = None if self.last_ok is None else time.perf_counter() - self.last_ok
        s["notice"] = self.notice
        return s


# ================================================================ analiza trasy (z CSV - takze z Car Scannera)
def _avg(x):
    x = [v for v in x if v is not None]
    return sum(x) / len(x) if x else None


def _f(v, p=1, u=""):
    return "-" if v is None else f"{v:.{p}f}{u}"


def trip_distance(log):
    """5.11: dystans [km] z odczytow predkosci - ta sama metoda w raporcie, historii i spalaniu (power_calc.distance_km)."""
    spd = log.get(CS.N[0x0D])
    if not spd or len(spd["t"]) < 2:
        return 0.0
    if P is not None:
        return P.distance_km(spd["t"], spd["v"])
    t, v = spd["t"], spd["v"]
    return sum((a + b) / 2 * (t2 - t1) / 3600.0 for t1, t2, a, b in zip(t, t[1:], v, v[1:]) if 0 < t2 - t1 <= 5.0)


def _alias_trip(log):
    """Serie z opisem kodow w nazwie ('Trasa: tryb jazdy (0 off,...)') - podstawia krotkie nazwy.
    Logi Hondy z Live (KKL): nazwy OBD2 dla zgodnych skal (CS._alias) + petla paliwa."""
    v = CS._alias(log)
    for nm in (T_MODE[0], T_BAND[0], T_PHASE[0], T_ALT[0]):
        if nm not in v:
            k = next((n for n in log if n.startswith(nm) or n.startswith(nm.replace(" silnika", "").replace(" predkosci", "") + " (")), None)
            if k:
                v[nm] = log[k]
    h = CS.HONDA_CSV["Petla"][0]
    if FUELSYS[0] not in v and h in v:
        v[FUELSYS[0]] = v[h]
    hb = CS.HONDA_CSV["Bateria"][0]                        # KKL: napiecie z ECU zamiast ATRV
    if CS.VOLT not in v and hb in v:
        v[CS.VOLT] = v[hb]
    return v


def analyze_trip(log, step=1.0):
    """Zwiezly raport trasy. log = CS.read_log(...). Zwraca linie tekstu ('## ' = naglowek sekcji)."""
    N = CS.N; log = _alias_trip(log)
    RPM, SPD, MAP, ECT, IAT, STFT, LTFT, TPS, ADV, O2A, O2B, LOAD = (N[0x0C], N[0x0D], N[0x0B], N[0x05], N[0x0F],
                                                                     N[0x06], N[0x07], N[0x11], N[0x0E], N[0x14],
                                                                     N[0x15], N[0x04])
    FS = FUELSYS[0]
    ages = {RPM: 5, SPD: 5, MAP: 5, TPS: 5, STFT: 6, O2A: 6, ADV: 8, LOAD: 8, ECT: 90, IAT: 60, LTFT: CS.LTFT_HOLD, O2B: 20,
            CS.VOLT: 30, FS: 40}
    holds = {n: CS.Hold(log[n], a) for n, a in ages.items() if n in log}
    if RPM not in log:
        return ["Brak serii 'Engine RPM' – to nie jest log z trasy."]
    L = []; row = lambda k, v: L.append(f"  {k:24s} {v}")
    t0, t1 = CS.span(log); rows = []; t = t0
    while t <= t1:
        rows.append((t - t0, {n: h.at(t) for n, h in holds.items()})); t += step
    g = lambda r, n: r[1].get(n)
    run = [r for r in rows if (g(r, RPM) or 0) > 400]
    dist = trip_distance(log)
    L.append("## Podsumowanie")
    row("Czas / silnik pracuje", f"{(t1 - t0) / 60:.1f} / {len(run) * step / 60:.1f} min")
    row("Dystans", f"{dist:.1f} km" + (f", średnio {dist / (len(run) * step / 3600):.0f} km/h" if run else ""))
    spd = [g(r, SPD) for r in rows if g(r, SPD) is not None]
    if spd:
        row("Maksimum", f"{max(spd):.0f} km/h, {max(g(r, RPM) or 0 for r in rows):.0f} rpm")
    if P is not None:
        try:
            r = P.trip_totals(log)
            if r:
                row("Paliwo (szacunek)", f"{r['fuel_l']:.2f} L" + (f" = {r['l100']:.1f} L/100 km" if r["l100"] else ""))
                row("Moc / moment (szacunek)", f"max {r['ps_max']:.0f} KM / {r['nm_max']:.0f} Nm")
            pa, src = P.map_ref_source(log)
            row("Ciśnienie odniesienia", f"{pa:.0f} kPa ({src})" if pa else f"brak odczytu w tej sesji – użyte {P.CFG['map_ref']:.0f} kPa z Ustawień")
        except Exception as ex:
            row("Paliwo", f"błąd obliczeń: {ex}")
    if T_MIL[0] in log:
        m = log[T_MIL[0]]["v"]; d = log[T_DTC[0]]["v"] if T_DTC[0] in log else [0]
        row("Kontrolka MIL / kody", ("ŚWIECI" if m[-1] else "zgaszona") + f" / {int(d[-1])}"
            + ("   ! ZAPALIŁA SIĘ W TRASIE" if max(m) > m[0] else "") + ("   ! DOSZEDŁ KOD" if max(d) > d[0] else ""))
    if T_PEND[0] in log and max(log[T_PEND[0]]["v"]) > 0:
        row("Kody oczekujące (07)", "! pojawiły się w trasie")
    parts = [f"{nm}: {k * step / 60:.0f} min" for i, (lo, hi, nm) in enumerate(BANDS)
             for k in (sum(1 for r in run if g(r, SPD) is not None and band_of(g(r, SPD)) == i),) if k]
    row("Prędkości", ", ".join(parts))
    # temperatura
    ect = [(r[0], g(r, ECT)) for r in rows if g(r, ECT) is not None]
    if ect:
        L.append(""); L.append("## Temperatury")
        deg = lambda x: f"{x:.0f} °C"                       # 5.14: 'koniec' tylko, gdy odczyt siega konca logu
        row("ECT", f"{'start' if log[ECT]['t'][0] - t0 <= CS.END_OK_S else 'pierwszy odczyt'} {deg(ect[0][1])}, max {deg(max(v for _, v in ect))}, {CS.end_text(log, ECT, deg, t0, t1)[1]}")
        up = []
        for thr in (50, 80):
            hit = next((tt for tt, v in ect if v >= thr), None)
            if ect[0][1] < thr:
                up.append(f"{thr} °C po " + (f"{hit / 60:.1f} min" if hit is not None else "– (nie osiągnięto)" if t1 - log[ECT]["t"][-1] <= CS.END_OK_S
                                               else "– (odczyt ECT skończył się wcześniej)"))
        if up:
            row("Dogrzewanie", ", ".join(up))
        hot = next((tt for tt, v in ect if v >= 80), None)
        if hot is not None:
            w = [v for tt, v in ect if tt >= hot]; row("Po rozgrzaniu", f"średnio {_avg(w):.0f} °C, {min(w):.0f}–{max(w):.0f} °C" + CS.part_note(log, ECT, t0, t1))
        if IAT in log:
            iat = [g(r, IAT) for r in rows if g(r, IAT) is not None]; row("Powietrze (IAT)", f"{min(iat):.0f}–{max(iat):.0f} °C" + CS.part_note(log, IAT, t0, t1))
    # mieszanka
    def warm_cl(r):
        e = g(r, ECT); f = g(r, FS)
        return e is not None and e >= 80 and (f is None or f == 2) and (g(r, RPM) or 0) > 400
    W = [r for r in rows if warm_cl(r)]
    L.append(""); L.append("## Mieszanka (ECT ≥ 80 °C, pętla zamknięta)")
    if LTFT in log:
        lt = log[LTFT]["v"]; pc = lambda x: f"{x:+.1f} %"
        row("LTFT", f"{'start' if log[LTFT]['t'][0] - t0 <= CS.END_OK_S else 'pierwszy odczyt'} {pc(lt[0])}, {CS.end_text(log, LTFT, pc, t0, t1)[1]}")
    if STFT in log and CS.part_note(log, STFT, t0, t1):
        row("STFT, średnia", f"{_avg(log[STFT]['v']):+.1f} %" + CS.part_note(log, STFT, t0, t1))
    if not W:
        row("Tabela", "brak: w logu nie ma jednocześnie ECT ≥ 80 °C i pętli zamkniętej" + (" – odczyt ECT" + CS.part_note(log, ECT, t0, t1).replace(" (z ", " tylko z ").rstrip(")") if ECT in log and CS.part_note(log, ECT, t0, t1) else ""))
    if FS in log:
        fs = [(r[0], g(r, FS), g(r, ECT)) for r in rows if g(r, FS) is not None]
        cl = next(((tt, e) for tt, v, e in fs if v == 2), None)    # 5.12: z calej trasy + ECT w tej chwili
        row("Pętla zamknięta", (f"pierwszy raz po {cl[0] / 60:.1f} min" + (f" (ECT {cl[1]:.0f} °C)" if cl[1] is not None else ""))
            if cl is not None else "nie wystąpiła")
    rowsb = []
    for i, (lo, hi, nm) in enumerate(BANDS):
        R = [r for r in W if g(r, SPD) is not None and band_of(g(r, SPD)) == i]
        if len(R) < 10:
            continue
        a = lambda n: _avg([g(r, n) for r in R])
        tft = _avg([g(r, STFT) + g(r, LTFT) for r in R if g(r, LTFT) is not None and g(r, STFT) is not None])
        rowsb.append(f"  {nm:14s} {len(R) * step / 60:5.1f} {_f(a(RPM), 0):>6s} {_f(a(MAP), 0):>5s} {_f(a(ADV)):>7s} {_f(a(STFT)):>7s} {_f(a(LTFT)):>7s} {_f(tft):>7s}")
    if rowsb:
        L.append(f"  {'prędkość':14s} {'min':>5s} {'RPM':>6s} {'MAP':>5s} {'zapł.°':>7s} {'STFT %':>7s} {'LTFT %':>7s} {'TFT %':>7s}"); L += rowsb
    # tryby
    if T_MODE[0] in log:
        hm = CS.Hold(log[T_MODE[0]], 6); mr = [hm.at(r[0] + t0) for r in rows]; tb = []      # rosnace t: Hold idzie do przodu (cofniecie tez dziala - bisect)
        for m, nm in enumerate(MODE_PL):
            R = [r for r, x in zip(rows, mr) if x is not None and int(x) == m]
            if len(R) < 3:
                continue
            a = lambda n: _avg([g(r, n) for r in R])
            tb.append(f"  {nm:26s} {len(R) * step / 60:5.1f} {_f(a(SPD), 0):>5s} {_f(a(RPM), 0):>5s} {_f(a(MAP), 0):>4s} {_f(a(ADV)):>7s} {_f(a(STFT)):>7s}")
        if tb:
            L.append(""); L.append("## Tryby jazdy")
            L.append(f"  {'tryb':26s} {'min':>5s} {'km/h':>5s} {'RPM':>5s} {'MAP':>4s} {'zapł.°':>7s} {'STFT %':>7s}"); L += tb
    I = [r for r in rows if (g(r, SPD) or 0) < 1 and 400 < (g(r, RPM) or 0) < 1300 and (g(r, ECT) or 0) >= 80]
    if len(I) >= 10:
        a = lambda n: _avg([g(r, n) for r in I]); rr = [g(r, RPM) for r in I]
        L.append(""); L.append("## Bieg jałowy, ciepły silnik")
        row("RPM", f"mediana {_med(rr):.0f} ({min(rr):.0f}–{max(rr):.0f}) w {len(I) * step:.0f} s")   # 5.12: jak historia
        row("MAP / zapłon", f"{_f(_med([g(r, MAP) for r in I]), 0)} kPa / {_f(a(ADV))}°"); row("STFT / LTFT", f"{_f(a(STFT))} / {_f(a(LTFT))} %")
    # sondy i ladowanie
    so = []
    for nm, lab in ((O2A, "Sonda B1S1"), (O2B, "Sonda B1S2")):
        if nm not in log:
            continue
        hf = CS.Hold(log[FS], 40) if FS in log else None; he = CS.Hold(log[ECT], 90) if ECT in log else None
        pts = [(tt, v) for tt, v in zip(log[nm]["t"], log[nm]["v"]) if (not he or (he.at(tt) or 0) >= 80) and (not hf or hf.at(tt) == 2)]
        if len(pts) > 5:
            vs = [v for _, v in pts]; dts = sorted(b[0] - a[0] for a, b in zip(pts, pts[1:]))
            so.append((lab, f"{min(vs):.2f}–{max(vs):.2f} V, średnio {_avg(vs):.2f} V, próbka co {dts[len(dts) // 2]:.1f} s" + CS.part_note(log, nm, t0, t1)))
    if CS.VOLT in log:
        vv = [g(r, CS.VOLT) for r in run if g(r, CS.VOLT) is not None]
        if vv:
            sp = alt_spans(log[CS.VOLT]["t"], log[CS.VOLT]["v"], log.get(RPM))
            hi = sum(b - a for a, b, st in sp if st == 2); lo = sum(b - a for a, b, st in sp if st == 1)
            so.append(("Napięcie, silnik pracuje", f"{min(vv):.1f}–{max(vv):.1f} V, średnio {_avg(vv):.2f} V" + CS.part_note(log, CS.VOLT, t0, t1)))
            if hi + lo > 0:
                so.append((f"HI ≥ {ALT_HI_ABOVE:g} V / LO ≤ {ALT_LO_BELOW:g} V", f"{hi / 60:.1f} / {lo / 60:.1f} min"))
    if so:
        L.append(""); L.append("## Sondy i ładowanie")
        for k, v in so:
            row(k, v)
    # jakosc danych
    rt = log[RPM]["t"]; gaps = [(a - t0, b - a) for a, b in zip(rt, rt[1:]) if b - a > 5]
    short = ((RPM, "RPM"), (SPD, "prędkość"), (MAP, "MAP"), (TPS, "TPS"), (STFT, "STFT"), (O2A, "O2"), (ECT, "ECT"), (LTFT, "LTFT"))
    L.append(""); L.append("## Dane")
    row("Odstęp próbek [s]", ", ".join(f"{lab} {CS.stats(log[n])['dt_med']:.1f}" for n, lab in short if n in log and len(log[n]["v"]) > 2))
    if gaps:
        cal = []                                           # 5.11: okna kalibracji startowej (MAP / TPS) - to nie zerwanie danych
        if T_CAL[0] in log:
            ct, cv = log[T_CAL[0]]["t"], log[T_CAL[0]]["v"]
            for i, (tt, v) in enumerate(zip(ct, cv)):
                if v >= 1:
                    end = next((ct[j] for j in range(i + 1, len(ct)) if cv[j] < 1), tt + 60)
                    cal.append((tt - t0 - 2, end - t0 + 2))
        is_cal = lambda a, d: any(a < e and a + d > b for b, e in cal)
        real = [(a, d) for a, d in gaps if not is_cal(a, d)]; st = [(a, d) for a, d in gaps if is_cal(a, d)]
        if st:
            row("Start (kalibracja)", ", ".join(f"{a / 60:.1f} min ({d:.0f} s)" for a, d in st) + " – odczyt MAP / przepustnicy, bez RPM")
        if real:
            row("Przerwy > 5 s", f"{len(real)}: " + ", ".join(f"{a / 60:.1f} min ({d:.0f} s)" for a, d in real[:6]))
    if CS.MARKER in log:
        hs = CS.Hold(log[SPD], 10) if SPD in log else None
        row("Znaczniki", ", ".join(f"M{v:.0f} {(tt - t0) / 60:.1f} min" + (f" ({x:.0f} km/h)" if x is not None else "")
                                    for tt, v in zip(log[CS.MARKER]["t"], log[CS.MARKER]["v"]) for x in (hs.at(tt) if hs else None,)))
    hon = [(CS.HONDA_CSV[k][0], n, tol) for k, n, tol in (("RPM", RPM, 150), ("Speed", SPD, 3), ("ECT", ECT, 3), ("IAT", IAT, 3),
                                                           ("MAP", MAP, 4), ("STFT", STFT, 3), ("LTFT", LTFT, 1.6))]
    hl = []
    for hn, on, tol in hon:
        if hn in log and on in log and log[hn] is not log[on]:
            ho = CS.Hold(log[on], 3); diffs = sorted(abs(v - x) for tt, v in zip(log[hn]["t"], log[hn]["v"]) for x in (ho.at(tt),) if x is not None)
            if diffs:
                med = diffs[len(diffs) // 2]; hl.append(f"{hn[7:].split(' (')[0]} {med:.1f}{'' if med <= tol else ' (!)'}")
    if hl:
        row("Honda − OBD (mediana)", ", ".join(hl))
    L.append(""); L.append("Obserwacje z danych, nie diagnoza.")
    return L


# ====================================================================== Dojazd: oczekiwanie na ECU
def wait_for_ecu(be, out, stop, every_s=4.0):
    """Czeka, az ECU odpowie na 0100 (zaplon ON). True = odpowiada, False = Stop. OSError przechodzi wyzej."""
    t0 = time.perf_counter(); last_msg = -1e9; n = 0
    quiet = getattr(be, "set_out", None)
    while not stop():
        if quiet:
            be.set_out(lambda s: None)
        try:
            d = be.get_pid(0x00)
        finally:
            if quiet:
                be.set_out(out)
        if d is not None:
            if n:
                out(f"  ECU odpowiada (po {time.perf_counter() - t0:.0f} s czekania)")
            return True
        n += 1
        if time.perf_counter() - last_msg > 60:
            last_msg = time.perf_counter(); out("  Czekam na ECU (zapłon OFF?) – próba co kilka sekund, Stop = przerwij")
        end = time.perf_counter() + every_s
        while time.perf_counter() < end and not stop():
            time.sleep(0.1)
    return False


# ====================================================================== historia dojazdow
HIST_FILE = "historia_tras.csv"
HIST_COLS = (("data", "data"), ("start", "start"), ("kierunek", "kierunek"), ("zrodlo", "źródło"),
             ("czas_min", "czas [min]"), ("silnik_min", "silnik pracuje [min]"), ("km", "dystans [km]"),
             ("kmh", "średnio [km/h]"), ("paliwo_l", "paliwo [L]"), ("l100", "L/100 km"),
             ("u_przed", "napięcie przed rozruchem [V]"), ("u_lad", "napięcie przy pracy [V]"),
             ("ect_start", "ECT start [°C]"), ("rozgrz_min", "do 80 °C [min]"), ("ltft", "LTFT [%]"),
             ("stft", "STFT [%]"), ("tft", "TFT [%]"), ("idle_rpm", "jałowy [rpm]"), ("idle_map", "jałowy MAP [kPa]"),
             ("mil", "MIL"), ("dtc", "kody"), ("plik", "plik"), ("uwagi", "uwagi"))
# metryka: (nazwa, prog odchylenia od mediany poprzednich, kierunek: 0 = obie strony, -1 = tylko spadek, 1 = tylko wzrost, miejsca)
HIST_CMP = (("l100", "Spalanie L/100 km", 1.0, 1, 1), ("ltft", "LTFT %", 3.0, 0, 1), ("tft", "TFT %", 3.0, 0, 1),
            ("stft", "STFT %", 3.0, 0, 1), ("u_przed", "Napięcie przed rozruchem V", 0.3, -1, 2),
            ("u_lad", "Napięcie przy pracy V", 0.3, 0, 2), ("idle_rpm", "Jałowy rpm", 80, 0, 0),
            ("idle_map", "Jałowy MAP kPa", 3.0, 0, 0), ("rozgrz_min", "Do 80 °C min", 2.0, 1, 1),
            ("ect_start", "ECT start °C", 15.0, 0, 0), ("czas_min", "Czas min", 10.0, 1, 0), ("km", "Dystans km", 3.0, 0, 1),
            ("kmh", "Średnio km/h", 8.0, 0, 0), ("dtc", "Kody", 0.5, 1, 0))
COMMUTE_SPLIT_H = 12                       # start przed ta godzina = "praca", pozniej = "dom" (Ustawienia dojazdu)


def _med(x):
    x = sorted(v for v in x if v is not None)
    if not x:
        return None
    n = len(x); return x[n // 2] if n % 2 else (x[n // 2 - 1] + x[n // 2]) / 2


def trip_summary(log, path, split_h=None):
    """Jeden wiersz historii z logu (aplikacja albo Car Scanner). Wartosci liczone z rzeczywistych odczytow;
    serie przedluzane tylko na siatce 1 s (jak raport trasy)."""
    import re
    split_h = COMMUTE_SPLIT_H if split_h is None else split_h
    N = CS.N; log = _alias_trip(log)
    RPM, SPD, MAP, ECT, STFT, LTFT = N[0x0C], N[0x0D], N[0x0B], N[0x05], N[0x06], N[0x07]
    FS = FUELSYS[0]
    if RPM not in log:
        return None
    ages = {RPM: 5, SPD: 5, MAP: 5, STFT: 6, ECT: 90, LTFT: CS.LTFT_HOLD, CS.VOLT: 30, FS: 40}
    H = {n: CS.Hold(log[n], a) for n, a in ages.items() if n in log}
    t0, t1 = CS.span(log); rows = []; t = t0
    while t <= t1:
        rows.append((t - t0, {n: h.at(t) for n, h in H.items()})); t += 1.0
    g = lambda r, n: r[1].get(n)
    run = [r for r in rows if (g(r, RPM) or 0) > 400]
    base = os.path.basename(path); m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d)-(\d\d)", base)
    if m:
        day, hh, mm = m.group(1), int(m.group(2)), int(m.group(3))
    else:
        st = datetime.datetime.fromtimestamp(os.path.getmtime(path)) if os.path.exists(path) else datetime.datetime.now()
        day, hh, mm = st.strftime("%Y-%m-%d"), st.hour, st.minute
    R = {"data": day, "start": f"{hh:02d}:{mm:02d}", "kierunek": "praca" if hh < split_h else "dom",
         "zrodlo": "aplikacja" if any(k.startswith("Trasa: ") for k in log) else "Car Scanner",
         "czas_min": (t1 - t0) / 60, "silnik_min": len(run) / 60, "plik": base}
    R["km"] = trip_distance(log)
    R["kmh"] = R["km"] / (len(run) / 3600) if run else None
    if P is not None:
        try:
            tt = P.trip_totals(log)
            if tt:
                R["paliwo_l"] = tt.get("fuel_l"); R["l100"] = tt.get("l100")
        except Exception as ex:                            # 5.11: blad w kolumnie, nie cichy brak
            R["uwagi"] = f"spalanie: {type(ex).__name__}: {ex}"
    if CS.VOLT in log:                                    # napiecie: przed pierwszym rozruchem i przy pracy (prawdziwe odczyty)
        vt, vv = log[CS.VOLT]["t"], log[CS.VOLT]["v"]
        first_run = next((t0 + r[0] for r in run), None)
        hr = CS.Hold(log[RPM], 5)                          # 5.11: nowy Hold na kazde przejscie (blad 1 z audytu 5.10)
        pre = [v for tt, v in zip(vt, vv) if (first_run is None or tt < first_run) and (hr.at(tt) or 0) < 300 and v > 8]
        R["u_przed"] = _med(pre[-5:]) if pre else None
        hr = CS.Hold(log[RPM], 5)
        R["u_lad"] = _med([v for tt, v in zip(vt, vv) if (hr.at(tt) or 0) > 400])
    if R.get("u_przed") is None and CS.VOLT_PRE_TEST in log:  # 5.12: silnik pracowal na starcie - napiecie z testu
        R["u_przed"] = _med(log[CS.VOLT_PRE_TEST]["v"])
    if ECT in log:
        R["ect_start"] = log[ECT]["v"][0]
        e0 = next((r for r in rows if g(r, ECT) is not None), None)
        if e0 is not None and g(e0, ECT) < 80:
            hot = next((r[0] for r in rows if (g(r, ECT) or 0) >= 80), None)
            first = next((r[0] for r in run), 0.0)
            R["rozgrz_min"] = (hot - first) / 60 if hot is not None else None
    W = [r for r in rows if (g(r, ECT) or 0) >= 80 and (g(r, FS) in (None, 2)) and (g(r, RPM) or 0) > 400]
    if LTFT in log:
        R["ltft"] = _med([g(r, LTFT) for r in W]) if W else _med(log[LTFT]["v"])
    if STFT in log and W:
        R["stft"] = _med([g(r, STFT) for r in W])
        if R.get("ltft") is not None and R["stft"] is not None:
            R["tft"] = _med([(g(r, STFT) or 0) + (g(r, LTFT) or 0) for r in W if g(r, STFT) is not None and g(r, LTFT) is not None])
    I = [r for r in rows if (g(r, SPD) or 0) < 1 and 400 < (g(r, RPM) or 0) < 1300 and (g(r, ECT) or 0) >= 80]
    if len(I) >= 10:
        R["idle_rpm"] = _med([g(r, RPM) for r in I]); R["idle_map"] = _med([g(r, MAP) for r in I])
    if T_MIL[0] in log:
        R["mil"] = int(max(log[T_MIL[0]]["v"]))
    if T_DTC[0] in log:
        R["dtc"] = int(max(log[T_DTC[0]]["v"]))
    return R


def _hist_fmt(k, v):
    if v is None or v == "":
        return ""
    if k in ("mil", "dtc"):
        return str(int(round(v)))
    if isinstance(v, float):
        p = 2 if k in ("u_przed", "u_lad", "paliwo_l") else (0 if k in ("idle_rpm", "ect_start") else 1)
        return f"{v:.{p}f}".replace(".", ",")              # przecinek dziesietny - Excel PL
    return str(v)


def history_load(folder):
    import csv
    p = os.path.join(folder, HIST_FILE); out = []
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8-sig", newline="") as f:
        r = csv.reader(f, delimiter=";"); head = next(r, None) or []
        keys = {lab: k for k, lab in HIST_COLS}
        cols = [keys.get(h, h) for h in head]
        for row in r:
            d = {}
            for k, v in zip(cols, row):
                if k in ("data", "start", "kierunek", "zrodlo", "plik", "uwagi"):
                    d[k] = v
                else:
                    try:
                        d[k] = float(v.replace(",", ".")) if v != "" else None
                    except ValueError:
                        d[k] = None
            out.append(d)
    return out


def history_add(folder, row):
    """Dopisuje / podmienia (ten sam plik) wiersz w historia_tras.csv. Zwraca (sciezka, wszystkie wiersze)."""
    rows = [r for r in history_load(folder) if r.get("plik") != row.get("plik")] + [row]
    rows.sort(key=lambda r: (r.get("data", ""), r.get("start", "")))
    p = os.path.join(folder, HIST_FILE); tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        f.write(";".join(lab for _, lab in HIST_COLS) + "\r\n")
        for r in rows:
            f.write(";".join(_hist_fmt(k, r.get(k)) for k, _ in HIST_COLS) + "\r\n")
    os.replace(tmp, p)                                    # zapis atomowy - przerwany zapis nie psuje historii
    return p, rows


def history_compare(rows, row, n=5):
    """Porownanie z ostatnimi n przejazdami w tym samym kierunku (przed tym przejazdem). Zwraca linie tekstu."""
    key = (row.get("data", ""), row.get("start", ""))
    prev = [r for r in rows if r.get("kierunek") == row.get("kierunek") and r.get("plik") != row.get("plik")
            and (r.get("data", ""), r.get("start", "")) < key][-n:]
    L = [f"## Porównanie: {row.get('kierunek')} {row.get('data')} {row.get('start')} vs {len(prev)} poprzednich"]
    if not prev:
        L.append("  brak wcześniejszych przejazdów w tym kierunku – to pierwszy wpis historii")
        return L
    L.append(f"  {'metryka':28s} {'ten':>8s} {'mediana':>8s} {'zakres poprz.':>15s}  uwaga")
    flags = 0
    for k, name, thr, sign, pr in HIST_CMP:
        v = row.get(k); pv = [r.get(k) for r in prev if r.get(k) is not None]
        if v is None or not pv:
            continue
        md = _med(pv); d = v - md
        bad = (abs(d) > thr) if sign == 0 else (d > thr if sign > 0 else d < -thr)
        if k == "u_przed" and v < 12.2:
            bad = True
        note = ""
        if bad:
            flags += 1; note = "! " + ("wyżej" if d > 0 else "niżej") + f" o {abs(d):.{pr}f}"
            if k == "u_przed" and v < 12.2:
                note += " (akumulator < 12,2 V)"
        L.append(f"  {name:28s} {v:8.{pr}f} {md:8.{pr}f} {min(pv):7.{pr}f}–{max(pv):<7.{pr}f}  {note}")
    if row.get("mil"):
        L.append("  ! kontrolka MIL świeciła"); flags += 1
    L.append(f"  Odchyleń: {flags}" + ("" if flags else " – przejazd typowy") + ". Obserwacje z danych, nie diagnoza.")
    return L


# ====================================================================== 5.11: test do auta - Trasa protokolem Hondy (KKL)
HONDA_TRIP_FAST = [(0x00, 0x10), (0x10, 0x10), (0x20, 0x10)]     # RPM, predkosc, ECT, IAT, MAP, TPS, O2, napiecie, ELD, STFT, LTFT, wtrysk, zaplon
HONDA_TRIP_SLOW = [(0x90, 0x10), (0xA0, 0x01)]                     # petla (9A), obciazenie (9C), B1S2 (A0) - 1 blok co 4 cykle


def honda_trip_test(link, out, stop, minutes=10.0, csv_dir=None, fast=None, slow=None):
    """Czy sesja Hondy (KKL) wytrzyma cala trase i ile daje odczytow/s. HIPOTEZA z audytu 5.10: 15-20 odczytow/s zamiast ok. 8
    przez OBD2 i bez 3-4 s przerw na migawki. Tylko odczyt (20 05 adres ile). CSV w nazwach 'Honda: ...' (zakladka Logi, raport
    trasy rozpoznaje te nazwy). Tylko prawdziwe odczyty: kazda wartosc zapisywana tylko z bloku odczytanego w tej chwili.
    Zwraca slownik wynikow."""
    fast = list(fast or HONDA_TRIP_FAST); slow = list(slow or HONDA_TRIP_SLOW)
    out(f"=== TEST: Trasa protokołem Hondy (KKL) · {minutes:g} min · tylko odczyt ===")
    out("  Jedź normalnie albo stój na jałowym. Co minutę linia z wynikiem; Stop kończy wcześniej.")
    w = CS.CsvWriter(csv_dir) if csv_dir else None
    R = {"ok": 0, "fail": 0, "enter": 0, "enter_fail": 0, "gaps": [], "rate_min": [], "path": w.path if w else ""}
    t0 = time.perf_counter(); t_end = t0 + 60.0 * minutes; cyc = 0; last_rpm = None; m_t = t0; m_ok = 0; m_fail = 0
    names = {k: v for k, v in CS.HONDA_CSV.items()}
    try:
        while not stop() and time.perf_counter() < t_end:
            if not link.honda_alive():
                ok, _ = link.honda_enter()
                R["enter"] += 1
                if not ok:
                    R["enter_fail"] += 1
                    out(f"  ! wejście w tryb Hondy nieudane ({R['enter_fail']})")
                    if R["enter_fail"] >= 5 and R["ok"] == 0:
                        out("  ! 5 nieudanych wejść bez żadnego odczytu – przerwano (zapłon ON? kabel?)"); break
                    time.sleep(1.0); continue
                if R["enter"] > 1:
                    out(f"  [{(time.perf_counter() - t0) / 60:4.1f} min] ponowne wejście w tryb Hondy nr {R['enter'] - 1}")
            blocks = fast + ([slow[(cyc // 4) % len(slow)]] if slow and cyc % 4 == 0 else [])
            for a, n in blocks:
                if stop():
                    break
                d, _ = link.honda_read(a, n); now = time.perf_counter(); ts = time.time()
                if d is None:
                    R["fail"] += 1; m_fail += 1; continue
                R["ok"] += 1; m_ok += 1
                mem = {a + i: b for i, b in enumerate(d)}
                vals = K.honda_values(mem); vals.update(K.honda_calc(vals))
                if "RPM" in vals:
                    if last_rpm is not None:
                        R["gaps"].append(now - last_rpm)
                    last_rpm = now
                if w:
                    for k, v in vals.items():
                        nm, unit = names.get(k, (CS.HONDA_PREFIX + k, ""))
                        w.write(nm, float(v), unit, ts)
            cyc += 1
            if time.perf_counter() - m_t >= 60.0:
                el = time.perf_counter() - m_t; R["rate_min"].append(m_ok / el)
                out(f"  [{(time.perf_counter() - t0) / 60:4.1f} min] {m_ok / el:5.1f} odczytów/s, błędy {m_fail}, wejść razem {R['enter']}")
                m_t = time.perf_counter(); m_ok = m_fail = 0
    finally:
        if w:
            w.close()
        try:
            link.close()
        except Exception as ex:
            out(f"  (zamykanie sesji Hondy: {ex})")
    el = max(time.perf_counter() - t0, 1e-6); g = sorted(R["gaps"])
    R["rate"] = R["ok"] / el; R["dur_s"] = el
    out(f"  WYNIK (POMIAR): {el / 60:.1f} min, {R['ok']} odczytów bloków = {R['rate']:.1f}/s, {K.err_txt(R['fail'], R['ok'] + R['fail'])}")
    out(f"  wejścia w tryb Hondy: {R['enter']} (nieudane {R['enter_fail']})")
    if g:
        big = [x for x in g if x > 1.0]
        out(f"  RPM co: mediana {g[len(g) // 2]:.2f} s, najdłuższa przerwa {g[-1]:.1f} s, przerw > 1 s: {len(big)}")
    if R["rate_min"]:
        out(f"  odczytów/s w kolejnych minutach: " + ", ".join(f"{x:.1f}" for x in R["rate_min"]))
    out("  WNIOSEK: " + ("sesja stabilna w tym teście – można rozważyć Trasę na KKL w protokole Hondy"
                         if R["enter"] <= 1 and R["ok"] and R["fail"] * 100 <= max(R["ok"], 1) else
                         "sesja niestabilna albo za mało danych – Trasa na KKL zostaje w OBD2 (z migawkami Hondy)"))
    if w:
        out(f"  CSV: {w.path} (Logi → otwórz: wykresy i raport trasy)")
    return R
