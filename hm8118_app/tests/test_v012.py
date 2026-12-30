"""v0.11 / v0.12 core functions: ESR ref, statistics, bins, export, fit, HM8118 settings (simulator)."""
import csv, json, math, os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import matplotlib; matplotlib.use("Agg")
from matplotlib.figure import Figure
import hm8118_core as c, hm8118_analysis as a
TMP = tempfile.mkdtemp()
CFG = dict(json.loads(json.dumps(c.DEFAULT_CONFIG)), settle_s=0, cal_wait_s=0)


def items(n=20, nom=470e-6):
    return [{"id": i + 1, "C": nom * (1 + 0.01 * (i - n / 2)), "D": 0.05, "ESR": 0.2 + 0.01 * i, "f_c": 100, "f_esr": 1e4,
             "note": "=1+1" if i == 0 else ""} for i in range(n)]


def batch(name="B", **k):
    return dict({"name": name, "nominal": 470e-6, "v_rated": 16, "f_c": 100, "f_esr": 1e4, "items": items()}, **k)


def test_esr_ref():
    r = c.Reference()
    assert len(r.used_points()) == 12
    v, s = r.esr_ref(220e-6, 16, 1e4); assert s == "used" and abs(v - 0.33112) < 1e-9
    v, _ = r.esr_ref(47e-6, 25, 1e4); assert abs(v - math.exp((5 * math.log(.96) + 36 * math.log(1.1845)) / 41)) < 1e-9
    v, s = r.esr_ref(330e-6, 16, 1e4); assert s == "used" and 0.15 < v < 0.45, v
    lo = [r.esr_ref(x * 1e-6, 25, 1e4)[0] for x in (10, 33, 150, 680)]; assert lo == sorted(lo, reverse=True)
    v2, _ = r.esr_ref(220e-6, 16, 1e5); assert abs(0.33112 / v2 - 1.4) < 1e-6  # same shape over f as the model
    v3, _ = r.esr_ref(220e-6, 16, 1e4, "low_esr"); assert abs(v3 - 0.33112 / 3) < 1e-6
    assert r.esr_ref(10e-6, 400, 1e4)[1] == "new" and r.esr_ref(1e-2, 25, 1e4)[1] == "new"  # no extrapolation
    assert r.esr_ref(None, 25, 1e4)[0] is None and r.esr_ref(1e-4, None, 1e4)[0] is None


def test_add_point():
    p = os.path.join(TMP, "ref.json"); shutil.copy(c.REF_PATH, p); r = c.Reference(p)
    r.add_used_point(330e-6, 35, 0.123456, 7, "X"); r.add_used_point(330e-6, 35, 0.2, 9, "X")
    q = c.Reference(p); assert len(q.used_points()) == 13 and q.esr_ref(330e-6, 35, 1e4) == (0.2, "used")
    # a new version unpacked over the folder replaces esr_reference.json: own points stay
    shutil.copy(c.REF_PATH, p); assert len(c.Reference(p).used_points()) == 13
    q.remove_used_point(12); q.remove_used_point(0); z = c.Reference(p)
    assert len(z.used_points()) == 11 and z.used_points()[0]["C_uF"] == 10


def test_migration():
    old = c.CONFIG_PATH; c.CONFIG_PATH = os.path.join(TMP, "cfg.json")
    try:
        json.dump({"defaults_rev": 10, "circuit": 1, "eval": {"esr_cat_warn": 1.0, "esr_cat_reject": 2.0, "tol_pct": 15}}, open(c.CONFIG_PATH, "w"))
        g = c.load_config(); assert g["eval"]["esr_cat_warn"] == 1.5 and g["eval"]["esr_cat_reject"] == 2.5 and g["eval"]["tol_pct"] == 15 and g["circuit"] == 0
        json.dump({"defaults_rev": 10, "circuit": 1, "circuit_verified": True}, open(c.CONFIG_PATH, "w")); assert c.load_config()["circuit"] == 1
    finally:
        c.CONFIG_PATH = old


def test_stats_bins_hist():
    ev = c.DEFAULT_CONFIG["eval"]; b = batch(); s = c.evaluate(b["items"], b, ev, c.Reference())
    st = a.batch_stats(b["items"], ev)
    assert st["C"]["n"] == 20 and abs(st["ESR"]["median"] - 0.295) < 1e-9 and st["cpk"] > 0
    assert a.batch_stats([], ev)["C"]["n"] == 0 and a.batch_stats(b["items"][:3], ev)["cpk"] is None
    bn = c.DEFAULT_CONFIG["bins"]
    assert [a.bin_of({"dev": d, "esr_cat": e}, bn) for d, e in ((1, .9), (-8, .9), (1, 2.0), (30, .5), (1, 9))] == ["BIN1", "BIN2", "BIN3", "BIN4", "BIN4"]
    assert a.bin_of({"dev": float("nan"), "esr_cat": 1}, bn) == "—"
    f = Figure()
    for its in (b["items"], b["items"][:1], []):
        a.draw_histogram(f, its, s, ev); f.canvas.draw()
    assert f.hm is None


def test_fit():
    rs, cc, l = 0.12, 470e-6, 18e-9
    pts = [dict(c.params_from_z(complex(rs, 2 * math.pi * f * l - 1 / (2 * math.pi * f * cc)), f), x=f) for f in c.HM_FREQS]
    r = a.fit_rlc(pts); assert abs(r["Rs"] / rs - 1) < 1e-6 and abs(r["C"] / cc - 1) < 1e-6 and abs(r["L"] / l - 1) < 1e-6 and r["err_pct"] < 1e-3
    low = [p for p in pts if p["f"] <= 1000]; r = a.fit_rlc(low); assert r["L"] is None and abs(r["C"] / cc - 1) < 0.01
    assert a.fit_rlc(pts[:3]) is None
    assert "Fit Rs-C-ESL" in c.sweep_summary({"kind": "freq", "points": pts, "name": "x"})


def test_compare():
    x, y = batch("a"), batch("b"); y["items"] = [dict(i, id=f"{i['id']}*", C=i["C"] * 1.1, ESR=i["ESR"] / 2) for i in y["items"][:5]]
    r = a.compare_batches(x, y); assert len(r) == 5 and abs(r[0]["dC"] - 10) < 1e-6 and abs(r[0]["dESR"] + 50) < 1e-6 and r[0]["id"] == "1"


def test_export():
    from openpyxl import load_workbook
    ev = c.DEFAULT_CONFIG["eval"]; ref = c.Reference()
    tr = {"name": "f/1", "kind": "freq", "points": [dict(c.params_from_z(complex(.1, -3), 100), x=100)]}
    t = [a.batch_table(batch("A:1"), ev, ref, CFG), a.batch_table(batch("A?1", nominal=None), ev, ref, CFG), a.sweep_table(tr, CFG)]
    p = os.path.join(TMP, "x.xlsx"); a.export(p, t); wb = load_workbook(p)
    assert wb.sheetnames == ["A_1", "A_1 2", "f_1"]
    ws = wb["A_1"]; col = {x.value: x.column for x in ws[14]}
    assert ws.cell(15, col["ID"]).value == 1 and isinstance(ws.cell(15, col["ESR [ohm]"]).value, float)
    n = ws.cell(15, col["Note"]); assert n.value == "=1+1" and n.data_type == "s"  # text, not a formula
    p = os.path.join(TMP, "x.csv"); a.export(p, t[:1])
    rows = list(csv.reader(open(p, encoding="utf-8-sig"), delimiter=";")); assert rows[13][0] == "ID" and len(rows) == 34, rows[:15]


def test_instrument_settings():
    cfg = json.loads(json.dumps(CFG)); s = c.SimHM8118(cfg); sent = []; s.log = sent.append
    s.apply_setup(); assert not any(x.split()[1][:4] in ("RNGH", "RNGE", "AVGM", "NAVG", "$STL") for x in sent)  # defaults: nothing sent
    cfg["instrument"] = {"range": 3, "avg_mode": 1, "avg_n": 8, "delay": 50, "cst_v": 1}
    s.apply_instrument(force=True)
    for x in ("> RNGH 1", "> RNGE 3", "> AVGM 1", "> NAVG 8", "> $STL 50", "> CONV 1"):
        assert x in sent, x
    assert sent.index("> RNGH 1") < sent.index("> RNGE 3")
    assert s.read_instrument() == cfg["instrument"]
    assert abs(c.instrument_time(cfg) - (8 * 0.125 + 0.05)) < 1e-9
    s.memory("save", 2); s.write("RNGE 5"); s.set_bias(2); s.memory("recall", 2)
    assert s.vals["range"] == 3 and s.vals["bias_mode"] == 0
    try:
        s.memory("save", 10); assert False
    except c.InstrumentError:
        pass


def test_bias_needs_constant_voltage():
    """Manual: VBIA is an error without CST V. The app switches it on for the sweep and back afterwards."""
    s = c.SimHM8118(json.loads(json.dumps(CFG))); s.apply_setup(); sent = []; s.log = sent.append
    s.set_bias(2); assert sent.index("> CONV 1") < sent.index("> BIAS 1") and s.vals["cst_v"] == 1
    s.set_bias(3); s.set_bias(0); assert s.vals["cst_v"] == 0 and s.vals["bias_mode"] == 0


def test_user_errors():
    raw = c.InstrumentError("no/invalid reply to XALL?: ''")
    assert "XALL" not in c.user_error(raw) and "cable" in c.user_error(raw)
    for e in (raw, c.NoDut("open", 2.6e9, 100), ValueError("x"), PermissionError("y"), c.InstrumentError("no port")):
        t = c.user_error(e); assert 5 < len(t) <= 110 and "Error" not in t, t


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("PASS", k)
