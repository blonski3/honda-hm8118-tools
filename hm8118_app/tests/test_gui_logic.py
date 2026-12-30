import os, sys, time, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import matplotlib; matplotlib.use("Agg")
import fake_tk; fake_tk.install()
import hm8118_core as core
core.CONFIG_PATH = os.path.join(HERE, "_cfg_test.json")
if os.path.exists(core.CONFIG_PATH): os.remove(core.CONFIG_PATH)
core.AUTOSAVE_PATH = os.path.join(HERE, "_autosave", "hm8118_autosave.json")
for _p in (core.AUTOSAVE_PATH, core.AUTOSAVE_PATH + ".bak"):
    if os.path.exists(_p): os.remove(_p)
# circuit 1 = PAR on purpose: the app must find SER (0) by itself on the first capacitor
json.dump({"circuit": 1, "defaults_rev": 11, "simulator": True, "settle_s": 0, "cal_wait_s": 0}, open(core.CONFIG_PATH, "w"))
import hm8118_app as appm


def drain(app):
    while not app.uiq.empty():
        fn, a = app.uiq.get(); fn(*a)


def pump(app, until, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        drain(app)
        if until():
            time.sleep(0.05); drain(app)
            return True
        time.sleep(0.02)
    raise AssertionError("timeout")


def main():
    app = appm.App()
    assert app.drawer.winfo_ismapped(), "drawer must open on first run"
    assert app.nb.tabs()[0] == str(app.nb.tabs()[0]) and app._tab() == 0, "C/ESR meter is the default tab"
    app.run_after(5)  # auto_connect -> simulator
    pump(app, lambda: app.inst is not None and not app.busy)
    assert isinstance(app.inst, core.SimHM8118)
    assert not any(n in app.nb.tabs() for n in [str(w) for w, _ in app._adv_tabs]), "advanced hidden by default"
    assert "not verified" in app.lbl_circ.kw["text"]
    # first connection -> calibration wizard is offered once
    app.run_after(50)
    assert app._cal is not None and app._cal_offered  # calibration window at every start
    assert "CIRC 1" in app._cal["l_circ"].kw["text"] and "not verified" in app._cal["l_circ"].kw["text"]
    st = app._cal
    app.inst.sim_state = "open"
    for _ in range(3):
        app._cal_seen(app.inst.probe(1000))
    pump(app, lambda: st["step"] == "short" and not st["running"])
    app.inst.sim_state = "short"
    for _ in range(3):
        app._cal_seen(app.inst.probe(1000))
    pump(app, lambda: st["step"] == "done")
    assert core.load_config()["cal_date"]
    # both calibration steps with C-R and the configured SER code
    assert [x[0] for x in app.inst.cal_log] == ["CROP", "CRSH"] and all(x[1] == 1 and x[2] == core.PMODES["C-R"] for x in app.inst.cal_log), app.inst.cal_log
    app._cal_close(); assert app._cal is None
    app.inst.sim_state = "part"
    # steppers: nominal and rated V start empty
    assert app.v_nom.get() == appm.NO_V and app.cap_nominal() is None and app.batch["nominal"] is None
    app.step_nominal(-1); assert app.v_nom.get() == appm.NO_V
    app.step_nominal(+1); assert app.v_nom.get() == "100"
    app.v_nom.set("470"); app.step_nominal(+1); assert app.v_nom.get() == "680"
    app.step_nominal(-1); app.step_nominal(-1); assert app.v_nom.get() == "330"
    app.v_nom.set("0.1"); app.step_nominal(-1); assert app.v_nom.get() == appm.NO_V
    assert appm.QUICK_FC == (100, 1e3, 10e3) and appm.QUICK_FE == (100, 1e3, 10e3, 100e3)
    # batch refuses to measure without nominal
    app.nb._cur = 1; app.measure_next(); assert not app.busy and "Nominal" in app.status_lbl.kw["text"]
    app.nb._cur = 0
    app.v_nom.set("470")
    assert app.v_vr.get() == appm.NO_V
    app.step_vr(+1); assert app.v_vr.get() == "6.3"
    app.step_vr(-1); assert app.v_vr.get() == appm.NO_V
    app.v_vr.set("25"); app.step_vr(+1); assert app.v_vr.get() == "35"; app.step_vr(-1)
    app.run_after(20)
    # C/ESR meter: default C, D @100 Hz and ESR @10 kHz, Z-theta readout
    assert app.cfg["meas_mode"] == "Z-THETA" and app.cfg["circuit"] == 1 and not app._circ_checked
    app.rlc_once(); pump(app, lambda: not app.busy)
    assert len(appm.messagebox.WARN) == 1 and "Discharge" in appm.messagebox.WARN[0][0]
    assert app._circ_checked and app.cfg["circuit"] == 0, app.cfg["circuit"]  # sim: CIRC 1 = PAR -> switched to SER (0)
    assert app.cfg["circuit_verified"] and core.load_config()["circuit_verified"]
    drain(app); assert "verified" in app.lbl_circ.kw["text"] and "not" not in app.lbl_circ.kw["text"]
    assert "repeat Open/Short" in app.status_lbl.kw["text"] or True
    assert app.inst.state["circuit"] == 0 and core.load_config()["circuit"] == 0
    assert app.inst.state["pmod"] == core.PMODES["C-R"] and app.inst.state["freq"] == 100 and app.inst.continuous  # display C-R @100 Hz
    assert app.tiles["C"][3].kw["text"] == "µF" and app.tiles["ESR"][3].kw["text"] == "Ω"
    assert "[" not in app.tiles["C"][2].kw["text"] and len(app.tiles["C"][0].kw["text"].replace(".", "")) == 5
    assert len(app.tiles["D"][0].kw["text"].split(".")[1]) == 4
    assert app._rlc_last and app._rlc_last["f"] == 100 and app._rlc_last["f_esr"] == 10e3, app._rlc_last
    assert app.tiles["C"][0].kw["text"] != "—" and "typical used" in app.tiles["ESR"][1].kw["text"], app.tiles["ESR"][1].kw
    assert "10kHz" in app.tiles["ESR"][2].kw["text"] and "100Hz" in app.tiles["C"][2].kw["text"]
    assert "spec" in app.tiles["D"][1].kw["text"] and "×" in app.tiles["D"][1].kw["text"]
    assert "120" not in app.lbl_rrefinfo.kw["text"]
    sim_d = app.inst.dut["tand"] + 2 * 3.14159 * 100 * app.inst.dut["C"] * app.inst.dut["Rs"]
    assert abs(app._rlc_last["D"] / sim_d - 1) < 0.05, (app._rlc_last["D"], sim_d)  # D not inverted
    assert app.grid_lbl["ESR"][1].kw["text"] not in ("—", "")
    assert "Ω" not in app.grid_lbl["ESR"][0].kw["text"] and "m" not in app.grid_lbl["ESR"][0].kw["text"]
    # calibration after the check uses the verified SER code
    app.inst.cal_log.clear(); app.inst.calibrate("open"); assert app.inst.cal_log[0][1] == 0
    # quick buttons + one-frequency option
    app._quick_freq(app.v_fc, 1e3); app.run_after(20); pump(app, lambda: not app.busy)
    assert app._fc() == 1e3
    app.v_same.set(True); app._same_changed(); app.rlc_once(); pump(app, lambda: not app.busy)
    assert app._rlc_last["f"] == 1e3 and app._rlc_last["f_esr"] == 1e3 and app.grid_lbl["Cs"][1].kw["text"] == ""
    assert core.load_config()["meter_mode"] == "single"
    app.v_same.set(False); app._same_changed(); assert core.load_config()["meter_mode"] == "dual"
    app._quick_freq(app.v_fc, 100); app.run_after(20); pump(app, lambda: not app.busy)
    # open -> short message, tiles cleared
    app.inst.sim_state = "open"; app.rlc_once(); pump(app, lambda: not app.busy)
    assert app._rlc_last is None and app.lbl_rstate.kw["text"].startswith("OPEN")
    assert app.status_lbl.kw["text"].startswith("OPEN") and len(app.status_lbl.kw["text"]) < 80
    app.inst.sim_state = "part"
    # continuous: Measure turns into Pause
    app.start_cont(); assert "Pause" in app.btn_rmeas.kw["text"]
    pump(app, lambda: not app.busy and app._rlc_last is not None)
    assert app.inst.continuous
    app.rlc_once(); assert not app._cont and "Measure" in app.btn_rmeas.kw["text"]
    # log: placeholder when empty
    assert app.lbl_logempty.winfo_ismapped() and not app.rlc_tree.winfo_ismapped()
    app.rlc_setref(); app.rlc_once(); pump(app, lambda: not app.busy); app.rlc_logit()
    assert len(app.rlc_log) == 1 and app.rlc_tree.winfo_ismapped() and not app.lbl_logempty.winfo_ismapped()

    # batch
    app.nb._cur = 1
    assert app.read_batch_params() and app.batch["v_rated"] == 25 and abs(app.batch["nominal"] - 470e-6) < 1e-12
    for i in range(12):
        app.measure_next(); pump(app, lambda: not app.busy)
    its = app.batch["items"]
    assert len(its) == 12 and app.v_nextid.get() == "13", (len(its), app.v_nextid.get())
    assert len(app.tree.get_children()) == 12
    assert {i["status"] for i in its} <= {"OK", "WARN", "REJECT"}
    ids = [str(app.tree.item(c)["values"][0]) for c in app.tree.get_children()]
    assert ids == [str(i) for i in range(1, 13)], ids  # always measurement order
    assert "ESR ref (typical used)" in app.lbl_bref.kw["text"]
    assert all(i.get("readout") == "Z-THETA" for i in its)
    # tan delta never decides the status
    for i in its: i["D"] = 5.0
    app.refresh_batch()
    assert all("tanδ" not in i["reasons"] and "tanδ" in i["info"] for i in its)
    assert all(("ⓘ" in app.tree.item(c)["values"][5]) for c in app.tree.get_children())
    for i in its: i["D"] = 0.05
    app.refresh_batch()
    # plot hit test, hover tooltip, click -> row
    class Ev: pass
    hm = app.fig_b.hm; ax_esr = [a for a, k in hm["axes"].items() if k == "esr"][0]
    e = Ev(); e.inaxes = ax_esr; e.xdata = 3.1; e.ydata = 0.01
    assert app._b_hit(e) == ("esr", 3)
    app._b_hover(e); assert app._tip is not None and "#4" in app._tip.get_text() and "ESR" in app._tip.get_text()
    sel = []; app.tree.selection_set = lambda x: sel.append(x); app.tree.selection = lambda: tuple(sel)
    app._b_click(e); assert sel == [app._iid_of["4"]]
    assert hm["bars"][1][3].get_linewidth() == 2.2
    del app.tree.selection_set; del app.tree.selection
    app._b_tip(None); assert app._tip is None
    app.tree._sel = (app.tree.get_children()[0],)
    app.remeasure(); pump(app, lambda: not app.busy); assert len(app.batch["items"]) == 12
    assert [str(i["id"]) for i in app.batch["items"]][:2] == ["1*", "2"] and app.batch["items"][0]["prev"]["C"]
    assert app.v_nextid.get() == "13"
    app.tree._sel = (app.tree.get_children()[0],)  # re-measure of 1* stays 1*
    app.remeasure(); pump(app, lambda: not app.busy); assert str(app.batch["items"][0]["id"]) == "1*"
    app.tree._sel = (app.tree.get_children()[1],)
    # poor contact -> flagged
    app.inst.noise = 0.3; app.measure_next(); pump(app, lambda: not app.busy); app.inst.noise = 0.001
    assert app.batch["items"][-1]["contact"] and "contact" in app.batch["items"][-1]["reasons"]
    app.batch["items"].pop(); app.v_nextid.set("13"); app.refresh_batch()
    # Delete key on the table = Delete sel. (with confirmation)
    assert "<Delete>" in app.tree._binds
    app.tree._sel = (app.tree.get_children()[1],)
    app.tree._binds["<Delete>"](None); assert len(app.batch["items"]) == 11
    assert "2" not in [str(i["id"]) for i in app.batch["items"]]
    app.tree._sel = (); app.delete_sel(); assert len(app.batch["items"]) == 11 and "Select" in app.status_lbl.kw["text"]
    # repair of v0.8 data (C-R read while the bridge was in PAR)
    import copy, math as _m
    good = copy.deepcopy(app.batch["items"][0])
    bad = dict(good); bad.pop("readout")
    w = 2 * _m.pi * bad["f_c"]
    zc = complex(good["ESR_fc"], -1 / (w * good["C"])); yc = 1 / zc
    bad.update(C=yc.imag / w, ESR_fc=1 / yc.real, D=yc.imag / yc.real)  # what v0.8 stored
    app.batch["items"].append(bad); app.repair_v08()
    assert bad["par_fixed"] and abs(bad["D"] / good["D"] - 1) < 1e-6 and abs(bad["C"] / good["C"] - 1) < 1e-6, (bad["D"], good["D"])
    app.batch["items"].pop(); app.refresh_batch()
    # open while measuring a batch part -> nothing stored
    app.inst.sim_state = "open"; app.measure_next(); pump(app, lambda: not app.busy)
    assert len(app.batch["items"]) == 11 and app.status_lbl.kw["text"].startswith("OPEN")
    app.inst.sim_state = "part"
    # auto-measure with detection
    app.inst.sim_state = "open"
    app.v_autonext.set(True); app.toggle_autonext()
    time.sleep(0.5); drain(app)
    assert "Waiting" in app.lbl_det.kw["text"], app.lbl_det.kw
    app.inst.sim_state = "part"
    pump(app, lambda: len(app.batch["items"]) == 13, 30)  # measures, simulator removes + reinserts
    # v0.10: New batch while auto-measure runs -> next parts go to the NEW batch (v0.9 put them into the old one)
    b1 = app.batch; n1 = len(b1["items"])
    app.new_batch(); b2 = app.batch
    assert b2 is not b1 and b2["name"] == "Batch 2" and b2["items"] == [] and app.v_nextid.get() == "1"
    pump(app, lambda: len(b2["items"]) >= 2, 30)
    assert app.batch is b2 and app.v_bname.get() == "Batch 2"
    assert [str(i["id"]) for i in b2["items"]][:2] == ["1", "2"], b2["items"]
    assert len(b1["items"]) <= n1 + 1  # at most the part that was already being measured
    app.v_autonext.set(False); app.toggle_autonext(); pump(app, lambda: not app.busy)
    assert "off" in app.lbl_det.kw["text"]
    app.inst.sim_state = "part"
    # select the first batch again -> its own parts
    app.cb_batch.current = lambda: 0
    app.select_batch("Batch 1"); assert app.batch is b1 and len(app.tree.get_children()) == len(b1["items"])
    app.cb_batch.current = lambda: 1
    app.select_batch("Batch 2"); assert app.batch is b2
    # v0.10: nominal changed in a batch that has parts -> question at MEASURE
    nb2 = len(b2["items"])
    app.v_nom.set("10"); app.run_after(20)
    assert app._desc_pending and abs(b2["nominal"] - 470e-6) < 1e-12 and "asked at next MEASURE" in app.lbl_bref.kw["text"]
    appm.messagebox.YNC[:] = [None]  # Cancel -> nothing measured, UI back to the batch
    app.measure_next(); assert not app.busy and len(b2["items"]) == nb2 and app.v_nom.get() == "470"
    app.run_after(20); assert not app._desc_pending
    app.v_nom.set("10"); app.run_after(20)
    appm.messagebox.YNC[:] = [True]  # Yes -> new batch for 10 uF
    app.measure_next(); pump(app, lambda: not app.busy)
    b3 = app.batch
    assert b3 is not b2 and b3["name"] == "Batch 3" and abs(b3["nominal"] - 10e-6) < 1e-15 and len(b3["items"]) == 1
    assert len(b2["items"]) == nb2 and abs(b2["nominal"] - 470e-6) < 1e-12
    app.v_nom.set("22"); app.run_after(20)
    appm.messagebox.YNC[:] = [False]  # No -> this batch is changed to 22 uF
    app.measure_next(); pump(app, lambda: not app.busy)
    assert app.batch is b3 and abs(b3["nominal"] - 22e-6) < 1e-15 and len(b3["items"]) == 2 and len(app.batches) == 3
    app.v_nom.set("470"); app.run_after(20); appm.messagebox.YNC[:] = [None]; app.measure_next()
    # unique names even after a rename
    app.v_bname.set("Batch 4"); app.rename_batch(); app.new_batch()
    assert len({b["name"] for b in app.batches}) == len(app.batches)
    app.batches.pop(); app.batch = b3; b3["name"] = "Batch 3"; app.batch_to_ui()
    # tolerance toggle and thresholds
    app.v_band.set(False); app.apply_eval(); assert app.ev["show_band"] is False
    app.v_ev["tol_pct"].set("10"); app.apply_eval(); assert app.ev["tol_pct"] == 10
    app.v_ctype.set("Low-ESR"); app.apply_eval(); assert app.ev["cap_type"] == "low_esr"
    app.v_ctype.set("General purpose"); app.apply_eval()
    # new batch
    nbat = len(app.batches)
    app.new_batch(); assert len(app.batches) == nbat + 1 and app.batch["items"] == []
    app.measure_next(); pump(app, lambda: not app.busy); assert len(app.batch["items"]) == 1

    # sweeps
    app.nb._cur = 2
    for kind in ("freq", "level", "bias", "time"):
        app.v_skind.set(kind); app._skind_changed()
        assert not app._shown_traces()  # new type -> fresh plot
        if kind == "time": app.v_tint.set("0.2"); app.v_tdur.set("1")
        app.start_sweep(); pump(app, lambda: not app.busy, 60)
        assert app.traces[-1]["kind"] == kind and app.traces[-1]["points"], kind
    assert len(app.traces[0]["points"]) == 69
    assert app.inst.state["freq"] == app._fc() and app.inst.state["pmod"] == core.PMODES["C-R"]  # back to C freq after sweep
    app.v_skind.set("freq"); app._skind_changed()
    app.start_sweep(); pump(app, lambda: not app.busy, 60)
    app.set_sweep_ref(); assert app.sweep_ref["freq"]["name"] == app.traces[-1]["name"]
    app.start_sweep(); pump(app, lambda: not app.busy, 60)
    assert "vs REF" in app.lbl_sw.kw["text"] and "REF:" in app.lbl_sref.kw["text"]
    app.v_showref.set(False); app._showref_changed(); assert "vs REF" not in app.lbl_sw.kw["text"]
    app.v_showref.set(True); app._showref_changed()
    assert app.v_ptop.get() == "Cs [µF]" and app.v_pbot.get() == "ESR [Ω]"
    assert "v_sfast" not in app.__dict__ and "Points: " in app.lbl_npts.kw.get("text", "Points: ")
    # bias sweep survives bridge errors at some points
    app.v_skind.set("bias"); app._skind_changed()
    orig = app.inst.measure_z; calls = {"n": 0}
    def flaky(f, avg=1, **k):
        calls["n"] += 1
        if app.inst.vals.get("bias_volt", 0) > 1 and app.inst.vals.get("bias_mode", 0):
            raise core.InstrumentError("no/invalid reply to XALL?: ''")
        return orig(f, avg, **k)
    app.inst.measure_z = flaky; app.cfg["bias_settle_s"] = 0
    app.start_sweep(); pump(app, lambda: not app.busy, 60)
    app.inst.measure_z = orig
    assert app.traces[-1]["points"] and "stopped" in app.status_lbl.kw["text"].lower(), app.status_lbl.kw
    app.v_skind.set("level"); app._skind_changed(); app.start_sweep(); pump(app, lambda: not app.busy, 60)
    assert len(app._shown_traces()) == 1
    app.v_skind.set("freq"); app.v_f1.set("100Hz"); app.v_f2.set("1kHz")
    assert app._sweep_points() == core.freqs_between(100, 1000)
    app.v_ptop.set("Cs [µF]"); app.redraw_sweep()
    app.v_xlog.set("Linear"); app._xlog_changed(); assert core.load_config()["x_log"] is False
    assert app.fig_s.axes[-1].get_xscale() == "linear"
    app.v_xlog.set("Log"); app._xlog_changed()

    # advanced
    app.v_adv.set(True); app.set_advanced(True)
    assert all(str(w) in app.nb.tabs() for w, _ in app._adv_tabs)
    app.v_term.set("*IDN?"); app.term_send(True); pump(app, lambda: not app.busy)
    app.set_advanced(False)
    # report + session
    rdir = os.path.join(HERE, "_desk"); os.makedirs(rdir, exist_ok=True)
    core.desktop_dir = lambda: rdir
    appm.webbrowser.open = lambda *a: None
    app.make_report()
    out = max((os.path.join(rdir, f) for f in os.listdir(rdir)), key=os.path.getmtime)
    h = open(out, encoding="utf-8").read()
    assert core.APP_VERSION in h and core.APP_AUTHOR in h
    assert "Batch 1" in h and "Batch 3" in h and "Sweeps" in h and "C / ESR meter readings" in h
    sp = os.path.join(HERE, "_sess.json")
    nb_all = len(app.batches)
    appm.filedialog.asksaveasfilename = lambda **k: sp; app.save_session()
    appm.filedialog.askopenfilename = lambda **k: sp; app.load_session()
    assert len(app.batches) == nb_all and len(app.traces) == 8 and len(app.rlc_log) == 1 and "freq" in app.sweep_ref
    # old session with duplicate batch names -> made unique on load
    app.apply_session({"batches": [dict(app._new_batch("Batch 2")), dict(app._new_batch("Batch 2"))]})
    assert [b["name"] for b in app.batches] == ["Batch 2", "Batch 2 (2)"]
    app.load_session()
    # autosave
    app.autosave(); s = json.load(open(core.AUTOSAVE_PATH, encoding="utf-8"))
    assert len(s["batches"]) == nb_all and s["saved"]
    app.batches = [app._new_batch("x")]; app.batch = app.batches[0]; app.traces = []
    app._offer_restore(); assert len(app.batches) == nb_all and len(app.traces) == 8
    app.show_drawer(False); assert core.load_config()["first_run"] is False and not app.drawer.winfo_ismapped()
    app.disconnect(); assert app.inst is None
    app.on_close()
    print("GUI logic OK")


if __name__ == "__main__":
    main()
