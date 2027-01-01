## Civic EJ6 status check

2026-12-28 · application: honda\_tester 5.12 (`honda_tester_v5_12_20261228.md`). This document replaces the 5.10 audit, the `patch_v5_11_1` script and the 5.11 report.

Dates in the text are day.month. Labels of the application are in Polish, with the English meaning in brackets where it helps.

### 0. Instructions for Sonnet 5.6 max: versions 5.13–5.15

Refine data quality, messages, Live, priorities, power and torque, Settings and the simulator, without breaking what works. The base is `honda_tester_v5_12_20261228.md`. Also read ch. 1–3, 9 and the standing rules. Work in stages, and after each one hand over a full .md package with a list of changes.

| Stage | Version | Packages |
| --- | --- | --- |
| 1 | 5.13 | P1 data and messages, P2 groups and priorities, P3 Live |
| 2 | 5.14 | P4 power and torque, P5 Settings, P6 simulator |
| 3 | 5.15 | P7 new features, only those chosen by the user |

#### 0.1 Evidence from the phone log (30.12)

File `2026-12-30_09-56-29.csv`: Car Scanner, CSV #1, 20.1 min, 10.1 km. Ask for it if it is not in the Project.

- MEASUREMENT: 43 series, about 12 of them readings from the ECU; the rest are calculations and custom sensors. `cs_csv.read_log` reads the file without an error.
- MEASUREMENT: an answer every 0.23 s or so, which means each main PID every 2.8 s or so.
- MEASUREMENT: ECT, voltage, load and STFT are only from the first 65 s, TPS from 68 s on. Car Scanner [records only the sensors visible on the screen](https://www.carscanner.info/?p=188).
- MEASUREMENT (application bug): the report gives "Coolant start / max / end 50 / 63 / 63 °C" and a mean STFT of +7.3%, although the data ends at second 65.
- MEASUREMENT: fuel consumption 6.2 L/100 km according to Car Scanner, 7.8 according to the application. A refuelling will settle it.
- MEASUREMENT: "Hamownia z logu" (Dyno from a log) finds no runs, because the samples are too sparse.
- MEASUREMENT: gears 3, 4 and 5 are 22.5 / 29.0 / 37.8 km/h per 1000 rpm (22.3 / 29.0 / 37.6 in the code).
- MEASUREMENT: idle 754 rpm (median), MAP 27 kPa, ignition 12°. On the road TPS up to 91.8%, MAP up to 99 kPa.

#### 0.2 P1. Data, messages, handling

1. For every series count the number of samples, the interval and the time of the first and last one. Give an "end" value only when the last sample is at most 30 s before the end of the log. Otherwise: "last reading 63 °C at 1.1 min".
2. Mark the mean of a series shorter than half of the log with its range, for example "from the first 1.1 min".
3. After opening a log show a coverage table and warnings.
4. Recognise the horizontal layout (CSV #2 and #3) with a separate function and write: "Export as CSV #1". CSV #3 fills gaps with old values, so it is not usable. `read_log` unchanged.
5. Every message says what happened and what to do, without function names and hex codes. Details go to the session log. Go through about 55 `messagebox` calls and the status bar texts. "Trwa inne zadanie" (Another task is running) must name the task, and a missing run in the dyno must give the reason.
6. Tabs in the order: Trasa, Live, Logi, Testy, Czujniki, Ustawienia, Terminal (Trip, Live, Logs, Tests, Sensors, Settings, Terminal). Move the finished tests of Honda over ELM in Terminal to "Archiwum" (Archive).

#### 0.3 P2. Signal groups and priorities

Choosing a signal adds its companions.

| Chosen | Add |
| --- | --- |
| MAP | IAT, RPM, TPS |
| STFT | O2 B1S1, fuel loop, LTFT, ECT |
| O2 B1S2 | O2 B1S1, STFT |
| Ignition | RPM, MAP, IAT, ECT |
| Speed | RPM |
| ECT | IAT, RPM |
| Fuel consumption | RPM, MAP, IAT, STFT, LTFT, loop, speed |
| Power and torque | RPM, speed, MAP, TPS, IAT |

- Read the main signals in every cycle, the companions one per cycle.
- Show the expected intervals before the start. Main = (number of main + 1) × t. Companion = number of companions × main interval. t = 0.19 s (ELM), 0.118 s (KKL OBD). For the Honda protocol count from blocks (26 ms + 20 ms gap).
- In Trasa replace the plain ×0.5 multiplier with a choice of profile. Keep `pick()` (relative lateness); the profile sets the target intervals. Guaranteed minimum: ECT and voltage every 20 s, LTFT every 30 s, codes every 300 s.
- The user can save their own profile.

| Profile | Main | Companions | What for | Main interval, ELM |
| --- | --- | --- | --- | --- |
| Jazda (Driving) | RPM, speed, MAP, TPS | ECT, IAT, STFT, O2, LTFT | everyday trip | 0.95 s |
| Dolot (Intake) | MAP, RPM, TPS | IAT, ECT, speed, ignition | vacuum, leaks, MAP(RPM) chart | 0.76 s |
| Mieszanka (Mixture) | STFT, O2 B1S1, RPM | LTFT, loop, MAP, ECT | fuel filter, trims | 0.76 s |
| Sondy i katalizator (O2 sensors and catalyst) | O2 B1S1, O2 B1S2, RPM | STFT, loop, ECT | comparing the sensors | 0.76 s |
| Bieg jałowy (Idle) | RPM, MAP, ignition | ECT, TPS, load, voltage | surging idle | 0.76 s |
| Zapłon i obciążenie (Ignition and load) | ignition, RPM, MAP | TPS, load, IAT, ECT | ignition angle | 0.76 s |
| Rozgrzewanie (Warm-up) | ECT, RPM | IAT, STFT, loop, speed | thermostat, sensors | 0.57 s |
| Elektryka (Electrics) | voltage (ATRV), RPM | ECT, TPS | charging | about 0.4 s |
| Spalanie (Fuel consumption) | RPM, MAP, speed | IAT, STFT, LTFT, loop | L/100 km | 0.76 s |
| Moc (Power) | RPM, speed, MAP | TPS | dyno | like `PerfReader` |

On KKL with the Honda protocol the profiles "Bieg jałowy" and "Elektryka" add IACV, ELD, ALTF and flags.

#### 0.4 P3. The Live tab

1. A "Profil" list at the top instead of the hex fields "szybkie / wolne PID" (fast / slow PIDs), which move to "Zaawansowane" (Advanced).
2. The profile sets the signals, tiles (only those read and calculated from them), chart series, layout and time window.
3. A tile shows the real interval. A value older than 3 target intervals turns grey.
4. Alarms (colour and sound, thresholds in Settings): ECT > 100 °C, voltage < 13.2 V while running, |TFT| > 20%, a new code or MIL.
5. Button "Ustaw to w Car Scannerze" (Set this in Car Scanner): 4 gauges per screen and a warning that every extra sensor makes the cycle about 0.23 s longer.

#### 0.5 P4. Power and torque

Today `road_dyno` takes the acceleration from RPM, adds rolling (Crr 0.012), air (Cd·A 0.62) and 13% losses. It does not allow for slope, wind or weather and gives a single number.

1. Guide the user through the measurement within the law: 2nd gear 2000–6000 rpm (about 28–85 km/h) or 3rd gear up to 4000 rpm (about 90 km/h), full throttle, ECT ≥ 75 °C. A rejected run has a reason.
2. A pair of runs in both directions on the same stretch, and the mean. A 1% slope at 85 km/h is about 3.6 PS.
3. [SAE J1349 correction](https://ajdesigner.com/dyno-correction-factor/): cf = 1.18 × (990 / Pd) × √((T + 273) / 298) − 0.18. Pd in mbar (without humidity: reference MAP × 10), T is the ambient temperature typed in by hand, because IAT tends to be too high. Show "measured" and "corrected".
4. Coast-down test: a flat empty road, neutral with the engine running, 90 → 50 km/h in both directions, only where the law allows it. Fit Crr and Cd·A from m·a = −(m·g·Crr + ½·ρ·CdA·v²). Add a `car_crr` field (missing in `DEFAULT_CFG`).
5. The result with a range and an A / B / C grade. Range from variants: mass ±40 kg, losses 11–15%, Crr ±0.002, slope ±0.5% without a pair of runs.
6. Wheel power and engine power separately. Do not mix with Car Scanner's "power from fuel".
7. Calibrate the gear ratios from a log and save them in the database. After a successful pair suggest `ve_scale`; change it only after approval.
8. A chart with an uncertainty band and a comparison of two sessions. Torque: Nm = PS × 7023.5 / RPM, unchanged.

#### 0.6 P5. Settings and the car database

1. The block "Baza danych auta" (Car database, `CAR_DB`) already exists as hard-coded text. Turn it into data in the settings file, updated by the tests (ch. 9.3).
2. Correct outdated entries: throttle (93 → 92.2%), charging (LO occurred on 28.12 for 0.2 min), mixture, gear ratios, reference MAP 98 kPa.
3. Defaults from tests: `tps_max` 93 → 92.2, `tps_min` 11, `map_ref` = the last measurement (101.3 without one). P4 2 ms, silence 60 ms, Honda gap 20 ms and ATAT0;ATST16 are already there. Do not overwrite the user's values.
4. Groups: car, adapters, Trasa and Live, power and fuel consumption, alarms, car database, advanced. One line at each field: what it does and where the value comes from (MEASUREMENT, CONCLUSION, HYPOTHESIS).

#### 0.7 P6. Simulator

Today: RPM swings 800–3800 with a closed throttle, MAP reaches 93 kPa, speed = RPM/50, ECT is always 94 °C, ignition always 11°, B1S2 always 0.86 V, the loop is always closed, MIL and P0133 by default.

| State | RPM | raw TPS % | MAP kPa | Ignition ° | Basis |
| --- | --- | --- | --- | --- | --- |
| Warm idle | 750–850 | 11 | 27–29 | 11–13 | log 30.12, T28w |
| Steady 50–90 km/h | 1600–2500 | 14–30 | 35–50 | 20–26 | T28w, TPS is a HYPOTHESIS |
| Acceleration | 2000–3500 | 30–70 | 50–90 | 18–28 | HYPOTHESIS |
| Full throttle | 2000–6000 | 92 | 93–99 | 15–30 | MAP from the log 30.12, the rest a HYPOTHESIS |
| Engine braking | 3000 → 1300 | 11 | 14–30 | 10–25 | MAP min from the log, the rest a HYPOTHESIS |

- ECT from cold: about 39 °C after 1 min, 80 °C after 7 min, max. 83, then 78 (thermostat).
- IAT 7–21 °C, LTFT +4.7%, STFT −9…+19%, B1S1 switches 0.0–0.9 V, B1S2 slower, 0.7–0.8 V on average.
- Voltage 14.0–14.3 V while running, 12.0 V with the engine off, pressure 98 kPa, pedal to the floor 92.2%.
- Fuel loop: closed (2) and cut-off (4); open when cold as an option. MIL and codes only after ticking "symuluj błąd" (simulate a fault).
- Driving with gears (RPM from speed and ratios) and a mode "Odtwórz log CSV" (Play a CSV log) for ELM and KKL.

#### 0.8 P7. New features (after the user's choice)

| Feature | Inspiration | What for in this car | Priority |
| --- | --- | --- | --- |
| Refuelling diary → fuel consumption correction | own idea | settles 6.2 vs 7.8 L | high |
| Playing a log in Live | [OBD Fusion](https://apps.apple.com/app/id650684932) | analysis after a drive | high |
| Two logs on one chart | own idea | before and after the filter | high |
| Trip counters and fuel cost | OBD Fusion, Car Scanner | cost of the commute | medium |
| PDF report | OBD Fusion (reports) | for the mechanic | medium |
| Service reminders | own idea | filter, oil | low |
| GPS for the slope | Car Scanner, "Record location data" | a better dyno | first check what it saves |
| Modes 05, 06, 09 | OBD Fusion | this ECU answers NO DATA (KKL27) | do not do |

The Wi-Fi Bridge stays on hold.

#### 0.9 Acceptance of each stage

- Compilation of all files, restoring the package from the .md, ELM and KKL simulators, the window on a tkinter mock. Write what was not checked.
- `cs_csv.read_log` unchanged, CSV only from real readings, no `tests/` in the package.
- On the log from 30.12: coverage table, no false "end", a reason given for the missing dyno.
- Profile "Dolot" on the ELM simulator (0.19 s per PID): MAP at most every 0.8 s, IAT at most every 3.5 s.
- The J1349 correction for 980 mbar and 5 °C gives about 0.97.

### Status in short

- **Version 5.12:** 5.11 + fixes from `patch_v5_11_1` + changes after the ELM logs from 28.12 (ch. 7).
- **Checked:** 5.11 on simulators and a mock window (according to the 5.11 report: 26/26 tests, Trasa on ELM and KKL, Dojazd); in 5.12 only the syntax and the presence of the fixes from the patch; 5.10 worked in the car on Windows (ELM tests, Dojazd, report, charts).
- **Not checked:** 5.11 and 5.12 in the car, KKL in versions 5.10–5.12.
- **Newest data:** evening of 28.12, ELM, application 5.10: a test with the engine off and an 11.3 km trip. ECU label: 29.12.

### 1. Project and rules

- **Car:** Civic EJ6 1996 sedan DX, imported from Canada, D16Y7 without VTEC, manual, no ABS, with ELD, no daytime running lights. Mass 1150 kg (1052 kg + a 90 kg driver), tyres 185/60 R14.
- **Hardware:** ELM327 "v1.5" clone (BT), KKL 409.1 CH340T cable, Poco X3 Pro with Car Scanner 2.2.52 Pro (EN). Only an OBD socket in the car.
- **Application:** Python 3.12, Windows. The result is always a complete .md package. `cs_csv.read_log` and the file structure unchanged (in-car tests are items in the Testy tab). Goal: an own application for PC and phone.
- **Adapter:** ELM and KKL are equal. KKL will be tested more often and in the end used on trips too.
- **CSV:** only real readings. TFT and IDC only from fresh components. Values are held only in analyses and charts. TPS in the CSV is raw (PID 0111), in analyses full scale 0–100%.
- **MAP and TPS calibration:** only with the engine off. Without it the program works with the values from Settings and does not remind about it.
- **Answers:** in Polish, findings as MEASUREMENT, CONCLUSION or HYPOTHESIS with evidence. Missing data is reported directly.
- **Wi-Fi Bridge to Car Scanner:** ON HOLD until further notice.

**Log abbreviations:** S28 = `session_20261228_100300.txt` (morning), W28 = `session_20261228_174533.txt` (evening, 20:28–20:47), T28 = `2026-12-28 10-06-20.csv`, T28w = `2026-12-28 20-30-16.csv`, KKL27 = `raport_pelny_KKL_20261227_134804.txt`, CSV27 = `2026-12-27 15-30-42.csv`.

### 2. What is known

| Topic | Finding | Kind | Evidence |
| --- | --- | --- | --- |
| OBD2 | ISO 9141-2, 10 400 baud, keys 08 08, 16 PIDs: 01 03 04 05 06 07 0B 0C 0D 0E 0F 11 13 14 15 1C | MEASUREMENT | S28, W28, KKL27 |
| Read time | ELM about 190 ms per PID (evening: median 191 ms, 5177 requests), KKL about 118 ms | MEASUREMENT | S28, T28w raw, KKL27 |
| ELM byte gap | the diagnosis gave 9.3 ms/byte in the morning and 4.7 in the evening with the same request time, so this method is uncertain. No PP 14 test yet | MEASUREMENT / CONCLUSION | S28, W28 |
| Honda over KKL | works (AF → 48 6B 10 EF B2) | MEASUREMENT | KKL27 |
| Honda over ELM | 10 variants, twice: no EF. ATPC does not close the session, ATBD works. Honda data only over KKL | MEASUREMENT (this clone) | S28, W28 |
| ECU | most likely P2E (P2E-A010 according to HondaDiagnosticSuite). The 37820-… label decides | CONCLUSION | KKL27 |
| Codes | MIL off, 03/07 without codes, monitors 6/6 | MEASUREMENT | S28, W28 |
| Mixture | LTFT +4.7…+6.3%, STFT +2.5…+5.6%, TFT +6…10%. Constantly slightly lean, the ECU corrects it, no trend | MEASUREMENT | CSV27, T28, T28w |
| Fuel loop | the ECU reports a closed loop from the start of the trip, in the evening already at ECT 22 °C | MEASUREMENT | T28w raw 20:30:16, T28 |
| Warm-up | 22 → 39 °C in the 1st minute, 80 °C after 7.1 min, no sensor jumps. The drop 83 → 78 °C is probably the thermostat. The morning's 19 → 60 °C in 3 min agrees with this | MEASUREMENT / CONCLUSION | T28w, S28 |
| Cold temperatures | ECT 8 °C and IAT 7 °C with the engine off, they agree with each other | MEASUREMENT | W28 |
| Idle | warm: 800 rpm, MAP 28–29 kPa, ignition 11.3–11.6°. Drops to 508–630 rpm in the morning, 746–1278 in the evening (only 40 s) | MEASUREMENT; cause a HYPOTHESIS (IACV, ELD, fan) | T28, T28w |
| Charging | 13.5–14.3 V, HI almost all the time. 0.2 min LO in the evening | MEASUREMENT | T28, T28w |
| Battery | ignition ON, engine off: 10.0–10.1 V (27.12), 12.0–12.1 V (evening of 28.12). Worth measuring with a multimeter after standing | MEASUREMENT | ATRV, 0x17, W28 |
| Reference MAP and TPS | MAP 98 kPa (8 readings without spread). Throttle: closed 11.0%, full 92.2% | MEASUREMENT | W28 20:28–20:29 |
| Fuel consumption | 7.1 L/100 km (evening of 28.12, 11.3 km), 8.1 (morning of 28.12), 7.0 (27.12, 104 km in 86 min). Not compared with a refuelling | CONCLUSION | T28w, T28, CSV27 |
| Power | 27.12: from acceleration agrees with power from MAP to about 10%. 28.12: 68–79 PS and 135–143 Nm from normal driving, so this is not the maximum | CONCLUSION | CSV27, T28, T28w |
| O2 sensors | B1S1 0.00–0.88 V, mean 0.40–0.45 V. B1S2 (first full series): 0.00–0.88 V, mean 0.67 V, every 23 s | MEASUREMENT | T28, T28w |
| Read rate on an ELM trip (5.10) | RPM 1.0 s, speed 1.0, MAP 1.4, TPS 1.6, STFT 1.6, O2 1.4, ECT 9.8, LTFT 30 s | MEASUREMENT | T28w |
| First Dojazd (Commute) | 17.2 min, history entry "dom" (home). Ended about 20 s after the ECU went silent, so probably a manual Stop. Both voltages are missing in the history (5.10 bug, fixed in 5.11 and 5.12) | MEASUREMENT / HYPOTHESIS | W28 20:47, `historia_tras.csv` |
| Injectors | assumed 190 cm³/min (D16Y7; 240 is the D16Y8) | HYPOTHESIS | `power_calc.py` |
| Throttle plate | turns about 90° (according to the user), opening area ≈ 1 − cos θ | HYPOTHESIS | ch. 6 |

### 3. Honda protocol (KKL)

Request `20 05 address count checksum`, answer `00 (count+3) data checksum`, sum of bytes = 0 mod 256, at most 16 bytes within x0–xF.

| Address | Meaning | Formula | Certainty |
| --- | --- | --- | --- |
| 00–01, 02 | RPM, speed | /4, km/h | certain |
| 10, 11 | ECT, IAT | polynomial | certain |
| 12, 13 | MAP, atmospheric pressure | ×0.716 − 5 kPa | certain |
| 14 | TPS | raw × 100/255 % (like PID 0111) | certain |
| 15, A0 | O2 sensor B1S1, B1S2 | /51.3 V | uncertain |
| 17 | voltage | /10.45 V | probable |
| 18, 19 | ALTF, ELD | /2.55 %; 77.06 − x/2.5371 A | agrees on P2P |
| 20, 22 | STFT, LTFT | (x/128 − 1) × 100 % | certain |
| 24–25 | injection time | /250 ms | probable |
| 26 | ignition | (x − 46)/4° | uncertain |
| 28 / 29 | IACV output / target | /2.55 % | uncertain |
| 9A, 9C | fuel loop, load | like PID 03, 04 | agrees in the scan |
| 08, 0B, 0C | flags: starter, A/C, brake, pump, MIL, charging | bits | partly uncertain |
| 40–6E | codes, freeze frame | – | zeros = no codes |

### 4. Car Scanner over ELM

| Setting | Value |
| --- | --- |
| Protocol | ISO 9141-2 |
| ELM327 send ATST command | Don't send |
| Optimize requests for faster data reading | off |
| Always read and calculate fuel consumption | off |

Screens with 4 gauges each (every PID about 0.19 s):

- **Driving:** RPM, Speed, MAP, Throttle.
- **Mixture:** STFT, LTFT, O2 S1, RPM.
- **Health:** ECT, IAT, OBD Module Voltage, LTFT.
- **O2 sensor:** O2 S1 as a chart.

Custom formulas (if the semicolon in `if` does not work, use a comma):

- TFT, Command 0106, %: `{Short term fuel % trim - Bank 1}+{Long term fuel % trim - Bank 1}`
- IDC, Command 010C, % (for L/h change 0.02795 to 0.01275): `0.02795*{Engine RPM}*{Intake manifold absolute pressure}/({Intake air temperature}+273.15)*(1+({Short term fuel % trim - Bank 1}+{Long term fuel % trim - Bank 1})/100)*(1-if({Throttle position}<12;1;0)*if({Engine RPM}>1300;1;0)*if({Intake manifold absolute pressure}<22;1;0))`
- Throttle 0–100, Command 0111, % (from the calibration on 28.12): `({Throttle position}-11)/(92.2-11)*100`

### 5. Plan for the car

| # | Adapter, state | What to click | What it will show | Status |
| --- | --- | --- | --- | --- |
| 1 | ELM, ignition ON, engine **off** | Trasa → Dojazd (or `start.bat --dojazd`) before starting the engine | a full warm-up from cold, B1S2 for the whole trip | partly: MAP and TPS done on 28.12, Dojazd started with the engine already running |
| 2 | ELM, ignition ON | Pojedyncze testy (Single tests) → ELM327 → "Test PP 14", answer "Tak" (Yes, restore) | whether the clone supports PP 14 and how much it gains | to do |
| 3 | KKL, ignition ON, engine off | Wszystkie testy (All tests) | ECU, AF frame gaps, calibration | KKL logs to collect |
| 4 | KKL, warm | Wszystkie testy; "Honda vs OBD2" at different rpm | ignition formula 0x26, O2 sensor, voltage 0x17 vs ATRV | KKL logs to collect |
| 5 | KKL, warm, parked | "ELD / alternator", "Sondy O2" (O2 sensors) | LO mode, ELD, idle drops | not done |
| 6 | KKL or ELM, road | "Hamownia" (Dyno) 2–3 times, "Przyspieszenie" (Acceleration) | power, torque, 0–100 | not done |
| 7 | ELM, warm | preset "Korekty paliwa" (Fuel trims) and the commute history before and after the filter change | effect of the filter (reference: TFT +8…10%) | waits for the change |
| 8 | ELM or KKL, daily | Dojazd to work and home | trend: fuel consumption, trims, voltage, warm-up | started: 1 drive |
| 9 | KKL, driving or idle | "Trasa protokołem Hondy – stabilność" (Trip with the Honda protocol – stability), 10–30 min | whether the Honda session survives a trip; readings/s (HYPOTHESIS 15–20/s) | since 5.11 |
| 10 | KKL, ignition ON or idle | "Test P3: szybszy OBD2 na KKL" (faster OBD2 on KKL) | end of frame by length, P3 55 / 40 / 25 ms: time and errors | since 5.11 |

**Laptop:** set Windows so that closing the lid does nothing (the program only blocks sleep). Road tests only safely and within the law, a passenger operates the application.

**After the tests** correct in Settings, if the results differ: ECU (auto = P2E), ignition 46 / 4, IACV 28, charging HI 13.75 / LO 13.45 V, mass, injectors, TPS min / max, reference MAP.

### 6. Calculation model

- **Full scale TPS** = (TPS − min)/(max − min) × 100 (after calibration 11.0 / 92.2%; 11 / 93 by default). Thresholds: full throttle ≥ 60%, cut-off ≤ 2.5%, enrichment ≥ 70%.
- **Throttle opening area** (HYPOTHESIS): θ = full scale TPS × 0.9°, area ≈ 1 − cos θ. MAP is used for power and fuel consumption.
- **Reference pressure:** median of MAP at RPM < 300 from the log, and without it `map_ref` from Settings (after 28.12: 98 kPa). Since 5.12, when starting with the engine running, it also takes MAP and voltage from a test at most 30 min old. Exhaust = reference + 3.7 kPa (assumption).
- **Fuel consumption:** air from MAP, VE and IAT / 14.7 × (1 + TFT). Cut-off at loop code 4, and when the 0103 status is older than 3 s, at MAP < 22 kPa.
- **The 22 kPa threshold** (MEASUREMENT, recalculated from CSV27, T28, T28w; fresh 0103, throttle closed, > 1300 rpm): detects 191 of 226 samples with code 4 and wrongly zeroes 23 of 139 with code 2.
- **Torque:** Nm = PS × 7023.5 / RPM. Accuracy depends on mass, 13% drivetrain losses, Cd·A, rolling resistance and rotating masses.
- **Charging:** HI/LO only with the engine running (fresh RPM ≥ 400). When the ECU is silent and the ELM reads the voltage, the state = OFF.

### 7. Versions and audit

**5.12:**

- Reference MAP and voltage from a test before the drive (CSV: `Trasa: MAP odniesienia`).
- The report gives ECT at the moment the closed loop was first entered and the median of RPM and MAP at idle (like the history).
- End of a trip: the message gives the reason (Dojazd auto / Stop / end of the loop) and the distance counted as in the report and the history.
- The history saves the `uwagi` (remarks) column; an older file gets it at the first write.

**The 5.10 audit** (static checks, unit tests, simulators, mock window, performance, review of features) found all features sensible. Findings and what happened to them in 5.11:

| No. | Finding | Kind | 5.11 |
| --- | --- | --- | --- |
| 1 | History: the voltage while running is always empty | MEASUREMENT | fixed (test: 14.1 V) |
| 2 | Damaged settings file: silently back to defaults and loss of calibration, MAC, presets | CONCLUSION | atomic write, a `.bad_…` copy and a message |
| 3 | Closing during Trasa: waits 8 s, final reading up to 20 s | CONCLUSION | reading about 4 s, waits up to 25 s (test: 2.5 s, full CSV) |
| 4 | Live: TFT and IDC from STFT as old as 5 s | CONCLUSION | freshness rule, STFT in the fast PIDs |
| 5 | Charts from several threads on a shared pyplot | CONCLUSION | lock (test: 3 threads, 15/15) |
| 6 | Dojazd without cranking does not end | CONCLUSION | ends after 20 min, no history entry |
| 7 | 25 silent `except: pass` in the window | MEASUREMENT | entry "pominięty błąd" (skipped error) in the session log |
| 8 | The pause for calibration looks like a data dropout | CONCLUSION | series `Trasa: kalibracja startowa` |
| 9 | Simulator without an engine-off state | – | "Symulator: silnik zgaszony \[s\]" (Simulator: engine off) |
| 10 | Slow PNG charts | MEASUREMENT | fewer points and rasterising; no gain on a 60 min log (9.5 s) |
| 11 | KKL: Trasa with the Honda protocol | HYPOTHESIS | in-car test (step 9); simulator 22.6 blocks/s |
| 12 | KKL OBD2: end of frame by length, shorter P3 | HYPOTHESIS | test (step 10) and an option, off by default; simulator 102 → 66 ms |
| 13 | Acceleration over ELM: few speed readings | CONCLUSION | almost only speed (simulator: 86 → 110 in 45 s) |
| 14 | Packing logs blocks the window; tiles always refreshed | CONCLUSION | packing in the background; tiles on change |
| 15 | Duplicated logic (distance, Honda view, codes, PID list) | CONCLUSION | shared functions |
| 16 | Unused variables and an import | MEASUREMENT | removed |
| 17 | One lock for the log, Live and the history | CONCLUSION | three separate ones |
| 18 | README with a 5.9 heading | MEASUREMENT | corrected |

**From the audit, on speed** (CONCLUSION): the Trasa schedule asks for about 13 readings/s, the ELM gives about 5, so priorities only shift the proportions. KKL's 118 ms is about 16 ms of sending, 25–50 ms of waiting for the ECU, 10–20 ms of the answer and 60 ms of silence (the standard requires ≥ 55 ms).

**Earlier:** 5.9.1 – STFT more often, B1S2 every 20–30 s, TFT/IDC only from fresh readings; 5.9.2 – fuel cut-off with an outdated 0103; 5.10 – Dojazd, priorities, history with a comparison, PP 14 test, report in a separate thread.

### 8. To decide and open

- **The (1 + TFT) multiplier in fuel consumption** (application and the formula in Car Scanner). CONCLUSION: in a closed loop it may count the trim a second time. Without a decision it stays.
- **Priorities for Dojazd:** in the log from the evening of 28.12 RPM 1.0, speed 1.0, MAP 1.4 s; target about 0.9 s.
- **Trasa on KKL with the Honda protocol and P3 < 55 ms:** after the tests from steps 9 and 10.
- **PP 14:** keep it or not, after the in-car test (step 2).
- **PNG charts:** in the car 5 charts from a 17 min trip were made in about 2 s (W28 20:47), so separate processes are not needed for now (CONCLUSION).
- **VTEC head (for the future):** the P2E is described as an ECU without VTEC. The P2P controls VTEC, but needs a knock sensor and a 2-wire IACV (the D16Y7 has a 3-wire one). The P28 works without OBD2.
- **ECU label 37820-…:** 29.12.

### 9. Instructions for the next AI model

The base is `honda_tester_v5_12_20261228.md`. Tasks for the next versions are in ch. 0 at the beginning of the document. The Project instructions may still name version 5.9.1.

#### 9.1 What follows from the ELM test on 28.12

Source: `raport_pelny_ELM_20261228_203010.txt` (application 5.10, ignition ON, engine off, 95 s).

| Result | Kind | How to treat it |
| --- | --- | --- |
| ELM327 v1.5, ISO 9141-2 (ATDPN 3) | MEASUREMENT | fixed for this adapter |
| 0100 = BE 3E B8 10, which is 16 PIDs; 168–215 ms per PID | MEASUREMENT | the PID list is fixed for the ECU |
| ATBD works, ATPC does not close the session | MEASUREMENT | fixed for this adapter |
| Honda over ELM: 10 variants, no EF (the same in the morning) | MEASUREMENT | do not repeat with this adapter |
| Whether the clone really applies ATSH | undecided | the test "Warianty ramki AF" (AF frame variants) on KKL decides (an answer to OBD with tester F5) |
| Throttle 11.0 / 92.2% | MEASUREMENT | fixed until somebody touches the TPS or the throttle |
| MAP 98 kPa | MEASUREMENT | variable (weather, altitude), measure before a drive |
| MIL off, 0 codes, monitors 6/6, no freeze frame | MEASUREMENT | variable |
| LTFT +4.7%, ATRV 12.0–12.1 V | MEASUREMENT | variable |
| ECT 8 °C and IAT 7 °C | MEASUREMENT | the sensors agree when cold |
| O2 sensors 1.27 V with the engine off | CONCLUSION: no signal (the same on KKL on 27.12) | do not judge the sensor |
| 4.7 ms per byte (9.3 in the morning) | uncertain | do not save as a fact |

#### 9.2 Steps of "Wszystkie testy" (All tests)

After the change the ELM test with the engine off will shorten from about 95 s to a few seconds (CONCLUSION from the step times in W28).

| Step | Decision | Repeat when |
| --- | --- | --- |
| Adapter identification, cable test, ISO initialisation | stays: connection check | always |
| Codes, MIL, monitors, freeze frame | stays | always |
| O2 sensor (engine running) | stays: the state of the sensor changes | always |
| Calibration | split: MAP always (about 2 s, no pedal), TPS done | TPS: after a replacement or adjustment |
| Supported PIDs + readout | done, skip | other ECU |
| ELM diagnosis, Honda over ELM | done, skip | other ELM adapter |
| ELM benchmark (192 ms, no multi-PID) | already skipped | other ELM adapter |
| KKL benchmark (118 ms; a silence of 40 ms gives 5/10 errors) | already skipped | other cable |
| Honda: entry AF → EF (AF from F5; F1 does not work) | done, skip | other ECU |
| Honda benchmark, entry analysis, custom sensors | already skipped | other ECU |
| ECU recognition: P2E / P2P | no result: do it once | other ECU |
| AF frame variants | no result: do it once | other ECU |
| Memory scan 00–FF | done only with the engine off (27.12); once more with it running | other ECU |
| Honda vs OBD2 | engine off only, ignition formula open; repeat at different rpm | other ECU |

#### 9.3 "Baza auta" (Car database) in Settings

- Entry: fact, value, date, application version, adapter, report file. Saved in the settings file.
- Tie ECU facts to the ECU (0100 = BE 3E B8 10, keys 08 08, and P2E/P2P once recognised). Tie adapter facts to the adapter (ELM: MAC and ATI; KKL: cable).
- "Wszystkie testy" skips a step with a valid entry. "Także znane testy" (Known tests too) forces it. A successful test updates the entry, an aborted or failed one does not.
- It must be possible to delete one entry and the whole database.
- The block "Baza danych auta" (CAR\_DB) is already in Settings as hard-coded text: extend it, do not add a second one. Today `tps_min`, `tps_max`, `map_ref`, `ecu_detected`, `honda_fast` are saved. The "known" ones are hard-coded in `TEST_STEPS` (`honda_kline_gui.py`, fifth field; logic in `_step_plan`, field `redo_known`).
- Initial ECU values: ISO 9141-2, 10 400 baud, keys 08 08, 16 PIDs, Honda entry AF from F5, a block of at most 16 B.
- Initial values for ELM `AA:BB:CC:DD:EE:FF`: v1.5, ATPC does not close the session, Honda over ELM no, 192 ms per request, multi-PID no.
- Initial KKL values: 118 ms per PID (P4 2 ms, silence 60 ms), Honda 26 ms per block without a gap, a 20 ms gap in Live.
- Calibration: TPS 11.0 / 92.2% (28.12).
- Do not save permanently: MAP, codes, monitors, LTFT, voltages, ms per byte.

#### 9.4 Next steps

1. Ask for the number from the 37820-… label and enter it in ch. 2.
2. Run 5.12 on the ELM and KKL simulators (only the syntax was checked so far).
3. Versions 5.13–5.15 according to ch. 0; "Baza auta" and the calibration split in stage 2.
4. In the car, KKL, engine off: "Rozpoznaj ECU" (Recognise ECU) and "Warianty ramki AF".
5. KKL, engine running: memory scan, "Honda vs OBD2" at idle and at about 2500 rpm, O2 sensor.
6. ELM: Dojazd turned on before a cold start, "Test PP 14".
7. Then steps 5, 9 and 10 from ch. 5. After new logs update ch. 2 and 5.

**Standing rules** (Project instructions):

Project: the Python 3.12 application "honda\_tester" (currently v5.12) for diagnostics of a Honda Civic EJ6 1996 over ELM327 and KKL, and help with setting up Car Scanner 2.2.52 Pro. In the end an own application for computer and phone, for now we develop this one.

DOCUMENTATION

- The only documentation file: the Claude Doc "Weryfikacja statusu Civic EJ6" (private link, copy: this file, translated to English)
- Read it before working on a new version. In-car test plan: ch. 5, open decisions: ch. 8.
- After a new version or new logs update this document. Do not create separate reports, audits or patches.

CAR AND HARDWARE

- Honda Civic EJ6 1996, sedan DX, imported from Canada, D16Y7 engine without VTEC, manual, no ABS, with ELD, no daytime running lights. Default mass 1150 kg (1052 kg + a 90 kg driver), tyres 185/60 R14.
- ECU most likely P2E (hypothesis: P2E-A010 according to HondaDiagnosticSuite). The 37820-… label decides – if its number is in the materials, use it.
- Adapters: an ELM327 "v1.5" clone over Bluetooth and a KKL VAG-COM 409.1 cable (CH340T). Both equal; KKL will be tested more often and in the end used on trips too. Only an OBD socket in the car, no splitter.
- OBD2: ISO 9141-2, 10 400 baud, 16 PIDs (01 03 04 05 06 07 0B 0C 0D 0E 0F 11 13 14 15 1C). ELM about 190 ms per PID, KKL about 118 ms.
- The Honda protocol (AF frame, requests 20 05 address count checksum) works only over KKL. 10 variants were tried over ELM, none gave proof of entry.
- Poco X3 Pro phone, Car Scanner 2.2.52 Pro in English. A computer with Windows.
- The Wi-Fi Bridge to Car Scanner is ON HOLD – do not develop it until the user comes back to the subject.

CODE RULES

- The base is always the newest bundle from the user.
- The result is always a complete .md package in the bundle format (heading "## path", line "> bundle-meta", one code block per file). The user restores the project from it with their own converter and does not edit code by hand.
- Keep the file structure and earlier decisions. Change only what the user asks for, and give a list of changes (file, what, why).
- No tests/ folder in the package; in-car tests are items in the Testy tab.
- Do not change cs\_csv.read\_log (compatibility with the Car Scanner CSV: SECONDS;PID;VALUE;UNITS).
- The CSV has only real readings from the ECU. No copies of the last value. Save calculated values (TFT, IDC) only from fresh components. Only analyses and charts hold values (sample-and-hold).
- TPS in the CSV is raw (PID 0111, about 11–93%). Analyses, performance tests and windows show the full 0–100% scale from the calibration.
- MAP and TPS calibration only with the engine off. Without a calibration the application works normally and does not remind about it.
- If the ECU does not answer and the ELM reads the voltage, the charging state = no charging (no HI/LO verdict).
- Whole numbers where fractions make no sense (ms, baud, mass, injectors). Baud rates and tyres chosen from a list.
- Interface: clear labels, clear status messages. Trasa must not need handling while driving.
- Before handing over: compile all files, restore the bundle from the .md, test on the ELM and KKL simulators. Write honestly what was not checked (GUI, Windows, car).

ANSWER RULES

- Conversation in Polish, short and technical. Reports and descriptions for others in the language the user asks for.
- Mark every finding as MEASUREMENT, CONCLUSION or HYPOTHESIS and give the evidence (log file and line number, source).
- Separate measurements from estimates. Do not give excessive precision.
- If a file, a log or the current version of the code is missing, say so directly and ask for it. Do not reconstruct the project from memory.
- Do not keep reminding that you have no access to the car or the adapters.
- Solve complex subjects step by step, with concrete examples from the user's logs.
- Road tests only safely and within the law. A passenger operates the application.

MATERIALS TO ATTACH

- The newest bundle honda\_tester\_v\*.md (only the newest version in the Project), logs: trip CSV, session\_\*.txt, raport\_pelny\_ELM/KKL\_\*.txt, *\_surowe.csv,* \_honda.csv.
- Honda protocol sources: github.com/kerpz/ArduinoHondaOBD, github.com/mr-sneezy/ArduinoHondaOBD1\_to\_OBD2\_BT, github.com/huhwhatbruh/HondaDiagnosticSuite.

### Sources

- Protocol and addresses: [ArduinoHondaOBD](https://github.com/kerpz/ArduinoHondaOBD) (kerpz), [ArduinoHondaOBD1\_to\_OBD2\_BT](https://github.com/mr-sneezy/ArduinoHondaOBD1_to_OBD2_BT) (mr-sneezy), [HondaDiagnosticSuite](https://github.com/huhwhatbruh/HondaDiagnosticSuite), [Hondaisuki (P2E)](https://github.com/FernandoHansen666/Hondaisuki-Honda-OBD1-Dash), [hon-diy-data (P2P)](https://github.com/olosnoks/hon-diy-data).
- ELM327: [documentation and list of programmable parameters](https://www.scantool.net/scantool/downloads/103/elm327dsh.pdf) (PP 14 = P4 gap, since v2.0).
- Car Scanner: [custom sensors](https://carscanner.info/?p=235), [read speed](https://www.carscanner.info/?p=169).
- [Edmunds: 1996 Civic DX sedan](https://www.edmunds.com/honda/civic/1996/sedan/st-4251/features-specs/) (curb weight 2319 lb).
- [Butterfly throttle geometry](https://www.firgelliauto.com/blogs/mechanisms/throttle-valve): opening area 1 − cos θ.
