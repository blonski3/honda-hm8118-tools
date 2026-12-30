"""HM8118 analysis (v0.12): batch statistics, histogram, bins, batch comparison, Rs-C-ESL fit, CSV / XLSX export.
GUI-independent."""
import csv, datetime, math, statistics

import hm8118_core as core


def _fin(v):
    return isinstance(v, (int, float)) and math.isfinite(v)


# ---------------------------------------------------------------- statistics
def describe(vals):
    v = [x for x in vals if _fin(x)]
    if not v:
        return {"n": 0, "min": None, "max": None, "median": None, "mean": None, "std": None}
    return {"n": len(v), "min": min(v), "max": max(v), "median": statistics.median(v), "mean": statistics.mean(v),
            "std": statistics.stdev(v) if len(v) > 1 else None}


def batch_stats(items, ev):
    """C, ESR and ΔC statistics (sample standard deviation). Cpk of ΔC against ± tolerance, from 5 parts."""
    dev = describe([i.get("dev") for i in items])
    cpk = None
    if dev["n"] >= 5 and dev["std"] and ev.get("tol_pct"):
        cpk = (ev["tol_pct"] - abs(dev["mean"])) / (3 * dev["std"])
    return {"C": describe([i.get("C") for i in items]), "ESR": describe([i.get("ESR") for i in items]), "dev": dev, "cpk": cpk}


def draw_histogram(fig, items, summary, ev, pal=core.DARK):
    """Histograms of ΔC (or C) and ESR."""
    fig.clear()
    fig.hm = None  # no bar hit test in this view
    if not items:
        core.draw_batch(fig, items, summary, ev, pal=pal)
        return
    a1, a2 = fig.subplots(1, 2)
    dev = [i["dev"] for i in items if _fin(i.get("dev"))]
    esr = [i["ESR"] for i in items if _fin(i.get("ESR"))]
    cs = [i["C"] * 1e6 for i in items if _fin(i.get("C"))]
    n = max(5, min(20, int(round(1 + 3.3 * math.log10(len(items))))))
    for ax, v, lab in ((a1, dev or cs, "ΔC [%]" if dev else "C [µF]"), (a2, esr, "ESR [Ω]")):
        if v:
            ax.hist(v, bins=n, color=pal["accent"], edgecolor=pal["fg"], linewidth=0.4)
            ax.axvline(statistics.median(v), color=pal["fg"], lw=1.4, label="median")
        ax.set_xlabel(lab); ax.set_ylabel("Parts")
        ax.yaxis.get_major_locator().set_params(integer=True)
    if dev:
        for t in (-ev["tol_pct"], ev["tol_pct"]):
            a1.axvline(t, color=pal["reject"], ls="--", lw=1.2, label="tolerance" if t > 0 else None)
    if summary.get("esr_ref"):
        a2.axvline(summary["esr_ref"], color=pal["warn"], ls="--", lw=1.2, label=core.esr_ref_name(summary.get("esr_ref_src")))
    for ax in (a1, a2):
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8, facecolor=pal["ax"], labelcolor=pal["fg"], edgecolor=pal["grid"])
    core._style(fig, pal, 9)
    fig.tight_layout()


# ---------------------------------------------------------------- bins (view only, never change the status)
def bin_of(it, bins):
    """First bin whose |ΔC| and ESR limits are both met; otherwise the last bin + 1. ESR ratio: vs ESR ref,
    without a reference vs batch median. '—' when the nominal is missing."""
    bins = bins or core.DEFAULT_CONFIG["bins"]
    r = it.get("esr_cat") or it.get("esr_med")
    if not _fin(it.get("dev")) or not r:
        return "—"
    for b in bins:
        if abs(it["dev"]) <= b["dc"] and r <= b["esr"]:
            return b["name"]
    return f"BIN{len(bins) + 1}"


# ---------------------------------------------------------------- compare two batches (e.g. before / after reforming)
def compare_batches(a, b):
    """Rows for IDs present in both batches ('12*' = re-measured 12)."""
    key = lambda i: str(i["id"]).rstrip("*")
    bi = {key(i): i for i in b["items"]}
    rows = []
    for x in a["items"]:
        y = bi.get(key(x))
        if y:
            pct = lambda k: (y[k] / x[k] - 1) * 100 if x.get(k) and y.get(k) else float("nan")
            rows.append({"id": key(x), "C1": x["C"], "C2": y["C"], "dC": pct("C"), "ESR1": x["ESR"], "ESR2": y["ESR"], "dESR": pct("ESR")})
    return rows


# ---------------------------------------------------------------- equivalent circuit
def fit_rlc(points):
    """Least-squares fit of Z = Rs + j(wL - 1/(wC)) to a frequency sweep, weighted by 1/|Z| (relative error).
    Model limit: Rs is one constant; dielectric loss (ESR rising at low f) is not part of the model.
    Returns {Rs, C, L (None when not visible), err_pct (rms)} or None."""
    p = [(2 * math.pi * q["f"], q["Z"], math.radians(q["theta"])) for q in points
         if _fin(q.get("Z")) and _fin(q.get("theta")) and q["Z"] > 0 and q.get("f")]
    if len(p) < 5 or max(w for w, _, _ in p) < 5 * min(w for w, _, _ in p):
        return None
    rows = [(w, z, z * math.cos(t), z * math.sin(t)) for w, z, t in p]
    rs = sum(r / z ** 2 for _, z, r, _ in rows) / sum(1 / z ** 2 for _, z, _, _ in rows)

    def solve(with_l):  # unknown L and S = 1/C:  X = w L - S / w
        a11 = sum((w / z) ** 2 for w, z, _, _ in rows); a12 = -sum(1 / z ** 2 for _, z, _, _ in rows)
        a22 = sum(1 / (w * z) ** 2 for w, z, _, _ in rows)
        b1 = sum(w * x / z ** 2 for w, z, _, x in rows); b2 = -sum(x / (w * z ** 2) for w, z, _, x in rows)
        if not with_l:
            return 0.0, b2 / a22
        d = a11 * a22 - a12 * a12
        return ((b1 * a22 - a12 * b2) / d, (a11 * b2 - a12 * b1) / d) if d else (0.0, b2 / a22)
    ind, s = solve(True)
    zlast = max(rows)
    if ind <= 0 or ind * zlast[0] < 0.05 * zlast[1]:
        ind, s = solve(False)
    if s <= 0:
        return None
    err = math.sqrt(statistics.mean((((r - rs) ** 2 + (x - (w * ind - s / w)) ** 2) / z ** 2) for w, z, r, x in rows))
    return {"Rs": rs, "C": 1 / s, "L": ind or None, "err_pct": err * 100}


# ---------------------------------------------------------------- export
BATCH_COLS = (("ID", "id"), ("Status", "status"), ("Bin", "bin"), ("C [uF]", "C_uF"), ("dC [%]", "dev"), ("D", "D"),
              ("tan d/spec", "ref_ratio"), ("ESR [ohm]", "ESR"), ("ESR/ref", "esr_cat"), ("ESR/median", "esr_med"),
              ("|Z| [ohm]", "Z_esr"), ("Reasons", "reasons"), ("Note", "note"), ("Time", "t"))
SWEEP_COLS = (("x", "x"), ("f [Hz]", "f"), ("|Z| [ohm]", "Z"), ("theta [deg]", "theta"), ("Cs [F]", "Cs"), ("ESR [ohm]", "ESR"),
              ("D", "D"), ("Ls [H]", "Ls"), ("Cp [F]", "Cp"), ("Rp [ohm]", "Rp"))


def _num(v):
    return None if isinstance(v, float) and not math.isfinite(v) else v


def batch_table(b, ev, ref, cfg):
    """(sheet name, settings lines, header, rows)"""
    s = core.evaluate(b["items"], b, ev, ref)
    head = [("Program", f"HM8118 capacitor tester v{core.APP_VERSION}"), ("Exported", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")),
            ("Batch", b["name"]), ("Nominal [uF]", b["nominal"] * 1e6 if b.get("nominal") else None), ("Rated V", b.get("v_rated")),
            ("f for C, D [Hz]", b["f_c"]), ("f for ESR [Hz]", b["f_esr"]), ("AC level [V]", cfg.get("level_v")),
            ("Tolerance [%]", ev["tol_pct"]), (f"ESR ref ({core.esr_ref_name(s['esr_ref_src'])}) [ohm]", s["esr_ref"]),
            ("Median ESR [ohm]", s["median_esr"]), ("Open/short calibration", cfg.get("cal_date") or "not done")]
    rows = []
    for it in b["items"]:
        d = dict(it, C_uF=it["C"] * 1e6, bin=bin_of(it, cfg.get("bins")))
        rows.append([_num(d.get(k)) for _, k in BATCH_COLS])
    return b["name"], head, [h for h, _ in BATCH_COLS], rows


def sweep_table(tr, cfg):
    head = [("Program", f"HM8118 capacitor tester v{core.APP_VERSION}"), ("Sweep", tr["name"]), ("x", core.SWEEP_X[tr["kind"]]),
            ("Measured", tr.get("t")), ("AC level [V]", cfg.get("level_v") if tr["kind"] != "level" else "swept")]
    return tr["name"], head, [h for h, _ in SWEEP_COLS], [[_num(p.get(k)) for _, k in SWEEP_COLS] for p in tr["points"]]


def write_csv(path, tables):
    """Semicolon + decimal point, UTF-8 with BOM."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        for k, (_, head, cols, rows) in enumerate(tables):
            if k:
                w.writerow([])
            for h in head:
                w.writerow(h)
            w.writerow([]); w.writerow(cols); w.writerows(rows)


def write_xlsx(path, tables):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook(); wb.remove(wb.active)
    used = set()
    for name, head, cols, rows in tables:
        base = "".join("_" if ch in "[]:*?/\\" else ch for ch in name).strip("'")[:27] or "Sheet"
        t, k = base, 2
        while t.lower() in used:
            t = f"{base} {k}"; k += 1
        used.add(t.lower())
        ws = wb.create_sheet(t)

        def put(r, c, v):
            cell = ws.cell(r, c, v)
            if isinstance(v, str):
                cell.data_type = "s"  # a note such as "=1+1" stays text
            return cell
        for r, (a, v) in enumerate(head, 1):
            put(r, 1, a).font = Font(bold=True); put(r, 3, v)
        h0 = len(head) + 2
        for c, h in enumerate(cols, 1):
            x = put(h0, c, h); x.font = Font(bold=True, color="FFFFFF"); x.fill = PatternFill("solid", fgColor="263238")
            ws.column_dimensions[get_column_letter(c)].width = max(11, len(h) + 3)
        fills = {"WARN": "FFF3CD", "REJECT": "F8D7DA"}
        for r, row in enumerate(rows, h0 + 1):
            for c, v in enumerate(row, 1):
                x = put(r, c, v)
                if isinstance(v, float):
                    x.number_format = "0.0000" if 1e-3 <= abs(v) < 1e4 else "0.000E+00"
                if len(row) > 1 and row[1] in fills:
                    x.fill = PatternFill("solid", fgColor=fills[row[1]])
        ws.freeze_panes = ws.cell(h0 + 1, 1)
        if rows:
            ws.auto_filter.ref = f"A{h0}:{get_column_letter(len(cols))}{h0 + len(rows)}"
    wb.save(path)


def export(path, tables):
    (write_xlsx if path.lower().endswith(".xlsx") else write_csv)(path, tables)
