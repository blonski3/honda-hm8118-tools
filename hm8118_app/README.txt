HM8118 capacitor tester  v0.10
Author: project author
=============================
First start (creates .venv and installs pyserial + matplotlib):
    double-click  setup_venv.bat
Run:
    double-click  run_app.bat        (creates .venv automatically if missing)
VS Code uses .venv\Scripts\python.exe (see .vscode/settings.json).
Files
  hm8118_app.py        GUI (dark): C / ESR meter (default), Capacitor batch, Sweeps
  hm8118_core.py       instrument I/O, simulator, evaluation, plots, HTML report
  esr_reference.json   tan delta per rated voltage (120 Hz) + ESR limit model (100 kHz table, small-C floor,
                       frequency factors) - editable
  hm8118_config.json   port, thresholds, command templates (written by the app)
  setup_venv.bat       creates .venv and installs requirements
  run_app.bat          starts the app from .venv
  tests/               .venv\Scripts\python tests\test_core.py ; .venv\Scripts\python tests\test_gui_logic.py
Keys: F5 = measure (meter tab: also Pause in continuous mode; batch tab: next part),
      Space = next part (batch tab), L = log reading (meter tab), Delete = delete selected parts (batch table).
Calibration: Setup -> "Open / Short calibration wizard..." (offered automatically at every program start).
Remote command templates: Setup -> Advanced -> Commands tab.
Changes in v0.10
  - FIX: batches are really separate. With "Auto-measure" on, v0.9 kept the batch from the moment
    auto-measure was switched on: after "New batch" the next parts still went into the old batch (and the
    view jumped back to it). Now every part goes into the batch shown at that moment.
  - Changing Nominal / Rated V in a batch that already has parts no longer changes it silently: the left
    panel shows a warning and the next MEASURE asks: Yes = new batch, No = change this batch, Cancel.
  - "New batch" always gets a unique name; batches with the same name from older sessions are renamed on load.
  - Delete key deletes the selected parts in the batch table (with confirmation; also for the button).
  - SER: the series circuit code is sent at every connect and again before every OPEN / SHORT calibration
    step (bridge in C-R). The code is verified on the first capacitor of each session (C-R reading vs Z-theta);
    the result is shown in Setup and in the calibration window. If the check switches to another code after a
    calibration, the status bar asks to repeat the calibration.
    The CIRC code values of the real HM8118 are not confirmed from the manual - the app finds them by the check.
  - ESR limit (catalog, new part) @10 kHz corrected: v0.9 interpolated on log(f) between the 120 Hz value from
    tan d and the 100 kHz value -> 2-7x too high at 10 kHz (10 uF/16 V: 6.24 ohm, 4.7 uF/25 V: 10.04 ohm).
    Now: 100 kHz value x 1.4 at 10 kHz (x 2.0 at 1 kHz), and below 22 uF the value rises only slowly
    (small parts share the smallest cans). Examples @10 kHz, general purpose: 4.7/25 V 2.93 ohm,
    10/16 V 2.76 ohm, 22/25 V 2.16 ohm, 47/25 V 1.26 ohm, 100/25 V 0.74 ohm. Model values, not datasheet values.
  - ESR plot: Y range follows the bars; limit lines far above are listed as "^ name value" at the top left.
  - Checked: repair of v0.8 data without ESR_fc uses Rp = D / (w Cp) - correct for what v0.8 stored; test added.
Changes in v0.9
  - FIX: v0.8 read the bridge in C-R. When the bridge was in PAR, C-R returned Cp / Rp, so D was inverted
    (D shown = 1/D, e.g. 6.24 instead of 0.16) and tanD/spec was far too high. Readout is Z-theta again
    (independent of SER/PAR); the display is still switched to C-R.
  - On the first capacitor of a session the app checks that the bridge display really shows SERIES values
    (C-R reading compared with Z-theta) and tries the other CIRC codes if not; the working code is saved.
  - Setup -> "Repair data measured with v0.8 (PAR)...": converts old parts with D > 1 back to series values.
  - tanD/spec is information only (mark "i" in the table, plot and report); status OK/WARN/REJECT comes only
    from dC tolerance, ESR vs batch median, ESR vs catalog and the contact check.
  - Batch plot more compact (left titles, legends in the title row, 4 Y ticks). Hover over a bar = small
    tooltip with the values; click on a bar = selects the part in the table and scrolls to it; the selected
    part is outlined white in all three plots.
  - Batch table: smaller font/row height, columns fitted to the numbers, newest part always visible.
Changes in v0.8
  - Bridge display: C-R, series circuit (Cs, Rs). Readout C-R by default; with Z-theta the app measures in Z-theta
    and switches the display back to C-R. After every measurement / sweep / calibration the bridge returns to
    the C frequency (default 100 Hz) in its own continuous trigger, so the front panel shows a live value.
    CIRC 1 = series is assumed - check that the display shows SER; otherwise change "circuit" in hm8118_config.json.
  - Calibration window at every program start (last calibration date shown in it and in the status bar).
  - Quick frequencies: C, D 100 Hz / 1 kHz / 10 kHz; ESR 100 Hz / 1 kHz / 10 kHz / 100 kHz. No 120 Hz texts.
  - Main readout: unit next to the number; 5 digits with trailing zeros kept, limited to the bridge resolution
    (0.01 mOhm, 0.01 pF, D 0.0001).
  - Warning "discharge capacitors" (top bar + once per session before the first measurement).
  - Autosave after every result (autosave/hm8118_autosave.json); restore offered at the next start.
  - Contact check: two readings per frequency, one repeat; disagreement (dC > 1 %, dESR > 5 % and > 2 mOhm)
    -> "unstable reading - contact?" (meter: warning line, batch: WARN + reason). Limits in hm8118_config.json.
  - Batch "Re-measure sel." replaces the selected part in place, ID gets '*' (2 -> 2*), old values kept in session.
  - Sweeps: reference trace (golden part): "Set last as REF", "Clear REF", option "Show reference trace";
    summary shows median Cs / ESR difference vs REF. Frequency axis labelled 20Hz 50Hz 100Hz ... 200kHz.
Changes in v0.7
  - Default test frequencies: C, D @100 Hz, ESR @10 kHz (meter and batch). Existing configs are migrated once.
  - Bridge readout Z-theta by default: all values (Cs, ESR, D, Cp, Rp ...) are computed from |Z| and theta,
    independent of the bridge's series/parallel setting (C-R readout can return Cp/Rp -> wrong, inverted D).
  - C / ESR meter: no "Single f / 2 f" tiles. Two frequency rows with quick buttons
    (C: 100 / 120 / 1k, ESR: 1k / 10k / 100k) and an option "One frequency only".
  - Nominal [uF] starts empty (meter and batch), like Rated V. Batch needs a nominal before measuring.
  - tan delta is compared with the catalog only when C is measured at 100/120 Hz.
  - Batch "Last part": reasons wrapped, one per line.
  - Sweeps: always FAST rate; plot Cs / ESR by default (choice remembered); a new sweep type starts an empty
    plot (earlier traces stay in the report); AC level plot shows a +/-1 % band; X axis log only for frequency.
  - DC bias sweep: waits bias_settle_s (config, default 1.5 s) after each bias step, retries a failed read,
    skips bad points and stops after 3 failures in a row with a message (details in Advanced -> Log).
Changes in v0.6
  - C / ESR meter: default mode "C + ESR (2 f)" = C and tanD @120 Hz, ESR @100 kHz (catalog standard),
    one parameter table with a column per frequency; "Single f" mode keeps the old behaviour.
  - Batch: always in measurement order (table, plot, report).
  - ESR / |Z| shown in plain ohms everywhere.
  - Setup drawer slides over the tabs; Sweep X axis Log / Linear option.
  - Calibration window opens in the middle of the screen.
  - HTML report is saved directly on the Desktop.
  - Plot fix: minor tick labels / offset text no longer black; log Y only for >= 1 decade of data.
