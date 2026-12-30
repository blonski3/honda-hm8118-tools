"""v0.12 GUI logic. Default: fake Tk (no display). With "--real": the real Tk, every window is really built."""
import json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
REAL = "--real" in sys.argv
SHOT = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None
import matplotlib
if not REAL:
    matplotlib.use("Agg")
    import fake_tk; fake_tk.install()
import shutil
import hm8118_core as core, reform_dp832 as reform
TMP = tempfile.mkdtemp()
core.CONFIG_PATH = os.path.join(TMP, "cfg.json"); core.AUTOSAVE_PATH = os.path.join(TMP, "as", "a.json")
reform.CFG_PATH = os.path.join(TMP, "reform.json"); core.desktop_dir = lambda: TMP
shutil.copy(core.REF_PATH, os.path.join(TMP, "ref.json"))
core.Reference.__init__.__defaults__ = (os.path.join(TMP, "ref.json"),)
json.dump({"simulator": True, "cal_wait_s": 0, "defaults_rev": 11, "first_run": False, "theme": os.environ.get("HM_THEME", "dark"), "ui_zoom": float(os.environ.get("HM_ZOOM", 1))}, open(core.CONFIG_PATH, "w"))
import hm8118_app as appm, hm8118_ui as ui
ASK = []; YES = [True]
for m in {id(appm.messagebox): appm.messagebox, id(ui.messagebox): ui.messagebox}.values():
    m.askyesno = m.askokcancel = lambda *x, **k: (ASK.append(x), YES[0])[1]
    m.showwarning = lambda *x, **k: ASK.append(x)


def step(app):
    if REAL:
        app.update()
    else:
        while not app.uiq.empty():
            fn, x = app.uiq.get(); fn(*x)
    time.sleep(0.01)


def pump(app, until, timeout=30):
    t0 = time.time()
    while not until():
        assert time.time() - t0 < timeout, "timeout: " + st(app)
        step(app)
    while not app.uiq.empty(): step(app)  # results are delivered through the GUI queue
    for _ in range(8): step(app)


def text(w): return str(w.cget("text"))
def st(app): return text(app.status_lbl)


def shot(name):
    if SHOT:
        app_ = shot.app
        for _ in range(30): app_.update(); time.sleep(0.02)
        os.system(f"import -window root {SHOT}/{name}.png")


def main():
    app = appm.App(); shot.app = app
    app.report_callback_exception = lambda *e: (_ for _ in ()).throw(e[1])
    if not REAL: app.run_after(5)

    pump(app, lambda: app.inst is not None and not app.busy)
    if REAL:
        pump(app, lambda: app._cal is not None); shot("cal")
    app._cal_close(); app._cal_offered = True
    idle = lambda: not app.busy
    if REAL and SHOT:
        app.v_nom.set("470"); app.v_vr.set("16"); app.rlc_once(); pump(app, idle); app.rlc_logit(); shot("meter")
    # ---- batch with parts, big result, bins
    app.nb.select(1); app.nb._cur = 1
    app.v_nom.set("470"); app.v_vr.set("16")
    for _ in range(8):
        app.measure_next(); pump(app, idle)
    its = app.batch["items"]; assert len(its) == 8 and its[0]["date"]
    assert "ESR" in text(app.lbl_last) and "BIN" in text(app.lbl_last_bin)
    ids = lambda: [str(app.tree.item(x)["values"][0]) for x in app.tree.get_children()]
    # ---- sorting and filter are view only
    app.sort_by("ESR"); o = ids(); assert o == [str(i["id"]) for i in sorted(its, key=lambda i: i["ESR"])]
    app.sort_by("ESR"); assert ids() == o[::-1]
    app.sort_by("ESR"); assert ids() == [str(k) for k in range(1, 9)] == [str(i["id"]) for i in its]
    app.sort_by("bin"); app.sort_by("id"); assert ids() == [str(k) for k in range(1, 9)]
    its[2]["C"] = 100e-6; app.v_onlybad.set(True); app.refresh_batch()
    assert "3" in ids() and len(ids()) == sum(i["status"] != "OK" for i in its) < 8
    app.v_onlybad.set(False); app.refresh_batch(); shot("batch"); app.v_hist.set(True); app.refresh_batch(); assert app.fig_b.hm is None; shot("hist")
    app._b_mark(); app.v_hist.set(False); app.refresh_batch()
    # ---- ESR reference
    n0 = len(app.ref.used_points()); app.add_median_ref(); assert len(app.ref.used_points()) == n0 + 1 and "saved as" in st(app)
    app.add_median_ref(); assert len(app.ref.used_points()) == n0 + 1  # same label: replaced
    app.open_esr_ref(); t = app._eref["tree"]; assert len(t.get_children()) == n0 + 1; shot("esr_ref")
    if REAL: t.selection_set(t.get_children()[-1])
    else: t._sel = (t.get_children()[-1],)
    app._eref["delete"](); assert len(app.ref.used_points()) == n0; app._eref["win"].destroy()
    # ---- profiles
    app.v_theme.set("Light"); app.v_zoom.set("125 %"); app.save_look(); g = core.load_config(); assert g["theme"] == "light" and g["ui_zoom"] == 1.25
    app.v_theme.set("Dark"); app.v_zoom.set("100 %"); app.save_look()
    app.save_profile(); assert "470/16 GP" in app.cfg["profiles"]
    # ---- export
    p = os.path.join(TMP, "e.xlsx")
    ui.filedialog.asksaveasfilename = lambda **k: p
    app.export_dialog(); assert os.path.getsize(p) > 3000 and "Exported 1" in st(app)
    # ---- compare batches
    app.open_compare(); assert "Two batches" in st(app)
    app.new_batch()
    for _ in range(3): app.measure_next(); pump(app, idle)
    app.open_compare(); assert len(app._cmp["tree"].get_children()) == 3; shot("compare"); app._cmp["win"].destroy()
    app.new_batch(); app.v_nom.set(appm.NO_V); app.v_vr.set(appm.NO_V); app.read_batch_params()
    app.v_prof.set("470/16 GP"); app.apply_profile(); assert app.v_nom.get() == "470" and app.batch["v_rated"] == 16
    app.delete_profile(); assert not app.cfg["profiles"]
    # ---- busy message + Esc during a sweep
    app.nb.select(2); app.start_sweep(); assert "Sweep" in app.busy_text() and str(app.btn_stop.cget("state")) == "normal"
    app.rlc_once(); assert "Sweep is running" in st(app)
    for _ in range(4): step(app)
    app.stop_all(); pump(app, idle); assert "stopped" in st(app), st(app)
    assert True and app.op_name is None and str(app.btn_stop.cget("state")) == "disabled"
    shot("sweep")
    app.nb.select(1); app.nb._cur = 1
    # Esc stops auto-measure
    app.v_autonext.set(True); app.toggle_autonext(); assert app.busy
    for _ in range(20): step(app)
    app.stop_all(); pump(app, lambda: not app.busy and not app.v_autonext.get())
    app.stop_all(); assert "Nothing" in st(app)
    # ---- Setup sections
    app.show_drawer(True); shot("setup")
    app.v_par["bias_settle_s"].set("abc"); app.apply_params(); assert "enter a number" in st(app) and app.cfg["bias_settle_s"] == 1.5
    app.v_par["cal_wait_s"].set("1")  # the test config uses 0
    app.v_par["bias_settle_s"].set("2,5"); app.apply_params(); assert core.load_config()["bias_settle_s"] == 2.5
    app.reset_params(); assert app.cfg["bias_settle_s"] == 1.5
    app.v_ins["range"].set("3"); app.v_ins["avg_mode"].set("Average of N"); app.v_ins["avg_n"].set("5"); app.apply_ins(); pump(app, idle)
    assert app.inst.vals["range"] == 3 and app.inst.vals["avg_n"] == 5 and core.load_config()["instrument"]["avg_n"] == 5
    app.v_ins["range"].set("Auto"); app.read_ins(); pump(app, idle); assert app.v_ins["range"].get() == "3"
    app.reset_ins(); pump(app, idle); assert app.inst.vals["range_hold"] == 0 and app.inst.vals["avg_mode"] == 0
    app.ins_memory("save"); pump(app, idle); assert 1 in app.inst.memory_slots
    app.ins_memory("recall"); pump(app, idle); assert "recalled" in st(app)
    app.v_bins[0][0].set("1"); app.apply_bins(); assert app.cfg["bins"][0]["dc"] == 1; app.reset_bins(); assert app.cfg["bins"][0]["dc"] == 5
    app.v_ev["tol_pct"].set("nan"); app.apply_eval(); assert app.ev["tol_pct"] == 20
    app.reset_eval(); app.reset_meas(); pump(app, idle)
    app.v_rfsim.set(True); app.v_rf["hold_min"].set("2"); app.test_rf(); pump(app, lambda: "found" in st(app))
    assert reform.load_cfg()["hold_min"] == 2 and reform.load_cfg()["simulator"]
    app.show_drawer(False)
    # ---- reforming: opens with nominal / rated V of the batch, runs on the simulator
    r = app.open_reform(); assert r.v_c.get() == "470" and r.v_r.get() == r.v_t.get() == "16"
    assert app.open_reform() is r
    r.v_t.set("40"); r.start(); assert not r.running and "max 30 V" in text(r.lbl)
    r.v_t.set("20"); r.start(); assert not r.running and "rated" in text(r.lbl)
    r.v_t.set("3"); YES[0] = False; r.start(); assert not r.running; YES[0] = True
    r.start(); assert r.running; pump(app, lambda: not r.running)
    assert "Finished" in text(r.lbl) and app._after_reform and any("CHARGED" in str(x) for x in ASK[-1:]), text(r.lbl)
    shot("reform")
    assert any(f.startswith("reform_470uF_3V") for f in os.listdir(TMP))
    # the next measurement is blocked until the discharge is confirmed
    n = len(app.batch["items"]); YES[0] = False; r.measure(); pump(app, idle)
    assert len(app.batch["items"]) == n and "discharge" in st(app) and app._after_reform
    YES[0] = True; r.measure(); pump(app, idle)
    assert len(app.batch["items"]) == n + 1, (st(app), app.v_nextid.get())
    assert app.batch["items"][-1]["note"] == "reformed" and not app._after_reform
    # stop and close while running
    r.v_t.set("16"); r.start()
    for _ in range(30): step(app)
    app.stop_all(); pump(app, lambda: not r.running); assert "Stopped" in text(r.lbl)
    r.start()
    for _ in range(30): step(app)
    r.close(); assert not r.running and r.win is None
    for _ in range(10): step(app)
    assert app._after_reform
    # ---- shortcuts, sound, report, files that are not sessions
    app.show_shortcuts().destroy(); app.v_sound.set(True); app._sound_changed(); assert core.load_config()["sound"]
    appm.webbrowser.open = lambda *x: None; app.make_report(); assert "Report saved" in st(app)
    bad = os.path.join(TMP, "bad.json"); open(bad, "w").write("[1]")
    appm.filedialog.askopenfilename = lambda **k: bad; nb = len(app.batches); app.load_session()
    assert "not an HM8118 session" in st(app) and len(app.batches) == nb
    if REAL:
        for k in ("<Escape>", "<F1>", "<Control-s>", "<Control-n>", "<Control-r>"): assert app.bind(k), k
    app.on_close()
    if REAL: assert "x" in core.load_config()["window"]["geometry"]
    print("GUI v0.12 OK", "(real Tk)" if REAL else "(fake Tk)")


if __name__ == "__main__":
    main()
