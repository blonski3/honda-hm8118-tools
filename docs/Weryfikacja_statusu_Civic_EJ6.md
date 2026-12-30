## Weryfikacja statusu Civic EJ6

28.12.2026 · aplikacja: honda\_tester 5.12 (`honda_tester_v5_12_20261228.md`). Ten dokument zastępuje audyt 5.10, skrypt `patch_v5_11_1` i raport 5.11.

### 0. Instrukcja dla Sonnet 5.6 max: wersje 5.13–5.15

Dopracuj jakość danych, komunikaty, Live, priorytety, moc i moment, Ustawienia oraz symulator, nie psując tego, co działa. Baza to `honda_tester_v5_12_20261228.md`. Przeczytaj też rozdz. 1–3, 9 i zasady stałe. Pracuj etapami, a po każdym oddaj pełną paczkę .md z listą zmian.

| Etap | Wersja | Pakiety |
| --- | --- | --- |
| 1 | 5.13 | P1 dane i komunikaty, P2 grupy i priorytety, P3 Live |
| 2 | 5.14 | P4 moc i moment, P5 Ustawienia, P6 symulator |
| 3 | 5.15 | P7 nowe funkcje, tylko wybrane przez użytkownika |

#### 0.1 Dowody z logu z telefonu (30.12)

Plik `2026-12-30_09-56-29.csv`: Car Scanner, CSV #1, 20,1 min, 10,1 km. Poproś o niego, jeśli nie ma go w Projekcie.

- POMIAR: 43 serie, w tym ok. 12 odczytów z ECU; reszta to wyliczenia i własne czujniki. `cs_csv.read_log` czyta plik bez błędu.
- POMIAR: odpowiedź co ok. 0,23 s, więc każdy główny PID co ok. 2,8 s.
- POMIAR: ECT, napięcie, obciążenie i STFT są tylko z pierwszych 65 s, TPS od 68 s. Car Scanner [nagrywa tylko czujniki widoczne na ekranie](https://www.carscanner.info/?p=188).
- POMIAR (błąd aplikacji): raport podaje „Ciecz start / max / koniec 50 / 63 / 63 °C” i średni STFT +7,3 %, choć dane kończą się w 65. sekundzie.
- POMIAR: spalanie 6,2 L/100 km wg Car Scannera, 7,8 wg aplikacji. Rozstrzygnie tankowanie.
- POMIAR: „Hamownia z logu” nie znajduje przejazdów, bo próbki są za rzadkie.
- POMIAR: biegi 3, 4 i 5 to 22,5 / 29,0 / 37,8 km/h na 1000 rpm (w kodzie 22,3 / 29,0 / 37,6).
- POMIAR: jałowy 754 rpm (mediana), MAP 27 kPa, zapłon 12°. W trasie TPS do 91,8 %, MAP do 99 kPa.

#### 0.2 P1. Dane, komunikaty, obsługa

1. Dla każdej serii licz liczbę próbek, odstęp oraz czas pierwszej i ostatniej. „Koniec” podawaj tylko, gdy ostatnia próbka jest najwyżej 30 s przed końcem logu. Inaczej: „ostatni odczyt 63 °C w 1,1 min”.
2. Średnią z serii krótszej niż połowa logu oznacz zakresem, np. „z pierwszych 1,1 min”.
3. Po otwarciu logu pokaż tabelę pokrycia i ostrzeżenia.
4. Układ poziomy (CSV #2 i #3) rozpoznaj osobną funkcją i napisz: „Wyeksportuj jako CSV #1”. CSV #3 wypełnia luki starymi wartościami, więc się nie nadaje. `read_log` bez zmian.
5. Każdy komunikat mówi, co się stało i co zrobić, bez nazw funkcji i kodów hex. Szczegóły idą do logu sesji. Przejrzyj ok. 55 wywołań `messagebox` i teksty paska stanu. „Trwa inne zadanie” ma nazwać zadanie, a brak przejazdu w hamowni podać powód.
6. Zakładki w kolejności: Trasa, Live, Logi, Testy, Czujniki, Ustawienia, Terminal. Zakończone testy Hondy przez ELM przenieś w Terminalu do „Archiwum”.

#### 0.3 P2. Grupy sygnałów i priorytety

Wybranie sygnału dołącza jego towarzyszy.

| Wybrany | Dołącz |
| --- | --- |
| MAP | IAT, RPM, TPS |
| STFT | O2 B1S1, pętla paliwa, LTFT, ECT |
| O2 B1S2 | O2 B1S1, STFT |
| Zapłon | RPM, MAP, IAT, ECT |
| Prędkość | RPM |
| ECT | IAT, RPM |
| Spalanie | RPM, MAP, IAT, STFT, LTFT, pętla, prędkość |
| Moc i moment | RPM, prędkość, MAP, TPS, IAT |

- Główne sygnały czytaj w każdym cyklu, towarzyszące po jednym na cykl.
- Przed startem pokaż przewidywane odstępy. Główny = (liczba głównych + 1) × t. Towarzyszący = liczba towarzyszących × odstęp główny. t = 0,19 s (ELM), 0,118 s (KKL OBD). Dla protokołu Hondy licz od bloków (26 ms + 20 ms przerwy).
- W Trasie zastąp sam mnożnik ×0,5 wyborem profilu. Zostaw `pick()` (spóźnienie względne); profil ustawia docelowe odstępy. Gwarancje minimum: ECT i napięcie co 20 s, LTFT co 30 s, kody co 300 s.
- Użytkownik może zapisać własny profil.

| Profil | Główne | Towarzyszące | Do czego | Odstęp główny ELM |
| --- | --- | --- | --- | --- |
| Jazda | RPM, prędkość, MAP, TPS | ECT, IAT, STFT, O2, LTFT | codzienna trasa | 0,95 s |
| Dolot | MAP, RPM, TPS | IAT, ECT, prędkość, zapłon | podciśnienie, nieszczelności, wykres MAP(RPM) | 0,76 s |
| Mieszanka | STFT, O2 B1S1, RPM | LTFT, pętla, MAP, ECT | filtr paliwa, korekty | 0,76 s |
| Sondy i katalizator | O2 B1S1, O2 B1S2, RPM | STFT, pętla, ECT | porównanie sond | 0,76 s |
| Bieg jałowy | RPM, MAP, zapłon | ECT, TPS, obciążenie, napięcie | falowanie obrotów | 0,76 s |
| Zapłon i obciążenie | zapłon, RPM, MAP | TPS, obciążenie, IAT, ECT | kąt zapłonu | 0,76 s |
| Rozgrzewanie | ECT, RPM | IAT, STFT, pętla, prędkość | termostat, czujniki | 0,57 s |
| Elektryka | napięcie (ATRV), RPM | ECT, TPS | ładowanie | ok. 0,4 s |
| Spalanie | RPM, MAP, prędkość | IAT, STFT, LTFT, pętla | L/100 km | 0,76 s |
| Moc | RPM, prędkość, MAP | TPS | hamownia | jak `PerfReader` |

Na KKL w protokole Hondy profile „Bieg jałowy” i „Elektryka” dodają IACV, ELD, ALTF i flagi.

#### 0.4 P3. Zakładka Live

1. Na górze lista „Profil” zamiast pól hex „szybkie / wolne PID”, które trafiają do „Zaawansowane”.
2. Profil ustawia sygnały, kafelki (tylko czytane i z nich liczone), serie wykresu, układ i okno czasu.
3. Kafelek pokazuje rzeczywisty odstęp. Wartość starsza niż 3 docelowe odstępy szarzeje.
4. Alarmy (kolor i dźwięk, progi w Ustawieniach): ECT > 100 °C, napięcie < 13,2 V przy pracy, |TFT| > 20 %, nowy kod lub MIL.
5. Przycisk „Ustaw to w Car Scannerze”: 4 wskaźniki na ekran i ostrzeżenie, że każdy dodatkowy czujnik wydłuża cykl o ok. 0,23 s.

#### 0.5 P4. Moc i moment

Dziś `road_dyno` bierze przyspieszenie z RPM, dodaje toczenie (Crr 0,012), powietrze (Cd·A 0,62) i straty 13 %. Nie uwzględnia nachylenia, wiatru ani pogody i podaje jedną liczbę.

1. Prowadź przez pomiar w granicach przepisów: 2. bieg 2000–6000 rpm (ok. 28–85 km/h) albo 3. bieg do 4000 rpm (ok. 90 km/h), pełny gaz, ECT ≥ 75 °C. Odrzucony przejazd ma powód.
2. Para przejazdów w obie strony na tym samym odcinku i średnia. 1 % nachylenia przy 85 km/h to ok. 3,6 KM.
3. [Korekta SAE J1349](https://ajdesigner.com/dyno-correction-factor/): cf = 1,18 × (990 / Pd) × √((T + 273) / 298) − 0,18. Pd w mbar (bez wilgotności: MAP odniesienia × 10), T to temperatura otoczenia wpisana ręcznie, bo IAT bywa zawyżone. Pokazuj „zmierzone” i „skorygowane”.
4. Test wybiegu: płaska pusta droga, luz przy pracującym silniku, 90 → 50 km/h w obie strony, tylko gdzie przepisy pozwalają. Dopasuj Crr i Cd·A z m·a = −(m·g·Crr + ½·ρ·CdA·v²). Dodaj pole `car_crr` (brak go w `DEFAULT_CFG`).
5. Wynik z zakresem i oceną A / B / C. Zakres z wariantów: masa ±40 kg, straty 11–15 %, Crr ±0,002, nachylenie ±0,5 % bez pary przejazdów.
6. Moc na kołach i na silniku osobno. Nie mieszaj z „mocą z paliwa” Car Scannera.
7. Przełożenia kalibruj z logu i zapisuj w bazie. Po udanej parze zaproponuj `ve_scale`; zmiana tylko po zatwierdzeniu.
8. Wykres z pasmem niepewności i porównanie dwóch sesji. Moment: Nm = KM × 7023,5 / RPM, bez zmian.

#### 0.6 P5. Ustawienia i baza auta

1. Blok „Baza danych auta” (`CAR_DB`) już istnieje jako tekst na sztywno. Zamień go na dane w pliku ustawień, aktualizowane przez testy (rozdz. 9.3).
2. Popraw nieaktualne wpisy: przepustnica (93 → 92,2 %), ładowanie (LO wystąpiło 28.12 przez 0,2 min), mieszanka, przełożenia, MAP odniesienia 98 kPa.
3. Domyślne z testów: `tps_max` 93 → 92,2, `tps_min` 11, `map_ref` = ostatni pomiar (bez pomiaru 101,3). P4 2 ms, cisza 60 ms, przerwa Hondy 20 ms i ATAT0;ATST16 już są. Nie nadpisuj wartości użytkownika.
4. Grupy: Auto, Adaptery, Trasa i Live, Moc i spalanie, Alarmy, Baza auta, Zaawansowane. Przy polu jedna linia: co robi i skąd wartość (POMIAR, WNIOSEK, HIPOTEZA).

#### 0.7 P6. Symulator

Dziś: RPM faluje 800–3800 przy zamkniętej przepustnicy, MAP dochodzi do 93 kPa, prędkość = RPM/50, ECT stale 94 °C, zapłon stale 11°, B1S2 stale 0,86 V, pętla zawsze zamknięta, domyślnie MIL i P0133.

| Stan | RPM | TPS surowy % | MAP kPa | Zapłon ° | Podstawa |
| --- | --- | --- | --- | --- | --- |
| Jałowy ciepły | 750–850 | 11 | 27–29 | 11–13 | log 30.12, T28w |
| Stała jazda 50–90 km/h | 1600–2500 | 14–30 | 35–50 | 20–26 | T28w, TPS to HIPOTEZA |
| Przyspieszanie | 2000–3500 | 30–70 | 50–90 | 18–28 | HIPOTEZA |
| Pełny gaz | 2000–6000 | 92 | 93–99 | 15–30 | MAP z logu 30.12, reszta HIPOTEZA |
| Hamowanie silnikiem | 3000 → 1300 | 11 | 14–30 | 10–25 | MAP min z logu, reszta HIPOTEZA |

- ECT od zimnego: ok. 39 °C po 1 min, 80 °C po 7 min, maks. 83, potem 78 (termostat).
- IAT 7–21 °C, LTFT +4,7 %, STFT −9…+19 %, B1S1 przełącza 0,0–0,9 V, B1S2 wolniej, średnio 0,7–0,8 V.
- Napięcie 14,0–14,3 V przy pracy, 12,0 V na zgaszonym, ciśnienie 98 kPa, pedał w podłodze 92,2 %.
- Pętla paliwa: zamknięta (2) i odcięcie (4); otwarta na zimno jako opcja. MIL i kody tylko po zaznaczeniu „symuluj błąd”.
- Jazda z biegami (RPM z prędkości i przełożeń) oraz tryb „Odtwórz log CSV” dla ELM i KKL.

#### 0.8 P7. Nowe funkcje (po wyborze użytkownika)

| Funkcja | Inspiracja | Po co w tym aucie | Priorytet |
| --- | --- | --- | --- |
| Dziennik tankowań → korekta spalania | pomysł własny | rozstrzyga 6,2 vs 7,8 L | wysoki |
| Odtwarzanie logu w Live | [OBD Fusion](https://apps.apple.com/app/id650684932) | analiza po jeździe | wysoki |
| Dwa logi na jednym wykresie | pomysł własny | przed i po filtrze | wysoki |
| Liczniki trasy i koszt paliwa | OBD Fusion, Car Scanner | koszt dojazdu | średni |
| Raport PDF | OBD Fusion (raporty) | dla mechanika | średni |
| Przypomnienia serwisowe | pomysł własny | filtr, olej | niski |
| GPS do nachylenia | Car Scanner, „Record location data” | lepsza hamownia | najpierw sprawdzić, co zapisuje |
| Tryby 05, 06, 09 | OBD Fusion | to ECU odpowiada NO DATA (KKL27) | nie robić |

Most Wi-Fi pozostaje odłożony.

#### 0.9 Odbiór każdego etapu

- Kompilacja wszystkich plików, odtworzenie paczki z .md, symulatory ELM i KKL, okno na atrapie tkinter. Napisz, czego nie sprawdzono.
- `cs_csv.read_log` bez zmian, CSV tylko z rzeczywistych odczytów, bez `tests/` w paczce.
- Na logu z 30.12: tabela pokrycia, brak fałszywego „koniec”, podany powód braku hamowni.
- Profil „Dolot” na symulatorze ELM (0,19 s na PID): MAP co najwyżej 0,8 s, IAT co najwyżej 3,5 s.
- Korekta J1349 dla 980 mbar i 5 °C daje ok. 0,97.

### Stan w skrócie

- **Wersja 5.12:** 5.11 + poprawki z `patch_v5_11_1` + zmiany po logach ELM z 28.12 (rozdz. 7).
- **Sprawdzone:** 5.11 na symulatorach i atrapie okna (wg raportu 5.11: 26/26 testów, Trasa ELM i KKL, Dojazd); w 5.12 tylko składnia i obecność poprawek z patcha; 5.10 działała w aucie na Windowsie (testy ELM, Dojazd, raport, wykresy).
- **Nie sprawdzone:** 5.11 i 5.12 w aucie, KKL w wersjach 5.10–5.12.
- **Najnowsze dane:** 28.12 wieczór, ELM, aplikacja 5.10: test przy zgaszonym silniku i trasa 11,3 km. Naklejka ECU: 29.12.

### 1. Projekt i zasady

- **Auto:** Civic EJ6 1996 sedan DX, import z Kanady, D16Y7 bez VTEC, manual, bez ABS, z ELD, bez świateł dziennych. Masa 1150 kg (1052 kg + 90 kg kierowca), opony 185/60 R14.
- **Sprzęt:** klon ELM327 „v1.5” (BT), kabel KKL 409.1 CH340T, Poco X3 Pro z Car Scanner 2.2.52 Pro (EN). W aucie tylko gniazdo OBD.
- **Aplikacja:** Python 3.12, Windows. Wynik zawsze jako kompletna paczka .md. `cs_csv.read_log` i struktura plików bez zmian (testy do auta są pozycjami w karcie Testy). Cel: własna aplikacja na PC i telefon.
- **Adapter:** ELM i KKL równorzędne. KKL będzie częściej testowany i docelowo używany także na trasach.
- **CSV:** tylko rzeczywiste odczyty. TFT i IDC tylko ze świeżych składników. Przedłużanie wartości tylko w analizach i wykresach. TPS w CSV surowy (PID 0111), w analizach pełna skala 0–100 %.
- **Kalibracja MAP i TPS:** tylko przy zgaszonym silniku. Bez niej program działa na wartościach z Ustawień i nie przypomina o niej.
- **Odpowiedzi:** po polsku, ustalenia jako POMIAR, WNIOSEK albo HIPOTEZA z dowodem. Brak danych zgłaszany wprost.
- **Most Wi-Fi do Car Scannera:** ODŁOŻONY do odwołania.

**Skróty logów:** S28 = `session_20261228_100300.txt` (rano), W28 = `session_20261228_174533.txt` (wieczór, 20:28–20:47), T28 = `2026-12-28 10-06-20.csv`, T28w = `2026-12-28 20-30-16.csv`, KKL27 = `raport_pelny_KKL_20261227_134804.txt`, CSV27 = `2026-12-27 15-30-42.csv`.

### 2. Co wiadomo

| Temat | Ustalenie | Rodzaj | Dowód |
| --- | --- | --- | --- |
| OBD2 | ISO 9141-2, 10 400 baud, klucze 08 08, 16 PID-ów: 01 03 04 05 06 07 0B 0C 0D 0E 0F 11 13 14 15 1C | POMIAR | S28, W28, KKL27 |
| Czas odczytu | ELM ok. 190 ms na PID (wieczór: mediana 191 ms, 5177 zapytań), KKL ok. 118 ms | POMIAR | S28, T28w surowe, KKL27 |
| Odstęp bajtów ELM | diagnoza dała 9,3 ms/bajt rano i 4,7 wieczorem przy tym samym czasie zapytania, więc ta metoda jest niepewna. Testu PP 14 jeszcze nie było | POMIAR / WNIOSEK | S28, W28 |
| Honda przez KKL | działa (AF → 48 6B 10 EF B2) | POMIAR | KKL27 |
| Honda przez ELM | 10 wariantów, dwa razy: brak EF. ATPC nie zamyka sesji, ATBD działa. Dane Hondy tylko przez KKL | POMIAR (ten klon) | S28, W28 |
| ECU | najpewniej P2E (P2E-A010 wg HondaDiagnosticSuite). Rozstrzyga naklejka 37820-… | WNIOSEK | KKL27 |
| Kody | MIL zgaszona, 03/07 bez kodów, monitory 6/6 | POMIAR | S28, W28 |
| Mieszanka | LTFT +4,7…+6,3 %, STFT +2,5…+5,6 %, TFT +6…10 %. Stale lekko uboga, ECU to koryguje, bez trendu | POMIAR | CSV27, T28, T28w |
| Pętla paliwa | ECU zgłasza pętlę zamkniętą od startu trasy, wieczorem już przy ECT 22 °C | POMIAR | T28w surowe 20:30:16, T28 |
| Rozgrzewanie | 22 → 39 °C w 1. minucie, 80 °C po 7,1 min, bez skoków czujnika. Spadek 83 → 78 °C to zapewne termostat. Poranne 19 → 60 °C w 3 min jest z tym zgodne | POMIAR / WNIOSEK | T28w, S28 |
| Temperatury na zimno | ECT 8 °C i IAT 7 °C przy zgaszonym silniku, zgodne ze sobą | POMIAR | W28 |
| Bieg jałowy | ciepły: 800 rpm, MAP 28–29 kPa, zapłon 11,3–11,6°. Rano spadki do 508–630 rpm, wieczorem 746–1278 (tylko 40 s) | POMIAR; przyczyna HIPOTEZA (IACV, ELD, wentylator) | T28, T28w |
| Ładowanie | 13,5–14,3 V, prawie cały czas HI. Wieczorem 0,2 min LO | POMIAR | T28, T28w |
| Akumulator | zapłon ON, silnik zgaszony: 10,0–10,1 V (27.12), 12,0–12,1 V (28.12 wieczór). Warto zmierzyć multimetrem po postoju | POMIAR | ATRV, 0x17, W28 |
| MAP odniesienia i TPS | MAP 98 kPa (8 odczytów bez rozrzutu). Przepustnica: zamknięta 11,0 %, pełna 92,2 % | POMIAR | W28 20:28–20:29 |
| Spalanie | 7,1 L/100 km (28.12 wieczór, 11,3 km), 8,1 (28.12 rano), 7,0 (27.12, 104 km w 86 min). Bez porównania z tankowaniem | WNIOSEK | T28w, T28, CSV27 |
| Moc | 27.12: z rozpędzania zgodna z mocą z MAP do ok. 10 %. 28.12: 68–79 KM i 135–143 Nm z normalnej jazdy, więc to nie maksimum | WNIOSEK | CSV27, T28, T28w |
| Sondy | B1S1 0,00–0,88 V, średnio 0,40–0,45 V. B1S2 (pierwsza pełna seria): 0,00–0,88 V, średnio 0,67 V, co 23 s | POMIAR | T28, T28w |
| Częstość na trasie ELM (5.10) | RPM 1,0 s, prędkość 1,0, MAP 1,4, TPS 1,6, STFT 1,6, O2 1,4, ECT 9,8, LTFT 30 s | POMIAR | T28w |
| Pierwszy Dojazd | 17,2 min, wpis historii „dom”. Koniec ok. 20 s po zamilknięciu ECU, więc raczej ręczny Stop. W historii brak obu napięć (błąd 5.10, poprawiony w 5.11 i 5.12) | POMIAR / HIPOTEZA | W28 20:47, `historia_tras.csv` |
| Wtryskiwacze | przyjęte 190 cm³/min (D16Y7; 240 to D16Y8) | HIPOTEZA | `power_calc.py` |
| Przepustnica | obrót ok. 90° (wg użytkownika), pole otwarcia ≈ 1 − cos θ | HIPOTEZA | rozdz. 6 |

### 3. Protokół Hondy (KKL)

Zapytanie `20 05 adres ile suma`, odpowiedź `00 (ile+3) dane suma`, suma bajtów = 0 mod 256, najwyżej 16 bajtów w obrębie x0–xF.

| Adres | Znaczenie | Wzór | Pewność |
| --- | --- | --- | --- |
| 00–01, 02 | RPM, prędkość | /4, km/h | pewne |
| 10, 11 | ECT, IAT | wielomian | pewne |
| 12, 13 | MAP, ciśnienie atm. | ×0,716 − 5 kPa | pewne |
| 14 | TPS | raw × 100/255 % (jak PID 0111) | pewne |
| 15, A0 | sonda B1S1, B1S2 | /51,3 V | niepewne |
| 17 | napięcie | /10,45 V | prawdopodobne |
| 18, 19 | ALTF, ELD | /2,55 %; 77,06 − x/2,5371 A | zgodne na P2P |
| 20, 22 | STFT, LTFT | (x/128 − 1) × 100 % | pewne |
| 24–25 | czas wtrysku | /250 ms | prawdopodobne |
| 26 | zapłon | (x − 46)/4° | niepewne |
| 28 / 29 | IACV wyjście / zadane | /2,55 % | niepewne |
| 9A, 9C | pętla paliwa, obciążenie | jak PID 03, 04 | zgodne w skanie |
| 08, 0B, 0C | flagi: rozrusznik, A/C, hamulec, pompa, MIL, ładowanie | bity | częściowo niepewne |
| 40–6E | kody, zamrożona ramka | – | zera = brak kodów |

### 4. Car Scanner przez ELM

| Ustawienie | Wartość |
| --- | --- |
| Protokół | ISO 9141-2 |
| ELM327 send ATST command | Don't send |
| Optimize requests for faster data reading | wyłączone |
| Always read and calculate fuel consumption | wyłączone |

Ekrany po 4 wskaźniki (każdy PID ok. 0,19 s):

- **Jazda:** RPM, Speed, MAP, Throttle.
- **Mieszanka:** STFT, LTFT, O2 S1, RPM.
- **Zdrowie:** ECT, IAT, OBD Module Voltage, LTFT.
- **Sonda:** O2 S1 jako wykres.

Własne formuły (jeśli średnik w `if` nie działa, użyj przecinka):

- TFT, Command 0106, %: `{Short term fuel % trim - Bank 1}+{Long term fuel % trim - Bank 1}`
- IDC, Command 010C, % (dla L/h zamień 0.02795 na 0.01275): `0.02795*{Engine RPM}*{Intake manifold absolute pressure}/({Intake air temperature}+273.15)*(1+({Short term fuel % trim - Bank 1}+{Long term fuel % trim - Bank 1})/100)*(1-if({Throttle position}<12;1;0)*if({Engine RPM}>1300;1;0)*if({Intake manifold absolute pressure}<22;1;0))`
- Throttle 0–100, Command 0111, % (wg kalibracji 28.12): `({Throttle position}-11)/(92.2-11)*100`

### 5. Plan w aucie

| # | Adapter, stan | Co kliknąć | Co wyjaśni | Stan |
| --- | --- | --- | --- | --- |
| 1 | ELM, zapłon ON, silnik **zgaszony** | Trasa → Dojazd (albo `start.bat --dojazd`) przed uruchomieniem silnika | pełne rozgrzewanie od zimnego, B1S2 przez całą trasę | częściowo: MAP i TPS zrobione 28.12, Dojazd ruszył już z pracującym silnikiem |
| 2 | ELM, zapłon ON | Pojedyncze testy → ELM327 → „Test PP 14”, odpowiedź „Tak” (przywróć) | czy klon obsługuje PP 14 i ile zyskuje | do zrobienia |
| 3 | KKL, zapłon ON, silnik zgaszony | Wszystkie testy | ECU, odstępy ramki AF, kalibracja | logi KKL do zebrania |
| 4 | KKL, ciepły | Wszystkie testy; „Honda vs OBD2” przy różnych obrotach | wzór zapłonu 0x26, sonda, napięcie 0x17 vs ATRV | logi KKL do zebrania |
| 5 | KKL, ciepły, postój | „ELD / alternator”, „Sondy O2” | tryb LO, ELD, spadki biegu jałowego | nie wykonano |
| 6 | KKL albo ELM, droga | „Hamownia” 2–3 razy, „Przyspieszenie” | moc, moment, 0–100 | nie wykonano |
| 7 | ELM, ciepły | preset „Korekty paliwa” i historia dojazdów przed i po wymianie filtra | wpływ filtra (odniesienie: TFT +8…10 %) | czeka na wymianę |
| 8 | ELM albo KKL, codziennie | Dojazd do pracy i do domu | trend: spalanie, korekty, napięcie, rozgrzewanie | rozpoczęte: 1 przejazd |
| 9 | KKL, jazda albo jałowy | „Trasa protokołem Hondy – stabilność”, 10–30 min | czy sesja Hondy wytrzymuje trasę; odczyty/s (HIPOTEZA 15–20/s) | od 5.11 |
| 10 | KKL, zapłon ON albo jałowy | „Test P3: szybszy OBD2 na KKL” | koniec ramki po długości, P3 55 / 40 / 25 ms: czas i błędy | od 5.11 |

**Laptop:** w Windows ustaw, żeby zamknięcie klapy nic nie robiło (program blokuje tylko usypianie). Testy drogowe tylko bezpiecznie i zgodnie z przepisami, aplikację obsługuje pasażer.

**Po testach** popraw w Ustawieniach, jeśli wyjdzie inaczej: ECU (auto = P2E), zapłon 46 / 4, IACV 28, ładowanie HI 13,75 / LO 13,45 V, masa, wtryskiwacze, TPS min / max, MAP odniesienia.

### 6. Model obliczeń

- **TPS w pełnej skali** = (TPS − min)/(max − min) × 100 (po kalibracji 11,0 / 92,2 %; domyślnie 11 / 93). Progi: pełny gaz ≥ 60 %, odcięcie ≤ 2,5 %, wzbogacenie ≥ 70 %.
- **Pole otwarcia przepustnicy** (HIPOTEZA): θ = TPS pełnej skali × 0,9°, pole ≈ 1 − cos θ. Do mocy i spalania używany jest MAP.
- **Ciśnienie odniesienia:** mediana MAP przy RPM < 300 z logu, a bez niej `map_ref` z Ustawień (po 28.12: 98 kPa). Od 5.12 przy starcie z pracującym silnikiem bierze też MAP i napięcie z testu sprzed najwyżej 30 min. Wydech = odniesienie + 3,7 kPa (założenie).
- **Spalanie:** powietrze z MAP, VE i IAT / 14,7 × (1 + TFT). Odcięcie przy kodzie pętli 4, a gdy status 0103 jest starszy niż 3 s, przy MAP < 22 kPa.
- **Próg 22 kPa** (POMIAR, przeliczenie CSV27, T28, T28w; świeży 0103, gaz zamknięty, > 1300 rpm): wykrywa 191 z 226 próbek z kodem 4 i błędnie zeruje 23 ze 139 z kodem 2.
- **Moment:** Nm = KM × 7023,5 / RPM. Dokładność zależy od masy, strat napędu 13 %, Cd·A, oporów toczenia i mas wirujących.
- **Ładowanie:** HI/LO tylko przy pracującym silniku (świeży RPM ≥ 400). Gdy ECU milczy, a ELM czyta napięcie, stan = OFF.

### 7. Wersje i audyt

**5.12:**

- Odniesienie MAP i napięcie z testu przed jazdą (CSV: `Trasa: MAP odniesienia`).
- Raport podaje ECT w chwili pierwszego wejścia w pętlę zamkniętą oraz medianę RPM i MAP na jałowym (jak historia).
- Koniec trasy: komunikat podaje powód (Dojazd auto / Stop / koniec pętli) i dystans liczony jak w raporcie i historii.
- Historia zapisuje kolumnę `uwagi`; starszy plik dostaje ją przy pierwszym zapisie.

**Audyt 5.10** (statyka, testy jednostkowe, symulatory, atrapa okna, wydajność, ocena funkcji) uznał wszystkie funkcje za sensowne. Znaleziska i ich los w 5.11:

| Nr | Znalezisko | Rodzaj | 5.11 |
| --- | --- | --- | --- |
| 1 | Historia: „napięcie przy pracy” zawsze puste | POMIAR | poprawione (test: 14,1 V) |
| 2 | Uszkodzony plik ustawień: po cichu domyślne i utrata kalibracji, MAC, presetów | WNIOSEK | zapis atomowy, kopia `.bad_…` i komunikat |
| 3 | Zamknięcie w trakcie Trasy: czekanie 8 s, odczyt końcowy do 20 s | WNIOSEK | odczyt ok. 4 s, czekanie do 25 s (test: 2,5 s, CSV pełny) |
| 4 | Live: TFT i IDC ze STFT starszego nawet o 5 s | WNIOSEK | reguła świeżości, STFT w szybkich PID-ach |
| 5 | Wykresy z kilku wątków na wspólnym pyplot | WNIOSEK | blokada (test: 3 wątki, 15/15) |
| 6 | Dojazd bez rozruchu nie kończy się | WNIOSEK | koniec po 20 min, bez wpisu do historii |
| 7 | 25 cichych `except: pass` w oknie | POMIAR | wpis „pominięty błąd” w logu sesji |
| 8 | Przerwa na kalibrację wygląda jak zerwanie danych | WNIOSEK | seria `Trasa: kalibracja startowa` |
| 9 | Symulator bez zgaszonego silnika | – | „Symulator: silnik zgaszony \[s\]” |
| 10 | Wykresy PNG wolne | POMIAR | rzadsze punkty i rastrowanie; na logu 60 min bez zysku (9,5 s) |
| 11 | KKL: Trasa w protokole Hondy | HIPOTEZA | test do auta (krok 9); symulator 22,6 bloku/s |
| 12 | KKL OBD2: koniec ramki po długości, krótsze P3 | HIPOTEZA | test (krok 10) i opcja, domyślnie wyłączona; symulator 102 → 66 ms |
| 13 | Przyspieszenie przez ELM: mało odczytów prędkości | WNIOSEK | prawie tylko prędkość (symulator: 86 → 110 w 45 s) |
| 14 | Spakuj logi blokuje okno; kafelki odświeżane zawsze | WNIOSEK | pakowanie w tle; kafelki przy zmianie |
| 15 | Zduplikowana logika (dystans, widok Hondy, kody, lista PID-ów) | WNIOSEK | wspólne funkcje |
| 16 | Nieużywane zmienne i import | POMIAR | usunięte |
| 17 | Jedna blokada na log, Live i historię | WNIOSEK | trzy osobne |
| 18 | README z nagłówkiem 5.9 | POMIAR | poprawione |

**Z audytu o szybkości** (WNIOSEK): harmonogram Trasy żąda ok. 13 odczytów/s, ELM daje ok. 5, więc priorytety tylko przesuwają proporcje. KKL 118 ms to ok. 16 ms nadawania, 25–50 ms czekania na ECU, 10–20 ms odpowiedzi i 60 ms ciszy (norma wymaga ≥ 55 ms).

**Wcześniej:** 5.9.1 – STFT częściej, B1S2 co 20–30 s, TFT/IDC tylko ze świeżych odczytów; 5.9.2 – odcięcie paliwa przy nieaktualnym 0103; 5.10 – Dojazd, priorytety, historia z porównaniem, test PP 14, raport w osobnym wątku.

### 8. Do decyzji i otwarte

- **Mnożnik (1 + TFT) w spalaniu** (aplikacja i wzór w Car Scannerze). WNIOSEK: w zamkniętej pętli może liczyć korektę drugi raz. Bez decyzji zostaje.
- **Priorytety dla Dojazdu:** w logu z 28.12 wieczór RPM 1,0, prędkość 1,0, MAP 1,4 s; cel ok. 0,9 s.
- **Trasa na KKL w protokole Hondy i P3 < 55 ms:** po testach z kroków 9 i 10.
- **PP 14:** zostawić czy nie, po teście w aucie (krok 2).
- **Wykresy PNG:** w aucie 5 wykresów z trasy 17 min powstało w ok. 2 s (W28 20:47), więc osobne procesy nie są na razie potrzebne (WNIOSEK).
- **Głowica VTEC (na przyszłość):** P2E opisywany jako ECU bez VTEC. P2P steruje VTEC, ale wymaga czujnika stukowego i IACV z 2 przewodami (D16Y7 ma 3-przewodowy). P28 działa bez OBD2.
- **Naklejka ECU 37820-…:** 29.12.

### 9. Instrukcje dla kolejnego modelu AI

Baza to `honda_tester_v5_12_20261228.md`. Zadania na kolejne wersje opisuje rozdz. 0 na początku dokumentu. Instrukcje Projektu mogą jeszcze podawać wersję 5.9.1.

#### 9.1 Co wynika z testu ELM 28.12

Źródło: `raport_pelny_ELM_20261228_203010.txt` (aplikacja 5.10, zapłon ON, silnik zgaszony, 95 s).

| Wynik | Rodzaj | Jak traktować |
| --- | --- | --- |
| ELM327 v1.5, ISO 9141-2 (ATDPN 3) | POMIAR | stałe dla tego adaptera |
| 0100 = BE 3E B8 10, czyli 16 PID-ów; 168–215 ms na PID | POMIAR | lista PID-ów stała dla ECU |
| ATBD działa, ATPC nie zamyka sesji | POMIAR | stałe dla tego adaptera |
| Honda przez ELM: 10 wariantów, brak EF (rano tak samo) | POMIAR | nie powtarzać z tym adapterem |
| Czy klon naprawdę stosuje ATSH | nierozstrzygnięte | rozstrzyga test „Warianty ramki AF” na KKL (odpowiedź na OBD z testerem F5) |
| Przepustnica 11,0 / 92,2 % | POMIAR | stałe, dopóki nikt nie ruszy TPS ani przepustnicy |
| MAP 98 kPa | POMIAR | zmienne (pogoda, wysokość), mierzyć przed jazdą |
| MIL zgaszona, 0 kodów, monitory 6/6, brak freeze frame | POMIAR | zmienne |
| LTFT +4,7 %, ATRV 12,0–12,1 V | POMIAR | zmienne |
| ECT 8 °C i IAT 7 °C | POMIAR | czujniki zgodne na zimno |
| Sondy 1,27 V przy zgaszonym silniku | WNIOSEK: brak sygnału (27.12 na KKL tak samo) | nie oceniać sondy |
| 4,7 ms na bajt (rano 9,3) | niepewne | nie zapisywać jako fakt |

#### 9.2 Kroki „Wszystkie testy”

Po zmianie test ELM przy zgaszonym silniku skróci się z ok. 95 s do kilku sekund (WNIOSEK z czasów kroków w W28).

| Krok | Decyzja | Powtórzyć, gdy |
| --- | --- | --- |
| Identyfikacja adaptera, Test kabla, inicjalizacja ISO | zostaje: kontrola połączenia | zawsze |
| Kody, MIL, monitory, freeze frame | zostaje | zawsze |
| Sonda O2 (silnik pracuje) | zostaje: stan sondy się zmienia | zawsze |
| Kalibracja | podzielić: MAP zawsze (ok. 2 s, bez pedału), TPS zrobiony | TPS: po wymianie lub regulacji |
| Obsługiwane PID-y + odczyt | zrobione, pomijać | inne ECU |
| Diagnoza ELM, Honda przez ELM | zrobione, pomijać | inny adapter ELM |
| Benchmark ELM (192 ms, multi-PID nie) | już pomijany | inny adapter ELM |
| Benchmark KKL (118 ms; cisza 40 ms daje 5/10 błędów) | już pomijany | inny kabel |
| Honda: wejście AF → EF (AF z F5; F1 nie działa) | zrobione, pomijać | inne ECU |
| Benchmark Hondy, Analiza wejścia, Czujniki własne | już pomijane | inne ECU |
| Rozpoznanie ECU: P2E / P2P | brak wyniku: zrobić raz | inne ECU |
| Warianty ramki AF | brak wyniku: zrobić raz | inne ECU |
| Skan pamięci 00–FF | zrobiony tylko przy zgaszonym (27.12); raz jeszcze przy pracującym | inne ECU |
| Honda vs OBD2 | tylko zgaszony, wzór zapłonu otwarty; powtórzyć przy różnych obrotach | inne ECU |

#### 9.3 „Baza auta” w Ustawieniach

- Wpis: fakt, wartość, data, wersja aplikacji, adapter, plik raportu. Zapis w pliku ustawień.
- Fakty ECU wiązać z ECU (0100 = BE 3E B8 10, klucze 08 08, po rozpoznaniu P2E/P2P). Fakty adaptera wiązać z adapterem (ELM: MAC i ATI; KKL: kabel).
- „Wszystkie testy” pomija krok z ważnym wpisem. „Także znane testy” wymusza. Udany test aktualizuje wpis, przerwany lub błędny nie.
- Możliwość usunięcia wpisu i całej bazy.
- Blok „Baza danych auta” (CAR\_DB) już jest w Ustawieniach jako tekst na sztywno: rozbudować go, nie dodawać drugiego. Dziś zapisują się `tps_min`, `tps_max`, `map_ref`, `ecu_detected`, `honda_fast`. „Znane” są wpisane na sztywno w `TEST_STEPS` (`honda_kline_gui.py`, piąte pole; logika w `_step_plan`, pole `redo_known`).
- Wartości startowe ECU: ISO 9141-2, 10 400 baud, klucze 08 08, 16 PID-ów, wejście Hondy AF z F5, blok najwyżej 16 B.
- Wartości startowe ELM `AA:BB:CC:DD:EE:FF`: v1.5, ATPC nie zamyka sesji, Honda przez ELM nie, 192 ms na zapytanie, multi-PID nie.
- Wartości startowe KKL: 118 ms na PID (P4 2 ms, cisza 60 ms), Honda 26 ms na blok bez przerwy, w Live przerwa 20 ms.
- Kalibracja: TPS 11,0 / 92,2 % (28.12).
- Nie zapisywać na stałe: MAP, kody, monitory, LTFT, napięć, ms na bajt.

#### 9.4 Kolejne kroki

1. Zapytać o numer z naklejki 37820-… i wpisać go w rozdz. 2.
2. Uruchomić 5.12 na symulatorach ELM i KKL (dotąd sprawdzona tylko składnia).
3. Wersje 5.13–5.15 według rozdz. 0; „Baza auta” i podział kalibracji w etapie 2.
4. W aucie, KKL, silnik zgaszony: „Rozpoznaj ECU” i „Warianty ramki AF”.
5. KKL, silnik pracuje: skan pamięci, „Honda vs OBD2” na jałowym i ok. 2500 rpm, sonda O2.
6. ELM: Dojazd włączony przed zimnym rozruchem, „Test PP 14”.
7. Dalej kroki 5, 9 i 10 z rozdz. 5. Po nowych logach zaktualizować rozdz. 2 i 5.

**Zasady stałe** (instrukcja Projektu):

Projekt: aplikacja Python 3.12 „honda\_tester” (obecnie v5.12) do diagnostyki Hondy Civic EJ6 1996 przez ELM327 i KKL oraz pomoc w konfiguracji Car Scanner 2.2.52 Pro. Docelowo własna aplikacja na komputer i telefon, na razie rozwijamy tę.

DOKUMENTACJA

- Jedyny plik dokumentacji: Claude Doc „Weryfikacja statusu Civic EJ6” (link prywatny, kopia: ten plik)
- Przeczytaj go przed pracą nad nową wersją. Plan testów w aucie: rozdz. 5, otwarte decyzje: rozdz. 8.
- Po nowej wersji lub nowych logach aktualizuj ten dokument. Nie twórz osobnych raportów, audytów ani patchy.

AUTO I SPRZĘT

- Honda Civic EJ6 1996, sedan DX, import z Kanady, silnik D16Y7 bez VTEC, manual, bez ABS, z ELD, bez świateł dziennych. Masa domyślna 1150 kg (1052 kg + 90 kg kierowca), opony 185/60 R14.
- ECU najpewniej P2E (hipoteza: P2E-A010 wg HondaDiagnosticSuite). Rozstrzyga naklejka 37820-… – jeśli jej numer jest w materiałach, użyj go.
- Adaptery: klon ELM327 „v1.5” przez Bluetooth oraz kabel KKL VAG-COM 409.1 (CH340T). Oba równorzędne; KKL będzie częściej testowany i docelowo używany też na trasach. W aucie tylko gniazdo OBD, bez rozgałęźnika.
- OBD2: ISO 9141-2, 10 400 baud, 16 PID-ów (01 03 04 05 06 07 0B 0C 0D 0E 0F 11 13 14 15 1C). ELM ok. 190 ms na PID, KKL ok. 118 ms.
- Protokół Hondy (ramka AF, zapytania 20 05 adres ile suma) działa tylko przez KKL. Przez ELM sprawdzono 10 wariantów, żaden nie dał dowodu wejścia.
- Telefon Poco X3 Pro, Car Scanner 2.2.52 Pro po angielsku. Komputer z Windows.
- Most Wi-Fi do Car Scannera jest ODŁOŻONY – nie rozwijać, dopóki użytkownik nie wróci do tematu.

ZASADY KODU

- Bazą jest zawsze najnowszy bundle od użytkownika.
- Wynik zawsze jako kompletna paczka .md w formacie bundla (nagłówek „## ścieżka”, linia „> bundle-meta”, jeden blok kodu na plik). Użytkownik odtwarza z niej projekt własnym konwerterem i nie edytuje kodu ręcznie.
- Zachowuj strukturę plików i wcześniejsze decyzje. Zmieniaj tylko to, o co prosi użytkownik, i podawaj listę zmian (plik, co, dlaczego).
- Bez katalogu tests/ w paczce; testy do auta są pozycjami w karcie Testy.
- Nie zmieniaj cs\_csv.read\_log (zgodność z CSV Car Scannera: SECONDS;PID;VALUE;UNITS).
- CSV zawiera tylko rzeczywiste odczyty z ECU. Żadnych kopii ostatniej wartości. Wartości wyliczane (TFT, IDC) zapisuj tylko ze świeżych składników. Przedłużanie wartości (sample-and-hold) robią wyłącznie analizy i wykresy.
- TPS w CSV jest surowy (PID 0111, ok. 11–93 %). Analizy, testy osiągów i okna pokazują pełną skalę 0–100 % z kalibracji.
- Kalibracja MAP i TPS tylko przy zgaszonym silniku. Bez kalibracji aplikacja działa normalnie i nie przypomina o niej.
- Jeśli ECU nie odpowiada, a ELM czyta napięcie, stan ładowania = brak ładowania (bez oceny HI/LO).
- Liczby całkowite tam, gdzie ułamki nie mają sensu (ms, baud, masa, wtryskiwacze). Baudy i opony wybierane z listy.
- Interfejs: czytelne etykiety, jasne komunikaty stanu. Trasa nie może wymagać obsługi podczas jazdy.
- Przed oddaniem: kompilacja wszystkich plików, odtworzenie bundla z .md, test na symulatorach ELM i KKL. Napisz uczciwie, czego nie sprawdzono (GUI, Windows, auto).

ZASADY ODPOWIEDZI

- Rozmowa po polsku, krótko i technicznie. Raporty i opisy dla innych w języku, o który prosi użytkownik.
- Każde ustalenie oznacz jako POMIAR, WNIOSEK albo HIPOTEZA i podaj dowód (plik logu i numer linii, źródło).
- Oddzielaj pomiary od szacunków. Nie podawaj nadmiernej precyzji.
- Jeśli brakuje pliku, logu lub aktualnej wersji kodu, powiedz to wprost i poproś o materiał. Nie odtwarzaj projektu z pamięci.
- Nie przypominaj, że nie masz dostępu do auta ani adapterów.
- Złożone tematy rozwiązuj krok po kroku, z konkretnymi przykładami z logów użytkownika.
- Testy drogowe tylko bezpiecznie i zgodnie z przepisami. Aplikację obsługuje pasażer.

MATERIAŁY DO DOŁĄCZANIA

- Najnowszy bundle honda\_tester\_v\*.md (w Projekcie tylko najnowsza wersja), logi: CSV trasy, session\_\*.txt, raport\_pelny\_ELM/KKL\_\*.txt, *\_surowe.csv,* \_honda.csv.
- Źródła protokołu Hondy: github.com/kerpz/ArduinoHondaOBD, github.com/mr-sneezy/ArduinoHondaOBD1\_to\_OBD2\_BT, github.com/huhwhatbruh/HondaDiagnosticSuite.

### Źródła

- Protokół i adresy: [ArduinoHondaOBD](https://github.com/kerpz/ArduinoHondaOBD) (kerpz), [ArduinoHondaOBD1\_to\_OBD2\_BT](https://github.com/mr-sneezy/ArduinoHondaOBD1_to_OBD2_BT) (mr-sneezy), [HondaDiagnosticSuite](https://github.com/huhwhatbruh/HondaDiagnosticSuite), [Hondaisuki (P2E)](https://github.com/FernandoHansen666/Hondaisuki-Honda-OBD1-Dash), [hon-diy-data (P2P)](https://github.com/olosnoks/hon-diy-data).
- ELM327: [dokumentacja i lista parametrów programowalnych](https://www.scantool.net/scantool/downloads/103/elm327dsh.pdf) (PP 14 = odstęp P4, od v2.0).
- Car Scanner: [czujniki własne](https://carscanner.info/?p=235), [szybkość odczytu](https://www.carscanner.info/?p=169).
- [Edmunds: 1996 Civic DX sedan](https://www.edmunds.com/honda/civic/1996/sedan/st-4251/features-specs/) (curb weight 2319 lb).
- [Geometria przepustnicy motylkowej](https://www.firgelliauto.com/blogs/mechanisms/throttle-valve): pole otwarcia 1 − cos θ.
