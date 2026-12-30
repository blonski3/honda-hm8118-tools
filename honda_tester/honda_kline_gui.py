#!/usr/bin/env python3
"""
honda_kline_gui.py - Honda Civic EJ6 1996 (D16Y7): tester K-line / ELM327.
Karty: Trasa (logger jazdy), Live (profile odczytu, kafelki, wykresy, alarmy), Logi (CSV Car Scanner / Live / Trasa), Testy (diagnostyka,
osiagi na drodze, protokol Hondy), Czujniki (lista jak w Car Scannerze), Ustawienia, Terminal (presety i komendy).
Adaptery: kabel KKL 409.1 (CH340/FTDI, K-line + emulator ELM) albo ELM327 (Bluetooth COM / RFCOMM / USB).
Pliki w tym samym folderze: kline_core, elm_core, trip_core, cs_csv, power_calc, charts, bt_scan. Python 3.8+ (tkinter), pyserial;
wykresy PNG: matplotlib + numpy.
"""
import csv, datetime, json, os, queue, sys, threading, time, traceback, zipfile
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
import kline_core as K
import elm_core as E
import cs_csv as CS
import trip_core as T
import power_calc as P
import bt_scan as B

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "kkl_gui_config.json")
LOG_DIR = os.path.join(BASE, "logs")
APP_VER = "5.15"
CS.APP_TAG = APP_VER            # 5.13: nazwy CSV z wersja, np. "2026-12-30 07-15-00 v5.15.csv"

_AF = "AFBFB3B2C1DBB3"          # dane ramki wejscia w tryb Hondy (naglowek 68 6A F5, sume dokleja ELM)
_ELM_FRESH = ["ATPC", "WAIT 6000", "ATSP3", "ATH1", "ATS1", "ATAL", "ATAT0", "ATSTFF"]
# nazwa: (opis, komendy)
PRESETS = {
    "[ELM] Adapter i sesja OBD": ("Wersja klona, napięcie, inicjalizacja ISO 9141-2, klucze.",
                                  ["ATZ", "ATE0", "ATH1", "ATS1", "ATI", "AT@1", "ATRV", "ATSP3", "0100", "ATDPN", "ATKW"]),
    "Stan ECU: MIL, monitory, kody": ("Kontrolka, gotowość monitorów, pętla paliwa, kody zapisane i oczekujące.", ["0101", "0103", "03", "07"]),
    "Korekty paliwa (przed / po wymianie filtra)": ("Ciepły silnik na jałowym: ECT, pętla, RPM, MAP, STFT, LTFT, sonda. Porównaj oba logi.",
                                                   ["0105", "0103", "010C", "010B", "0106", "0107", "0114", "0106", "0107", "0114"]),
    "[ELM] Które komendy zna klon": ("Odpowiedź ? = komenda nieznana. Lista komend potrzebnych do Hondy.",
                                     ["ATI", "ATPPS", "ATAL", "ATTAF1", "ATIIA33", "ATKW1", "ATSW92", "ATSR6B", "ATAR", "ATR1", "ATRD", "ATCTM1", "ATQQ"]),
    "[ELM] Honda: wejście AF przez ATSH": ("Sukces = 48 6B 10 EF albo cisza na końcowe 0100.",
                                           _ELM_FRESH + ["ATSH686AF5", _AF, "ATSH686AF1", "0100"]),
    "[ELM] Honda: wejście AF przez ATTA": ("To samo z adresem testera ustawionym komendą ATTA.",
                                           _ELM_FRESH + ["ATTAF5", _AF, "ATTAF1", "0100"]),
    "[ELM] Honda: ATSI osobno, potem AF": ("Inicjalizacja osobną komendą, ramka AF zaraz po niej.",
                                           _ELM_FRESH + ["ATSH686AF5", "ATSI", _AF, "ATSH686AF1", "0100"]),
    "[ELM] Honda: odczyty po wejściu": ("Tylko po udanym wejściu (sesja żyje ok. 5 s).",
                                        ["ATH1", "ATAL", "ATSTFF", "ATSH200550", "0B", "ATSH200500", "10CB", "ATSH200510", "08C3", "ATSH686AF1"]),
    "[KKL] Honda: dane 00–2F": ("RPM, temperatury, MAP, TPS, sonda, korekty, wtrysk, zapłon.", ["!E", "!R 00 10", "!R 10 10", "!R 20 10"]),
    "[KKL] Honda: flagi 08–0F, 5 odczytów": ("W trakcie wciskaj hamulec, włączaj A/C i światła – porównaj bity.",
                                             ["!E"] + ["!R 08 08", "WAIT 3000"] * 4 + ["!R 08 08"]),
    "[KKL] Honda: ELD i alternator 17–1C": ("17 napięcie, 18 ALTF, 19 ELD. Między odczytami włącz światła.",
                                            ["!E", "!R 17 06", "WAIT 4000", "!R 17 06", "WAIT 4000", "!R 17 06"]),
    "[KKL] Honda: identyfikator ECU": ("78–7F identyfikator, 3C kanał czujnika stukowego, 08–0C flagi.", ["!E", "!R 78 08", "!R 3C 01", "!R 08 05"]),
    "[KKL] Honda: kody błędów 40–6F": ("Pamięć kodów i zamrożona ramka; zera = brak kodów.", ["!E", "!R 40 10", "!R 50 10", "!R 60 10"]),
}
DEFAULT_PRESETS = {k: v[1] for k, v in PRESETS.items()}
# presety z zakonczonych badan - usuwane z zapisanej konfiguracji (wlasne presety uzytkownika zostaja)
REMOVED_PRESETS = (
    "[KKL] Etap C+: Honda, poprawna suma", "Test KWP (4 i 5) i powrot na ISO", "[ELM] Dlaczego ATSP4 dawal BUS INIT ERROR",
    "[ELM] Honda v2: ramka F5 + odczyt", "[ELM] Honda v3: ATSW00 + F5 + odczyt (v4.5)", "[ELM] Lista pierwotna (z Car Scanner)",
    "[ELM] Etap A: adapter", "Etap B: standardowe OBD2", "[ELM] Car Scanner: najszybsze ustawienia (ATST16)",
    "[ELM] Timing jak Car Scanner (ATST16)", "[ELM] Honda v4: ramka AF jako pierwsza (v4.6)",
    "[ELM] Honda v5: ATSTFF + ATBD (jak terminal Car Scannera, v4.8)", "[KKL] Honda: wejscie + odczyt 00..2F (v4.6)",
    "[ELM] Twoje stare testy - poprawione (ISO + mode 21)", "[ELM] Mode 21 z naglowkiem 6C10F1 (v4.5)")
DEFAULT_CFG = {"kind": "KKL", "port": "", "mac": "", "sim": False, "p4_ms": 2, "gap_ms": 60, "init_method": "break",
               "b1s2": False, "fast": "0C,0B,0D,11,06", "slow": "07,05,0F,0E", "slow_every": 1, "cfg_ver": 60, "csv": True,
               "preset_delay_ms": 200, "elm_baud": 38400, "elm_proto": "3", "elm_rc": True,
               "elm_extra": "ATAT0;ATST16", "honda_baud": 10400, "honda_cmd": "20", "honda_len": "10",
               "honda_addr": "00,10,20", "honda_scan": False, "honda_wake": "", "honda_iso": True, "o2_seconds": 30,
               "honda_pause_ms": 20, "honda_blocks": K.HONDA_DEFAULT_BLOCKS, "honda_raw": "0B,0F,18",
               "mem_snaps": 5, "trip_honda_s": 30, "inj_ccmin": 190.0, "fuel_corr": 1.0, "ve_scale": 1.0, "macs": [],
               # warianty do potwierdzenia w aucie (Ustawienia)
               "ecu_profile": "auto", "ecu_detected": "", "engine": "D16Y7", "honda_ign_off": 46.0, "honda_ign_div": 4.0,
               "honda_iacv": "28", "honda_fast": False, "honda_slow_blocks": K.HONDA_SLOW_BLOCKS, "alt_hi": T.ALT_HI_ABOVE,
               "alt_lo": T.ALT_LO_BELOW, "sniff_port": "",
               "car_mass": 1150.0, "car_cda": 0.62, "car_crr": 0.012, "drive_loss": 13.0, "bridge_port": 35000,       # osiagi, most Wi-Fi
               "tps_min": 11.0, "tps_max": 92.2, "tyre": "185/60R14", "map_ref": 101.3,           # kalibracja przepustnicy, opony, MAP odniesienia
               "live_mode": "profile", "live_profile": "Jazda", "live3_ELM": ["RPM", "MAP", "TPS"], "live3_KKL": ["RPM", "MAP", "TPS"],
               "live_series": ["RPM", "MAP", "TFT", "—"], "live_layout": "osobno", "live_win": "1 min",
               "presets": DEFAULT_PRESETS, "sensors": None,
               # 5.14: profile odczytu (wlasne: {nazwa: {main, side}}), progi alarmow Live
               "trip_profile": "Jazda", "profiles": {}, "al_ect": 100, "al_volt": 13.2, "al_tft": 20, "al_sound": True,
               "commute_end_min": 3, "commute_split_h": 12, "commute_cmp_n": 5,
               # 5.11: Dojazd bez rozruchu, KKL koniec ramki po dlugosci + P3, symulator ze zgaszonym silnikiem, test Hondy
               "commute_nostart_min": 20, "kkl_len_end": False, "kkl_p3_ms": 55, "sim_engine_off_s": 0, "honda_trip_min": 10,
               # 5.15: przelozenia i baza auta (None = wartosci startowe), temperatura do SAE J1349, symulator
               "gears": None, "car_db": None, "amb_t": "", "sim_warm": False, "sim_fault": False, "sim_log": ""}
INT_KEYS = ("p4_ms", "gap_ms", "preset_delay_ms", "elm_baud", "honda_pause_ms", "bridge_port", "inj_ccmin", "car_mass", "kkl_p3_ms",
            "sim_engine_off_s")
CFG_DETAIL = []                                    # 5.14: szczegoly techniczne tych problemow - tylko log sesji
CFG_WARN = []                                      # 5.11: problemy z plikiem konfiguracji - pokazywane po starcie okna
BAUDS = ("9600", "19200", "38400", "57600", "115200", "230400", "500000")      # standardowe predkosci ELM327 (USB / BT SPP)
TYRES = ("175/70R13", "185/60R13", "175/65R14", "185/60R14", "185/65R14", "195/60R14", "185/55R15", "195/55R15",
         "195/50R15", "205/50R15", "195/45R16", "205/45R16")                    # 185/60R14 = fabryczny rozmiar u Ciebie
# wlasne czujniki do sprawdzenia przed wpisaniem w Car Scanner (naglowek pusty = 686AF1)
DEFAULT_SENSORS = [
    {"name": "Kontrola: obroty (nagłówek 686AF1)", "header": "686AF1", "req": "010C", "formula": "(A*256+B)/4", "unit": "rpm"},
]
# czujniki 21xx sprawdzone na ELM i KKL (27.12.2026) - wszystkie NO DATA. Usuwane z zapisanej konfiguracji.
REMOVED_SENSORS = ("Honda? 2101 (ECU 10)", "Honda? 2120 (ECU 10)", "Honda? 2121 (ECU 10)", "Honda? 2101 (funkcjonalny)",
                   "Honda? 2101 (ECU 10, 6C)", "Honda? 2120 (ECU 10, 6C)", "Honda? 2121 (ECU 10, 6C)")
import re
CS_NAME_RE = re.compile(r"^\d{4}-\d\d-\d\d \d\d-\d\d-\d\d( v\d+(\.\d+)*)?( \d+)?\.csv$")   # tylko logi Car Scanner, bez *_surowe/_honda
LIVE_ELM_PIDS = (0x0C, 0x0D, 0x0B, 0x11, 0x05, 0x0F, 0x06, 0x07, 0x0E, 0x04, 0x03, 0x14, 0x15)   # PID-y z wartoscia (0100 27.12)
HONDA_TILES = ("RPM", "MAP", "ECT", "IAT", "TPS", "STFT", "LTFT", "TFT", "Wtrysk", "IDC", "Zaplon", "IACV", "O2",
               "Bateria", "ELD", "ALTF", "Load", "CelJal", "Speed")

# 5.15: baza auta - wartosci startowe. Kopia w pliku ustawien (cfg["car_db"]) jest potem aktualizowana testami.
# klucz: (temat, rodzaj, tresc, data, wersja aplikacji, czego dotyczy: auto / ECU / ELM / KKL, id ECU albo adaptera, raport, krok testow).
# "krok" = klucz z TEST_STEPS: dopoki wpis jest i dotyczy podlaczonego ECU / adaptera, "Wszystkie testy" go pomijaja.
ECU_ID = "BE3EB810"                                # odpowiedz 0100 tego ECU
def _db(topic, kind, val, date="", ver="", ad="auto", rid="", report="", step=""):
    return {"topic": topic, "kind": kind, "val": val, "date": date, "ver": ver, "ad": ad, "id": rid, "report": report, "step": step}
DB_START = {
    "auto": _db("Auto", "", "Civic EJ6 1996, import z Kanady, D16Y7 (bez VTEC), manual 5b, bez ABS, z ELD"),
    "obd": _db("OBD2", "POMIAR", "ISO 9141-2, 10400 baud, init 5 baud adres 33, klucze 08 08, nagłówek 686AF1, ECU 10; KWP, tryby 09 / 21 / 22 i multi-PID: brak", "2026-12-27", "5.8", "ECU", ECU_ID),
    "pids": _db("PID-y", "POMIAR", "0100 = BE 3E B8 10: 16 PID-ów 01 03 04 05 06 07 0B 0C 0D 0E 0F 11 13 14 15 1C", "2026-12-28", "5.10", "ECU", ECU_ID, "", "pids"),
    "hprobe": _db("Protokół Hondy", "POMIAR", "init + 68 6A F5 AF BF B3 B2 C1 DB B3 E9 → 48 6B 10 EF B2; odczyt 20 05 adres ile suma, najwyżej 16 B w stronie", "2026-12-27", "5.8", "ECU", ECU_ID, "", "hprobe"),
    "sens": _db("Czujniki własne", "POMIAR", "tryby 21xx: NO DATA na ELM i KKL; nowe definicje sprawdza karta Czujniki", "2026-12-27", "5.8", "ECU", ECU_ID, "", "sens"),
    "mem": _db("Pamięć 00–FF", "POMIAR", "skan tylko przy zgaszonym silniku; brakuje skanu przy pracującym", "2026-12-27", "5.8", "ECU", ECU_ID),
    "ecu": _db("Typ ECU", "WNIOSEK", "najpewniej P2E: 0x3C = FF, 0x0A bit 4 = 0, ID 78–7F = 00 96 07 04 04 00 03 00. Rozstrzyga naklejka 37820-…", "2026-12-27", "5.8", "ECU", ECU_ID),
    "ediag": _db("ELM327: komendy", "POMIAR", "klon v1.5; ATPC nie zamyka sesji, ATBD działa, ATST bez wpływu na czas", "2026-12-28", "5.10", "ELM", "", "", "ediag"),
    "belm": _db("ELM327: szybkość", "POMIAR", "192 ms na zapytanie; kilka PID-ów w jednym zapytaniu: nie", "2026-12-28", "5.10", "ELM", "", "", "belm"),
    "helm": _db("Honda przez ELM", "POMIAR", "10 wariantów wejścia, dwa razy: bez odpowiedzi EF. Dane Hondy tylko przez KKL", "2026-12-28", "5.10", "ELM", "", "", "helm"),
    "bkkl": _db("KKL: szybkość OBD2", "POMIAR", "118 ms na PID (init break, P4 2 ms, cisza 60 ms); cisza 40 ms = 50 % błędów", "2026-12-27", "5.8", "KKL", "", "", "bkkl"),
    "hbench": _db("KKL: szybkość Hondy", "POMIAR", "26 ms na blok, przerwa 20 ms bez błędów", "2026-12-27", "5.8", "KKL", "", "", "hbench"),
    "hentry": _db("KKL: wejście w tryb Hondy", "POMIAR", "init 0x33 + ramka AF", "2026-12-27", "5.8", "KKL", "", "", "hentry"),
    "tps": _db("Przepustnica", "POMIAR", "zamknięta 11,0 %, pełna 92,2 % (skala PID 0111). Powtórz po wymianie czujnika", "2026-12-28", "5.10", "ECU", ECU_ID, "", "tpscal"),
    "ign": _db("Zapłon Hondy", "HIPOTEZA", "(raw − 46) / 4; raw 2B przy zgaszonym silniku daje −0,75°. Sprawdzi „Honda vs OBD2”"),
    "gears": _db("Przełożenia", "POMIAR", "km/h na 1000 rpm: 7,8 / 14,2 / 22,5 / 29,0 / 37,8 (biegi 3–5 z logu 30.12)", "2026-12-30", "5.13"),
    "power": _db("Moc", "WNIOSEK", "moc z rozpędzania i z MAP: jeden przejazd zgodny do ok. 10 %, sześć przejazdów średnio od −12 do +11 %, pojedyncze punkty od −25 do +28 %. Potrzebna para przejazdów", "2026-12-27", "5.8"),
    "coast": _db("Opory", "HIPOTEZA", "Cd·A 0,62 m², toczenie 0,012 (przyjęte). Zmierzy je test „Wybieg”"),
    "mass": _db("Masa", "WNIOSEK", "sedan DX, manual: 1052 kg (2319 lb, dane USA) + 90 kg kierowca, w zaokrągleniu 1150 kg"),
    "tyre": _db("Opony", "", "185/60 R14: obwód 1,815 m (geometryczny)"),
    "mix": _db("Mieszanka", "POMIAR", "LTFT +4,7 %, TFT +6…10 %, bez kodów: stale lekko uboga, ECU to koryguje. Wymiana filtra paliwa zaplanowana", "2026-12-28", "5.10"),
    "charge": _db("Ładowanie", "POMIAR", "13,5–14,3 V, prawie cały czas HI; LO wystąpiło 28.12 przez 0,2 min", "2026-12-28", "5.10"),
    "mapref": _db("MAP odniesienia", "POMIAR", "98 kPa (28.12, 8 odczytów bez rozrzutu). Zależy od pogody, więc mierz przy każdej okazji", "2026-12-28", "5.10"),
    "inj": _db("Wtryskiwacze", "HIPOTEZA", "D16Y7: przyjęte 190 cm³/min (240 dotyczy D16Y8)"),
}
# ktory wpis zapisuje dany krok testow (reszta krokow nie zostawia trwalych ustalen)
STEP_DB = {"pids": "pids", "hprobe": "hprobe", "sens": "sens", "mem": "mem", "ecuid": "ecu", "ediag": "ediag", "belm": "belm", "helm": "helm",
           "bkkl": "bkkl", "hbench": "hbench", "hentry": "hentry", "haf": "haf"}     # przepustnice zapisuje sama kalibracja
STEP_AD = {"ediag": "ELM", "belm": "ELM", "helm": "ELM", "bkkl": "KKL", "hbench": "KKL", "hentry": "KKL"}       # reszta dotyczy ECU
STEP_TOPIC = {"haf": "Warianty ramki AF"}
# zadanie z przycisku -> krok testow (udany pojedynczy test tez aktualizuje baze)
TASK_STEP = {"Honda przez ELM": "helm", "analiza wejścia Hondy": "hentry", "benchmark ELM": "belm", "benchmark Hondy": "hbench", "benchmark KKL": "bkkl",
             "diagnoza ELM": "ediag", "odczyt obsługiwanych danych": "pids", "rozpoznanie ECU": "ecuid", "skan pamięci": "mem",
             "wejście w tryb Hondy": "hprobe", "warianty ramki AF": "haf"}

# palette
BG, PANEL, CARD, FG, MUTED = "#15161a", "#1d1f24", "#25282e", "#e8e8ea", "#8b9099"
ACC, ACC2, GREEN, YELLOW, RED = "#4f8cff", "#2f5fbf", "#3fb950", "#e3b341", "#f85149"
MARK = "#c678dd"
PLOT, GRIDC, DIMLINE, NEUTRAL = "#0f1013", "#23262c", "#5a5f68", "#3a3d44"          # tlo wykresu, siatka, linie w tle, stan obojetny
BAND_PS, BAND_NM, OK_BG, BAD_BG = "#3a2417", "#16293f", "#1f6f3a", "#a32a25"      # pasma niepewnosci mocy i momentu, tla stanu
SER = ("#338ced", "#e76624", "#00a888", "#d28e05")       # kolory serii (te same co w charts.py)
B_OK, B_WARN, B_BAD, B_COLD = "#16281d", "#322a12", "#321a1a", "#15233a"
TAB_LOGS, TAB_SENS = "Logi", "Czujniki"
MONO = ("Consolas", 10); UI = ("Segoe UI", 10)
UNITS = {"RPM": "rpm", "MAP": "kPa", "VAC": "kPa", "ECT": "°C", "IAT": "°C", "STFT": "%", "LTFT": "%", "TFT": "%",
         "IDC": "%", "TPS": "%", "Load": "%", "Timing": "°", "Speed": "km/h", "Wtrysk": "ms", "Zaplon": "°",
         "IACV": "%", "O2": "V", "Bateria": "V", "Baro": "kPa", "Moc": "KM szac.", "L/h": "szac.", "Moment": "Nm szac.",
         "L/100km": "szac.", "ELD": "A", "ALTF": "% (FR)", "CelJal": "rpm"}
LOOP_TXT = {0: "–", 1: "otwarta", 2: "zamkn.", 4: "odcięcie", 8: "błąd", 16: "błąd O2"}      # kod petli paliwa na kafelku
LIVE_FAST, LIVE_ADV = "Szybki: 1–3 wartości", "Zaawansowane: własna lista"
ARCHIVE = tuple(k for k in DEFAULT_PRESETS if k.startswith("[ELM] Honda"))      # 5.14: zakonczone testy Hondy przez ELM -> Terminal, Archiwum
POWER_TILES = ("Moc", "Moment", "L/h", "L/100km")                    # szacunek z power_calc


def bands_for(name):
    """Tla wykresu dla wielkosci, w ktorych zakres cos znaczy: [(od, do, kolor, opis)]. Pozostale - bez tla."""
    n = name.replace("Honda: ", "")
    if name in (CS.VOLT, "Bateria") or n == "Battery voltage":
        return [(T.ALT_HI_ABOVE, 15.5, B_OK, f"HI ≥ {T.ALT_HI_ABOVE:g} V"), (12.4, T.ALT_LO_BELOW, B_WARN, f"LO 12,4–{T.ALT_LO_BELOW:g} V"), (0.0, 12.4, B_BAD, "< 12,4 V")]
    if n in ("ECT", "Engine coolant temperature"):
        return [(-40, 50, B_COLD, "zimny"), (80, 100, B_OK, "ciepły"), (100, 200, B_BAD, "> 100 °C")]
    if n in ("TFT", "LTFT") or n.startswith(("Total fuel trim", "Long term fuel")):
        return [(-10, 10, B_OK, "±10 %"), (20, 100, B_BAD, "> 20 %"), (-100, -20, B_BAD, "< −20 %")]
    if n in ("O2", "O2_B1S1") or n.startswith("Oxygen sensor 1 Bank 1 Voltage"):
        return [(0.6, 1.3, B_WARN, "bogato"), (0.0, 0.3, B_COLD, "ubogo")]
    if n == "IDC" or n.startswith("Injector duty"):
        return [(85, 200, B_BAD, "> 85 %")]
    return []


class _NullWriter:
    """zastepczy zapis CSV (Live bez CSV) - odczyt startowy dziala tak samo."""
    rows = 0; path = ""

    def write(self, *a, **k):
        pass


def power_named(r):
    """Wynik power_calc -> kafelki Live."""
    if not r:
        return {}
    out = {"Moc": r["ps"], "Moment": r["nm"], "L/h": r["lph"]}
    if r["l100"] is not None:
        out["L/100km"] = min(r["l100"], 99.0)
    return out

def load_cfg():
    """5.11: uszkodzony plik nie znika po cichu - kopia *.bad_RRRRMMDD_GGMMSS i komunikat po starcie (CFG_WARN)."""
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    if not os.path.exists(CFG_PATH):
        saved = None
    else:
        try:
            with open(CFG_PATH, encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                raise ValueError("to nie jest słownik ustawień")
        except Exception as ex:
            CFG_DETAIL.append(f"plik ustawień: {type(ex).__name__}: {ex}")
            bad = CFG_PATH + f".bad_{datetime.datetime.now():%Y%m%d_%H%M%S}"
            try:
                os.replace(CFG_PATH, bad)
                CFG_WARN.append(f"Plik ustawień był uszkodzony. Program zachował jego kopię ({os.path.basename(bad)}) i działa na ustawieniach "
                                "domyślnych. Sprawdź w Ustawieniach kalibrację, masę i adapter.")
            except OSError as ex2:
                CFG_DETAIL.append(f"przenoszenie pliku ustawień: {ex2}")
                CFG_WARN.append("Plik ustawień jest uszkodzony i zablokowany przez inny program. Program działa na ustawieniach domyślnych. "
                                "Zamknij drugą kopię programu i uruchom go ponownie.")
            saved = None
    try:
        if saved is None:
            raise LookupError("brak zapisanych ustawien")
        ver = int(saved.get("cfg_ver", 0))
        presets = dict(DEFAULT_PRESETS)
        presets.update({k: v for k, v in saved.get("presets", {}).items() if k not in REMOVED_PRESETS and k not in DEFAULT_PRESETS})
        cfg.update({k: v for k, v in saved.items() if k not in ("baro", "live_src", "drl", "trip_prio", "trip_prio_mul")}); cfg["presets"] = presets
        if ver < 46:
            if saved.get("sensors"):
                cfg["sensors"] = [x for x in saved["sensors"] if x.get("name") not in REMOVED_SENSORS]
            if saved.get("elm_extra", "ATAT1;ATST32") == "ATAT1;ATST32":
                cfg["elm_extra"] = DEFAULT_CFG["elm_extra"]
            if str(saved.get("honda_baud", 9600)) == "9600":
                cfg["honda_baud"] = 10400
            cfg["elm_proto"] = "3"
        if ver < 47 and float(saved.get("honda_pause_ms", 55)) == 55:
            cfg["honda_pause_ms"] = 20
        if ver < 54 and float(saved.get("p4_ms", 5)) == 5:
            cfg["p4_ms"] = 2
        if ver < 58 and str(saved.get("fast", "")) == "0C,0B,0D,11" and str(saved.get("slow", "")) == "06,07,05,0F,0E":
            cfg["fast"], cfg["slow"] = DEFAULT_CFG["fast"], DEFAULT_CFG["slow"]     # 5.11: STFT w szybkich (TFT / IDC ze swiezego STFT)
        if ver < 59 and saved.get("live_mode") == "all":    # 5.14: Live zaczyna od profilu; wlasna lista zostaje w "Zaawansowane"
            cfg["live_mode"] = "profile"
        if ver < 60 and float(saved.get("tps_max", 93)) == 93:      # 5.15: stara wartosc domyslna -> pomiar 28.12; wlasna kalibracja zostaje
            cfg["tps_max"] = 92.2
        cfg["cfg_ver"] = DEFAULT_CFG["cfg_ver"]
    except LookupError:
        pass
    except Exception as ex:                                 # pojedyncze bledne pole - reszta ustawien zostaje
        CFG_DETAIL.append(f"pole ustawień: {type(ex).__name__}: {ex}")
        CFG_WARN.append("Część ustawień była niepoprawna i została pominięta. Sprawdź kartę Ustawienia i zapisz ją ponownie.")
    for k in INT_KEYS:                                     # 5.9: ms, baud, port, masa, wtryskiwacze - liczby calkowite
        try:
            cfg[k] = int(round(float(cfg[k])))
        except (KeyError, TypeError, ValueError):
            cfg[k] = DEFAULT_CFG[k]
    if not isinstance(cfg.get("car_db"), dict):
        cfg["car_db"] = json.loads(json.dumps(DB_START))
    if cfg.get("sensors") is None:
        cfg["sensors"] = json.loads(json.dumps(DEFAULT_SENSORS))
    return cfg

def parse_pids(s):
    out = []
    for x in s.replace(" ", "").split(","):
        try:
            v = int(x, 16)
            if 0 < v < 0x100:
                out.append(v)
        except ValueError:
            pass
    return out

class App:
    def __init__(self, root):
        self.root = root; self.cfg = load_cfg(); self._configure_all()
        self.q = queue.Queue(); self.be = None
        self.worker = None; self.stop_evt = threading.Event()
        # 5.11: osobne blokady - log sesji, dane Live / znaczniki, historia (dawniej jedna self.lock na wszystko)
        self.log_lock = threading.Lock(); self.live_lock = threading.Lock(); self.hist_lock = threading.Lock()
        self.lock = self.live_lock; self._tile_cache = {}
        self.live_vals = {}; self.live_minmax = {}; self.live_hist = deque(maxlen=20000); self.live_stats = ""
        self.history = []; self.hist_pos = 0; self.tiles = {}; self._connecting = False
        self.snaps = {}; self.mem_last = None                       # zrzuty pamieci Hondy A/B
        self.marker_n = 0; self.pending_marks = []; self.live_marks = []; self.live_t0 = time.time()
        self._cap = None; self._cap_run = False; self.ecu_id = ""; self.db_tree = None      # 5.15: baza auta
        self._rewrap = []; self.perf = None; self.perf_win = None; self._chart_upd = 0.0
        self._log_boxes = []; self._mark_last = 0.0                  # znacznik spacja / M
        os.makedirs(LOG_DIR, exist_ok=True)
        self.logfile = open(os.path.join(LOG_DIR, f"session_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt"),
                            "a", encoding="utf-8")
        self._log_flush_t = 0.0
        self._install_error_hooks()
        self._style(); self._build(); self._bind_marker_keys(); self.detect_ports()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(50, self._poll)
        for x in CFG_DETAIL:
            self._log("! " + x, force=True)
        for wmsg in CFG_WARN:                               # 5.11: uszkodzone ustawienia - log sesji i okno
            self._log("! " + wmsg, force=True)
            root.after(800, lambda m=wmsg: messagebox.showwarning("Ustawienia", m))

    def _ignored(self, where):
        """5.11: zamiast cichego 'except: pass' - krotki wpis w logu sesji (wywolywac tylko w bloku except)."""
        et, ev, _ = sys.exc_info()
        now = time.monotonic(); last = self.__dict__.setdefault("_ign_t", {})
        if now - last.get(where, -1e9) < 10.0:              # ten sam powtarzany blad - najwyzej raz na 10 s
            return
        last[where] = now
        try:
            self._log(f"  (pominięty błąd: {where}: {et.__name__ if et else '?'}: {ev})")
        except Exception:                                  # log zamkniety przy wyjsciu - nic wiecej nie da sie zrobic
            pass

    def _install_error_hooks(self):
        """5.10: kazdy nieobsluzony wyjatek (okno, watki) trafia do logu sesji i na pasek stanu, zamiast znikac w konsoli."""
        def report(where, et, ev, tb):
            txt = "".join(traceback.format_exception(et, ev, tb))
            try:
                self._log(f"! NIEOBSŁUŻONY BŁĄD ({where}):\n{txt}", force=True)
            except Exception:
                pass
            try:
                self.q.put(("status", "Program napotkał błąd, ale działa dalej. Jeśli coś nie reaguje, użyj Testy → Spakuj logi i prześlij plik ZIP."))
            except Exception:
                pass
        self.root.report_callback_exception = lambda et, ev, tb: report("okno", et, ev, tb)
        threading.excepthook = lambda a: report(f"wątek {a.thread.name if a.thread else '?'}", a.exc_type, a.exc_value, a.exc_traceback)
        sys.excepthook = lambda et, ev, tb: report("program", et, ev, tb)

    def _configure_all(self):
        """Ustawienia -> moduly (wzory Hondy, profil ECU, silnik, progi ladowania)."""
        P.configure(self.cfg); K.configure(self.cfg); T.configure(self.cfg)

    # ================================================================ style
    def _style(self):
        r = self.root; r.title(f"Honda D16Y7 K-line / ELM tester {APP_VER}"); r.configure(bg=BG)
        r.geometry("1120x760"); r.minsize(900, 600)
        s = ttk.Style(r); s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=CARD, bordercolor="#33363d",
                    lightcolor=PANEL, darkcolor=PANEL, font=UI)
        s.configure("TFrame", background=BG); s.configure("Panel.TFrame", background=PANEL)
        s.configure("TLabel", background=BG); s.configure("Panel.TLabel", background=PANEL)
        s.configure("Muted.TLabel", foreground=MUTED); s.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
        s.configure("Title.TLabel", background=PANEL, font=("Segoe UI Semibold", 14))
        s.configure("TButton", background=CARD, foreground=FG, padding=(10, 5), borderwidth=0, width=-1)
        s.map("TButton", background=[("active", "#30343b"), ("pressed", ACC2)])
        s.configure("Accent.TButton", background=ACC, foreground="white"); s.map("Accent.TButton", background=[("active", ACC2)])
        s.configure("Danger.TButton", background="#5a1f1f", foreground="white"); s.map("Danger.TButton", background=[("active", RED)])
        s.configure("TNotebook", background=BG, borderwidth=0)
        s.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(16, 7), borderwidth=0)
        s.map("TNotebook.Tab", background=[("selected", BG)], foreground=[("selected", FG)], padding=[("selected", (16, 7))], expand=[("selected", (0, 0, 0, 0))])
        s.configure("TEntry", fieldbackground=CARD, foreground=FG, insertcolor=FG, borderwidth=0, padding=4)
        s.configure("TCombobox", fieldbackground=CARD, foreground=FG, background=CARD, arrowcolor=FG, padding=3)
        s.map("TCombobox", fieldbackground=[("readonly", CARD)], foreground=[("readonly", FG)])
        for w in ("TCheckbutton", "TRadiobutton"):
            s.configure(w, background=BG, foreground=FG); s.configure("Panel." + w, background=PANEL, foreground=FG)
            s.map(w, background=[("active", BG)]); s.map("Panel." + w, background=[("active", PANEL)])
        s.configure("TLabelframe", background=BG, bordercolor="#33363d")
        s.configure("TLabelframe.Label", background=BG, foreground=ACC, font=("Segoe UI Semibold", 10))
        r.option_add("*TCombobox*Listbox.background", CARD); r.option_add("*TCombobox*Listbox.foreground", FG)
        r.option_add("*TCombobox*Listbox.selectBackground", ACC)
        # ciemna lista (Treeview), suwaki i separator paneli
        s.configure("Treeview", background="#0f1013", fieldbackground="#0f1013", foreground=FG, rowheight=24,
                    borderwidth=0, font=UI)
        s.map("Treeview", background=[("selected", ACC2)], foreground=[("selected", "white")])
        s.configure("Treeview.Heading", background=PANEL, foreground=MUTED, borderwidth=0, relief="flat",
                    font=("Segoe UI Semibold", 9), padding=(4, 4))
        s.map("Treeview.Heading", background=[("active", CARD)])
        s.configure("Horizontal.TScale", background=ACC, troughcolor=CARD, bordercolor=BG, lightcolor=ACC, darkcolor=ACC2)
        s.configure("Vertical.TScrollbar", background=CARD, troughcolor=BG, arrowcolor=MUTED, bordercolor=BG)
        s.map("Vertical.TScrollbar", background=[("disabled", BG), ("active", "#30343b")], arrowcolor=[("disabled", BG)])
        s.configure("Card.TFrame", background=PANEL); s.configure("Card.TLabel", background=PANEL); s.configure("CardMuted.TLabel", background=PANEL, foreground=MUTED)
        s.configure("Card.TCheckbutton", background=PANEL, foreground=FG); s.map("Card.TCheckbutton", background=[("active", PANEL)])
        s.configure("Nav.TRadiobutton", background=BG, foreground=FG, padding=(12, 8), indicatorsize=0, borderwidth=0, font=UI)
        s.map("Nav.TRadiobutton", background=[("selected", CARD), ("active", PANEL)], indicatorcolor=[])
        s.layout("Nav.TRadiobutton", [("Radiobutton.padding", {"sticky": "nswe", "children": [("Radiobutton.label", {"sticky": "nswe"})]})])
        s.configure("TPanedwindow", background=BG); s.configure("Sash", sashthickness=6, background=PANEL)

    def _textbox(self, parent, height=None, follow=True):
        fr = ttk.Frame(parent)
        t = tk.Text(fr, bg="#0f1013", fg=FG, insertbackground=FG, font=MONO, wrap="none", relief="flat", highlightthickness=0,
                    padx=8, pady=6, selectbackground=ACC2, **({"height": height} if height else {}))
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        t.follow = follow
        self._log_boxes.append(t)
        if follow:
            t.configure(yscrollcommand=sb.set)
        else:                                          # bez auto-przewijania, strzalka do nowych wierszy
            t.new_lines = 0
            t.jump_btn = tk.Button(fr, text="↓", bg=ACC, fg="white", activebackground=ACC2, activeforeground="white",
                                   relief="flat", bd=0, padx=12, pady=3, font=("Segoe UI Semibold", 10), cursor="hand2",
                                   command=lambda: self._jump_end(t))
            def on_scroll(first, last, t=t):
                sb.set(first, last)
                if float(last) >= 0.999:
                    self._hide_jump(t)
            t.configure(yscrollcommand=on_scroll)
        t.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        t.tag_configure("tx", foreground="#7cc4ff"); t.tag_configure("err", foreground=RED)
        t.tag_configure("ok", foreground=GREEN); t.tag_configure("head", foreground=YELLOW)
        t.tag_configure("ms", foreground=MUTED)
        return fr, t

    def _jump_end(self, t):
        t.see("end"); self._hide_jump(t)

    def _hide_jump(self, t):
        t.new_lines = 0; t.jump_btn.place_forget()

    def _clear_box(self, t):
        t.delete("1.0", "end")
        if not t.follow:
            self._hide_jump(t)

    def _append(self, t, s):
        self._append_many(t, [s])

    def _append_many(self, t, lines):
        """5.10: wiele linii naraz - jedno przyciecie i jedno przewiniecie zamiast po kazdej linii."""
        for s in lines:
            tag = self._tag(s)
            if s.startswith("## "):                          # naglowek sekcji raportu
                s = s[3:].upper()
            t.insert("end", s + "\n", tag)
        try:                                                # dluga trasa - okno trzyma ostatnie ok. 3000 linii
            n = int(t.index("end-1c").split(".")[0])
            if n > 4000:
                t.delete("1.0", f"{n - 3000}.0")
        except (tk.TclError, ValueError):
            pass
        if t.follow:
            t.see("end"); return
        if t.yview()[1] < 0.999:                       # koniec poza widokiem -> pokaz strzalke z liczba nowych
            t.new_lines += sum(s.count("\n") + 1 for s in lines)
            t.jump_btn.configure(text=f"↓  {t.new_lines} nowych")
            t.jump_btn.place(relx=1.0, rely=1.0, x=-28, y=-10, anchor="se")

    # ================================================================ layout
    def _build(self):
        hdr = ttk.Frame(self.root, style="Panel.TFrame", padding=(12, 8)); hdr.pack(fill="x")
        ttk.Label(hdr, text="Honda D16Y7 · tester K-line / ELM327", style="Title.TLabel").pack(side="left")
        self.pill = tk.Label(hdr, text="  ROZŁĄCZONY  ", bg="#3a3d44", fg=FG, font=("Segoe UI Semibold", 9))
        self.pill.pack(side="right")

        bar = ttk.Frame(self.root, style="Panel.TFrame", padding=(12, 4, 12, 10)); bar.pack(fill="x")
        self.kind_var = tk.StringVar(value=self.cfg["kind"])
        ttk.Radiobutton(bar, text="ELM327 (BT/USB)", value="ELM", variable=self.kind_var, style="Panel.TRadiobutton",
                        command=self.detect_ports).pack(side="left")
        ttk.Radiobutton(bar, text="Kabel KKL", value="KKL", variable=self.kind_var, style="Panel.TRadiobutton",
                        command=self.detect_ports).pack(side="left", padx=(6, 14))
        self.conn_btn = ttk.Button(bar, text="Połącz", style="Accent.TButton", command=self.toggle_connect); self.conn_btn.pack(side="right")
        self.port_cb = ttk.Combobox(bar, width=24, state="readonly"); self.port_cb.pack(side="left")
        ttk.Button(bar, text="Wykryj", command=self.detect_ports).pack(side="left", padx=4)
        ttk.Button(bar, text="Skanuj BT", command=self.bt_scan_dialog).pack(side="left")
        ttk.Label(bar, text="MAC", style="PanelMuted.TLabel").pack(side="left", padx=(8, 2))
        self.mac_var = tk.StringVar(value=self.cfg["mac"])
        self.mac_cb = ttk.Combobox(bar, textvariable=self.mac_var, width=17,
                                   values=[""] + [m for m in self.cfg.get("macs", []) if m])   # lista ze skanu
        self.mac_cb.pack(side="left")
        self.sim_var = tk.BooleanVar(value=self.cfg["sim"])
        ttk.Checkbutton(bar, text="Symulator", variable=self.sim_var, style="Panel.TCheckbutton").pack(side="left", padx=8)

        nb = ttk.Notebook(self.root); nb.pack(fill="both", expand=True, padx=8, pady=8); self.nb = nb
        nb.bind("<<NotebookTabChanged>>", lambda e: self.root.after(60, self._rewrap_all))
        self.tabs = {}
        for name in ("Trasa", "Live", TAB_LOGS, "Testy", TAB_SENS, "Ustawienia", "Terminal"):
            f = ttk.Frame(nb, padding=8); nb.add(f, text=name); self.tabs[name] = f
        self._build_terminal(); self._build_tests(); self._build_live(); self._build_trip(); self._build_logs(); self._build_sensors(); self._build_settings()
        self.status = ttk.Label(self.root, text="gotowy", style="Muted.TLabel", padding=(12, 0, 12, 6))
        self.status.pack(fill="x")
        self._autowrap_all(self.root)                    # dlugie opisy zawijaja sie do szerokosci okna

    # ================================================================ zawijanie tekstu
    WRAP_MIN = 40

    def _rewrap_all(self, e=None):
        """po przelaczeniu zakladki - dopasowanie zawijania do widocznej szerokosci."""
        for fn in list(self._rewrap):
            fn()

    def _wrap_label(self, lb):
        """Etykieta wypelnia szerokosc rodzica, a wraplength nadaza za szerokoscia (okno wezsze = wiecej linii)."""
        if getattr(lb, "_wrapped", False):
            return
        lb._wrapped = True
        try:
            mgr = lb.winfo_manager()
            if mgr == "pack":
                side = lb.pack_info().get("side", "top")
                lb.pack_configure(fill="x", expand=side in ("left", "right") or None)
            elif mgr == "grid":
                gi = lb.grid_info(); col = int(gi.get("column", 0)) + int(gi.get("columnspan", 1)) - 1
                lb.grid_configure(sticky="ew"); lb.master.grid_columnconfigure(col, weight=1)
            lb.configure(justify="left")
        except (tk.TclError, ValueError, TypeError):
            return
        def on_cfg(e=None, lb=lb):
            try:
                if not lb.winfo_viewable():                # w niewidocznej zakladce szerokosc nic nie znaczy (petla ukladu)
                    return
                w = max(int(lb.winfo_width()) - 8, 80)
                if int(float(str(lb.cget("wraplength") or 0))) != w:
                    lb.configure(wraplength=w)
            except (tk.TclError, ValueError):
                pass
        lb.bind("<Configure>", on_cfg, add="+"); self._rewrap.append(on_cfg)

    def _autowrap_all(self, w):
        for c in w.winfo_children():
            try:
                cls = c.winfo_class()
            except tk.TclError:
                continue
            if cls in ("TLabel", "Label") and not getattr(c, "_nowrap", False):
                try:
                    txt = str(c.cget("text"))
                except tk.TclError:
                    txt = ""
                if len(txt) >= self.WRAP_MIN or getattr(c, "_wrap", False):
                    self._wrap_label(c)
            self._autowrap_all(c)

    def _build_terminal(self):
        f = self.tabs["Terminal"]
        row = ttk.Frame(f); row.pack(fill="x", pady=(0, 2))
        ttk.Label(row, text="Preset").pack(side="left")
        self.preset_cb = ttk.Combobox(row, width=46, state="readonly"); self.preset_cb.pack(side="left", padx=6)
        self.preset_cb.bind("<<ComboboxSelected>>", lambda e: self._preset_info())
        ttk.Button(row, text="▶ Uruchom", style="Accent.TButton", command=self.run_preset).pack(side="left")
        ttk.Button(row, text="■ Stop", command=self.stop).pack(side="left", padx=4)
        ttk.Button(row, text="Edytuj", command=self.edit_presets).pack(side="left")
        self.arch_var = tk.BooleanVar(value=False)          # 5.14: zakonczone testy osobno
        ttk.Checkbutton(row, text="Archiwum", variable=self.arch_var, command=self._refresh_presets).pack(side="left", padx=(10, 0))
        ttk.Label(row, text="odstęp ms", style="Muted.TLabel").pack(side="left", padx=(12, 4))
        self.delay_var = tk.StringVar(value=str(self.cfg["preset_delay_ms"]))
        ttk.Entry(row, textvariable=self.delay_var, width=6).pack(side="left")
        ttk.Button(row, text="Wyczyść", command=lambda: self.term.delete("1.0", "end")).pack(side="right")
        ttk.Button(row, text="Zapisz log", command=lambda: self.save_text(self.term)).pack(side="right", padx=4)
        self.preset_lbl = ttk.Label(f, text="", style="Muted.TLabel"); self.preset_lbl._wrap = True; self.preset_lbl.pack(anchor="w", pady=(0, 6))
        box, self.term = self._textbox(f); box.pack(fill="both", expand=True)
        row2 = ttk.Frame(f); row2.pack(fill="x", pady=(6, 0))
        ttk.Label(row2, text=">", font=("Consolas", 12, "bold"), foreground=ACC).pack(side="left", padx=(0, 4))
        self.cmd_var = tk.StringVar()
        e = ttk.Entry(row2, textvariable=self.cmd_var, font=MONO); e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda ev: self.send_cmd()); e.bind("<Up>", lambda ev: self._hist(-1))
        e.bind("<Down>", lambda ev: self._hist(1))
        ttk.Button(row2, text="Wyślij", style="Accent.TButton", command=self.send_cmd).pack(side="left", padx=4)
        ttk.Button(row2, text="Pomoc", command=lambda: self._term_help()).pack(side="left")
        self._refresh_presets()

    def _preset_info(self):
        n = self.preset_cb.get(); d = PRESETS.get(n, ("własny preset",))[0]
        if n in ARCHIVE:
            d = "Zakończone: ten adapter ELM nie wchodzi w tryb Hondy (10 wariantów, 28.12). " + d
        self.preset_lbl.configure(text=f"{d}   →   " + "  ".join(self.cfg["presets"].get(n, [])))

    def _section(self, parent, title, desc, buttons, per_row=3):
        lf = ttk.LabelFrame(parent, text=title, padding=8); lf.pack(fill="x", pady=(0, 6))
        if desc:
            ttk.Label(lf, text=desc, style="Muted.TLabel", wraplength=520, justify="left").pack(anchor="w")
        row = ttk.Frame(lf); row.pack(fill="x", pady=(6, 0))
        for i, (txt, fn, st) in enumerate(buttons):
            ttk.Button(row, text=txt, command=fn, style=st).grid(row=i // per_row, column=i % per_row,
                                                                 padx=(0, 6), pady=2, sticky="ew")
        return lf, row

    # ================================================================ zakladka Testy (jeden zestaw, adapter z polaczenia)
    # klucz, nazwa, adapter ("ELM" / "KKL" / "oba"), wymaga pracujacego silnika, znany wynik (None = testuj)
    TEST_STEPS = (
        ("ident", "Identyfikacja adaptera", "ELM", False),
        ("echo", "Test kabla (echo K-line)", "KKL", False),
        ("iso", "Inicjalizacja ISO 9141-2 i odczyt OBD2", "KKL", False),
        ("mapref", "MAP odniesienia (silnik zgaszony, ok. 2 s)", "oba", "off"),
        ("tpscal", "Kalibracja przepustnicy (silnik zgaszony)", "oba", "off"),
        ("pids", "Obsługiwane PID-y + odczyt każdego", "oba", False),
        ("dtc", "Kody 03/07, MIL, monitory, freeze frame", "oba", False),
        ("o2", "Sonda O2 B1S1", "oba", True),
        ("ediag", "Diagnoza ELM (co klon robi z komendami)", "ELM", False),
        ("helm", "Honda przez ELM: wszystkie warianty wejścia", "ELM", False),
        ("hprobe", "Honda: wejście AF → EF", "KKL", False),
        ("ecuid", "Rozpoznanie ECU: P2E / P2P", "KKL", False),
        ("mem", "Honda: skan pamięci 00–FF", "KKL", False),
        ("hvs", "Honda vs OBD2 (zgodność wartości)", "KKL", True),
        ("haf", "Warianty ramki AF", "KKL", False),
        ("belm", "Benchmark ELM", "ELM", False),
        ("bkkl", "Benchmark KKL (OBD2)", "KKL", False),
        ("hbench", "Benchmark Hondy", "KKL", False),
        ("hentry", "Analiza wejścia Hondy", "KKL", False),
        ("sens", "Czujniki własne", "oba", False),
    )

    # ---------------------------------------------------------------- 5.15: baza auta (fakty w pliku ustawien)
    def _adapter_id(self):
        """Do czego przypisac fakt o adapterze: ELM = adres albo port, KKL = port kabla. Z danych polaczenia (watek testow nie czyta pol okna)."""
        kind, port, mac, _ = self.conn or ("", "", "", False)
        return (mac if kind == "ELM" else "") or (str(port).split() or [""])[0]

    def _db_known(self, key):
        """Wpis bazy, ktory zwalnia z kroku testow, albo None. Wpis bez identyfikatora pasuje do kazdego adaptera tego rodzaju."""
        d = next((x for x in self.cfg["car_db"].values() if x.get("step") == key), None)
        if not d:
            return None
        if d["ad"] == "ECU" and self.ecu_id and d["id"] and d["id"] != self.ecu_id:
            return None
        if d["ad"] in ("ELM", "KKL") and self.be is not None and not (self.conn or (0, 0, 0, False))[3] and d["id"] and d["id"] != self._adapter_id():
            return None
        return d

    def _db_put(self, key, topic, kind, val, ad="auto", step="", report=""):
        """Nowy wynik testu -> baza (z watku testow przez kolejke). Symulator bazy nie zmienia."""
        if self.sim_var.get() and not getattr(self, "db_from_sim", False):
            return
        rid = self.ecu_id if ad == "ECU" else self._adapter_id() if ad in ("ELM", "KKL") else ""
        self.cfg["car_db"][key] = _db(topic, kind, val, f"{datetime.date.today():%Y-%m-%d}", APP_VER, ad, rid, os.path.basename(report or ""), step)
        self.save_cfg(); self._db_fill(); self._steps_refresh()

    def _db_step(self, key, summ, report="", engine=None):
        """Udany krok testow -> wpis bazy."""
        k = STEP_DB.get(key)
        if not k or not summ or summ.startswith("pominięto") or key in ("hprobe", "ecuid", "mem") and summ.lower().startswith(("brak", "nierozstrz", "nie ")):      # nieudany
            return
        old = self.cfg["car_db"].get(k) or DB_START.get(k) or {}; step = key
        if key == "mem" and not engine:
            summ += " (silnik zgaszony; brakuje skanu przy pracującym)"; step = ""
        self._db_put(k, old.get("topic") or STEP_TOPIC.get(key, key), "WNIOSEK" if key == "ecuid" else "POMIAR", summ, STEP_AD.get(key, "ECU"), step, report)

    def _build_tests(self):
        f = self.tabs["Testy"]; self.step_lbl = {}; self.adv_btns = {"ELM": [], "KKL": []}
        top = ttk.Frame(f); top.pack(fill="x")
        self.tests_hdr = ttk.Label(top, text="", font=("Segoe UI Semibold", 11)); self.tests_hdr._wrap = True
        self.tests_hdr.pack(anchor="w")
        def line(label, items, pady=(0, 4)):
            r = ttk.Frame(top); r.pack(fill="x", pady=pady)
            ttk.Label(r, text=label, style="Muted.TLabel", width=17).pack(side="left")
            bs = []
            for txt, fn, st in items:
                b = ttk.Button(r, text=txt, command=fn, style=st); b.pack(side="left", padx=(0, 6)); bs.append(b)
            return r, bs
        row, _ = line("Diagnostyka", ((" ▶ Wszystkie testy → raport", self.t_full, "Accent.TButton"), ("Kody błędów", self.t_dtc, "TButton"),
                                      ("Kasuj kody (04)", self.t_clear, "Danger.TButton"), ("Spakuj logi", self.pack_logs, "TButton"),
                                      ("■ Stop", self.stop, "TButton")), (6, 4))
        self.redo_known = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="także znane testy", variable=self.redo_known, command=self._steps_refresh).pack(side="left", padx=6)
        row, _ = line("Osiągi na drodze", (("Moc i moment", lambda: self.t_perf("dyno"), "Accent.TButton"), ("Przyspieszenie 0–100", lambda: self.t_perf("accel"), "TButton"),
                                           ("Wybieg: opory auta", lambda: self.t_perf("coast"), "TButton")))
        ttk.Label(row, text="na zewnątrz [°C]", style="Muted.TLabel").pack(side="left", padx=(6, 4))
        self.amb_var = tk.StringVar(value=str(self.cfg.get("amb_t", ""))); ttk.Entry(row, textvariable=self.amb_var, width=5).pack(side="left")
        row, _ = line("Na postoju", (("Kalibracja: MAP + przepustnica", self.t_tps_cal, "TButton"), ("ELD / alternator", self.t_eld, "TButton"), ("Sondy O2: jałowy + 2500 rpm", self.t_o2_guided, "TButton"),
                                     ("Sonda O2 B1S1", self.t_o2, "TButton")))
        ttk.Label(row, text="czas [s]", style="Muted.TLabel").pack(side="left", padx=(0, 2))
        self.o2_var = tk.StringVar(value=str(self.cfg.get("o2_seconds", 30)))
        ttk.Entry(row, textvariable=self.o2_var, width=5).pack(side="left")
        row, bs = line("Testy do auta (KKL)", (("Trasa protokołem Hondy – stabilność", self.t_honda_trip, "TButton"),
                                              ("Test P3: szybszy OBD2 na KKL", self.t_p3, "TButton")))
        self.adv_btns["KKL"] += bs
        ttk.Label(row, text="czas [min]", style="Muted.TLabel").pack(side="left", padx=(6, 2))
        self.htrip_var = tk.StringVar(value=f"{self.cfg.get('honda_trip_min', 10):g}")
        ttk.Combobox(row, textvariable=self.htrip_var, values=("5", "10", "20", "30"), width=4).pack(side="left")
        _, bs = line("Protokół Hondy", (("Honda przez ELM: wszystkie warianty", self.t_honda_elm, "TButton"), ("Mapa adresów", self.t_map, "TButton"),
                                        ("Most Wi-Fi → Car Scanner", self.t_bridge, "TButton")))
        self.adv_btns["ELM"].append(bs[0]); self.adv_btns["KKL"] += bs[1:]
        self.steps_lf = lf = ttk.LabelFrame(f, text="Kroki 'Wszystkie testy'", padding=8)
        lf.pack(fill="x", pady=(2, 6))
        nrow = (len(self.TEST_STEPS) + 1) // 2
        for i, (key, *_) in enumerate(self.TEST_STEPS):
            lb = tk.Label(lf, text="", bg=BG, fg=FG, font=("Segoe UI", 9), anchor="w", justify="left"); lb._nowrap = True
            lb.grid(row=i % nrow, column=i // nrow, sticky="w", padx=(0, 16), pady=0)
            self.step_lbl[key] = lb
        self.step_state = {}
        self.adv_open = False
        # pojedyncze testy w osobnym oknie - wyniki w karcie Testy zostaja widoczne
        self.adv_win = tk.Toplevel(self.root); self.adv_win.withdraw(); self.adv_win.title("Pojedyncze testy i parametry"); self.adv_win.configure(bg=BG)
        self.adv_win.protocol("WM_DELETE_WINDOW", self._toggle_adv); self.adv_win.resizable(False, False)
        self.adv = ttk.Frame(self.adv_win, padding=10); self.adv.pack(fill="both", expand=True)
        cols = ttk.Frame(self.adv); cols.pack(fill="x", pady=(6, 0))
        colL = ttk.Frame(cols); colL.pack(side="left", fill="both", expand=True, padx=(0, 6))
        colR = ttk.Frame(cols); colR.pack(side="left", fill="both", expand=True)
        _, r = self._section(colL, "Protokół Hondy (KKL)", "Zrzut A → zmiana (A/C, światła, hamulec) → Zrzut B → Różnice",
                             [("Wejście AF → EF", self.t_honda_auto, "TButton"), ("Skan pamięci 00–FF", self.t_mem_scan, "TButton"),
                              ("Benchmark Hondy", self.t_honda_bench, "TButton"),
                              ("Zrzut A", lambda: self.t_snap("A"), "TButton"), ("Zrzut B", lambda: self.t_snap("B"), "TButton"),
                              ("Różnice A → B", self.t_diff, "TButton"),
                              ("Analiza wejścia", self.t_honda_entry, "TButton"), ("Honda vs OBD2", self.t_honda_vs, "TButton"),
                              ("Warianty ramki AF", self.t_af, "TButton"),
                              ("Rozpoznaj ECU", self.t_ecuid, "TButton"), ("Odczyt ręczny", self.t_honda, "TButton"),
                              ("Podsłuch K-line (rozgałęźnik)", self.t_sniff, "TButton")])
        self.adv_btns["KKL"] += r.winfo_children()
        _, r = self._section(colR, "ELM327", "", [("Diagnoza ELM", self.t_elm_diag, "TButton"),
                                                  ("Benchmark ELM", self.t_bench_elm, "TButton"),
                                                  ("Diagnoza ELM + podsłuch KKL", self.t_elm_sniff, "TButton"),
                                                  ("Tryby 21 / 22", self.t_probe21, "TButton"),
                                                  ("Test PP 14 (odstęp bajtów)", self.t_pp14, "TButton")], per_row=2)
        self.adv_btns["ELM"] += r.winfo_children()
        _, r = self._section(colR, "Kabel KKL (OBD2)", "", [("Test kabla (echo)", self.t_echo, "TButton"),
                                                           ("Test ISO 9141-2", self.t_iso, "TButton"),
                                                           ("Benchmark KKL", self.t_bench_kkl, "TButton"),
                                                           ("Skan adresów init", self.t_init_scan, "TButton")], per_row=2)
        self.adv_btns["KKL"] += r.winfo_children()
        self._section(colL, "Oba adaptery", "", [("Obsługiwane PID-y + odczyt", self.t_scan, "TButton"), ("Analiza mapy z CSV…", self.t_map_file, "TButton")], per_row=2)
        hf = ttk.LabelFrame(self.adv, text="Parametry odczytu ręcznego i skanu", padding=8); hf.pack(fill="x", pady=(0, 6))
        self.h_vars = {}
        for i, (key, lab, w) in enumerate((("honda_baud", "baud", 7), ("honda_cmd", "cmd", 4), ("honda_len", "długość", 4),
                                           ("honda_addr", "adresy hex", 14), ("honda_wake", "wake hex (puste = AF/F5)", 26))):
            ttk.Label(hf, text=lab, style="Muted.TLabel").grid(row=0, column=2 * i, padx=(8, 3))
            v = tk.StringVar(value=str(self.cfg[key])); self.h_vars[key] = v
            ttk.Entry(hf, textvariable=v, width=w).grid(row=0, column=2 * i + 1)
        self.h_scan = tk.BooleanVar(value=self.cfg["honda_scan"])
        ttk.Checkbutton(hf, text="skan 00–FF", variable=self.h_scan).grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 0))
        self.h_iso = tk.BooleanVar(value=bool(self.cfg.get("honda_iso", True)))
        ttk.Checkbutton(hf, text="inicjalizacja ISO + ramka AF przed odczytem",
                        variable=self.h_iso).grid(row=1, column=2, columnspan=6, sticky="w", pady=(6, 0))
        ttk.Label(hf, text="zrzuty skanu", style="Muted.TLabel").grid(row=1, column=8, padx=(8, 3), pady=(6, 0))
        self.snap_var = tk.StringVar(value=str(self.cfg.get("mem_snaps", 5)))
        ttk.Entry(hf, textvariable=self.snap_var, width=4).grid(row=1, column=9, sticky="w", pady=(6, 0))
        self.res_bar = bar = ttk.Frame(f); bar.pack(fill="x")
        ttk.Label(bar, text="Wyniki", style="Muted.TLabel").pack(side="left")
        ttk.Button(bar, text="Pojedyncze testy i parametry…", command=self._toggle_adv).pack(side="left", padx=12)
        ttk.Button(bar, text="Zapisz log", command=lambda: self.save_text(self.testbox)).pack(side="right")
        ttk.Button(bar, text="Wyczyść", command=lambda: self._clear_box(self.testbox)).pack(side="right", padx=4)
        box, self.testbox = self._textbox(f, follow=False); box.pack(fill="both", expand=True, pady=(4, 0))
        self.kind_var.trace_add("write", lambda *a: self._steps_refresh())
        self._steps_refresh()

    def _toggle_adv(self):
        self.adv_open = not self.adv_open
        if self.adv_open:
            self.adv_win.deiconify(); self.adv_win.lift()
        else:
            self.adv_win.withdraw()

    def _test_kind(self):
        return self.be.kind if self.be else self.kind_var.get()

    def _step_plan(self, kind, engine, redo=None):
        """Lista (klucz, nazwa, uruchomic?, powod) dla adaptera i stanu silnika."""
        plan = []
        for key, name, ad, eng in self.TEST_STEPS:
            known = self._db_known(key)
            if ad not in ("oba", kind):
                plan.append((key, name, False, f"tylko {ad}"))
            elif known and not (self.redo_known.get() if redo is None else redo):
                plan.append((key, name, False, f"znane z {known['date'][8:]}.{known['date'][5:7]}: {known['val']}" if known["date"] else f"znane: {known['val']}"))
            elif eng == "off" and engine is True:
                plan.append((key, name, False, "tylko przy zgaszonym silniku"))
            elif eng is True and engine is False:
                plan.append((key, name, False, "wymaga pracującego silnika"))
            else:
                plan.append((key, name, True, ""))
        return plan

    def _steps_refresh(self):
        """Kolory krokow bez uruchamiania: szare = nie dla tego adaptera / znane, biale = zostanie wykonane."""
        if not hasattr(self, "step_lbl"):
            return
        kind = self._test_kind()
        self._live_mode_refresh()
        self.tests_hdr.configure(text=f"Adapter: {kind}" + (" (połączony)" if self.be else " (wybrany, niepołączony)"))
        if self.worker and self.worker.is_alive() and self.step_state:
            return
        self.step_state = {}
        for key, name, run, why in self._step_plan(kind, None):
            txt = ("○ " if run else "– ") + name + (f"  ({why})" if why else "")
            self.step_lbl[key].configure(text=txt if len(txt) <= 84 else txt[:83] + "…", fg=FG if run else "#5d626b")
        for k, btns in self.adv_btns.items():
            for b in btns:
                try:
                    b.state(["!disabled"] if k == kind else ["disabled"])
                except Exception:
                    self._ignored("przyciski testów")

    def _step_set(self, key, state, info=""):
        """Wolane z watku testow - przez kolejke do GUI."""
        self.q.put(("step", (key, state, info)))

    def _step_show(self, key, state, info):
        lb = self.step_lbl.get(key)
        if not lb:
            return
        name = next(n for k, n, *_ in self.TEST_STEPS if k == key)
        sym, col = {"run": ("▶", YELLOW), "ok": ("✓", GREEN), "err": ("✗", RED), "skip": ("–", "#5d626b"),
                    "todo": ("○", FG)}[state]
        txt = f"{sym} {name}" + (f"  ({info})" if info else "")
        lb.configure(text=txt if len(txt) <= 84 else txt[:83] + "…", fg=col)     # caly wynik jest w polu Wyniki i w raporcie
        self.step_state[key] = state

    @staticmethod
    def _step_summary(key, lines):
        """Krotkie podsumowanie kroku z linii wyniku (do nawiasu przy zielonym kroku)."""
        import re as _re
        txt = "\n".join(lines)
        def find(p, g=1):
            m = _re.search(p, txt, _re.M | _re.I)
            return m.group(g) if m else None
        if key == "ident":
            parts = [find(r"(ELM327 v[\d.]+)"), find(r"ATRV\s+->\s+([\d.:]+ ?V)"), find(r"ATDP\s+->\s+(.+)$")]
            return " · ".join(p.strip() for p in parts if p)
        if key == "pids":
            m = _re.search(r"^\s+((?:[0-9A-F]{2} ){4,}[0-9A-F]{2})\s*$", txt, _re.M)
            return f"{len(m.group(1).split())} PID-ów: {m.group(1)}" if m else None
        if key == "dtc":
            mil = find(r"MIL=(on|off)"); n = find(r"DTC count=(\d+)")
            rd = len(_re.findall(r"\bgotowy\b", txt)); nrd = len(_re.findall(r"\bNIEGOTOWY\b", txt))   # bylo zawsze 0
            return " · ".join(x for x in (f"MIL {mil}" if mil else None, f"DTC {n}" if n else None,
                                          f"monitory gotowe {rd}/{rd + nrd}" if rd + nrd else None) if x)
        if key == "o2":
            m = _re.search(r"napiecie: min ([\d.]+) V, max ([\d.]+) V", txt)
            cr = find(r"\(([\d.]+) na 10 s\)")
            return (f"{m.group(1)}–{m.group(2)} V" if m else "") + (f" · {cr} przejść/10 s" if cr else "")
        if key == "sens":
            ok = len(_re.findall(r"DZIALA", txt)); n = len(_re.findall(r"^\s*--- ", txt, _re.M))
            return f"{ok}/{n} działa" if n else None
        if key == "tpscal":
            mp = find(r"ODNIESIENIE MAP .*?: (\d+) kPa"); tp = find(r"WYNIK: zamknięta ([\d.]+ %, pełna [\d.]+ %)")
            if not mp and not tp:
                why = "silnik pracuje" if "pominięt" in txt and "silnik pracuje" in txt else "brak wyniku"
                return f"pominięto ({why})"
            return " · ".join(x for x in (f"MAP {mp} kPa" if mp else None, f"TPS {tp}" if tp else "TPS pominięty") if x)
        if key == "mapref":
            v = find(r"ODNIESIENIE MAP .*?: (\d+) kPa"); return f"MAP {v} kPa" if v else "pominięto (silnik pracuje albo brak odczytu)"
        if key == "belm":
            v = find(r"Najszybszy stabilny scenariusz: .*= (\d+ ms)"); return f"{v}/zapytanie" if v else None
        if key == "helm":
            v = find(r"wejście przez ELM: (.+?)  \("); r = find(r"odczyt Hondy w ELM: (\w+)")
            return f"wejście: {v.split(':')[0]} · odczyt: {r}" if v else None
        if key == "hbench":
            v = find(r"Najszybsza stabilna przerwa: (\d+) ms"); e = find(r"przerwa\s+" + (v or r"\d+") + r" ms -> .*?(bledy \d+/\d+ \([^)]*\))")
            return " · ".join(x for x in (f"przerwa {v} ms" if v else None, e) if x) or None
        if key == "ediag":
            pc = "nie" if "NIE zamyka sesji" in txt else "tak"; v = find(r"=> ([\d.]+) ms na bajt")
            st = ("EF widoczne" if "ELM pokazuje EF" in txt else "nierozstrzygnięte (BUS INIT)" if "- NIEROZSTRZYGNIETE" in txt
                  else "prawdopodobnie weszło, brak odpowiedzi" if "prawdopodobnie weszlo" in txt
                  else "brak dowodu wejścia w tryb Hondy" if "brak dowodu wejscia" in txt else "patrz wnioski")
            return st \
                + (f" · {v} ms/bajt" if v else "") + f" · ATPC {pc}"
        if key == "ecuid":
            v = find(r"WYNIK: (najpewniej P2\w|nierozstrzygniete)"); return v
        if key == "haf":
            v = find(r"przyjmuje ramke AF: ([^;\n]+)"); d = "DZIALA" if "bez 5 baud: DZIALA" in txt else "nie"
            return f"odstępy: {v} · bez 5 baud: {d}" if v else None
        if key == "hprobe":
            v = find(r"WYNIK: (.+)$"); return v[:60] if v else None
        if key == "mem":
            m = _re.search(r"bajty zmienne .*: (\d+), stale: (\d+)", txt)
            return f"zmienne {m.group(1)}, stałe {m.group(2)}" if m else find(r"(brak wejscia.*)$")
        m = [l.strip() for l in lines if _re.search(r"WNIOSEK|WYNIK|DZIALA|OK\b", l)]
        return m[-1][:70] if m else None

    def _build_live(self):
        f = self.tabs["Live"]
        btns = ttk.Frame(f); btns.pack(fill="x", pady=(0, 6))
        ttk.Button(btns, text="▶ Start", style="Accent.TButton", command=self.live_start).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="■ Stop", command=self.stop).pack(side="left")
        ttk.Button(btns, text="Znacznik (spacja / M)", command=self.add_marker).pack(side="left", padx=6)
        ttk.Button(btns, text="Reset min/max", command=lambda: self.live_minmax.clear()).pack(side="left")
        self.csv_var = tk.BooleanVar(value=self.cfg["csv"])
        ttk.Checkbutton(btns, text="zapis CSV", variable=self.csv_var).pack(side="left", padx=12)
        self.live_mode_lbl = ttk.Label(btns, text="", style="Muted.TLabel"); self.live_mode_lbl._nowrap = True; self.live_mode_lbl.pack(side="right")
        row = ttk.Frame(f); row.pack(fill="x")
        ttk.Label(row, text="Profil").pack(side="left", padx=(0, 6))
        m = self.cfg.get("live_mode", "profile")
        self.live_mode_var = tk.StringVar(value=m if m in ("profile", "fast3", "all") else "profile")
        self.live_prof_cb = ttk.Combobox(row, width=26, state="readonly"); self.live_prof_cb.pack(side="left", padx=(0, 8))
        self.live_prof_cb.bind("<<ComboboxSelected>>", lambda e: self._live_prof_pick())
        ttk.Button(row, text="Własny profil…", command=self.profile_edit).pack(side="left", padx=(0, 6))
        ttk.Button(row, text="Ustaw to w Car Scannerze", command=self.cs_setup).pack(side="left", padx=(0, 12))
        self.fast3_fr = ttk.Frame(row); self.fast3 = []
        for i in range(3):
            c = ttk.Combobox(self.fast3_fr, width=11, state="readonly"); c.pack(side="left", padx=(0, 6)); self.fast3.append(c)
        self.fast3_lbl = ttk.Label(self.fast3_fr, text="nic więcej nie jest czytane", style="Muted.TLabel"); self.fast3_lbl.pack(side="left")
        self.pids_fr = ttk.Frame(row)
        self.fast_var = tk.StringVar(value=self.cfg["fast"]); self.slow_var = tk.StringVar(value=self.cfg["slow"])
        self.every_var = tk.StringVar(value=str(self.cfg["slow_every"]))
        for lab, var, w in (("szybkie PID", self.fast_var, 14), ("wolne PID", self.slow_var, 14), ("1 wolny co N cykli", self.every_var, 3)):
            ttk.Label(self.pids_fr, text=lab, style="Muted.TLabel").pack(side="left", padx=(0, 4))
            ttk.Entry(self.pids_fr, textvariable=var, width=w).pack(side="left", padx=(0, 10))
        self.b1s2_var = tk.BooleanVar(value=bool(self.cfg.get("b1s2", False)))
        ttk.Checkbutton(self.pids_fr, text="sonda B1S2", variable=self.b1s2_var, command=self._b1s2_changed).pack(side="left")
        self.live_prof_lbl = ttk.Label(f, text="", style="Muted.TLabel"); self.live_prof_lbl._wrap = True; self.live_prof_lbl.pack(anchor="w", pady=(4, 0))
        self.alarm_lbl = tk.Label(f, text="", bg=BG, fg="#ffffff", font=("Segoe UI Semibold", 12), anchor="w", padx=8); self.alarm_lbl.pack(fill="x")
        self.tiles_fr = ttk.Frame(f); self.tiles_fr.pack(fill="x", pady=(8, 4))
        self.stats_lbl = ttk.Label(f, text="Kliknij kafelek, żeby dodać go do wykresu albo usunąć. Moc, moment i spalanie: szacunek z MAP (wzory w Ustawieniach).",
                                   style="Muted.TLabel"); self.stats_lbl._wrap = True; self.stats_lbl.pack(anchor="w")
        self.flags_lbl = ttk.Label(f, text="", style="Muted.TLabel"); self.flags_lbl._wrap = True
        self.flags_lbl.pack(anchor="w")
        crow = ttk.Frame(f); crow.pack(fill="x", pady=(6, 4))
        ttk.Label(crow, text="Wykres").pack(side="left", padx=(0, 6)); self.chart_cbs = []
        for i in range(4):
            tk.Frame(crow, bg=SER[i], width=10, height=10).pack(side="left", padx=(4, 3))
            c = ttk.Combobox(crow, width=10, state="readonly", values=["—"]); c.set((self.cfg.get("live_series") or ["—"] * 4)[i]); c.pack(side="left", padx=(0, 4))
            c.bind("<<ComboboxSelected>>", lambda e: self._chart_changed()); self.chart_cbs.append(c)
        ttk.Label(crow, text="układ", style="Muted.TLabel").pack(side="left", padx=(12, 4))
        self.layout_cb = ttk.Combobox(crow, width=9, state="readonly", values=["osobno", "razem", "X–Y"]); self.layout_cb.set(self.cfg.get("live_layout", "osobno"))
        self.layout_cb.pack(side="left"); self.layout_cb.bind("<<ComboboxSelected>>", lambda e: self._chart_changed())
        ttk.Label(crow, text="czas", style="Muted.TLabel").pack(side="left", padx=(12, 4))
        self.win_cb = ttk.Combobox(crow, width=7, state="readonly", values=list(self.LIVE_WIN)); self.win_cb.set(self.cfg.get("live_win", "1 min"))
        self.win_cb.pack(side="left"); self.win_cb.bind("<<ComboboxSelected>>", lambda e: self._chart_changed())
        self.pause_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(crow, text="zatrzymaj obraz", variable=self.pause_var).pack(side="left", padx=12)
        self.canvas = tk.Canvas(f, bg="#0f1013", height=240, highlightthickness=0); self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw_chart())
        self.live_on = False; self.live_rate = {}; self.live_target = {}; self.alm = {}; self._alm_since = {}; self._alm_on = set(); self._prof_applied = None
        self._live_kind = None; self._profiles_refresh(); self._live_mode_refresh()

    LIVE_WIN = {"15 s": 15, "30 s": 30, "1 min": 60, "2 min": 120, "5 min": 300, "całość": 1e9}

    # ================================================================ 5.14: profile odczytu (Live i Trasa), alarmy
    def _live_link_mode(self, kind=None):
        return "ELM" if (kind or self._test_kind()) == "ELM" else "HONDA"

    def _pause_ms(self):
        return float(self.cfg.get("honda_pause_ms", 20))

    @staticmethod
    def _sig_tile(s, kind):
        """Nazwa kafelka sygnalu: jak PID (ELM) albo jak w protokole Hondy (KKL)."""
        _, pid, hn = T.SIGNALS[s]
        return hn if kind == "KKL" or pid is None else K.pid_name(pid)

    def _profiles_refresh(self):
        """Listy profili w Live i Trasie (po starcie i po zapisie wlasnego profilu)."""
        ps = T.all_profiles(self.cfg); mode = self.live_mode_var.get()
        if self.cfg.get("live_profile") not in ps:
            self.cfg["live_profile"] = "Jazda"
        self.live_prof_cb.configure(values=list(ps) + [LIVE_FAST, LIVE_ADV])
        self.live_prof_cb.set({"fast3": LIVE_FAST, "all": LIVE_ADV}.get(mode, self.cfg["live_profile"]))
        if hasattr(self, "trip_prof_cb"):
            if self.cfg.get("trip_profile") not in list(ps) + [T.PROF_AUTO]:
                self.cfg["trip_profile"] = "Jazda"
            self.trip_prof_cb.configure(values=list(ps) + [T.PROF_AUTO]); self.trip_prof_cb.set(self.cfg["trip_profile"]); self._trip_prof_label()

    def _live_prof_pick(self):
        x = self.live_prof_cb.get(); self.live_mode_var.set({LIVE_FAST: "fast3", LIVE_ADV: "all"}.get(x, "profile"))
        if self.live_mode_var.get() == "profile":
            self.cfg["live_profile"] = x; self._prof_apply()
        self.cfg["live_mode"] = self.live_mode_var.get(); self.save_cfg(); self._live_mode_refresh()
        if self.live_on:
            self.status.configure(text="Profil zmieni się po kliknięciu Stop i Start.")

    def _prof_apply(self):
        """Profil -> serie wykresu, uklad i okno czasu."""
        p = T.all_profiles(self.cfg).get(self.cfg.get("live_profile"))
        if not p:
            return
        kind = self._test_kind(); ns = [self._sig_tile(s, kind) for s in p["chart"]]
        for c, n in zip(self.chart_cbs, ns + ["—"] * 4):
            c.set(n)
        self.layout_cb.set(p["layout"]); self.win_cb.set(p["win"] if p["win"] in self.LIVE_WIN else "2 min")
        self._prof_applied = (self.cfg["live_profile"], kind); self._chart_changed()

    def _live_prof_label(self):
        m = self.live_mode_var.get(); ps = T.all_profiles(self.cfg); p = ps.get(self.cfg.get("live_profile"))
        if m == "profile" and p:
            txt = f"{p['use'][:1].upper() + p['use'][1:]}. Przewidywane odstępy: {T.forecast_text(p, self._live_link_mode(), self._pause_ms())}"
        elif m == "fast3":
            txt = "Czytane są tylko wybrane wartości, bez alarmów."
        else:
            txt = "Własna lista danych (kody PID szesnastkowo). Zwykle wystarcza profil." if self._test_kind() == "ELM" else "Wszystkie bloki Hondy z Ustawień."
        self.live_prof_lbl.configure(text=txt)

    def profile_edit(self):
        """Okno wlasnego profilu: sygnaly glowne / towarzyszace, towarzysze dolaczani sami, przewidywane odstepy od razu."""
        ps = T.all_profiles(self.cfg); base = self.cfg.get("live_profile", "Jazda"); own = self.cfg.setdefault("profiles", {})
        win = tk.Toplevel(self.root); win.title("Własny profil odczytu"); win.configure(bg=BG); win.transient(self.root)
        fr = ttk.Frame(win, padding=12); fr.pack(fill="both", expand=True)
        ttk.Label(fr, text="Nazwa").grid(row=0, column=0, sticky="w")
        name = tk.StringVar(value=base if base in own else f"{base} (własny)"); ttk.Entry(fr, textvariable=name, width=30).grid(row=0, column=1, columnspan=2, sticky="w", pady=4)
        ttk.Label(fr, text="Dodaj grupę").grid(row=1, column=0, sticky="w")
        grp = {T.SIGNALS[s][0]: ((s,), c) for s, c in T.COMPANIONS.items()}; grp.update(T.GROUPS)
        gcb = ttk.Combobox(fr, values=list(grp), width=18, state="readonly"); gcb.grid(row=1, column=1, sticky="w", pady=4)
        ttk.Label(fr, text="Główne są czytane w każdym cyklu, towarzyszące po jednym na cykl. Wybranie głównego dołącza jego towarzyszy.",
                  style="Muted.TLabel", wraplength=560, justify="left").grid(row=2, column=0, columnspan=4, sticky="w", pady=(0, 6))
        opts = ("—", "główny", "towarzyszący"); vs = {}; p0 = ps.get(base) or T.PROFILES["Jazda"]
        lab = ttk.Label(fr, text="", style="Muted.TLabel", wraplength=560, justify="left")
        msg = ttk.Label(fr, text="", foreground=RED, wraplength=560, justify="left")
        def cur():
            return {"main": [s for s in vs if vs[s].get() == "główny"], "side": [s for s in vs if vs[s].get() == "towarzyszący"]}
        def show():
            p = T.clean_profile(cur())
            lab.configure(text="Wybierz co najmniej jeden główny sygnał." if not p else
                          f"ELM327: {T.forecast_text(p, 'ELM') or '–'}\nKKL (Live): {T.forecast_text(p, 'HONDA', self._pause_ms()) or '–'}")
        def add(sigs, side=()):
            for s in sigs:
                vs[s].set("główny")
            for s in T.with_companions(sigs, side):
                if vs[s].get() == "—":
                    vs[s].set("towarzyszący")
            show()
        for i, (s, (lb, _, _)) in enumerate(T.SIGNALS.items()):
            vs[s] = tk.StringVar(value="główny" if s in p0["main"] else "towarzyszący" if s in p0["side"] else "—")
            ttk.Label(fr, text=lb).grid(row=3 + i // 2, column=i % 2 * 2, sticky="w", padx=(0 if i % 2 == 0 else 16, 6), pady=2)
            c = ttk.Combobox(fr, textvariable=vs[s], values=opts, width=13, state="readonly"); c.grid(row=3 + i // 2, column=i % 2 * 2 + 1, sticky="w")
            c.bind("<<ComboboxSelected>>", lambda e, s=s: add((s,)) if vs[s].get() == "główny" else show())
        gcb.bind("<<ComboboxSelected>>", lambda e: add(*grp[gcb.get()]))
        r0 = 3 + (len(T.SIGNALS) + 1) // 2; lab.grid(row=r0, column=0, columnspan=4, sticky="w", pady=(8, 0)); msg.grid(row=r0 + 1, column=0, columnspan=4, sticky="w")
        def save():
            n = name.get().strip(); p = cur()
            if not n or n in T.PROFILES or n in (T.PROF_AUTO, LIVE_FAST, LIVE_ADV):
                msg.configure(text="Podaj inną nazwę – ta jest pusta albo należy do wbudowanego profilu."); return
            if not any(T.SIGNALS[s][1] is not None for s in p["main"]):
                msg.configure(text="Wybierz co najmniej jeden główny sygnał z silnika, np. RPM."); return
            own[n] = p; self.cfg["live_profile"] = n; self.live_mode_var.set("profile"); self.cfg["live_mode"] = "profile"
            self.save_cfg(); self._profiles_refresh(); self._prof_apply(); self._live_mode_refresh(); win.destroy()
            self.status.configure(text=f"Zapisano profil „{n}”. Jest na liście w Live i Trasie.")
        def delete():
            n = name.get().strip()
            if n not in own:
                msg.configure(text="Usunąć można tylko własny profil."); return
            del own[n]; self.save_cfg(); self._profiles_refresh(); self._live_mode_refresh(); win.destroy()
        b = ttk.Frame(fr); b.grid(row=r0 + 2, column=0, columnspan=4, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Zapisz", style="Accent.TButton", command=save).pack(side="right")
        ttk.Button(b, text="Anuluj", command=win.destroy).pack(side="right", padx=6)
        ttk.Button(b, text="Usuń", command=delete).pack(side="right")
        show(); self._prof_win = win

    def _cs_text(self, p):
        """Instrukcja ustawienia profilu w Car Scannerze (nazwy czujnikow jak w wersji angielskiej)."""
        nm = lambda s: CS.VOLT if s == "volt" else T.FUELSYS[0] if s == "loop" else CS.CS_NAMES[T.SIGNALS[s][1]][0] if T.SIGNALS[s][1] in CS.CS_NAMES else None
        sig = [n for n in (nm(s) for s in list(p["main"]) + list(p["side"])) if n]; first, rest = sig[:4], sig[4:]; c = lambda x: f"{x:.1f}".replace(".", ",")
        L = ["1. W Car Scannerze utwórz nowy ekran z 4 wskaźnikami:"] + [f"   • {n}" for n in first]
        L += ["2. Zostań na tym ekranie przez całą jazdę. Aplikacja nagrywa tylko czujniki widoczne na ekranie.",
              "3. Po jeździe wyeksportuj nagranie jako CSV #1.", "",
              f"Każdy dodatkowy czujnik wydłuża cykl o ok. 0,23 s: przy {len(first)} czujnikach każdy jest czytany co ok. {c(0.23 * len(first))} s"
              + (f", przy {len(sig)} co ok. {c(0.23 * len(sig))} s." if rest else ".")]
        if rest:
            L += ["", "Pominięte, dodaj tylko w razie potrzeby: " + ", ".join(rest) + "."]
        return "\n".join(L)

    def cs_setup(self):
        p = T.all_profiles(self.cfg).get(self.cfg.get("live_profile")) or T.PROFILES["Jazda"]; txt = self._cs_text(p)
        win = tk.Toplevel(self.root); win.title("Ustaw to w Car Scannerze"); win.configure(bg=BG); win.transient(self.root)
        fr = ttk.Frame(win, padding=14); fr.pack(fill="both", expand=True)
        ttk.Label(fr, text=f"Profil: {self.cfg.get('live_profile')}", font=("Segoe UI Semibold", 11)).pack(anchor="w")
        ttk.Label(fr, text=txt, wraplength=560, justify="left").pack(anchor="w", pady=8)
        b = ttk.Frame(fr); b.pack(fill="x")
        ttk.Button(b, text="Zamknij", command=win.destroy).pack(side="right")
        def copy():
            self.root.clipboard_clear(); self.root.clipboard_append(txt); self.status.configure(text="Skopiowano instrukcję.")
        ttk.Button(b, text="Kopiuj", command=copy).pack(side="right", padx=6); self._cs_win = win

    def _alm_put(self, **kw):
        """Watek Live -> wartosci do alarmow (z czasem odczytu)."""
        now = time.monotonic()
        with self.live_lock:
            for k, v in kw.items():
                if v is not None:
                    if k == "dtc" and "dtc0" not in self.alm:
                        self.alm["dtc0"] = (v, now)
                    self.alm[k] = (v, now)

    ALM_AGE = {"rpm": 10.0, "tft": 15.0, "ect": 60.0, "volt": 60.0}

    def _update_alarms(self):
        """Pasek alarmu, kolor i dzwiek. Dziala tylko w trakcie Live."""
        now = time.monotonic()
        with self.live_lock:
            v = {k: x for k, (x, t) in self.alm.items() if now - t <= self.ALM_AGE.get(k, 1e9)} if self.live_on else {}
        cur = {k: (txt, hold) for k, txt, hold in T.alarms(v, self.cfg)}
        self._alm_since = {k: self._alm_since.get(k, now) for k in cur}
        on = {k for k, (_, hold) in cur.items() if now - self._alm_since[k] >= hold}
        for k in on - self._alm_on:
            self._log(f"! ALARM: {cur[k][0]}", force=True); self._beep()
        self._alm_on = on; txt = "   ·   ".join("⚠ " + cur[k][0] for k in cur if k in on)
        if txt != self.alarm_lbl.cget("text"):
            self.alarm_lbl.configure(text=txt, bg=RED if txt else BG)

    def _beep(self):
        if not self.cfg.get("al_sound", True):
            return
        def play():
            try:
                import winsound
                for f_ in (1200, 900, 1200):
                    winsound.Beep(f_, 250)
            except (ImportError, RuntimeError):
                pass
        if sys.platform.startswith("win"):
            threading.Thread(target=play, daemon=True).start()
        else:
            self.root.bell()

    def _live_begin(self, targets):
        """Start Live: docelowe odstepy kafelkow i czyste alarmy."""
        with self.live_lock:
            self.live_target = dict(targets); self.live_rate = {}; self.alm = {}
        self._alm_since = {}; self._alm_on = set(); self.live_on = True

    def _live_names(self, kind):
        """Nazwy do wyboru w trybie szybkim: {nazwa: PID} dla ELM, {nazwa: adres} dla KKL."""
        if kind == "ELM":                                 # 5.9: kazdy PID z danymi, ktory podaje ECU (0100 z 27.12 albo 'Wykryj z ECU')
            sup = getattr(self, "sens_sup", None) or LIVE_ELM_PIDS
            return {K.pid_name(p): p for p in LIVE_ELM_PIDS if p in sup}
        return {v[0]: a for a, v in sorted(K.HONDA_SENSORS.items())}

    def _chart_changed(self):
        self.cfg["live_series"] = [c.get() for c in self.chart_cbs]; self.cfg["live_layout"] = self.layout_cb.get(); self.cfg["live_win"] = self.win_cb.get()
        self._draw_chart(True)

    def _tile_click(self, n):
        """Klik w kafelek: dodaje serie do pierwszego wolnego miejsca wykresu albo ja usuwa."""
        cur = [c.get() for c in self.chart_cbs]
        if n in cur:
            self.chart_cbs[cur.index(n)].set("—")
        else:
            i = next((i for i, x in enumerate(cur) if x == "—" or x not in self.tiles), 3); self.chart_cbs[i].set(n)
        self._chart_changed()

    def _live_mode_refresh(self):
        if not hasattr(self, "live_mode_lbl"):
            return
        kind = self._test_kind(); fast = self.live_mode_var.get() == "fast3"
        self.live_mode_lbl.configure(text=("ELM327 → OBD2" if kind == "ELM" else "KKL → protokół Hondy") + (" · połączony" if self.be else " · niepołączony"))
        for w in (self.fast3_fr, self.pids_fr):
            w.pack_forget()
        if fast:
            self.fast3_fr.pack(side="left")
        elif kind == "ELM" and self.live_mode_var.get() == "all":
            self.pids_fr.pack(side="left")
        self.live_prof_cb.set({"fast3": LIVE_FAST, "all": LIVE_ADV}.get(self.live_mode_var.get(), self.cfg.get("live_profile", "Jazda")))
        self._live_prof_label()
        if hasattr(self, "trip_prof_cb"):
            self._trip_prof_label()
        if self._live_kind != kind:
            self._live_kind = kind; names = list(self._live_names(kind)); sel = self.cfg.get("live3_" + kind) or []
            for i, c in enumerate(self.fast3):
                c.configure(values=["—"] + names); c.set(sel[i] if i < len(sel) and sel[i] in names else "—")

    def _b1s2_changed(self):
        self.cfg["b1s2"] = bool(self.b1s2_var.get()); self.save_cfg()
        self.status.configure(text="Sonda B1S2: " + ("częstszy odczyt" if self.cfg["b1s2"] else "zwykły odczyt") + " od następnego startu Live albo Trasy.")

    ELM_HELP = ("ATSP3 = ISO 9141-2 (jedyny protokół tego ECU). ATAT: 0 stałe czekanie, 1 adaptacyjne, 2 krótsze. ATST hh = maks. czekanie hh × 4 ms. "
                "ATSH = nagłówek, ATTA = adres testera, ATSI = osobna inicjalizacja, ATBI = bez inicjalizacji, ATPC = zamknij sesję.")
    KKL_HELP = "Inicjalizacja 'break' działa z CH340. 'Bajty 0x00' tylko dla kabli, które nie obsługują break."

    def _scroll_frame(self, parent):
        """przewijana zawartosc zakladki (kolko myszy nad zakladka)."""
        cv = tk.Canvas(parent, bg=BG, highlightthickness=0); sb = ttk.Scrollbar(parent, orient="vertical", command=cv.yview)
        inner = ttk.Frame(cv); win = cv.create_window(0, 0, window=inner, anchor="nw")
        cv.configure(yscrollcommand=sb.set)
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        cv.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        def wheel(e):
            try:
                if str(e.widget).startswith(str(cv)):
                    cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")
            except tk.TclError:
                pass
        self.root.bind_all("<MouseWheel>", wheel, add="+")
        return inner

    # 5.15: grupy ustawien. Pole: (klucz, nazwa, do czego sluzy i skad wartosc, rodzaj). Rodzaj: None = pole tekstowe,
    # krotka = lista, "check" = przelacznik, "ecu" / "engine" = lista z opisami, "file" = plik CSV.
    SETTINGS = (
        ("Auto", "Dane do mocy, oporów i przeliczeń.", (
            ("engine", "Silnik", "Tabela napełniania (VE) i moc katalogowa.", "engine"),
            ("ecu_profile", "Komputer silnika (ECU)", "Mapa adresów protokołu Hondy. „auto” bierze wynik testu „Rozpoznaj ECU”, bez niego P2E.", "ecu"),
            ("car_mass", "Masa z kierowcą [kg]", "Wchodzi wprost do mocy: 40 kg to ok. 3 %. WNIOSEK z danych USA (1052 kg) + 90 kg kierowca.", None),
            ("tyre", "Opony", "Obwód koła do przełożeń całkowitych. 185/60R14 = 1,815 m.", TYRES),
            ("car_cda", "Opór powietrza Cd·A [m²]", "Opory przy pomiarze mocy. HIPOTEZA, dopóki nie zmierzy go test „Wybieg”.", None),
            ("car_crr", "Opór toczenia Crr", "Opory przy pomiarze mocy. HIPOTEZA, dopóki nie zmierzy go test „Wybieg”.", None),
            ("drive_loss", "Straty napędu [%]", "Różnica między mocą silnika i mocą na kołach. HIPOTEZA: zwykle 11–15 %.", None),
            ("tps_min", "Przepustnica zamknięta [%]", "Odczyt PID 0111 przy puszczonym gazie. POMIAR 28.12; zapisuje go kalibracja w Testach.", None),
            ("tps_max", "Przepustnica pełna [%]", "Odczyt PID 0111 przy gazie w podłodze. POMIAR 28.12; zapisuje go kalibracja w Testach.", None),
            ("map_ref", "MAP odniesienia [kPa]", "Ciśnienie atmosferyczne z ostatniego odczytu przy zgaszonym silniku. Bez odczytu 101,3.", None))),
        ("Adaptery", "Zmieniaj tylko wtedy, gdy adapter nie łączy się albo gubi odpowiedzi.", (
            ("elm_baud", "ELM: prędkość portu [baud]", "Dla ELM na USB. Bluetooth jej nie używa.", BAUDS),
            ("elm_proto", "ELM: protokół ATSP", "3 = ISO 9141-2, jedyny protokół tego ECU. POMIAR.", None),
            ("elm_extra", "ELM: komendy po starcie", "Rozdziel średnikiem. ATAT0;ATST16 działa tak jak w Car Scannerze. POMIAR.", None),
            ("elm_rc", "ELM: liczba odpowiedzi w zapytaniu (010C1)", "Skraca czekanie na koniec odpowiedzi. POMIAR.", "check"),
            ("preset_delay_ms", "ELM: odstęp między komendami presetu [ms]", "Dotyczy tylko karty Terminal.", None),
            ("p4_ms", "KKL: odstęp między bajtami P4 [ms]", "2 ms działa bez błędów. POMIAR 27.12.", None),
            ("gap_ms", "KKL: cisza kończąca odpowiedź [ms]", "60 ms działa, 40 ms daje połowę błędów. POMIAR 27.12.", None),
            ("init_method", "KKL: sposób inicjalizacji", "„break” działa z CH340. „bytes” tylko dla kabli bez obsługi break.", ("break", "bytes")),
            ("kkl_len_end", "KKL: koniec ramki po długości", "Szybszy odczyt; włącz po udanym „Test P3”. HIPOTEZA.", "check"),
            ("kkl_p3_ms", "KKL: przerwa P3 przy końcu po długości [ms]", "Używana tylko z opcją powyżej. HIPOTEZA: 55 ms.", None),
            ("sniff_port", "Port do podsłuchu", "Drugi kabel KKL przy teście z rozgałęźnikiem.", None),
            ("bridge_port", "Port mostu Wi-Fi", "Numer portu dla Car Scannera, zwykle 35000.", None))),
        ("Trasa i Live", "Co czytać i jak często wybierasz profilem w kartach Trasa i Live.", (
            ("alt_hi", "Ładowanie HI od [V]", "Od tego napięcia alternator ładuje normalnie. POMIAR: 13,5–14,3 V.", None),
            ("alt_lo", "Ładowanie LO poniżej [V]", "Tryb oszczędny alternatora (ELD).", None))),
        ("Moc i spalanie", "Szacunki liczone z MAP, obrotów i temperatury powietrza.", (
            ("inj_ccmin", "Wtryskiwacze [cm³/min]", "Do wypełnienia wtrysku (IDC). HIPOTEZA: 190 dla D16Y7.", None),
            ("ve_scale", "Skala napełniania VE ×", "Mnoży moc z MAP i spalanie. Program zaproponuje wartość po parze przejazdów z oceną A.", None),
            ("fuel_corr", "Korekta spalania ×", "Litry z dystrybutora ÷ litry z programu. Ustaw po tankowaniu.", None),
            ("amb_t", "Temperatura na zewnątrz [°C]", "Do mocy skorygowanej SAE J1349. Puste pole = bez korekty.", None))),
        ("Alarmy", "Ostrzeżenia w Live i Trasie. Nowy kod i kontrolka silnika są zgłaszane zawsze.", (
            ("al_ect", "Ciecz powyżej [°C]", "Normalnie 78–83 °C. POMIAR 28.12.", None),
            ("al_volt", "Napięcie przy pracy poniżej [V]", "Normalnie 13,5–14,3 V. POMIAR.", None),
            ("al_tft", "Korekta paliwa (TFT) poza ± [%]", "Normalnie +6…+10 %. POMIAR.", None),
            ("al_sound", "Dźwięk alarmu", "Sygnał Windows przy każdym nowym alarmie.", "check"))),
        ("Baza auta", "Ustalenia z testów. „Wszystkie testy” pomija to, co już jest w bazie.", ()),
        ("Zaawansowane", "Protokół Hondy i symulator.", (
            ("honda_pause_ms", "Honda: przerwa między blokami [ms]", "20 ms działa bez błędów. POMIAR 27.12.", None),
            ("honda_blocks", "Honda: bloki Live (adres:ile)", "Najwyżej 16 bajtów w jednym bloku. POMIAR.", None),
            ("honda_slow_blocks", "Honda: bloki co 4. cykl", "Wartości wolne, np. temperatury.", None),
            ("honda_raw", "Honda: surowe bajty do CSV", "Adresy szesnastkowo, po przecinku.", None),
            ("honda_ign_off", "Zapłon Hondy: przesunięcie", "Wzór (bajt − przesunięcie) ÷ dzielnik. HIPOTEZA; sprawdza „Honda vs OBD2”.", None),
            ("honda_ign_div", "Zapłon Hondy: dzielnik", "Jak wyżej. HIPOTEZA.", None),
            ("honda_iacv", "Zawór biegu jałowego (IACV): adres", "28 = wyjście, 29 = wartość zadana. HIPOTEZA.", ("28", "29")),
            ("honda_fast", "Szybkie wejście w tryb Hondy", "Włącza się samo, gdy potwierdzi je test „Warianty ramki AF”.", "check"),
            ("sim_warm", "Symulator: rozgrzany silnik", "Bez tego silnik startuje zimny i dochodzi do 80 °C po 7 minutach.", "check"),
            ("sim_fault", "Symulator: symuluj błąd", "Kontrolka silnika i kod P0133 od następnego połączenia.", "check"),
            ("sim_engine_off_s", "Symulator: silnik zgaszony przez [s]", "Do ćwiczenia kalibracji i startu Dojazdu bez auta.", None),
            ("sim_log", "Symulator: odtwórz log CSV", "Dane z tego pliku zamiast jazdy. Puste pole = zwykła symulacja.", "file"))),
    )
    ECU_OPTS = ("auto (rozpoznaj)", "P2E (bez VTEC)", "P2P (VTEC)")

    def _build_settings(self):
        tab = self.tabs["Ustawienia"]; self.set_vars = {}; self.set_pages = {}; self.set_page = tk.StringVar(value="Auto")
        nav = ttk.Frame(tab); nav.pack(side="left", fill="y", padx=(0, 14))
        for name, *_ in self.SETTINGS:
            ttk.Radiobutton(nav, text=name, value=name, variable=self.set_page, style="Nav.TRadiobutton", command=self._set_show, width=16).pack(fill="x", pady=1)
        ttk.Button(nav, text="Zapisz ustawienia", style="Accent.TButton", command=self.save_settings).pack(fill="x", pady=(16, 0))
        self.eng_opts = {v["label"]: k for k, v in P.ENGINES.items()}
        for name, intro, rows in self.SETTINGS:
            page = ttk.Frame(tab); self.set_pages[name] = page
            head = ttk.Frame(page); head.pack(fill="x", pady=(0, 8))
            ttk.Label(head, text=name, font=("Segoe UI Semibold", 16)).pack(anchor="w")
            lb = ttk.Label(head, text=intro, style="Muted.TLabel"); lb._wrap = True; lb.pack(anchor="w")
            if name == "Baza auta":
                self._build_db(page); continue
            box = ttk.Frame(page); box.pack(fill="both", expand=True); f = self._scroll_frame(box)
            for row in rows:
                self._set_row(f, *row)
            if name == "Trasa i Live":
                r = ttk.Frame(f); r.pack(anchor="w", pady=8)
                ttk.Button(r, text="Ustawienia Dojazdu…", command=self.commute_settings).pack(side="left")
                ttk.Button(r, text="Edytuj profile odczytu…", command=self.profile_edit).pack(side="left", padx=8)
        self._set_show()

    def _set_row(self, parent, key, name, hint, kind):
        """Jedno pole: nazwa i opis po lewej, wartosc po prawej."""
        c = ttk.Frame(parent, style="Card.TFrame", padding=(14, 9)); c.pack(fill="x", pady=(0, 4), padx=(0, 8)); c.columnconfigure(0, weight=1)
        ttk.Label(c, text=name, style="Card.TLabel").grid(row=0, column=0, sticky="w")
        lb = ttk.Label(c, text=hint, style="CardMuted.TLabel", wraplength=560, justify="left"); lb.grid(row=1, column=0, sticky="w"); x = self.cfg.get(key, DEFAULT_CFG[key])
        if kind == "check":
            v = tk.BooleanVar(value=bool(x)); w = ttk.Checkbutton(c, text="włączone", variable=v, style="Card.TCheckbutton")
        elif kind == "engine":
            v = self.eng_var = tk.StringVar(value=P.ENGINES[P.ENGINE]["label"]); w = ttk.Combobox(c, textvariable=v, values=list(self.eng_opts), width=36, state="readonly")
        elif kind == "ecu":
            v = self.ecu_var = tk.StringVar(value=next((o for o in self.ECU_OPTS if o.upper().startswith(str(x).upper())), self.ECU_OPTS[0]))
            w = ttk.Combobox(c, textvariable=v, values=self.ECU_OPTS, width=18, state="readonly")
            self.ecu_det_lbl = ttk.Label(c, text=self._ecu_det_txt(), style="CardMuted.TLabel"); self.ecu_det_lbl.grid(row=0, column=1, rowspan=2, sticky="e", padx=10)
        else:
            v = tk.StringVar(value=f"{x:g}" if isinstance(x, float) else str(x))
            if isinstance(kind, tuple):
                w = ttk.Combobox(c, textvariable=v, values=list(kind) + ([v.get()] if v.get() not in kind else []), width=12, state="readonly")
            else:
                w = ttk.Entry(c, textvariable=v, width=30 if kind == "file" or key in ("elm_extra", "honda_blocks", "honda_slow_blocks", "honda_raw") else 12)
            if kind == "file":
                ttk.Button(c, text="Wybierz…", command=lambda: v.set(filedialog.askopenfilename(initialdir=LOG_DIR, filetypes=[("CSV", "*.csv")]) or v.get())).grid(row=0, column=1, rowspan=2, padx=8)
        w.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0)); self.set_vars[key] = v

    def _set_show(self):
        for n, p in self.set_pages.items():
            p.pack_forget()
        self.set_pages[self.set_page.get()].pack(side="left", fill="both", expand=True)

    # ---------------------------------------------------------------- baza auta: lista, usuwanie, przywracanie
    def _build_db(self, page):
        bar = ttk.Frame(page); bar.pack(side="bottom", fill="x", pady=(8, 0))
        for txt, fn, st in (("Usuń wpis", self._db_del, "TButton"), ("Wyczyść bazę", self._db_clear, "Danger.TButton"), ("Przywróć startową", self._db_reset, "TButton"),
                            ("Przełożenia z otwartego logu", self._db_gears, "TButton"), ("Kopiuj bazę i ustawienia", self.copy_db, "TButton")):
            ttk.Button(bar, text=txt, command=fn, style=st).pack(side="left", padx=(0, 6))
        self.db_lbl = ttk.Label(page, text="Kliknij wpis, żeby zobaczyć całość.", style="Muted.TLabel", justify="left"); self.db_lbl._wrap = True
        self.db_lbl.pack(side="bottom", fill="x", pady=(8, 0))
        fr = ttk.Frame(page); fr.pack(fill="both", expand=True)
        t = self.db_tree = ttk.Treeview(fr, columns=("kind", "val", "date"), selectmode="browse")
        for c, n, w, s in (("#0", "Temat", 180, False), ("kind", "Rodzaj", 90, False), ("val", "Ustalenie", 460, True), ("date", "Data", 90, False)):
            t.heading(c, text=n, anchor="w"); t.column(c, width=w, stretch=s, anchor="w")
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview); t.configure(yscrollcommand=sb.set)
        t.pack(side="left", fill="both", expand=True); sb.pack(side="left", fill="y")
        t.bind("<<TreeviewSelect>>", lambda e: self._db_show()); self._db_fill()

    def _db_fill(self):
        t = self.db_tree
        if t is None:
            return
        t.delete(*t.get_children())
        for k, d in self.cfg["car_db"].items():
            t.insert("", "end", iid=k, text=d["topic"], values=(d["kind"], d["val"], d["date"]))

    def _db_show(self):
        s = self.db_tree.selection(); d = self.cfg["car_db"].get(s[0]) if s else None
        if d:
            who = {"ECU": "komputera silnika", "ELM": "adaptera ELM327", "KKL": "kabla KKL"}.get(d["ad"], "auta")
            self.db_lbl.configure(text=f"{d['topic']}: {d['val']}\nDotyczy {who}" + (f" ({d['id']})" if d["id"] else "") + (f" · wersja programu {d['ver']}" if d["ver"] else "")
                                  + (f" · raport {d['report']}" if d["report"] else "") + (" · „Wszystkie testy” pomija ten krok" if d["step"] else ""))

    def _db_changed(self, txt):
        self.save_cfg(); self._db_fill(); self._steps_refresh(); self.db_lbl.configure(text=txt)

    def _db_del(self):
        s = self.db_tree.selection()
        if not s:
            messagebox.showinfo("Baza auta", "Nie wybrano wpisu. Kliknij go na liście."); return
        d = self.cfg["car_db"].pop(s[0], None); self._db_changed(f"Usunięto: {d['topic']}." + (" Ten krok wróci do „Wszystkich testów”." if d["step"] else ""))

    def _db_clear(self):
        if messagebox.askyesno("Baza auta", "Usunąć wszystkie wpisy?\n\n„Wszystkie testy” wykonają potem każdy krok od nowa. Ustawienia (masa, przepustnica, przełożenia) zostają."):
            self.cfg["car_db"] = {}; self._db_changed("Baza jest pusta.")

    def _db_reset(self):
        if messagebox.askyesno("Baza auta", "Przywrócić wartości startowe programu?\n\nWyniki Twoich testów zapisane w bazie zostaną zastąpione. Raporty w folderze logs zostają."):
            self.cfg["car_db"] = json.loads(json.dumps(DB_START)); self._db_changed("Przywrócono wartości startowe.")

    def _db_gears(self):
        """Przelozenia z logu otwartego w karcie Logi - zapis dopiero po zgodzie."""
        if not self.log:
            messagebox.showinfo("Przełożenia", "Nie otwarto logu.\n\nOtwórz go w karcie Logi i wróć tutaj."); return
        r = P.gears_from_log(self.log); c = lambda x: f"{x:.1f}".replace(".", ",")
        if not r:
            messagebox.showinfo("Przełożenia", "W tym logu jest za mało równej jazdy na jednym biegu (potrzeba co najmniej 15 odczytów prędkości przy stałych obrotach)."); return
        new = [r[i][0] if i in r else P.GEARS[i - 1] for i in range(1, 6)]
        if not all(a < b for a, b in zip(new, new[1:])):
            messagebox.showinfo("Przełożenia", "Wynik jest niespójny, więc nic nie zmieniono."); return
        if messagebox.askyesno("Przełożenia", "km/h na 1000 rpm, z tego logu:\n\n" + "\n".join(f"{i}. bieg: {c(P.GEARS[i - 1])} → " + (f"{c(r[i][0])}  ({r[i][1]} odczytów)" if i in r else "bez zmian") for i in range(1, 6)) + "\n\nZapisać?"):
            self.cfg["gears"] = new; self._configure_all()
            self.cfg["car_db"]["gears"] = _db("Przełożenia", "POMIAR", "km/h na 1000 rpm: " + " / ".join(c(x) for x in new), f"{datetime.date.today():%Y-%m-%d}", APP_VER, "auto", "", os.path.basename(self.log_path))
            self._db_changed("Zapisano przełożenia.")

    def _db_text(self):
        keys = ("ecu_profile", "ecu_detected", "engine", "honda_ign_off", "honda_ign_div", "honda_iacv", "honda_fast", "honda_blocks", "honda_slow_blocks", "honda_pause_ms", "p4_ms",
                "gap_ms", "elm_extra", "inj_ccmin", "fuel_corr", "ve_scale", "car_mass", "car_cda", "car_crr", "drive_loss", "tyre", "gears", "tps_min", "tps_max", "map_ref", "alt_hi", "alt_lo")
        return (f"Honda EJ6 tester {APP_VER} – baza danych auta\n" + "\n".join(f"- {d['topic']}{f' [{d_k}]' if (d_k := d['kind']) else ''}: {d['val']}"
                + (f" ({d['date']}, wersja {d['ver']}{', ' + d['report'] if d['report'] else ''})" if d["date"] else "") for d in self.cfg["car_db"].values())
                + "\nUstawienia: " + ", ".join(f"{k}={self.cfg.get(k)}" for k in keys) + "\n")

    def copy_db(self):
        self.root.clipboard_clear(); self.root.clipboard_append(self._db_text()); self.status.configure(text="skopiowano bazę danych auta i ustawienia")

    def _ecu_det_txt(self):
        d = self.cfg.get("ecu_detected")
        if str(self.cfg.get("ecu_profile", "auto")) != "auto":
            return "wybrane ręcznie"
        return f"rozpoznane: {d}" if d else "przyjęte: P2E"

    def _save_variants(self):
        """Zwraca komunikat bledu albo ''."""
        try:
            io, idv = (float(self.set_vars[k].get().replace(",", ".")) for k in ("honda_ign_off", "honda_ign_div"))
            hi, lo = (float(self.set_vars[k].get().replace(",", ".")) for k in ("alt_hi", "alt_lo"))
            sb = self.set_vars["honda_slow_blocks"].get().strip()
            if sb:
                K.parse_blocks(sb)
        except ValueError as ex:
            self._plain(ex, "warianty"); return "Nie zapisano: w ustawieniach zapłonu Hondy, bloków albo ładowania jest niepoprawna wartość. Wpisz liczby, np. 13,75."
        if not 0.5 <= idv <= 20:
            return "Zapłon Hondy: dzielnik 0,5–20."
        if not 12.0 <= lo < hi <= 15.0:
            return "Ładowanie: LO musi być niższe niż HI, oba 12–15 V."
        eng = self.eng_opts.get(self.eng_var.get(), "D16Y7"); old = self.cfg.get("engine", "D16Y7")
        if eng != old and abs(float(self.set_vars["inj_ccmin"].get().replace(",", ".") or 0) - P.ENGINES[old]["inj"]) < 0.5:
            self.set_vars["inj_ccmin"].set(f"{P.ENGINES[eng]['inj']:g}")     # nieruszona wartosc domyslna -> domyslna nowego silnika
        self.cfg.update({"honda_ign_off": io, "honda_ign_div": idv, "alt_hi": hi, "alt_lo": lo, "honda_slow_blocks": sb,
                         "ecu_profile": self.ecu_var.get().split()[0], "engine": eng,
                         "honda_iacv": self.set_vars["honda_iacv"].get(), "honda_fast": bool(self.set_vars["honda_fast"].get()),
                         "sniff_port": self.set_vars["sniff_port"].get().strip()})
        return ""

    # ================================================================ output
    def _log(self, s, force=False):
        """Log sesji. 5.10: flush najwyzej co 1 s (mniej operacji na dysku przy Live), od razu dla bledow."""
        with self.log_lock:
            try:
                self.logfile.write(f"{datetime.datetime.now():%H:%M:%S.%f}"[:-3] + " " + s + "\n")
                now = time.monotonic()
                if force or s.lstrip().startswith("!") or now - self._log_flush_t > 1.0:
                    self.logfile.flush(); self._log_flush_t = now
            except (OSError, ValueError):                 # plik zamkniety przy wyjsciu - nie przerywamy pracy watku
                pass

    def term_out(self, s):
        self._log(s); self.q.put(("term", s))

    def test_out(self, s):
        self._log(s); self.q.put(("test", s))
        if self._cap is not None:
            self._cap.append(s)

    def _tag(self, s):
        st = s.strip()
        if st.startswith(">") or st.startswith("TX"):
            return "tx"
        if st.startswith(("===", "## ")):
            return "head"
        if st.startswith("   [") and st.endswith("ms]"):
            return "ms"
        if st.startswith("!") or "ERROR" in st or "NO DATA" in st or "BLAD" in st or st == "?":
            return "err"
        if "OK" in st[:12] or "WYNIK: ECU" in st or st.startswith("- "):
            return "ok"
        return None

    def _poll(self):
        batch = {}; t_end = time.perf_counter() + 0.08          # 5.10: linie zbierane per okno, limit czasu na jedno wywolanie
        try:
            while time.perf_counter() < t_end:
                tgt, s = self.q.get_nowait()
                if tgt == "status":
                    self.status.configure(text=s); continue
                if tgt == "pill":
                    self._set_pill(*s); continue
                if tgt == "conn":
                    self._on_connected(*s); continue
                if tgt == "conn_err":
                    self._on_connect_error(*s); continue
                if tgt == "conn_auto":                    # Dojazd polaczyl sie sam (bez dodatkowego zadania 'start')
                    _, kind, port, mac, sim = s
                    self.cfg.update({"kind": kind, "port": port, "mac": mac, "sim": sim}); self.save_cfg()
                    self.conn_btn.configure(text="Rozłącz"); self._set_pill(f"{kind} · {'SYMULATOR' if sim else (mac or port)}", ACC2)
                    self._steps_refresh(); continue
                if tgt == "step":                         # kolor kroku testu
                    self._step_show(*s); continue
                if tgt == "mapref":                       # odczyt referencyjny MAP (silnik zgaszony) -> Ustawienia
                    self.cfg["map_ref"] = round(float(s), 1); self.save_cfg(); P.configure(self.cfg)
                    if "map_ref" in getattr(self, "set_vars", {}):
                        self.set_vars["map_ref"].set(f"{self.cfg['map_ref']:g}")
                    self.status.configure(text=f"MAP odniesienia: {s:.0f} kPa - zapisane")
                    self.sess_ref = dict(getattr(self, "sess_ref", None) or {}, map=float(s), t=time.time()); continue
                if tgt == "prevolt":                      # 5.12: napiecie przy zgaszonym silniku (test przed jazda)
                    self.sess_ref = dict(getattr(self, "sess_ref", None) or {}, volt=float(s), t=time.time()); continue
                if tgt == "tpscal":                       # wynik kalibracji przepustnicy -> Ustawienia
                    self.cfg["tps_min"], self.cfg["tps_max"] = float(s[0]), float(s[1]); self.save_cfg(); P.configure(self.cfg)
                    for k in ("tps_min", "tps_max"):
                        if k in getattr(self, "set_vars", {}):
                            self.set_vars[k].set(f"{self.cfg[k]:g}")
                    self._db_put("tps", "Przepustnica", "POMIAR", f"zamknięta {s[0]:g} %, pełna {s[1]:g} %".replace(".", ",") + " (skala PID 0111). Powtórz po wymianie czujnika", "ECU", "tpscal")
                    self.status.configure(text=f"przepustnica: zamknięta {s[0]:g} %, pełna {s[1]:g} % - zapisane"); continue
                if tgt == "dbstep":                       # 5.15: wynik testu -> baza auta
                    self._db_step(*s); continue
                if tgt == "dbput":
                    self._db_put(*s); continue
                if tgt == "open":                         # folder z wykresami
                    try:
                        os.startfile(s)                   # Windows
                    except (AttributeError, OSError):
                        pass
                    continue
                if tgt == "ecu":                          # rozpoznany profil ECU
                    self.ecu_det_lbl.configure(text=self._ecu_det_txt()); continue
                if tgt == "sensval":                      # wartosc na liscie czujnikow
                    i, v, raw = s; self.sens_vals[i] = (v, raw)
                    if self.sens_tree.exists(i):
                        self.sens_tree.set(i, "val", v); self.sens_tree.set(i, "raw", raw)
                    continue
                if tgt == "senscat":
                    self._sens_refresh(); continue
                if tgt == "fast":
                    self.set_vars["honda_fast"].set(bool(s)); continue
                if tgt == "btscan":                       # wynik skanu Bluetooth
                    self._bt_scan_done(s); continue
                if tgt == "ask":                          # okno kroku testu (watek czeka na odpowiedz)
                    title, msg, optional, evt, box = s
                    if optional:
                        r = messagebox.askyesnocancel(title, msg + "\n\nTak = wykonaj krok, Nie = pomiń, Anuluj = przerwij test")
                    else:
                        r = True if messagebox.askokcancel(title, msg + "\n\nOK = start zapisu, Anuluj = przerwij test") else None
                    box["r"] = r; evt.set(); continue
                w = {"term": self.term, "sens": self.sensbox, "trip": self.tripbox, "logtxt": self.log_text,
                     "bt": self._bt_box_alive() or self.term}.get(tgt, self.testbox)
                batch.setdefault(w, []).append(s)
        except queue.Empty:
            pass
        except Exception:                                     # blad jednego komunikatu nie zatrzymuje petli okna
            self._log("! _poll:\n" + traceback.format_exc(), force=True)
        for w, lines in batch.items():
            try:
                self._append_many(w, lines)
            except tk.TclError:
                pass
        try:
            self._update_live(); self._update_trip(); self._update_perf()
        except Exception:                                     # 5.10: blad odswiezania nie zatrzymuje okna
            self._log("! odświeżanie okna:\n" + traceback.format_exc(), force=True)
        finally:
            self.root.after(100, self._poll)

    def _set_pill(self, text, color):
        self.pill.configure(text=f"  {text}  ", bg=color)

    # ================================================================ connection
    def detect_ports(self):
        kind = self.kind_var.get(); ports = K.list_ports_scored(kind)
        vals = [f"{d}  |  {desc}" for _, d, desc in ports]
        self.port_cb.configure(values=vals)
        if not ports:
            self.port_cb.set(""); self.status.configure(text="Nie znaleziono adaptera. Podłącz kabel albo sparuj adapter w Windows (Ustawienia → Bluetooth) i kliknij Wykryj."); return
        pick = vals[0] if ports[0][0] >= 70 else next((v for v in vals if v.split()[0] == self.cfg.get("port")), vals[0])
        self.port_cb.set(pick)
        self.status.configure(text=f"Wybrano {pick.split()[0]}. Kliknij Połącz." if ports[0][0] >= 70
                              else f"Nie rozpoznano adaptera, wybrano {pick.split()[0]}. Sprawdź port na liście i kliknij Połącz.")

    def toggle_connect(self):
        if self.be:
            if self.worker and self.worker.is_alive():
                self.stop(); self.root.after(300, self.toggle_connect); return
            try:
                self.be.close()
            except Exception:
                self._ignored("Rozłącz: zamykanie adaptera")
            self.be = None; self.conn_btn.configure(text="Połącz"); self._set_pill("ROZŁĄCZONY", "#3a3d44")
            self.status.configure(text="rozłączono"); self._steps_refresh(); return
        kind = self.kind_var.get(); sim = self.sim_var.get(); mac = self.mac_var.get().strip()
        if mac and kind == "ELM" and not sim:             # MAC w formacie 00:1D:A5:68:98:8B
            if not B.norm_mac(mac):
                messagebox.showwarning("Adres Bluetooth", f"„{mac}” nie jest adresem Bluetooth adaptera.\n\nKliknij Skanuj BT i wybierz adapter z listy albo wyczyść to pole i wybierz port."); return
            mac = B.norm_mac(mac); self.mac_var.set(mac)
        port = (self.port_cb.get().split() or [""])[0]
        if not sim and not port and not (kind == "ELM" and mac):
            messagebox.showwarning("Nie wybrano adaptera", "Program nie wie, z czym się połączyć.\n\nWybierz port z listy, użyj Skanuj BT albo zaznacz Symulator."); return
        if self._connecting:
            return
        # port/RFCOMM otwierany w tle - okno nie zamarza, gdy adapter BT jest wylaczony
        self._connecting = True; self.conn_btn.state(["disabled"]); self.conn_btn.configure(text="Łączę…")
        self._set_pill(f"{kind} · łączę…", "#8a5a00"); self.status.configure(text=f"otwieram {mac or port or 'symulator'}…")
        def opener():
            try:
                be = self._open_backend(kind, port, mac, sim, self.term_out)
                self.q.put(("conn", (be, kind, port, mac, sim)))
            except Exception as ex:
                self.q.put(("conn_err", ("Nie udało się połączyć", f"Nie udało się połączyć z {mac or port}.\n\n" + self._plain(ex, "łączenie"))))
        threading.Thread(target=opener, daemon=True).start()

    def _on_connect_error(self, title, msg):
        self._connecting = False; self.conn_btn.state(["!disabled"]); self.conn_btn.configure(text="Połącz")
        self._set_pill("ROZŁĄCZONY", "#3a3d44"); self.status.configure(text="Nie połączono. Sprawdź adapter i kliknij Połącz.")
        messagebox.showerror(title, msg)

    def _on_connected(self, be, kind, port, mac, sim):
        self._connecting = False; self.conn_btn.state(["!disabled"]); self.be = be; self.ecu_id = ""
        self.cfg.update({"kind": kind, "port": port, "mac": mac, "sim": sim})
        if mac and not sim:                               # MAC na liscie wyboru
            self.cfg["macs"] = list(dict.fromkeys([mac] + self.cfg.get("macs", [])))[:20]
            self.mac_cb.configure(values=[""] + self.cfg["macs"])
        self.save_cfg()
        self.conn = (kind, port, mac, sim)
        self.conn_btn.configure(text="Rozłącz"); where = "SYMULATOR" if sim else (mac or port)
        self._set_pill(f"{kind} · {where}", ACC2)
        self.term_out(f"=== połączono {kind} {where} ===")
        self._steps_refresh()
        self._run(lambda: self.term_out(f"adapter: {self.be.start()}"), name="łączenie z adapterem")

    def _link_cfg(self):
        c = self.cfg
        return {"p4_ms": float(c["p4_ms"]), "gap_ms": float(c["gap_ms"]), "init_method": c["init_method"],
                "honda_pause_ms": float(c.get("honda_pause_ms", 55)), "honda_fast": bool(c.get("honda_fast", False)),
                "kkl_len_end": bool(c.get("kkl_len_end", False)), "kkl_p3_ms": float(c.get("kkl_p3_ms", 55))}

    def _elm_cfg(self):
        c = self.cfg
        return {"elm_proto": str(c["elm_proto"]).strip() or "3", "elm_extra": c["elm_extra"], "elm_rc": c["elm_rc"]}

    def _open_backend(self, kind, port, mac, sim, out):
        if kind == "KKL":
            ser = K.open_serial(port, sim); be = E.KKLBackend(ser, self._link_cfg(), out)
        else:
            ser = E.open_elm(port, sim, int(float(self.cfg["elm_baud"])), "" if sim else mac)
            be = E.ElmBackend(ser, self._elm_cfg(), out)
        be.set_abort(self.stop_evt.is_set)               # Stop przerywa dlugie czekanie
        return be

    def _reconnect(self, out, tries=5):
        """wywolywane z watku roboczego po zerwaniu polaczenia. Zamyka port i otwiera go ponownie."""
        kind, port, mac, sim = self.conn
        self.q.put(("pill", ("ZERWANE · łączę ponownie", "#8a5a00")))
        try:
            self.be.close()
        except Exception:
            self._ignored("ponowne łączenie: zamykanie portu")
        for i in range(1, tries + 1):
            if self.stop_evt.is_set():
                break
            if self.stop_evt.wait(2):                    # Stop dziala tez w przerwie miedzy probami
                break
            be = None
            try:
                be = self._open_backend(kind, port, mac, sim, out)
                v = be.start(fast=True)                  # krotsze limity - martwy adapter wykryty w ok. 10 s
                if kind == "ELM" and "ELM" not in v.upper():
                    raise OSError(f"brak odpowiedzi na ATZ ({v})")
                if kind == "KKL" and not be.link.ensure("0"):   # KKL = sukces dopiero gdy ECU odpowie
                    raise OSError("port otwarty, ale ECU nie odpowiada na inicjalizację (zapłon ON?)")
                self.be = be
                out(f"  ponownie połączono ({kind}, próba {i}): {v}")
                self.q.put(("pill", (f"{kind} · {'SYMULATOR' if sim else (mac or port)}", ACC2)))
                return True
            except Exception as ex:
                if be is not None:
                    try:
                        be.close()
                    except Exception:
                        self._ignored("ponowne łączenie: zamykanie próby")
                out(f"  ponowne łączenie {i}/{tries}: {ex}")
        out("! Nie udało się połączyć ponownie. Sprawdź adapter/zapłon i kliknij Rozłącz -> Połącz.")
        self.q.put(("pill", ("ZERWANE", RED)))
        return False

    # ================================================================ workers
    NOT_CONN = "Program nie jest połączony z autem.\n\nWybierz adapter u góry okna i kliknij Połącz. Bez auta zaznacz Symulator."

    def _busy(self):
        """5.14: czy cos juz dziala; pasek stanu podaje nazwe zadania."""
        if not (self.worker and self.worker.is_alive()):
            return False
        self.status.configure(text=f"Trwa: {getattr(self, 'task', '') or 'inne zadanie'}. Poczekaj na koniec albo kliknij Stop."); return True

    def _plain(self, ex, where):
        """5.14: blad po ludzku (co sie stalo i co zrobic). Szczegoly techniczne ida do logu sesji."""
        self._log(f"! {where}: {type(ex).__name__}: {ex}\n" + "".join(traceback.format_exception(type(ex), ex, ex.__traceback__)), force=True)
        s = f"{type(ex).__name__} {ex}".lower()
        if isinstance(ex, ImportError):
            lib = "matplotlib" if "matplotlib" in s or "numpy" in s else "pyserial"
            return f"Brakuje biblioteki {lib}. Zamknij program i uruchom go przez start.bat – doinstaluje ją sam."
        if "permissionerror" in s or "access is denied" in s or "odmowa" in s:
            return "Port albo plik jest zajęty przez inny program. Zamknij drugą kopię programu, Car Scanner lub Excela i spróbuj ponownie."
        if "filenotfound" in s or "could not open port" in s or "no such file" in s:
            return "Nie ma takiego portu albo pliku. Podłącz adapter (Bluetooth: sparuj w Windows), kliknij Wykryj i wybierz go ponownie."
        if "timed out" in s or "timeout" in s or "10060" in s or "10061" in s or "refused" in s:
            return "Adapter nie odpowiada. Sprawdź, czy jest w gnieździe OBD, zapłon jest włączony i telefon nie jest z nim połączony."
        if isinstance(ex, OSError):
            return "Połączenie z adapterem zostało przerwane. Sprawdź wtyczkę i zapłon, potem kliknij Rozłącz i Połącz."
        return "Program napotkał błąd i przerwał tę czynność. Spróbuj ponownie; jeśli się powtórzy, użyj Testy → Spakuj logi i prześlij plik ZIP."

    def _run(self, fn, out=None, name="zadanie"):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return False
        if self.worker and self.worker.is_alive():
            self._busy(); return False
        if out:
            self.be.set_out(out)
        self.stop_evt.clear(); self.task = name; self._cap = [] if name in TASK_STEP else None
        def wrap():
            try:
                fn()
                if self._cap and not self.stop_evt.is_set():       # 5.15: udany pojedynczy test tez aktualizuje baze auta
                    key = TASK_STEP[name]; self.q.put(("dbstep", (key, self._step_summary(key, list(self._cap)), "", self._cap_run)))
            except K.Aborted:                             # Stop w trakcie czekania
                (out or self.term_out)("--- przerwano (Stop) ---")
            except OSError as ex:                         # zerwane polaczenie - czytelny komunikat
                (out or self.term_out)(f"! Przerwane: {name}. " + self._plain(ex, name))
                self.q.put(("pill", ("ZERWANE", RED)))
            except Exception as ex:
                (out or self.term_out)(f"! Przerwane: {name}. " + self._plain(ex, name))
            finally:
                self.q.put(("status", "gotowy"))
        self.worker = threading.Thread(target=wrap, daemon=True); self.worker.start()
        self.status.configure(text=f"Trwa: {name}…"); return True

    def stop(self):
        self.stop_evt.set()

    def _need(self, kind):
        if self.be and self.be.kind != kind:
            messagebox.showinfo("Inny adapter", f"Ten test działa tylko przez {'adapter ELM327' if kind == 'ELM' else 'kabel KKL'}, a połączony jest drugi.\n\n"
                                "Kliknij Rozłącz, wybierz właściwy adapter u góry okna i kliknij Połącz."); return False
        return True

    # ================================================================ terminal
    def _confirm_clear(self):
        return messagebox.askyesno("Kasowanie kodów błędów",
            "Skasować kody błędów?\n\nZnikną: kody DTC, freeze frame, gotowość monitorów OBD.\n"
            "ECU zacznie od nowa uczyć się korekt paliwa i biegu jałowego.\n\n"
            "Silnik WYŁĄCZONY, zapłon ON.", icon="warning")

    def send_cmd(self):
        cmd = self.cmd_var.get().strip()
        if not cmd:
            return
        self.history.append(cmd); self.hist_pos = len(self.history); self.cmd_var.set("")
        b = K.parse_hex(cmd) if not cmd.upper().startswith("AT") else None
        allow = bool(b and b[0] == 0x04)
        if allow and not self._confirm_clear():
            self.term_out("kasowanie anulowane"); return
        self._run(lambda: self.be.terminal(cmd, allow), self.term_out, name="komenda z Terminala")

    def _term_help(self):
        if self.be and self.be.kind == "KKL":
            self._run(lambda: self.be.terminal("HELP"), self.term_out, name="pomoc adaptera")
        else:
            self.term_out("ELM: komendy idą prosto do adaptera (ATZ, ATI, ATDP, ATRV, ATSP3, 0100, 03...). "
                          "04 = kasowanie, z potwierdzeniem.")

    def _hist(self, d):
        if not self.history:
            return
        self.hist_pos = max(0, min(len(self.history), self.hist_pos + d))
        self.cmd_var.set(self.history[self.hist_pos] if self.hist_pos < len(self.history) else "")

    def _refresh_presets(self):
        names = [n for n in self.cfg["presets"] if (n in ARCHIVE) == self.arch_var.get()]; self.preset_cb.configure(values=names)
        if names and self.preset_cb.get() not in names:
            self.preset_cb.set(names[0])
        self._preset_info()

    def run_preset(self):
        name = self.preset_cb.get(); lines = self.cfg["presets"].get(name, [])
        if self.be:
            for tag in ("[ELM]", "[KKL]"):
                if name.startswith(tag) and self.be.kind != tag[1:-1]:
                    if not messagebox.askyesno("Preset", f"Preset jest przeznaczony dla {tag[1:-1]}, a połączony jest {self.be.kind}. Uruchomić mimo to?"):
                        return
        if any((K.parse_hex(l) or b"\x00")[:1] == b"\x04" for l in lines if not l.upper().startswith(("AT", "!"))):
            if not self._confirm_clear():
                return
            allow = True
        else:
            allow = False
        try:
            delay = max(0.0, float(self.delay_var.get()))
        except ValueError:
            delay = 200
        def job():
            self.term_out(f"=== PRESET: {name} ===")
            for ln in lines:
                if self.stop_evt.is_set():
                    self.term_out("--- przerwano ---"); return
                if ln.strip().upper().startswith("WAIT"):           # pauza w presecie, np. WAIT 6000
                    try:
                        ms = float(ln.split()[1])
                    except (IndexError, ValueError):
                        ms = 6000
                    self.term_out(f"(pauza {ms:.0f} ms)")
                    if self.stop_evt.wait(ms / 1000):
                        self.term_out("--- przerwano ---"); return
                    continue
                self.be.terminal(ln, allow); K.wait_ms(delay)
            self.term_out("=== koniec presetu ===")
        self._run(job, self.term_out, name="preset z Terminala")

    def edit_presets(self):
        w = tk.Toplevel(self.root); w.title("Presety (JSON)"); w.configure(bg=BG); w.geometry("680x560")
        ttk.Label(w, text='Format: {"[ELM] Nazwa": ["ATZ", "0100"], ...}   znaczniki [ELM] / [KKL] są opcjonalne',
                  style="Muted.TLabel").pack(anchor="w", padx=8, pady=6)
        box, t = self._textbox(w); box.pack(fill="both", expand=True, padx=8)
        t.insert("1.0", json.dumps(self.cfg["presets"], indent=2, ensure_ascii=False))
        def save():
            try:
                p = json.loads(t.get("1.0", "end"))
                assert isinstance(p, dict) and all(isinstance(v, list) for v in p.values())
            except Exception as ex:
                messagebox.showerror("Presety", "Nie zapisano: w tekście jest błąd składni" + (f" w linii {ex.lineno}" if isinstance(ex, json.JSONDecodeError) else "")
                                     + ".\n\nPopraw ją (przecinki, cudzysłowy) albo kliknij Przywróć domyślne.", parent=w); return
            self.cfg["presets"] = p; self.save_cfg(); self._refresh_presets(); w.destroy()
        def restore():
            t.delete("1.0", "end"); t.insert("1.0", json.dumps(DEFAULT_PRESETS, indent=2, ensure_ascii=False))
        b = ttk.Frame(w); b.pack(fill="x", padx=8, pady=8)
        ttk.Button(b, text="Zapisz", style="Accent.TButton", command=save).pack(side="right")
        ttk.Button(b, text="Przywróć domyślne", command=restore).pack(side="right", padx=6)

    # ================================================================ tests
    def _pids_for_bench(self):
        return parse_pids(self.fast_var.get()) or [0x0C, 0x0B, 0x06, 0x07]

    def t_scan(self):
        self._run(lambda: E.scan_all(self.be, self.test_out, self.stop_evt.is_set), self.test_out, name="odczyt obsługiwanych danych")

    def t_dtc(self):
        self._run(lambda: E.read_dtc(self.be, self.test_out), self.test_out, name="odczyt kodów błędów")

    def t_clear(self):
        if self.be and self._confirm_clear():
            self._run(lambda: E.clear_dtc(self.be, self.test_out), self.test_out, name="kasowanie kodów")

    def t_bench_elm(self):
        if not self._need("ELM"):
            return
        pids = self._pids_for_bench()
        def job():
            R = E.bench_elm(self.be, self.test_out, pids, 12, self.stop_evt.is_set)
            if R.get("recommendations"):
                p = os.path.join(LOG_DIR, f"carscanner_rekomendacje_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt")
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(R["recommendations"]))
                self.test_out(f"Rekomendacje zapisane: {p}")
        self._run(job, self.test_out, name="benchmark ELM")

    def t_probe21(self):
        if self._need("ELM"):
            self._run(lambda: E.probe_mode21(self.be, self.test_out, self.stop_evt.is_set), self.test_out, name="test trybów 21 / 22")

    # ---------------------------------------------------------------- nowe testy
    def _guided(self, fn):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return
        ask = lambda msg, optional=False, idle=None: self._ask_worker(msg, optional, idle, title="Test prowadzony")
        self._run(lambda: fn(ask), self.test_out, name="test prowadzony")

    def _mapref_job(self, be, out, stop):
        """Odczyt referencyjny MAP przy zgaszonym silniku = cisnienie atmosferyczne sesji (ok. 2 s, bez pedalu)."""
        m = E.map_reference(be, out, stop, volt=lambda u: self.q.put(("prevolt", u)))
        if m:
            self.q.put(("mapref", m))
    def _tps_cal_job(self, be, out, stop, with_map=True):
        """Kalibracja przepustnicy przy zgaszonym silniku, z przycisku razem z odczytem MAP."""
        if with_map:
            self._mapref_job(be, out, stop)
        r = E.tps_calibrate(be, out, stop, lambda s: self.q.put(("status", s or "kalibracja zakończona")))
        if r:
            self.q.put(("tpscal", r))
        else:
            out(f"  (kalibracja bez zmian: {self.cfg.get('tps_min', 11):g}–{self.cfg.get('tps_max', 92.2):g} %)")
        return r

    def t_tps_cal(self):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return
        if not messagebox.askokcancel("Kalibracja: MAP i przepustnica", "Zapłon ON, silnik ZGASZONY.\n\nNajpierw odczyt referencyjny MAP (nic nie rób, ok. 2 s).\nPotem program poprosi:\n"
                                      "1) wciśnij pedał gazu do podłogi i trzymaj,\n2) puść pedał.\n\nPolecenia pojawią się w polu Wyniki i na dole okna."):
            return
        self._run(lambda: self._tps_cal_job(self.be, self.test_out, self.stop_evt.is_set), self.test_out, name="kalibracja MAP i przepustnicy")

    def t_eld(self):
        self._guided(lambda ask: E.eld_test(self.be, self.test_out, ask, self.stop_evt.is_set, LOG_DIR, T.ALT_HI_ABOVE, T.ALT_LO_BELOW))

    def t_o2_guided(self):
        s = self._o2_seconds()
        self._guided(lambda ask: E.o2_guided(self.be, self.test_out, ask, self.stop_evt.is_set, LOG_DIR, s))

    def t_pp14(self):
        if not self._need("ELM"):
            return
        ans = messagebox.askyesnocancel("Test PP 14", "Zapłon ON (silnik może pracować).\n\nTest zmienia odstęp między bajtami, które nadaje ELM "
                                        "(parametr PP 14 w pamięci adaptera), mierzy czas odczytu i błędy, a potem:\n\n"
                                        "Tak = zawsze przywróć poprzednią wartość\nNie = zostaw nową, jeśli 0 błędów i odstęp ≥ 5 ms\nAnuluj = nie testuj")
        if ans is None:
            return
        self._run(lambda: E.pp14_test(self.be, self.test_out, self.stop_evt.is_set, keep=not ans), self.test_out, name="test PP 14")

    def t_elm_diag(self):
        if self._need("ELM"):
            self._run(lambda: E.elm_diag(self.be, self.test_out, self.stop_evt.is_set), self.test_out, name="diagnoza ELM")

    def _sniff_port(self):
        """Port KKL do podsluchu: z Ustawien albo pytanie (podpowiedz: wykryty CH340 / FTDI)."""
        p = str(self.cfg.get("sniff_port", "")).strip()
        if not p:
            c = [d for sc, d, _ in K.list_ports_scored("KKL") if sc >= 50]
            p = simpledialog.askstring("Podsłuch KKL", "Port COM kabla KKL (wpięty przez rozgałęźnik OBD razem z ELM):",
                                       initialvalue=c[0] if c else "", parent=self.root) or ""
        return p.strip()

    def t_elm_sniff(self):
        if not self._need("ELM") or not self.be:
            return
        sim = self.sim_var.get(); port = "SIM" if sim else self._sniff_port()
        if not port:
            return
        path = os.path.join(LOG_DIR, f"podsluch_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv")
        def job():
            ser = K.open_serial(port, sim)
            try:
                E.elm_diag(self.be, self.test_out, self.stop_evt.is_set, K.Sniffer(ser, path))
                self.test_out(f"  zapis podsłuchu: {path}")
            finally:
                ser.close()
        self._run(job, self.test_out, name="diagnoza ELM z podsłuchem")

    def t_sniff(self):
        if not self._need("KKL") or not self.be:
            return
        if not messagebox.askokcancel("Podsłuch K-line", "Aplikacja tylko SŁUCHA przez KKL (nic nie nadaje), najwyżej 180 s albo do Stop.\n\n"
                                      "Potrzebny rozgałęźnik OBD2: w jednym gnieździe KKL, w drugim ELM.\n"
                                      "Po OK połącz Car Scanner (albo inny program) przez ELM i poczekaj, aż pokaże dane.\n\n"
                                      "Bez rozgałęźnika test pokaże ciszę."):
            return
        path = os.path.join(LOG_DIR, f"podsluch_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv")
        def job():
            self.be.link.close(); self.be.ser.break_condition = False
            self.test_out("=== Podsłuch K-line (KKL tylko słucha) - Stop kończy ===")
            sn = K.Sniffer(self.be.ser, path).start(); t = time.perf_counter(); last = -1
            while time.perf_counter() - t < 180 and not self.stop_evt.wait(2):
                n = sum(len(b) for _, b in sn.data)
                if n != last:
                    last = n; self.test_out(f"  {time.perf_counter() - t:4.0f} s: {n} bajtów")
            fr = sn.stop(); K.sniff_report(fr, self.test_out)
            if sn.err:
                self.test_out(f"! podsłuch: {sn.err}")
            self.test_out(f"  zapis: {path}")
        self._run(job, self.test_out, name="podsłuch K-line")

    def _ecu_detected(self, v):
        """Wynik rozpoznania ECU -> konfiguracja (dziala, gdy w Ustawieniach jest 'auto')."""
        if v:
            self.cfg["ecu_detected"] = v; self.save_cfg(); K.configure(self.cfg); self.q.put(("ecu", v))
            self.test_out(f"  Profil ECU: {K.ecu_profile()}" + (" (auto)" if K.PROFILE["set"] == "AUTO" else " (wybrany ręcznie w Ustawieniach)"))

    def _ecu_probe(self, be, out):
        v, _ = K.ecu_probe(be.link, out, self.stop_evt.is_set, self.cfg.get("engine", "D16Y7")); self._ecu_detected(v)

    def t_ecuid(self):
        if self._need_honda():
            self._run(lambda: self._ecu_probe(self.be, self.test_out), self.test_out, name="rozpoznanie ECU")

    def _af_variants(self, be, out):
        R = K.honda_af_variants(be.link, out, self.stop_evt.is_set)
        if R.get("direct") and not self.cfg.get("honda_fast"):
            self.cfg["honda_fast"] = True; self.save_cfg(); be.link.cfg.update(self._link_cfg()); self.q.put(("fast", True))
            out("  Włączam 'Szybkie wejście' (Ustawienia -> Warianty) - przy niepowodzeniu i tak idzie pełna inicjalizacja.")
        return R

    def t_af(self):
        if self._need_honda():
            self._run(lambda: self._af_variants(self.be, self.test_out), self.test_out, name="warianty ramki AF")

    def t_honda_elm(self):
        if self._need("ELM"):
            self._run(lambda: E.honda_via_elm(self.be, self.test_out, self.stop_evt.is_set), self.test_out, name="Honda przez ELM")

    # ================================================================ osiagi: hamownia drogowa i przyspieszenie
    PERF_NAME = {"dyno": "Moc i moment", "accel": "Przyspieszenie", "coast": "Wybieg: opory auta"}

    def _amb(self):
        """Temperatura na zewnatrz [C] z pola albo None (bez korekty SAE)."""
        try:
            return min(max(float(str(self.cfg.get("amb_t", "")).replace(",", ".")), -40.0), 50.0)
        except ValueError:
            return None

    def t_perf(self, mode):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return
        if self._busy():
            return
        a = self.amb_var.get().strip().replace(",", ".")
        try:
            a = f"{float(a):g}" if a else ""
        except ValueError:
            messagebox.showinfo("Temperatura", "Wpisz temperaturę na zewnątrz jako liczbę, np. 5, albo zostaw puste pole."); return
        self.cfg["amb_t"] = a; self.set_vars["amb_t"].set(a); self.save_cfg()
        self._perf_window(mode, live=True)
        sim = self.sim_var.get()
        def job():
            K.SIM_DRIVE = mode if sim else None            # symulator: jazda z fizyki auta
            try:
                runs, path = E.perf_test(self.be, self.test_out, mode, self.stop_evt.is_set, LOG_DIR,
                                         lambda st, v, r: setattr(self, "perf", (mode, st, v, list(r))))
            finally:
                K.SIM_DRIVE = None
            if path:
                self.last_csv = path
            if runs:
                self._perf_save(mode, runs, path)
            else:
                self.test_out("  brak zaliczonego przejazdu")
            self.perf = (mode, "koniec", {}, runs)
        if not self._run(job, self.test_out, name={"dyno": "pomiar mocy", "coast": "wybieg"}.get(mode, "pomiar przyspieszenia")):
            self.perf_win.destroy()

    def _perf_save(self, mode, runs, path):
        base = os.path.join(LOG_DIR, {"dyno": "hamownia_", "coast": "wybieg_"}.get(mode, "przyspieszenie_") + f"{datetime.datetime.now():%Y%m%d_%H%M%S}"); res = None
        if mode == "coast":
            r = P.coast_result(runs, self._amb())
            self.test_out("  " + (self._coast_text(r) if r else "potrzebna para: wybieg w obie strony na tym samym odcinku")); return
        if mode == "dyno":
            res = P.dyno_result(runs, self._amb(), runs[0].get("patm"))
            for ln in P.dyno_lines(res):
                self.test_out("  " + ln)
            with open(base + ".json", "w", encoding="utf-8") as fh:        # 5.15: do porownania sesji
                json.dump({"title": f"{datetime.datetime.now():%d.%m.%Y %H:%M}", **{k: res[k] for k in ("pts", "half", "ps", "ps_rpm", "nm", "nm_rpm", "grade", "gear", "cf")}}, fh)
            self._perf_saved = base + ".json"
        try:
            import charts
            tt = f"{datetime.datetime.now():%d.%m.%Y %H:%M}"
            charts.fig_dyno(runs, base + ".png", tt, res=res) if mode == "dyno" else charts.fig_accel(runs, base + ".png", tt)
            self.test_out(f"  wykres: {base}.png")
        except ImportError:
            self.test_out("  wykres PNG pominięty: brak matplotlib (uruchom start.bat)")
        if mode == "dyno":
            with open(base + ".csv", "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh, delimiter=";"); w.writerow(["przejazd", "bieg", "RPM", "KM", "Nm", "KM z MAP", "± KM"])
                rows = [(d.get("nr", i), d["gear"], *p, "") for i, d in enumerate(runs, 1) for p in d["pts"]] + [("wynik", res["gear"], *p, f"{h:.1f}") for p, h in zip(res["pts"], res["half"])]
                for n, gr, r, ps, nm, pm, h in rows:
                    w.writerow([n, gr, f"{r:.0f}", f"{ps:.1f}", f"{nm:.1f}", "" if pm is None else f"{pm:.1f}", h])
            self.test_out(f"  tabela: {base}.csv")

    @staticmethod
    def _steps(spd):
        """Predkosc co 1 km/h -> tylko chwile zmiany odczytu, zeby linia nie byla schodkowa."""
        q = list(zip(*spd)); return [p for i, p in enumerate(q) if i in (0, len(q) - 1) or p[1] != q[i - 1][1]]

    @staticmethod
    def _coast_text(r):
        c = lambda x, n: f"{x:.{n}f}".replace(".", ",")
        return (f"Opór toczenia Crr {c(r['crr'], 4)}, opór powietrza Cd·A {c(r['cda'], 2)} m² (pary: {r['pairs']}, różnica kierunków jak {c(r['slope'], 1)} % nachylenia)"
                + (f". Nie zapisuj: {r['why']}." if r["why"] else ""))

    def _perf_finish(self, mode, runs):
        """Po pomiarze: propozycja zapisu oporow albo skali VE. Zmiana tylko po zgodzie; symulator niczego nie zmienia."""
        if self.sim_var.get() and not getattr(self, "db_from_sim", False) or not runs:
            return
        c = lambda x, n: f"{x:.{n}f}".replace(".", ",")
        if mode == "coast":
            r = P.coast_result(runs, self._amb())
            if r and r["ok"] and messagebox.askyesno("Wybieg", self._coast_text(r) + f".\n\nTeraz w Ustawieniach: Crr {c(self.cfg['car_crr'], 4)}, Cd·A {c(self.cfg['car_cda'], 2)} m².\n\nZapisać nowe wartości?", parent=self.perf_win):
                self._set_values(car_crr=round(r["crr"], 4), car_cda=round(r["cda"], 2))
                self._db_put("coast", "Opory", "POMIAR", f"Cd·A {c(r['cda'], 2)} m², toczenie {c(r['crr'], 4)} (wybieg, pary: {r['pairs']})")
        elif mode == "dyno":
            res = self.perf_res; v = P.ve_proposal(runs, res)
            if v and abs(v / P.CFG["ve_scale"] - 1) >= 0.02 and messagebox.askyesno("Skala VE", f"Moc z MAP zgodzi się ze zmierzoną przy skali VE × {c(v, 3)} (teraz × {c(P.CFG['ve_scale'], 3)}).\n\n"
                    "Ta skala zmienia też szacunek spalania i wypełnienia wtrysku.\n\nZapisać?", parent=self.perf_win):
                self._set_values(ve_scale=v)
            if res and res["pair"]:
                self._db_put("power", "Moc", "POMIAR" if res["grade"] == "A" else "WNIOSEK", f"{res['ps']:.0f} KM ± {res['ps_pm']:.0f} przy {res['ps_rpm']:.0f} rpm, {res['nm']:.0f} Nm ± {res['nm_pm']:.0f}"
                             + (f"; SAE J1349: {res['ps_c']:.0f} KM" if res["cf"] else "") + f"; ocena {res['grade']}, {res['gear']}. bieg", report=getattr(self, "_perf_saved", ""))

    def _set_values(self, **kw):
        """Wynik pomiaru -> ustawienia i pola w karcie Ustawienia."""
        for k, x in kw.items():
            self.cfg[k] = x; self.set_vars[k].set(f"{x:g}")
        self._configure_all(); self.save_cfg()

    def _perf_window(self, mode, live=False, runs=None, title=""):
        if self.perf_win is not None and self.perf_win.winfo_exists():
            self.perf_win.destroy()
        w = tk.Toplevel(self.root); self.perf_win = w; w.configure(bg=BG); w.geometry("1040x720"); w.minsize(760, 560)
        w.title(self.PERF_NAME[mode]); self.perf_live = live
        top = ttk.Frame(w, padding=10); top.pack(fill="x")
        self.perf_state = tk.Label(top, text="", bg=NEUTRAL, fg=FG, font=("Segoe UI Semibold", 20), padx=14, pady=6); self.perf_state._nowrap = True
        self.perf_state.pack(side="left")
        self.perf_vals = tk.Label(top, text="", bg=BG, fg=FG, font=("Segoe UI Semibold", 20)); self.perf_vals._nowrap = True; self.perf_vals.pack(side="left", padx=20)
        if live:
            self.perf_btn = ttk.Button(top, text="■ Zakończ i zapisz", style="Accent.TButton", command=self.stop); self.perf_btn.pack(side="right")
        info = (E.PERF_INFO[mode] + " Płaska, pusta droga, zgodnie z limitem; program obsługuje pasażer.") if live else title
        self.perf_msg = ttk.Label(w, text=info, padding=(10, 0), wraplength=1000, justify="left"); self.perf_msg.pack(fill="x"); self.perf_info = info
        foot = ttk.Frame(w, padding=(10, 0, 10, 10)); foot.pack(side="bottom", fill="x")
        self.perf_txt = ttk.Label(foot, text="", style="Muted.TLabel", wraplength=1000, justify="left"); self.perf_txt.pack(fill="x")
        self.perf_cmp = tk.StringVar(value="bez porównania")
        if mode == "dyno":
            r = ttk.Frame(foot); r.pack(fill="x", pady=(6, 0)); ttk.Label(r, text="Porównaj z sesją").pack(side="left", padx=(0, 8))
            self.perf_files = {}
            for x in sorted((x for x in os.listdir(LOG_DIR) if re.fullmatch(r"hamownia_\d{8}_\d{6}\.json", x)), reverse=True)[:20]:
                d = x[9:17]; h = x[18:24]; self.perf_files[f"{d[6:]}.{d[4:6]}.{d[:4]} {h[:2]}:{h[2:4]}:{h[4:]}"] = x
            cb = ttk.Combobox(r, textvariable=self.perf_cmp, values=["bez porównania"] + list(self.perf_files), width=22, state="readonly"); cb.pack(side="left")
            cb.bind("<<ComboboxSelected>>", lambda e: self._perf_draw())
        self.perf_cv = tk.Canvas(w, bg=PLOT, highlightthickness=0); self.perf_cv.pack(fill="both", expand=True, padx=10, pady=8)
        self.perf_cv.bind("<Configure>", lambda e: self._perf_draw())
        self.perf = (mode, "czekam" if live else "log", {}, runs or []); self._perf_key = None; self.perf_res = None; self._perf_draw()

    def _update_perf(self):
        if self.perf is None or self.perf_win is None or not self.perf_win.winfo_exists():
            return
        mode, st, v, runs = self.perf
        txt, col = {"czekam": ({"dyno": "CZEKAM NA PEŁNY GAZ", "coast": "ROZPĘDŹ SIĘ I WRZUĆ LUZ"}.get(mode, "ZATRZYMAJ SIĘ"), NEUTRAL), "gotowe": ("GOTOWE – RUSZAJ", OK_BG),
                    "pomiar": ("● POMIAR", BAD_BG), "koniec": ("KONIEC – zapisano" if runs else "KONIEC", NEUTRAL), "log": ("Z LOGU", NEUTRAL)}[st]
        self.perf_state.configure(text=txt, bg=col)
        self.perf_vals.configure(text="   ".join(f"{v[k]:.0f} {u}" for k, u in (("rpm", "rpm"), ("spd", "km/h"), ("tps", "% gaz"), ("ect", "°C")) if k in v))
        if self.perf_live:
            cold = mode == "dyno" and v.get("ect") is not None and v["ect"] < P.ECT_MIN
            self.perf_msg.configure(text=f"Silnik niedogrzany ({v['ect']:.0f} °C). Pomiar liczy się od {P.ECT_MIN:.0f} °C." if cold else v.get("msg") or self.perf_info)
        if self._perf_key != (len(runs), st == "koniec"):
            self._perf_key = (len(runs), st == "koniec"); self._perf_draw()
            if st == "koniec":
                self.perf_btn.configure(text="Zamknij", command=self.perf_win.destroy); self._perf_finish(mode, runs)

    def _perf_draw(self):
        """Krzywe w oknie. Moc: wynik gruba linia z zakresem niepewnosci, pojedyncze przejazdy cienkie, inna sesja przerywana."""
        if self.perf is None or self.perf_win is None or not self.perf_win.winfo_exists():
            return
        mode, st, _v, runs = self.perf; c = self.perf_cv; c.delete("all")
        W, H = max(c.winfo_width(), 300), max(c.winfo_height(), 200); pl, pr, pt, pb = 56, 20, 76, 40; cmp_ = None; res = None
        if mode == "dyno":
            if runs:
                res = self.perf_res = P.dyno_result(runs, self._amb(), runs[0].get("patm")); self.perf_txt.configure(text="\n".join(P.dyno_lines(res)[1:]))
            f = self.perf_files.get(self.perf_cmp.get())
            if f:
                try:
                    with open(os.path.join(LOG_DIR, f), encoding="utf-8") as fh:
                        cmp_ = json.load(fh); cmp_["pts"][0][2]
                except (OSError, ValueError, KeyError, IndexError, TypeError) as ex:
                    self._plain(ex, "porównanie sesji"); cmp_ = None
            allp = [p for d in runs for p in d["pts"]] + (cmp_["pts"] if cmp_ else [])
            x0, x1, y1 = 1500, 6500, max([160] + [max(p[1], p[2]) * 1.12 for p in allp]); xs, ys, xl, yl = 500, 20, "RPM", "KM / Nm"
            if allp:
                x0 = min(x0, min(p[0] for p in allp)); x1 = max(x1, max(p[0] for p in allp))
        elif mode == "coast":
            x0, x1, y1 = 0, max([30.0] + [r["spd"][0][-1] - r["spd"][0][0] for r in runs]) * 1.05, 100; xs, ys, xl, yl = 5 if x1 < 70 else 10, 20, "s", "km/h"
            r = P.coast_result(runs, self._amb())
            self.perf_txt.configure(text=self._coast_text(r) if r else "Wynik pojawi się po wybiegu w obie strony. Opory silnika i skrzyni na luzie wchodzą do oporu toczenia.")
        else:
            tm = max([10.0] + [r["spd"][0][-1] - r["res"].get("t0", r["spd"][0][0]) for r in runs]); x0, x1, y1 = 0, tm * 1.05, 120; xs, ys, xl, yl = (1 if tm < 16 else 5), 20, "s", "km/h"
            y1 = max([y1] + [max(r["spd"][1]) * 1.1 for r in runs]); self.perf_txt.configure(text="Prędkość z ECU (co 1 km/h), czasy interpolowane.")
        X = lambda x: pl + (x - x0) / (x1 - x0) * (W - pl - pr); Y = lambda y: H - pb - y / y1 * (H - pt - pb)
        t = (int(x0 // xs) + (1 if x0 % xs else 0)) * xs
        while t <= x1:
            c.create_line(X(t), pt, X(t), H - pb, fill=GRIDC); c.create_text(X(t), H - pb + 12, text=f"{t:g}", fill=MUTED, font=("Segoe UI", 9)); t += xs
        t = 0
        while t <= y1:
            c.create_line(pl, Y(t), W - pr, Y(t), fill=GRIDC); c.create_text(pl - 6, Y(t), text=f"{t:g}", anchor="e", fill=MUTED, font=("Segoe UI", 9)); t += ys
        c.create_text(W - pr, H - 10, text=xl, anchor="e", fill=MUTED, font=("Segoe UI", 9)); c.create_text(pl, pt - 12, text=yl, anchor="w", fill=MUTED, font=("Segoe UI", 9))
        if not runs:
            c.create_text(W / 2, H / 2, text="wykres pojawi się po pierwszym przejeździe" if st != "koniec" else "brak zaliczonego przejazdu", fill=MUTED, font=("Segoe UI", 12)); return
        line = lambda pts, idx, col, **k: c.create_line(*[q for p in pts for q in (X(p[0]), Y(p[idx]))], fill=col, smooth=True, **k) if len(pts) >= 2 else None
        if mode == "dyno":
            for idx, bg in ((2, BAND_NM), (1, BAND_PS)):          # zakres niepewnosci
                k = [1 if idx == 1 else 7023.5 / p[0] for p in res["pts"]]
                up = [q for p, h, z in zip(res["pts"], res["half"], k) for q in (X(p[0]), Y(p[idx] + h * z))]
                dn = [q for p, h, z in reversed(list(zip(res["pts"], res["half"], k))) for q in (X(p[0]), Y(p[idx] - h * z))]
                if len(up) >= 4:
                    c.create_polygon(*up, *dn, fill=bg, outline="")
            for d in runs:
                line(d["pts"], 1, DIMLINE); line(d["pts"], 2, DIMLINE)
            if cmp_:
                line(cmp_["pts"], 1, SER[1], dash=(6, 4), width=2); line(cmp_["pts"], 2, SER[0], dash=(6, 4), width=2)
            for idx, col in ((1, SER[1]), (2, SER[0])):
                line(res["pts"], idx, col, width=3)
            for key, rk, col in (("ps", "ps_rpm", SER[1]), ("nm", "nm_rpm", SER[0])):
                x, y = X(res[rk]), Y(res[key]); c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=col, outline=PLOT, width=2)
            head = f"{res['ps']:.0f} ± {res['ps_pm']:.0f} KM @ {res['ps_rpm']:.0f}     {res['nm']:.0f} ± {res['nm_pm']:.0f} Nm @ {res['nm_rpm']:.0f}     ocena {res['grade']}"
            sub = (f"średnia z par: {res['n_pairs']}" if res["pair"] else "jeden przejazd") + f" · {res['gear']}. bieg · przejazdy: {len(runs)} · {res['n']} próbek" \
                + (f" · przerywana: {self.perf_cmp.get()} – {cmp_['ps']:.0f} KM, {cmp_['nm']:.0f} Nm" if cmp_ else "")
            c.create_rectangle(W - 250, 12, W - 236, 20, fill=SER[1], outline=""); c.create_text(W - 230, 16, text="moc KM", anchor="w", fill=FG, font=("Segoe UI", 9))
            c.create_rectangle(W - 160, 12, W - 146, 20, fill=SER[0], outline=""); c.create_text(W - 140, 16, text="moment Nm", anchor="w", fill=FG, font=("Segoe UI", 9))
        elif mode == "coast":
            for i, r in enumerate(runs):
                z = r["spd"][0][0]; c.create_line(*[q for tt, v in self._steps(r["spd"]) for q in (X(tt - z), Y(v))], fill=SER[i % len(SER)], width=2)
                c.create_rectangle(W - 150 * (i + 1), 12, W - 150 * (i + 1) + 14, 20, fill=SER[i % len(SER)], outline=""); c.create_text(W - 150 * (i + 1) + 20, 16, text=f"wybieg {r['nr']} ({'tam' if r['dir'] > 0 else 'powrót'})", anchor="w", fill=FG, font=("Segoe UI", 9))
            head = f"wybiegi: {len(runs)}"; sub = "prędkość na luzie, od 90 do 50 km/h"
        else:
            for i, r in enumerate(runs):
                last = i == len(runs) - 1; z = r["res"].get("t0", r["spd"][0][0]); xy = [q for tt, v in self._steps(r["spd"]) if tt >= z for q in (X(tt - z), Y(v))]
                if len(xy) >= 4:
                    c.create_line(*xy, fill=SER[0] if last else DIMLINE, width=3 if last else 1)
            r = runs[-1]; q = r["res"]; head = "     ".join(f"{k[0]}–{k[1]}: {q[k]:.1f} s" for k in ((0, 50), (0, 100), (60, 100)) if k in q) or "bez pełnego pomiaru"
            sub = f"przejazd {r.get('nr', len(runs))}" + "".join(f" · {g:.0f} m: {z[0]:.1f} s, {z[1]:.0f} km/h" for g, z in q.get("dist", {}).items())
        if mode == "dyno":
            for px, py, lab in ((P.RATED_RPM, P.RATED_PS, f"katalog {P.RATED_PS:.0f} KM"), (P.RATED_NM_RPM, P.RATED_NM, f"katalog {P.RATED_NM:.0f} Nm")):
                c.create_text(X(px), Y(py), text="★", fill=MUTED, font=("Segoe UI", 12)); c.create_text(X(px) + 9, Y(py) - 9, text=lab, fill=MUTED, font=("Segoe UI", 8), anchor="w" if X(px) < W - 130 else "e")
        c.create_text(pl, 16, text=head, anchor="w", fill=FG, font=("Segoe UI Semibold", 15)); c.create_text(pl, 38, text=sub, anchor="w", fill=MUTED, font=("Segoe UI", 9))

    # ================================================================ most Wi-Fi: Car Scanner na telefonie z danymi Hondy
    def t_bridge(self):
        if not self._need("KKL"):
            return
        if not self.be:
            messagebox.showinfo("Brak połączenia", "Ta funkcja działa tylko z kablem KKL.\n\nWybierz Kabel KKL u góry okna i kliknij Połącz."); return
        port = int(float(self.cfg.get("bridge_port", 35000)))
        if not messagebox.askokcancel("Most Wi-Fi → Car Scanner", "Program udaje adapter ELM327 Wi-Fi, a dane czyta z ECU protokołem Hondy (KKL).\n\n"
                                      "1. Telefon i komputer w jednej sieci Wi-Fi (np. hotspot).\n2. Car Scanner: adapter Wi-Fi, adres i port z okna Wyniki.\n"
                                      "3. Zezwól na dostęp w zaporze Windows, jeśli zapyta.\n\nTylko odczyt. Działa do kliknięcia Stop."):
            return
        def job():
            out = self.test_out; out("=== Most Wi-Fi → Car Scanner (dane Hondy z KKL) ===")
            br = E.ElmBridge(self.be.link, out, port)
            def ready(p):
                out(f"  Car Scanner: Wi-Fi, IP {' albo '.join(E.local_ips()) or 'tego komputera'}, port {p}")
                out("  Czujniki własne (Settings → Sensors → Custom): Command / Formula")
                for n, rq, fm, u in E.BRIDGE_SENSORS:
                    out(f"    {n:22s} {rq}   {fm}   {u}")
            br.run(self.stop_evt.is_set, ready); out("  most zatrzymany")
        self._run(job, self.test_out, name="most Wi-Fi")

    def t_echo(self):
        if self._need("KKL"):
            self._run(lambda: K.test_echo(self.be.link, self.test_out), self.test_out, name="test kabla")

    def t_iso(self):
        if self._need("KKL"):
            self._run(lambda: K.test_iso(self.be.link, self.test_out, self.stop_evt.is_set), self.test_out, name="test ISO 9141-2")

    def t_bench_kkl(self):
        if self._need("KKL"):
            self._run(lambda: E.bench_kkl(self.be, self.test_out, 10, self.stop_evt.is_set), self.test_out, name="benchmark KKL")

    def t_honda_trip(self):
        """5.11: test do auta - czy Trasa na KKL moze isc protokolem Hondy (stabilnosc sesji, odczyty/s)."""
        if not self._need_honda():
            return
        try:
            mins = min(max(float(self.htrip_var.get().replace(",", ".")), 1.0), 60.0)
        except ValueError:
            mins = 10.0
        self.cfg["honda_trip_min"] = mins; self.save_cfg()
        self._run(lambda: T.honda_trip_test(self.be.link, self.test_out, self.stop_evt.is_set, mins, LOG_DIR), self.test_out, name="trasa protokołem Hondy (test)")

    def t_p3(self):
        """5.11: test do auta - KKL OBD2 z koncem ramki po dlugosci i P3 55 / 40 / 25 ms (ustawienia wracaja)."""
        if self._need("KKL"):
            self._run(lambda: K.p3_test(self.be.link, self.test_out, self.stop_evt.is_set), self.test_out, name="test P3")

    def t_init_scan(self):
        if self._need("KKL"):
            self._run(lambda: K.init_addr_scan(self.be.link, self.test_out, K.INIT_ADDRS, self.stop_evt.is_set), self.test_out, name="skan adresów inicjalizacji")

    # ---------------------------------------------------------------- protokol Hondy (KKL)
    def _need_honda(self):
        if self.be and self.be.kind != "KKL":
            messagebox.showinfo("Inny adapter", "Protokół Hondy działa tylko przez kabel KKL.\n\n"
                                "Kliknij Rozłącz, wybierz Kabel KKL i kliknij Połącz."); return False
        return True

    def t_honda_auto(self):
        if self._need_honda():
            self._run(lambda: K.probe_honda(self.be.link, self.test_out, self.stop_evt.is_set), self.test_out, name="wejście w tryb Hondy")

    def t_honda_entry(self):
        if self._need_honda():
            self._run(lambda: K.honda_entry_analysis(self.be.link, self.test_out, self.stop_evt.is_set), self.test_out, name="analiza wejścia Hondy")

    def _mem_csv(self):
        return os.path.join(LOG_DIR, f"honda_pamiec_{datetime.datetime.now():%Y%m%d}.csv")

    def _snaps_n(self):
        try:
            n = int(float(self.snap_var.get()))
        except ValueError:
            n = 5
        n = min(max(n, 1), 50); self.snap_var.set(str(n)); self.cfg["mem_snaps"] = n
        return n

    def t_mem_scan(self):
        if not self._need_honda():
            return
        n = self._snaps_n()
        def job():
            sn = K.honda_mem_scan(self.be.link, self.test_out, n, self.stop_evt.is_set, self._mem_csv(), "skan")
            if sn:
                self.mem_last = sn; self._cap_run = any((m[0] * 256 + m[1]) / 4 > 300 for _, m in sn)
            self.be.link.close()
        self._run(job, self.test_out, name="skan pamięci")

    def t_snap(self, which):
        if not self._need_honda() or not self.be:
            if not self.be:
                messagebox.showinfo("Brak połączenia", self.NOT_CONN)
            return
        desc = simpledialog.askstring(f"Zrzut {which}", f"Opis stanu dla zrzutu {which} (np. 'A/C wyłączone', "
                                      "'hamulec wciśnięty', 'światła ON'):", parent=self.root)
        if desc is None:
            return
        desc = desc.strip() or which
        def job():
            self.test_out(f"=== Zrzut {which}: {desc} (3 odczyty pamięci 00..FF) ===")
            sn = K.honda_mem_scan(self.be.link, self.test_out, 3, self.stop_evt.is_set, self._mem_csv(),
                                  f"{which}: {desc}", verbose=False)
            if sn:
                self.snaps[which] = (desc, sn)
                self.test_out(f"  zapisano zrzut {which}: {len(sn[-1][1])} bajtów. "
                              + ("Teraz zmień stan i zrób Zrzut B." if which == "A" else "Teraz: Różnice A → B."))
        self._run(job, self.test_out, name="zrzut pamięci")

    def t_diff(self):
        if not ("A" in self.snaps and "B" in self.snaps):
            messagebox.showinfo("Różnice", "Do porównania potrzebne są dwa zrzuty.\n\nZrób Zrzut A, zmień jedną rzecz (np. włącz światła) i zrób Zrzut B."); return
        (da, a), (db, b) = self.snaps["A"], self.snaps["B"]
        K.honda_diff(a, b, self.test_out, f"A ({da})", f"B ({db})")

    def t_honda_bench(self):
        if self._need_honda():
            def job():
                R = K.honda_bench(self.be.link, self.test_out, self.stop_evt.is_set)
                if R.get("safe_pause") is not None:
                    self.test_out(f"  Sugestia do Ustawień: Przerwa Hondy = {R['safe_pause']} ms, "
                                  f"Bloki Live = {R.get('blocks', K.HONDA_DEFAULT_BLOCKS)} (nie zmieniam samodzielnie).")
            self._run(job, self.test_out, name="benchmark Hondy")

    def t_honda_vs(self):
        if self._need_honda():
            self._run(lambda: K.honda_vs_obd(self.be.link, self.test_out, 6, self.stop_evt.is_set), self.test_out, name="Honda vs OBD2")

    # ---------------------------------------------------------------- mapa adresow A/B
    def _ask_worker(self, msg, optional=False, idle=None, title="Mapa adresów - krok"):
        """Wywolywane z watku roboczego: okno z poleceniem, w tym czasie idle() podtrzymuje sesje Hondy."""
        evt = threading.Event(); box = {}
        self.q.put(("ask", (title, msg, optional, evt, box)))
        while not evt.wait(0.8):
            if self.stop_evt.is_set():
                return None
            if idle:
                try:
                    idle()
                except K.Aborted:
                    return None
                except Exception:
                    self._ignored("okno kroku testu")
        return box.get("r")

    def t_map(self):
        if not self._need_honda():
            return
        if not messagebox.askokcancel("Mapa adresów A/B", "Test ok. 4 min, KKL, tylko odczyt.\n\nAuto stoi: luz, ręczny zaciągnięty, "
                                      "zapłon ON (silnik uruchomisz w kroku 'rozruch').\nKażdy krok: okno z poleceniem → "
                                      "zrób to, co w oknie → kliknij Tak/OK.\nKroki opcjonalne (A/C, kierownica) można pominąć: Nie."):
            return
        path = os.path.join(LOG_DIR, f"honda_mapa_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv")

        def job():
            out = self.test_out
            buf = []
            def o(s):
                buf.append(s); out(s)
            K.honda_map_test(self.be.link, o, self._ask_worker, self.stop_evt.is_set, path)
            rp = path.replace(".csv", "_raport.txt")
            with open(rp, "w", encoding="utf-8") as fh:
                fh.write(f"Honda D16Y7 tester {APP_VER} - mapa adresow A/B\n" + "\n".join(buf) + "\n")
            out(f"Raport: {rp}")
        self._run(job, self.test_out, name="mapa adresów")

    def t_map_file(self):
        p = filedialog.askopenfilename(initialdir=LOG_DIR, filetypes=[("honda_mapa_*.csv", "honda_mapa_*.csv"), ("CSV", "*.csv")])
        if not p:
            return
        try:
            rec, pairs = K.load_map_csv(p)
        except Exception as ex:
            self._plain(ex, "analiza mapy"); messagebox.showerror("Mapa adresów", "Tego pliku nie da się odczytać jako mapy adresów.\n\nWybierz plik honda_mapa_….csv z folderu logs."); return
        self.test_out(f"=== Analiza mapy z pliku {os.path.basename(p)} ===")
        for ln in K.analyze_map_test(rec, pairs):
            self.test_out(ln)

    def t_honda(self):
        if not self._need_honda():
            return
        try:
            hp = self._honda_params()
        except Exception as ex:
            self._plain(ex, "parametry odczytu"); messagebox.showerror("Parametry odczytu", "Parametry odczytu ręcznego są niepoprawne, więc nic nie wysłano.\n\nPopraw adresy i długość w oknie Pojedyncze testy albo wpisz: długość 10, adresy 00,10,20."); return
        self._run(lambda: K.test_honda(self.be.link, self.test_out, *hp, self.stop_evt.is_set), self.test_out, name="odczyt ręczny Hondy")

    # ================================================================ pelny test, O2, paczka logow
    def _honda_params(self):
        v = {k: var.get().strip() for k, var in self.h_vars.items()}
        ln = int(v["honda_len"], 16)
        if not 0 < ln <= 0x40:
            raise ValueError("długość: 01..40 hex")
        addrs = list(range(0, 0x100, max(ln, 1))) if self.h_scan.get() else [int(a, 16) for a in v["honda_addr"].split(",") if a]
        wake = K.parse_hex(v["honda_wake"]) if v["honda_wake"] else b""
        if wake is None:
            raise ValueError("wake: błędny hex")
        self.cfg.update(v); self.cfg["honda_scan"] = self.h_scan.get(); self.cfg["honda_iso"] = self.h_iso.get()
        return int(v["honda_baud"]), int(v["honda_cmd"], 16), ln, addrs, wake, self.h_iso.get()

    def _o2_seconds(self):
        try:
            s = int(float(self.o2_var.get()))
        except ValueError:
            s = 30
        s = min(max(s, 5), 300); self.o2_var.set(str(s)); self.cfg["o2_seconds"] = s
        return s

    def t_full(self):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN + "\n\nTesty dobiorą się do adaptera same."); return
        if self._busy():
            return
        ans = messagebox.askyesnocancel("Wszystkie testy", "Czy silnik PRACUJE?\n\nTak = silnik pracuje (dojdzie test sondy O2)\n"
                                        "Nie = tylko zapłon ON\nAnuluj = przerwij\n\nTest trwa kilka minut. Nie kasuje błędów.")
        if ans is None:
            return
        be = self.be; kind = be.kind; cur = {"be": be}; B = lambda: cur["be"]; stop = self.stop_evt.is_set; o2s = self._o2_seconds()
        nsn = self._snaps_n(); bpids = self._pids_for_bench()      # pola okna czytane w watku GUI, nie w watku testow
        cond = "silnik pracuje" if ans else "zapłon ON, silnik wyłączony"
        port = "SYMULATOR" if self.sim_var.get() else (self.mac_var.get().strip() or (self.port_cb.get().split() or ["?"])[0])
        lines = []; cap = []
        def out(s):
            lines.append(s); cap.append(s); self.test_out(s)
        def ident():
            for c in ("ATI", "AT@1", "ATRV", "ATDP"):
                out(f"  {c:5s} -> {' | '.join(B().link.cmd(c)[0])}")
        def bench():
            R = E.bench_elm(B(), out, bpids, 12, stop)
            if R.get("recommendations"):
                p = os.path.join(LOG_DIR, f"carscanner_rekomendacje_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt")
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(R["recommendations"]))
                out(f"Rekomendacje zapisane: {p}")
        def scan():
            sn = K.honda_mem_scan(B().link, out, nsn, stop, self._mem_csv(), f"wszystkie testy: {cond}")
            if sn:
                self.mem_last = sn
            B().link.close()
        def honda_then_obd(fn):                          # po protokole Hondy powrot do OBD2 (KKL)
            def run():
                try:
                    fn()
                finally:
                    try:
                        B().link.close()
                    except Exception:
                        self._ignored("Wszystkie testy: zamykanie sesji KKL")
            return run
        funcs = {
            "ident": ident, "echo": lambda: K.test_echo(B().link, out), "iso": lambda: K.test_iso(B().link, out, stop),
            "pids": lambda: E.scan_all(B(), out, stop), "dtc": lambda: E.read_dtc(B(), out),
            "o2": lambda: E.o2_test(B(), out, o2s, 0x14, LOG_DIR, stop),
            "sens": lambda: self._sensors_all(B(), out, stop),
            "hprobe": honda_then_obd(lambda: K.probe_honda(B().link, out, stop)), "mem": scan,
            "ediag": lambda: E.elm_diag(B(), out, stop), "ecuid": honda_then_obd(lambda: self._ecu_probe(B(), out)),
            "haf": honda_then_obd(lambda: self._af_variants(B(), out)),
            "hvs": honda_then_obd(lambda: K.honda_vs_obd(B().link, out, 6, stop)),
            "bkkl": lambda: E.bench_kkl(B(), out, 10, stop), "belm": bench,
            "helm": lambda: E.honda_via_elm(B(), out, stop),
            "mapref": lambda: self._mapref_job(B(), out, stop), "tpscal": lambda: self._tps_cal_job(B(), out, stop, False),
            "hbench": honda_then_obd(lambda: K.honda_bench(B().link, out, stop)),
            "hentry": honda_then_obd(lambda: K.honda_entry_analysis(B().link, out, stop)),
        }
        redo = bool(self.redo_known.get()); plan = self._step_plan(kind, bool(ans), redo)
        for key, name, run, why in plan:
            self._step_show(key, "todo" if run else "skip", why)
        steps = [(k, n) for k, n, run, _ in plan if run]
        def job():
            nonlocal plan, steps, cond
            t0 = time.time(); ok = []; facts = []; eng_on = bool(ans)
            rpm = None                                         # 5.9.1: stan silnika z RPM (010C), nie tylko z pytania
            try:
                d = B().get_pid(0x0C)
                if d and len(d) >= 2:
                    rpm = (d[0] * 256 + d[1]) / 4
            except Exception:
                rpm = None
            try:                                               # 5.15: ktore to ECU - fakty z bazy dotycza jednego
                d = B().get_pid(0x00)
                if d and len(d) >= 4:
                    self.ecu_id = bytes(d[:4]).hex().upper()
                    if self.ecu_id != ECU_ID:
                        out(f"! Inne ECU niż w bazie (0100 = {self.ecu_id}) – znane ustalenia o ECU nie są brane pod uwagę.")
                    plan = self._step_plan(kind, eng_on, redo); steps = [(k_, n_) for k_, n_, r_, _ in plan if r_]
            except Exception:
                self._ignored("Wszystkie testy: rozpoznanie ECU")
            if rpm is not None and (rpm >= 300) != bool(ans):
                run_now = eng_on = rpm >= 300
                out(f"! Wybrano: {cond}, a RPM = {rpm:.0f} – testy dobrane do odczytu: "
                    + ("silnik pracuje" if run_now else "silnik zgaszony"))
                cond = ("silnik pracuje" if run_now else "zapłon ON, silnik wyłączony") + f" (wykryto RPM {rpm:.0f})"
                plan = self._step_plan(kind, run_now, redo)
                for k_, n_, r_, w_ in plan:
                    self._step_set(k_, "todo" if r_ else "skip", w_)
                steps = [(k_, n_) for k_, n_, r_, _ in plan if r_]
            out(f"##### WSZYSTKIE TESTY {kind} · {cond} · {datetime.datetime.now():%Y-%m-%d %H:%M:%S} · aplikacja {APP_VER} #####")
            skipped = [(n, why) for _, n, run, why in plan if not run]
            if skipped:
                out("Pominięte: " + "; ".join(f"{n} ({why})" for n, why in skipped))
            for i, (key, name) in enumerate(steps, 1):
                if stop():
                    out("--- przerwano przez Stop ---"); break
                out(""); out(f"##### Krok {i}/{len(steps)}: {name} #####")
                self._step_set(key, "run", "trwa…"); cap.clear()
                try:
                    funcs[key]()
                    summ = None
                    try:
                        summ = self._step_summary(key, list(cap))
                    except Exception:
                        self._ignored("Wszystkie testy: podsumowanie kroku")
                    if summ and summ.startswith("pominięto"):          # 5.9.1: krok bez wyniku nie jest "wykonano"
                        ok.append((name, summ)); self._step_set(key, "skip", summ)
                    else:
                        ok.append((name, "wykonano" + (f" ({summ})" if summ else ""))); self._step_set(key, "ok", summ or "wykonano")
                        facts.append((key, summ))
                except K.Aborted:
                    out("--- przerwano przez Stop ---"); ok.append((name, "PRZERWANO")); self._step_set(key, "err", "przerwano"); break
                except OSError as ex:
                    out(f"! POLACZENIE ZERWANE w kroku: {ex}"); ok.append((name, "ZERWANE POŁĄCZENIE"))
                    self._step_set(key, "err", "zerwane połączenie")
                    if not self._reconnect(out):
                        break
                    cur["be"] = self.be
                except Exception:
                    out("! BLAD w kroku:\n" + traceback.format_exc()); ok.append((name, "BŁĄD")); self._step_set(key, "err", "błąd - patrz wyniki")
            out(""); out("##### PODSUMOWANIE #####")
            for name, st in ok:
                out(f"- {name}: {st}")
            p = os.path.join(LOG_DIR, f"raport_pelny_{kind}_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(f"Honda D16Y7 tester {APP_VER}\nadapter: {kind} ({port})\nwarunki: {cond}\n"
                         f"czas testu: {time.time() - t0:.0f} s\n\n" + "\n".join(lines) + "\n")
            out(f"Raport zapisany: {p}")
            for key, summ in facts:
                self.q.put(("dbstep", (key, summ, p, eng_on)))
            out("Teraz: 'Spakuj logi' i prześlij ZIP (albo pliki z folderu logs).")
        self._run(job, out, name="wszystkie testy")

    def t_o2(self):
        s = self._o2_seconds()
        self._run(lambda: E.o2_test(self.be, self.test_out, s, 0x14, LOG_DIR, self.stop_evt.is_set), self.test_out, name="test sondy O2")

    def pack_logs(self):
        """5.11: pakowanie w osobnym watku - okno nie stoi przy duzych logach."""
        with self.log_lock:
            try:
                self.logfile.flush()
            except (OSError, ValueError):
                self._ignored("flush logu")
        if getattr(self, "_packing", False):
            self.status.configure(text="Trwa: pakowanie logów. Poczekaj na koniec."); return
        self._packing = True; self.status.configure(text="pakuję logi…")
        db = self._db_text()

        def job():
            try:
                self._pack_job(db)
            except Exception:
                self.test_out("! Nie spakowano logów. " + self._plain(sys.exc_info()[1], "Spakuj logi"))
            finally:
                self._packing = False; self.q.put(("status", "gotowy"))
        threading.Thread(target=job, daemon=True, name="pakowanie").start()

    def _pack_job(self, db):
        cutoff = time.time() - 36 * 3600
        files = sorted(os.path.join(LOG_DIR, x) for x in os.listdir(LOG_DIR)
                       if not x.endswith(".zip") and os.path.isfile(os.path.join(LOG_DIR, x))
                       and os.path.getmtime(os.path.join(LOG_DIR, x)) >= cutoff)
        if not files:
            self.test_out("Spakuj logi: brak plików z ostatnich 36 h w folderze logs/."); return
        p = os.path.join(LOG_DIR, f"do_wyslania_{datetime.datetime.now():%Y%m%d_%H%M%S}.zip")
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(f, os.path.basename(f))
            if os.path.exists(CFG_PATH):
                z.write(CFG_PATH, os.path.basename(CFG_PATH))
            z.writestr("baza_auta.txt", db)
        self.test_out(f"Spakowano {len(files)} plików: {p}")
        self.q.put(("open", LOG_DIR))                       # Windows: otworz folder (w watku okna)

    # ================================================================ czujniki Car Scanner
    SENS_GRP = (("", "Wszystkie"), ("ecu", "Z ECU (OBD2)"), ("calc", "Wyliczane (szacunek)"), ("honda", "Honda (KKL)"), ("own", "Własne"),
                ("std", "Standard OBD2, których to ECU nie zgłasza"))

    def _build_sensors(self):
        f = self.tabs[TAB_SENS]; self.sens_sup = None; self.sens_vals = {}
        row = ttk.Frame(f); row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Szukaj").pack(side="left")
        self.sens_q = tk.StringVar(); e = ttk.Entry(row, textvariable=self.sens_q, width=16); e.pack(side="left", padx=6)
        self.sens_q.trace_add("write", lambda *a: self._sens_fill())
        self.sens_g = ttk.Combobox(row, width=22, state="readonly", values=[n for _, n in self.SENS_GRP]); self.sens_g.set("Wszystkie"); self.sens_g.pack(side="left")
        self.sens_g.bind("<<ComboboxSelected>>", lambda e: self._sens_fill())
        ttk.Button(row, text="Odczytaj", style="Accent.TButton", command=lambda: self.t_sens_read(False)).pack(side="left", padx=(12, 4))
        ttk.Button(row, text="Odczyt ciągły", command=lambda: self.t_sens_read(True)).pack(side="left")
        ttk.Button(row, text="■ Stop", command=self.stop).pack(side="left", padx=4)
        ttk.Button(row, text="Do Live (1–3)", command=self.sens_to_live).pack(side="left")
        ttk.Button(row, text="Wykryj z ECU", command=self.t_sens_sup).pack(side="right")
        mid = ttk.Frame(f); mid.pack(fill="both", expand=True)
        self.sens_tree = ttk.Treeview(mid, columns=("val", "unit", "req", "formula", "raw"), selectmode="extended")
        for c, t, wd in (("#0", "czujnik (nazwa jak w Car Scannerze)", 360), ("val", "wartość", 90), ("unit", "jedn.", 70), ("req", "Command", 90),
                         ("formula", "Formula", 200), ("raw", "odpowiedź", 170)):
            self.sens_tree.heading(c, text=t); self.sens_tree.column(c, width=wd, stretch=(c in ("#0", "formula")))
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.sens_tree.yview); self.sens_tree.configure(yscrollcommand=sb.set)
        self.sens_tree.pack(side="left", fill="both", expand=True); sb.pack(side="left", fill="y")
        self.sens_tree.tag_configure("grp", background=PANEL, foreground=ACC, font=("Segoe UI Semibold", 9))
        self.sens_tree.tag_configure("calc", foreground=GREEN); self.sens_tree.tag_configure("std", foreground=MUTED); self.sens_tree.tag_configure("odd", background="#15171b")
        self.sens_tree.bind("<<TreeviewSelect>>", lambda e: self._sens_load()); self.sens_tree.bind("<Double-1>", lambda e: self.t_sens_read(False))
        lf = ttk.LabelFrame(f, text="Czujnik własny – pola jak w Car Scannerze; Header pusty = 686AF1, dodatkowo bit(A,3)", padding=8); lf.pack(fill="x", pady=(6, 4))
        self.sens_vars = {}
        for i, (key, lab, w) in enumerate((("name", "Name", 26), ("header", "Header", 8), ("req", "Command", 8),
                                           ("formula", "Formula", 22), ("unit", "Unit", 6))):
            ttk.Label(lf, text=lab, style="Muted.TLabel").grid(row=0, column=i, sticky="w", padx=(0, 8))
            v = tk.StringVar(); self.sens_vars[key] = v
            ttk.Entry(lf, textvariable=v, width=w).grid(row=1, column=i, sticky="w", padx=(0, 8))
        for j, (txt, fn) in enumerate((("Test 10×", lambda: self.t_sensor(10)), ("Zapisz", self._sens_save), ("Usuń", self._sens_del))):
            ttk.Button(lf, text=txt, command=fn).grid(row=1, column=5 + j, padx=(0, 4))
        box, self.sensbox = self._textbox(f, height=6); box.pack(fill="x")
        self._sens_refresh()

    def sens_out(self, s):
        self._log(s); self.q.put(("sens", s))

    def _sens_refresh(self, pick=None):
        self.sens_cat = {x["id"]: x for x in E.sensor_catalog(self.sens_sup, self.cfg["sensors"])}
        self._sens_fill()
        if pick:
            i = next((k for k, x in self.sens_cat.items() if x["grp"] == "own" and x["name"] == pick), None)
            if i and self.sens_tree.exists(i):
                self.sens_tree.selection_set(i); self.sens_tree.see(i)

    def _sens_fill(self):
        t = self.sens_tree; keep = t.selection(); t.delete(*t.get_children()); q = self.sens_q.get().strip().lower()
        want = next(k for k, n in self.SENS_GRP if n == self.sens_g.get())
        for g, title in self.SENS_GRP[1:]:
            xs = [x for x in self.sens_cat.values() if x["grp"] == g and want in ("", g) and (not q or q in (x["name"] + " " + x["req"]).lower())]
            if not xs:
                continue
            t.insert("", "end", iid="g_" + g, text=f"{title}  ({len(xs)})", open=g != "std" or bool(q) or want == g, tags=("grp",))
            for i, x in enumerate(xs):
                v, raw = self.sens_vals.get(x["id"], ("", ""))
                t.insert("g_" + g, "end", iid=x["id"], text=x["name"], values=(v, x["unit"], x["req"] if x["kind"] != "calc" else "–", x["formula"], raw),
                         tags=((g,) if g in ("calc", "std") else ()) + (("odd",) if i % 2 else ()))
        t.selection_set([i for i in keep if t.exists(i)])

    def _sens_sel(self):
        return [self.sens_cat[i] for i in self.sens_tree.selection() if i in self.sens_cat]

    def _sens_load(self):
        """Zaznaczony czujnik OBD albo wlasny -> pola edycji (mozna go skopiowac jako wlasny)."""
        x = next(iter(self._sens_sel()), None)
        if x and x["kind"] in ("obd", "own"):
            for k, v in self.sens_vars.items():
                v.set(x.get(k, ""))

    def t_sens_read(self, loop):
        xs = self._sens_sel()
        if not xs:
            messagebox.showinfo("Czujniki", "Nie wybrano czujnika.\n\nZaznacz go na liście (Ctrl+klik wybiera kilka) i kliknij ponownie."); return
        def job():
            n = 0; t0 = time.perf_counter()
            while not self.stop_evt.is_set():
                cache = {}
                for x in xs:
                    if self.stop_evt.is_set():
                        break
                    try:
                        v, raw, _ = E.read_catalog(self.be, x, cache)
                    except (ValueError, ZeroDivisionError) as ex:
                        v, raw = None, f"formuła: {ex}"
                    n += 1; self.q.put(("sensval", (x["id"], "–" if v is None else f"{v:.2f}".rstrip("0").rstrip("."), raw)))
                if not loop:
                    break
            self.sens_out(f"odczytano {n} w {time.perf_counter() - t0:.1f} s")
        self._run(job, self.sens_out, name="odczyt czujników")

    def t_sens_sup(self):
        def job():
            sup = {p for p in E.scan_all(self.be, self.sens_out, self.stop_evt.is_set)}
            if sup:
                self.sens_sup = sup; self.q.put(("senscat", None))
        self._run(job, self.sens_out, name="wykrywanie czujników")

    def sens_to_live(self):
        """Zaznaczone 1-3 czujniki -> tryb szybki w Live."""
        kind = self._test_kind(); names = self._live_names(kind); inv = {v: k for k, v in names.items()}; pick = []
        for x in self._sens_sel():
            a = x.get("pid") if kind == "ELM" else x.get("addr")
            if a in inv:
                pick.append(inv[a])
        if not pick:
            messagebox.showinfo("Do Live", "Wybranych czujników nie da się pokazać w Live. Zaznacz 1–3 czujniki " + ("z grupy 'Z ECU (OBD2)'." if kind == "ELM" else "z grupy 'Honda (KKL)'.")); return
        self.live_mode_var.set("fast3"); self._live_mode_refresh()
        for i, c in enumerate(self.fast3):
            c.set(pick[i] if i < len(pick) else "—")
        self.tabs["Live"].master.select(self.tabs["Live"])

    def _sens_cur(self):
        return {k: v.get().strip() for k, v in self.sens_vars.items()}

    def _sens_save(self):
        s = self._sens_cur()
        if not s["name"] or not K.parse_hex(s["req"]):
            messagebox.showwarning("Czujnik własny", "Nie zapisano: brakuje nazwy albo komendy.\n\nWypełnij pola Name i Command tak jak w Car Scannerze."); return
        try:
            E.eval_formula(s["formula"], bytes(8))
        except Exception as ex:
            self._plain(ex, "formuła czujnika"); messagebox.showerror("Czujnik własny", "Nie zapisano: formuła ma błąd.\n\nUżyj liter A–D, liczb i działań, np. (A*256+B)/4."); return
        self.cfg["sensors"] = [x for x in self.cfg["sensors"] if x["name"] != s["name"]] + [s]
        self.save_cfg(); self._sens_refresh(s["name"])

    def _sens_del(self):
        n = self.sens_vars["name"].get().strip()
        self.cfg["sensors"] = [x for x in self.cfg["sensors"] if x["name"] != n]; self.save_cfg(); self._sens_refresh()

    def t_sensor(self, n):
        s = self._sens_cur()
        self._run(lambda: E.sensor_test(self.be, self.sens_out, s["name"] or "czujnik", s["header"], s["req"],
                                        s["formula"], s["unit"], n, self.stop_evt.is_set), self.sens_out, name="test czujnika")

    def _sensors_all(self, be, out, stop):
        out(f"=== Czujniki z listy ({len(self.cfg['sensors'])}) ===")
        for s in list(self.cfg["sensors"]):
            if stop():
                break
            E.sensor_test(be, out, s["name"], s.get("header", ""), s["req"], s.get("formula", "A"), s.get("unit", ""), 3, stop)

    # ================================================================ live
    def _make_tiles(self, names):
        for w in self.tiles_fr.winfo_children():
            w.destroy()
        self.tiles = {}; self._tile_cache = {}
        for c in range(9):
            self.tiles_fr.grid_columnconfigure(c, weight=0, uniform="")
        n_ = len(names); ncol = n_ if n_ <= 3 else (6 if n_ <= 12 else (7 if n_ <= 14 else 8)); big = n_ <= 3
        for i, n in enumerate(names):
            card = tk.Frame(self.tiles_fr, bg=CARD, cursor="hand2"); card.grid(row=i // ncol, column=i % ncol, padx=3, pady=3, sticky="nsew")
            self.tiles_fr.grid_columnconfigure(i % ncol, weight=1, uniform="live")
            stripe = tk.Frame(card, bg=ACC, width=4); stripe.pack(side="left", fill="y")
            inner = tk.Frame(card, bg=CARD, padx=8, pady=4); inner.pack(side="left", fill="both", expand=True)
            a = tk.Label(inner, text=f"{n}  {UNITS.get(n.split('_')[0], '')}", bg=CARD, fg=MUTED, font=("Segoe UI", 10 if big else 9)); a._nowrap = True; a.pack(anchor="w")
            val = tk.Label(inner, text="--", bg=CARD, fg=FG, font=("Segoe UI Semibold", 40 if big else 19)); val.pack(anchor="w")
            mm = tk.Label(inner, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 8)); mm.pack(anchor="w")
            for w in (card, stripe, inner, a, val, mm):
                w.bind("<Button-1>", lambda e, n=n: self._tile_click(n))
            self.tiles[n] = (stripe, val, mm)

    def _bind_marker_keys(self):
        """Spacja albo M = znacznik. Spacja nie 'klika' przycisku z fokusem
        w glownym oknie (inaczej mogla np. zatrzymac trase). Pola tekstowe dzialaja normalnie."""
        typing = ("Entry", "TEntry", "TCombobox", "Spinbox", "TSpinbox")

        def on_key(e):
            w = e.widget
            try:
                cls = w.winfo_class(); top = w.winfo_toplevel()
            except Exception:
                return None
            if cls in typing:
                return None
            if top is not self.root:                     # inne okna (np. edycja presetow): domyslne zachowanie
                if e.keysym == "space" and cls in ("TButton", "Button", "TCheckbutton", "Checkbutton",
                                                   "TRadiobutton", "Radiobutton") and hasattr(w, "invoke"):
                    w.invoke(); return "break"
                return None
            if time.time() - self._mark_last > 0.4:      # przytrzymany klawisz = jeden znacznik
                self._mark_last = time.time(); self.add_marker()
            return "break"

        for seq in ("<KeyPress-space>", "<KeyPress-m>", "<KeyPress-M>"):
            self.root.bind_all(seq, on_key)
            for cls in ("TButton", "Button", "TCheckbutton", "Checkbutton", "TRadiobutton", "Radiobutton", "Treeview"):
                self.root.bind_class(cls, seq, on_key)
            for t in self._log_boxes:
                t.bind(seq, on_key)

    def add_marker(self):
        """Znacznik zdarzenia (spacja / M). Zapis w CSV jako PID 'Znacznik' + linia na wykresie."""
        with self.live_lock:
            self.marker_n += 1; n = self.marker_n
            self.pending_marks.append((time.time(), n))
            self.live_marks.append(time.time())
        self.status.configure(text=f"znacznik M{n} ({datetime.datetime.now():%H:%M:%S})")
        self._log(f"ZNACZNIK M{n}")

    def _flush_marks(self, w):
        with self.live_lock:
            marks, self.pending_marks = self.pending_marks, []
        for ts, n in marks:
            if w:
                w.write(CS.MARKER, n, "", ts)

    def _live_reset(self, names):
        self._make_tiles(names)
        for _, c in enumerate(self.chart_cbs):
            c.configure(values=["—"] + names)
            if c.get() not in names:
                c.set("—")
        if all(c.get() == "—" for c in self.chart_cbs):
            for c, n in zip(self.chart_cbs, names[:3]):
                c.set(n)
        with self.live_lock:
            self.live_vals = {}; self.live_minmax = {}; self.live_hist.clear(); self.live_stats = ""
            self.live_marks = []; self.pending_marks = []; self.live_t0 = time.time(); self.live_flags = {}

    def _live_publish(self, named, el, stats, new=None):
        """named: wszystkie wartosci (kafelki); new: tylko swiezo odczytane (punkty wykresu), domyslnie wszystkie."""
        with self.live_lock:
            self.live_vals = dict(named); self.live_hist.append((el, dict(new if new is not None else named)))
            now = time.monotonic()
            for n in (new if new is not None else named):
                self.live_rate.setdefault(n, deque(maxlen=8)).append(now)
            for n, v in (new if new is not None else named).items():
                lo, hi = self.live_minmax.get(n, (v, v)); self.live_minmax[n] = (min(lo, v), max(hi, v))
            if stats:
                self.live_stats = stats

    def live_start(self):
        """Zrodlo = podlaczony adapter (KKL -> protokol Hondy, ELM -> OBD2)."""
        self.cfg["csv"] = self.csv_var.get(); self.cfg["live_mode"] = self.live_mode_var.get()
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return
        if self._busy():
            return
        m = self.live_mode_var.get()
        if m == "fast3":
            return self._live_fast()
        p = T.all_profiles(self.cfg).get(self.cfg.get("live_profile")) if m == "profile" else None
        if p and self._prof_applied != (self.cfg["live_profile"], self.be.kind) and any(c.get() not in ("—", *(self._sig_tile(s, self.be.kind) for s in p["main"] + p["side"]), "TFT", "IDC", *POWER_TILES) for c in self.chart_cbs):
            self._prof_apply()                             # zapisane serie wykresu nie pasuja do profilu albo adaptera
        return self._live_honda(p) if self.be.kind == "KKL" else self._live_obd(p)

    @staticmethod
    def _honda_plan(addrs):
        """Najkrotsze odczyty Hondy dla podanych {adres: ile bajtow}: jeden blok na strone 16 B, tylko od pierwszego do ostatniego bajtu."""
        pg = {}
        for a, n in addrs.items():
            lo, hi = pg.get(a & 0xF0, (a, a + n)); pg[a & 0xF0] = (min(lo, a), max(hi, a + n))
        return [(lo, hi - lo) for lo, hi in pg.values()]

    def _live_fast(self):
        """Tryb szybki: czyta wylacznie wybrane 1-3 wartosci - bez odczytu startowego, napiecia, flag i wartosci wyliczanych."""
        kind = self.be.kind; allv = self._live_names(kind); names = list(dict.fromkeys(c.get() for c in self.fast3 if c.get() in allv))
        self.cfg["live3_" + kind] = [c.get() for c in self.fast3]; self.save_cfg()
        if not names:
            messagebox.showwarning("Live", "Nie wybrano żadnej wartości.\n\nWybierz 1–3 wartości z list obok profilu i kliknij Start."); return
        self._live_reset(names)
        for c, n in zip(self.chart_cbs, names + ["—"] * 4):
            c.set(n)
        use_csv = self.csv_var.get()
        n_q = len(names) if kind == "ELM" else len(self._honda_plan({allv[n]: K.HONDA_SENSORS[allv[n]][2] for n in names}))
        self._live_begin({n: n_q * (T.T_ELM if kind == "ELM" else (T.HONDA_MS + self._pause_ms()) / 1000) for n in names})
        def job():
            w = None; t0 = time.perf_counter(); named = {}; cnt = {n: 0 for n in names}; fails = 0; tw = deque(maxlen=40)
            if use_csv:
                w = CS.CsvWriter(LOG_DIR); self.last_csv = w.path; self.test_out(f"Live szybki: {', '.join(names)} → {w.path}")
            plan = self._honda_plan({allv[n]: K.HONDA_SENSORS[allv[n]][2] for n in names}) if kind == "KKL" else [allv[n] for n in names]
            i = 0
            try:
                while not self.stop_evt.is_set():
                    be = self.be
                    try:
                        new = {}; q = plan[i % len(plan)]; i += 1
                        if kind == "KKL":
                            k = be.link
                            if not k.honda_alive() and not k.honda_enter(out=self.test_out)[0]:
                                fails += 1
                                if fails >= 3:
                                    self.test_out("! brak wejścia w tryb Hondy (zapłon ON?)"); break
                                continue
                            d, _ = k.honda_read(*q)
                            if d is not None:
                                v = K.honda_values({q[0] + j: b for j, b in enumerate(d)}); new = {n: v[n] for n in names if n in v}
                        else:
                            d = be.get_pid(q)
                            if d is not None:
                                x = float(d[0]) if q == 0x03 else K.pid_value(q, d)     # 0103: kod petli paliwa
                                if x is not None:
                                    new = {K.pid_name(q): x}
                        self._flush_marks(w)
                        if not new:
                            fails += 1
                            if fails >= 3:
                                self.test_out("Live: 3 błędy z rzędu → ponowna inicjalizacja"); (k.close if kind == "KKL" else be.reinit)(); fails = 0
                            continue
                        fails = 0; ts = time.time()
                        for n, v in new.items():
                            cnt[n] += 1
                            if w:
                                nm, u = (CS.HONDA_CSV.get(n, (CS.HONDA_PREFIX + n, "")) if kind == "KKL"
                                         else (T.FUELSYS if allv[n] == 0x03 else CS.CS_NAMES[allv[n]]))
                                w.write(nm, float(v), u, ts)
                        named.update(new); el = time.perf_counter() - t0; tw.append(time.perf_counter())
                        hz = (len(tw) - 1) / (tw[-1] - tw[0]) if len(tw) > 2 else 0.0
                        self._live_publish(named, el, f"{hz:.1f} odczytów/s · każda wartość co {len(plan) / hz:.2f} s" if hz else "", new)
                    except OSError as ex:
                        self.test_out(f"! Live: połączenie zerwane ({ex}) - łączę ponownie")
                        if not self._reconnect(self.test_out):
                            break
            finally:
                self._flush_marks(w)
                if w:
                    w.close(); self.test_out(f"Zapisano {w.rows} wierszy: {w.path}")
                if kind == "KKL":
                    try:
                        self.be.link.close()
                    except Exception:
                        self._ignored("Live szybki: zamykanie sesji")
                self.live_on = False; self.test_out("Live zatrzymany. " + self.live_stats)
        self._run(job, self.test_out, name="Live")

    def _live_honda(self, prof=None):
        """Live w protokole Hondy (KKL). 5.14: bloki z profilu; bez profilu - bloki z Ustawien."""
        raw_addrs = [int(x, 16) for x in str(self.cfg.get("honda_raw", "")).replace(" ", "").split(",") if x]
        if prof:
            sm, ss = T.profile_signals(prof, "HONDA"); blocks, slow = T.honda_split(sm, ss); slow_every = 1
            names = [n for n in dict.fromkeys(self._sig_tile(s, "KKL") for s in sm + ss)]
            avail = set(names); fc = {self._sig_tile(s, "KKL"): x for s, x in T.forecast(prof, "HONDA", self._pause_ms()).items()}
        else:
            slow_every = 4                                 # wolne bloki (petla, obciazenie, B1S2, cel jalowego) - 1 na 4 cykle
            try:
                blocks = K.parse_blocks(self.cfg.get("honda_blocks"))
            except ValueError as ex:
                self._plain(ex, "bloki Hondy"); messagebox.showerror("Live", "Lista bloków Hondy w Ustawieniach jest niepoprawna.\n\nWybierz profil (np. Jazda) albo popraw pole „Bloki Live”."); return
            try:
                slow = K.parse_blocks(self.cfg.get("honda_slow_blocks")) if str(self.cfg.get("honda_slow_blocks", "")).strip() else []
            except ValueError as ex:
                self._plain(ex, "wolne bloki Hondy"); messagebox.showerror("Live", "Lista wolnych bloków Hondy w Ustawieniach jest niepoprawna.\n\nWybierz profil (np. Jazda) albo popraw pole „Bloki co 4. cykl”."); return
            covered = {a + i for a, n in blocks + slow for i in range(n)}
            avail = {nm for a, (nm, _, n, _, _) in K.HONDA_SENSORS.items() if all(a + i in covered for i in range(n))}
            names = [n for n in HONDA_TILES if n in avail]
            tb = (T.HONDA_MS + self._pause_ms()) / 1000; cyc_s = (len(blocks) + (0.25 if slow else 0)) * tb; fa = {a + i for a, n in blocks for i in range(n)}
            fc = {nm: cyc_s if a in fa else cyc_s * 4 * max(len(slow), 1) for a, (nm, *_ ) in K.HONDA_SENSORS.items()}
        calc = {"TFT": ({"STFT", "LTFT"}, "STFT"), "IDC": ({"Wtrysk", "RPM"}, "RPM")}
        for n, (need, by) in calc.items():
            if need <= avail:
                names.append(n); fc[n] = fc.get(by, 0.2)
        if {"RPM", "MAP"} <= avail:
            pw_t = [n for n in POWER_TILES if n != "L/100km" or "Speed" in avail]; names += pw_t; fc.update({n: max(fc.get("RPM", 0.2), fc.get("MAP", 0.2)) for n in pw_t})
        if not names:
            messagebox.showwarning("Live", "Z wybranych danych nie da się nic pokazać.\n\nWybierz inny profil, np. Jazda."); return
        # gwarancje minimum: temperatura, napiecie, LTFT i flagi (MIL), gdy nie ma ich w profilu
        cov = {a + i for a, n in blocks + slow for i in range(n)}
        guard = [(q, iv) for q, iv in (((0x08, 8), 20.0), ((0x10, 1), 20.0), ((0x17, 1), 20.0), ((0x22, 1), 30.0)) if q[0] not in cov]
        self._live_begin({n: fc.get(n, 1.0) for n in names})
        self._live_reset(names)
        use_csv = self.csv_var.get()
        def job():
            be = self.be; link = be.link; cyc = 0; t0 = time.perf_counter(); w = None; bad_cycles = 0; fails_enter = 0
            req = deque(maxlen=60); first = True; mslow = {}; fl_prev = {}; fl_t = 0.0; nslow = 0; gt = {}; tile = set(names)
            if use_csv:
                w = CS.CsvWriter(LOG_DIR); self.last_csv = w.path
                self.test_out(f"Live Honda CSV (format Car Scanner, nazwy 'Honda: ...'): {w.path}")
            try:
                while not self.stop_evt.is_set():
                    try:
                        if not link.honda_alive():
                            self.test_out("Live Honda: wejście w tryb Hondy (ISO 5 baud + ramka AF/F5)…")
                            ok, _ = link.honda_enter(out=self.test_out)
                            if not ok:
                                fails_enter += 1
                                if fails_enter >= 3:
                                    self.test_out("! Live Honda: 3 nieudane wejścia (zapłon ON? kabel?). Przerwano."); break
                                continue
                            fails_enter = 0
                        if first:                         # pierwszy zapis = cala pamiec 00..FF
                            first = False
                            self._honda_full_read(link, w, raw_addrs)
                        mem = {}; bad = 0; extra = []; now = time.perf_counter()
                        if slow and cyc % slow_every == 0:  # jeden wolny blok na cykl (profil) albo co 4 cykle
                            extra.append(slow[nslow % len(slow)]); nslow += 1
                        due = next((q for q, iv in guard if now - gt.get(q, -1e9) >= iv), None)
                        if due:
                            gt[due] = now; extra.append(due)
                        fr_slow = set()
                        for a, n in extra:
                            d, _ = link.honda_read(a, n)
                            if d is not None:
                                mslow.update({a + i: b for i, b in enumerate(d)}); fr_slow |= {a + i for i in range(n)}
                        for a, n in blocks:
                            if self.stop_evt.is_set():
                                break
                            t = time.perf_counter(); d, _ = link.honda_read(a, n); req.append(time.perf_counter() - t)
                            if d is None:
                                bad += 1; continue
                            for i, b in enumerate(d):
                                mem[a + i] = b
                        self._flush_marks(w)
                        if bad:
                            bad_cycles += 1
                            if bad_cycles >= 2:
                                self.test_out("Live Honda: 2 cykle z błędami -> ponowne wejście"); link.close(); bad_cycles = 0
                            if not mem:
                                continue
                        else:
                            bad_cycles = 0
                        fresh = set(mem) | fr_slow; mem = {**mslow, **mem}
                        vals = K.honda_values(mem); named = dict(vals); named.update(K.honda_calc(vals))
                        new_n = {nm for a, (nm, *_ ) in K.HONDA_SENSORS.items() if a in fresh and nm in vals}      # 5.14: tylko odczyty z tego cyklu
                        new_n |= {n for n, by in (("TFT", "STFT"), ("IDC", "RPM")) if n in named and by in new_n and (n == "TFT" or "Wtrysk" in new_n)}
                        ts = time.time()
                        fl = K.honda_flags({a: mem[a] for a in fresh})     # flagi z tego cyklu - do CSV przy zmianie i co 5 s
                        self._alm_put(rpm=named.get("RPM") if "RPM" in new_n else None, ect=named.get("ECT") if "ECT" in new_n else None,
                                      volt=named.get("Bateria") if "Bateria" in new_n else None, tft=named.get("TFT") if "TFT" in new_n else None, mil=fl.get("mil"))
                        with self.live_lock:
                            if fl:
                                self.live_flags = fl
                        if w:
                            every = time.perf_counter() - fl_t > 5
                            for k, v in fl.items():
                                if every or fl_prev.get(k) != v:
                                    w.write(K.FLAG_PREFIX + k, v, "", ts)
                            if every and fl:
                                fl_t = time.perf_counter()
                        fl_prev = fl or fl_prev
                        try:
                            pw = power_named(P.from_honda(named))
                        except Exception:
                            pw = {}
                        if w:
                            for k, v in named.items():
                                if k not in new_n:
                                    continue               # bez kopii starych wartosci (5.14: takze przy kilku wolnych blokach)
                                nm, unit = CS.HONDA_CSV.get(k, (CS.HONDA_PREFIX + k, ""))
                                w.write(nm, float(v), unit, ts)
                            for a in raw_addrs:
                                if a in fresh and a in mem:
                                    w.write(f"Honda raw 0x{a:02X}", mem[a], "", ts)
                        cyc += 1; el = time.perf_counter() - t0
                        stats = (f"KKL Honda: cykl {el / cyc * 1000:.0f} ms ({cyc / el:.1f} Hz) · {len(blocks)} zapytań/cykl · "
                                 f"zapytanie śr. {sum(req) / max(len(req), 1) * 1000:.0f} ms · cykli {cyc}")
                        named.update(pw)
                        if {"RPM", "MAP"} <= new_n:
                            new_n |= set(pw)
                        named = {k: v for k, v in named.items() if k in tile}
                        self._live_publish(named, el, stats, {k: v for k, v in named.items() if k in new_n})
                    except OSError as ex:
                        self.test_out(f"! Live Honda: połączenie zerwane ({ex}) - łączę ponownie")
                        if not self._reconnect(self.test_out):
                            break
                        be = self.be; link = be.link
            finally:
                self._flush_marks(w)
                if w:
                    w.close(); self.test_out(f"Zapisano {w.rows} wierszy: {w.path}")
                try:
                    link.close()
                except Exception:
                    self._ignored("Live Honda: zamykanie sesji")
                self.live_on = False; self.test_out("Live zatrzymany. " + self.live_stats)
        self._run(job, self.test_out, name="Live")

    HONDA_FLAG_ADDRS = (0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x18, 0x19, 0x27, 0x28, 0x29, 0x3C)

    def _honda_full_read(self, link, w, raw_addrs):
        """jednorazowy odczyt pamieci Hondy 00..FF na starcie Live (KKL). Wartosci + surowe bajty do CSV,
        pelny zrzut do pliku *_pamiec_start.txt."""
        t = time.perf_counter(); ts = time.time()
        mem, nf = K.honda_read_blocks(link, [(a, 0x10) for a in range(0x00, 0x100, 0x10)])
        if not mem:
            self.test_out("  odczyt startowy Hondy: brak danych (kontynuuję zwykły odczyt)"); return
        vals = K.honda_values(mem); vals.update(K.honda_calc(vals))
        if w:
            for k, v in vals.items():
                nm, unit = CS.HONDA_CSV.get(k, (CS.HONDA_PREFIX + k, ""))
                w.write(nm, float(v), unit, ts)
            for a in sorted(set(raw_addrs) | set(self.HONDA_FLAG_ADDRS)):
                if a in mem:
                    w.write(f"Honda raw 0x{a:02X}", mem[a], "", ts)
        base = os.path.splitext(w.path)[0] if w else os.path.join(LOG_DIR, f"honda_{datetime.datetime.now():%Y%m%d_%H%M%S}")
        try:
            with open(base + "_pamiec_start.txt", "w", encoding="utf-8") as fh:
                fh.write("       +0 +1 +2 +3 +4 +5 +6 +7 +8 +9 +A +B +C +D +E +F\n")
                for row in range(0, 0x100, 0x10):
                    fh.write(f"  {row:02X}:  " + " ".join(f"{mem[row + i]:02X}" if row + i in mem else "--" for i in range(16)) + "\n")
                fh.write("\n" + "\n".join(K.decode_mem(mem)) + "\n")
        except OSError:
            self._ignored("zapis *_pamiec_start.txt")
        self.test_out(f"  odczyt startowy Hondy: {len(mem)} bajtów 00..FF w {time.perf_counter() - t:.1f} s "
                      f"(bloki bez odpowiedzi: {nf}) → CSV + {os.path.basename(base)}_pamiec_start.txt")

    VOLT_ID = -1                                   # pseudo-PID: napiecie z adaptera (ATRV)

    def _live_obd(self, prof=None):
        """Live OBD2 (ELM). 5.14: glowne w kazdym cyklu, towarzyszace po jednym na cykl; lista z profilu albo z "Zaawansowane"."""
        self.cfg["b1s2"] = bool(self.b1s2_var.get()); V = self.VOLT_ID; seq = None; every = 1
        idp = lambda s: V if s == "volt" else T.SIGNALS[s][1]
        if prof:
            sm, ss = T.profile_signals(prof, "ELM"); fast = [idp(s) for s in sm]; slow = [idp(s) for s in ss]
            seq = [idp(s) for s in prof["seq"]] if prof.get("seq") else None
            fc = {idp(s): x for s, x in T.forecast(prof, "ELM").items()}
        else:
            fast = parse_pids(self.fast_var.get()); slow = parse_pids(self.slow_var.get())
            if self.cfg["b1s2"]:                          # checkbox B1S2 dodaje sonde do wolnych
                if 0x15 not in fast + slow:
                    slow = slow + [0x15]
            else:
                fast = [p for p in fast if p != 0x15]; slow = [p for p in slow if p != 0x15]
            try:
                every = max(1, int(self.every_var.get()))
            except ValueError:
                every = 10
            if not fast:
                messagebox.showwarning("Live", "Lista danych jest pusta.\n\nWybierz profil (np. Jazda) albo uzupełnij pole „szybkie PID”."); return
            self.cfg.update({"fast": self.fast_var.get(), "slow": self.slow_var.get(), "slow_every": every})
            m_ = (len(fast) + (1 / every if slow else 0)) * T.T_ELM; fc = {**{p: m_ for p in fast}, **{p: m_ * every * len(slow) for p in slow}}
        pids = list(dict.fromkeys(fast + slow)); nm = lambda p: "Bateria" if p == V else K.pid_name(p)
        targets = {nm(p): fc.get(p, 1.0) for p in pids}; calc = []
        if {0x06, 0x07} <= set(pids):
            calc.append("TFT"); targets["TFT"] = fc[0x06]
        if {0x0B, 0x0C, 0x0F} <= set(pids):
            calc.append("IDC"); targets["IDC"] = max(fc[0x0B], fc[0x0C])
        if {0x0B, 0x0C} <= set(pids):
            for n in POWER_TILES:
                if n != "L/100km" or 0x0D in pids:
                    calc.append(n); targets[n] = max(fc[0x0B], fc[0x0C])
        names = [nm(p) for p in pids] + calc
        lim = T.fresh_limits(prof, "ELM") if prof else dict(T.FRESH_MAX)
        guard = [(p, iv) for p, iv in ((0x01, 60.0), (V, 20.0), (0x05, 20.0), (0x07, 30.0)) if p not in pids]      # gwarancje minimum i alarmy
        self._live_begin(targets)
        self._live_reset(names)
        use_csv = self.csv_var.get()
        def job():
            be = self.be; vals = {}; times = {}; cyc = 0; fails = 0; t0 = time.perf_counter(); w = None; nslow = 0; tread = {}
            if use_csv:
                w = CS.CsvWriter(LOG_DIR); self.last_csv = w.path
                self.test_out(f"Live CSV (format Car Scanner): {w.path}")
            # pierwszy zapis = wszystkie PID-y zgloszone przez ECU (+ MIL, petla paliwa, napiecie)
            try:
                self.test_out("Live: odczyt startowy - wszystkie dane ECU (kilka sekund)…"); ts0 = time.perf_counter()
                v0, sup, n0 = T.full_obd_read(be, w or _NullWriter(), self.test_out, stop=self.stop_evt.is_set)
                for p, v in v0.items():
                    if p == 0x01:
                        continue
                    vals[p] = v; tread[p] = time.perf_counter()
                self.test_out(f"  odczyt startowy: {n0} PID-ów w {time.perf_counter() - ts0:.1f} s; ECU zgłasza: "
                              + " ".join(f"{p:02X}" for p in sorted(sup)))
            except K.Aborted:
                raise
            except Exception as ex:
                self.test_out(f"  (odczyt startowy pominięty: {type(ex).__name__}: {ex})")
            gt = {}; tile = set(names)
            try:
                while not self.stop_evt.is_set():
                    try:
                        got = set(); extra = []         # wolne po jednym na cykl, bez zaciec co N cykli
                        if slow and cyc % every == 0:
                            extra = [slow[nslow % len(slow)]]; nslow += 1
                        todo = [seq[cyc % len(seq)]] if seq else fast + extra
                        now = time.perf_counter(); due = next((p for p, iv in guard if now - gt.get(p, -1e9) >= iv), None)
                        if due is not None:
                            gt[due] = now; todo = todo + [due]
                        for p in todo:
                            if self.stop_evt.is_set():
                                break
                            if p == V:
                                v = E.atrv_volts(be.link.cmd("ATRV", 2.0)[0]) if be.kind == "ELM" else None
                                if v is not None:
                                    vals[V] = v; got.add(V); self._alm_put(volt=v)
                                    if w:
                                        w.write(CS.VOLT, v, "V")
                                continue
                            t = time.perf_counter(); d = be.get_pid(p); times.setdefault(p, []).append(time.perf_counter() - t)
                            if d is None:
                                fails += 1
                                if fails >= 3:
                                    self.test_out("Live: 3 błędy z rzędu -> ponowna inicjalizacja"); be.reinit(); fails = 0
                                continue
                            fails = 0
                            if p == 0x01:                 # kontrolka i liczba kodow
                                self._alm_put(mil=d[0] >> 7, dtc=d[0] & 0x7F)
                                if w:
                                    w.write(T.T_DTC[0], d[0] & 0x7F, ""); w.write(T.T_MIL[0], d[0] >> 7, "")
                                continue
                            v = float(d[0]) if p == 0x03 else K.pid_value(p, d)
                            if v is not None:
                                vals[p] = v; tread[p] = time.perf_counter(); got.add(p)
                                if p == 0x03 and w:
                                    w.write(T.FUELSYS[0], v, T.FUELSYS[1])
                                elif w:
                                    self._csv_write(w, p, d, v, self._fresh(vals, tread, lim))
                        self._flush_marks(w)
                        cyc += 1; named = {nm(p): v for p, v in vals.items()}; fr = self._fresh(vals, tread, lim)
                        cv = K.calc_sensors(fr)           # 5.11: TFT / IDC / moc tylko ze swiezych skladnikow (jak Trasa)
                        try:
                            cv.update(power_named(P.from_obd(fr)))
                        except Exception:
                            self._ignored("Live: moc / spalanie")
                        by = {"TFT": {0x06}, "IDC": {0x0C, 0x0B}}
                        new = {nm(p) for p in got} | {n for n in cv if got & by.get(n, {0x0C, 0x0B})}
                        named.update(cv); named = {n: v for n, v in named.items() if n in tile}
                        self._alm_put(rpm=vals.get(0x0C) if 0x0C in got else None, ect=vals.get(0x05) if 0x05 in got else None, tft=cv.get("TFT") if 0x06 in got else None)
                        el = time.perf_counter() - t0
                        req = [sum(ts[-50:]) / len(ts[-50:]) * 1000 for ts in times.values() if ts]
                        stats = (f"{be.kind} OBD2: cykl {el / cyc * 1000:.0f} ms ({cyc / el:.1f} Hz) · "
                                 f"zapytanie śr. {sum(req) / len(req):.0f} ms · cykli {cyc}") if req else ""
                        self._live_publish(named, el, stats, {n: v for n, v in named.items() if n in new})
                    except OSError as ex:              # zerwane polaczenie -> ponowne laczenie, CSV pisze dalej
                        self.test_out(f"! Live: połączenie zerwane ({ex}) - łączę ponownie")
                        if not self._reconnect(self.test_out):
                            break
                        be = self.be; fails = 0
            finally:
                self._flush_marks(w)
                if w:
                    w.close(); self.test_out(f"Zapisano {w.rows} wierszy: {w.path}")
                self.live_on = False; self.test_out("Live zatrzymany. " + self.live_stats)
        self._run(job, self.test_out, name="Live")

    @staticmethod
    def _fresh(vals, tread, lim=None):
        """5.11: wartosci do wyliczen (TFT, IDC, moc) - bez skladnikow starszych niz T.FRESH_MAX (ta sama regula co w Trasie)."""
        now = time.perf_counter(); lim = lim or T.FRESH_MAX
        return {p: x for p, x in vals.items() if p not in lim or now - tread.get(p, -1e9) <= lim[p]}

    def _csv_write(self, w, p, d, v, vals):
        if p in CS.CS_NAMES:
            name, unit = CS.CS_NAMES[p]; w.write(name, float(v), unit)
            if p in CS.O2_STFT and len(d) >= 2 and d[1] != 0xFF:
                w.write(CS.O2_STFT[p], (d[1] - 128) * 100 / 128, "%")
        for name, val, unit in CS.derived_for(p, vals):
            w.write(name, float(val), unit)

    # ================================================================ trasa
    TRIP_MAIN = (("Prędkość", "km/h"), ("RPM", "rpm"), ("Dystans", "km"), ("Czas", "min"), ("Spalanie", "L/100km szac."), ("Moc", "KM szac."))
    TRIP_TILES = (("Faza", ""), ("Tryb", ""), ("Pętla", ""), ("ECT", "°C"), ("TFT", "%"), ("MAP", "kPa"), ("O2 B1S1", "V"), ("Napięcie", "V"),
                  ("Ładowanie", ""), ("Zapytań/s", ""))

    def _build_trip(self):
        f = self.tabs["Trasa"]; self.trip = None; self._trip_upd = 0.0
        row = ttk.Frame(f); row.pack(fill="x")
        ttk.Button(row, text="▶ Start trasy", style="Accent.TButton", command=self.trip_start).pack(side="left")
        ttk.Button(row, text="■ Stop", command=self.stop).pack(side="left", padx=4)
        ttk.Button(row, text="Znacznik (spacja / M)", command=self.add_marker).pack(side="left")
        ttk.Checkbutton(row, text="sonda B1S2", variable=self.b1s2_var, command=self._b1s2_changed).pack(side="left", padx=12)
        ttk.Label(row, text="KKL: dane Hondy co [s]", style="Muted.TLabel").pack(side="left", padx=(0, 3))
        self.trip_honda_var = tk.StringVar(value=str(self.cfg.get("trip_honda_s", 30)))
        ttk.Entry(row, textvariable=self.trip_honda_var, width=5).pack(side="left")
        ttk.Button(row, text="Raport z CSV…", command=self.trip_analyze_file).pack(side="right")
        ttk.Button(row, text="Ostatnia trasa", command=lambda: self.trip_analyze_file(getattr(self, "trip_csv", None) or "")).pack(side="right", padx=4)
        row2 = ttk.Frame(f); row2.pack(fill="x", pady=(4, 0))
        ttk.Button(row2, text="🚗 Dojazd (auto start / koniec)", style="Accent.TButton", command=self.commute_start).pack(side="left")
        ttk.Label(row2, text="Profil").pack(side="left", padx=(10, 4))
        self.trip_prof_cb = ttk.Combobox(row2, width=20, state="readonly"); self.trip_prof_cb.pack(side="left")
        self.trip_prof_cb.bind("<<ComboboxSelected>>", lambda e: self._trip_prof_pick())
        ttk.Button(row2, text="Ustawienia dojazdu…", command=self.commute_settings).pack(side="left", padx=6)
        ttk.Button(row2, text="Dodaj CSV do historii…", command=self.hist_add_file).pack(side="right")
        ttk.Button(row2, text="Historia dojazdów", command=self.hist_show).pack(side="right", padx=4)
        self.trip_prof_lbl = ttk.Label(f, text="", style="Muted.TLabel"); self.trip_prof_lbl._wrap = True; self.trip_prof_lbl.pack(anchor="w", pady=(4, 0))
        self._profiles_refresh()
        self.trip_banner = tk.Label(f, text="  GOTOWY", bg="#3a3d44", fg=FG, font=("Segoe UI Semibold", 17), anchor="w", padx=10, pady=6)
        self.trip_banner.pack(fill="x", pady=(8, 4)); self.trip_tiles = {}
        def tiles(items, size, pady):
            tf = ttk.Frame(f); tf.pack(fill="x", pady=2)
            for i, (n, u) in enumerate(items):
                card = tk.Frame(tf, bg=CARD); card.grid(row=0, column=i, padx=3, pady=2, sticky="nsew")
                tf.grid_columnconfigure(i, weight=1, uniform="trip")
                stripe = tk.Frame(card, bg=ACC if size > 20 else "#3a3d44", width=4); stripe.pack(side="left", fill="y")
                inner = tk.Frame(card, bg=CARD, padx=8, pady=pady); inner.pack(side="left", fill="both", expand=True)
                h = tk.Label(inner, text=f"{n}  {u}", bg=CARD, fg=MUTED, font=("Segoe UI", 9)); h._nowrap = True; h.pack(anchor="w")
                val = tk.Label(inner, text="--", bg=CARD, fg=FG, font=("Segoe UI Semibold", size), justify="left"); val._nowrap = True; val.pack(anchor="w")
                self.trip_tiles[n] = (stripe, val, size)
        tiles(self.TRIP_MAIN, 30, 6); tiles(self.TRIP_TILES, 13, 4)
        bar = ttk.Frame(f); bar.pack(fill="x", pady=(6, 2)); self.trip_det = tk.BooleanVar(value=False)
        ttk.Label(bar, text="Przebieg i raport", style="Muted.TLabel").pack(side="left")
        ttk.Checkbutton(bar, text="pokaż częstotliwość odczytu PID-ów", variable=self.trip_det, command=self._trip_detail).pack(side="right")
        self.trip_pw = ttk.PanedWindow(f, orient="horizontal"); self.trip_pw.pack(fill="both", expand=True)
        right = ttk.Frame(self.trip_pw); self.trip_pw.add(right, weight=3); self.trip_left = ttk.Frame(self.trip_pw)
        self.trip_tree = ttk.Treeview(self.trip_left, columns=("v", "iv", "act", "n"), selectmode="none")
        for c, t, wd in (("#0", "PID", 150), ("v", "wartość", 80), ("iv", "cel [s]", 60), ("act", "jest [s]", 70),
                         ("n", "odczytów", 70)):
            self.trip_tree.heading(c, text=t); self.trip_tree.column(c, width=wd, stretch=(c == "#0"))
        self.trip_tree.tag_configure("off", foreground=MUTED); self.trip_tree.tag_configure("odd", background="#15171b")
        self.trip_tree.pack(fill="both", expand=True)
        box, self.tripbox = self._textbox(right); box.pack(fill="both", expand=True)
        self.tripbox.configure(font=("Consolas", 11))

    def _trip_detail(self):
        if self.trip_det.get():
            self.trip_pw.add(self.trip_left, weight=2)
        else:
            self.trip_pw.forget(self.trip_left)

    def trip_out(self, s):
        self._log(s); self.q.put(("trip", s))

    def trip_start(self):
        if not self.be:
            messagebox.showinfo("Brak połączenia", self.NOT_CONN); return
        if self._busy():
            return
        for w in self.trip_tree.get_children():
            self.trip_tree.delete(w)
        with self.live_lock:
            self.pending_marks = []; self.marker_n = 0
        self.cfg["b1s2"] = bool(self.b1s2_var.get())
        try:
            hs = max(0.0, float(self.trip_honda_var.get().replace(",", ".") or 0))
            if 0 < hs < 10:
                hs = 10.0
        except ValueError:
            hs = 30.0
        self.cfg["trip_honda_s"] = hs; self.save_cfg()
        self.tabs["Trasa"].focus_set()                   # spacja = znacznik, nie klikniecie przycisku

        def reconnect():
            return self.be if self._reconnect(self.trip_out) else None

        def job():
            awake = self._keep_awake(True)
            if not awake:
                self.trip_out("  Uwaga: komputer może się uśpić w trakcie trasy.")
            try:
                self._trip_job(hs, reconnect)
            finally:
                self._keep_awake(False)
        self._run(job, self.trip_out, name="nagrywanie trasy")

    def _keep_awake(self, on):
        """Windows nie usypia komputera ani ekranu, dopoki trwa trasa (dziala dla watku trasy)."""
        try:
            import ctypes
            flags = 0x80000000 | (0x00000001 | 0x00000002 if on else 0)   # ES_CONTINUOUS | SYSTEM | DISPLAY
            return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))
        except Exception:
            return False

    SESS_REF_MAX_S = 30 * 60                       # 5.12: odniesienie z testu przed jazda wazne 30 min

    def _session_ref(self):
        """5.12: MAP / napiecie z testu przy zgaszonym silniku, jesli zmierzone w ciagu SESS_REF_MAX_S."""
        sr = getattr(self, "sess_ref", None) or {}
        age = time.time() - sr.get("t", -1e12)
        return dict(sr, age_s=age) if 0 <= age <= self.SESS_REF_MAX_S else None

    def _trip_job(self, hs, reconnect, commute=False):
        if True:
            pname = self.cfg.get("trip_profile", "Jazda"); prof = T.all_profiles(self.cfg).get(pname)     # brak = harmonogram automatyczny
            self.trip = T.TripLogger(self.be, self.trip_out, LOG_DIR, self.stop_evt.is_set, self._flush_marks, reconnect,
                                     b1s2=self.cfg.get("b1s2", False), tps_cal=lambda r: self.q.put(("tpscal", r)),
                                     map_cal=lambda r: self.q.put(("mapref", r)), profile=prof,
                                     auto_end_s=(60.0 * float(self.cfg.get("commute_end_min", 3))) if commute else None,
                                     session_ref=self._session_ref())
            self.trip.honda_every = hs
            self.trip_out(f"  Profil: {pname}" + (f" · {T.forecast_text(prof, self.be.kind)}" if prof else " (odstępy zależne od temperatury i trybu jazdy)"))
            try:
                self.trip.run()
            finally:                                      # raport takze po Stop w trakcie czekania
                path = self.trip.path
                if path and os.path.exists(path):
                    self.trip_csv = path; self.last_csv = path
                    # 5.10: raport, historia i wykresy w osobnym watku - watek roboczy konczy sie od razu (nowa trasa / test)
                    threading.Thread(target=self._trip_post, args=(path, commute), daemon=True, name="raport").start()

    def _trip_post(self, path, commute):
        try:
            log = self._trip_report(path, charts=False)
            if commute and log is not None:
                self._hist_from_log(log, path)
            if log is not None:
                self.q.put(("status", "tworzę wykresy…")); self._make_charts(log, path, self._log)
                self.q.put(("status", f"zapisano: {LOG_DIR}"))
        except Exception:
            self.trip_out("! Trasa jest zapisana, ale raport się nie udał. " + self._plain(sys.exc_info()[1], "raport po trasie") + " Raport można powtórzyć: „Raport z CSV…”.")

    def _trip_report(self, path, charts=True):
        try:
            log = CS.open_log(path); lines = T.analyze_trip(log)
        except ValueError as ex:
            self.trip_out(f"! Nie ma raportu. {ex}"); return None
        except Exception as ex:
            self.trip_out("! Nie ma raportu. " + self._plain(ex, "raport trasy")); return None
        self.trip_out(""); self.trip_out(f"=== RAPORT · {os.path.splitext(os.path.basename(path))[0]} ===")
        for ln in lines:
            self.trip_out(ln)
        p = os.path.join(LOG_DIR, f"trasa_raport_{os.path.splitext(os.path.basename(path))[0].replace(' ', '_')}.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(f"Honda D16Y7 tester {APP_VER} - raport trasy\nCSV: {path}\n\n" + "\n".join(lines) + "\n")
        self._log(f"raport: {p}")
        if charts:
            self.q.put(("status", "tworzę wykresy…")); self._make_charts(log, path, self._log); self.q.put(("status", f"zapisano: {LOG_DIR}"))
        return log

    # ================================================================ 5.10: Dojazd, priorytety, historia
    def _trip_prof_label(self):
        p = T.all_profiles(self.cfg).get(self.cfg.get("trip_profile")); kind = self._test_kind()
        self.trip_prof_lbl.configure(text=(f"Przewidywane odstępy: {T.forecast_text(p, kind)}. Zawsze: temperatura co 20 s, LTFT co 30 s, kody co 5 min"
                                           + (", napięcie co 20 s." if kind == "ELM" else ".")) if p else "Odstępy zmieniają się z temperaturą silnika i trybem jazdy (jak do wersji 5.13).")

    def _trip_prof_pick(self):
        self.cfg["trip_profile"] = self.trip_prof_cb.get(); self.save_cfg(); self._trip_prof_label()
        if self.worker and self.worker.is_alive():
            self.status.configure(text="Nowy profil zadziała od następnego startu Trasy.")

    def commute_settings(self):
        """Okno: koniec Dojazdu po zgaszeniu, podzial praca/dom. Co i jak czesto czytac ustala profil."""
        win = tk.Toplevel(self.root); win.title("Ustawienia dojazdu"); win.configure(bg=BG); win.transient(self.root)
        fr = ttk.Frame(win, padding=12); fr.pack(fill="both", expand=True)
        r0 = 0
        fields = (("commute_end_min", "Dojazd: koniec po zgaszeniu silnika [min]", 3),
                  ("commute_nostart_min", "Dojazd: koniec, gdy silnik nie ruszył [min]", 20),
                  ("commute_split_h", "start przed godziną = „praca”, później „dom”", 12),
                  ("commute_cmp_n", "porównanie z ostatnimi N przejazdami", 5))
        ents = {}
        for j, (k, lab, d) in enumerate(fields):
            ttk.Label(fr, text=lab).grid(row=r0 + j, column=0, columnspan=3, sticky="w", pady=2)
            e = tk.StringVar(value=f"{self.cfg.get(k, d):g}" if isinstance(self.cfg.get(k, d), (int, float)) else str(self.cfg.get(k, d)))
            ttk.Entry(fr, textvariable=e, width=6).grid(row=r0 + j, column=3, sticky="w"); ents[k] = (e, d)
        msg = ttk.Label(fr, text="", foreground=RED); msg.grid(row=r0 + len(fields), column=0, columnspan=4, sticky="w")
        def save():
            try:
                endm = float(ents["commute_end_min"][0].get().replace(",", "."))
                nost = float(ents["commute_nostart_min"][0].get().replace(",", "."))
                sh = int(float(ents["commute_split_h"][0].get().replace(",", ".")))
                nn = int(float(ents["commute_cmp_n"][0].get().replace(",", ".")))
            except ValueError:
                msg.configure(text="Nie zapisano: w każdym polu wpisz liczbę."); return
            if not (1 <= endm <= 30 and 2 <= nost <= 240 and 0 <= sh <= 24 and 1 <= nn <= 50):
                msg.configure(text="Zakresy: koniec 1–30 min, bez rozruchu 2–240 min, godzina 0–24, N 1–50."); return
            self.cfg.update({"commute_end_min": endm, "commute_nostart_min": nost, "commute_split_h": sh, "commute_cmp_n": nn})
            self.save_cfg(); T.configure(self.cfg); win.destroy()
        b = ttk.Frame(fr); b.grid(row=r0 + len(fields) + 1, column=0, columnspan=4, sticky="e", pady=(8, 0))
        ttk.Button(b, text="Zapisz", style="Accent.TButton", command=save).pack(side="right")
        ttk.Button(b, text="Anuluj", command=win.destroy).pack(side="right", padx=6)

    def commute_start(self):
        """Dojazd: laczy sie sam (port / MAC z ostatniego polaczenia), czeka na ECU, nagrywa trase i konczy ja
        po zgaszeniu silnika. Raport, historia i porownanie powstaja same."""
        if self._busy():
            return
        if self.be:
            conn = self.conn
        else:
            kind = self.kind_var.get(); sim = self.sim_var.get(); mac = B.norm_mac(self.mac_var.get().strip()) if kind == "ELM" else ""
            port = (self.port_cb.get().split() or [""])[0]
            if not sim and not port and not mac:
                messagebox.showwarning("Dojazd", "Program nie wie, z którym adapterem się łączyć.\n\nWybierz raz port albo adapter ze Skanuj BT. Potem Dojazd łączy się sam."); return
            conn = (kind, port, mac, sim)
        try:
            hs = max(0.0, float(self.trip_honda_var.get().replace(",", ".") or 0)); hs = 10.0 if 0 < hs < 10 else hs
        except ValueError:
            hs = 30.0
        self.cfg["b1s2"] = bool(self.b1s2_var.get()); self.cfg["trip_honda_s"] = hs; self.save_cfg()
        for w in self.trip_tree.get_children():
            self.trip_tree.delete(w)
        with self.live_lock:
            self.pending_marks = []; self.marker_n = 0
        self.stop_evt.clear(); self.nb.select(self.tabs["Trasa"]); self.tabs["Trasa"].focus_set()
        stop = self.stop_evt.is_set; out = self.trip_out

        def job():
            self._keep_awake(True)
            try:
                out(f"=== DOJAZD · {datetime.datetime.now():%Y-%m-%d %H:%M} · koniec {self.cfg.get('commute_end_min', 3):g} min po zgaszeniu silnika ===")
                if not self.be:                                  # laczenie do skutku (adapter moze jeszcze nie miec zasilania)
                    kind, port, mac, sim = conn; n = 0
                    while not stop():
                        n += 1
                        try:
                            be = self._open_backend(kind, port, mac, sim, out)
                            v = be.start()
                            if kind == "ELM" and "ELM" not in v.upper():
                                be.close(); raise OSError(f"brak odpowiedzi na ATZ ({v})")
                            self.q.put(("conn_auto", (be, kind, port, mac, sim))); self.be = be; self.conn = conn
                            out(f"  połączono {kind} ({mac or port or 'symulator'}): {v}"); break
                        except ImportError as ex:
                            out("! " + self._plain(ex, "Dojazd")); return
                        except Exception as ex:
                            if n == 1 or n % 10 == 0:
                                out("  łączę z adapterem, ponawiam co 6 s (Stop = przerwij). " + self._plain(ex, "Dojazd: łączenie"))
                            if self.stop_evt.wait(6):
                                return
                if stop():
                    return
                self.be.set_out(out); self.be.set_abort(stop)
                if not T.wait_for_ecu(self.be, out, stop):
                    return
                self._trip_job(hs, lambda: self.be if self._reconnect(out) else None, commute=True)
            except K.Aborted:
                out("--- przerwano (Stop) ---")
            except OSError as ex:
                out("! Dojazd przerwany przed startem trasy. " + self._plain(ex, "Dojazd"))
            except Exception:
                out("! Dojazd przerwany. " + self._plain(sys.exc_info()[1], "Dojazd"))
            finally:
                self._keep_awake(False); self.q.put(("status", "gotowy"))
        self.task = "Dojazd"
        self.worker = threading.Thread(target=job, daemon=True, name="dojazd"); self.worker.start()
        self.status.configure(text="Dojazd: łączę / czekam na ECU…")

    def _hist_from_log(self, log, path, out=None):
        out = out or self.trip_out
        row = T.trip_summary(log, path, int(self.cfg.get("commute_split_h", 12)))
        if not row:
            out("! historia: w logu brak RPM – nie dodano"); return None
        if (row.get("silnik_min") or 0) < 0.5:              # 5.11: np. Dojazd bez rozruchu - to nie przejazd
            out("Historia: silnik pracował krócej niż 30 s – przejazd nie dodany."); return None
        with self.hist_lock:                                      # jeden zapis historii naraz
            hp, rows = T.history_add(LOG_DIR, row)
        out(""); out(f"Historia: dodano przejazd {row['data']} {row['start']} ({row['kierunek']}, {row['zrodlo']}) → {hp}")
        if row.get("uwagi"):
            out(f"  ! {row['uwagi']}")
        for ln in T.history_compare(rows, row, int(self.cfg.get("commute_cmp_n", 5))):
            out(ln)
        return row

    def hist_add_file(self):
        ps = filedialog.askopenfilenames(initialdir=LOG_DIR, filetypes=[("Car Scanner / trasa CSV", "*.csv")])
        ps = [p for p in ps if not p.endswith(("_surowe.csv", "_honda.csv", T.HIST_FILE))]
        if not ps:
            return
        def job():
            for p in ps:
                try:
                    self._hist_from_log(CS.open_log(p), p)
                except ValueError as ex:
                    self.trip_out(f"! {os.path.basename(p)}: {ex}")
                except Exception as ex:
                    self.trip_out(f"! {os.path.basename(p)}: " + self._plain(ex, "historia"))
        threading.Thread(target=job, daemon=True, name="historia").start()

    def hist_show(self):
        rows = T.history_load(LOG_DIR)
        if not rows:
            self.trip_out("Historia dojazdów jest pusta – powstaje po trybie Dojazd albo 'Dodaj CSV do historii…'."); return
        self.trip_out(""); self.trip_out(f"## Historia dojazdów ({len(rows)}) · {os.path.join(LOG_DIR, T.HIST_FILE)}")
        self.trip_out(f"  {'data':10s} {'start':5s} {'kier.':5s} {'km':>5s} {'min':>4s} {'L/100':>5s} {'U przed':>7s} "
                      f"{'U prac.':>7s} {'do80':>4s} {'LTFT':>5s} {'TFT':>5s} {'jał.':>5s} {'kody':>4s}")
        f = lambda v, p=1, w=5: (f"{v:{w}.{p}f}" if isinstance(v, (int, float)) else " " * (w - 1) + "-")
        for r in rows[-30:]:
            self.trip_out(f"  {r.get('data', ''):10s} {r.get('start', ''):5s} {r.get('kierunek', '')[:5]:5s} {f(r.get('km'))} "
                          f"{f(r.get('czas_min'), 0, 4)} {f(r.get('l100'))} {f(r.get('u_przed'), 2, 7)} {f(r.get('u_lad'), 2, 7)} "
                          f"{f(r.get('rozgrz_min'), 1, 4)} {f(r.get('ltft'))} {f(r.get('tft'))} {f(r.get('idle_rpm'), 0)} {f(r.get('dtc'), 0, 4)}")
        last = rows[-1]
        for ln in T.history_compare(rows, last, int(self.cfg.get("commute_cmp_n", 5))):
            self.trip_out(ln)

    def _charts_dir(self, path):
        return os.path.join(LOG_DIR, "wykresy_" + os.path.splitext(os.path.basename(path))[0].replace(" ", "_"))

    def _make_charts(self, log, path, out, open_dir=False):
        """wykresy PNG (charts.py). Wolane z watku w tle."""
        try:
            import charts
            d = self._charts_dir(path)
            ps = charts.make_all(log, d, os.path.basename(path), out=out)
            out(f"Wykresy: {len(ps)} plików w {d}")
            if open_dir and ps:
                self.q.put(("open", d))
            return ps
        except Exception as ex:
            out("! Nie utworzono wykresów. " + self._plain(ex, "wykresy PNG"))
        return []

    def trip_analyze_file(self, path=None):
        p = path or filedialog.askopenfilename(initialdir=LOG_DIR, filetypes=[("Car Scanner CSV", "*.csv"), ("Wszystkie", "*.*")])
        if not p or not os.path.exists(p):
            if path == "":
                messagebox.showinfo("Trasa", "Od uruchomienia programu nie nagrano trasy.\n\nKliknij „Raport z CSV…” i wybierz wcześniejszy plik.")
            return
        threading.Thread(target=lambda: self._trip_report(p, charts=False), daemon=True).start()

    def _update_trip(self):
        tr = getattr(self, "trip", None)
        if not tr or time.time() - self._trip_upd < 0.5:
            return
        self._trip_upd = time.time(); s = tr.snapshot()
        if not s:
            return
        v = s["vals"]; ph = s["phase"]; st = s.get("state"); age = s.get("ok_age")
        if st == "ok":
            b = ("  ● NAGRYWANIE", "#1f6f3a") if age is None or age <= 5 else (f"  ● NAGRYWANIE · brak danych od {age:.0f} s", "#8a5a00")
        elif st == "ecu":
            b = ("  ● ECU NIE ODPOWIADA · ponawiam, zapis trwa", "#8a5a00")
        elif st == "link":
            b = ("  ● BRAK ADAPTERA · łączę ponownie, dane zapisane", "#a32a25")
        elif st == "koniec":
            b = ("  ■ ZAKOŃCZONO", "#3a3d44")
        else:
            b = ("  ● START · odczyt stanu ECU…", "#8a5a00")
        if s.get("err_n"):
            b = (b[0] + f" · błędy programu: {s['err_n']}", b[1])
        if s.get("notice"):                               # kalibracja przepustnicy: polecenie dla kierowcy
            b = ("  " + s["notice"], "#1f4fbf")
        self.trip_banner.configure(text=b[0], bg=b[1])
        md = s.get("mode"); short = lambda x: x.split(" (")[0]
        txt = {"Tryb": ("silnik wył.", "postój", "przyspiesza", "stała jazda", "ham. silnik.", "zmienny")[md] if md is not None else "–", "Faza": short(T.PHASES[ph]) if ph is not None else "–",
               "Czas": f"{s['el'] / 60:.1f}", "Dystans": f"{s['dist']:.1f}",
               "Prędkość": v.get(0x0D), "RPM": v.get(0x0C), "ECT": v.get(0x05),
               "Pętla": {1: "otwarta", 2: "zamknięta", 4: "otwarta", 8: "BŁĄD", 16: "BŁĄD O2"}.get(s["loop"], "–"),
               "Ładowanie": {2: "HI", 1: "LO"}.get(s.get("alt"), "–"),
               "TFT": s["tft"], "MAP": v.get(0x0B), "O2 B1S1": v.get(0x14), "Napięcie": s["volt"], "Zapytań/s": s["rate"]}
        try:
            vv = dict(v); vv.pop(0x03, None)               # tylko status wskazany przez loop_p
            if s.get("loop_p", s.get("loop")) is not None:
                vv[0x03] = s.get("loop_p", s.get("loop"))
            r = P.from_obd(vv)
        except Exception:
            r = None
        if r:
            txt["Moc"] = f"{r['ps']:.0f}"; txt["Spalanie"] = f"{r['l100']:.1f}" if r["l100"] is not None else f"{r['lph']:.1f} L/h"
        for n, (stripe, lab, size) in self.trip_tiles.items():
            x = txt.get(n)
            if isinstance(x, (int, float)):
                col = self._color(n if n in ("TFT", "ECT") else "", x)
                lab.configure(text=f"{x:.2f}" if n == "O2 B1S1" else (f"{x:.1f}" if abs(x) < 100 and n not in ("Prędkość", "MAP") else f"{x:.0f}"),
                              fg=col if col != ACC else FG)
                if col != ACC:
                    stripe.configure(bg=col)
            else:
                x = x if x is not None else "--"; lab.configure(text=x, font=("Segoe UI Semibold", size if len(str(x)) <= 7 else (10 if size < 20 else 22)))
                if n in ("Faza", "Pętla"):
                    stripe.configure(bg=GREEN if (n == "Faza" and ph == 2) or (n == "Pętla" and s["loop"] == 2) else YELLOW)
        for i, (p, (nm, val, iv, act, cnt, off)) in enumerate(s["pids"].items()):
            iid = f"p{p:02X}"
            vals = ("-" if val is None else f"{val:.2f}", f"{iv:.1f}", "-" if act is None else f"{act:.1f}", cnt)
            tags = (("off",) if off else ()) + (("odd",) if i % 2 else ())
            if self.trip_tree.exists(iid):
                self.trip_tree.item(iid, values=vals, tags=tags)
            else:
                self.trip_tree.insert("", "end", iid=iid, text=f"01{p:02X} {nm}", values=vals, tags=tags)

    # ================================================================ logs (Car Scanner CSV)
    def _build_logs(self):
        f = self.tabs[TAB_LOGS]; self.log = None; self.log_t0 = 0.0
        row = ttk.Frame(f); row.pack(fill="x")
        ttk.Button(row, text="Otwórz CSV…", style="Accent.TButton", command=self.log_open).pack(side="left")
        ttk.Button(row, text="Ostatni", command=self.log_open_last).pack(side="left", padx=4)
        ttk.Button(row, text="Analiza", command=self.log_analyze).pack(side="left", padx=(0, 4))
        ttk.Button(row, text="Wykresy PNG", command=self.log_charts).pack(side="left", padx=(0, 4))
        ttk.Button(row, text="Hamownia z logu", command=self.log_dyno).pack(side="left", padx=(0, 4))
        ttk.Button(row, text="Tabela do Excela", command=self.log_export).pack(side="left")
        self.log_info = ttk.Label(row, text="brak pliku", style="Muted.TLabel"); self.log_info.pack(side="left", padx=8)
        pw = ttk.PanedWindow(f, orient="horizontal"); pw.pack(fill="both", expand=True, pady=(6, 0))
        left = ttk.Frame(pw); right = ttk.Frame(pw); pw.add(left, weight=1); pw.add(right, weight=3)
        self.log_tree = ttk.Treeview(left, columns=("n", "min", "max", "avg", "dt"), selectmode="extended")
        for c, t, wd in (("#0", "seria", 240), ("n", "próbek", 50), ("min", "min", 50), ("max", "max", 50),
                         ("avg", "śr.", 50), ("dt", "co [s]", 46)):
            self.log_tree.heading(c, text=t); self.log_tree.column(c, width=wd, stretch=(c == "#0"))
        sb = ttk.Scrollbar(left, orient="vertical", command=self.log_tree.yview); self.log_tree.configure(yscrollcommand=sb.set)
        self.log_tree.pack(side="left", fill="both", expand=True); sb.pack(side="left", fill="y")
        self.log_tree.bind("<<TreeviewSelect>>", lambda e: self.log_plot())
        self.log_tree.tag_configure("grp", background=PANEL, foreground=ACC, font=("Segoe UI Semibold", 9))
        self.log_tree.tag_configure("ecu", foreground=FG)
        self.log_tree.tag_configure("calc", foreground=GREEN)
        self.log_tree.tag_configure("odd", background="#15171b")
        zr = ttk.Frame(right); zr.pack(fill="x")
        ttk.Label(zr, text="zakres od", style="Muted.TLabel").pack(side="left")
        self.log_from = tk.DoubleVar(value=0); self.log_to = tk.DoubleVar(value=100)
        for v in (self.log_from, self.log_to):
            ttk.Scale(zr, from_=0, to=100, variable=v, command=lambda e: self.log_plot()).pack(side="left", fill="x", expand=True, padx=4)
            if v is self.log_from:
                ttk.Label(zr, text="do", style="Muted.TLabel").pack(side="left")
        ttk.Button(zr, text="Cały", command=lambda: (self.log_from.set(0), self.log_to.set(100), self.log_plot())).pack(side="left")
        self.log_cv = tk.Canvas(right, bg="#0f1013", highlightthickness=0); self.log_cv.pack(fill="both", expand=True, pady=(4, 0))
        self.log_cv.bind("<Configure>", lambda e: self.log_plot()); self.log_cv.bind("<Motion>", self._log_cursor)
        box, self.log_text = self._textbox(right, height=9); box.pack(fill="x", pady=(4, 0))
        self.log_text.configure(wrap="word")
        self.log_text.insert("end", "Otwórz CSV (Car Scanner, Live, Trasa). Na liście zaznacz 1–4 serie (Ctrl+klik).\n")

    def log_open(self, path=None):
        p = path or filedialog.askopenfilename(initialdir=LOG_DIR, filetypes=[("Car Scanner CSV", "*.csv"), ("Wszystkie", "*.*")])
        if not p:
            return
        try:
            log = CS.open_log(p)
        except ValueError as ex:                          # czytelny powod (uklad poziomy, inny plik, pusty log)
            self._log(f"! otwieranie logu {p}: {ex} / {ex.__cause__}", force=True); messagebox.showerror("Nie otwarto pliku", str(ex)); return
        except Exception as ex:
            messagebox.showerror("Nie otwarto pliku", self._plain(ex, "otwieranie logu")); return
        added = CS.add_virtual(log)
        try:                                              # moc, moment, spalanie (szacunek)
            for n, d in P.series_from_log(log).items():
                if n not in log:
                    log[n] = d; added.append(n)
        except Exception as ex:
            self._plain(ex, "moc i spalanie"); self.status.configure(text="Nie policzono mocy i spalania z tego logu. Pozostałe serie są poprawne.")
        self.log = log; self.log_t0, t1 = CS.span(log); self.log_path = p
        self.log_tree.delete(*self.log_tree.get_children())
        ecu_names = set(CS.N.values()) | set(CS.O2_STFT.values()) | {CS.VOLT}
        own = {CS.D_TFT[0], CS.D_IDC[0], CS.D_RPMK[0], CS.D_BOOST[0], CS.D_VAC[0]} | set(P.NAMES)
        # znaczniki sa liniami na wykresie, nie seria na liscie
        groups = (("g_ecu", "Z ECU (OBD2)", lambda n: n in ecu_names or n.startswith(("PID 01", "Fuel system")), "ecu", True),
                  ("g_honda", "Z ECU (protokół Hondy)", lambda n: n.startswith("Honda"), "ecu", True),
                  ("g_calc", "Wyliczane (szacunek)", lambda n: n in own or n in added, "calc", True),
                  ("g_trip", "Trasa", lambda n: n.startswith(CS.TRIP_PREFIX), "calc", True),
                  ("g_cs", "Pozostałe z pliku", lambda n: True, "ecu", True))
        used = set()
        for gid, title, pred, tag, op in groups:
            names = sorted(n for n in log if n not in used and n != CS.MARKER and pred(n))
            if not names:
                continue
            used.update(names)
            self.log_tree.insert("", "end", iid=gid, text=f"{title}  ({len(names)})", open=op, tags=("grp",))
            for i, n in enumerate(names):
                s = CS.stats(log[n]); cat = T.cat_labels(n)
                if cat:                                  # wartosci kodowe - opis zamiast liczby, bez sredniej
                    lab = lambda x: cat.get(int(round(x)), f"{x:.0f}")
                    vals = (s["n"], lab(s["min"]), lab(s["max"]), "-", f"{s['dt_med']:.2f}")
                else:
                    g4 = lambda x: f"{x:.0f}" if abs(x) >= 1000 else f"{x:.1f}".rstrip("0").rstrip(".") if abs(x) >= 10 else f"{x:.2f}"
                    vals = (s["n"], g4(s["min"]), g4(s["max"]), g4(s["avg"]), g4(s["dt_med"]))
                self.log_tree.insert(gid, "end", iid=n, text=n.replace(CS.TRIP_PREFIX, "").split(" (0 ")[0] + (f" [{log[n]['unit']}]" if log[n]["unit"] else ""), tags=(tag,) + (("odd",) if i % 2 else ()),
                                     values=vals)
        self.log_info.configure(text=f"{os.path.basename(p)} · {(t1 - self.log_t0) / 60:.1f} min")
        pre = [n for n in (CS.RPM, CS.D_TFT[0], CS.MAP, CS.ECT) if n in log][:4] or \
              [CS.HONDA_CSV[k][0] for k in ("RPM", "TFT", "MAP", "ECT") if CS.HONDA_CSV[k][0] in log][:4]
        if pre:
            self.log_tree.selection_set(pre)
        self.log_text.delete("1.0", "end")                # 5.14: tabela pokrycia i ostrzezenia od razu po otwarciu
        for ln in CS.coverage_lines({n: d for n, d in log.items() if n not in added}):
            self._append(self.log_text, ln)
        self.log_text.see("1.0")
        self.log_plot()

    def log_dyno(self):
        """Krzywe mocy i momentu z rozpedzan z pelnym gazem znalezionych w otwartym logu."""
        if not self.log:
            messagebox.showinfo("Hamownia", "Nie otwarto logu.\n\nKliknij „Otwórz CSV…” albo „Ostatni”."); return
        runs = P.pulls_from_log(self.log)
        if not runs:
            messagebox.showinfo("Hamownia z logu", "Nie ma przejazdu do obliczenia mocy.\n\n" + P.dyno_reason(self.log)); return
        for i, d in enumerate(runs, 1):
            d["nr"] = i
        runs.sort(key=lambda d: d["pts"][-1][0] - d["pts"][0][0])
        self.log_text.delete("1.0", "end")
        for d in sorted(runs, key=lambda d: d["t0"]):
            self.log_text.insert("end", f"  {(d['t0'] - self.log_t0) / 60:5.1f} min · {d['gear']}. bieg · {d['pts'][0][0]:.0f}–{d['pts'][-1][0]:.0f} rpm · "
                                 f"{d['ps']:.0f} KM @ {d['ps_rpm']:.0f} · {d['nm']:.0f} Nm @ {d['nm_rpm']:.0f}" + (f" · z MAP {d['ps_map']:.0f} KM\n" if d["ps_map"] else "\n"))
        self._perf_window("dyno", runs=runs, title=f"{os.path.basename(self.log_path)} · rozpędzania: {len(runs)} · z logu nie widać kierunku jazdy, więc wynik jest z jednego przejazdu. "
                          "Dokładniej: Testy → Moc i moment, w obie strony.")

    def log_charts(self):
        """Wykresy PNG z otwartego logu (w tle), potem otwiera folder."""
        if not self.log:
            messagebox.showinfo("Wykresy", "Nie otwarto logu.\n\nKliknij „Otwórz CSV…” albo „Ostatni”."); return
        path = self.log_path; log = {k: v for k, v in self.log.items()}
        self.log_text.delete("1.0", "end")
        out = lambda s: self.q.put(("logtxt", s))
        out(f"=== Wykresy PNG: {os.path.basename(path)} (kilkanaście sekund) ===")
        threading.Thread(target=lambda: self._make_charts(log, path, out, open_dir=True), daemon=True).start()

    def log_open_last(self):
        p = getattr(self, "last_csv", None)
        if not p or not os.path.exists(p):
            c = sorted((os.path.join(LOG_DIR, x) for x in os.listdir(LOG_DIR) if CS_NAME_RE.match(x)), key=os.path.getmtime)
            p = c[-1] if c else None
        if p:
            self.log_open(p)
        else:
            messagebox.showinfo("Logi", "W folderze logs nie ma jeszcze nagrań.\n\nNagraj Trasę lub Live albo użyj „Otwórz CSV…” dla pliku z Car Scannera.")

    def log_analyze(self):
        if not self.log:
            return
        self.log_text.delete("1.0", "end")
        for ln in CS.analyze(self.log):
            self._append(self.log_text, ln)
        self.log_text.see("1.0")
        self._log("\n".join(CS.analyze(self.log)))

    def log_export(self):
        if not self.log:
            return
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialdir=LOG_DIR,
                                         initialfile=os.path.splitext(os.path.basename(self.log_path))[0] + "_tabela.csv")
        if p:
            CS.export_wide(self.log, p); self.status.configure(text=f"wyeksportowano: {p}")

    def _log_range(self):
        t0, t1 = CS.span(self.log); a, b = sorted((self.log_from.get(), self.log_to.get()))
        if b - a < 0.5:
            b = min(100, a + 0.5)
        return t0 + (t1 - t0) * a / 100, t0 + (t1 - t0) * b / 100

    @staticmethod
    def _nice_ticks(lo, hi, max_n=6):
        """'ladne' wartosci posrednie osi Y (krok 1/2/2.5/5 x 10^n), najwyzej max_n linii."""
        import math
        span = hi - lo
        if span <= 0:
            return []
        raw = span / max_n; mag = 10 ** math.floor(math.log10(raw))
        step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
        t = math.ceil(lo / step) * step; out = []
        while t <= hi + step * 1e-6:
            out.append(round(t, 10)); t += step
        return out

    def log_plot(self):
        c = self.log_cv; c.delete("all")
        if not self.log:
            return
        sel = [n for n in self.log_tree.selection() if n in self.log][:4]
        W, H = max(c.winfo_width(), 200), max(c.winfo_height(), 120)
        if not sel:
            c.create_text(W / 2, H / 2, text="zaznacz 1-4 PID-y (Ctrl+klik)", fill=MUTED); return
        ta, tb = self._log_range(); cols = SER; ph = (H - 14) / len(sel); pl, pr = 60, 12
        self._log_geom = (ta, tb, pl, pr, W, ph, sel)
        X = lambda t: pl + (t - ta) / max(tb - ta, 1e-9) * (W - pl - pr)
        for k, n in enumerate(sel):
            d = self.log[n]; y0 = k * ph; cat = T.cat_labels(n)
            pts = [(t, v) for t, v in zip(d["t"], d["v"]) if ta <= t <= tb]
            hold = n in (CS.LTFT, CS.HONDA_CSV["LTFT"][0]) and d["t"]      # LTFT: w CSV tylko odczyty, na wykresie ostatnia wartosc
            if hold:
                prev = [(t, v) for t, v in zip(d["t"], d["v"]) if t < ta]
                end = min(tb, CS.span(self.log)[1])
                pts = ([(ta, prev[-1][1])] if prev else []) + pts
                if pts and pts[-1][0] < end:
                    pts.append((end, pts[-1][1]))
            c.create_rectangle(pl, y0 + 19, W - pr, y0 + ph - 4, outline="#262a31")
            if not pts:
                c.create_text(pl + 8, y0 + 14, anchor="w", fill=cols[k], text=f"{n}: brak danych w zakresie"); continue
            vs = [v for _, v in pts]; lo, hi = min(vs), max(vs)
            if cat:                                      # os = wszystkie kody z zakresu
                lv = sorted(x for x in cat if lo - 0.01 <= x <= hi + 0.01) or [lo]
                lo, hi = min(lv + [lo]), max(lv + [hi])
                pad = max((hi - lo) * 0.08, 0.5); lo, hi = lo - pad, hi + pad
            elif hi - lo < 1e-9:
                lo, hi = lo - 1, hi + 1
            else:
                pad = (hi - lo) * 0.04; lo, hi = lo - pad, hi + pad
            if not cat and min(vs) >= 0:                 # wartosci nieujemne (DTC, RPM, km/h...) - os od 0
                lo = max(lo, 0.0)
            if n in (CS.VOLT, CS.HONDA_CSV["Bateria"][0]):   # zakres z pasami HI i LO
                lo, hi = min(lo, 12.2), max(hi, 14.6)
            def xy(t, v, lo=lo, hi=hi, y0=y0):
                return X(t), y0 + ph - 7 - (v - lo) / (hi - lo) * (ph - 29)
            for v1, v2, col, lab in ([] if cat else bands_for(n)):   # tla: zakresy wartosci, ktore cos znacza
                a1, a2 = max(v1, lo), min(v2, hi)
                if a2 <= a1:
                    continue
                ya, yb = xy(ta, a1)[1], xy(ta, a2)[1]
                c.create_rectangle(pl, yb, W - pr, ya, outline="", fill=col)
                if ya - yb > 12:
                    c.create_text(W - pr - 4, yb + 2, anchor="ne", font=("Segoe UI", 7), text=lab, fill=MUTED)
            # siatka i opisy osi Y
            ticks = [x for x in cat if lo <= x <= hi] if cat else self._nice_ticks(lo, hi, max(2, min(8, int(ph / 24))))
            for tv in ticks:
                yy = xy(ta, tv)[1]
                c.create_line(pl, yy, W - pr, yy, fill="#5a5f68" if (not cat and abs(tv) < 1e-12 and lo < 0 < hi) else "#23262c",
                              dash=() if cat else (2, 4))
                c.create_text(pl - 4, yy, anchor="e", fill=MUTED, font=("Segoe UI", 8),
                              text=cat[tv] if cat else f"{tv:.6g}")
            if cat or hold:                              # wartosci kodowe i LTFT - schodki
                xys = []
                for (t1, v1), (t2, _) in zip(pts, pts[1:] + [pts[-1]]):
                    xys += [xy(t1, v1), xy(t2, v1)]
            else:
                xys = [xy(*q) for q in pts]
            if len(xys) >= 2:
                c.create_line(*[q for p in xys for q in p], fill=cols[k], width=2 if cat else 1)
            r = 0 if cat else (2 if len(pts) <= 150 else 0)
            if len(pts) == 1:
                r = 3
            if r:
                for x, y in ([xy(*q) for q in pts]):
                    c.create_oval(x - r, y - r, x + r, y + r, fill=cols[k], outline="")
            u = d["unit"]; head = n.replace(CS.TRIP_PREFIX, "").split(" (0 ")[0]
            if cat:
                head += "   " + ", ".join(f"{v} = {cat[v]}" for v in sorted(cat) if v in {int(round(x)) for x in vs})
            else:
                head += f"   min {min(vs):.4g}   max {max(vs):.4g}   śr. {sum(vs) / len(vs):.4g} {u}"
                if n in (CS.TPS, CS.HONDA_CSV["TPS"][0]):
                    _, _, msg = P.tps_check(d["v"])
                    head += "   · " + (msg or f"kalibracja {P.CFG['tps_min']:g}–{P.CFG['tps_max']:g} % (pełna skala: 'Throttle position 0-100')")
            c.create_rectangle(pl, y0 + 6, pl + 8, y0 + 14, fill=cols[k], outline="")
            c.create_text(pl + 13, y0 + 10, anchor="w", fill=FG, font=("Segoe UI Semibold", 9), text=head)
        mk = self.log.get(CS.MARKER)
        if mk:                                           # znaczniki: linie, bliskie maja jeden wspolny opis
            vis = [(t, v) for t, v in zip(mk["t"], mk["v"]) if ta <= t <= tb]; grp = []
            for t, v in vis:
                x = X(t); c.create_line(x, 2, x, H - 14, fill=MARK, dash=(2, 3))
                if grp and x - grp[-1][1] < 26:
                    grp[-1][1] = x; grp[-1][3] = v
                else:
                    grp.append([x, x, v, v])
            for x0, x1, v0, v1 in grp:
                c.create_text(min((x0 + x1) / 2, W - pr - 16), H - 1, anchor="s", fill=MARK, font=("Segoe UI", 8), text=f"M{v0:.0f}" + (f"–M{v1:.0f}" if v1 != v0 else ""))
        c.create_text(pl, H - 2, anchor="sw", fill=MUTED, font=("Segoe UI", 8), text=f"{(ta - self.log_t0) / 60:.1f} min")
        if not mk or not any(X(t) > W - pr - 60 for t in mk["t"] if ta <= t <= tb):
            c.create_text(W - pr, H - 2, anchor="se", fill=MUTED, font=("Segoe UI", 8), text=f"{(tb - self.log_t0) / 60:.1f} min")

    def _log_cursor(self, ev):
        g = getattr(self, "_log_geom", None)
        if not self.log or not g:
            return
        ta, tb, pl, pr, W, ph, sel = g
        if not (pl <= ev.x <= W - pr):
            return
        t = ta + (ev.x - pl) / max(W - pl - pr, 1) * (tb - ta)
        c = self.log_cv; c.delete("cur"); c.create_line(ev.x, 0, ev.x, ph * len(sel), fill="#666", tags="cur")
        parts = []
        for n in sel:
            v = CS.Hold(self.log[n], 1e9).at(t); cat = T.cat_labels(n)
            txt = "-" if v is None else (cat.get(int(round(v)), f"{v:.0f}") if cat else f"{v:.2f}")
            parts.append(f"{n.split(' - ')[0][:22]}: {txt}")
        x = ev.x + 8 if ev.x < W - 260 else ev.x - 8
        c.create_text(x, 30, anchor="nw" if ev.x < W - 260 else "ne", fill=FG, font=("Segoe UI", 9), tags="cur",
                      text=f"t = {t - self.log_t0:.1f} s\n" + "\n".join(parts))

    def _color(self, n, v):
        if n == "TFT":
            return GREEN if abs(v) <= 10 else (YELLOW if abs(v) <= float(self.cfg.get("al_tft", 20)) else RED)
        if n == "Bateria" and "volt" in self._alm_on:
            return RED
        if n == "ECT":
            return RED if v > float(self.cfg.get("al_ect", 100)) else (GREEN if v >= 80 else YELLOW)
        if n == "IDC":
            return RED if v > 85 else (YELLOW if v > 75 else GREEN)
        return ACC

    def _update_live(self):
        with self.live_lock:
            rate = {n: (list(q)[0], list(q)[-1], len(q)) for n, q in self.live_rate.items()}
            vals = dict(self.live_vals); stats = self.live_stats; mm = dict(self.live_minmax); fl = dict(getattr(self, "live_flags", {}))
        if fl or self.flags_lbl.cget("text"):
            nm = {k: d for k, d, *_ in K.HONDA_FLAGS}; on = [nm[k] for k, v in fl.items() if v]
            txt = "Włączone: " + (" · ".join(on) or "–") if fl else ""
            if txt != self.flags_lbl.cget("text"):
                self.flags_lbl.configure(text=txt)
        self._update_alarms(); now = time.monotonic()
        cur = {c.get(): SER[i] for i, c in enumerate(self.chart_cbs)}
        tc = self._tile_cache                               # 5.11: widzety zmieniane tylko, gdy zmienil sie tekst / kolor
        for n, (stripe, lab, mml) in self.tiles.items():
            sb = cur.get(n, "#3a3d44")                          # pasek = kolor serii na wykresie
            if tc.get((n, "s")) != sb:
                stripe.configure(bg=sb); tc[(n, "s")] = sb
            v = vals.get(n)
            if v is None:
                continue
            col = self._color(n, v); a, b, cnt = rate.get(n, (now, now, 0))
            stale = self.live_on and now - b > max(3 * self.live_target.get(n, 1.0), 1.0)      # 5.14: starsza niz 3 docelowe odstepy = szara
            if stale:
                col = "#5d626b"
            s_ = LOOP_TXT.get(int(v), f"{v:.0f}") if n in ("FuelSys", "Petla") else f"{v:.2f}" if n.startswith("O2") else (f"{v:.1f}" if abs(v) < 1000 else f"{v:.0f}")
            txt = (s_, col if col != ACC else FG)
            if tc.get((n, "v")) != txt:
                lab.configure(text=txt[0], fg=txt[1]); tc[(n, "v")] = txt
            if n in mm:
                mt = "" if n in ("FuelSys", "Petla") else f"{mm[n][0]:.1f} … {mm[n][1]:.1f}"
                if cnt > 1:                                 # rzeczywisty odstep z ostatnich odczytow
                    iv = (b - a) / (cnt - 1); mt += (" · " if mt else "") + "co " + (f"{iv:.2f}" if iv < 1 else f"{iv:.1f}").replace(".", ",") + " s"
                if tc.get((n, "m")) != mt:
                    mml.configure(text=mt); tc[(n, "m")] = mt
        if stats:
            self.stats_lbl.configure(text=stats)
        if self.tiles and time.time() - self._chart_upd > 0.2 and self.canvas.winfo_viewable():
            self._chart_upd = time.time(); self._draw_chart()

    def _draw_chart(self, force=False):
        """Wykres Live: do 4 serii osobno (kazda ze swoja osia), razem (skala 0-100 % zakresu) albo X-Y (1. seria vs 2.)."""
        if self.pause_var.get() and not force:
            return
        c = self.canvas; c.delete("all"); W, H = max(c.winfo_width(), 200), max(c.winfo_height(), 100)
        win = self.LIVE_WIN.get(self.win_cb.get(), 60); keys = [(x.get(), SER[i]) for i, x in enumerate(self.chart_cbs) if x.get() not in ("", "—")]
        hist = []
        with self.live_lock:
            t1 = self.live_hist[-1][0] if self.live_hist else 0.0
            for q in reversed(self.live_hist):
                if q[0] < t1 - win:
                    break
                hist.append(q)
            marks = [m - self.live_t0 for m in self.live_marks]
        hist.reverse(); data = {}
        for k, _ in keys:
            p = [(t, d[k]) for t, d in hist if k in d]; st = max(1, len(p) // 900); data[k] = p[::st] + (p[-1:] if st > 1 else [])
        if not any(len(p) >= 2 for p in data.values()):
            c.create_text(W // 2, H // 2, text="uruchom Live i wybierz serie (kliknij kafelek)", fill=MUTED); return
        t0 = max(t1 - win, hist[0][0]); pl, pr = 56, 14; X = lambda t: pl + (t - t0) / max(t1 - t0, 1e-6) * (W - pl - pr)
        val = lambda k, v: f"{v:.2f}" if k.startswith("O2") else (f"{v:.0f}" if abs(v) >= 100 else f"{v:.1f}"); unit = lambda k: UNITS.get(k.split("_")[0], "").replace("szac.", "").strip()
        mode = self.layout_cb.get()
        if mode == "X–Y":
            if len(keys) < 2 or not data[keys[0][0]] or not data[keys[1][0]]:
                c.create_text(W // 2, H // 2, text="X–Y: wybierz dwie serie (pierwsza = oś X, druga = oś Y)", fill=MUTED); return
            (kx, _), (ky, col) = keys[:2]; last = None; pts = []
            for t, d in hist:                              # para = nowy Y z ostatnim X (najwyzej 3 s)
                if kx in d:
                    last = (t, d[kx])
                if ky in d and last and t - last[0] <= 3:
                    pts.append((last[1], d[ky]))
            pts = pts[-1500:]
            if len(pts) < 2:
                return
            (x0, x1), (y0, y1) = (self._axis([p[i] for p in pts]) for i in (0, 1)); pt, pb = 26, 34
            XX = lambda v: pl + (v - x0) / (x1 - x0) * (W - pl - pr); YY = lambda v: H - pb - (v - y0) / (y1 - y0) * (H - pt - pb)
            for tv in self._nice_ticks(x0, x1, 8):
                c.create_line(XX(tv), pt, XX(tv), H - pb, fill="#23262c"); c.create_text(XX(tv), H - pb + 10, text=f"{tv:g}", fill=MUTED, font=("Segoe UI", 8))
            for tv in self._nice_ticks(y0, y1, 6):
                c.create_line(pl, YY(tv), W - pr, YY(tv), fill="#23262c"); c.create_text(pl - 5, YY(tv), text=f"{tv:g}", anchor="e", fill=MUTED, font=("Segoe UI", 8))
            for x, y in pts:
                c.create_oval(XX(x) - 2, YY(y) - 2, XX(x) + 2, YY(y) + 2, fill=col, outline="")
            x, y = pts[-1]; c.create_oval(XX(x) - 6, YY(y) - 6, XX(x) + 6, YY(y) + 6, outline=FG, width=2)
            c.create_text(pl, 12, anchor="w", text=f"{ky} {unit(ky)}", fill=FG, font=("Segoe UI Semibold", 9)); c.create_text(W - pr, H - 8, anchor="e", text=f"{kx} {unit(kx)}", fill=FG, font=("Segoe UI Semibold", 9))
            return
        pb = 18; n = len(keys) if mode == "osobno" else 1; ph = (H - pb) / n
        for i, (k, col) in enumerate(keys):
            p = data[k]
            if len(p) < 2:
                continue
            vs = [v for _, v in p]; top = (i * ph if mode == "osobno" else 0) + 20; bot = (i * ph if mode == "osobno" else 0) + ph - 6
            lo, hi = self._axis(vs); Y = lambda v, lo=lo, hi=hi, top=top, bot=bot: bot - (v - lo) / (hi - lo) * (bot - top)
            if mode == "osobno":
                for a, b, bc, lab in bands_for(k):
                    a, b = max(a, lo), min(b, hi)
                    if b > a:
                        c.create_rectangle(pl, Y(b), W - pr, Y(a), fill=bc, outline="")
                        if Y(a) - Y(b) > 12:
                            c.create_text(W - pr - 4, Y(b) + 2, anchor="ne", text=lab, fill=MUTED, font=("Segoe UI", 7))
                for tv in self._nice_ticks(lo, hi, max(2, int((bot - top) / 28))):
                    c.create_line(pl, Y(tv), W - pr, Y(tv), fill="#23262c"); c.create_text(pl - 5, Y(tv), text=f"{tv:g}", anchor="e", fill=MUTED, font=("Segoe UI", 8))
                c.create_rectangle(pl, i * ph + 5, pl + 8, i * ph + 13, fill=col, outline="")
                c.create_text(pl + 13, i * ph + 9, anchor="w", fill=FG, font=("Segoe UI Semibold", 9), text=f"{k}  {val(k, vs[-1])} {unit(k)}    min {val(k, min(vs))}   max {val(k, max(vs))}")
            else:
                if i == 0:
                    for q in range(0, 101, 25):
                        y = bot - q / 100 * (bot - top); c.create_line(pl, y, W - pr, y, fill="#23262c"); c.create_text(pl - 5, y, text=f"{q} %", anchor="e", fill=MUTED, font=("Segoe UI", 8))
                x = pl + i * (W - pl - pr) / 4; c.create_rectangle(x, 5, x + 8, 13, fill=col, outline="")
                c.create_text(x + 13, 9, anchor="w", fill=FG, font=("Segoe UI Semibold", 9), text=f"{k} {val(k, vs[-1])}  ({val(k, lo)}–{val(k, hi)})")
            c.create_line(*[q for t, v in p for q in (X(t), Y(v))], fill=col, width=2)
        for m in marks:
            if t0 <= m <= t1:
                c.create_line(X(m), 18, X(m), H - pb, fill=MARK, dash=(2, 3))
        c.create_text(pl, H - 7, anchor="w", fill=MUTED, font=("Segoe UI", 8), text=f"−{t1 - t0:.0f} s"); c.create_text(W - pr, H - 7, anchor="e", fill=MUTED, font=("Segoe UI", 8), text="teraz")

    @staticmethod
    def _axis(vs):
        """Zakres osi z zapasem; wartosci nieujemne nie schodza ponizej zera."""
        lo, hi = min(vs), max(vs)
        if hi - lo < 1e-6:
            lo, hi = lo - 1, hi + 1
        s = (hi - lo) * 0.06
        return (max(lo - s, 0.0) if min(vs) >= 0 else lo - s), hi + s

    # ================================================================ skan Bluetooth
    def _bt_box_alive(self):
        b = getattr(self, "bt_box", None)
        try:
            return b if b is not None and b.winfo_exists() else None
        except tk.TclError:
            return None

    def bt_scan_dialog(self):
        if getattr(self, "bt_win", None) is not None and self.bt_win.winfo_exists():
            self.bt_win.lift(); return
        w = tk.Toplevel(self.root); self.bt_win = w; w.title("Skan Bluetooth – ELM327"); w.configure(bg=BG)
        w.geometry("860x520")
        top = ttk.Frame(w, padding=8); top.pack(fill="x")
        self.bt_btn = ttk.Button(top, text="▶ Skanuj i sprawdź ATZ", style="Accent.TButton", command=self._bt_scan_start)
        self.bt_btn.pack(side="left")
        ttk.Button(top, text="Tylko lista (bez prób)", command=lambda: self._bt_scan_start(False)).pack(side="left", padx=4)
        ttk.Button(top, text="■ Stop", command=lambda: self._bt_stop.set()).pack(side="left")
        ttk.Button(top, text="Użyj: port COM", command=lambda: self._bt_use("port")).pack(side="right")
        ttk.Button(top, text="Użyj: MAC (RFCOMM)", command=lambda: self._bt_use("mac")).pack(side="right", padx=4)
        lab = ttk.Label(w, style="Muted.TLabel", padding=(8, 0), justify="left", text=(
            "Lista: porty COM Bluetooth (wychodzące) i sparowane urządzenia z rejestru Windows. Próba = ATZ/ATI - "
            "adapter, który odpowie 'ELM327', jest zaznaczony ✓. Wyłączone urządzenie BT może blokować próbę do ok. 20 s. "
            "Do ECU nic nie jest wysyłane. Rozłącz aplikację, zanim skanujesz port, którego używa."))
        lab._wrap = True; lab.pack(fill="x")
        self.bt_tree = ttk.Treeview(w, columns=("mac", "port", "res"), selectmode="browse", height=7)
        for c, t, wd in (("#0", "nazwa", 200), ("mac", "MAC", 150), ("port", "port COM", 90), ("res", "wynik próby", 360)):
            self.bt_tree.heading(c, text=t); self.bt_tree.column(c, width=wd, stretch=(c == "res"))
        self.bt_tree.tag_configure("elm", foreground=GREEN); self.bt_tree.tag_configure("no", foreground=MUTED)
        self.bt_tree.pack(fill="x", padx=8, pady=6)
        box, self.bt_box = self._textbox(w, height=8); box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._autowrap_all(w)
        self._bt_stop = threading.Event(); self._bt_rows = []
        self._bt_scan_start(False)                       # od razu lista (szybko), proby - przyciskiem

    def _bt_scan_start(self, probe=True):
        if getattr(self, "_bt_busy", False):
            return
        if probe and self.be and self.be.kind == "ELM" and not messagebox.askyesno(
                "Skan BT", "Adapter ELM jest teraz połączony, więc skan go nie sprawdzi.\n\nKontynuować mimo to? (Aby go sprawdzić, najpierw kliknij Rozłącz.)"):
            return
        self._bt_busy = True; self._bt_stop.clear()
        out = lambda s: self.q.put(("bt", s))
        baud = int(float(self.cfg.get("elm_baud", 38400)))
        def job():
            try:
                rows = B.scan(out, self._bt_stop.is_set, probe_all=probe, baud=baud)
            except Exception as ex:
                out("! Skan przerwany. " + self._plain(ex, "skan Bluetooth")); rows = []
            self.q.put(("btscan", rows))
        threading.Thread(target=job, daemon=True).start()

    def _bt_scan_done(self, rows):
        self._bt_busy = False; self._bt_rows = rows
        macs = [r["mac"] for r in rows if r["mac"]]
        if macs:
            self.cfg["macs"] = list(dict.fromkeys(macs + self.cfg.get("macs", [])))[:20]; self.save_cfg()
            self.mac_cb.configure(values=[""] + self.cfg["macs"])
        if getattr(self, "bt_tree", None) is None or not self.bt_tree.winfo_exists():
            return
        self.bt_tree.delete(*self.bt_tree.get_children())
        for i, r in enumerate(rows):
            res = "nie sprawdzano" if r["ok"] is None else (("✓ ELM327 · " if r["ok"] else "✗ ") + r["info"])
            self.bt_tree.insert("", "end", iid=str(i), text=r["name"] or "?", values=(r["mac"] or "-", r["port"] or "-", res),
                                tags=("elm",) if r["ok"] else (("no",) if r["ok"] is False else ()))
        elm = [i for i, r in enumerate(rows) if r["ok"]]
        if elm:
            self.bt_tree.selection_set(str(elm[0]))
        out = self._bt_box_alive()
        if out is not None:
            self._append(out, f"Znaleziono {len(rows)} urządzeń" + (f", ELM327: {len(elm)}" if any(r['ok'] is not None for r in rows) else
                                                                    " (bez prób - kliknij 'Skanuj i sprawdź ATZ')"))
            if not rows:
                self._append(out, "Brak urządzeń BT: sparuj adapter w Windows (Ustawienia → Bluetooth, PIN 1234 lub 0000).")

    def _bt_use(self, how):
        sel = self.bt_tree.selection() if getattr(self, "bt_tree", None) is not None else ()
        if not sel:
            messagebox.showinfo("Skan BT", "Zaznacz urządzenie na liście.", parent=self.bt_win); return
        r = self._bt_rows[int(sel[0])]
        if how == "mac":
            if not r["mac"]:
                messagebox.showinfo("Skan BT", "To urządzenie nie podało adresu Bluetooth. Użyj przycisku z portem albo wybierz inne.", parent=self.bt_win); return
            self.mac_var.set(r["mac"]); txt = f"MAC {r['mac']} (RFCOMM) - kliknij Połącz"
        else:
            if not r["port"]:
                messagebox.showinfo("Skan BT", "To urządzenie nie ma portu. Użyj przycisku z adresem MAC albo sparuj adapter w Windows.", parent=self.bt_win); return
            self.mac_var.set("")
            vals = list(self.port_cb.cget("values") or [])
            pick = next((v for v in vals if v.split()[0] == r["port"]), None)
            if pick is None:
                pick = f"{r['port']}  |  {r['name']} (skan BT)"; self.port_cb.configure(values=[pick] + vals)
            self.port_cb.set(pick); txt = f"port {r['port']} - kliknij Połącz"
        self.kind_var.set("ELM"); self.status.configure(text=f"Skan BT: wybrano {txt}")
        self.bt_win.destroy()

    # ================================================================ settings / files
    def save_settings(self):
        try:
            for k in ("p4_ms", "gap_ms", "preset_delay_ms", "elm_baud", "honda_pause_ms", "kkl_p3_ms", "sim_engine_off_s"):
                self.cfg[k] = int(round(float(self.set_vars[k].get().replace(",", "."))))
            self.cfg["kkl_p3_ms"] = min(max(self.cfg["kkl_p3_ms"], 10), 100)
            self.cfg["sim_engine_off_s"] = min(max(self.cfg["sim_engine_off_s"], 0), 3600)
            self.cfg["kkl_len_end"] = bool(self.set_vars["kkl_len_end"].get())
            K.parse_blocks(self.set_vars["honda_blocks"].get())
            for x in self.set_vars["honda_raw"].get().replace(" ", "").split(","):
                if x and not 0 <= int(x, 16) <= 0xFF:
                    raise ValueError
        except ValueError as ex:
            self._plain(ex, "zapis ustawień"); messagebox.showerror("Ustawienia", "Nie zapisano: w grupie Adaptery albo Zaawansowane jest niepoprawna wartość.\n\nWpisz liczby całkowite, a bloki i bajty Hondy w takiej postaci jak dotąd."); return
        err = self._save_variants()
        if err:
            messagebox.showerror("Ustawienia", err); return
        self.cfg["honda_blocks"] = self.set_vars["honda_blocks"].get().strip()
        self.cfg["honda_raw"] = self.set_vars["honda_raw"].get().strip()
        self.cfg["honda_pause_ms"] = min(max(self.cfg["honda_pause_ms"], 0), 200)
        self.cfg["elm_proto"] = self.set_vars["elm_proto"].get().strip() or "3"
        self.cfg["elm_extra"] = self.set_vars["elm_extra"].get().strip()
        self.cfg["elm_rc"] = bool(self.set_vars["elm_rc"].get())
        self.cfg["p4_ms"] = min(max(self.cfg["p4_ms"], 0), 20); self.cfg["gap_ms"] = max(self.cfg["gap_ms"], 25)
        self.cfg["init_method"] = self.set_vars["init_method"].get()
        try:                                              # szacunek mocy / spalania
            for k, lo_, hi_ in (("inj_ccmin", 50, 2000), ("fuel_corr", 0.5, 1.5), ("ve_scale", 0.5, 1.5), ("car_mass", 700, 2500), ("car_cda", 0.3, 1.5), ("car_crr", 0.005, 0.03),
                                ("drive_loss", 0, 30), ("bridge_port", 1024, 65535), ("tps_min", 0, 40), ("tps_max", 40, 100), ("map_ref", 60, 110),
                                ("al_ect", 80, 130), ("al_volt", 11, 14.5), ("al_tft", 5, 50)):
                x = min(max(float(self.set_vars[k].get().replace(",", ".")), lo_), hi_)
                self.cfg[k] = int(round(x)) if k in INT_KEYS else x
                self.set_vars[k].set(f"{self.cfg[k]:g}")
            for k in ("p4_ms", "gap_ms", "preset_delay_ms", "elm_baud", "honda_pause_ms", "kkl_p3_ms", "sim_engine_off_s"):
                self.set_vars[k].set(str(self.cfg[k]))
            a = self.set_vars["amb_t"].get().strip().replace(",", ".")
            self.cfg["amb_t"] = f"{min(max(float(a), -40), 50):g}" if a else ""; self.set_vars["amb_t"].set(self.cfg["amb_t"])
        except ValueError:
            messagebox.showerror("Ustawienia", "Nie zapisano: w grupie Auto, Moc i spalanie albo Alarmy jest tekst zamiast liczby.\n\nWpisz liczby, np. 190, 1,0 i 1150."); return
        if self.cfg["tps_max"] - self.cfg["tps_min"] < 30:
            messagebox.showerror("Ustawienia", "Przepustnica: pełna musi być co najmniej 30 % wyżej niż zamknięta (np. 11 i 92)."); return
        ty = self.set_vars["tyre"].get().strip().upper().replace(" ", "")
        if not P.tyre_circ(ty):
            messagebox.showerror("Ustawienia", "Opony: wpisz rozmiar jak 185/60R14."); return
        for k in ("al_sound", "sim_warm", "sim_fault"):
            self.cfg[k] = bool(self.set_vars[k].get())
        self.cfg["sim_log"] = self.set_vars["sim_log"].get().strip()
        if self.cfg["sim_log"] and not os.path.isfile(self.cfg["sim_log"]):
            messagebox.showerror("Ustawienia", "Symulator: nie ma takiego pliku CSV. Wybierz go ponownie albo wyczyść pole."); return
        self.cfg["tyre"] = ty; self.set_vars["tyre"].set(ty)
        self._configure_all(); self.ecu_det_lbl.configure(text=self._ecu_det_txt())
        if self.be and self.be.kind == "KKL":
            self.be.link.cfg.update(self._link_cfg())
        if self.be and self.be.kind == "ELM":
            self.be.cfg.update(self._elm_cfg()); self.be.link.rc = 1 if self.cfg["elm_rc"] else None
        self.save_cfg(); self.status.configure(text="Ustawienia zapisane. Komendy startowe ELM zadziałają po ponownym połączeniu.")

    def save_cfg(self):
        """5.11: zapis atomowy - plik tymczasowy, potem podmiana. Przerwany zapis nie psuje ustawien."""
        tmp = CFG_PATH + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=2, ensure_ascii=False); f.flush(); os.fsync(f.fileno())
            os.replace(tmp, CFG_PATH)
        except Exception as ex:
            self._log(f"! nie zapisano konfiguracji: {type(ex).__name__}: {ex}", force=True)
            try:
                self.status.configure(text="Nie zapisano ustawień: plik jest zablokowany albo folder jest tylko do odczytu. Przenieś program np. do Dokumentów.")
            except tk.TclError:
                pass

    def save_text(self, widget):
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialdir=LOG_DIR, filetypes=[("Tekst", "*.txt")])
        if p:
            with open(p, "w", encoding="utf-8") as f:
                f.write(widget.get("1.0", "end"))

    def on_close(self):
        tr = getattr(self, "trip", None)
        if tr and self.worker and self.worker.is_alive() and tr.state != "koniec":
            if not messagebox.askyesno("Trasa trwa", "Trasa jest nagrywana.\nZakończyć nagrywanie i zamknąć program?\n\n"
                                       "Tak = zapisz i zamknij, Nie = wróć do nagrywania"):
                return
            # 5.11: odczyt koncowy skrocony do ok. 4 s (dawniej do 20 s przy czekaniu tylko 8 s - koniec CSV mogl zginac);
            # czekamy, az watek zamknie CSV, a okno pokazuje postep
            tr.final_limit_s = 4.0
            self.stop(); self.status.configure(text="Zamykam: zapisuję koniec trasy (do ok. 25 s)…")
            t_end = time.time() + 25
            while self.worker.is_alive() and time.time() < t_end:
                self.worker.join(timeout=0.2)
                try:
                    self.root.update()
                except tk.TclError:
                    break
            if self.worker.is_alive():
                self._log("! zamykanie: wątek trasy nie skończył w 25 s – CSV może nie mieć końcówki", force=True)
        self.stop()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=2)
        self.cfg["sim"] = self.sim_var.get(); self.cfg["kind"] = self.kind_var.get(); self.save_cfg()
        try:
            if self.be:
                self.be.close()
        except Exception:
            self._ignored("zamykanie adaptera")
        try:
            with self.log_lock:
                self.logfile.close()
        except (OSError, ValueError):
            pass
        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)
    except Exception:
        pass
    app = App(root)
    if "--dojazd" in sys.argv[1:]:                        # skrot: start.bat --dojazd
        root.after(1500, app.commute_start)
    root.mainloop()
