"""
charts.py - wykresy PNG z logu CSV (Car Scanner / Live / Trasa) i z testow osiagow.
  1_przebieg.png        predkosc, RPM, bieg (est.), ECT, TPS w czasie
  2_biegi.png           RPM vs predkosc z biegami, km/h na 1000 rpm, RPM przy zmianie biegu w gore
  3_styl_jazdy.png      przyspieszenia, RPM, TPS, czas na biegach
  4_zdrowie_silnika.png ECT, korekty paliwa, zaplon vs RPM, napiecie, jalowy, TFT vs MAP
  5_moc_spalanie.png    moc [KM], moment, L/h, suma paliwa, L/100km w odcinkach predkosci, IDC
  6_hamownia.png        krzywe mocy i momentu z rozpedzan z pelnym gazem (tylko, gdy sa w logu)
  fig_dyno / fig_accel  wykresy testow 'Hamownia drogowa' i 'Przyspieszenie'
Zasady ukladu: jedna os Y na wykres, legenda w osobnej linii nad danymi, bliskie znaczniki laczone w jeden opis (M3-M6).
Bieg = szacunek z km/h na 1000 rpm (brak PID biegu w ECU). Wymaga matplotlib + numpy (start.bat instaluje).
"""
import functools, os, threading
from rounding import round_bars
import fonts
import cs_csv as CS
import power_calc as P

GEAR_TOL = 0.07
GEAR_COL = ("#6a5fd0", "#3b7dd8", "#1f9e89", "#5ec962", "#fde725")   # skala porzadkowa: bieg 1 -> 5
S1, S2, S3, S4, S5 = "#338ced", "#e76624", "#00a888", "#d28e05", "#9887ef"  # serie (sprawdzone dla daltonistow, ciemne tlo)
INK, INK2, GRID, SURF, MARK = "#f5f5f5", "#b8b8b8", "#3b3b3b", "#272727", "#c678dd"
B_OK, B_WARN, B_BAD, B_COLD = "#16281d", "#322a12", "#321a1a", "#15233a"      # tla: norma / uwaga / zle / zimny
N = CS.N
RPM, SPD, MAP, ECT, IAT, TPS, STFT, LTFT, ADV, O2A = (N[0x0C], N[0x0D], N[0x0B], N[0x05], N[0x0F], N[0x11], N[0x06],
                                                    N[0x07], N[0x0E], N[0x14])
BANDS = ((0, 50, "<50"), (50, 90, "50-90"), (90, 120, "90-120"), (120, 999, ">120"))


_LOCK = threading.RLock()                          # 5.11: pyplot ma wspolny stan - jeden watek rysuje naraz (raport, Logi, hamownia)


def _locked(fn):
    @functools.wraps(fn)
    def wrap(*a, **k):
        with _LOCK:
            return fn(*a, **k)
    return wrap


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.style.use("dark_background")
    plt.rcParams.update({"axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#555555",
                         "figure.facecolor": SURF, "axes.facecolor": SURF, "font.size": 10, "font.family": fonts.mpl(), "text.color": INK,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                         "axes.titlesize": 11, "axes.titleweight": "bold", "legend.labelcolor": INK})
    return plt


def _fig(rows, cols, size, title, note="", **gk):
    """Figura z ukladem automatycznym: tytul po lewej, przypis z wzorem na dole - nic na siebie nie nachodzi."""
    plt = _plt()
    fig, ax = plt.subplots(rows, cols, figsize=size, layout="constrained", gridspec_kw=gk or None)
    fig.get_layout_engine().set(w_pad=0.12, h_pad=0.12, wspace=0.03, hspace=0.04)
    fig.suptitle(title, fontsize=13, fontweight="bold", x=0.01, ha="left")
    if note:
        fig.supxlabel(note, fontsize=9, color=INK2, x=0.01, ha="left")
    return plt, fig, ax


def _head(a, title, legend=True, ncol=4):
    """Tytul panelu, a pod nim (nad danymi) legenda w jednej linii."""
    h, l = a.get_legend_handles_labels()
    if legend and h:
        a.set_title(title, loc="left", pad=24)
        a.legend(h, l, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=ncol, frameon=False, fontsize=9, borderaxespad=0.2,
                 handlelength=1.4, columnspacing=1.6, markerscale=1.6)
    else:
        a.set_title(title, loc="left")


def _view(log):
    """5.11: jeden widok logu Hondy -> nazwy OBD2 (cs_csv._alias, takze stary TPS Hondy przeliczony na skale 0111)."""
    return CS._alias(log)


def _arr(d):
    import numpy as np
    return np.asarray(d["t"], float), np.asarray(d["v"], float)


def _hold(log, name, t, max_age):
    """Wartosci serii 'name' w chwilach t (sample-and-hold, NaN gdy starsze niz max_age)."""
    import numpy as np
    if name not in log or not log[name]["t"]:
        return np.full(len(t), np.nan)
    st, sv = _arr(log[name])
    i = np.searchsorted(st, t, side="right") - 1
    ok = i >= 0
    out = np.full(len(t), np.nan)
    ii = np.clip(i, 0, len(st) - 1)
    good = ok & (t - st[ii] <= max_age)
    out[good] = sv[ii][good]
    return out


def gear_est(log):
    """(t, bieg 1-5 albo 0, km/h na 1000 rpm, centra). Centra doprecyzowane mediana z danych (gdy >= 30 probek)."""
    import numpy as np
    lg = _view(log)
    if RPM not in lg or SPD not in lg:
        return None
    t, rpm = _arr(lg[RPM]); spd = _hold(lg, SPD, t, 3.0)
    ok = (rpm > 900) & (spd > 3)
    ratio = np.where(ok, spd / np.maximum(rpm, 1) * 1000, np.nan)
    cen = []
    for c in P.GEARS:                              # km/h na 1000 rpm - z bazy auta
        m = ok & (np.abs(ratio - c) <= c * 0.10)
        cen.append(float(np.median(ratio[m])) if m.sum() >= 30 else c)
    gear = np.zeros(len(t), int)
    for g, c in enumerate(cen, 1):
        gear[ok & (np.abs(ratio - c) <= c * GEAR_TOL)] = g
    return t, gear, ratio, spd, rpm, cen


def shifts_up(t, gear, rpm, min_seg=1.0, max_gap=3.0):
    """Zmiany biegu w gore g -> g+1: [(g, rpm przed zmiana, t)]. Segment = ten sam bieg >= min_seg s."""
    segs = []; cur = None
    for tt, g, r in zip(t, gear, rpm):
        if g == 0:
            continue
        if cur and cur[0] == g and tt - cur[2] <= max_gap:
            cur[2] = tt; cur[3] = r
        else:
            if cur:
                segs.append(tuple(cur))
            cur = [g, tt, tt, r]
    if cur:
        segs.append(tuple(cur))
    segs = [s for s in segs if s[2] - s[1] >= min_seg]
    return [(a[0], a[3], a[2]) for a, b in zip(segs, segs[1:]) if b[0] == a[0] + 1 and b[1] - a[2] <= max_gap]


def mark_groups(ts, vs, span, frac=0.03):
    """Znaczniki blizej niz frac * span -> jeden opis: [(t pierwszego, 'M3–M6', [t...])]."""
    out = []
    for t, v in sorted(zip(ts, vs)):
        if out and t - out[-1][2][-1] <= span * frac:
            out[-1][2].append(t); out[-1][3].append(int(v))
        else:
            out.append([t, "", [t], [int(v)]])
    return [(g[0], f"M{g[3][0]}" + (f"–M{g[3][-1]}" if len(g[3]) > 1 else ""), g[2]) for g in out]


def _marks(ax, log, t0, label=True):
    """Pionowe linie znacznikow; opis nad ramka wykresu, zeby nie zaslanial danych."""
    mk = log.get(CS.MARKER)
    if not mk:
        return
    lo, hi = ax.get_xlim()
    for t, txt, all_t in mark_groups(mk["t"], mk["v"], max(hi - lo, 1e-6) * 60):
        for x in all_t:
            ax.axvline((x - t0) / 60, color=MARK, lw=0.8, ls=":", alpha=0.8)
        if label:
            x = (t - t0) / 60; right = (x - lo) / max(hi - lo, 1e-9) > 0.95
            ax.annotate(txt, (x, 1.0), xycoords=("data", "axes fraction"), xytext=(0, 3), textcoords="offset points",
                        color=MARK, fontsize=8, ha="right" if right else "center", annotation_clip=False)
    ax.set_xlim(lo, hi)


def _tps_full(lg):
    """(t, przepustnica 0-100 %, opis kalibracji / ostrzezenie) albo None."""
    import numpy as np
    if TPS not in lg or not lg[TPS]["v"]:
        return None
    t, raw = _arr(lg[TPS]); _, _, msg = P.tps_check(list(raw))
    full = np.array([P.tps_full(x) for x in raw])
    return t, full, (msg or f"kalibracja {P.CFG['tps_min']:g}–{P.CFG['tps_max']:g} %")


def _ltft_steps(lg, t1):
    """LTFT jako schodki przedluzone do konca logu (w CSV sa tylko prawdziwe odczyty)."""
    import numpy as np
    t, v = _arr(lg[LTFT])
    return np.append(t, max(t1, t[-1])), np.append(v, v[-1])


def _band(ax, lo, hi, col, label=None):
    ax.axhspan(lo, hi, color=col, lw=0, zorder=0, label=label)


def _roll(t, v, win):
    """Srednia kroczaca w oknie czasu win [s]."""
    import numpy as np
    c = np.concatenate([[0], np.cumsum(v)]); a = np.searchsorted(t, t - win / 2); b = np.searchsorted(t, t + win / 2, side="right")
    return (c[b] - c[a]) / np.maximum(b - a, 1)


THIN_N = 2400                                      # 5.11: najwiecej punktow linii na wykres (ok. 2 na piksel szerokosci)
RAST_N = 3000                                      # 5.11: chmury punktow wieksze niz to - rastrowane (szybszy zapis PNG)


def _thin(x, y, n=THIN_N):
    """5.11: linia z min. i maks. w kazdym przedziale czasu (wyglad bez zmian, mniej punktow do rysowania).
    Tylko do rysowania - dane i analizy bez zmian."""
    import numpy as np
    x = np.asarray(x, float); y = np.asarray(y, float)
    if len(x) <= n or not np.all(np.isfinite(y)):
        return x, y
    edges = np.linspace(0, len(x), n // 2 + 1).astype(int); keep = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b <= a:
            continue
        seg = y[a:b]; i, j = a + int(seg.argmin()), a + int(seg.argmax())
        keep += [i, j] if i <= j else [j, i]
    keep = np.unique(keep)
    return x[keep], y[keep]


def _save(fig, path):
    fig.savefig(path, dpi=110, facecolor=SURF)
    import matplotlib.pyplot as plt
    plt.close(fig)
    return path


# ------------------------------------------------------------------ wykresy
def fig_przebieg(log, path, title):
    lg = _view(log); t0, t1 = CS.span(log); ge = gear_est(log); tm = (t1 - t0) / 60
    _, fig, ax = _fig(5, 1, (15, 13), f"Przebieg trasy · {title}", "Bieg = szacunek z km/h na 1000 rpm")
    for a in ax:
        a.set_xlim(0, tm)
    a = ax[0]
    if SPD in lg:
        t, v = _arr(lg[SPD]); a.plot(*_thin((t - t0) / 60, v), color=S1, lw=0.9); a.set_ylim(0, max(v.max() * 1.08, 1))
    a.set_ylabel("km/h"); a.set_title("Prędkość", loc="left"); _marks(a, log, t0)
    a = ax[1]
    if RPM in lg:
        t, v = _arr(lg[RPM]); a.plot(*_thin((t - t0) / 60, v), color=S4, lw=0.8); a.set_ylim(0, max(v.max() * 1.08, 1))
    a.set_ylabel("rpm"); a.set_title("Obroty", loc="left"); _marks(a, log, t0, False)
    a = ax[2]
    if ge:
        t, g, *_ = ge; m = g > 0
        a.scatter((t[m] - t0) / 60, g[m], s=6, c=[GEAR_COL[x - 1] for x in g[m]], lw=0, rasterized=True)
    a.set_yticks(range(1, 6)); a.set_ylim(0.5, 5.5)
    a.set_ylabel("bieg"); a.set_title("Bieg (szacunek)", loc="left"); _marks(a, log, t0, False)
    a = ax[3]
    if ECT in lg:
        t, v = _arr(lg[ECT]); top = max(v.max() + 5, 95)
        _band(a, 0, 50, B_COLD, "zimny < 50"); _band(a, 80, 100, B_OK, "ciepły 80–100")
        if top > 100:
            _band(a, 100, top, B_BAD, "> 100")
        a.step((t - t0) / 60, v, where="post", color=S2, lw=1.4, label="ECT"); a.set_ylim(max(0, min(v.min() - 5, 60)), top)
    a.set_ylabel("°C"); _head(a, "Temperatura cieczy"); _marks(a, log, t0, False)
    a = ax[4]; tf = _tps_full(lg); ttl = "Przepustnica 0–100 %"
    if tf:
        t, v, msg = tf; a.plot(*_thin((t - t0) / 60, v), color=S3, lw=0.6); ttl += f"  ({msg})"
    a.set_ylim(0, 100); a.set_ylabel("%"); a.set_title(ttl, loc="left", color=(S2 if tf and tf[2].startswith("!") else INK))
    a.set_xlabel("min"); _marks(a, log, t0, False)
    return _save(fig, path)


def fig_biegi(log, path, title):
    import numpy as np
    ge = gear_est(log)
    _, fig, ax = _fig(1, 3, (17, 6), f"Biegi · {title}", "Bieg = szacunek: km/h ÷ RPM × 1000 porównane ze zmierzonymi przełożeniami",
                        width_ratios=[1.25, 1, 1])
    if not ge:
        ax[0].text(0.5, 0.5, "brak RPM / prędkości", ha="center", transform=ax[0].transAxes); return _save(fig, path)
    t, g, ratio, spd, rpm, cen = ge; a = ax[0]
    if not np.any(np.isfinite(ratio)):                     # 5.11: log bez jazdy (np. Dojazd bez rozruchu)
        a.text(0.5, 0.5, "brak jazdy (RPM > 900 i prędkość > 3 km/h)", ha="center", transform=a.transAxes); return _save(fig, path)
    m0 = g == 0
    a.scatter(spd[m0], rpm[m0], s=2, c="#565a63", lw=0, label="sprzęgło", rasterized=True)
    top = np.nanmax(rpm) * 1.08; xm = (np.nanmax(spd) if np.isfinite(np.nanmax(spd)) else 160) * 1.06
    for k, c in enumerate(cen, 1):
        m = g == k
        a.scatter(spd[m], rpm[m], s=4, color=GEAR_COL[k - 1], lw=0, label=f"{k}", rasterized=True)
        xe = min(xm, top * c / 1000); a.plot([0, xe], [0, xe / c * 1000], color=GEAR_COL[k - 1], lw=0.6, ls="--", alpha=0.6)
    a.set_xlim(0, xm); a.set_ylim(0, top); a.set_xlabel("km/h"); a.set_ylabel("rpm"); _head(a, "Obroty vs prędkość (kolor = bieg)", ncol=6)
    a = ax[1]; r = ratio[np.isfinite(ratio) & (ratio < 45)]
    cnt, _, _ = a.hist(r, bins=160, color=S1, edgecolor="none"); a.set_ylim(0, max(cnt.max() if len(cnt) else 1, 1) * 1.12)
    for k, c in enumerate(cen, 1):
        a.axvline(c, color=GEAR_COL[k - 1], ls="--", lw=1.0)
        a.annotate(f"{k}: {c:.1f}\ni={P.overall_ratio(c):.2f}", (c, 1.0), xycoords=("data", "axes fraction"), xytext=(0, 3), textcoords="offset points",
                   ha="center", fontsize=9, color=INK, annotation_clip=False)
    a.set_xlabel("km/h na 1000 rpm"); a.set_ylabel("próbki"); a.set_title(f"Przełożenia (i = całkowite, opona {P.TYRE})", loc="left", pad=30)
    a = ax[2]; sh = shifts_up(t, g, rpm); rng = np.random.default_rng(1)
    ymax = max([r_ for _, r_, _ in sh] + [3000]) * 1.1
    for k in range(1, 5):
        v = [r_ for g_, r_, _ in sh if g_ == k]
        if v:
            a.scatter(k + rng.uniform(-0.08, 0.08, len(v)), v, s=18, color=GEAR_COL[k - 1], alpha=0.85, lw=0)
            a.hlines(np.median(v), k - 0.28, k + 0.28, color=INK, lw=2)
    a.set_xticks(range(1, 5))
    med = {k: [r_ for g_, r_, _ in sh if g_ == k] for k in range(1, 5)}
    a.set_xticklabels([f"{k}→{k + 1}\n" + (f"{np.median(med[k]):.0f} rpm\nn = {len(med[k])}" if med[k] else "–") for k in range(1, 5)])
    a.set_xlim(0.5, 4.5); a.set_ylim(0, ymax); a.set_ylabel("rpm"); a.set_title("Zmiana biegu w górę (linia = mediana)", loc="left", pad=20)
    return _save(fig, path)


def fig_styl(log, path, title):
    import numpy as np
    lg = _view(log); ge = gear_est(log)
    _, fig, ax = _fig(2, 2, (15, 9.5), f"Styl jazdy · {title}")
    a = ax[0, 0]; ttl = "Przyspieszenie"
    if SPD in lg and len(lg[SPD]["t"]) > 10:
        t, v = _arr(lg[SPD]); grid = np.arange(t[0], t[-1], 0.5)
        vi = np.interp(grid, t, v) / 3.6
        gap = np.interp(grid, t[1:], np.diff(t)) if len(t) > 2 else np.zeros(len(grid))
        vs = np.convolve(vi, np.ones(4) / 4, mode="same")
        acc = np.gradient(vs, 0.5); acc = np.clip(acc[(gap < 5) & np.isfinite(acc)], -3.5, 3.5)
        a.hist(acc, bins=70, color=S1, edgecolor=SURF, lw=0.4, log=True)
        if len(acc):
            ttl += f": 5 % poniżej {np.percentile(acc, 5):.2f}, 5 % powyżej {np.percentile(acc, 95):.2f} m/s²"
    a.set_title(ttl, loc="left"); a.set_xlabel("m/s² (średnia 2 s)"); a.set_ylabel("próbki (skala log)")
    a = ax[0, 1]
    if RPM in lg:
        _, v = _arr(lg[RPM]); v = v[v > 400]
        a.hist(v, bins=50, color=S4, edgecolor=SURF, lw=0.4)
        if len(v):
            a.set_title(f"Obroty: mediana {np.median(v):.0f}, 5 % powyżej {np.percentile(v, 95):.0f} rpm", loc="left")
    a.set_xlabel("rpm"); a.set_ylabel("próbki"); a.set_xlim(left=0)
    a = ax[1, 0]; tf = _tps_full(lg)
    if tf:
        _, v, msg = tf; ar = np.array([P.tps_area(x) for x in v])
        a.hist(v, bins=50, range=(0, 100), color=S3, edgecolor=SURF, lw=0.4, label="przepustnica 0–100 %")
        a.hist(ar, bins=50, range=(0, 100), histtype="step", color=S2, lw=1.4, label="pole otwarcia (1 − cos)")
        _head(a, f"Przepustnica 0–100 %: ≥ 60 % przez {np.mean(v >= 60) * 100:.1f} % próbek", ncol=2)
        a.set_xlabel(f"%   ·   {msg}", color=S2 if msg.startswith("!") else INK2)
    else:
        a.set_xlabel("%")
    a.set_ylabel("próbki"); a.set_xlim(0, 100)
    a = ax[1, 1]
    if ge:
        t, g, *_ = ge
        dt = np.diff(t, append=t[-1]); dt = np.where(dt > 5, 0, dt)
        mins = [dt[g == k].sum() / 60 for k in range(1, 6)]
        for b_, mn in zip(round_bars(a.bar(range(1, 6), mins, color=GEAR_COL, width=0.7)), mins):
            a.annotate(f"{mn:.1f}", (b_.get_x() + b_.get_width() / 2, mn), xytext=(0, 3), textcoords="offset points",
                       ha="center", fontsize=9)
        a.set_ylim(0, max(mins + [1]) * 1.12)
    a.set_xlabel("bieg (szacunek)"); a.set_ylabel("min"); a.set_title("Czas na biegach", loc="left")
    return _save(fig, path)


def fig_zdrowie(log, path, title):
    import numpy as np
    import trip_core as T
    lg = _view(log); t0, t1 = CS.span(log); tm = (t1 - t0) / 60
    _, fig, ax = _fig(3, 2, (16, 14), f"Zdrowie silnika · {title}", "Obserwacje z danych, nie diagnoza")
    a = ax[0, 0]; a.set_xlim(0, tm)
    if ECT in lg:
        t, v = _arr(lg[ECT]); top = max(v.max() + 5, 95)
        _band(a, 0, 50, B_COLD, "zimny < 50"); _band(a, 80, 100, B_OK, "ciepły 80–100")
        if top > 100:
            _band(a, 100, top, B_BAD, "> 100")
        a.step((t - t0) / 60, v, where="post", color=S2, lw=1.5, label="ECT"); a.set_ylim(max(0, min(v.min() - 5, 60)), top)
    a.set_ylabel("°C"); a.set_xlabel("min"); _head(a, "Temperatura cieczy"); _marks(a, log, t0, False)
    a = ax[0, 1]; a.set_xlim(0, tm)
    _band(a, -10, 10, B_OK, "±10 %")
    if CS.D_TFT[0] in lg and len(lg[CS.D_TFT[0]]["t"]) > 3:
        t, v = _arr(lg[CS.D_TFT[0]]); a.plot(*_thin((t - t0) / 60, v), color=S1, lw=0.4, alpha=0.35)
        a.plot(*_thin((t - t0) / 60, _roll(t, v, 60)), color=S1, lw=1.8, label="TFT (średnia 60 s)")
    if LTFT in lg:
        t, v = _ltft_steps(lg, t1); a.step((t - t0) / 60, v, where="post", color=S2, lw=1.8, label="LTFT (ostatni odczyt)")
    a.axhline(0, color="#777", lw=0.8); a.set_ylabel("%"); a.set_xlabel("min")
    _head(a, "Korekty paliwa: TFT = STFT + LTFT"); _marks(a, log, t0, False)
    a = ax[1, 0]
    if ADV in lg and RPM in lg:
        t, v = _arr(lg[ADV]); r = _hold(lg, RPM, t, 2); mp = _hold(lg, MAP, t, 3)
        m = np.isfinite(r) & (r > 400)
        sc = a.scatter(r[m], v[m], c=mp[m], s=5, cmap="viridis", lw=0, vmin=20, vmax=100, rasterized=True)
        fig.colorbar(sc, ax=a, pad=0.01).set_label("MAP kPa")
    a.set_xlabel("rpm"); a.set_ylabel("°"); a.set_title("Wyprzedzenie zapłonu vs obroty", loc="left")
    a = ax[1, 1]; a.set_xlim(0, tm)
    if CS.VOLT in lg:
        t, v = _arr(lg[CS.VOLT]); r = _hold(lg, RPM, t, 15); run = np.isfinite(r) & (r > 400)
        _band(a, T.ALT_HI_ABOVE, 15.0, B_OK, f"HI ≥ {T.ALT_HI_ABOVE:g} V")
        _band(a, 12.4, T.ALT_LO_BELOW, B_WARN, f"LO 12,4–{T.ALT_LO_BELOW:g} V"); _band(a, 11.0, 12.4, B_BAD, "< 12,4 V")
        a.plot(*_thin((t - t0) / 60, v), color=S1, lw=0.5, alpha=0.5)
        a.plot((t[run] - t0) / 60, v[run], ".", color=S1, ms=3, label="silnik pracuje", rasterized=bool(run.sum() > RAST_N))
        a.set_ylim(max(11.0, min(v.min(), 12.4) - 0.2), max(14.8, v.max() + 0.1))
    a.set_ylabel("V"); a.set_xlabel("min"); _head(a, "Napięcie ładowania"); _marks(a, log, t0, False)
    a = ax[2, 0]; a.set_xlim(0, tm); top = 1400
    if RPM in lg:
        t, r = _arr(lg[RPM]); s = _hold(lg, SPD, t, 3); e = np.nan_to_num(_hold(lg, ECT, t, 120))
        m = (r > 400) & (r < 1400) & (np.nan_to_num(s, nan=99) < 1)
        for q, col, lab in ((m & (e < 80), S1, "ECT < 80 °C"), (m & (e >= 80), S2, "ECT ≥ 80 °C")):
            if q.any():
                a.scatter((t[q] - t0) / 60, r[q], s=9, color=col, lw=0, label=lab, rasterized=True)
    a.set_ylabel("rpm"); a.set_xlabel("min"); a.set_ylim(0, top); _head(a, "Bieg jałowy (postój)"); _marks(a, log, t0, False)
    a = ax[2, 1]
    _band(a, -10, 10, B_OK, "±10 %")
    if CS.D_TFT[0] in lg and MAP in lg:
        t, v = _arr(lg[CS.D_TFT[0]]); mp = _hold(lg, MAP, t, 3); e = _hold(lg, ECT, t, 120)
        m = np.isfinite(mp) & (np.nan_to_num(e) >= 80)
        a.scatter(mp[m], v[m], s=5, color=S1, lw=0, alpha=0.6, label="próbka", rasterized=True)
        if m.sum() > 50:                                  # mediana w przedzialach MAP
            bins = np.arange(10, 105, 10); idx = np.digitize(mp[m], bins)
            med = [(bins[i - 1] + 5, np.median(v[m][idx == i])) for i in range(1, len(bins)) if (idx == i).sum() >= 10]
            if med:
                a.plot(*zip(*med), color=S2, lw=2.2, marker="o", label="mediana")
    a.axhline(0, color="#777", lw=0.8)
    a.set_xlabel("MAP kPa"); a.set_ylabel("%"); _head(a, "Korekta TFT vs obciążenie (ECT ≥ 80 °C)")
    return _save(fig, path)


def fig_moc(log, path, title):
    import numpy as np
    lg = _view(log); t0, t1 = CS.span(log); tm = (t1 - t0) / 60
    ser = P.series_from_log(log); pa, pa_src = P.map_ref_source(log)
    pa_txt = f"{pa:.0f} kPa ({pa_src})" if pa else f"{P.CFG['map_ref']:.0f} kPa (z Ustawień)"
    note = (f"Szacunek z MAP, IAT i RPM: powietrze = VE × 1,59 L × RPM/120 × gęstość;  paliwo = powietrze / 14,7 × (1 + TFT);  moc = paliwo × 43 kJ/g × 0,40 − tarcie − pompowanie.  "
            f"Wtryskiwacze {P.CFG['inj_ccmin']:.0f} cm³/min, korekta × {P.CFG['fuel_corr']:.2f}. Ciśnienie odniesienia {pa_txt}; wydech +{P.P_EXH_OVER:g} kPa.")
    _, fig, ax = _fig(3, 2, (16, 13), f"Moc i spalanie · {title}", note)
    if not ser:
        ax[0, 0].text(0.5, 0.5, "brak RPM + MAP w logu", ha="center", transform=ax[0, 0].transAxes); return _save(fig, path)
    a = ax[0, 0]; a.set_xlim(0, tm)
    t, v = _arr(ser[P.N_POWER]); a.plot(*_thin((t - t0) / 60, v), color=S2, lw=0.6, label="moc")
    a.axhline(P.RATED_PS, color=INK2, ls="--", lw=1, label=f"katalog {P.RATED_PS:.0f} KM")
    a.set_ylim(0, max(v.max(), P.RATED_PS) * 1.08); a.set_ylabel("KM"); a.set_xlabel("min")
    _head(a, f"Moc: max {v.max():.0f} KM"); _marks(a, log, t0, False)
    a = ax[0, 1]
    t2, nm = _arr(ser[P.N_TORQUE]); r = _hold(lg, RPM, t2, 1.0); m = nm > 0
    tp = np.array([P.tps_full(x) if np.isfinite(x) else np.nan for x in _hold(lg, TPS, t2, 3)])
    sc = a.scatter(r[m], nm[m], s=4, c=tp[m], cmap="viridis", vmin=0, vmax=100, lw=0, rasterized=True)
    fig.colorbar(sc, ax=a, pad=0.01).set_label("przepustnica 0–100 %")
    a.scatter([P.RATED_NM_RPM], [P.RATED_NM], marker="*", s=130, color=INK, edgecolor=SURF, zorder=5,
              label=f"katalog {P.RATED_NM:.0f} Nm @ {P.RATED_NM_RPM}")
    a.set_xlim(0, max(np.nanmax(r) * 1.05, 5200)); a.set_ylim(0, 160); a.set_xlabel("rpm"); a.set_ylabel("Nm"); _head(a, "Moment vs obroty")
    a = ax[1, 0]; a.set_xlim(0, tm)
    t3, lph = _arr(ser[P.N_RATE]); dt = np.minimum(np.diff(t3, append=t3[-1]), 5.0); cum = np.cumsum(lph * dt / 3600)
    a.plot(*_thin((t3 - t0) / 60, lph), color=S4, lw=0.4, alpha=0.45); a.plot(*_thin((t3 - t0) / 60, _roll(t3, lph, 30)), color=S4, lw=1.6, label="średnia 30 s")
    a.set_ylim(0, max(lph.max() * 1.08, 1)); a.set_ylabel("L/h"); a.set_xlabel("min"); _head(a, "Zużycie chwilowe"); _marks(a, log, t0, False)
    a = ax[1, 1]; a.set_xlim(0, tm)
    a.plot(*_thin((t3 - t0) / 60, cum), color=S4, lw=2); a.set_ylim(0, max(cum[-1] * 1.1, 0.1)); a.set_ylabel("L"); a.set_xlabel("min")
    a.set_title(f"Paliwo razem: {cum[-1]:.2f} L", loc="left"); _marks(a, log, t0, False)
    a = ax[2, 0]; s = _hold(lg, SPD, t3, 3); labs, vals = [], []
    for lo, hi, nm_ in BANDS:
        m = (s >= max(lo, 3)) & (s < hi)
        fuel = (lph[m] * dt[m] / 3600).sum(); km = (s[m] * dt[m] / 3600).sum()
        if km > 0.5:
            labs.append(f"{nm_} km/h\n{km:.0f} km"); vals.append(fuel / km * 100)
    idle = (np.nan_to_num(s) < 3); fl_idle = (lph[idle] * dt[idle] / 3600).sum()
    for b_, v_ in zip(round_bars(a.bar(labs, vals, color=S1, width=0.6)), vals):
        a.annotate(f"{v_:.1f}", (b_.get_x() + b_.get_width() / 2, v_), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=10)
    a.set_ylim(0, max(vals + [8]) * 1.15); a.set_ylabel("L/100 km"); a.set_title(f"Spalanie wg prędkości (postój: {fl_idle:.2f} L)", loc="left")
    a = ax[2, 1]; a.set_xlim(0, tm)
    if CS.D_IDC[0] in lg:
        t4, v4 = _arr(lg[CS.D_IDC[0]]); _band(a, 85, 100, B_BAD, "> 85 %: brak zapasu"); a.plot(*_thin((t4 - t0) / 60, v4), color=S1, lw=0.6)
        a.set_ylim(0, max(100, v4.max() * 1.05)); _head(a, f"IDC – wypełnienie wtrysku: max {v4.max():.0f} %")
    else:
        a.set_title("IDC – wypełnienie wtrysku: brak danych", loc="left")
    a.set_ylabel("%"); a.set_xlabel("min"); _marks(a, log, t0, False)
    return _save(fig, path)


# ------------------------------------------------------------------ hamownia i przyspieszenie
DYNO_NOTE = ("Szacunek z rozpędzania: moc na kołach = (masa × δ × a + toczenie + powietrze) × v;  moc silnika = moc na kołach ÷ (1 − straty);  "
             "moment = KM × 7023,5 / RPM")


def _dyno_ax(a, runs, best):
    """Krzywe jak na hamowni: KM i Nm na jednej skali. Najlepszy przejazd gruba linia, pozostale cienkie."""
    lab = "pozostałe przejazdy"
    for d in runs:
        if d is best:
            continue
        x = [p[0] for p in d["pts"]]; a.plot([], [], color=INK2, lw=0.9, label=lab); lab = None
        a.plot(x, [p[1] for p in d["pts"]], color=S2, lw=0.9, alpha=0.45); a.plot(x, [p[2] for p in d["pts"]], color=S1, lw=0.9, alpha=0.45)
    x = [p[0] for p in best["pts"]]
    a.plot(x, [p[1] for p in best["pts"]], color=S2, lw=2.4, label="moc [KM]"); a.plot(x, [p[2] for p in best["pts"]], color=S1, lw=2.4, label="moment [Nm]")
    if any(p[3] is not None for p in best["pts"]):
        a.plot(x, [p[3] for p in best["pts"]], color=S2, lw=1.4, ls=":", label="moc z MAP [KM]")
    a.plot([P.RATED_RPM], [P.RATED_PS], marker="*", ms=11, color=INK, ls="none", label=f"katalog {P.RATED_PS:.0f} KM / {P.RATED_NM:.0f} Nm")
    a.plot([P.RATED_NM_RPM], [P.RATED_NM], marker="*", ms=11, color=INK, ls="none")
    top = max([p[2] for d in runs for p in d["pts"]] + [p[1] for d in runs for p in d["pts"]] + [P.RATED_NM]) * 1.14
    for key, rk, unit, col in (("ps", "ps_rpm", "KM", S2), ("nm", "nm_rpm", "Nm", S1)):
        a.plot([best[rk]], [best[key]], "o", color=col, ms=8, mec=SURF, mew=1.5, zorder=6)
        a.annotate(f"{best[key]:.0f} {unit} @ {best[rk]:.0f}", (best[rk], best[key]), xytext=(-6, 11), textcoords="offset points",
                   ha="right", fontsize=10, fontweight="bold", color=INK, zorder=7)
    a.set_ylim(0, top); a.set_xlim(max(0, min(p[0] for d in runs for p in d["pts"]) - 300), max(6600, max(p[0] for d in runs for p in d["pts"]) + 300))
    a.set_xlabel("RPM"); a.set_ylabel("KM  /  Nm")


@_locked
def fig_dyno(runs, path, title, note="", res=None):
    """runs: wyniki power_calc.road_dyno. 5.15: gruba linia = wynik (srednia z par albo najlepszy przejazd) z pasmem niepewnosci."""
    best = res or P.dyno_result(runs)
    _, fig, a = _fig(1, 1, (13, 7.5), f"Hamownia drogowa · {title}", note or DYNO_NOTE)
    _dyno_ax(a, runs, best); x = [p[0] for p in best["pts"]]
    for j, col in ((1, S2), (2, S1)):
        h = [q if j == 1 else q * 7023.5 / r for q, r in zip(best["half"], x)]
        a.fill_between(x, [p[j] - q for p, q in zip(best["pts"], h)], [p[j] + q for p, q in zip(best["pts"], h)], color=col, alpha=0.18, lw=0)
    _head(a, f"Moc {best['ps']:.0f} ± {best['ps_pm']:.0f} KM @ {best['ps_rpm']:.0f} rpm · moment {best['nm']:.0f} ± {best['nm_pm']:.0f} Nm @ {best['nm_rpm']:.0f} rpm · ocena {best['grade']}   "
             f"({'para przejazdów, ' if best['pair'] else ''}{best['gear']}. bieg, {best['dur']:.1f} s, {best['n']} próbek; masa {P.CFG['car_mass']:.0f} kg, straty {P.CFG['drive_loss']:.0f} %)", ncol=6)
    return _save(fig, path)


def fig_hamownia(log, path, title):
    runs = [d for d in P.pulls_from_log(log) if d["pts"][-1][0] - d["pts"][0][0] >= 700]
    if not runs:
        return None
    return fig_dyno(runs, path, title + f" · rozpędzania z pełnym gazem: {len(runs)}")


@_locked
def fig_accel(runs, path, title):
    """runs: [{'spd': (t, v), 'rpm': (t, v), 'res': accel_times}] - predkosc od ruszenia + tabela czasow."""
    _, fig, ax = _fig(1, 2, (15, 7), f"Przyspieszenie · {title}", "Prędkość z ECU (PID 0D, co 1 km/h); czasy z interpolacji między próbkami", width_ratios=[1.7, 1])
    cols = (S1, S2, S3, S4, S5); a = ax[0]; tmax = 0
    for i, r in enumerate(runs[-5:]):
        t0 = r["res"].get("t0", r["spd"][0][0]); x = [t - t0 for t in r["spd"][0]]
        q = [(p, v) for p, v in zip(x, r["spd"][1]) if p >= -0.5]
        if q:
            tmax = max(tmax, q[-1][0]); a.plot(*zip(*q), color=cols[i], lw=2, marker="o", ms=3, label=f"przejazd {r.get('nr', i + 1)}")
    for lim in (50, 100):
        a.axhline(lim, color=INK2, lw=0.8, ls="--")
    a.set_xlim(0, max(tmax * 1.02, 1)); a.set_ylim(bottom=0); a.set_xlabel("s"); a.set_ylabel("km/h"); _head(a, "Prędkość od ruszenia", ncol=5)
    b = ax[1]; b.axis("off"); rows = []
    keys = [k for k in P.ACC_TARGETS if any(k in r["res"] for r in runs)]
    for k in keys:
        rows.append([f"{k[0]}–{k[1]} km/h"] + [f"{r['res'][k]:.1f} s" if k in r["res"] else "–" for r in runs[-5:]])
    for goal, lab in ((100.0, "100 m"), (402.3, "402 m")):
        if any(goal in r["res"].get("dist", {}) for r in runs):
            rows.append([lab] + ["{:.1f} s · {:.0f} km/h".format(*r["res"]["dist"][goal]) if goal in r["res"].get("dist", {}) else "–" for r in runs[-5:]])
    if rows:
        tb = b.table(cellText=rows, colLabels=[""] + [f"nr {r.get('nr', i + 1)}" for i, r in enumerate(runs[-5:])], loc="upper center", cellLoc="center")
        tb.auto_set_font_size(False); tb.set_fontsize(11); tb.scale(1, 2.2)
        for (rr, cc), cell in tb.get_celld().items():
            cell.set_facecolor(SURF); cell.set_edgecolor(GRID); cell.get_text().set_color(INK2 if rr == 0 or cc == 0 else INK)
    b.set_title("Czasy", loc="left")
    return _save(fig, path)


FIGS = (("1_przebieg", fig_przebieg), ("2_biegi", fig_biegi), ("3_styl_jazdy", fig_styl),
        ("4_zdrowie_silnika", fig_zdrowie), ("5_moc_spalanie", fig_moc), ("6_hamownia", fig_hamownia))


@_locked
def make_all(log, out_dir, title="", out=print):
    """Generuje wszystkie wykresy. Zwraca liste sciezek PNG. Blad jednego wykresu nie zatrzymuje reszty."""
    try:
        _plt()
    except ImportError as ex:
        raise ImportError("Brak matplotlib/numpy. W konsoli: py -3.12 -m pip install matplotlib "
                          "(start.bat robi to sam).") from ex
    log = dict(log)
    try:
        CS.add_virtual(log)
    except Exception as ex:
        out(f"  (wartości wyliczane pominięte: {type(ex).__name__}: {ex})")
    os.makedirs(out_dir, exist_ok=True); paths = []
    for name, fn in FIGS:
        p = os.path.join(out_dir, name + ".png")
        try:
            r = fn(log, p, title)
            if r:
                paths.append(r); out(f"  wykres: {os.path.basename(p)}")
        except Exception as ex:
            out(f"  ! wykres {name}: {type(ex).__name__}: {ex}")
            try:                                          # pod blokada: zamyka tylko figury tego wywolania
                import matplotlib.pyplot as plt
                plt.close("all")
            except Exception as ex2:
                out(f"  (zamykanie figur: {ex2})")
    return paths
