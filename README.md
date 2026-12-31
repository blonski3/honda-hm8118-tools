# honda-hm8118-tools

*Vibe coded with Opus 5.6. Use at your own discretion, and on your own conscience.*<br>
*Tested and tuned to my own needs.*

Two separate apps for Windows 11 (Python 3.12, Tkinter).

| Folder | What it is | Latest version in the repo | Next |
|---|---|---|---|
| [`honda_tester/`](honda_tester/) | Diagnostics for a 1996 Honda Civic EJ6 (D16Y7) over ELM327 or a KKL cable: live data, trips, logs, power, tests | **5.16** | P7, not chosen yet |
| [`hm8118_app/`](hm8118_app/) | Capacitor measurements with the HM8118 LCR bridge: C / ESR, batches, forming (DP832A), charts, HTML report | **0.14** | |
| [`docs/`](docs/) | Work plans for both apps, in Polish | | |

## Honda: Civic EJ6 tester

The app itself is in Polish.

![Live data](docs/screenshots/honda_live.png)
![Power and torque](docs/screenshots/honda_moc.png)

_Screenshots from simulator mode, with the Open Sans font. On Windows 11 the default is Segoe UI, and you can pick your own in the settings._

- **Live**: tiles, charts and alarms. Profiles decide what is read and how often.
- **Trips** (Trasa, Dojazd): records a drive to CSV in the Car Scanner format, with a report and a history of trips.
- **Logs** (Logi): charts, data coverage, analysis, PNG charts, a table for Excel.
- **Performance** (Osiągi): power and torque from a pair of runs (range, A/B/C grade, SAE J1349), acceleration, drag of the car from a coast-down.
- **Tests** (Testy): fault codes, monitors, O2 sensors, charging, and all tests in one go with a report and a car database.
- **Honda protocol** over a KKL cable: injection time, IACV, ELD, alternator.

## HM8118: capacitor tester

Measures C, ESR and tanδ with an R&S HM8118 bridge and tells whether a used capacitor is still good.

![C / ESR meter](docs/screenshots/hm8118_meter.png)
![A batch of capacitors](docs/screenshots/hm8118_batch.png)
![Sweep](docs/screenshots/hm8118_sweep.png)

- single and continuous measurements, compared with the nominal value and a typical ESR
- batches with charts, binning, CSV / XLSX export and batch comparison
- sweeps over frequency, AC level, DC voltage and time
- capacitor forming with a Rigol DP832A power supply, HTML report
- dark or light theme like in Windows 11, size 90–150%, a simulator for use without hardware

_Screenshots from simulator mode, with the Open Sans font. On Windows 11 the default is Segoe UI._

## Running on Windows 11

**Without installing Python:** download `HondaTester.exe` or `HM8118Tester.exe` from [Releases](../../releases/latest), put it in its own folder and run it. The files are not signed, so Windows may show a SmartScreen warning ("More info" → "Run anyway").

From source:

1. Install Python 3.12 from python.org.
2. Download the repo: **Code → Download ZIP**, and unpack it.
3. Honda: run `honda_tester\start.bat`.
4. HM8118: run `hm8118_app\run_app.bat` (the first time it creates `.venv` by itself).

The libraries install themselves. Both apps have a simulator mode, so they work without hardware.

## Versions: honda_tester

| Version | Status |
|---|---|
| 5.12 | Older. The Civic document refers to this one |
| 5.13 | First commit in the repo. It is 5.12 with the version in the CSV file name and without the Wi-Fi Bridge message |
| 5.14 | P1–P3: data coverage and clear messages, read profiles, Live with alarms |
| 5.15 | P4–P6: power measured in pairs of runs in both directions, coast-down, car database, new Settings, realistic simulator, Windows 11 look. Tested on ELM and KKL simulators, without a car and without Windows. Changes: [README_PL.md](honda_tester/README_PL.md) (in Polish) |
| **5.16** | **Latest, the code in the repo.** Slightly rounded corners and a choice of font in the settings; logic and measurements unchanged |
| later | P7: new features, not chosen yet |

Note: the [Civic document](docs/Weryfikacja_statusu_Civic_EJ6.md) calls the first stage "5.13". That number is already taken, so the stages from the document are shifted by one: 5.13 → 5.14, 5.14 → 5.15.

## Versions: hm8118_app

| Version | Status |
|---|---|
| 0.10 | Older, the code is in the repo history (first commit) |
| 0.11 | Skipped in the repo. Its features are in 0.12, written again from a description. The original only existed as the script `patch_hm8118_v0_11b.py`, which is not here. Description: section 5 of the [handoff](docs/HM8118_handoff_v0.12_instrukcje.md) |
| 0.12 | Tasks A–F from the handoff. Tested on simulators, without a real HM8118 and DP832A. Changes: [README.txt](hm8118_app/README.txt) |
| 0.13 | New Windows 11 look, light and dark theme; a new version does not overwrite the settings |
| **0.14** | **Latest, the code in the repo.** Slightly rounded corners and a choice of font in the settings; logic and measurements unchanged |

## Changes from the original files

The author, the Windows user ID, the MAC address of the adapter and a private link were replaced with neutral values. Apart from the author field, the code is the same as in the 5.13 and v0.10 packages.
