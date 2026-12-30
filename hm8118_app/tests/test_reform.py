"""Reforming with the simulated DP832A (accelerated clock)."""
import os, sys, tempfile, threading
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import reform_dp832 as r


class Clock:
    t = 0.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s


def run(target=25, c=470, stop=None, hook=None, csv_path=None, **kw):
    ck = Clock(); psu = r.SimDP832(c, ck, **kw); p = dict(r.DEFAULTS)
    samples = []
    def on(*a):
        samples.append(a)
        if hook: hook(psu, samples)
    res = r.run_profile(psu, p, target, c, on, stop, ck, ck.sleep, csv_path, dt=1.0)
    return res, psu, samples


def test_full_run_and_csv():
    path = os.path.join(tempfile.mkdtemp(), "a.csv")
    res, psu, s = run(csv_path=path)
    assert res["result"] == "done" and abs(res["v"] - 25) < 0.1 and not psu.out, res
    v = [x[2] for x in s]
    assert v == sorted(v) and max(v) == 25 and max(b - a for a, b in zip(v, v[1:])) <= 1 + 1e-9
    assert max(x[4] for x in s) <= 5e-3 + 1e-9
    hold = [x[0] for x in s if x[1] == "hold"]; assert hold[-1] - hold[0] >= 299
    assert ":OUTP CH1,OFF" == psu.log[0] and any(x.startswith(":OUTP:OVP:VAL CH1,26.75") for x in psu.log)
    assert psu.log.index(":OUTP:OCP CH1,ON") < psu.log.index(":OUTP CH1,ON")
    assert len(open(path, encoding="utf-8-sig").read().splitlines()) == len(s) + 1
    assert "indication only" in res["text"]


def test_short():
    res, psu, s = run(short=True)
    assert res["result"] == "stall" and not psu.out and 600 <= s[-1][0] < 620 and "short circuit" in res["text"]


def test_stop():
    ev = threading.Event()
    res, psu, _ = run(stop=ev, hook=lambda p, s: ev.set() if len(s) == 10 else None)
    assert res["result"] == "stopped" and not psu.out


def test_usb_error_switches_off():
    """One failed transfer in the middle: the exception is passed on, but the output is off."""
    def hook(psu, s):
        if len(s) == 5: raise OSError("USB")
    ck = Clock(); psu = r.SimDP832(470, ck)
    n = []
    def on(*a):
        n.append(a); hook(psu, n)
    try:
        r.run_profile(psu, dict(r.DEFAULTS), 25, 470, on, None, ck, ck.sleep, dt=1.0); assert False
    except OSError:
        pass
    assert not psu.out


def test_dead_supply_is_reported():
    """The supply stops answering: the user must be told that the output may still be on."""
    try:
        run(hook=lambda p, s: setattr(p, "fail", len(s) >= 5)); assert False
    except r.ReformError as e:
        assert "OUTPUT MAY STILL BE ON" in str(e)


def test_params():
    p = dict(r.DEFAULTS); r.check_params(p, 25, 25)
    for tgt, rated, kw in ((35, 50, {}), (25, 16, {}), (0, 25, {}), (float("nan"), 25, {}), (10, 25, {"channel": "CH3"}),
                           (25, 25, {"i_step_ma": 5.0}), (25, 25, {"dv": 0.0})):
        try:
            r.check_params(dict(p, **kw), tgt, rated)
        except r.ReformError:
            continue
        raise AssertionError((tgt, rated, kw))
    assert r.leakage_limit_uA(10, 16) == 3.0 and r.leakage_limit_uA(1000, 35) == 350


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"): f(); print("PASS", k)
