import math, os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib; matplotlib.use("Agg")
from matplotlib.figure import Figure
import hm8118_core as c

CFG = dict(c.DEFAULT_CONFIG, settle_s=0, cal_wait_s=0)


def test_parse():
    assert abs(c.parse_si("470u") - 470e-6) < 1e-12
    assert c.parse_si("1k") == 1000 and c.parse_si("100 kHz") == 1e5 and c.parse_si("2,2") == 2.2
    assert c.parse_list("0.1, 0.5;1 1.5") == [0.1, 0.5, 1, 1.5]
    assert len(c.parse_list("1:100:3")) == 3
    assert abs(c.parse_uF("470") - 470e-6) < 1e-15 and abs(c.parse_uF("2,2") - 2.2e-6) < 1e-15
    assert abs(c.parse_uF("2.2m") - 2.2e-3) < 1e-15 and abs(c.parse_uF("100 µF") - 1e-4) < 1e-15
    assert c.fmt_uF(470.123e-6) == "470.12 µF" and c.fmt_uF(float("nan")) == "—"
    assert c.fmt_uF(83.18e-6) == "83.180 µF" and c.fmt_uF(1000e-6) == "1000.0 µF"  # trailing zeros kept
    assert c.fmt_ohm(0.045231) == "0.04523 Ω" and c.fmt_ohm(3.3914, unit=False) == "3.3914"
    assert c.fmt_ohm(0.1234, unit=False) == "0.12340" and c.fmt_ohm(0.0012, unit=False) == "0.00120"  # max 0.01 mOhm
    assert c.fmt_D(0.05) == "0.0500" and c.fmt_fixed(9.99996, 5, 4) == "10.000"
    assert c.fmt_ohm(1591.5) == "1591.5 Ω" and c.fmt_ohm(2.6e9).endswith("GΩ") and c.fmt_ohm(None) == "—"


def test_steps():
    assert c.step_list(470, c.E6_UF, +1) == 680 and c.step_list(470, c.E6_UF, -1) == 330
    assert c.step_list(500, c.E6_UF, -1) == 470 and c.step_list(None, c.VR_STEPS, +1) == 6.3
    assert c.step_list(25, c.VR_STEPS, +1) == 35 and c.step_list(450, c.VR_STEPS, +1) == 450


def test_freqs():
    assert len(c.HM_FREQS) == 69 and c.snap_freq(118) == 120 and c.snap_freq(99e3) == 100e3
    assert c.freqs_between(100, 1000)[0] == 100 and c.freqs_between(100, 1000)[-1] == 1000
    assert len(c.freqs_between(20, 200e3)) == 69


def test_zparams():
    f, C, R = 120, 470e-6, 0.3
    z = complex(R, -1 / (2 * math.pi * f * C))
    p = c.params_from_z(z, f)
    assert abs(p["Cs"] / C - 1) < 1e-9 and abs(p["ESR"] - R) < 1e-9
    D = p["D"]
    assert abs(p["Cp"] - C / (1 + D * D)) / C < 1e-9
    assert abs(p["Rp"] - R * (1 + 1 / D ** 2)) / p["Rp"] < 1e-9


def test_reference():
    r = c.Reference()
    assert r.tan_delta(470e-6, 16) == 0.20 and r.tan_delta(470e-6, 100) == 0.08
    assert abs(r.tan_delta(10000e-6, 6.3) - 0.46) < 1e-9 and r.tan_delta(470e-6, 12) == 0.20
    assert r.tan_delta(470e-6, None) is None
    lo = r.esr_100k(1000e-6, 25, "low_esr"); gp = r.esr_100k(1000e-6, 25, "general")
    assert 0.02 < lo < 0.06 and abs(gp / lo - 3.0) < 1e-9
    assert r.esr_100k(100e-6, 16, "low_esr") > r.esr_100k(1000e-6, 16, "low_esr")
    e120 = r.esr_max(470e-6, 25, 120); e1k = r.esr_max(470e-6, 25, 1000); e100k = r.esr_max(470e-6, 25, 100e3)
    assert e120 >= e1k >= e100k > 0
    assert r.esr_max(470e-6, None, 100e3) is None


def test_reference_v010_10khz():
    """v0.10: ESR limit @10 kHz = 100 kHz value x 1.4 (not a log-f mix with the 120 Hz tan-delta value);
    small parts (< 22 uF) flatten. The author's used-part medians must lie below the new-part limit."""
    r = c.Reference()
    medians = {(4.7e-6, 25): 1.34, (10e-6, 16): 1.57, (22e-6, 25): 1.82, (33e-6, 25): 0.84,
               (47e-6, 25): 0.96, (100e-6, 25): 0.505}
    for (cn, v), m in medians.items():
        e = r.esr_max(cn, v, 1e4)
        assert 0.35 < m / e < 0.95, (cn, v, e, m / e)
    assert r.esr_max(10e-6, 16, 1e4) < 3.5 and r.esr_max(4.7e-6, 25, 1e4) < 3.5  # v0.9: 6.24 / 10.04 ohm
    assert abs(r.esr_max(47e-6, 25, 1e4) / r.esr_max(47e-6, 25, 1e5) - 1.4) < 1e-9
    assert r.esr_100k(4.7e-6, 25) < r.esr_100k(4.7e-6, 25) * 1.0001 and r.esr_100k(4.7e-6, 25) > r.esr_100k(22e-6, 25)
    assert r.esr_max(47e-6, 25, 120) > r.esr_max(47e-6, 25, 1000) > r.esr_max(47e-6, 25, 1e4)
    assert abs(r.freq_factor(1000) - 2.0) < 1e-9 and abs(r.freq_factor(2e5) - 1.0) < 1e-9


def test_colors():
    cols = c.sev_colors([1, 10, 25, 40, None], 5, 20)
    assert cols[0] == c.SEV_GOOD and cols[3] == c.SEV_OUT[1] and cols[4] == c.SEV_NA
    assert cols[2] not in (cols[3], c.SEV_GOOD)
    assert c.sev_colors([30], 5, 20)[0] == c.SEV_OUT[1]  # the worst one is always red


def test_sim_modes_and_validation():
    for mode in ("C-R", "Z-THETA"):
        sim = c.SimHM8118(dict(CFG, meas_mode=mode, circuit=0)); sim.apply_setup()  # 0 = SER
        p = sim.measure_z(120)
        assert abs(p["Cs"] / sim.dut["C"] - 1) < 0.02, (mode, p["Cs"], sim.dut["C"])
        assert p["state"] == "part"
    sim = c.SimHM8118(CFG); sim.apply_setup()
    sim.sim_state = "open"
    try:
        sim.measure_z(10e3); raise AssertionError("open not detected")
    except c.NoDut as e:
        assert e.kind == "open" and str(e).startswith("OPEN") and len(str(e)) < 80 and "connect the capacitor" in str(e), str(e)
    assert sim.probe(1000)["state"] == "open"
    sim.sim_state = "short"
    try:
        sim.measure_z(1000); raise AssertionError("short not detected")
    except c.NoDut as e:
        assert e.kind == "short"
    sim.sim_state = "part"
    # continuous read path (no STRT) and trigger state
    sent = []
    sim.log = sent.append
    sim.measure_z(1000, live=True)
    assert sim.continuous and not any(s == "> STRT" for s in sent), sent
    sent.clear(); sim.measure_z(1000)
    assert not sim.continuous and "> STRT" in sent and "> *WAI" in sent, sent
    sim.calibrate("open")


def test_calibration_in_series():
    """v0.10: OPEN / SHORT always with C-R and the SER circuit code, even if the bridge was left in another state."""
    sim = c.SimHM8118(dict(CFG, circuit=0)); sim.apply_setup()
    sim.write("CIRC 1"); sim.state["circuit"] = 0  # bridge changed behind the app's back
    sim.write("PMOD 6"); sim.state["pmod"] = 6
    sim.calibrate("open"); sim.calibrate("short")
    assert sim.cal_log == [("CROP", 0, c.PMODES["C-R"]), ("CRSH", 0, c.PMODES["C-R"])], sim.cal_log
    sent = []; sim.log = sent.append; sim.apply_setup()
    assert "> CIRC 0" in sent, sent  # SER sent at every connect / setup


def run_batch(n=20):
    sim = c.SimHM8118(CFG)
    sim.apply_setup()
    b = {"name": "t", "nominal": 470e-6, "v_rated": 25, "f_c": 120, "f_esr": 100e3, "items": []}
    for i in range(n):
        sim.new_dut(b["nominal"])
        pc = sim.measure_z(120); pe = sim.measure_z(100e3)
        b["items"].append({"id": i + 1, "C": pc["Cs"], "D": pc["D"], "ESR": pe["ESR"], "Z_esr": pe["Z"], "f_esr": 100e3})
    return b


def test_evaluate_and_plots():
    b = run_batch()
    ev = c.DEFAULT_CONFIG["eval"]
    s = c.evaluate(b["items"], b, ev, c.Reference())
    assert s["n"] == 20 and s["ok"] + s["warn"] + s["reject"] == 20 and s["reject"] >= 1
    assert s["esr_max"] and all(i["esr_cat"] is not None for i in b["items"])
    worst = max(b["items"], key=lambda i: i["score"])
    assert worst["status"] == "REJECT"
    fig = Figure(); c.draw_batch(fig, b["items"], s, ev, True); c.draw_batch(fig, [], {}, ev)
    c.draw_batch(fig, b["items"][:1], c.evaluate(b["items"][:1], b, ev, c.Reference()), ev)
    lo, hi = fig.axes[-1].get_xlim(); assert hi - lo >= 2.9, (lo, hi)  # at least 3 slots
    s2 = c.evaluate(b["items"], dict(b, v_rated=None), ev, c.Reference())
    assert s2["tan_delta_spec"] is None and s2["esr_max"] is None
    c.draw_batch(fig, b["items"], s2, dict(ev, show_band=False), False)


def test_esr_axis_follows_bars():
    """Reference lines far above the bars must not squash them: Y range from the bars, '↑' note for the rest."""
    ev = c.DEFAULT_CONFIG["eval"]
    its = [{"id": i + 1, "C": 4.7e-6, "D": 0.05, "ESR": 1.2 + 0.05 * i, "f_esr": 1e4, "f_c": 100} for i in range(10)]
    b = {"nominal": 4.7e-6, "v_rated": 25, "f_c": 100, "f_esr": 1e4}
    s = c.evaluate(its, b, ev, c.Reference())
    s["esr_ref"], s["esr_ref_src"] = 10.0, "new"  # far above the bars
    fig = Figure(); c.draw_batch(fig, its, s, ev)
    a2 = [a for a, k in fig.hm["axes"].items() if k == "esr"][0]
    assert a2.get_ylim()[1] < 3.0, a2.get_ylim()
    notes = [t.get_text() for t in a2.texts]
    assert any(t.startswith("↑ new-part limit") for t in notes) and any("2.5× new-part limit" in t for t in notes), notes


def test_sweeps_and_report():
    sim = c.SimHM8118(CFG); sim.apply_setup()
    tr = {"name": "f", "kind": "freq", "points": []}
    for f in c.HM_FREQS:
        p = sim.measure_z(f); p["x"] = f; tr["points"].append(p)
    m = c.sweep_analysis(tr["points"])
    assert m and 10e3 < m[0]["x"] < 200e3, m
    assert "SRF" in c.sweep_summary(tr) and "µF" in c.sweep_summary(tr)
    tl = {"name": "lvl", "kind": "level", "points": []}
    for v in (0.1, 0.5, 1.0):
        sim.set_level(v); p = sim.measure_z(1000); p["x"] = v; tl["points"].append(p)
    fig = Figure(); c.draw_sweep(fig, [tr], "|Z| [Ω]", "θ [°]"); c.draw_sweep(fig, [], "Cs [µF]", "ESR [Ω]")
    assert fig.axes[-1].get_xscale() == "linear"
    c.draw_sweep(fig, [tr], "|Z| [Ω]", "θ [°]", x_log=True); assert fig.axes[-1].get_xscale() == "log"
    c.draw_sweep(fig, [tr], "|Z| [Ω]", "θ [°]", x_log=False); assert fig.axes[-1].get_xscale() == "linear"
    pts3 = [sim.measure_z(1000) for _ in range(3)]
    narrow = {"name": "n", "kind": "time", "points": [dict(p, x=i) for i, p in enumerate(pts3)]}
    c.draw_sweep(fig, [narrow], "Cs [µF]", "|Z| [Ω]"); assert fig.axes[1].get_yscale() == "linear"  # < 1 decade -> linear
    c.draw_sweep(fig, [tl], "Cs [µF]", "D")
    b = run_batch(8)
    sess = {"idn": sim.idn, "eval": c.DEFAULT_CONFIG["eval"], "batches": [b], "traces": [tr, tl], "cal_date": "2026-12-22 10:00",
            "rlc": [{"t": "12:00", "f": 1000, "C": 4.7e-4, "ESR": 0.05, "D": 0.1, "Z": 0.4, "theta": -80.0},
                    {"t": "12:01", "mode": "C-D", "f": 1000, "a": "C = 1 µF", "b": "D = 0.01"}]}
    sess = json.loads(json.dumps(sess))
    h = c.build_report(sess, c.Reference())
    assert h.startswith("<!DOCTYPE html>") and "data:image/png;base64" in h and "REJECT" in h and "typical used" in h and "Print list" in h and "Statistics" in h
    assert "small_c_floor" not in h and "small parts" in h.lower() or "Small parts" in h
    out = os.path.join(os.path.dirname(__file__), "_report_test.html")
    open(out, "w", encoding="utf-8").write(h)


def test_no_nominal_and_tand_freq():
    b = run_batch(4); ev = c.DEFAULT_CONFIG["eval"]
    s = c.evaluate(b["items"], dict(b, nominal=None), ev, c.Reference())
    assert s["tan_delta_spec"] is None and all(math.isnan(i["dev"]) for i in b["items"])
    s = c.evaluate(b["items"], dict(b, f_c=1000), ev, c.Reference())
    assert s["tan_delta_spec"] is None and s["esr_max"]
    assert c.tand_freq_ok(100) and c.tand_freq_ok(120) and not c.tand_freq_ok(1000)
    fig = Figure(); c.draw_batch(fig, b["items"], c.evaluate(b["items"], dict(b, nominal=None), ev, c.Reference()), ev)
    cfg = c.load_config(); assert cfg["defaults_rev"] >= 10


def test_level_band():
    sim = c.SimHM8118(CFG); sim.apply_setup()
    tl = {"name": "lvl", "kind": "level", "points": []}
    for v in (0.1, 0.5, 1.0):
        sim.set_level(v); p = sim.measure_z(1000); p["x"] = v; tl["points"].append(p)
    fig = Figure(); c.draw_sweep(fig, [tl], "Cs [µF]", "ESR [Ω]", band_pct=1.0, xkind="level")
    assert any("±1" in t.get_text() for t in fig.axes[0].get_legend().get_texts()) if fig.axes[0].get_legend() else True
    assert fig.axes[1].get_xlabel() == "AC level [V]"


def test_modes():
    sim = c.SimHM8118(CFG)
    a, b = sim.measure_mode("C-D", 120)
    assert 1e-4 < a < 1e-3 and 0 < b < 1


def test_contact_park_ref():
    sim = c.SimHM8118(CFG); sim.apply_setup()
    p, issue = sim.stable_measure(100)
    assert issue is None and p["state"] == "part"
    sim.noise = 0.3
    p, issue = sim.stable_measure(100)
    assert issue and "Δ" in issue, issue
    sim.noise = 0.001
    assert c.contact_issue({"Cs": 1e-4, "ESR": 0.010}, {"Cs": 1e-4, "ESR": 0.011}, CFG) is None  # 1 mOhm < abs limit
    sent = []; sim.log = sent.append
    sim.measure_z(10e3); sim.park(100)
    assert sim.state["pmod"] == c.PMODES["C-R"] and sim.state["freq"] == 100 and sim.continuous
    assert "> FREQ 100" in sent and "> MMOD 0" in sent, sent
    tr = {"name": "a", "kind": "freq", "points": []}; rf = {"name": "ref", "kind": "freq", "points": []}
    for f in c.HM_FREQS[:30]:
        p = sim.measure_z(f); p["x"] = f; rf["points"].append(p)
        q = dict(p, Cs=p["Cs"] * 0.9, ESR=p["ESR"] * 1.5); tr["points"].append(q)
    lines = c.ref_compare(tr, rf)
    assert "Cs vs REF: -10.0 %" in lines[0] and "+50.0 %" in lines[1], lines
    fig = Figure(); c.draw_sweep(fig, [tr], "Cs [µF]", "ESR [Ω]", xkind="freq", ref=rf)
    labs = [t.get_text() for t in fig.axes[1].get_xticklabels()]
    assert "100Hz" in labs and "1kHz" in labs, labs
    assert "REF: ref" in [t.get_text() for t in fig.axes[0].get_legend().get_texts()]
    assert "vs REF" in c.sweep_summary(tr, rf)
    b = run_batch(3); b["items"][0]["contact"] = "ΔC 3.0 %"
    c.evaluate(b["items"], b, c.DEFAULT_CONFIG["eval"], c.Reference())
    assert "contact" in b["items"][0]["reasons"] and b["items"][0]["status"] != "OK"


def test_verify_series_and_repair():
    sim = c.SimHM8118(dict(CFG, circuit=1)); sim.apply_setup()
    p = sim.measure_z(100)  # Z-theta readout
    a, b = sim.measure_mode("C-R", 100)
    assert b > 5 * p["ESR"], (b, p["ESR"])  # CIRC 1 in the simulator = PAR -> Rp, not ESR
    assert sim.verify_series(100, p) == 0
    it = {"C": 79.194e-6, "D": 6.2414, "ESR": 2.0058, "Z_esr": 12.189, "theta_esr": -80.0, "f_c": 100.0, "f_esr": 1e4}
    assert c.needs_par_fix(it) and c.repair_parallel_item(it)
    assert abs(it["D"] - 1 / 6.2414) < 1e-3 and 81e-6 < it["C"] < 81.5e-6 and 1.9 < it["ESR"] < 2.0, it
    assert not c.repair_parallel_item(it)
    b = run_batch(6); ev = c.DEFAULT_CONFIG["eval"]
    for i in b["items"]: i["D"] = 3.0
    s = c.evaluate(b["items"], b, ev, c.Reference())
    assert all("tanδ" in i["info"] and "tanδ" not in i["reasons"] for i in b["items"])
    assert "ⓘ" in c.reasons_text(b["items"][0])
    fig = Figure(); c.draw_batch(fig, b["items"], s, ev)
    assert fig.hm and len(fig.hm["bars"]) == 3 and set(fig.hm["axes"].values()) == {"dev", "esr", "tan"}


def test_repair_fallback_without_esr_fc():
    """Item without ESR_fc: v0.8 stored D = w Cp Rp (series formula on parallel values) -> Rp = D / (w Cp)."""
    f, Cs, R = 100.0, 10e-6, 3.0
    w = 2 * math.pi * f
    y = 1 / complex(R, -1 / (w * Cs))
    cp, rp = y.imag / w, 1 / y.real                  # what the bridge returned in C-R PAR
    it = {"C": cp, "D": w * cp * rp, "ESR": rp, "f_c": f, "f_esr": f}   # what v0.8 stored
    assert it["D"] > 1 and c.repair_parallel_item(it)
    assert abs(it["C"] / Cs - 1) < 1e-9 and abs(it["D"] / (R * w * Cs) - 1) < 1e-9 and abs(it["ESR"] - R) < 1e-9, it


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v(); print("PASS", k)
