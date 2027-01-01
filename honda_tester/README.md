# Honda EJ6 tester 5.16

A K-line / ELM327 tester for a 1996 Honda Civic EJ6 (D16Y7). Python 3.12, Windows. Read only; fault codes are cleared with a separate button, after a confirmation.

The app's interface is in Polish, so this file gives its labels in Polish with the English meaning next to them.

## Running it
1. `start.bat` (installs pyserial, matplotlib and sv-ttk, then starts the program). By hand: `py -3.12 -m pip install pyserial matplotlib sv-ttk`, `py -3.12 honda_kline_gui.py`.
2. Choose the adapter: **ELM327** (Bluetooth / USB) or **Kabel KKL** (KKL cable), then the port and **Połącz** (Connect). "Skanuj BT" (Scan BT) finds the ELM adapter.
3. Without a car: tick **Symulator** (Simulator). All tabs work, including the power measurement, coast-down and acceleration.
4. Newer version: unpack it over the old folder. `kkl_gui_config.json` (settings, calibration, car database) and the `logs` folder stay.

## What each adapter reads
| | ELM327 | KKL cable |
|---|---|---|
| Protocol | OBD2 | OBD2 and the Honda protocol |
| Speed | about 5 readings/s | OBD2 about 8/s, Honda about 20/s |
| Extra | voltage | ELD, alternator, injection time, IACV, flags (brake, A/C, pump) |

## Tabs
- **Terminal** – presets for further research and manual commands. The description and the list of commands are below the preset list. `WAIT 6000` = pause.
- **Testy** (Tests) – "Wszystkie testy → raport" (All tests → report) picks the steps for the adapter. Separately: performance on the road, tests while parked, in-car tests (KKL), the Honda protocol.
- **Live** – choose a **Profil** (Profile: Jazda – driving, Dolot – intake, Mieszanka – mixture, …): it sets the data, tiles, chart and time window. A tile shows the real interval and turns grey when the reading is old. Alarms: temperature, voltage, fuel trim, new code, engine light. "Własny profil…" (Own profile) saves your own set, "Ustaw to w Car Scannerze" (Set this in Car Scanner) gives the same sensors for the phone. "Szybki: 1–3 wartości" (Fast: 1–3 values) reads only the chosen data.
- **Trasa** (Trip) – records a drive and makes a report. The **Profil** decides what is read and how often. Marker: space or M. A start with the engine off = first the MAP reference reading (about 2 s, do nothing) and the throttle calibration (blue bar: "press the pedal", then "release the pedal"; skipped if nothing happens for 20 s).
- **Logi** (Logs) – CSV from Car Scanner, Live and Trasa: charts with ranges in the background, analysis, PNG charts, dyno from a log, table for Excel.
- **Czujniki** (Sensors) – a list like in Car Scanner: from the ECU, calculated, Honda, custom and the rest of the OBD2 standard.
- **Ustawienia** (Settings) – groups: car, adapters, Trasa and Live, power and fuel consumption, alarms, car database, advanced. Every field has a description and the source of its value.

## Changes in 5.16

Slightly rounded corners (buttons, fields, tabs, tiles, charts, bars). Ustawienia → Wygląd (Appearance): a choice of font with a preview and a way back to the default (works on charts too). New files `rounding.py` and `fonts.py`. Logic unchanged.

## Changes in 5.15
- **New look** in the style of Windows 11: dark theme, sharp image at 125–200% scaling, its own icon. `start.bat` installs the theme; without internet the program runs with a simpler look. Colours and style are in the new file `ui_theme.py`.
- **Power and torque** (Testy): runs are counted in pairs, one in each direction, in 2nd gear at 2000–6000 rpm or in 3rd up to about 4000 rpm. The program says whether a run counts, why it was rejected and what to do next. Below 75 °C it does not count. Result: engine power and wheel power separately, a ± range, an A / B / C grade with reasons, an uncertainty band on the chart and a comparison with an earlier session. Power from MAP is shown next to it and is not part of the result.
- **The ± range** is calculated from: mass ±40 kg, losses 11–15%, rolling ±0.002, and without a pair also a slope of ±0.5%.
- **SAE J1349:** enter the outside temperature and the result also gives corrected power (pressure = reference MAP, without humidity).
- **Coast-down: drag of the car** (Testy): in neutral from 90 to 50 km/h in both directions. Finds Crr and Cd·A, saved after you agree. Rolling resistance is now in Ustawienia.
- **VE scale:** after a pair graded A the program suggests a value at which power from MAP agrees with the measured one. Changed only after you agree.
- **The car database** is in the settings file and is written by successful tests (date, version, adapter, report). "Wszystkie testy" skips what is already known about this ECU and adapter; "także znane testy" (known tests too) does everything. One entry or the whole database can be deleted. The simulator does not change the database.
- **Test steps:** the MAP reading is separate from the throttle calibration, so MAP is always measured and the pedal only when there is no calibration in the database. The memory scan comes back once, with the engine running.
- **Corrected data:** full throttle 92.2% (your own calibration stays), gear ratios 22.5 / 29.0 / 37.8, alternator LO did occur on 28.12, LTFT +4.7%, agreement of the power methods. "Przełożenia z otwartego logu" (Gear ratios from the open log) works them out from your own drive.
- **Simulator:** a realistic drive (idle, acceleration, steady speed, full throttle, engine braking), warm-up, voltage, O2 sensors; the same values in OBD2 and the Honda protocol. A fault code only with the option "symuluj błąd" (simulate a fault). Playback of a CSV log.

## Changes in 5.14
- **Data coverage:** after you open a log, the Logi tab shows how many samples each series has, how many seconds apart and from which minute to which, plus warnings. An "end" value is given only when the reading reaches the last 30 s of the log; otherwise "last reading 63 °C at 1.1 min". Averages of short series have their range added.
- **CSV in the horizontal layout** (Car Scanner CSV #2 and #3) is recognised: the program asks for an export as CSV #1. `read_log` unchanged.
- **Dyno from a log** gives the reason when there is no run (samples too sparse, no full throttle, too small a rise in rpm).
- **Messages** say what happened and what to do. Technical details are in the session log. The status bar names the task in progress.
- **Tabs** in the order: Trasa, Live, Logi, Testy, Czujniki, Ustawienia, Terminal. Finished tests of Honda over ELM: Terminal → "Archiwum" (Archive).
- **Read profiles** (Live, Trasa, Dojazd): 10 built-in ones and your own. Main data is read in every cycle, companion data one per cycle. The expected intervals are shown before the start. They replace the priority multiplier from 5.10. Default: "Jazda"; the old schedule: "Automatyczny" (Automatic). In Trasa always: speed every 3 s, temperature and voltage every 20 s, LTFT every 30 s, codes every 5 min.
- **TFT, IDC and power in profiles:** a companion component counts as fresh for 1.3 × its interval (at most 10 s), because a fixed 3 s would hide these values.
- **Live KKL:** the CSV no longer has repeated values from slow blocks (with several slow blocks it saved all of them although only one was new).
- **Alarms in Live:** colour and sound, thresholds in Ustawienia. Voltage and fuel trim raise an alarm after 5 s.

## Changes in 5.13
- The CSV name has the version of the app that recorded it: `YYYY-MM-DD HH-MM-SS v5.13.csv` (also `_surowe.csv`, `_honda.csv`). The contents of the CSV are unchanged, Car Scanner and Logi read them as before; "Otwórz ostatni" (Open last) recognises both names.
- Test "Honda przez ELM" (Honda over ELM): removed the message that recommended the Wi-Fi Bridge (put on hold). The bridge code is unchanged.

## Changes in 5.12 (ELM logs from 28.12)
- **Reference from a test before the drive:** when a trip starts with the engine already running, the program takes MAP (atmospheric pressure) and battery voltage from a test with the engine off, if there was one within 30 min. Saved in the CSV: `Trasa: MAP odniesienia (test przed jazda)`, `Trasa: napiecie przed rozruchem (test)`. The report gives the source (engine off / test before the drive / settings), and the history fills in the voltage before cranking. Voltage (ATRV) is read only over ELM.
- **Closed loop:** the report also gives ECT at the moment the closed loop was first entered. The 0.0 min reading from 28.12 was true: the ECU reported code 2 from the start at ECT 22 °C.
- **Idle:** the report gives the median of RPM and MAP, the same as the history. Before, the report showed the mean and the history the median.
- **End of a trip:** the message gives the reason (Dojazd: auto / Stop / end of the read loop) and the distance counted with the same method as the report and the history.
- **History:** the `uwagi` (remarks) column, for example a fuel consumption calculation error, is now saved. An older file without this column gets it at the first write.
- The comment about `Hold` corrected (going back in time has worked since 5.11).

## Changes in 5.11 (fixes from the 5.10 audit)
- **History:** the column with the voltage while running is filled again. The bug was in reusing the "last value" lookup, which only worked forwards. Now it also works backwards, so this kind of bug will not come back.
- **Distance:** the trip report, the history and fuel consumption count distance with the same method (from speed readings, gaps > 5 s are not counted).
- **Settings:** saved through a temporary file. A damaged file is not silently replaced: a copy `kkl_gui_config.json.bad_…` stays and there is a message after the start.
- **Closing the window during a trip:** the final reading is shortened to about 4 s, and the program waits (up to 25 s) until the CSV is closed.
- **Live (ELM):** TFT, IDC and power only from fresh components, as in Trasa. STFT is in the fast PIDs by default (old default settings are switched automatically, your own PID lists stay).
- **Dojazd** (Commute): also ends when the engine never started (after 20 min by default, "Dojazd i priorytety…", Commute and priorities). Such a drive does not go into the history.
- **Trip report:** the pause for the MAP reading and the throttle calibration is described as "Start (kalibracja)" and not as a data dropout (series `Trasa: kalibracja startowa`).
- **Acceleration over ELM:** while accelerating almost only speed is read (RPM every 8th request).
- **Stability:** charts are drawn by one thread at a time; silent errors are written to the session log ("pominięty błąd", skipped error); separate locks for the log, Live and the history; "Spakuj logi" (Pack logs) runs in the background; Live tiles change only when the value changes.
- **Simulator:** "Symulator: silnik zgaszony [s]" (Simulator: engine off) in Ustawienia – for that many seconds after connecting RPM = 0, MAP = 99 kPa, and the pedal is pressed every 8 s. It lets you check the MAP reading, the throttle calibration and a Dojazd without cranking, all without a car.
- **In-car tests (KKL), new:**
  - "Trasa protokołem Hondy – stabilność" (Trip with the Honda protocol – stability, 5–30 min): whether the Honda session survives a longer drive and how many readings per second it gives. CSV with the names "Honda: …" – opens in Logi like a trip.
  - "Test P3: szybszy OBD2 na KKL" (faster OBD2 on KKL): end of frame by length and a P3 gap of 55 / 40 / 25 ms, 100 requests each. The settings go back by themselves. The result can be turned on in Ustawienia → Kabel KKL ("koniec ramki po długości", end of frame by length, and "P3"). Below 55 ms is less than the standard requires.
- Cleanup: shared functions for the PID list and for reading codes in Trasa; one view of a Honda log in the charts; unused variables and an import removed.

## Changes in 5.10
- **Dojazd** (Commute; tab Trasa → "🚗 Dojazd", or a shortcut to `start.bat --dojazd`): the program connects to the adapter by itself (port / MAC from the last connection, retries every 6 s), waits for the ECU (ignition ON), records the trip and ends it when the engine has not run for 3 min (also when the ECU is silent or Bluetooth disconnects). Then it makes the report, the history entry, the comparison and the charts by itself. Time to the end: "Dojazd i priorytety…".
- **Read priorities** ("Dojazd i priorytety…"): the ticked PIDs are read more often (interval × multiplier, 0.5 by default). With nothing ticked the schedule is unchanged. Applies to Trasa and Dojazd.
- **Commute history** (`logs/historia_tras.csv`, semicolon and decimal comma – opens in Excel): one row per drive: direction work/home (a start before the hour in the settings = work), time, distance, fuel consumption, voltage before cranking and while running, ECT at the start, time to 80 °C, LTFT/STFT/TFT (warm, closed loop), idle, MIL, codes. "Dodaj CSV do historii…" (Add CSV to history) also accepts Car Scanner logs.
- **Comparison**: after a Dojazd and in "Historia dojazdów" (Commute history) – the drive next to the median of the last N in the same direction, with deviations marked (for example fuel consumption +1 L/100 km, trims ±3 pp, voltage before cranking −0.3 V or < 12.2 V, idle ±80 rpm).
- **PP 14 test** ("Pojedyncze testy" (Single tests) → ELM327): measures the gap between the bytes that the ELM sends, works out the PP 14 unit from the measurement, sets a gap of about 5.5 ms (ISO 9141-2 standard: ≥ 5 ms), measures the read time and errors over 40 requests. By default it restores the previous value; "Nie" (No) in the window = keep the new one when there are 0 errors and the gap is ≥ 5 ms. The commands to undo it are in the result.
- **Threads and errors**: the report, history and charts after a trip are calculated in a separate thread (you can start a new trip or test at once); unhandled exceptions from the window and threads go to the session log and the status bar; an error in one message does not stop the window from refreshing; the history is written atomically (temporary file + swap).
- **Window performance**: lines from the queue are inserted in batches (one scroll per window), a limit of 80 ms for handling the queue; the session log is written to disk at most every 1 s (errors at once).
- ELM simulator: PP 14 in the adapter's "memory", send time depends on the gap, frames are lost below about 4.5 ms.

## Changes in 5.9.2
- Fuel consumption while engine braking: a 0103 status older than 3 s no longer blocks the cut-off by MAP < 22 kPa (logs, charts, report and the Trasa screen). An outdated code 4 no longer zeroes or enriches consumption either. On the CSV from 27.12: 7.30 → 7.18 L, samples with zero consumption 17.0 → 23.3% (recalculated, without a new drive).

## Changes in 5.9.1
- Trasa: STFT is read as often as the B1S1 sensor (every 0.6–1 s). The B1S2 sensor always, every 20–30 s; the checkbox "sonda B1S2" = every 5 s.
- Trasa: "Fuel system 2 status" is not saved (the D16Y7 has one bank).
- Trasa: TFT and IDC (est.) are saved only from fresh readings (RPM/MAP ≤ 2 s, STFT ≤ 3 s, IAT ≤ 30 s). No fresh component = no entry.
- Charging: when the ECU does not answer or RPM < 400, and the ELM still reads the voltage, the state = 0 (OFF, no charging), without a HI/LO verdict.
- All tests: the state of the engine is checked from RPM; when the answer to the question does not match, the steps follow the reading.
- Test summary: a calibration without a result = "pominięto" (skipped), not "wykonano" (done). Shorter messages about a skipped calibration.

## Changes in 5.9
- Road dyno and acceleration: the throttle in the window and the full throttle threshold are on a 0–100% scale (from the throttle calibration), not raw. The CSV keeps the raw reading.
- Live, fast mode: you can choose any value the ECU gives (ELM: 13 PIDs, KKL: all Honda addresses). Only the chosen 1–3 are read and saved, one after another, without gaps.
- MAP reference reading with the engine off (atmospheric pressure of the session): at the start of Trasa and in Testy → "Kalibracja: MAP + przepustnica" (Calibration: MAP + throttle). Used for pumping losses (exhaust = reference + 3.7 kPa) and for air density in the dyno. The log analysis takes the reference from MAP readings with the engine off in that log, and without them from Ustawienia.
- Settings: ms, baud, port, mass and injectors as whole numbers. Baud and tyres are chosen from a list of standard values.

## Changes in 5.8
- Fuel consumption: without the fuel loop code (PID 03) the cut-off is counted only at MAP < 22 kPa (30 before), so a cold idle above 1300 rpm no longer gives 0 L/h.
- Voltage from ATRV is read by one function; the clone's answer `:.0V` = 10.0 V.
- Honda over ELM: when the ELM does a new initialisation (BUS INIT) before the control 0100, the result is "nierozstrzygnięty" (undecided) and not "nie weszło" (did not enter). The conclusions in both ELM tests are softer.
- Honda benchmark: 100 repeats for each gap; the report gives the number of errors and the upper limit of their share (0/100 = below about 3%).
- ECU recognition: bytes 78–7C = 00 96 07 04 04 are described as P2E-A010 (according to HondaDiagnosticSuite, unconfirmed). The 37820-… label decides.

## Throttle and LTFT (since 5.7)
- In the CSV the throttle is always on the PID 0111 scale (about 11–92% in this car), also from the Honda protocol.
- For analyses and charts the program converts it to 0–100% from the calibration (Ustawienia → Przepustnica, Throttle). Calibration: Testy → "Kalibracja przepustnicy" (Throttle calibration) or the start of Trasa, always with the engine off.
- The throttle chart has a note when the range in the log does not match the calibration.
- "Pole otwarcia" (Opening area) = 1 − cos(angle) of a round plate, with an assumed 90° turn (hypothesis). This is geometry, not flow.
- LTFT in the CSV only from real readings (rarely, because it changes slowly). Charts and reports show the last value until the end of the log.

## Performance on the road
An empty, flat road, within the speed limit; a passenger operates the program. Runs are detected by themselves.
- **Dyno** (Hamownia): 2nd or 3rd gear, about 1800–2000 rpm, throttle to the floor up to about 6000 rpm, then let go. Repeat 2–3 times, best in both directions.
- **Acceleration** (Przyspieszenie): stop, wait for "GOTOWE" (READY), go. Times for 0–50, 0–100, 60–100 km/h, 100 m and 402 m.
- Results: a window with curves, `hamownia_*.png` and `.csv`, `przyspieszenie_*.png`.
- Accuracy depends on mass, slope and wind. By default 1150 kg (1052 kg + a 90 kg driver), tyres 185/60 R14 – change it in Ustawienia.

## Estimated values
| Value | Formula |
|---|---|
| Air [g/s] | VE × 1.59 × RPM/120 × MAP / (0.287 × (IAT + 273)) |
| Fuel [g/s] | air / 14.7 × (1 + TFT/100); 12.8 at full throttle; 0 at cut-off |
| Consumption | L/h = fuel × 4.83; L/100 km = L/h ÷ km/h × 100 |
| IDC [%] | injector open time ÷ cycle time = fuel × 8054 / (4 × cm³/min) |
| Power from MAP [PS] | (fuel × 17.2 − friction − pumping) × 1.36 |
| Power from acceleration [PS] | (mass × δ × a + drag) × v ÷ 735.5 ÷ (1 − losses) |
| Torque [Nm] | PS × 7023.5 / RPM (= power [W] ÷ engine speed [rad/s]) |
| Throttle 0–100 [%] | (TPS − min) / (max − min) × 100 |
| Opening area [%] | (1 − cos(throttle × 0.9°)) × 100 |

Assumptions of the power model: exhaust pressure = reference pressure + 3.7 kPa (estimate); air density in the drag comes from the reference pressure (MAP reading with the engine off, 101.3 kPa by default). IDC from the Honda protocol assumes sequential injection.

Fuel consumption calibration: fill the tank, drive with a log, fill up again. "Korekta spalania" (Consumption correction) = litres from the pump ÷ litres from the report.

## Honda over ELM
The test "Honda przez ELM: wszystkie warianty" (Honda over ELM: all variants) checks 10 ways in, including one like a custom sensor in Car Scanner. The proof is the answer `48 6B 10 EF` or a correct reading.

## Wi-Fi Bridge: Honda data in Car Scanner
KKL in the car, computer and phone in one network. Testy → **Most Wi-Fi → Car Scanner** (Wi-Fi Bridge). In Car Scanner choose the Wi-Fi adapter and the address and port from the Wyniki (Results) window (35000 by default).
The program pretends to be an ELM327 and answers with data from the Honda protocol. Every memory address is a custom sensor `21` + address, for example ELD: Command `2119`, Formula `77.06-A/2.5371`.
The bridge runs until you click Stop and is open to devices in the same network (on a phone hotspot – only to devices on that hotspot). Clearing codes is blocked.
PID 0101 gives the MIL light from the Honda bit 0x0B.5 (number of codes unknown: 1 when MIL is ON). Mode 03 returns NO DATA, not "no codes".

## Files
| File | Contents |
|---|---|
| `honda_kline_gui.py` | the program window |
| `kline_core.py` | K-line, Honda protocol, simulator |
| `elm_core.py` | ELM327, tests, sensors, Wi-Fi bridge |
| `trip_core.py` | trip and report |
| `cs_csv.py` | Car Scanner CSV format |
| `ui_theme.py` | look: colours, theme, scaling |
| `rounding.py` | rounded corners |
| `fonts.py` | choice of font |
| `power_calc.py` | power, fuel consumption, dyno |
| `charts.py` | PNG charts |
| `bt_scan.py` | Bluetooth scan |

The `logs/` folder: `YYYY-MM-DD HH-MM-SS.csv` (data), `*_surowe.csv` (raw answers), `raport_pelny_*` (full reports), `trasa_raport_*` (trip reports), `wykresy_*` (charts). "Spakuj logi" makes a ZIP from the last 36 h together with the car database.
