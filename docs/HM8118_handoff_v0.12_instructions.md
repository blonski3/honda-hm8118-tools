# HM8118 capacitor tester – project handoff package + instructions for the next model (goal: v0.12)

Project author: project author · Date: 2026-12-22 · Base state: **v0.10** (bundle `hm8118_app_v0.10 4.md`) + **v0.11 as a patch script** (`patch_hm8118_v0_11b.py`)

---

## 0. How to use this file (for the user)

Attach **three files** to the conversation with the next model:
1. `hm8118_app_v0.10 4.md` – the full v0.10 source code (18 files, bundle format).
2. `patch_hm8118_v0_11b.py` – the script that turns v0.10 into v0.11 ("typical used" ESR, DP832A forming).
3. This file – context, decisions, requirements and tasks.

First message to the model: *"Read HM8118_handoff_v0.12_instructions.md in full, then the v0.10 bundle and the v0.11 patch. Prepare v0.12 according to section 8."*

---

## 1. Role and working rules for the model (MANDATORY)

You are a senior engineer in Python/Tkinter and LCR metrology. You are taking over an existing, working application. Your task is to **refine** it, not to rewrite it from scratch.

Rules:
1. **Communicate in Polish**, technical terms in English. Texts in the GUI and the README stay **in English**, as in the current application.
2. **Base = the supplied v0.10 bundle + the v0.11 patch.** Do not reconstruct files from memory or from fragments. If a file is missing or cut off, **say so directly and ask for it**. Do not invent its contents.
3. **Deliverable = one file `hm8118_app_v0.12.md`** in exactly the same bundle format as v0.10 (see section 2.3). The user unpacks it with their own program and **does not edit code by hand**. Do not hand over patches to paste in by hand, or diffs.
4. Every code change = **a new version** (`APP_VERSION`, bundle header, README "Changes in v0.12").
5. **Keep all user decisions from section 4.** Change settled behaviour only when a task from section 8 requires it, and always describe it in the README.
6. **Honest test status.** Write exactly what you ran (core tests, fake Tk, simulator) and what you did not (real Tk on Windows, a physical HM8118, DP832A). Do not claim that a file was delivered until you have saved and checked it.
7. **Do not guess remote commands.** Every new HM8118 command must have a source: chapter 10 "Command Reference" of the R&S HM8118 manual (version 06, 2016). If you cannot verify it, mark it in the code and in Setup as `unverified`, keep it in the editable templates (`commands` in the config) and do not send it automatically without a user action.
8. **Separate measurement from hypothesis.** Describe catalogue values, models and observations from used parts as what they are.
9. Final answer: short. Version, list of changes, test status, open questions. No padding.

---

## 2. Project context

### 2.1 Hardware and use
- **Hameg / R&S HM8118 LCR bridge**, USB (VCP, pyserial), 9600 Bd, EOL `\r`. The user's port: `COM23`.
- **Rigol DP832A power supply** (USB-TMC) – for forming capacitors (since v0.11).
- What is measured: **used, desoldered THT electrolytic capacitors** (general purpose). All of them stay in the user's stock. The application should **compare a batch and point out the worst parts**, not reject them by the specification of a new part.
- System: Windows, Python 3.12, `.venv`, started with `run_app.bat`.

### 2.2 Project files (v0.10)
| File | Role |
|---|---|
| `hm8118_app.py` | Tkinter GUI (dark). Tabs: C / ESR meter, Capacitor batch, Sweeps; Advanced: Terminal, Commands, Log. Slide-out ⚙ Setup panel |
| `hm8118_core.py` | bridge I/O (Serial + Simulator), parameters from Z, evaluation, matplotlib charts, HTML report |
| `esr_reference.json` | tanδ @120 Hz (Nichicon UVZ), ESR model of a new part (100 kHz low-ESR table ×3, small-C floor, f factors) |
| `hm8118_config.json` | configuration (saved by the application) |
| `requirements.txt` | pyserial, matplotlib (v0.11 adds pyvisa, pyvisa-py, pyusb, libusb-package) |
| `setup_venv.bat`, `run_app.bat` | installation / start |
| `tests/test_core.py`, `tests/test_gui_logic.py`, `tests/fake_tk.py`, `tests/stub/...` | tests without a display (simulator + fake Tk) |
| v0.11: `reform_dp832.py`, `tests/test_reform.py` | DP832A forming + tests (simulator) |

### 2.3 Bundle format (critical – the user's extractor)
~~~text
## Project Bundle
Root: C:\Users\USER\Downloads\hm8118_app
Version: v0.xx · Author: project author
### File Index
- <path> (Source files)
...
### Extraction Format
Each file is stored under a level-2 heading with its relative path, followed by optional metadata and one fenced code block.
## <relative/path>
bundle-meta: {"mode": "text", "category": "source"}
```<lang>
<file contents>
```
~~~
- Every file: a heading with the path, a `bundle-meta` line, **one** code block. v0.10 has no checksums or line counts.
- Add the new files to the **File Index** (`reform_dp832.py`, `tests/test_reform.py`, new modules).
- If a file has ``` in its contents, use a longer fence (````).
- Before handing over, **unpack your own bundle with a script** (parse headings + fences), compile every `.py`, parse every `.json` and run the tests on the unpacked tree.

---

## 3. Functional state of v0.10 (implemented, tested on the simulator)

**Connection:** port auto-detect (skips Bluetooth, tries 9600/19200/38400/115200, IDN contains HM8118/HAMEG/ROHDE), auto-connect at start, simulator. Sent at connect: level, rate, CIRC (SER), bias off, trigger.

**Readout:** measurement in **Z-θ** (PMOD 6), independent of the bridge's SER/PAR; all parameters (Cs, ESR, D, Q, |Z|, θ, Xs, Ls, Cp, Rp) are calculated in the application. Synchronous `STRT` + `*WAI` + `XALL?`. After every measurement, sweep and calibration the bridge returns (`park`) to **C-R, SER, f(C) = 100 Hz, continuous trigger**, so the front panel shows a live result.

**SER verification:** on the first capacitor of a session the C-R readout is compared with Z-θ. If the bridge gave parallel values, other CIRC codes are tried and the working one is saved (`circuit`, `circuit_verified`). **The CIRC mapping on a physical HM8118 is not confirmed from the manual.** The simulator assumes 0=SER, 1=PAR, 2=AUTO; the config has `circuit: 1` by default.

**C / ESR meter:** C, D @ f(C) (100 Hz by default), ESR @ f(ESR) (10 kHz by default). Quick buttons: C 100 Hz/1 kHz/10 kHz, ESR 100 Hz/1 kHz/10 kHz/100 kHz. Option "One frequency only". Three tiles with the unit next to the number and a fixed number of digits (trailing zeros kept, limited by the bridge's resolution). Table of all parameters (one column per frequency). Continuous measurement (the bridge on its own trigger, the application reads every 1–10 s). REF and Δ vs REF. Reading log (button/L, "log every reading").

**Capacitor batch:** many batches with unique names. Changing the nominal value or voltage in a batch that has parts raises a question at MEASURE: new batch / change this one / cancel. Nominal and Rated V start empty. Measurement: Space/F5. Auto-measure (detects insertion → 2 stable readings → measurement → waits for removal). Re-measure sel. overwrites in place with the ID `n*` (old values in `prev`). Delete removes (key and button, with a confirmation). Contact check: 2 readings, ΔC > 1% or ΔESR > 5% and > 2 mΩ → repeat, then WARN "contact?". Evaluation: ΔC vs tolerance, ESR/batch median, ESR/catalog; tanδ/spec **informational only (ⓘ)**. Three bar charts (ΔC, ESR, tanδ or D) with a colour gradient, a tooltip on hover and a click that selects the row. Compact table, columns fitted to the numbers, the newest row always visible.

**Sweeps:** frequency (all 69 frequencies in the range, log X with Hz labels), AC level (band ±1% of the median), DC bias 0–5 V (`bias_settle_s` 1.5 s, retry, stop after 3 errors), time/drift. Always rate FAST. Changing the type = an empty chart (old traces stay in the report). Default chart Cs/ESR, quick pairs C/ESR, |Z|/θ, D/Ls. SRF/ESL. A reference trace ("golden part") as an option.

**Calibration:** an OPEN/SHORT window **at every start** after connecting. The wizard detects the state of the clips by itself (3 stable readings @1 kHz). Calibration always in C-R + SER. Shows the date of the last calibration.

**Other:** autosave after every result + an offer to restore at start (.bak when declined); JSON sessions; HTML report on the Desktop (cards, charts, tables, sweeps, meter log, reference sources); a one-time warning about discharging (HM8118 limit: 1 J, V < √(2/C)); repair of v0.8 data (PAR).

---

## 4. User decisions – DO NOT CHANGE without being told to

| Area | Decision |
|---|---|
| Frequencies | C and D at **100 Hz**, ESR at **10 kHz** (meter and batch). **No 120 Hz in texts** – 100 Hz is treated as the catalogue's 120 Hz. C at 100 kHz makes no sense (it is not in quick C) |
| Nominal / Rated V | **No default value** (empty "—") |
| Bridge | The display is always **C-R, SER mode**. The measurement may run in Z-θ, but must switch to C-R at the end. After a sweep back to 100 Hz. OPEN/SHORT calibration in SER |
| Calibration | Calibration window **at every start** (the info about the last calibration stays) |
| Display | Units **next to the number** in tiles. Number of digits according to the resolution of the range – **do not cut trailing zeros**, but do not show digits that the bridge cannot resolve |
| Part status | The parts are used. **tanδ/spec never causes REJECT** – only the ⓘ marker. A deviation from the specification of a new part is not a reason to reject |
| ESR | Reference = **typical ESR of a used part** (medians from the user's batches), not the limit of a new part. A higher ESR of small cases is acceptable – the user decides |
| Batches | Batches are **strictly separate** (chart and table of the current batch only) |
| Re-measure | Overwrites the selected measurement, ID `n*` |
| Delete | The Delete key removes the selected record |
| Table | Compact, columns as wide as the numbers, scrolls to the newest row |
| Chart | Tooltip with the value at the cursor; a click on a bar = select and scroll to the row |
| Sweep | Rate fixed to FAST (no option). Cs and ESR by default. Changing the type refreshes the chart. No voltage description under the sweep. A ±1% band instead of text |
| Rejected features | **Group matching / matched pairs – NO. Manufacturer database – NO.** Ambient temperature – low priority (show it if the bridge returns it) |
| Optional | Reference trace in sweeps – an option (the user may ask to remove it) |
| Delivery | One `.md` bundle, the next version, a short list of changes, an honest test status |

---

## 5. v0.11 (delivered as `patch_hm8118_v0_11b.py`, not verified on the real file)

To run: `python patch_hm8118_v0_11b.py "hm8118_app_v0.10 4.md"` → `hm8118_app_v0.11.md`. The script ends without writing if it does not find one of the fragments (anchors). It was tested on a synthetic bundle with the same anchors, **not on the real v0.10**.

**Task for the model:** apply the patch to v0.10 (run the script) or, if the anchors do not match, make **the same changes by hand in the code**. The result is the base for v0.12.

### 5.1 "Typical used" ESR
- `Reference.esr_ref(c, v, f, type)` → `(value, "used")` from `used_points`, otherwise `(esr_max, "new")`.
- Exact C/V: geometric mean of the medians weighted by n. Other C/V: trend `log ESR = a + b·log C + c·log V` (weights √n) + a local correction of residuals (Gaussian kernel, `used_kernel_decades` 0.3). Other frequency: scaled as in the model of a new part. Low-ESR: value / `general_purpose_factor` (3).
- ESR/ref thresholds: **warn 1.5×, reject 2.5×** (config migration `defaults_rev` 11).
- Button "Add batch median to ESR reference" (≥ 5 parts, ESR @10 kHz, label with name and date, replaces a point with the same label).
- Labels: column "ESR/ref", chart lines "typical used" / "2.5× typical (reject)", report.
- Auto-measure: "OPEN: no reading (|Z| over range)" instead of "|Z| —".

### 5.2 Reference points (ESR @10 kHz, medians of used THT parts, HM8118)
| C [µF] | V | ESR [Ω] | n | Source |
|---|---|---|---|---|
| 4.7 | 25 | 1.34 | 5* | earlier sessions |
| 10 | 16 | 1.56 | 5* | earlier sessions |
| 22 | 25 | 1.82 | 5* | earlier sessions |
| 33 | 25 | 0.84 | 5* | earlier sessions |
| 47 | 25 | 0.96 | 5* | earlier sessions |
| 100 | 25 | 0.505 | 5* | earlier sessions |
| 22 | 16 | 1.4162 | 8 | Batch 2 |
| 47 | 25 | 1.1845 | 36 | Batch 3 (catalogue limit when new 1.2600) |
| 220 | 16 | 0.33112 | 74 | Batch 4 (limit 0.46200) |
| 220 | 50 | 0.10831 | 10 | Batch 5 (limit 0.44940) |
| 470 | 16 | 0.22263 | 41 | Batch 6 (limit 0.26880) |
| 1000 | 35 | 0.05064 | 10* | Batch 7 (limit 0.14280) |

\* n assumed, the real one is unknown. Spread from different case sizes: about ±40%. These are **observations**, not manufacturer data.

### 5.3 Capacitor forming – Rigol DP832A (`reform_dp832.py`)
- Button in the Batch tab: "Reform capacitor (Rigol DP832A)" opens a separate window (Toplevel); nominal and voltage are taken from the batch.
- Algorithm (modelled on AkBKukU/GPIB-Capacitor-Reforming-Web): the voltage rises in steps of `dv` (1 V) at a current limit (5 mA). The next step only when I < threshold (0.5 mA). After reaching the target (rated voltage by default) it holds for 5 min, then compares the current with k·C·V µA (k = 0.01, min 3 µA). Aborts when a step does not progress for 10 min (short circuit or large leakage). Total limit 90 min.
- SCPI: `:APPL CHn,V,I`, `:OUTP CHn,ON|OFF`, `:MEAS:ALL? CHn`, `:OUTP:OVP[:VAL]`, `:OUTP:OCP[:VAL]` (DP800 family – **verify with the Programming Guide**).
- Safety: output OFF at Stop, error, timeout and when the window is closed; OVP/OCP are set. **CH1/CH2 max. 30 V, no series mode.** A mandatory warning at the end: the capacitor is charged (the DP832A does not discharge it), discharge it through 100 Ω–1 kΩ and check with a voltmeter before the HM8118.
- Live V/I chart, CSV on the Desktop, `reform_config.json`, simulator (checkbox).
- **Limitation:** the DP832A's current reading is too coarse for µA, so the final current is an indication, not a leakage measurement.
- **JIS C 5101-4 / IEC 60384-4, clause 4.1 (pre-conditioning):** only the general idea of applying the rated voltage before a measurement is taken from the standard. The full text was not verified. The values given earlier (~1 h, 1 kΩ resistor, 0.01·CV/0.03·CV) **are not confirmed**. The step profile **is not a normative procedure** and must be described that way in the UI and the README.
- Tests: 5 simulator tests pass (full run, short circuit, stop, USB exception, CSV). **The Tk window was not run**, a physical DP832A was not tested.

---

## 6. Parameters confirmed in tests – to be the defaults and described in Setup

| Parameter (config) | Default | Source of confirmation | Description for Setup (EN, short) |
|---|---|---|---|
| `f_c` | 100 Hz | user, practice | Frequency for C and D (catalog 120 Hz ≈ 100 Hz) |
| `f_esr` | 10 kHz | user, practice | Frequency for ESR |
| `meas_mode` | Z-THETA | tests + fix of the v0.8 PAR bug | Readout independent of SER/PAR; display stays C-R |
| `circuit` / `circuit_verified` | auto-verification | simulator; hardware unconfirmed | SER code found on the first capacitor |
| `level_v` | 1.0 V | practice | AC test level |
| `rate` | Medium (sweep: Fast) | practice | Measurement speed |
| `sync_read` | True | tests | STRT + *WAI + XALL? |
| `settle_s` | 0.35 s | tests | Wait after a setting change (async mode only) |
| `contact_tol_c_pct` / `_esr_pct` / `_esr_abs` | 1% / 5% / 2 mΩ | tests + practice | Two readings must agree, otherwise "contact?" |
| `bias_settle_s` | 1.5 s | fix of the DC bias sweep | Electrolytic charges through the bias source |
| `cal_wait_s` | 10 s | practice | Duration of OPEN/SHORT |
| `open_ohm` / `short_ohm` | 10 MΩ / 1 mΩ | tests | Detection of empty / shorted clips |
| `cont_interval_s` | 3 s | practice | Continuous refresh |
| `eval.tol_pct` | 20% | practice | C tolerance |
| `eval.esr_med_warn/reject` | 1.5× / 2.5× | practice | ESR vs batch median |
| `eval.esr_cat_warn/reject` | 1.5× / 2.5× (v0.11) | data from batches 3–7 | ESR vs typical used part |
| `eval.ref_warn/reject` | 1× / 2× | – | tanδ marker only (never rejects) |
| reform: dv / I lim / I step / hold | 1 V / 5 mA / 0.5 mA / 5 min | simulator | profile, not a standard |

Requirement: every field in Setup has **a label with the unit, a tooltip or a one-line description, a visible default value and a "Reset to tested defaults" button** (separate for each section). Mark values confirmed only in the simulator with an icon/text "sim-tested".

---

## 7. Plan: full HM8118 settings from the application

Source: the SETUP / CORR / SYST menus from the R&S HM8118 manual (ch. 7), commands from ch. 10. **Column "Command" – only those marked ✔ are already in the code. The model MUST verify the others in ch. 10 before using them.** No verification means an `unverified` template, sent only with the "Apply" button.

| Group | Setting (panel) | Command | UI in Setup → "HM8118 instrument" |
|---|---|---|---|
| Measurement | Function (PMOD: AUTO, L-Q, L-R, C-D, C-R, R-Q, Z-θ, Y-θ, R-X, G-B, N-θ, M) | `PMOD` ✔ | combo "Front-panel display" (C-R by default) |
| Measurement | Circuit type SER/PAR/AUTO | `CIRC` ✔ (mapping unconfirmed) | radio SER/PAR/AUTO + verification status |
| SETUP | FRQ – frequency (69 values) | `FREQ` ✔ | combo (park frequency) |
| SETUP | LEV – AC level 0.05–1.5 V | `VOLT` ✔ | combo/entry |
| SETUP | BIAS – internal DC bias 0–5 V / external / bias current | `BIAS`, `VBIA` ✔; bias current: verify | combo off/int/ext + entry V; polarity warning |
| SETUP | RNG – auto / hold / manual range | verify | combo Auto / Hold / range 1–6 |
| SETUP | SPD – Fast / Medium / Slow | `RATE` ✔ | combo |
| SETUP | TRIG – continuous / manual / external | `MMOD` ✔ (values assumed) | combo |
| SETUP | DELAY – trigger delay | verify | entry ms |
| SETUP | AVG – averaging (count / medium) | verify; the average is now made in the application | entry + checkbox "average in instrument" |
| SETUP | VM / IM – display of voltage/current on the DUT | verify | checkbox; readout to a "test signal" tile |
| SETUP | GUARD | verify | combo off/drive/auto |
| SETUP | DEV_M / REF_M, DEV_S / REF_S – deviation % / ABS from REF | verify | checkbox + entry (lets the bridge show Δ%) |
| SETUP | CST V – constant voltage | verify | checkbox |
| CORR | OPEN / SHORT | `CROP`, `CRSH` ✔ | wizard (unchanged) |
| CORR | LOAD + LOADM/LOADS, NUM (correction at chosen f), FUNC | verify | Advanced section "Load correction" (optional) |
| SYST | KEY BEEP, CONTRAST | verify | checkbox, slider |
| SYST | BAUDS | verify | read only + warning (a change breaks the connection) |
| SYST | MAINS FRQ 50/60 Hz | verify | combo (50 Hz by default – PL) |
| SYST | INFO / `*IDN?` | `*IDN?` ✔ | label |
| Memory | Save/recall settings 0–9 (0 = at power-on) | `*SAV i`, `*RCL i` | buttons "Save to slot / Recall slot" |
| Sync | `*WAI`, `STRT`, `XALL?` | ✔ | unchanged |

Implementation requirements:
- A new Setup section "HM8118 instrument" with subsections (Measurement, Signal, Range & speed, Trigger, Bias, Correction, System, Memory) – collapsible, so that the panel is not too long.
- Data model: `cfg["instrument"]` + a mapping key → command template in `DEFAULT_COMMANDS` (editable in Advanced → Commands).
- "Read from instrument" for commands that have a query form `(?)` (if the manual provides one), "Apply", "Reset to app defaults".
- Settings forced by the application (C-R/SER on the display, park at 100 Hz, Z-θ for the readout, FAST in a sweep) are **locked, with a description why**, or overwritten after the measurement. The user must see this.
- Changing RNG/AVG/DELAY affects the measurement time – show an estimate.
- Simulator tests for every command (the simulator must store values and return them for `?`).

---

## 8. Tasks for the model – v0.12

Order: **A → B → C → D → E → F**. If you run short of context, do A–C first and hand over a working bundle, and describe the rest as a plan.

### A. Base
1. Apply the v0.11 patch to `hm8118_app_v0.10 4.md`. Check all anchors, compilation and tests (`tests/test_core.py`, `tests/test_gui_logic.py`, `tests/test_reform.py`).
2. In the GUI tests change the "catalog" assertions → "typical used" (the patch does it; check).
3. Add a GUI test for the "Reform…" button (fake Tk – the window must open without an exception and pass on nominal/voltage).

### B. Messages (full audit)
Go through **every** `status()`, `messagebox`, label and text in the report. Rules:
- Format: *what happened → what to do*. For example "OPEN |Z| = 2.6 GΩ @ 100 Hz – connect the capacitor".
- Consistent colours: OK green, WARN yellow, error red, info accent.
- Status bar ≤ 110 characters (the full text in the Log – it already works this way; keep it).
- No code jargon ("NoDut", "InstrumentError", raw `raw` – only in the Log).
- Uniform names: "ESR ref (typical used)", "Nominal", "Rated V", "Batch", "Part #".
- Known ones to fix: "Busy…" (say what is running and how to stop it), "Not connected – open ⚙ Setup" (add "or enable Simulator"), sweep errors (add the point number and f/V), the SER verification message (clear to the user: what to check on the display).
- Discharge warning: add it after forming and before the first measurement after forming too.

### C. User experience
- **Progress bar and Stop** always visible for long operations (sweep, auto-measure, calibration, forming); ESC = Stop.
- **Shortcuts**: F5/Space/L/Delete – keep; add Ctrl+S (save session), Ctrl+R (report), Ctrl+N (new batch), F1 (shortcuts window).
- **Sound feedback** (option, off by default): a short OK/WARN/REJECT signal after a measurement in a batch and in auto-measure – to work without looking at the screen.
- **Large result of the last part** in the batch (status + C + ESR), readable from 1 m.
- **Batch statistics**: histogram of ΔC and ESR (tab/chart switch), min/max/median/σ, number of OK/WARN/REJECT – without changing the main layout of 3 charts.
- **Table sorting** by clicking a header (measurement order by default – a user decision; sorting affects the view only).
- **Filter "show only WARN/REJECT"**.
- **CSV/XLSX export** of batches and sweeps (Excel: `openpyxl`, if you add the dependency – update `setup_venv.bat`).
- **Part profiles** (saving Nominal/Rated V/Type/tolerance under a name, for example "470/16 GP") – quick choice in the batch. This is not a manufacturer database.
- Remember the window size/position and the PanedWindow split.
- Ambient temperature: only if the HM8118 returns it (verify; do not invent a command) – a small label in the status bar.
- Forming: a "Measure this part now" button at the end (moves to the batch with the note "reformed", locked until discharging is confirmed).

### D. Setup – settings and descriptions
- Implement section 6 (defaults, descriptions, Reset to tested defaults).
- Implement section 7 (full HM8118 settings) as far as the commands are verified; the rest as `unverified` with a description.
- "DP832A" section in Setup: VISA resource, channel, default forming profile, "Test connection (*IDN?)" button.
- "ESR reference" section: list of `used_points` (table: C, V, ESR, n, label) with the option to delete a point; preview of the ESR_ref(C) curve for a chosen V.

### E. Features inspired by other LCR / sorting applications (implement those with ✔, describe the rest in the README as "possible next")
| Feature | Modelled on | Decision |
|---|---|---|
| Bins/sorting by C and ESR (for example BIN1 best …), bin colour and number | the binning function of the HM8118 (HO118), bridges with handlers | ✔ view-only bins + a "Bin" column (configurable thresholds) |
| Process statistics (histogram, σ, Cpk) | manufacturers' LCR software | ✔ histogram + σ; Cpk optional |
| CSV/Excel export with a header of settings | standard in LCR software | ✔ |
| Equivalent model from a sweep (fit Rs–C–ESL, SRF) | impedance analysers | ✔ fit Rs/C/L on sweep data + report |
| Limit sets / profiles | bridges with a comparator function | ✔ part profiles (C) |
| Pass/fail sound | handlers, ESR testers | ✔ option |
| Labels/printing results (a list to print) | batch testers | the HTML report has a "print list" section (✔ simple) |
| Leakage measurement after forming (DP832A + shunt resistor and multimeter) | leakage testers | README: plan, no implementation |
| Session comparison (the same batch before/after forming) | – | ✔ choose two batches → table of Δ C/ESR per ID |
| Matching pairs / groups | – | **NO (user decision)** |
| Manufacturer database | – | **NO (user decision)** |

### F. Tests and delivery
- All existing tests must pass. New tests for every new feature (HM8118 simulator, DP832A simulator, fake Tk).
- Bundle extraction test (unpack → compile → tests).
- README: "Changes in v0.12" (short, concrete) + sections "Unverified on hardware" and "Safety".
- Answer: link to the file, list of changes, test status, questions to the user (max. 5).

---

## 9. Open points to verify on hardware (ask the user or mark them)
1. `CIRC` mapping (SER/PAR/AUTO) on a physical HM8118 – v0.10 checks it automatically; confirm the result from the display.
2. `MMOD` values (continuous/manual) – assumed.
3. Commands from section 7 marked "verify".
4. Whether the HM8118 returns temperature – not confirmed.
5. DP832A: USB communication (NI-VISA / UltraSigma vs pyvisa-py), correctness of OVP/OCP, current resolution.
6. The real number of parts in batch 7 (n in `used_points`).
7. Whether the forming window works in real Tk (not checked).
8. The JIS C 5101-4 standard, clause 4.1 – full text not verified.

---

## 10. Technical explanations from the conversation (for context)
- **tanδ (D)** = ESR·ωC = losses relative to reactance. The catalogue gives the maximum for a new part at 120 Hz/20 °C (for example 0.20 for 16 V). Old capacitors have a higher D because ESR rises (the electrolyte dries out) and C falls. For used parts it is an indicator, not a criterion.
- **The ESR limit of a new part** comes from a model (100 kHz low-ESR table × 3, × 1.4 at 10 kHz, small-C correction). That is why measured used parts can be close to the limit or above it and still be usable – hence the "typical used" reference in v0.11.
- **Higher ESR of smaller cases** in the same C/V batch is physically normal (smaller foil area and less electrolyte).
- **Z-θ vs C-R:** the C-R readout depends on the bridge's SER/PAR (in PAR it returns Cp/Rp, so D was inverted – the v0.8 bug). Z-θ is unambiguous, and the application calculates everything by itself.
- **HM8118 safety:** max. 1 J of energy at the input, V < √(2/C). Forming always ends with a charged capacitor.
