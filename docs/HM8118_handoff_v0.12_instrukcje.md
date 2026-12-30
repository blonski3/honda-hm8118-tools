# HM8118 capacitor tester – pakiet przekazania projektu + instrukcje dla kolejnego modelu (cel: v0.12)

Autor projektu: project author · Data: 2026-12-22 · Stan bazowy: **v0.10** (bundle `hm8118_app_v0.10 4.md`) + **v0.11 jako skrypt patch** (`patch_hm8118_v0_11b.py`)

---

## 0. Jak użyć tego pliku (dla użytkownika)

Do rozmowy z kolejnym modelem dołącz **trzy pliki**:
1. `hm8118_app_v0.10 4.md` – pełny kod źródłowy v0.10 (18 plików, format bundle).
2. `patch_hm8118_v0_11b.py` – skrypt, który zmienia v0.10 w v0.11 (ESR „typical used”, formowanie DP832A).
3. Ten plik – kontekst, decyzje, wymagania i zadania.

Pierwsza wiadomość do modelu: *„Przeczytaj HM8118_handoff_v0.12_instrukcje.md w całości, potem bundle v0.10 i patch v0.11. Przygotuj v0.12 zgodnie z sekcją 8.”*

---

## 1. Rola i zasady pracy dla modelu (OBOWIĄZKOWE)

Jesteś starszym inżynierem Python/Tkinter i metrologii LCR. Przejmujesz istniejącą, działającą aplikację. Twoje zadanie to **dopracowanie**, a nie przepisanie od zera.

Zasady:
1. **Komunikacja po polsku**, terminologia techniczna po angielsku. Teksty w GUI i README pozostają **po angielsku**, tak jak w obecnej aplikacji.
2. **Baza = dostarczony bundle v0.10 + patch v0.11.** Nie rekonstruuj plików z pamięci ani z fragmentów. Jeśli jakiegoś pliku nie masz albo jest ucięty, **powiedz to wprost i poproś o niego**. Nie wymyślaj zawartości.
3. **Deliverable = jeden plik `hm8118_app_v0.12.md`** w dokładnie tym samym formacie bundle co v0.10 (patrz sekcja 2.3). Użytkownik rozpakowuje go własnym programem; **nie edytuje kodu ręcznie**. Nie oddawaj patchy do ręcznego wklejania ani diffów.
4. Każda zmiana kodu = **nowa wersja** (`APP_VERSION`, nagłówek bundle, README „Changes in v0.12”).
5. **Zachowaj wszystkie decyzje użytkownika z sekcji 4.** Zmiana ustalonego zachowania tylko wtedy, gdy zadanie z sekcji 8 tego wymaga, i zawsze z opisem w README.
6. **Uczciwy status testów.** Napisz dokładnie, co uruchomiłeś (testy core, fake-Tk, symulator) i czego nie (prawdziwy Tk na Windows, fizyczny HM8118, DP832A). Nie twierdź, że plik został dostarczony, dopóki go nie zapisałeś i nie sprawdziłeś.
7. **Nie zgaduj komend zdalnych.** Każda nowa komenda HM8118 musi mieć źródło: rozdział 10 „Command Reference” instrukcji R&S HM8118 (wersja 06, 2016). Jeśli nie możesz jej zweryfikować, oznacz ją w kodzie i w Setup jako `unverified`, trzymaj w edytowalnych szablonach (`commands` w configu) i nie wysyłaj jej automatycznie bez akcji użytkownika.
8. **Odróżniaj pomiar od hipotezy.** Wartości katalogowe, modele i obserwacje z używanych części opisuj jako takie.
9. Odpowiedź końcowa: krótka. Wersja, lista zmian, status testów, otwarte pytania. Bez lania wody.

---

## 2. Kontekst projektu

### 2.1 Sprzęt i zastosowanie
- **Mostek LCR Hameg / R&S HM8118**, USB (VCP, pyserial), 9600 Bd, EOL `\r`. Port u użytkownika: `COM23`.
- **Zasilacz Rigol DP832A** (USB-TMC) – do formowania kondensatorów (od v0.11).
- Mierzone są **używane kondensatory elektrolityczne THT z wylutu** (general purpose). Wszystkie zostają w zasobach użytkownika. Aplikacja ma **porównywać partię i wskazywać najgorsze sztuki**, a nie odrzucać według specyfikacji nowej części.
- System: Windows, Python 3.12, `.venv`, uruchamianie przez `run_app.bat`.

### 2.2 Pliki projektu (v0.10)
| Plik | Rola |
|---|---|
| `hm8118_app.py` | GUI Tkinter (dark). Zakładki: C / ESR meter, Capacitor batch, Sweeps; Advanced: Terminal, Commands, Log. Wysuwany panel ⚙ Setup |
| `hm8118_core.py` | I/O mostka (Serial + Simulator), parametry z Z, ocena, wykresy matplotlib, raport HTML |
| `esr_reference.json` | tanδ @120 Hz (Nichicon UVZ), model ESR nowej części (tabela 100 kHz low-ESR ×3, small-C floor, czynniki f) |
| `hm8118_config.json` | konfiguracja (zapisywana przez aplikację) |
| `requirements.txt` | pyserial, matplotlib (v0.11 dodaje pyvisa, pyvisa-py, pyusb, libusb-package) |
| `setup_venv.bat`, `run_app.bat` | instalacja / start |
| `tests/test_core.py`, `tests/test_gui_logic.py`, `tests/fake_tk.py`, `tests/stub/...` | testy bez wyświetlacza (symulator + fake Tk) |
| v0.11: `reform_dp832.py`, `tests/test_reform.py` | formowanie DP832A + testy (symulator) |

### 2.3 Format bundle (krytyczne – ekstraktor użytkownika)
~~~text
## Project Bundle
Root: C:\Users\USER\Downloads\hm8118_app
Version: v0.xx · Author: project author
### File Index
- <ścieżka> (Source files)
...
### Extraction Format
Each file is stored under a level-2 heading with its relative path, followed by optional metadata and one fenced code block.
## <ścieżka/względna>
bundle-meta: {"mode": "text", "category": "source"}
```<lang>
<zawartość pliku>
```
~~~
- Każdy plik: nagłówek ze ścieżką, linia `bundle-meta`, **jeden** blok kodu. W v0.10 nie ma sum kontrolnych ani liczby linii.
- Uzupełnij **File Index** o nowe pliki (`reform_dp832.py`, `tests/test_reform.py`, nowe moduły).
- Jeśli plik zawiera ``` w treści, użyj dłuższego fence (````).
- Przed oddaniem **rozpakuj własny bundle skryptem** (parsowanie nagłówków + fence), skompiluj każdy `.py`, sparsuj każdy `.json` i uruchom testy na rozpakowanym drzewie.

---

## 3. Stan funkcjonalny v0.10 (zaimplementowane, przetestowane na symulatorze)

**Połączenie:** auto-detect portów (pomija Bluetooth, próbuje 9600/19200/38400/115200, IDN zawiera HM8118/HAMEG/ROHDE), auto-connect przy starcie, symulator. Przy connect wysyłane są: level, rate, CIRC (SER), bias off, trigger.

**Odczyt:** pomiar w **Z-θ** (PMOD 6), niezależny od SER/PAR mostka; wszystkie parametry (Cs, ESR, D, Q, |Z|, θ, Xs, Ls, Cp, Rp) liczone w aplikacji. Synchronicznie `STRT` + `*WAI` + `XALL?`. Po każdym pomiarze, sweepie i kalibracji mostek wraca (`park`) do **C-R, SER, f(C) = 100 Hz, trigger ciągły**, więc front panel pokazuje żywy wynik.

**Weryfikacja SER:** na pierwszym kondensatorze sesji odczyt C-R jest porównywany z Z-θ. Jeśli mostek dał wartości równoległe, próbowane są inne kody CIRC, a działający jest zapisywany (`circuit`, `circuit_verified`). **Mapowanie CIRC na fizycznym HM8118 nie jest potwierdzone z instrukcji.** Symulator zakłada 0=SER, 1=PAR, 2=AUTO; config domyślnie ma `circuit: 1`.

**C / ESR meter:** C, D @ f(C) (domyślnie 100 Hz), ESR @ f(ESR) (domyślnie 10 kHz). Szybkie przyciski: C 100 Hz/1 kHz/10 kHz, ESR 100 Hz/1 kHz/10 kHz/100 kHz. Opcja „One frequency only”. Trzy kafle z jednostką przy liczbie i stałą liczbą cyfr (zera końcowe zachowane, ograniczone rozdzielczością mostka). Tabela wszystkich parametrów (kolumna na każdą częstotliwość). Pomiar ciągły (mostek w swoim triggerze, aplikacja czyta co 1–10 s). REF i Δ vs REF. Reading log (przycisk/L, „log every reading”).

**Capacitor batch:** wiele batchy z unikalnymi nazwami. Zmiana nominału lub napięcia w batchu z częściami wywołuje pytanie przy MEASURE: nowy batch / zmień ten / anuluj. Nominal i Rated V startują puste. Pomiar: Space/F5. Auto-measure (wykrycie włożenia → 2 stabilne odczyty → pomiar → czekanie na wyjęcie). Re-measure sel. nadpisuje w miejscu z ID `n*` (stare wartości w `prev`). Delete usuwa (klawisz i przycisk, z potwierdzeniem). Kontrola kontaktu: 2 odczyty, ΔC > 1 % lub ΔESR > 5 % i > 2 mΩ → powtórka, potem WARN „contact?”. Ocena: ΔC vs tolerancja, ESR/median partii, ESR/catalog; tanδ/spec **tylko informacyjnie (ⓘ)**. Trzy wykresy słupkowe (ΔC, ESR, tanδ lub D) z gradientem kolorów, tooltipem po najechaniu i kliknięciem zaznaczającym wiersz. Zwarta tabela, kolumny dopasowane do liczb, najnowszy wiersz zawsze widoczny.

**Sweeps:** frequency (wszystkie 69 częstotliwości z zakresu, log X z etykietami Hz), AC level (pasmo ±1 % mediany), DC bias 0–5 V (`bias_settle_s` 1,5 s, retry, stop po 3 błędach), time/drift. Zawsze rate FAST. Zmiana typu = pusty wykres (stare ślady zostają w raporcie). Domyślny wykres Cs/ESR, szybkie pary C/ESR, |Z|/θ, D/Ls. SRF/ESL. Ślad referencyjny („golden part”) jako opcja.

**Kalibracja:** okno OPEN/SHORT **przy każdym starcie** po połączeniu. Kreator sam wykrywa stan zacisków (3 stabilne odczyty @1 kHz). Kalibracja zawsze w C-R + SER. Pokazuje datę ostatniej kalibracji.

**Pozostałe:** autosave po każdym wyniku + propozycja przywrócenia przy starcie (.bak przy odmowie); sesje JSON; raport HTML na Pulpicie (karty, wykresy, tabele, sweepy, log mernika, źródła referencji); jednorazowe ostrzeżenie o rozładowaniu (limit HM8118: 1 J, V < √(2/C)); naprawa danych z v0.8 (PAR).

---

## 4. Decyzje użytkownika – NIE ZMIENIAĆ bez polecenia

| Obszar | Decyzja |
|---|---|
| Częstotliwości | C i D przy **100 Hz**, ESR przy **10 kHz** (meter i batch). **Bez 120 Hz w tekstach** – 100 Hz traktujemy jak 120 Hz katalogowe. C przy 100 kHz nie ma sensu (nie ma go w quick C) |
| Nominal / Rated V | **Brak wartości domyślnej** (puste „—”) |
| Mostek | Wyświetlacz zawsze **C-R, tryb SER**. Pomiar może iść w Z-θ, ale na koniec przełączenie na C-R. Po sweepie powrót do 100 Hz. Kalibracja OPEN/SHORT w SER |
| Kalibracja | Okno kalibracji **przy każdym uruchomieniu** (info o ostatniej kalibracji zostaje) |
| Wyświetlanie | Jednostki **przy liczbie** w kaflach. Liczba cyfr zgodna z rozdzielczością zakresu – **zer końcowych nie obcinać**, ale nie pokazywać cyfr, których mostek nie rozróżnia |
| Status części | Części są używane. **tanδ/spec nigdy nie powoduje REJECT** – tylko znacznik ⓘ. Odchyłka od specyfikacji nowej części nie jest warunkiem odrzucenia |
| ESR | Odniesienie = **typowy ESR używanej części** (mediany z partii użytkownika), nie limit nowej części. Wyższy ESR małych obudów jest akceptowalny – decyzja należy do użytkownika |
| Batche | Batche **ściśle rozdzielone** (wykres i tabela tylko bieżącego batcha) |
| Re-measure | Nadpisuje zaznaczony pomiar, ID `n*` |
| Delete | Klawisz Delete usuwa zaznaczony rekord |
| Tabela | Zwarta, kolumny na szerokość liczb, przewijanie do najnowszego wiersza |
| Wykres | Tooltip z wartością przy kursorze; klik słupka = zaznaczenie i przewinięcie do wiersza |
| Sweep | Rate FAST na stałe (bez opcji). Domyślnie Cs i ESR. Zmiana typu odświeża wykres. Bez opisu napięć pod sweepem. Pasmo ±1 % zamiast tekstu |
| Funkcje odrzucone | **Dobieranie grup / matched pairs – NIE. Baza producentów – NIE.** Temperatura otoczenia – niski priorytet (wyświetlić, jeśli mostek zwraca) |
| Opcjonalne | Ślad referencyjny w sweepach – opcja (użytkownik może kazać usunąć) |
| Dostawa | Jeden bundle `.md`, kolejna wersja, krótki opis zmian, szczery status testów |

---

## 5. v0.11 (dostarczona jako `patch_hm8118_v0_11b.py`, niezweryfikowana na prawdziwym pliku)

Uruchomienie: `python patch_hm8118_v0_11b.py "hm8118_app_v0.10 4.md"` → `hm8118_app_v0.11.md`. Skrypt kończy się bez zapisu, jeśli nie znajdzie któregoś fragmentu (anchora). Testowany był na syntetycznym bundle z tymi samymi anchorami, **nie na prawdziwym v0.10**.

**Zadanie modelu:** zastosuj patch do v0.10 (uruchom skrypt) albo, jeśli anchory się nie zgadzają, wprowadź **te same zmiany ręcznie w kodzie**. Wynik ma być bazą v0.12.

### 5.1 ESR „typical used”
- `Reference.esr_ref(c, v, f, type)` → `(value, "used")` z `used_points`, inaczej `(esr_max, "new")`.
- Dokładne C/V: średnia geometryczna median ważona n. Inne C/V: trend `log ESR = a + b·log C + c·log V` (wagi √n) + lokalna korekta reszt (jądro Gaussa, `used_kernel_decades` 0,3). Inna częstotliwość: skalowanie jak w modelu nowej części. Low-ESR: wartość / `general_purpose_factor` (3).
- Progi ESR/ref: **warn 1,5×, reject 2,5×** (migracja configu `defaults_rev` 11).
- Przycisk „Add batch median to ESR reference” (≥ 5 części, ESR @10 kHz, etykieta z nazwą i datą, zastępuje punkt o tej samej etykiecie).
- Etykiety: kolumna „ESR/ref”, linie wykresu „typical used” / „2.5× typical (reject)”, raport.
- Auto-measure: „OPEN: no reading (|Z| over range)” zamiast „|Z| —”.

### 5.2 Punkty referencyjne (ESR @10 kHz, mediany używanych THT, HM8118)
| C [µF] | V | ESR [Ω] | n | Źródło |
|---|---|---|---|---|
| 4,7 | 25 | 1,34 | 5* | wcześniejsze sesje |
| 10 | 16 | 1,56 | 5* | wcześniejsze sesje |
| 22 | 25 | 1,82 | 5* | wcześniejsze sesje |
| 33 | 25 | 0,84 | 5* | wcześniejsze sesje |
| 47 | 25 | 0,96 | 5* | wcześniejsze sesje |
| 100 | 25 | 0,505 | 5* | wcześniejsze sesje |
| 22 | 16 | 1,4162 | 8 | Batch 2 |
| 47 | 25 | 1,1845 | 36 | Batch 3 (limit kat. nowej 1,2600) |
| 220 | 16 | 0,33112 | 74 | Batch 4 (limit 0,46200) |
| 220 | 50 | 0,10831 | 10 | Batch 5 (limit 0,44940) |
| 470 | 16 | 0,22263 | 41 | Batch 6 (limit 0,26880) |
| 1000 | 35 | 0,05064 | 10* | Batch 7 (limit 0,14280) |

\* n założone, prawdziwe nieznane. Rozrzut z powodu różnych rozmiarów obudów: około ±40 %. To **obserwacje**, nie dane producenta.

### 5.3 Formowanie kondensatorów – Rigol DP832A (`reform_dp832.py`)
- Przycisk w zakładce Batch: „Reform capacitor (Rigol DP832A)” otwiera osobne okno (Toplevel); nominal i napięcie pobierane z batcha.
- Algorytm (wzorowany na AkBKukU/GPIB-Capacitor-Reforming-Web): napięcie rośnie krokami `dv` (1 V) przy limicie prądu (5 mA). Kolejny krok dopiero, gdy I < próg (0,5 mA). Po osiągnięciu celu (domyślnie napięcie znamionowe) utrzymanie przez 5 min, potem porównanie prądu z k·C·V µA (k = 0,01, min 3 µA). Przerwanie, gdy krok nie postępuje przez 10 min (zwarcie lub duży upływ). Limit całkowity 90 min.
- SCPI: `:APPL CHn,V,I`, `:OUTP CHn,ON|OFF`, `:MEAS:ALL? CHn`, `:OUTP:OVP[:VAL]`, `:OUTP:OCP[:VAL]` (rodzina DP800 – **zweryfikować z Programming Guide**).
- Bezpieczeństwo: wyjście OFF przy Stop, błędzie, timeoucie i zamknięciu okna; OVP/OCP ustawiane. **CH1/CH2 maks. 30 V, bez trybu szeregowego.** Po zakończeniu obowiązkowe ostrzeżenie: kondensator jest naładowany (DP832A nie rozładowuje), rozładować przez 100 Ω–1 kΩ i sprawdzić woltomierzem przed HM8118.
- Wykres V/I na żywo, CSV na Pulpicie, `reform_config.json`, symulator (checkbox).
- **Ograniczenie:** odczyt prądu DP832A jest zbyt zgrubny na µA, więc prąd końcowy to wskazanie, nie pomiar upływu.
- **JIS C 5101-4 / IEC 60384-4, pkt 4.1 (pre-conditioning):** z normy brana jest tylko ogólna idea przyłożenia napięcia znamionowego przed pomiarem. Pełnego tekstu nie zweryfikowano. Wcześniej podawane wartości (~1 h, rezystor 1 kΩ, 0,01·CV/0,03·CV) **nie są potwierdzone**. Profil krokowy **nie jest procedurą normatywną** i tak ma być opisany w UI i README.
- Testy: 5 testów symulatora przechodzi (pełny przebieg, zwarcie, stop, wyjątek USB, CSV). **Okno Tk nie było uruchomione**, fizyczny DP832A nie był testowany.

---

## 6. Parametry potwierdzone w testach – mają być domyślne i opisane w Setup

| Parametr (config) | Domyślnie | Źródło potwierdzenia | Opis do Setup (EN, krótko) |
|---|---|---|---|
| `f_c` | 100 Hz | użytkownik, praktyka | Frequency for C and D (catalog 120 Hz ≈ 100 Hz) |
| `f_esr` | 10 kHz | użytkownik, praktyka | Frequency for ESR |
| `meas_mode` | Z-THETA | testy + naprawa błędu PAR v0.8 | Readout independent of SER/PAR; display stays C-R |
| `circuit` / `circuit_verified` | auto-weryfikacja | symulator; sprzęt niepotwierdzony | SER code found on the first capacitor |
| `level_v` | 1,0 V | praktyka | AC test level |
| `rate` | Medium (sweep: Fast) | praktyka | Measurement speed |
| `sync_read` | True | testy | STRT + *WAI + XALL? |
| `settle_s` | 0,35 s | testy | Wait after a setting change (async mode only) |
| `contact_tol_c_pct` / `_esr_pct` / `_esr_abs` | 1 % / 5 % / 2 mΩ | testy + praktyka | Two readings must agree, otherwise "contact?" |
| `bias_settle_s` | 1,5 s | naprawa sweepa DC bias | Electrolytic charges through the bias source |
| `cal_wait_s` | 10 s | praktyka | Duration of OPEN/SHORT |
| `open_ohm` / `short_ohm` | 10 MΩ / 1 mΩ | testy | Detection of empty / shorted clips |
| `cont_interval_s` | 3 s | praktyka | Continuous refresh |
| `eval.tol_pct` | 20 % | praktyka | C tolerance |
| `eval.esr_med_warn/reject` | 1,5× / 2,5× | praktyka | ESR vs batch median |
| `eval.esr_cat_warn/reject` | 1,5× / 2,5× (v0.11) | dane batchy 3–7 | ESR vs typical used part |
| `eval.ref_warn/reject` | 1× / 2× | – | tanδ marker only (never rejects) |
| reform: dv / I lim / I step / hold | 1 V / 5 mA / 0,5 mA / 5 min | symulator | profile, not a standard |

Wymaganie: każde pole w Setup ma **etykietę z jednostką, tooltip lub opis w jednej linii, wartość domyślną widoczną i przycisk „Reset to tested defaults”** (osobno dla sekcji). Wartości potwierdzone tylko w symulatorze oznacz ikoną/tekstem „sim-tested”.

---

## 7. Plan: pełne ustawienia HM8118 z poziomu aplikacji

Źródło: menu SETUP / CORR / SYST z instrukcji R&S HM8118 (rozdz. 7), komendy z rozdz. 10. **Kolumna „Komenda” – tylko te oznaczone ✔ są już w kodzie. Pozostałe model MUSI zweryfikować w rozdz. 10 przed użyciem.** Brak weryfikacji oznacza szablon `unverified`, wysyłany tylko przyciskiem „Apply”.

| Grupa | Ustawienie (panel) | Komenda | UI w Setup → „HM8118 instrument” |
|---|---|---|---|
| Pomiar | Funkcja (PMOD: AUTO, L-Q, L-R, C-D, C-R, R-Q, Z-θ, Y-θ, R-X, G-B, N-θ, M) | `PMOD` ✔ | combo „Front-panel display” (domyślnie C-R) |
| Pomiar | Schaltungsart SER/PAR/AUTO | `CIRC` ✔ (mapowanie niepotwierdzone) | radio SER/PAR/AUTO + status weryfikacji |
| SETUP | FRQ – częstotliwość (69 wartości) | `FREQ` ✔ | combo (park frequency) |
| SETUP | LEV – poziom AC 0,05–1,5 V | `VOLT` ✔ | combo/entry |
| SETUP | BIAS – wewnętrzny DC bias 0–5 V / zewnętrzny / prąd bias | `BIAS`, `VBIA` ✔; prąd bias: zweryfikować | combo off/int/ext + entry V; ostrzeżenie o polaryzacji |
| SETUP | RNG – auto / hold / ręczny zakres | zweryfikować | combo Auto / Hold / zakres 1–6 |
| SETUP | SPD – Fast / Medium / Slow | `RATE` ✔ | combo |
| SETUP | TRIG – continuous / manual / external | `MMOD` ✔ (wartości założone) | combo |
| SETUP | DELAY – opóźnienie triggera | zweryfikować | entry ms |
| SETUP | AVG – uśrednianie (liczba / medium) | zweryfikować; obecnie średnia w aplikacji | entry + checkbox „average in instrument” |
| SETUP | VM / IM – wyświetlanie napięcia/prądu na DUT | zweryfikować | checkbox; odczyt do kafla „test signal” |
| SETUP | GUARD | zweryfikować | combo off/drive/auto |
| SETUP | DEV_M / REF_M, DEV_S / REF_S – odchyłka % / ABS względem REF | zweryfikować | checkbox + entry (pozwala pokazać Δ% na mostku) |
| SETUP | CST V – constant voltage | zweryfikować | checkbox |
| CORR | OPEN / SHORT | `CROP`, `CRSH` ✔ | kreator (bez zmian) |
| CORR | LOAD + LOADM/LOADS, NUM (korekcja przy wybranych f), FUNC | zweryfikować | sekcja Advanced „Load correction” (opcjonalna) |
| SYST | KEY BEEP, CONTRAST | zweryfikować | checkbox, suwak |
| SYST | BAUDS | zweryfikować | tylko odczyt + ostrzeżenie (zmiana zrywa połączenie) |
| SYST | MAINS FRQ 50/60 Hz | zweryfikować | combo (domyślnie 50 Hz – PL) |
| SYST | INFO / `*IDN?` | `*IDN?` ✔ | etykieta |
| Pamięć | Zapis/odczyt ustawień 0–9 (0 = przy starcie) | `*SAV i`, `*RCL i` | przyciski „Save to slot / Recall slot” |
| Sync | `*WAI`, `STRT`, `XALL?` | ✔ | bez zmian |

Wymagania implementacyjne:
- Nowa sekcja Setup „HM8118 instrument” z podsekcjami (Measurement, Signal, Range & speed, Trigger, Bias, Correction, System, Memory) – zwijana, żeby panel nie był za długi.
- Model danych: `cfg["instrument"]` + mapowanie klucz → szablon komendy w `DEFAULT_COMMANDS` (edytowalne w Advanced → Commands).
- „Read from instrument” dla komend z formą zapytania `(?)` (jeśli instrukcja je przewiduje), „Apply”, „Reset to app defaults”.
- Ustawienia wymuszane przez aplikację (C-R/SER na wyświetlaczu, park 100 Hz, Z-θ do odczytu, FAST w sweepie) są **zablokowane z opisem dlaczego** albo nadpisywane po pomiarze. Użytkownik ma to widzieć.
- Zmiana RNG/AVG/DELAY ma wpływ na czas pomiaru – pokaż szacunek.
- Testy symulatora dla każdej komendy (symulator ma zapisywać wartości i zwracać je na `?`).

---

## 8. Zadania dla modelu – v0.12

Kolejność: **A → B → C → D → E → F**. Jeśli brakuje kontekstu, zrób najpierw A–C i oddaj działający bundle, a resztę opisz jako plan.

### A. Baza
1. Zastosuj patch v0.11 do `hm8118_app_v0.10 4.md`. Sprawdź wszystkie anchory, kompilację i testy (`tests/test_core.py`, `tests/test_gui_logic.py`, `tests/test_reform.py`).
2. Popraw w testach GUI asercje „catalog” → „typical used” (patch to robi; sprawdź).
3. Dodaj test GUI dla przycisku „Reform…” (fake Tk – okno ma się otworzyć bez wyjątku i przekazać nominal/napięcie).

### B. Komunikaty (audyt pełny)
Przejrzyj **każde** `status()`, `messagebox`, etykietę i tekst w raporcie. Zasady:
- Format: *co się stało → co zrobić*. Np. „OPEN |Z| = 2.6 GΩ @ 100 Hz – connect the capacitor”.
- Kolory spójne: OK zielony, WARN żółty, błąd czerwony, info akcent.
- Pasek statusu ≤ 110 znaków (pełna treść w Logu – już tak jest; zachowaj).
- Bez żargonu kodu („NoDut”, „InstrumentError”, surowe `raw` – tylko w Log).
- Jednolite nazwy: „ESR ref (typical used)”, „Nominal”, „Rated V”, „Batch”, „Part #”.
- Znane do poprawy: „Busy…” (powiedz co trwa i jak przerwać), „Not connected – open ⚙ Setup” (dodaj „or enable Simulator”), błędy sweepa (dodaj numer punktu i f/V), komunikat o weryfikacji SER (zrozumiały dla użytkownika: co ma sprawdzić na wyświetlaczu).
- Ostrzeżenie o rozładowaniu: dodaj również po formowaniu i przed pierwszym pomiarem po formowaniu.

### C. User experience
- **Pasek postępu i Stop** zawsze widoczne dla długich operacji (sweep, auto-measure, kalibracja, formowanie); ESC = Stop.
- **Skróty**: F5/Space/L/Delete – zachować; dodaj Ctrl+S (save session), Ctrl+R (report), Ctrl+N (new batch), F1 (okno skrótów).
- **Feedback dźwiękowy** (opcja, domyślnie off): krótki sygnał OK/WARN/REJECT po pomiarze w batchu i auto-measure – praca bez patrzenia na ekran.
- **Duży wynik ostatniej części** w batchu (status + C + ESR) czytelny z 1 m.
- **Statystyki batcha**: histogram ΔC i ESR (zakładka/przełącznik wykresu), min/max/mediana/σ, liczba OK/WARN/REJECT – bez zmiany głównego układu 3 wykresów.
- **Sortowanie tabeli** po kliknięciu nagłówka (domyślnie kolejność pomiaru – decyzja użytkownika; sortowanie tylko widokowe).
- **Filtr „pokaż tylko WARN/REJECT”**.
- **Eksport CSV/XLSX** batcha i sweepów (Excel: `openpyxl`, jeśli dodasz zależność – zaktualizuj `setup_venv.bat`).
- **Profile części** (zapis Nominal/Rated V/Type/tolerancja pod nazwą, np. „470/16 GP”) – szybki wybór w batchu. To nie jest baza producentów.
- Pamiętanie rozmiaru/pozycji okna i podziału PanedWindow.
- Temperatura otoczenia: tylko jeśli HM8118 ją zwraca (zweryfikować; nie wymyślać komendy) – mała etykieta w pasku statusu.
- Formowanie: po zakończeniu przycisk „Measure this part now” (przeniesienie do batcha z notatką „reformed”, z blokadą do potwierdzenia rozładowania).

### D. Setup – ustawienia i opisy
- Zrealizuj sekcję 6 (domyślne, opisy, Reset to tested defaults).
- Zrealizuj sekcję 7 (pełne ustawienia HM8118) w zakresie zweryfikowanych komend; resztę jako `unverified` z opisem.
- Sekcja „DP832A” w Setup: zasób VISA, kanał, domyślny profil formowania, przycisk „Test connection (*IDN?)”.
- Sekcja „ESR reference”: lista `used_points` (tabela: C, V, ESR, n, etykieta) z możliwością usunięcia punktu; podgląd krzywej ESR_ref(C) dla wybranego V.

### E. Funkcje inspirowane innymi aplikacjami LCR / sortującymi (zaimplementuj te z ✔, resztę opisz w README jako „possible next”)
| Funkcja | Wzór | Decyzja |
|---|---|---|
| Biny/sortowanie wg C i ESR (np. BIN1 najlepsze …), kolor i numer binu | funkcja binning HM8118 (HO118), mostki z handlerami | ✔ widokowe biny + kolumna „Bin” (konfigurowalne progi) |
| Statystyki procesu (histogram, σ, Cpk) | oprogramowanie LCR producentów | ✔ histogram + σ; Cpk opcjonalnie |
| Eksport CSV/Excel z nagłówkiem ustawień | standard w softach LCR | ✔ |
| Model zastępczy z sweepa (fit Rs–C–ESL, SRF) | analizatory impedancji | ✔ fit Rs/C/L na danych sweepa + raport |
| Limit sets / profile | mostki z funkcją comparator | ✔ profile części (C) |
| Sygnał dźwiękowy pass/fail | handlery, testery ESR | ✔ opcja |
| Etykiety/druk wyników (lista do wydruku) | testery partii | raport HTML ma sekcję „print list” (✔ proste) |
| Pomiar upływu po formowaniu (DP832A + rezystor bocznikowy i multimetr) | testery upływu | README: plan, bez implementacji |
| Porównanie sesji (ten sam batch przed/po formowaniu) | – | ✔ wybór dwóch batchy → tabela Δ C/ESR per ID |
| Dobieranie par / grup | – | **NIE (decyzja użytkownika)** |
| Baza producentów | – | **NIE (decyzja użytkownika)** |

### F. Testy i dostawa
- Wszystkie istniejące testy muszą przechodzić. Nowe testy dla każdej nowej funkcji (symulator HM8118, symulator DP832A, fake Tk).
- Test ekstrakcji bundle (rozpakowanie → compile → testy).
- README: „Changes in v0.12” (krótko, konkretnie) + sekcje „Unverified on hardware” i „Safety”.
- Odpowiedź: link do pliku, lista zmian, status testów, pytania do użytkownika (maks. 5).

---

## 9. Otwarte kwestie do weryfikacji na sprzęcie (zapytaj użytkownika lub oznacz)
1. Mapowanie `CIRC` (SER/PAR/AUTO) na fizycznym HM8118 – v0.10 sprawdza automatycznie; potwierdzić wynik z wyświetlacza.
2. Wartości `MMOD` (continuous/manual) – założone.
3. Komendy z sekcji 7 oznaczone „zweryfikować”.
4. Czy HM8118 zwraca temperaturę – nie potwierdzono.
5. DP832A: komunikacja USB (NI-VISA / UltraSigma vs pyvisa-py), poprawność OVP/OCP, rozdzielczość prądu.
6. Rzeczywista liczba części w batchu 7 (n w `used_points`).
7. Działanie okna formowania w prawdziwym Tk (niesprawdzone).
8. Norma JIS C 5101-4 pkt 4.1 – pełny tekst niezweryfikowany.

---

## 10. Wyjaśnienia merytoryczne z rozmowy (dla kontekstu)
- **tanδ (D)** = ESR·ωC = straty względem reaktancji. Katalog podaje maksimum dla nowej części przy 120 Hz/20 °C (np. 0,20 dla 16 V). Stare kondensatory mają wyższy D z powodu wzrostu ESR (wysychanie elektrolitu) i spadku C. Dla części używanych to wskaźnik, nie kryterium.
- **Limit ESR nowej części** pochodzi z modelu (tabela 100 kHz low-ESR × 3, × 1,4 przy 10 kHz, korekta małych C). Dlatego zmierzone używane części potrafią być bliskie limitowi albo go przekraczać, a mimo to są użyteczne – stąd odniesienie „typical used” w v0.11.
- **Wyższe ESR mniejszych obudów** w tej samej partii C/V jest fizycznie normalne (mniejsza powierzchnia folii i mniej elektrolitu).
- **Z-θ vs C-R:** odczyt C-R zależy od SER/PAR mostka (w PAR zwraca Cp/Rp, więc D było odwrócone – błąd v0.8). Z-θ jest jednoznaczne, a aplikacja liczy wszystko sama.
- **Bezpieczeństwo HM8118:** maks. 1 J energii na wejściu, V < √(2/C). Formowanie zawsze kończy się naładowanym kondensatorem.
