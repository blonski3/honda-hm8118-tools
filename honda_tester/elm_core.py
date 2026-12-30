"""
elm_core.py - ELM327 (Bluetooth COM, RFCOMM, USB), symulator ELM, wspolne backendy (KKL / ELM), kody bledow, benchmarki,
diagnoza ELM, protokol Hondy przez ELM (wszystkie warianty wejscia), test ELD, sondy O2, przyspieszenie i hamownia drogowa,
baza czujnikow jak w Car Scannerze oraz most Wi-Fi: Car Scanner na telefonie <- aplikacja (udaje ELM327) <- KKL (Honda).
"""
import ast, math, random, re, select, socket, time
import kline_core as K
import cs_csv as CS
import power_calc as P
from kline_core import hx, parse_hex
from collections import deque

def atrv_volts(resp):
    """Napiecie z odpowiedzi ATRV (lista linii albo tekst) -> float V albo None.
    Klon zwraca czasem znak ':' zamiast '10' (27.12: ':.0V' = 10,0 V); ';' = 11. Bez litery V (np. '?') -> None."""
    txt = " ".join(resp) if isinstance(resp, (list, tuple)) else str(resp or "")
    m = re.search(r"([0-9:;]+)(?:[.,](\d+))?V", txt.upper().replace(" ", ""))
    if not m or not m.group(1):
        return None
    ip = m.group(1)
    if not ip[1:].isdigit() and len(ip) > 1:
        return None
    lead = ord(ip[0]) - 48                                  # '0'..'9' -> 0..9, ':' -> 10, ';' -> 11 ...
    try:
        v = float(f"{lead}{ip[1:]}.{m.group(2) or '0'}") if lead >= 10 else float(f"{ip}.{m.group(2) or '0'}")
    except ValueError:
        return None
    return v if 0.0 < v < 30.0 else None


# ------------------------------------------------------------------ transports
class RfcommSerial:
    """Direct Bluetooth RFCOMM (no COM port). Needs Python with socket.AF_BLUETOOTH (Windows: Python 3.9+)."""
    def __init__(self, mac, channel=1):
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise OSError("Ten Python nie ma AF_BLUETOOTH - uzyj portu COM z parowania Bluetooth")
        self.s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        self.s.settimeout(8); self.s.connect((mac, channel))
        self.s.settimeout(2)          # zapis (sendall) najdalej 2 s, potem wyjatek = zerwane polaczenie
        self.buf = bytearray(); self.timeout = 0.005; self.baudrate = 38400; self.port = f"BT {mac}"

    def _fill(self, wait=0.0):
        r, _, _ = select.select([self.s], [], [], wait)
        if r:
            try:
                d = self.s.recv(4096)
            except (BlockingIOError, socket.timeout):
                return
            if not d:                                    # druga strona zamknela polaczenie
                raise K.LinkLost("Bluetooth: polaczenie zamkniete przez adapter")
            self.buf += d

    @property
    def in_waiting(self):
        self._fill(); return len(self.buf)

    def read(self, n=1):
        if not self.buf:
            self._fill(self.timeout)
        out = bytes(self.buf[:n]); del self.buf[:n]; return out

    def write(self, data):
        self.s.sendall(data); return len(data)

    def reset_input_buffer(self):
        self._fill(); self.buf.clear()

    def flush(self):
        pass

    def close(self):
        self.s.close()

class SimElm:
    """ELM327 v1.5 clone over Bluetooth, connected to the simulated ECU (ISO 9141-2).
    Timing model: BT ~12 ms each way, ISO request ~45 ms, P3 >= 55 ms, end-of-response wait by ATST/adaptive
    unless response count digit is given (e.g. 010C1)."""
    HONDA_OK = False        # True = klon poprawnie nadaje ramke AF i pokazuje odpowiedzi (sprawdzenie sciezki "dziala")

    PP14 = {"val": 0x50, "on": False, "sv": 0x50}     # pamiec EEPROM symulatora (przetrwa ATZ, jak w ELM)

    def __init__(self):
        self.honda = False
        self.timeout = 0.005; self.baudrate = 38400; self.port = "SIM-ELM"
        self.rx = bytearray(); self.pending = []; self.tx = bytearray(); self.t0 = time.time()
        self.busy_until = 0.0; self._defaults(); K.sim_reset()

    def _defaults(self):
        self.echo = True; self.headers = False; self.spaces = True; self.st = 0x32; self.at = 1
        self.proto = "0"; self.inited = False; self.baud_k = 10400; self.bi = False; self.last_bus = 0.0
        self.hdr = "686AF1"
        pp = SimElm.PP14; self.p4 = (pp["sv"] if pp["on"] else 0x50) * 0.0001   # odstep miedzy bajtami [s], wazny po ATZ

    def _queue(self, delay, text):
        start = max(time.perf_counter(), self.busy_until) + delay
        self.busy_until = start
        self.pending.append((start, text.encode()))

    def _pump(self):
        now = time.perf_counter(); keep = []
        for t, d in self.pending:
            (self.rx.extend(d) if t <= now else keep.append((t, d)))
        self.pending = keep

    @property
    def in_waiting(self):
        self._pump(); return len(self.rx)

    def read(self, n=1):
        self._pump()
        if not self.rx:
            time.sleep(self.timeout); self._pump()
        out = bytes(self.rx[:n]); del self.rx[:n]; return out

    def reset_input_buffer(self):
        self._pump(); self.rx.clear()

    def flush(self):
        pass

    def close(self):
        pass

    def write(self, data):
        self._pump()
        if self.pending:                 # jak prawdziwy ELM - znak w trakcie pracy przerywa (STOPPED), znak ginie
            self.pending.clear(); self.busy_until = 0.0
            self._queue(0.01, "STOPPED\r\r>"); return len(data)
        self.tx += data
        while b"\r" in self.tx:
            i = self.tx.index(b"\r"); c = self.tx[:i].decode(errors="ignore").strip().upper().replace(" ", "")
            del self.tx[:i + 1]
            self._cmd(c)
        return len(data)

    def _fmt(self, b):
        return (" " if self.spaces else "").join(f"{x:02X}" for x in b)

    def _reply(self, c, lines, delay):
        pre = (c + "\r") if self.echo else ""
        self._queue(delay, pre + "\r".join(lines) + "\r\r>")

    def _cmd(self, c):
        bt = 0.024
        if c.startswith("AT"):
            a = c[2:]
            if a in ("Z", "WS"):
                self._defaults(); self._reply(c, ["", "ELM327 v1.5"], 0.6 if a == "Z" else 0.2); return
            if a == "D":
                self._defaults(); self._reply(c, ["OK"], bt); return
            if a == "I":
                return self._reply(c, ["ELM327 v1.5"], bt)
            if a == "@1":
                return self._reply(c, ["OBDII to RS232 Interpreter"], bt)
            if a == "RV":
                return self._reply(c, [f"{K.sim_state(time.time() - self.t0)['volt'] + random.random() * 0.1 - 0.05:.1f}V"], bt)
            if a == "DP":
                return self._reply(c, [("AUTO, " if self.proto == "0" else "") + "ISO 9141-2"], bt)
            if a == "DPN":
                return self._reply(c, [("A" if self.proto == "0" else "") + "3"], bt)
            if a == "KW":
                return self._reply(c, ["1:08 2:08" if self.inited else "NO DATA"], bt)
            m = {"E0": ("echo", False), "E1": ("echo", True), "H0": ("headers", False), "H1": ("headers", True),
                 "S0": ("spaces", False), "S1": ("spaces", True)}
            if a in m:
                setattr(self, *m[a]); return self._reply(c, ["OK"], bt)
            if a in ("AT0", "AT1", "AT2"):
                self.at = int(a[2]); return self._reply(c, ["OK"], bt)
            if a.startswith("ST") and len(a) == 4:
                self.st = int(a[2:], 16) or 0x32; return self._reply(c, ["OK"], bt)
            if a.startswith("SP") or a.startswith("TP"):
                self.proto = a[-1]; self.inited = False; self.bi = False; return self._reply(c, ["OK"], bt)
            if a.startswith("IB"):
                self.baud_k = {"10": 10400, "96": 9600, "48": 4800}.get(a[2:], 10400); return self._reply(c, ["OK"], bt)
            if a == "BI":
                self.bi = True; return self._reply(c, ["OK"], bt)
            if a == "PC":
                self.inited = False; self.bi = False; return self._reply(c, ["OK"], bt)
            if a == "SI":
                self.inited = True; self.last_bus = time.perf_counter(); return self._reply(c, ["BUS INIT: OK"], bt + 2.9)
            if a.startswith("TA") and len(a) == 4:
                self.hdr = self.hdr[:4] + a[2:]; return self._reply(c, ["OK"], bt)
            if a == "PPS":
                pp = SimElm.PP14
                return self._reply(c, [f"10:0D F  11:00 F  12:FF F  13:32 F", f"14:{pp['sv']:02X} {'N' if pp['on'] else 'F'}  15:0A F  16:FF F  17:92 F"], bt)
            if a.startswith("PP14SV") and len(a) == 8:
                SimElm.PP14["sv"] = int(a[6:], 16); return self._reply(c, ["OK"], bt)
            if a in ("PP14ON", "PP14OFF"):
                SimElm.PP14["on"] = a.endswith("ON"); return self._reply(c, ["OK"], bt)
            if a == "BD":                                    # jak w logu 27.12 - same zera
                return self._reply(c, [" ".join(["00"] * 13)], bt)
            if a.startswith("SH"):
                self.hdr = a[2:]
            if a in ("L0", "L1", "AL", "NL", "CAF0", "CAF1", "M0", "AR", "R0", "R1") or a.startswith(("SH", "SW", "SR", "KW")):
                return self._reply(c, ["OK"], bt)
            return self._reply(c, ["?"], bt)
        if c.startswith("ST"):
            return self._reply(c, ["?"], bt)
        if not c or any(ch not in "0123456789ABCDEF" for ch in c):
            return self._reply(c, ["?"], bt)
        rc = None
        if len(c) % 2:
            rc = int(c[-1]); c = c[:-1]
        req = bytes.fromhex(c); lines = []; delay = bt
        if self.HONDA_OK:
            if time.perf_counter() - self.last_bus > 5.0:
                self.honda = False
            fr = bytes.fromhex(self.hdr) + req
            if fr == K.HONDA_WAKE_F5[:-1]:
                self.honda = True; self.inited = True; self.last_bus = time.perf_counter()
                return self._reply(c, ["48 6B 10 EF B2"], bt + 0.2)
            if self.honda:
                self.last_bus = time.perf_counter()
                if fr[:2] == b"\x20\x05" and len(fr) >= 5 and sum(fr[:5]) & 0xFF == 0 or fr[:4] == b"\x20\x05\x50\x0B":
                    a0, n0 = fr[2], fr[3]; m = K.sim_honda_mem(time.time() - self.t0)
                    r = bytes([0, n0 + 3]) + bytes(m[a0:a0 + n0]); r += bytes([(0x100 - sum(r)) & 0xFF])
                    return self._reply(c, [hx(r) + " <DATA ERROR"], bt + 0.1)
                return self._reply(c, ["NO DATA"], bt + 0.2)
        if self.baud_k != 10400 or self.bi:
            return self._reply(c, ["NO DATA"], bt + 0.3)
        if self.proto not in ("0", "3"):
            return self._reply(c, ["BUS INIT: ...ERROR"], bt + 3.0)
        if not self.inited:
            delay += 2.9; lines.append("BUS INIT: ...OK"); self.inited = True
        now = time.perf_counter(); p3 = max(0.0, 0.055 - (now - self.last_bus))
        delay += p3 + 0.045
        resp = K.sim_ecu(req, time.time() - self.t0) if not (req[0] == 1 and len(req) > 2) and self.hdr == "686AF1" else None
        delay += (len(req) - 2) * (0.00096 + self.p4)    # czas nadawania zalezy od dlugosci ramki i odstepu P4
        if self.p4 < 0.0045 and random.random() < 0.3:   # ECU gubi ramki przy zbyt krotkim odstepie (ponizej normy)
            resp_lost = True
        else:
            resp_lost = False

        wait = {0: self.st * 0.004, 1: 0.065, 2: 0.045}[self.at]
        if resp_lost:
            resp = None
        if resp is None:
            delay += max(self.st * 0.004, 0.1)
            lines.append("NO DATA")
        elif self.at == 0 and self.st * 0.004 < 0.035:
            delay += self.st * 0.004; lines.append("NO DATA")
        else:
            fr = bytes([0x48, 0x6B, 0x10]) + resp; fr += bytes([sum(fr) & 0xFF])
            lines.append(self._fmt(fr if self.headers else resp))
            if rc is None:
                delay += wait
        self.last_bus = now + delay
        self._reply(c + (str(rc) if rc else ""), lines, delay)

def open_elm(port, sim=False, baud=38400, mac=""):
    if sim:
        return SimElm()
    if mac:
        return RfcommSerial(mac)
    import serial
    return serial.Serial(port, baud, timeout=0.005, write_timeout=2)   # zapis nie zawiesi sie po zerwaniu BT

# ------------------------------------------------------------------ ELM link
NOISE = ("SEARCHING", "BUS INIT", "OK", "STOPPED", "ELM327", ">")

class ElmLink:
    SILENT_LIMIT = 3          # tyle komend z rzedu bez ANI JEDNEGO bajtu = adapter zniknal

    def __init__(self, ser, out=print):
        self.ser = ser; self.out = out; self.headers = False; self.version = ""; self.rc = None; self.silent = 0
        self.abort = None          # funkcja zwracajaca True po nacisnieciu Stop
        self.bus_used = False      # czy od ostatniego ATPC poszlo cos do ECU (sesja moze byc otwarta)

    def wait(self, s):
        """czekanie przerywane Stopem. Zwraca False, gdy przerwano."""
        end = time.perf_counter() + s
        while time.perf_counter() < end:
            if self.abort and self.abort():
                return False
            time.sleep(0.05)
        return True

    def close_session(self, quiet_s=5.5):
        """ATPC + czekanie, az ECU samo zamknie sesje (P3max = 5 s). Bez tego nowa inicjalizacja
        (ATSP4/5, ATBI, ponowne 0100) moze dostac falszywe 'BUS INIT: ...ERROR'."""
        self.cmd("ATPC")
        if self.bus_used:
            self.out(f"  (czekam {quiet_s:.1f} s, az ECU zamknie poprzednia sesje)")
            self.wait(quiet_s)
        self.bus_used = False

    def _io(self, fn, *a):
        try:
            return fn(*a)
        except K.LinkLost:
            raise
        except (OSError, ValueError, TypeError) as ex:       # pyserial: SerialException (OSError), zamkniety port
            raise K.LinkLost(f"port: {ex}") from ex

    def _drain(self, max_s=1.5):
        """po TIMEOUT adapter moze jeszcze pracowac. CR przerywa go (STOPPED) i czekamy na '>',
        zeby kolejna komenda nie dostala cudzej odpowiedzi."""
        # spacja zamiast CR. Sam CR na wolnym ELM POWTARZA ostatnia komende (np. 04).
        # Kazdy znak przerywa zajety ELM, a spacja w kolejnej komendzie jest ignorowana.
        self._io(self.ser.write, b" "); t = time.perf_counter(); buf = bytearray()
        while time.perf_counter() - t < max_s:
            n = self._io(lambda: self.ser.in_waiting)
            if n:
                buf += self._io(self.ser.read, n)
                if b">" in buf:
                    break
            else:
                time.sleep(0.005)
        self._io(self.ser.reset_input_buffer)
        return bool(buf)

    def cmd(self, s, timeout=6.0):
        """Send command, return (lines, ms). Lines exclude echo and prompt."""
        self._io(self.ser.reset_input_buffer)
        t = time.perf_counter(); self._io(self.ser.write, (s + "\r").encode())
        u0 = s.upper().replace(" ", "")
        if u0 and not u0.startswith(("AT", "ST")):
            self.bus_used = True
        buf = bytearray()
        while time.perf_counter() - t < timeout:
            # Stop przerywa dlugie czekanie (BUS INIT, brak odpowiedzi); krotkie komendy AT koncza sie normalnie
            if self.abort and time.perf_counter() - t > 1.0 and self.abort():
                self._drain(3.5 if self.bus_used else 1.5)
                raise K.Aborted("Stop")
            n = self._io(lambda: self.ser.in_waiting)
            if n:
                buf += self._io(self.ser.read, n)
                if b">" in buf:
                    break
            else:
                time.sleep(0.001)
        ms = (time.perf_counter() - t) * 1000
        txt = buf.decode(errors="ignore").replace(">", "").replace("\n", "\r")
        lines = [l.strip() for l in txt.split("\r") if l.strip()]
        if lines and lines[0].replace(" ", "").upper() == s.replace(" ", "").upper():
            lines = lines[1:]
        u = s.upper().replace(" ", "")
        if u in ("ATH1",):
            self.headers = True
        elif u in ("ATH0", "ATZ", "ATD", "ATWS"):
            self.headers = False
        if not (b">" in buf):
            lines.append("TIMEOUT (brak znaku >)")
            # po komendzie do ECU (moze trwac BUS INIT ok. 3 s) czekamy na '>' dluzej
            alive = self._drain(3.5 if not u.startswith(("AT", "ST")) else 1.5) or bool(buf)
            self.silent = 0 if alive else self.silent + 1
            if self.silent >= self.SILENT_LIMIT:
                self.silent = 0
                raise K.LinkLost(f"adapter nie odpowiada ({self.SILENT_LIMIT} komendy bez zadnego bajtu)")
        else:
            self.silent = 0
        return lines, ms

    def init(self, proto="3", extra="", fast=False):
        """fast=True (ponowne laczenie): krotsze limity czasu, zeby martwy adapter wykryc w ok. 10 s."""
        lines, _ = self.cmd("ATZ", 2 if fast else 4)
        self.version = " ".join(lines); self.bus_used = False
        for c in ["ATE0", "ATL0", "ATS1", "ATH0", f"ATSP{proto}"] + [x.strip() for x in extra.replace(",", ";").split(";") if x.strip()]:
            r, _ = self.cmd(c, 2 if fast else 6)
            if r and r[-1] == "?":
                self.out(f"  {c}: adapter nie obsluguje (?)")
        return self.version

    def payloads(self, lines):
        out = []
        for ln in lines:
            if any(ln.upper().startswith(n) for n in NOISE) or ":" in ln:
                ln = ln.split(":")[-1] if ":" in ln and ln.upper().startswith(("0:", "1:", "2:")) else ln
                if any(ln.upper().startswith(n) for n in NOISE):
                    continue
            b = parse_hex(ln)
            if not b:
                continue
            out.append(b[3:-1] if self.headers and len(b) >= 5 else b)
        return out

    def request(self, data, rc=None):
        rc = self.rc if rc is None else rc
        if data[0] not in (0x01, 0x02):       # 03/07/09 moga miec kilka ramek - bez limitu, bo gina kody DTC
            rc = None
        lines, ms = self.cmd(hx(bytes(data), False) + (str(rc) if rc else ""))
        return self.payloads(lines), lines, ms

# ------------------------------------------------------------------ backends
class KKLBackend:
    kind = "KKL"
    def __init__(self, ser, cfg, out):
        self.link = K.KLink(ser, cfg, out); self.emu = K.ElmEmu(self.link, out); self.ser = ser

    def set_out(self, out):
        self.link.out = out; self.emu.out = out

    def set_abort(self, fn):
        self.link.abort = fn

    def start(self, fast=False):
        return "KKL (emulator ELM w aplikacji)"

    def terminal(self, line, allow_clear=False):
        self.emu.allow_clear = allow_clear; self.emu.process(line)

    def request(self, data):
        if not self.link.ensure("3"):
            return None
        frames, _ = self.link.request(bytes(data))
        return [K.payload(f) for f in frames]

    def get_pid(self, pid):
        if not self.link.ensure("3"):
            return None
        return self.link.get_pid(pid)

    def reinit(self):
        self.link.close(); return self.link.ensure("3")

    def close(self):
        self.ser.close()

class ElmBackend:
    kind = "ELM"
    def __init__(self, ser, cfg, out):
        self.ser = ser; self.cfg = cfg; self.out = out; self.link = ElmLink(ser, out)

    def set_out(self, out):
        self.out = out; self.link.out = out

    def set_abort(self, fn):
        self.link.abort = fn

    def start(self, fast=False):
        v = self.link.init(self.cfg.get("elm_proto", "3"), self.cfg.get("elm_extra", ""), fast)
        self.link.rc = 1 if self.cfg.get("elm_rc", True) else None
        return v or "brak odpowiedzi na ATZ"

    def terminal(self, line, allow_clear=False):
        u = line.strip().upper().replace(" ", "")
        if not u:
            return
        b = parse_hex(u) if not u.startswith("AT") else None
        if b and b[0] == 0x04 and not allow_clear:
            self.out("04 wymaga potwierdzenia (przycisk Kasuj DTC lub okno potwierdzenia)"); return
        self.out(">" + line.strip())
        lines, ms = self.link.cmd(line.strip(), 10 if u in ("ATZ",) or b else 4)
        for l in lines:
            self.out(l)
            a = annotate(l, self.link.headers)
            if a:
                self.out("   \u21b3 " + a)
        self.out(f"   [{ms:.0f} ms]")

    def request(self, data):
        p, _, _ = self.link.request(data)
        return p

    def get_pid(self, pid):
        for p in self.request([0x01, pid]):
            if len(p) >= 2 and p[0] == 0x41 and p[1] == pid:
                return p[2:]
        return None

    def reinit(self):
        # najpierw jedno szybkie 0100 - gdy ECU zyje (chwilowe zaklocenie, rozruch), nie tracimy 5.5 s na ATPC + cisze
        if self.get_pid(0x00) is not None:
            return True
        self.link.close_session(); return self.get_pid(0x00) is not None

    def close(self):
        self.ser.close()

# ------------------------------------------------------------------ DTC tools (both backends)
FF_PIDS = [0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x11]

def read_dtc(be, out):
    out("=== Odczyt bledow ===")
    st = be.get_pid(0x01)
    if st:
        out(f"  status: {K.decode(0x01, st)}")
        out("  gotowosc monitorow OBD (PID 01):")
        for ln in decode_monitors(st):
            out("    " + ln)
    res = {}
    for mode, marker, label in ((0x03, 0x43, "zapisane (03)"), (0x07, 0x47, "oczekujace (07)")):
        p = be.request([mode])
        codes = K.decode_dtcs(p or [], marker); res[mode] = codes
        out(f"  {label}: " + (", ".join(codes) if codes else ("brak" if p else "NO DATA")))
    out("  freeze frame (mode 02, ramka 0):")
    any_ff = False
    # bez kodu DTC ECU zwraca pusta ramke (zera -> ECT 215 C, STFT -100 %). Takie wartosci pomijamy.
    p = be.request([0x02, 0x02, 0x00]) or []
    ff_dtc = next(((x[3] << 8) | x[4] for x in p if len(x) >= 5 and x[0] == 0x42 and x[1] == 0x02), None)
    if not ff_dtc:
        out("    brak zapisanej ramki (PID 02 = " + ("0000" if ff_dtc == 0 else "NO DATA")
            + ") - wartosci freeze frame pominiete, bo bylyby puste (zera)")
        return res
    for pid in FF_PIDS:
        p = be.request([0x02, pid, 0x00]) or []
        for x in p:
            if len(x) >= 3 and x[0] == 0x42 and x[1] == pid:
                any_ff = True
                d = x[3:]
                if pid == 0x02:
                    v = (d[0] << 8) | d[1] if len(d) >= 2 else 0
                    out(f"    DTC ktory zapisal ramke: " + ("brak" if not v else "PCBU"[v >> 14] + f"{(v >> 12) & 3}{v & 0xFFF:03X}"))
                else:
                    out(f"    {K.pid_name(pid):10s} {K.decode(pid, d)}")
    if not any_ff:
        out("    brak danych freeze frame")
    return res

def clear_dtc(be, out):
    out("=== KASOWANIE BLEDOW (04) ===")
    out("  najpierw zapis kodow i freeze frame do logu:")
    read_dtc(be, out)
    p = be.request([0x04]) if be.kind == "KKL" else None
    if be.kind == "ELM":
        lines, _ = be.link.cmd("04", 10); out("  odpowiedz: " + " | ".join(lines))
        ok = any(l.replace(" ", "").startswith("44") for l in lines)
    else:
        ok = bool(p) and any(x[:1] == b"\x44" for x in p)
        out("  odpowiedz: " + (" | ".join(hx(x) for x in p) if p else "NO DATA"))
    out("  WYNIK: " + ("ECU potwierdzilo (44). Korekty paliwa i bieg jalowy beda sie uczyc od nowa."
                       if ok else "brak potwierdzenia 44 - bledy prawdopodobnie NIE skasowane"))

# ------------------------------------------------------------------ benchmarks
def _repeat(link, req, n, rc=None, stop=lambda: False):
    ts = []; fails = 0
    for _ in range(n):
        if stop():
            break
        p, _, ms = link.request(req, rc=rc if rc is not None else 0)
        ok = any(len(x) >= 2 and x[0] == 0x40 + req[0] for x in p)
        ts.append(ms); fails += (not ok)
    return (sum(ts) / len(ts) if ts else 0), fails, len(ts)

def _restore_user_settings(be):
    """Po benchmarku adapter wraca do tego, co jest w Ustawieniach (nie zostaje w ostatnim scenariuszu)."""
    L = be.link
    extra = [x.strip() for x in be.cfg.get("elm_extra", "").replace(",", ";").split(";") if x.strip()]
    for c in ["ATAT1", "ATST32", "ATS1", "ATH0"] + extra:
        L.cmd(c)
    L.rc = 1 if be.cfg.get("elm_rc", True) else None

def bench_elm(be, out, pids, n=12, stop=lambda: False):
    try:
        return _bench_elm(be, out, pids, n, stop)
    finally:
        _restore_user_settings(be)

def _bench_elm(be, out, pids, n, stop):
    L = be.link; R = {}
    out("=== BENCHMARK ELM327 ===")
    out("1) Identyfikacja")
    for c in ("ATI", "AT@1", "STI", "STDI", "ATRV"):
        lines, ms = L.cmd(c); out(f"   {c:6s} -> {' | '.join(lines)}")
        R[c] = " ".join(lines)
    stn = not R.get("STI", "?").startswith("?")
    out("2) Obsluga komend (OK = dziala, ? = brak w tym adapterze)")
    caps = {}
    for c in ("ATAT0", "ATAT1", "ATAT2", "ATST32", "ATIB96", "ATIB10", "ATSH686AF1", "ATKW", "ATCAF1", "ATS0", "ATS1"):
        lines, _ = L.cmd(c); caps[c] = "?" not in lines; out(f"   {c:11s} {'OK' if caps[c] else '?'}")
    L.cmd("ATAT1"); L.cmd("ATST32"); L.cmd("ATS1"); L.cmd("ATH0")
    out("3) Opoznienie samego adaptera/Bluetooth (ATI x10, bez auta)")
    bt = [L.cmd("ATI")[1] for _ in range(10)]; R["bt_ms"] = sum(bt) / len(bt)
    out(f"   srednio {R['bt_ms']:.0f} ms na komende (to koszt BT/USB, nie K-line)")
    out("4) Inicjalizacja magistrali (0100)")
    lines, ms = L.cmd("0100", 12); out(f"   {' | '.join(lines)}  [{ms:.0f} ms]")
    if not any(l.replace(" ", "").startswith("4100") for l in lines):
        out("   brak polaczenia z ECU - dalsze testy przerwane"); return R
    out(f"5) Scenariusze odczytu 010C, {n} powtorzen kazdy")
    sc = []
    def run(name, setup, rc=None):
        if stop():
            return
        for c in setup:
            L.cmd(c)
        avg, f, cnt = _repeat(L, [0x01, 0x0C], n, rc, stop)
        sc.append((name, avg, f, cnt, setup, rc)); out(f"   {name:38s} {avg:6.0f} ms   bledy {f}/{cnt}")
    run("A: domyslne (ATAT1, ATST32)", ["ATAT1", "ATST32"])
    run("B: A + oczekiwana liczba odpowiedzi (010C1)", ["ATAT1", "ATST32"], 1)
    if caps.get("ATAT2"):
        run("C: adaptive ATAT2", ["ATAT2", "ATST32"])
    if caps.get("ATAT0"):
        for st in ("32", "19", "16", "10", "0C", "08"):            # 08, 16, 32 = opcje z listy Car Scannera
            run(f"D: ATAT0 + ATST{st} ({int(st, 16) * 4} ms){' [CS]' if st in ('08', '16', '32') else ''}",
                ["ATAT0", f"ATST{st}"])
    run("E: najlepsze + ATS0 (bez spacji)", ["ATAT1", "ATST32", "ATS0"], 1)
    L.cmd("ATS1")
    out("6) Wiele PID-ow w jednym zapytaniu (010C0B)")
    lines, ms = L.cmd("010C0B", 6); mp = any(l.replace(" ", "").startswith("410C") for l in lines)
    out(f"   {' | '.join(lines)} -> {'DZIALA' if mp else 'nieobslugiwane (normalne dla ISO 9141-2)'}")
    good = [s for s in sc if s[2] == 0 and s[3] > 0]
    best = min(good, key=lambda s: s[1]) if good else None
    stable_st = [s for s in sc if s[0].startswith("D") and s[2] == 0]
    min_st = min(stable_st, key=lambda s: s[1]) if stable_st else None
    if best:
        for c in best[4]:
            L.cmd(c)
        L.rc = best[5]
    out(f"7) Cykl zestawu PID-ow {' '.join(f'{p:02X}' for p in pids)} z najlepszym ustawieniem")
    per = {}
    t0 = time.perf_counter(); cyc = 0
    while time.perf_counter() - t0 < 8 and not stop():
        for p in pids:
            _, _, ms = L.request([0x01, p]); per.setdefault(p, []).append(ms)
        cyc += 1
    el = time.perf_counter() - t0
    for p, ts in per.items():
        out(f"   01{p:02X} {K.pid_name(p):8s} {sum(ts) / len(ts):5.0f} ms")
    cyc_ms = el / max(cyc, 1) * 1000
    out(f"   cykl {cyc_ms:.0f} ms -> kazdy PID odswiezany co {cyc_ms / 1000:.2f} s")
    # recommendations
    rec = ["", "=== REKOMENDACJE DLA CAR SCANNER (na podstawie pomiarow) ==="]
    a = next((s for s in sc if s[0].startswith("A")), None); b = next((s for s in sc if s[0].startswith("B")), None)
    if a and b and b[2] == 0:
        gain = a[1] - b[1]
        rec.append(f"- Liczba odpowiedzi (010C1): zysk {gain:.0f} ms na zapytanie w tym tescie "
                   f"({'warto' if gain > 10 else 'bez znaczenia'}; jesli Car Scanner ma taka opcje).")
    if min_st:
        st_hex = min_st[4][1][4:]; st_ms = int(st_hex, 16) * 4
        rec.append(f"- Najnizszy stabilny ATST przy ATAT0: {st_hex} hex ({st_ms} ms). Car Scanner: Settings -> Adapter "
                   f"ELM327 -> ECU connection settings -> 'ELM327 send ATST command' (po zmianie polacz sie ponownie).")
    if best:
        rec.append(f"- Najszybszy stabilny scenariusz: {best[0]} = {best[1]:.0f} ms/zapytanie.")
    cs = {x[4][1][4:]: x for x in sc if x[0].startswith("D")}
    cs_ok = [k for k in ("08", "16", "32") if k in cs and cs[k][2] == 0]
    if cs_ok:
        pick = "16" if "16" in cs_ok else cs_ok[-1]
        meas = ", ".join(f"{k}: {cs[k][1]:.0f} ms{'' if cs[k][2] == 0 else ' BLEDY'}" for k in ("08", "16", "32") if k in cs)
        note = ("08 tez przeszlo bez bledow, ale bez zapasu" if "08" in cs_ok else "08 dawalo bledy - nie uzywaj")
        t_ok = [cs[k][1] for k in cs_ok]
        if a and max(t_ok + [a[1]]) - min(t_ok + [a[1]]) < 15:      # ATST nie zmienia czasu (tak bylo 27.12)
            rec.append(f"- Car Scanner, 'ELM327 send ATST command': zostaw \"Don't send\". ATST nie zmienia czasu (pomiar {meas}, "
                       f"domyslne {a[1]:.0f} ms), a wieksza wartosc jest bezpieczniejsza.")
        else:
            rec.append(f"- Car Scanner, lista ATST (0, 8, 16, 32, 48, 64, 96, FF): wybierz {pick} "
                       f"(ATST{pick} = {int(pick, 16) * 4} ms; pomiar {meas}). {note}.")
        rec.append("- 48/64/96/FF = tylko dluzsze czekanie (wolniej). 0 - nie testowane (prawdopodobnie bez komendy ATST).")
    rec.append(f"- Multi-PID: {'mozna wlaczyc' if mp else 'WYLACZ (ECU nie obsluguje)'}.")
    rec.append(f"- Adapter: {R.get('ATI', '?')}{' (STN - mozliwe dodatkowe przyspieszenia)' if stn else ''}; "
               f"koszt BT {R['bt_ms']:.0f} ms z kazdego zapytania.")
    if best:
        for k in (2, 4, 6, 8):
            rec.append(f"- {k} PID-y -> kazdy ok. co {k * best[1] / 1000:.2f} s (w tej aplikacji; Car Scanner bywa wolniejszy)")
    rec.append("- Protokol: ISO 9141-2 (5 baud init, 10.4 kbaud) na stale (ATSP3), bez automatycznego szukania. "
               "KWP (ATSP4/5, naglowki 81/82/C1...) - nie: ECU odpowiada KB 08 08, fast init nie dziala.")
    for r in rec:
        out(r)
    R["recommendations"] = rec
    return R

def bench_kkl(be, out, n=10, stop=lambda: False):
    L = be.link; cfg = L.cfg; orig = (cfg.get("p4_ms", 5), cfg.get("gap_ms", 60)); res = []
    out("=== BENCHMARK KKL: czasy surowej K-line (010C) ===")
    out("Uwaga: wartosci ponizej normy ISO (P4 < 5 ms, P3 < 55 ms) to test tolerancji ECU.")
    if not L.ensure("3"):
        out("  brak inicjalizacji"); return
    for p4, gap in ((5, 60), (2, 60), (0, 60), (5, 40), (0, 40), (0, 25)):
        if stop():
            break
        cfg["p4_ms"], cfg["gap_ms"] = p4, gap; ts = []; f = 0
        for _ in range(n):
            t = time.perf_counter(); d = L.get_pid(0x0C); ts.append((time.perf_counter() - t) * 1000); f += d is None
            if d is None and not L.ensure("3"):
                break
        avg = sum(ts) / len(ts); res.append((p4, gap, avg, f))
        out(f"  P4={p4:2d} ms  cisza={gap:2d} ms  -> {avg:5.0f} ms/zapytanie  bledy {f}/{len(ts)}")
    cfg["p4_ms"], cfg["gap_ms"] = orig
    good = [r for r in res if r[3] == 0]
    if good:
        b = min(good, key=lambda r: r[2])
        out(f"  Najszybsze stabilne: P4={b[0]} ms, cisza={b[1]} ms -> {b[2]:.0f} ms. Ustawienia przywrocone do {orig}.")
        out("  To pokazuje gorna granice predkosci ECU - ELM/Car Scanner nie zejda ponizej tej wartosci.")

def scan_all(be, out, stop=lambda: False):
    """Generic: supported PIDs + one-shot read (works on ELM and KKL)."""
    out(f"=== Obslugiwane PID-y i odczyt ({be.kind}) ===")
    sup = []; base = 0
    while base <= 0xC0 and not stop():
        d = be.get_pid(base)
        if d is None or len(d) < 4:
            out(f"  01{base:02X}: NO DATA"); break
        out(f"  01{base:02X}: {hx(d[:4])}")
        mask = int.from_bytes(d[:4], "big")
        sup += [base + i + 1 for i in range(32) if mask & (1 << (31 - i))]
        if base + 0x20 not in sup:
            break
        base += 0x20
    sup = [p for p in sup if p % 0x20]
    out("  " + " ".join(f"{p:02X}" for p in sup))
    for p in sup:
        if stop():
            break
        t = time.perf_counter(); d = be.get_pid(p); dt = (time.perf_counter() - t) * 1000
        out(f"  01{p:02X} {K.pid_name(p):10s} {K.decode(p, d) if d is not None else 'NO DATA':30s} ({dt:.0f} ms)")
    return sup

def _bytes_of(lines):
    return bytes(int(x, 16) for ln in lines for x in re.findall(r"\b[0-9A-F]{2}\b", ln.upper()))


# Warianty wejscia w tryb Hondy: (kod, opis, stan sesji, komendy przed ramka, ramka, komenda powrotu do naglowka OBD)
# stan sesji: "nowa" = ATPC + cisza 5.5 s, ELM robi 5 baud sam; "otwarta" = najpierw 0100; "cisza" = ATPC + cisza, bez inicjalizacji
AF_DATA = "AFBFB3B2C1DBB3"
ELM_ENTRY = (
    ("A1", "nowa sesja, ramka AF jako pierwsza (ATSH686AF5)", "nowa", ("ATSH686AF5",), AF_DATA, "ATSH686AF1"),
    ("A2", "otwarta sesja OBD, potem ramka AF", "otwarta", ("ATSH686AF5",), AF_DATA, "ATSH686AF1"),
    ("A3", "adres testera przez ATTA F5 zamiast ATSH", "nowa", ("ATTAF5",), AF_DATA, "ATTAF1"),
    ("A4", "inicjalizacja osobno (ATSI), zaraz po niej AF", "cisza", ("ATSH686AF5", "ATSI"), AF_DATA, "ATSH686AF1"),
    ("A5", "ATKW0 + ATSW00 (bez kontroli kluczy i podtrzymania)", "nowa", ("ATKW0", "ATSW00", "ATSH686AF5"), AF_DATA, "ATSH686AF1"),
    ("A6", "bez inicjalizacji 5 baud (ATBI)", "cisza", ("ATBI", "ATSH686AF5"), AF_DATA, "ATSH686AF1"),
    ("A7", "bez czekania na odpowiedź (ATR0)", "otwarta", ("ATR0", "ATSH686AF5"), AF_DATA, "ATSH686AF1"),
    ("A8", "z liczbą odpowiedzi (cyfra 1 na końcu)", "otwarta", ("ATSH686AF5",), AF_DATA + "1", "ATSH686AF1"),
    ("A9", "zapis ze spacjami", "otwarta", ("AT SH 68 6A F5",), "AF BF B3 B2 C1 DB B3", "ATSH686AF1"),
    ("CS", "jak czujnik własny Car Scannera (jego inicjalizacja, start command, nagłówek)", "cs", ("ATSH686AF5",), AF_DATA, "ATSH686AF1"),
)
# Odczyty po wejsciu: (opis, komendy przed, naglowek, dane, ile bajtow). 10CB = ile 10 + suma Hondy, ELM dokleja swoje 00.
ELM_READS = (
    ("20 05 50 0B – suma ELM = suma Hondy", (), "200550", "0B", 0x0B),
    ("20 05 00 10 CB + 00 od ELM", (), "200500", "10CB", 0x10),
    ("to samo z filtrem ATSR13", ("ATSR13",), "200500", "10CB", 0x10),
    ("20 05 10 08 C3 + 00 od ELM", (), "200510", "08C3", 0x08),
)
ELM_CAPS = (("ATAL", "długie ramki"), ("ATTAF1", "adres testera"), ("ATKW1", "kontrola kluczy"), ("ATSW92", "podtrzymanie"), ("ATIIA33", "adres init"),
            ("ATR1", "czekanie na odpowiedź"), ("ATSR6B", "filtr odbioru"), ("ATWM686AF10100", "ramka podtrzymania"), ("ATPPS", "parametry"),
            ("ATRD", "pamięć"), ("ATFCSM0", "CAN FC"), ("ATCTM1", "timer"), ("ATQQ", "nie istnieje – kontrola, oczekiwane NIE ZNA"))


def cs_accepts(cmd_hex, frame):
    """Czy Car Scanner przyjalby taka ramke (z naglowkiem): po 3 bajtach naglowka musi byc (tryb + 40) i PID."""
    q = parse_hex(cmd_hex) or b""
    p = frame[3:-1]
    return len(q) >= 2 and len(p) >= 2 and p[0] == (q[0] + 0x40) & 0xFF and p[1] == q[1]


def honda_via_elm(be, out, stop=lambda: False, variants=ELM_ENTRY):
    """Wszystkie sposoby wejscia w protokol Hondy przez ELM327. TYLKO ODCZYT. Kryterium jest niezalezne od tego, co ELM pokazuje:
    po udanej ramce AF ECU milczy na zwykle 0100 (KKL 27.12), po nieudanej odpowiada."""
    out("=== Honda przez ELM327: wszystkie warianty wejścia (tylko odczyt) ===")
    out("  Dowód wejścia: odpowiedź 48 6B 10 EF albo poprawny odczyt Hondy. Sama cisza na 0100 = możliwe wejście. Czas: ok. 2–3 min.")
    L = be.link; R = {"caps": {}, "entry": {}, "reads": {}}

    def send(c, timeout=6, show=True):
        lines, ms = L.cmd(c, timeout)
        if show:
            out(f"    {c:22s} -> {' | '.join(lines) or '(pusto)'} [{ms:.0f} ms]")
        return lines, ms

    has = lambda lines, pat: any(pat in l.replace(" ", "").upper() for l in lines)

    def base():
        for c in ("ATSP3", "ATH1", "ATS1", "ATAL", "ATAT0", "ATSTFF", "ATR1", "ATAR"):
            L.cmd(c)
    try:
        out("  1) Które komendy zna ten klon")
        L.cmd("ATE0")
        for c, d in ELM_CAPS:
            l, _ = L.cmd(c, 4); ok = bool(l) and not l[-1].startswith("?"); R["caps"][c] = ok
            out(f"    {c:16s} {'zna' if ok else 'NIE ZNA'}   {d}")
        L.cmd("ATPC")
        base(); l, _ = send("0100", 14)
        if not has(l, "4100"):
            out("  brak sesji OBD (zapłon ON?) – przerwano"); return R
        out("  2) Wejście w tryb Hondy")
        for key, desc, state, pre, frame, back in variants:
            if stop():
                break
            need = [c for c in pre if (c[:4] == "ATTA" and not R["caps"].get("ATTAF1", True)) or (c == "ATKW0" and not R["caps"].get("ATKW1", True))]
            if need:
                out(f"  [{key}] {desc}: pominięty, klon nie zna {need[0]}"); continue
            out(f"  [{key}] {desc}")
            if state == "cs":                              # tak zaczyna Car Scanner; start command wysyla przed wlasciwym zapytaniem
                for c in ("ATZ", "ATE0", "ATL0", "ATS0", "ATH1", "ATAT1", "ATSP3"):
                    L.cmd(c, 8)
                send("0100", 14)
            else:
                if state in ("nowa", "cisza"):
                    L.close_session()
                base()
                if state == "otwarta":
                    L.cmd("0100", 14)
            for c in pre:
                l, _ = send(c, 8)
                if l and l[-1].startswith("?"):
                    out("    (klon nie zna tej komendy)")
            l, ms = send(frame, 14)
            ef = any((parse_hex(x.replace(" ", "")[:10]) or b"")[3:4] == b"\xEF" for x in l)
            for c in ("ATR1", back):
                L.cmd(c)
            l2, _ = send("0100", 8); obd = has(l2, "4100")
            # cisza na 0100 liczy sie tylko, gdy ELM nie zglosil bledu inicjalizacji
            init_err = has(l, "BUSINIT:...ERROR") or has(l2, "BUSINIT:...ERROR") or has(l2, "UNABLE")
            blind = "ATBI" in pre                          # bez inicjalizacji ECU milczy na 0100 zawsze - cisza nic nie znaczy
            # 5.8: ELM zrobil nowa inicjalizacje przed 0100 (BUS INIT bez bledu) - nowa sesja OBD moze wyrzucic ECU z trybu Hondy,
            # wiec odpowiedz 41 00 nie dowodzi, ze ECU nie weszlo. Wynik: nierozstrzygniety.
            reinit = has(l2, "BUSINIT") and not init_err
            unk = not ef and obd and reinit
            maybe = not ef and not obd and not init_err and not blind
            R["entry"][key] = {"ef": ef, "obd": obd, "ms": ms, "ok": ef, "maybe": maybe, "unk": unk}
            verdict = "WESZŁO" if ef else ("możliwe wejście – sprawdzam odczyt" if maybe else ("NIEROZSTRZYGNIĘTE" if unk else "brak dowodu wejścia"))
            out(f"    => {verdict}: EF {'widoczne' if ef else 'brak'}, 0100 po ramce: "
                + (("odpowiada po nowej inicjalizacji (BUS INIT) – nie wyklucza wejścia" if unk else "odpowiada") if obd
                   else ("błąd inicjalizacji" if init_err else ("cisza (bez znaczenia: nie było inicjalizacji)" if blind else "CISZA"))))
            if (ef or maybe or blind) and not stop():
                L.cmd("ATH1"); L.cmd("ATS1"); L.cmd("ATAL"); L.cmd("ATSTFF")
                for d, prep, hdr, data, n in ELM_READS:
                    for c in prep:
                        L.cmd(c)
                    send("ATSH" + hdr, show=False); l3, _ = send(data, 6)
                    raw = _bytes_of(l3); got, _k = K.honda_reply_any(raw, n)
                    R["reads"][f"{key} · {d}"] = got is not None
                    out(f"      {d}: " + (f"ODCZYTANE {hx(got)}" if got is not None else "brak poprawnej odpowiedzi"))
                    if got is not None:
                        R["entry"][key]["ok"] = True
                        out(f"      Car Scanner przyjąłby tę ramkę: {'TAK' if cs_accepts(data, raw) else 'NIE (oczekuje bajtu tryb+40 i PID)'}")
                        for ln in K.decode_honda({int(hdr[4:], 16): got})[:6]:
                            out("        " + ln)
                    if prep:
                        L.cmd("ATAR")
                L.cmd("ATSH686AF1")
    finally:
        try:
            for c in ("ATR1", "ATSW92", "ATKW1", "ATAR", "ATNL"):
                L.cmd(c)
            L.close_session(); L.cmd("ATSP3"); L.cmd("ATSH686AF1"); _restore_user_settings(be)
        except (K.LinkLost, K.Aborted):
            raise
    ent = [k for k, v in R["entry"].items() if v["ok"]]; rd = [k for k, v in R["reads"].items() if v]
    out("  WNIOSKI:")
    mb = [k for k, v in R["entry"].items() if v["maybe"] and not v["ok"]]
    uk = [k for k, v in R["entry"].items() if v.get("unk") and not v["ok"]]
    out(f"   - wejście przez ELM: {'TAK (' + ', '.join(ent) + ')' if ent else ('MOŻLIWE (' + ', '.join(mb) + '): cisza na 0100, brak odczytu' if mb else ('NIEROZSTRZYGNIĘTE (' + ', '.join(uk) + '): 0100 odpowiedziało po nowej inicjalizacji' if uk else 'brak dowodu wejścia'))}"
        f"  (sprawdzone warianty: {len(R['entry'])})")
    out(f"   - odczyt Hondy w ELM: {'TAK: ' + '; '.join(rd) if rd else 'NIE'}")
    if rd:
        out("   - ten ELM czyta dane Hondy: prześlij log, wtedy dodam Live Hondy przez ELM.")
    elif ent or mb:
        out("   - ECU prawdopodobnie wchodzi w tryb Hondy, ale klon nie pokazuje odpowiedzi. Prześlij log.")
    elif uk:
        out("   - nierozstrzygnięte: ELM sam inicjalizował magistralę przed kontrolnym 0100, więc odpowiedź OBD nie przesądza. Prześlij log.")
    elif R["entry"]:
        out("   - żaden wariant nie dał dowodu wejścia (WNIOSEK): najpewniej ramka AF z tego klona nie dociera poprawnie. Dane Hondy: kabel KKL.")
    return R


# ------------------------------------------------------------------ Diagnoza ELM (bez rozgaleznika)
def elm_diag(be, out, stop=lambda: False, sniffer=None):
    """Dlaczego Honda nie dziala przez ELM. Kazdy krok ma oczekiwany wynik; nie wymaga rozgaleznika. Tylko odczyt.
    sniffer: opcjonalny K.Sniffer na drugim porcie (KKL przez rozgaleznik) - pokaze, co ELM naprawde nadaje."""
    L = be.link; R = {}
    out("=== Diagnoza ELM: co klon robi z komendami potrzebnymi do protokolu Hondy ===")

    def send(c, timeout=6, note=""):
        lines, ms = L.cmd(c, timeout)
        out(f"    {c:16s} -> {' | '.join(lines) or '(pusto)'} [{ms:.0f} ms]" + (f"   {note}" if note else ""))
        return lines, ms

    def has(lines, pat):
        return any(pat in l.replace(" ", "").upper() for l in lines)

    if sniffer:
        sniffer.start()
    try:
        out("  1) Adapter i sesja")
        for c in ("ATI", "AT@1", "ATRV"):
            send(c)
        for c in ("ATE0", "ATH1", "ATS1", "ATSP3", "ATSH686AF1", "ATAT0", "ATST32"):
            L.cmd(c)
        l, ms = send("0100", 14); R["session"] = has(l, "4100")
        if not R["session"]:
            out("    brak sesji OBD (zaplon ON?) - przerwano"); return R
        send("ATDPN", note="oczekiwane 3 (ISO 9141-2)"); l, _ = send("ATKW", note="oczekiwane 1:08 2:08"); R["kw"] = " ".join(l)

        out("  2) Czy ATBD (bufor) w ogole dziala? Po poprawnej odpowiedzi musi pokazac 48 6B 10 41 00 ...")
        send("0100", 8); l, _ = send("ATBD")
        b = K.parse_hex("".join(l).replace(" ", "")) or b""
        R["bd"] = any(b[1:]) if b else False
        out(f"    => ATBD {'dziala - mozna mu wierzyc po ramce AF' if R['bd'] else 'zwraca zera takze po poprawnej odpowiedzi: w tym klonie NIC nie znaczy (same 00 po AF tez)'}")

        out("  3) Czy ATPC zamyka sesje? Po ATPC nastepne 0100 powinno zrobic nowa inicjalizacje (> 2 s, BUS INIT)")
        send("ATPC"); l, ms = send("0100", 14)
        R["pc"] = ms > 1800 or has(l, "BUSINIT")
        out(f"    => ATPC {'zamyka sesje' if R['pc'] else 'NIE zamyka sesji (0100 od razu, bez inicjalizacji) - klon trzyma stara sesje i sam ja podtrzymuje'}")

        out("  4) Odstep miedzy bajtami, ktore nadaje ELM (z czasu do NO DATA dla 2 i 7 bajtow; ECU tych zapytan nie zna)")
        L.cmd("ATST19"); ts = {}
        for n, req in ((2, "01FF"), (7, "01FFFFFFFFFFFF")):
            v = []
            for _ in range(8):
                if stop():
                    break
                l, ms = L.cmd(req, 6); v.append(ms)
            v.sort(); ts[n] = v[len(v) // 2] if v else None
            out(f"    {req:16s} mediana {ts[n]:.0f} ms ({' | '.join(l)})" if v else "    przerwano")
        L.cmd("ATST32")
        if ts.get(2) and ts.get(7):
            per = (ts[7] - ts[2]) / 5; R["byte_ms"] = per
            out(f"    => {per:.1f} ms na bajt, czyli odstep ok. {max(per - 0.96, 0):.1f} ms"
                + ("  (7 bajtow trwa tyle samo co 2: ELM moze obcinac dluga ramke!)" if per < 0.8 else ""))
            R["trunc"] = per < 0.8

        out("  5) Czy ATSH naprawde zmienia naglowek? Porownaj z KKL: 'Warianty ramki AF', punkt 1 (OBD z testerem F5)")
        send("ATSH686AF5"); l, _ = send("0100", 8); R["f5_obd"] = has(l, "4100")
        send("ATSH6C10F1"); l, _ = send("0100", 8); R["6c_obd"] = has(l, "4100")
        send("ATSH686AF1"); l, _ = send("0100", 8, "kontrola"); R["ctl"] = has(l, "4100")
        out(f"    => z testerem F5 ECU {'odpowiada' if R['f5_obd'] else 'milczy'}, z naglowkiem 6C10F1 {'odpowiada' if R['6c_obd'] else 'milczy'}")

        out("  6) Ramka AF, a potem 0100 z F1: w trybie Hondy ECU na OBD milczy - to pokaze, czy weszlo")
        for name, pre in (("ATAL", ["ATAL"]), ("ATAL + ATSW00 + ATKW0", ["ATAL", "ATSW00", "ATKW0"])):
            if stop():
                break
            for c in pre + ["ATSTFF", "ATSH686AF5"]:
                L.cmd(c)
            l, ms = send("AFBFB3B2C1DBB3", 14, name)
            ef = any((K.parse_hex(x.replace(" ", "")[:10]) or b"")[3:4] == b"\xEF" for x in l)
            L.cmd("ATST32"); L.cmd("ATSH686AF1"); l2, _ = send("0100", 8, "kontrola stanu ECU"); obd = has(l2, "4100")
            unk = obd and not ef and has(l2, "BUSINIT") and not has(l2, "BUSINIT:...ERROR")   # 5.8: nowa inicjalizacja = brak werdyktu
            R[name] = {"ef": ef, "obd": obd, "unk": unk}
            out(f"    => EF {'WIDOCZNE' if ef else 'brak'}, OBD po ramce AF: "
                + ("dziala, ale po nowej inicjalizacji (BUS INIT) - NIEROZSTRZYGNIETE" if unk else
                   ("dziala - brak dowodu wejscia w tryb Hondy" if obd else "MILCZY - ECU moglo wejsc w tryb Hondy!")))
            if not obd:
                out("    proba odczytu Hondy, ktora nie koliduje z odpowiedzia: 20 05 50 0B (suma ELM = suma Hondy = 80)")
                L.cmd("ATSTFF"); L.cmd("ATSH200550"); l3, _ = send("0B", 6)
                d, _k = K.honda_reply_any(_bytes_of(l3), 0x0B); R[name]["read"] = d is not None
                out(f"    => odczyt {'WIDOCZNY: ' + hx(d) if d is not None else 'niewidoczny (filtr odbioru albo suma)'}")
                L.cmd("ATSH686AF1"); L.cmd("ATST32"); L.close_session()
    finally:
        try:
            for c in ("ATSW92", "ATKW1", "ATAR", "ATSH686AF1", "ATNL"):
                L.cmd(c)
            L.cmd("0100", 14); _restore_user_settings(be)
        except (K.LinkLost, K.Aborted):
            raise
        finally:
            fr = sniffer.stop() if sniffer else None
    if fr is not None:
        out("  7) Podsluch KKL - co naprawde bylo na linii K:")
        K.sniff_report(fr, out, 80)
        af = [b for _t, _m, b in fr if len(b) >= 4 and b[3:4] == b"\xAF"]
        if any(b[:2] == b"\x68\x6A" for _t, _m, b in fr):    # wniosek tylko, gdy KKL w ogole slyszal ruch ELM
            R["sniff_af"] = any(K.HONDA_WAKE_F5 in b for b in af)
            out(f"    => poprawna ramka AF na linii: {'TAK' if R['sniff_af'] else 'NIE'}" + (f"; ELM nadal: {hx(af[0])}" if af and not R["sniff_af"] else ""))
        else:
            out("    => podsluch bez zapytan 68 6A - brak wniosku (sprawdz rozgaleznik i zasilanie KKL)")
    elm_diag_verdict(R, out)
    return R


def elm_diag_verdict(R, out):
    out("  WNIOSKI:")
    af = [v for _, v in R.items() if isinstance(v, dict)]
    if not af:
        out("   - test niepelny"); return
    if any(v["ef"] for v in af):
        out("   - ELM pokazuje EF: wejscie dziala. Przeslij log - mozna sprobowac odczytow przez ELM.")
    elif any(not v["obd"] for v in af):
        out("   - ECU prawdopodobnie weszlo w tryb Hondy (cisza na OBD), ale ELM nie pokazuje odpowiedzi: mozliwy filtr odbioru / suma kontrolna klonu.")
        out("     Car Scanner i tak tego nie odczyta (oczekuje odpowiedzi serwis+40), aplikacja: Honda tylko przez KKL.")
    elif any(v.get("unk") for v in af):
        out("   - NIEROZSTRZYGNIETE: ELM zrobil nowa inicjalizacje (BUS INIT) przed kontrolnym 0100, wiec odpowiedz OBD nie wyklucza wejscia.")
        out("     Rozstrzyga: podsluch KKL przez rozgaleznik albo 'Honda przez ELM: wszystkie warianty'. Przeslij log.")
    else:
        why = []
        if R.get("sniff_af") is False:
            why.append("podsluch: na linii nie ma poprawnej ramki AF")
        if R.get("trunc"):
            why.append("klon obcina dluzsze ramki")
        if R.get("f5_obd"):
            why.append("ECU odpowiada na OBD po ATSH686AF5 - porownaj z 'Warianty ramki AF' (KKL): jesli tam F5 = brak, to klon ignoruje ATSH")
        if R.get("byte_ms") and R["byte_ms"] > 6:
            why.append(f"klon nadaje wolno (ok. {R['byte_ms']:.0f} ms/bajt) - porownaj z odstepami, ktore ECU przyjmuje w 'Warianty ramki AF'")
        out("   - brak dowodu wejscia w tryb Hondy (WNIOSEK): najpewniej ramka AF z ELM nie dociera w poprawnej postaci, raczej nie kwestia czekania ani filtra.")
        for w in why or ["dalsze rozstrzygniecie: 'Warianty ramki AF' na KKL albo podsluch przez rozgaleznik"]:
            out("     * " + w)
        out("     Praktycznie: protokol Hondy = KKL, OBD2 = ELM / Car Scanner.")
    if not R.get("pc"):
        out("   - ATPC nie zamyka sesji w tym klonie; to nie przeszkadza w OBD2 (Live, Trasa).")


# ------------------------------------------------------------------ test ELD / alternatora (ELM albo KKL)
ELD_STEPS = (("base", "Silnik na jałowym, ciepły. WYŁĄCZ: światła, dmuchawę, ogrzewanie szyby, A/C, radio.", 20),
             ("low", "Włącz światła, na których jeździsz. Zostaw do następnego okna.", 20),
             ("max", "Dołóż: światła długie + dmuchawa na max + ogrzewanie tylnej szyby.", 20),
             ("off", "WYŁĄCZ wszystkie odbiorniki.", 25),
             ("r2000", "Wszystko nadal wyłączone. Luz, ręczny. Trzymaj ok. 2000 rpm.", 20))
ELD_NAMES = {"base": "bez obciążenia", "low": "światła", "max": "długie+dmuchawa+szyba", "off": "wyłączone", "r2000": "2000 rpm"}
LO_COND = "ECT > 75 C, IAT > 20 C, A/C wyl., prad < ok. 15 A, obroty < 3000, predkosc 16-72 km/h albo jalowy"


# ------------------------------------------------------------------ PP 14: odstep miedzy bajtami (P4) nadawanymi przez ELM
PP14_MIN_GAP_MS = 5.0          # ISO 9141-2: P4 >= 5 ms (odstep miedzy bajtami testera)


def byte_gap(link, stop=lambda: False, n=8):
    """(ms na bajt, odstep ms) z czasu do NO DATA dla 2 i 7 bajtow (ECU tych zapytan nie zna). None przy bledzie."""
    link.cmd("ATST19"); ts = {}
    try:
        for k, req in ((2, "01FF"), (7, "01FFFFFFFFFFFF")):
            v = []
            for _ in range(n):
                if stop():
                    return None
                v.append(link.cmd(req, 6)[1])
            v.sort(); ts[k] = v[len(v) // 2]
    finally:
        link.cmd("ATST32")
    per = (ts[7] - ts[2]) / 5
    return per, max(per - 0.96, 0.0)


def _pid_timing(be, n=20, stop=lambda: False):
    """(mediana ms, bledy) dla n zapytan 010C."""
    ms = []; err = 0
    for _ in range(n):
        if stop():
            break
        t = time.perf_counter(); d = be.get_pid(0x0C); dt = (time.perf_counter() - t) * 1000
        if d is None:
            err += 1
        else:
            ms.append(dt)
    ms.sort()
    return (ms[len(ms) // 2] if ms else None), err


def pp14_test(be, out, stop=lambda: False, target_ms=5.5, keep=False):
    """Test PP 14 (koncowy bit stopu = odstep P4 miedzy bajtami ELM). Zapisuje parametr w EEPROM adaptera,
    mierzy zysk i bledy, na koniec przywraca poprzedni stan (keep=False) albo zostawia nowy, gdy 0 bledow.
    Jednostka PP 14 wyliczana z pomiaru (odstep / obecna wartosc), bez zakladania wartosci z dokumentacji."""
    import math, re
    L = be.link
    out("=== Test PP 14: odstęp między bajtami nadawanymi przez ELM (ISO 9141-2 wymaga ≥ 5 ms) ===")
    out("  Uwaga: test zapisuje parametr w pamięci adaptera. Na końcu przywraca poprzedni stan" + (" (chyba że wynik jest dobry i wybrano 'zostaw')." if keep else "."))
    pps = " ".join(L.cmd("ATPPS", 3)[0]).upper()
    m = re.search(r"\b14:([0-9A-F]{2})\s+([NF])", pps)
    if not m:
        out(f"  ATPPS -> {pps[:120] or '(brak)'}")
        out("  WYNIK: klon nie zgłasza PP 14 (parametr od ELM327 v2.0) – test przerwany, nic nie zmieniono."); return None
    cur, cur_on = int(m.group(1), 16), m.group(2) == "N"
    out(f"  PP 14 teraz: {cur:02X} ({'włączony (N)' if cur_on else 'domyślny (F)'})")
    base = byte_gap(L, stop); tb, eb = _pid_timing(be, 20, stop)
    if not base or tb is None:
        out("  WYNIK: brak pomiaru bazowego (ECU odpowiada? zapłon ON?) – nic nie zmieniono."); return None
    out(f"  przed: {base[0]:.1f} ms/bajt, odstęp {base[1]:.1f} ms · 010C mediana {tb:.0f} ms, błędy {eb}/20")
    if cur == 0 or base[1] <= 0.5:
        out("  WYNIK: nie da się wyliczyć jednostki PP 14 z pomiaru – nic nie zmieniono."); return None
    unit = base[1] / cur; new = max(1, min(0xFF, math.ceil(target_ms / unit)))
    out(f"  jednostka z pomiaru ≈ {unit * 1000:.0f} µs · cel {target_ms:.1f} ms → wartość {new:02X}")
    if new >= cur:
        out("  WYNIK: odstęp już jest blisko normy – zmiana nic nie da, nic nie zmieniono."); return None
    R = {"before": base, "t_before": tb, "value": new}
    changed = False; good = False
    def restore():
        L.cmd(f"ATPP14SV{cur:02X}"); L.cmd("ATPP14" + ("ON" if cur_on else "OFF")); be.start()
    try:
        for c in (f"ATPP14SV{new:02X}", "ATPP14ON"):
            r = L.cmd(c, 3)[0]
            out(f"  {c:12s} -> {' | '.join(r)}")
            if r and r[-1] == "?":
                out("  WYNIK: klon nie przyjmuje komendy – nic nie zmieniono."); return None
        changed = True
        out("  ATZ + inicjalizacja (parametr działa po resecie)"); be.start()
        aft = byte_gap(L, stop); ta, ea = _pid_timing(be, 40, stop)
        if not aft or ta is None:
            out("  po zmianie: brak odpowiedzi ECU – przywracam"); return R
        out(f"  po:    {aft[0]:.1f} ms/bajt, odstęp {aft[1]:.1f} ms · 010C mediana {ta:.0f} ms, błędy {ea}/40")
        R.update(after=aft, t_after=ta, err=ea)
        if abs(aft[1] - base[1]) < 0.5:
            out("  WYNIK (POMIAR): odstęp się nie zmienił – klon ignoruje PP 14. Przywracam poprzedni stan.")
        elif ea:
            out(f"  WYNIK (POMIAR): {ea} błędów na 40 przy odstępie {aft[1]:.1f} ms – ECU nie przyjmuje. Przywracam.")
        else:
            gain = (tb - ta) / tb * 100; good = True
            out(f"  WYNIK (POMIAR): {tb:.0f} → {ta:.0f} ms na PID ({gain:+.0f} %), 0 błędów na 40.")
            if aft[1] < PP14_MIN_GAP_MS:
                good = False; out(f"  odstęp {aft[1]:.1f} ms jest poniżej normy {PP14_MIN_GAP_MS:.0f} ms – nie zostawiam.")
        return R
    finally:
        if changed and not (keep and good):
            try:
                restore(); back = byte_gap(L, stop)
                out("  przywrócono PP 14 " + (f"{cur:02X} ({'N' if cur_on else 'F'})") + (f" · odstęp {back[1]:.1f} ms" if back else ""))
            except Exception as ex:
                out(f"! Nie udało się przywrócić PP 14: {ex}. W terminalu: ATPP14SV{cur:02X}, ATPP14{'ON' if cur_on else 'OFF'}, ATZ")
        elif changed:
            out(f"  ZOSTAWIONO PP 14 = {new:02X} (ON). Cofnięcie w terminalu: ATPP14SV{cur:02X}, ATPP14{'ON' if cur_on else 'OFF'}, ATZ")


def map_reference(be, out, stop=lambda: False, write=None, n=8, volt=None):
    """Odczyt referencyjny MAP przy zgaszonym silniku (zapłon ON) = ciśnienie atmosferyczne tej sesji pomiarowej.
    Czyta PID 010B n razy (ELM i KKL), zwraca medianę [kPa] albo None (silnik pracuje, brak odczytu, wynik spoza 60-110 kPa).
    write(v) - zapis prawdziwych odczytów MAP do CSV."""
    d = be.get_pid(0x0C)
    if d and len(d) >= 2 and (d[0] * 256 + d[1]) / 4 > 300:
        out("  Odczyt referencyjny MAP pominięty: silnik pracuje."); return None
    v = []
    for _ in range(n * 2):
        if stop() or len(v) >= n:
            break
        x = be.get_pid(0x0B)
        if x:
            v.append(float(x[0]))
            if write:
                write(float(x[0]))
    if len(v) < 3:
        out("  Odczyt referencyjny MAP: brak odczytu 010B - pominięty."); return None
    v.sort(); m = v[len(v) // 2]
    if not 60 <= m <= 110:
        out(f"  Odczyt referencyjny MAP niewiarygodny ({m:.0f} kPa) - pominięty."); return None
    out(f"  ODNIESIENIE MAP (silnik zgaszony): {m:.0f} kPa (z {len(v)} odczytów, rozrzut {v[0]:.0f}–{v[-1]:.0f}) – ciśnienie atmosferyczne tej sesji.")
    if volt and getattr(be, "kind", "") == "ELM":       # 5.12: napiecie akumulatora przed rozruchem (ATRV)
        try:
            u = atrv_volts(be.link.cmd("ATRV")[0])
        except Exception:
            u = None
        if u:
            out(f"  NAPIĘCIE (silnik zgaszony): {u:.1f} V")
            volt(u)
    return m


def tps_calibrate(be, out, stop=lambda: False, notice=None, write=None, timeout_s=20.0):
    """Kalibracja przepustnicy PRZED uruchomieniem silnika (zapłon ON): pedał w podłodze = max, puszczony = min.
    Czyta PID 0111 (ELM i KKL). notice(tekst) - duży komunikat w oknie ('' = koniec). write(v) - zapis odczytu do CSV.
    Zwraca (min, max) w skali PID 0111 albo None (silnik pracuje, brak TPS, pedał nie wciśnięty, Stop)."""
    notice = notice or (lambda s: None)
    last = [0.0]
    def tps():
        w = 0.1 - (time.perf_counter() - last[0])           # najwyzej 10 odczytow/s (zapis CSV nie rosnie bez sensu)
        if w > 0:
            time.sleep(w)
        last[0] = time.perf_counter()
        d = be.get_pid(0x11)
        if not d:
            return None
        v = d[0] * 100 / 255
        if write:
            write(v)
        return v
    d = be.get_pid(0x0C)
    if d and len(d) >= 2 and (d[0] * 256 + d[1]) / 4 > 300:
        out("  Kalibracja przepustnicy pominięta: silnik pracuje.")
        return None
    v0 = tps()
    if v0 is None:
        out("  Kalibracja przepustnicy: brak odczytu TPS (0111) - pominięta."); return None
    out("  === KALIBRACJA PRZEPUSTNICY (zapłon ON, silnik zgaszony) ===")
    out(f"  >>> TERAZ: WCIŚNIJ PEDAŁ GAZU DO PODŁOGI i trzymaj  (czekam do {timeout_s:.0f} s)")
    notice("▼ TERAZ: WCIŚNIJ PEDAŁ GAZU DO PODŁOGI i trzymaj")
    rest = [v0]; hi = []; t = time.perf_counter()
    try:
        while time.perf_counter() - t < timeout_s and not stop():
            v = tps()
            if v is None:
                continue
            if v - min(rest) >= 30:
                hi.append(v)
                if len(hi) >= 2 and time.perf_counter() - t > 1.0:
                    t2 = time.perf_counter()
                    while time.perf_counter() - t2 < 1.5 and not stop():       # jeszcze chwila w podlodze
                        x = tps()
                        if x is not None and x - min(rest) >= 30:
                            hi.append(x)
                    break
            else:
                rest.append(v)
        if not hi:
            out("  Pedał nie został wciśnięty - kalibracja pominięta (zostaje poprzednia)."); return None
        out(f"  pedał w podłodze: {max(hi):.1f} %")
        out("  >>> TERAZ: PUŚĆ PEDAŁ GAZU"); notice("▲ TERAZ: PUŚĆ PEDAŁ GAZU")
        low = []; t = time.perf_counter()
        while time.perf_counter() - t < timeout_s and not stop():
            v = tps()
            if v is None:
                continue
            if v <= min(rest) + 3:
                low.append(v)
                if len(low) >= 4:
                    break
        if not low:
            out("  Pedał nie wrócił do zera - kalibracja pominięta."); return None
    finally:
        notice("")
    lo = sorted(low)[len(low) // 2]; top = max(hi)
    if not (0 <= lo <= 40 and top - lo >= 40):
        out(f"  Wynik niewiarygodny ({lo:.1f}–{top:.1f} %) - kalibracja pominięta."); return None
    out(f"  WYNIK: zamknięta {lo:.1f} %, pełna {top:.1f} % (skala PID 0111). Zapisane w Ustawieniach. Teraz możesz uruchomić silnik.")
    return round(lo, 1), round(top, 1)


def eld_test(be, out, ask, stop=lambda: False, csv_dir=None, hi=13.75, lo=13.45, steps=ELD_STEPS):
    """Prowadzony test alternatora z ELD. ELM: ATRV + 010C/0104/010B. KKL: protokol Hondy (ELD, ALTF, ALTC, napiecie, IACV).
    ask(tekst, opcjonalny, idle) -> True / False / None. Zwraca {krok: srednie}."""
    out(f"=== Test ELD / alternatora ({be.kind}) - auto stoi, silnik pracuje ===")
    out(f"  Warunki obnizonego ladowania (LO) wg opisow systemu Hondy: {LO_COND}")
    ect = be.get_pid(0x05); iat = be.get_pid(0x0F)
    ect = K.pid_value(0x05, ect) if ect else None; iat = K.pid_value(0x0F, iat) if iat else None
    out(f"  Teraz: ECT {ect if ect is not None else '-'} C, IAT {iat if iat is not None else '-'} C")
    if ect is not None and ect <= 75 or iat is not None and iat <= 20:
        out("  UWAGA: warunki dla LO nie sa spelnione (temperatura) - stale HI bedzie wynikiem prawidlowym, nie usterka.")
    kkl = be.kind == "KKL"; link = be.link; res = {}; w = CS.CsvWriter(csv_dir) if csv_dir else None

    def sample():
        if kkl:
            if not link.honda_alive() and not (link.session and link.mode == "obd" and link.honda_enter_now()[0]) \
                    and not link.honda_enter()[0]:
                return None
            mem, _ = K.honda_read_blocks(link, [(0x00, 0x10), (0x10, 0x10), (0x20, 0x10)])
            if not mem:
                return None
            v = K.honda_values(mem); f = K.honda_flags(mem)
            return {"V": v.get("Bateria"), "RPM": v.get("RPM"), "MAP": v.get("MAP"), "ELD": v.get("ELD"), "ALTF": v.get("ALTF"),
                    "IACV": v.get("IACV"), "ALTC": f.get("altc")}
        s = {}
        for p, k in ((0x0C, "RPM"), (0x0B, "MAP"), (0x04, "Load")):
            d = be.get_pid(p)
            if d is not None:
                s[k] = K.pid_value(p, d)
        v = atrv_volts(link.cmd("ATRV", 2.0)[0])
        if v is not None:
            s["V"] = v
        return s

    names = {"V": (CS.HONDA_CSV["Bateria"][0], "V") if kkl else (CS.VOLT, "V"), "RPM": (CS.HONDA_CSV["RPM"][0] if kkl else CS.RPM, "rpm"),
             "MAP": (CS.HONDA_CSV["MAP"][0] if kkl else CS.MAP, "kPa"), "Load": (CS.LOAD, "%"), "ELD": (CS.HONDA_CSV["ELD"][0], "A"),
             "ALTF": (CS.HONDA_CSV["ALTF"][0], "%"), "IACV": (CS.HONDA_CSV["IACV"][0], "%"), "ALTC": (K.FLAG_PREFIX + "altc", "")}
    idle = (lambda: link.honda_read(0x00, 1) if link.mode == "honda" and link.session else None) if kkl else (lambda: be.get_pid(0x0C))
    try:
        for i, (key, txt, dur) in enumerate(steps, 1):
            if stop():
                break
            r = ask(f"Krok {i}/{len(steps)}: {ELD_NAMES[key]}\n\n{txt}\n\nZapis {dur} s.", True, idle)
            if r is None:
                out("  przerwano"); break
            if r is False:
                out(f"  [{ELD_NAMES[key]}] pominiety"); continue
            if w:
                w.write(CS.MARKER, i, "")
            acc = {}; end = time.perf_counter() + dur; t_skip = time.perf_counter() + 3     # pierwsze 3 s = ustalanie
            while time.perf_counter() < end and not stop():
                s = sample()
                if not s:
                    continue
                for k, v in s.items():
                    if v is None:
                        continue
                    if w and k in names:
                        w.write(names[k][0], float(v), names[k][1])
                    if time.perf_counter() > t_skip:
                        acc.setdefault(k, []).append(v)
            m = {k: sum(v) / len(v) for k, v in acc.items() if v}
            if acc.get("V"):
                m["Vmin"], m["Vmax"] = min(acc["V"]), max(acc["V"])
            res[key] = m
            out(f"  [{ELD_NAMES[key]:22s}] " + "  ".join(f"{k} {m[k]:.{p}f}{u}" for k, p, u in
                (("V", 2, " V"), ("Vmin", 2, ""), ("Vmax", 2, ""), ("RPM", 0, ""), ("MAP", 0, " kPa"), ("Load", 1, " %"), ("ELD", 1, " A"),
                 ("ALTF", 0, " %"), ("IACV", 1, " %"), ("ALTC", 2, "")) if k in m))
    finally:
        if w:
            w.close(); out(f"  CSV: {w.path}")
        if kkl:
            link.close()
    if not res:
        return res
    out("  OCENA (obserwacja, nie diagnoza):")
    st = {k: ("HI" if m["V"] >= hi else ("LO" if m["V"] <= lo else "pomiedzy")) for k, m in res.items() if "V" in m}
    out("   - stan ladowania w krokach: " + ", ".join(f"{ELD_NAMES[k]} {res[k]['V']:.2f} V = {v}" for k, v in st.items()))
    if "LO" in st.values() and "HI" in st.values():
        out("   - alternator przelacza HI/LO: ELD i sterowanie z ECU dzialaja")
    elif len(st) >= 3 and all(v == "LO" for v in st.values()):
        out("   - caly czas LO, takze przy duzym obciazeniu: alternator nie laduje pelnym napieciem - sprawdz ELD, przewod sterujacy i alternator")
    elif st and all(v == "HI" for v in st.values()):
        out("   - caly czas HI. Przy niespelnionych warunkach LO to normalne; zimne powietrze (IAT <= 20 C) samo wymusza HI")
    if "ELD" in res.get("base", {}) and "ELD" in res.get("low", {}):
        d = res["low"]["ELD"] - res["base"]["ELD"]
        out(f"   - światła: ELD {d:+.1f} A (oczekiwane ok. +9..14 A) -> {'adres 0x19 i wzor pasuja' if 5 <= d <= 20 else 'NIE pasuje - sprawdz adres / wzor / czujnik'}")
    if "ALTC" in res.get("base", {}):
        out("   - ALTC (0x0C bit 0): " + ", ".join(f"{ELD_NAMES[k]} {m['ALTC'] * 100:.0f} %" for k, m in res.items() if "ALTC" in m)
            + "  (1 = pelne ladowanie; jesli 0 pokrywa sie z LO, flaga potwierdzona)")
    if "V" in res.get("low", {}) and "V" in res.get("max", {}) and res["max"]["V"] < 13.0:
        out("   - przy duzym obciazeniu napiecie < 13.0 V na jalowym - sprawdz pasek / alternator / mase")
    return res


# ------------------------------------------------------------------ test sond na cieplym silniku (prowadzony)
def o2_guided(be, out, ask, stop=lambda: False, csv_dir=None, seconds=30):
    """B1S1 na jalowym i przy 2500 rpm, B1S2 przy 2500 rpm; na KKL dodatkowo szybki odczyt Honda 0x15."""
    out("=== Test sond O2 na cieplym silniku (prowadzony) ===")
    d = be.get_pid(0x05); ect = K.pid_value(0x05, d) if d else None
    if ect is None:
        out("  brak odpowiedzi ECU"); return None
    out(f"  ECT {ect:.0f} C" + ("" if ect >= 80 else "  - UWAGA: silnik niedogrzany (< 80 C), wynik niemiarodajny"))
    R = {}
    idle = lambda: be.get_pid(0x0C)
    plan = (("jalowy B1S1", "Jałowy, wszystko wyłączone, nic nie dotykaj.", 0x14, seconds),
            ("2500 rpm B1S1", "Luz, ręczny. Trzymaj STAŁE ok. 2500 rpm (po minucie grzania sondy).", 0x14, seconds),
            ("2500 rpm B1S2", "Nadal ok. 2500 rpm - teraz sonda ZA katalizatorem.", 0x15, max(15, seconds // 2)))
    for name, txt, pid, sec in plan:
        if stop():
            break
        r = ask(f"{name}\n\n{txt}\n\nZapis {sec} s.", True, idle)
        if r is None:
            break
        if r:
            R[name] = o2_test(be, out, sec, pid, csv_dir, stop)
    if be.kind == "KKL":
        for name, txt in (("jalowy, szybki", "Jałowy - szybki odczyt protokołem Hondy."), ("2500 rpm, szybki", "Ok. 2500 rpm - szybki odczyt protokołem Hondy.")):
            if stop():
                break
            r = ask(f"{name}\n\n{txt}\n\nZapis 20 s.", True, lambda: None)
            if r is None:
                break
            if r:
                R[name] = K.o2_fast(be.link, out, 20, csv_dir, stop, name)
        be.link.close()
    out("  PODSUMOWANIE SOND:")
    for name, r in R.items():
        if r:
            hz = r.get("hz", r.get("cross", 0) / 2 / max(r["dur"], 1e-6))
            out(f"   {name:18s} {r['min']:.2f}..{r['max']:.2f} V, ok. {hz:.2f} Hz, probka co {r['dt'] * 1000:.0f} ms")
    a, b = R.get("2500 rpm B1S1"), R.get("2500 rpm B1S2")
    if a and b:
        ra, rb = a["cross"] / max(a["dur"], 1e-6), b["cross"] / max(b["dur"], 1e-6)
        out(f"   przelaczanie B1S2 / B1S1 przy 2500 rpm: {rb / ra * 100:.0f} % " + ("(sprawny katalizator: B1S2 prawie stala)" if ra and rb / ra < 0.5 else
            "(B1S2 przelacza prawie tak czesto jak B1S1 - katalizator slabo magazynuje tlen albo nieszczelnosc; powtorz test)") if ra else "   B1S1 nie przelacza - brak porownania")
    return R


# ------------------------------------------------------------------ v4: decoding of terminal responses
NRC = {0x10: "general reject", 0x11: "serwis NIEOBSLUGIWANY", 0x12: "sub-funkcja/PID nieobslugiwany",
       0x13: "zla dlugosc/format", 0x21: "zajete - powtorz", 0x22: "warunki niespelnione",
       0x31: "PID poza zakresem (serwis ISTNIEJE)", 0x33: "dostep zablokowany (security)", 0x78: "czekaj (response pending)"}


def describe_payload(p):
    if not p:
        return ""
    sid = p[0]
    if sid == 0x7F and len(p) >= 3:
        return f"odpowiedz negatywna na serwis {p[1]:02X}: NRC {p[2]:02X} = {NRC.get(p[2], '?')}"
    if sid == 0x41 and len(p) >= 2:
        pid = p[1]; d = p[2:]
        if pid % 0x20 == 0 and len(d) >= 4:
            m = int.from_bytes(d[:4], "big")
            sup = [pid + i + 1 for i in range(32) if m & (1 << (31 - i))]
            return f"obslugiwane PID-y: {' '.join(f'{x:02X}' for x in sup)}"
        return f"{K.pid_name(pid)} = {K.decode(pid, d)}"
    if sid in (0x43, 0x47):
        c = K.decode_dtcs([bytes(p)], sid)
        return "DTC: " + (", ".join(c) if c else "brak")
    if sid == 0x44:
        return "bledy skasowane (44)"
    if sid in (0x61, 0x62):
        return f"POZYTYWNA odpowiedz serwisu {sid - 0x40:02X}: {hx(p[1:])} - przeslij log, to dane producenta"
    return ""


def annotate(line, headers):
    """Opis linii odpowiedzi ELM, np. '48 6B 10 41 0C 0A 76 90' -> 'ECU 10 ... RPM = 669.50 rpm'."""
    b = parse_hex(line.replace(" ", ""))
    if not b or len(b) < 2:
        return ""
    if headers and len(b) >= 5:
        ok = (sum(b[:-1]) & 0xFF) == b[-1]
        d = describe_payload(b[3:-1])
        return f"naglowek {hx(b[:3])} (ECU {b[2]:02X}), suma {'OK' if ok else 'BLEDNA'}" + (f" | {d}" if d else "")
    return describe_payload(b)


# ------------------------------------------------------------------ v4: ISO vs KWP and mode 21/22 probe (ELM)
PROBE_REQS = ["2100", "2101", "2102", "2106", "2120", "2121", "220000", "1A80", "1A90"]


def probe_mode21(be, out, stop=lambda: False):
    """Czy ECU ma serwisy producenta (21/22/1A) przez OBD2 ISO 9141-2? Testuje naglowek funkcjonalny i fizyczny."""
    L = be.link; found = []
    out("=== Sonda serwisow producenta: mode 21 / 22 / 1A (ELM, ISO 9141-2) ===")
    out("  Najpierw sesja ISO (ATSP3 + 0100).")
    L.close_session(); L.cmd("ATSP3"); L.cmd("ATH1"); L.cmd("ATAT1")
    lines, ms = L.cmd("0100", 14); out(f"  0100 -> {' | '.join(lines)} [{ms:.0f} ms]")
    if not any("4100" in l.replace(" ", "") for l in lines):
        out("  brak sesji ISO - przerwano"); L.cmd("ATH0"); return found
    # 6C10F1 = adresowanie fizyczne w stylu J1850 (68 = funkcjonalne); 6810F1 = mieszany
    for hdr, desc in (("686AF1", "funkcjonalny (standard OBD2)"), ("6C10F1", "fizyczny do ECU 10 (6C)"),
                      ("6810F1", "mieszany 68 + ECU 10")):
        out(f"  -- ATSH{hdr}: {desc}")
        L.cmd("ATSH" + hdr)
        for r in PROBE_REQS:
            if stop():
                break
            lines, ms = L.cmd(r, 6)
            ann = [annotate(l, True) for l in lines]
            txt = " | ".join(lines); a = " ; ".join(x for x in ann if x)
            out(f"    {r:7s} -> {txt} [{ms:.0f} ms]" + (f"\n             {a}" if a else ""))
            if any(l.replace(" ", "")[6:8] in ("61", "62", "5A") for l in lines):
                found.append((hdr, r))
    L.cmd("ATSH686AF1"); L.cmd("ATH0")
    out("  przywrocono ATSH686AF1, ATH0")
    if found:
        out("  WYNIK: sa pozytywne odpowiedzi: " + ", ".join(f"{h}/{r}" for h, r in found) + " - przeslij log!")
    else:
        out("  WYNIK: brak pozytywnych odpowiedzi. NO DATA = ECU milczy, 7F xx 11 = serwis nieobslugiwany.")
        out("  Wtedy przekaznik pompy, rozrusznik, A/C, idle switch i cisnienie VTEC NIE sa dostepne przez OBD2 tego ECU.")
    return found


# ------------------------------------------------------------------ monitory, test sondy O2, tester czujnikow Car Scanner
MON_B = ("wypadanie zaplonu", "uklad paliwowy", "komponenty")
MON_C = ("katalizator", "katalizator podgrzewany", "EVAP", "powietrze wtorne", "klimatyzacja (czynnik)",
         "sonda O2", "grzalka sondy O2", "EGR")
def decode_monitors(d):
    """PID 01 bajty A-D: ktore monitory ECU ma i czy sa gotowe (SAE J1979, silnik iskrowy)."""
    if not d or len(d) < 4:
        return ["brak pelnych danych PID 01"]
    a, b, c, dd = d[:4]
    L = [f"MIL {'ON' if a & 0x80 else 'off'}, zapisanych DTC: {a & 0x7F}"]
    for i, n in enumerate(MON_B):
        if b & (1 << i):
            L.append(f"{n:26s} {'NIEGOTOWY' if b & (1 << (i + 4)) else 'gotowy'}")
    for i, n in enumerate(MON_C):
        if c & (1 << i):
            L.append(f"{n:26s} {'NIEGOTOWY' if dd & (1 << i) else 'gotowy'}")
    if len(L) == 1:
        L.append("ECU nie zglasza zadnych monitorow")
    return L

def o2_test(be, out, seconds=30, pid=0x14, csv_dir=None, stop=lambda: False):
    """Szybki odczyt TYLKO sondy O2 (bez innych PID-ow) - realna czestotliwosc przelaczania sondy."""
    out(f"=== Test sondy O2 ({K.pid_name(pid)}): {seconds} s, odczyt tylko tej sondy ===")
    pre = {}
    for p in (0x05, 0x03, 0x0C, 0x06, 0x07):
        d = be.get_pid(p); pre[p] = d
        out(f"  {K.pid_name(p):8s} {K.decode(p, d) if d is not None else 'NO DATA'}")
    ect = K.pid_value(0x05, pre[0x05]) if pre[0x05] else None
    if ect is not None and ect < 75:
        out("  UWAGA: silnik zimny (ECT < 75 C) - wynik sondy nie jest miarodajny")
    if pre[0x03] and pre[0x03][0] != 2:
        out("  UWAGA: ECU nie jest w petli zamknietej (FuelSys != closed loop) - wynik orientacyjny")
    if pre[0x0C] is None:
        out("  brak odpowiedzi ECU - przerwano"); return None
    w = CS.CsvWriter(csv_dir) if csv_dir else None
    pts = []; rpm = []; stft = []; fails = 0; t0 = time.perf_counter()
    try:
        while time.perf_counter() - t0 < seconds and not stop():
            d = be.get_pid(pid)
            if d is None:
                fails += 1
                if fails >= 3:
                    out("  3 bledy z rzedu -> ponowna inicjalizacja"); be.reinit(); fails = 0
                continue
            fails = 0; v = d[0] / 200; pts.append((time.perf_counter() - t0, v))
            if w:
                w.write(CS.CS_NAMES[pid][0], v, "V")
            if len(pts) % 10 == 0:                       # co 10. probke obroty i STFT (kontekst)
                for p, acc in ((0x0C, rpm), (0x06, stft)):
                    x = be.get_pid(p)
                    if x is not None:
                        acc.append(K.pid_value(p, x))
                        if w:
                            w.write(CS.CS_NAMES[p][0], acc[-1], CS.CS_NAMES[p][1])
    finally:
        if w:
            w.close(); out(f"  CSV (format Car Scanner): {w.path}")
    if len(pts) < 5:
        out("  za malo probek"); return None
    vs = [v for _, v in pts]; dur = pts[-1][0] - pts[0][0]; dt = dur / (len(pts) - 1)
    cross = sum(1 for a, b in zip(vs, vs[1:]) if (a - 0.45) * (b - 0.45) < 0)
    lean = sum(v < 0.3 for v in vs) * 100 / len(vs); rich = sum(v > 0.6 for v in vs) * 100 / len(vs)
    out(f"  probek {len(pts)} w {dur:.1f} s -> probka co {dt * 1000:.0f} ms")
    out(f"  napiecie: min {min(vs):.2f} V, max {max(vs):.2f} V, sr. {sum(vs) / len(vs):.2f} V")
    out(f"  przejsc przez 0.45 V: {cross} ({cross / max(dur, 1e-6) * 10:.1f} na 10 s)")
    out(f"  czas ubogo (<0.30 V) {lean:.0f} %, bogato (>0.60 V) {rich:.0f} %")
    if rpm:
        out(f"  obroty w tescie: sr. {sum(rpm) / len(rpm):.0f} rpm; STFT sr. "
            + (f"{sum(stft) / len(stft):+.1f} %" if stft else "brak"))
    out(f"  Uwaga: przy probce co {dt * 1000:.0f} ms szybsze przelaczanie niz ok. {1 / (2 * dt):.1f} Hz nie bedzie widoczne.")
    obs = []
    if max(vs) < 0.6:                                     # te same progi co 'bogato' / 'ubogo' powyzej
        obs.append("sonda nie dochodzi do bogatej strony (max < 0.60 V)")
    elif max(vs) < 0.8:
        obs.append(f"maksimum {max(vs):.2f} V - w normie dla jalowego, na trasie zwykle 0.8-0.9 V")
    if min(vs) > 0.3:
        obs.append("sonda nie dochodzi do ubogiej strony (min > 0.30 V)")
    if cross == 0:
        obs.append("brak przelaczania w czasie testu")
    out("  OBSERWACJE: " + ("; ".join(obs) if obs else "sonda przelacza w pelnym zakresie"))
    out("  Porownaj test na jalowym i przy ok. 2500 rpm. To obserwacja, nie diagnoza.")
    return {"n": len(pts), "dt": dt, "min": min(vs), "max": max(vs), "cross": cross, "dur": dur}

_OPS = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load, ast.Call,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
        ast.BitAnd, ast.BitOr, ast.BitXor, ast.RShift, ast.LShift)
_FUN = {"bit": lambda x, n: (int(x) >> int(n)) & 1, "min": min, "max": max, "abs": abs, "round": round}
def eval_formula(formula, data):
    """Formula jak w Car Scanner: A, B, C... = kolejne bajty danych. Dodatkowo bit(A,3), min, max, abs, round."""
    f = (formula or "A").strip()
    tree = ast.parse(f, mode="eval")
    for node in ast.walk(tree):
        if not isinstance(node, _OPS):
            raise ValueError(f"niedozwolony element formuly: {type(node).__name__}")
        if isinstance(node, ast.Name) and not (node.id in _FUN or (len(node.id) == 1 and node.id in "ABCDEFGH")):
            raise ValueError(f"nieznana nazwa: {node.id} (uzyj A..H)")
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _FUN):
            raise ValueError("dozwolone funkcje: bit, min, max, abs, round")
    names = dict(_FUN); names.update({ch: (data[i] if i < len(data) else 0) for i, ch in enumerate("ABCDEFGH")})
    return eval(compile(tree, "<formula>", "eval"), {"__builtins__": {}}, names)

def _sensor_frames(be, hdr, req):
    """Zwraca (lista (ecu, payload, suma_ok), tekst surowy, ms). ELM: z naglowkami; KKL: surowa ramka."""
    t = time.perf_counter()
    if be.kind == "ELM":
        lines, ms = be.link.cmd(hx(req, False), 6); res = []
        for l in lines:
            b = parse_hex(l.replace(" ", ""))
            if b and len(b) >= 5:
                res.append((b[2], b[3:-1], (sum(b[:-1]) & 0xFF) == b[-1]))
        return res, " | ".join(lines), ms
    if not be.link.ensure("3"):
        return [], "BUS INIT ERROR", (time.perf_counter() - t) * 1000
    frames, raw = be.link.request(bytes(req), header=hdr)
    ms = (time.perf_counter() - t) * 1000
    return [(f[2], K.payload(f), True) for f in frames], (hx(raw) if raw else "NO DATA"), ms

def sensor_test(be, out, name, header, req_hex, formula, unit="", n=1, stop=lambda: False):
    """Sprawdza definicje wlasnego czujnika tak, jak zrobilby to Car Scanner: naglowek + zapytanie + formula."""
    req = parse_hex(req_hex.strip()); hdr = parse_hex(header.strip()) if header and header.strip() else None
    if not req:
        out(f"  {name}: bledne zapytanie '{req_hex}'"); return None
    if header and header.strip() and (not hdr or len(hdr) != 3):
        out(f"  {name}: naglowek to 3 bajty hex, np. 686AF1, 6C10F1 lub 6810F1"); return None
    out(f"--- {name}: naglowek {hx(hdr, False) if hdr else 'domyslny (686AF1)'}, zapytanie {hx(req, False)}, formula {formula or 'A'}")
    if be.kind == "ELM":
        be.link.cmd("ATH1")
        if hdr:
            be.link.cmd("ATSH" + hx(hdr, False))
    vals = []; first_ok = None
    try:
        for i in range(max(1, n)):
            if stop():
                break
            res, raw, ms = _sensor_frames(be, hdr, req)
            if not res:
                out(f"    {raw} [{ms:.0f} ms]"); continue
            for ecu, p, ok in res:
                if p and p[0] == 0x7F:
                    out(f"    ECU {ecu:02X}: {describe_payload(p)} [{ms:.0f} ms]"); continue
                if len(p) >= len(req) and p[0] == req[0] + 0x40 and p[1:len(req)] == req[1:]:
                    data = p[len(req):]
                    try:
                        v = eval_formula(formula, data); vals.append(v); first_ok = first_ok or (ecu, data)
                        vtxt = f"{v:.4g} {unit}".strip()
                    except Exception as ex:
                        vtxt = f"blad formuly: {ex}"
                    if i == 0 or n <= 5:
                        out(f"    ECU {ecu:02X}{'' if ok else ' (SUMA BLEDNA)'}: dane {hx(data) or '-'} "
                            f"(A={data[0] if data else '-'}) -> {vtxt} [{ms:.0f} ms]")
                else:
                    out(f"    ECU {ecu:02X}: nieoczekiwana odpowiedz {hx(p)} [{ms:.0f} ms]")
    finally:
        if be.kind == "ELM":
            if hdr:
                be.link.cmd("ATSH686AF1")
            be.link.cmd("ATH0")
    if len(vals) > 1:
        out(f"    {len(vals)} odczytow: min {min(vals):.4g}, max {max(vals):.4g}, sr. {sum(vals) / len(vals):.4g} {unit}")
    if first_ok:
        out(f"    DZIALA. Do Car Scannera: zapytanie {hx(req, False)}, naglowek {hx(hdr, False) if hdr else '(domyslny)'}, "
            f"formula {formula or 'A'}, jednostka {unit or '-'}")
    else:
        out("    brak poprawnej odpowiedzi - ten czujnik w Car Scannerze nie zadziala w tej postaci")
    return vals


# ------------------------------------------------------------------ przyspieszenie i hamownia drogowa
class PerfReader:
    """Najszybszy odczyt tylko potrzebnych wartosci. ELM: pojedyncze PID-y (ok. 5/s). KKL: protokol Hondy (ok. 15-20/s)."""

    def __init__(self, be, w=None):
        self.be = be; self.w = w; self.kkl = be.kind == "KKL"; self.fails = 0
        self.names = {"rpm": (CS.HONDA_CSV["RPM"] if self.kkl else (CS.RPM, "rpm")), "spd": (CS.HONDA_CSV["Speed"] if self.kkl else (CS.SPD, "km/h")),
                      "map": (CS.HONDA_CSV["MAP"] if self.kkl else (CS.MAP, "kPa")), "tps": (CS.HONDA_CSV["TPS"] if self.kkl else (CS.TPS, "%")),
                      "iat": (CS.HONDA_CSV["IAT"] if self.kkl else (CS.IAT, CS.C)), "ect": (CS.HONDA_CSV["ECT"] if self.kkl else (CS.ECT, CS.C))}

    def get(self, what):
        """what: 'rpm' | 'spd' | 'map' | 'tps' | 'iat' | 'ect'. Zwraca {nazwa: wartosc} i czas polowy zapytania (perf_counter)."""
        t = time.perf_counter(); out = {}
        if self.kkl:
            k = self.be.link
            if not k.honda_alive() and not k.honda_enter()[0]:
                self._fail(); return {}, t
            a, n = (0x00, 3) if what in ("rpm", "spd") else ((0x10, 5) if what == "ect" else (0x11, 4))
            t = time.perf_counter(); d, _ = k.honda_read(a, n)
            if d is None:
                self._fail(); return {}, t
            v = K.honda_values({a + i: b for i, b in enumerate(d)})
            out = {q: v[h] for q, h in (("rpm", "RPM"), ("spd", "Speed"), ("map", "MAP"), ("tps", "TPS"), ("iat", "IAT"), ("ect", "ECT")) if h in v}
        else:
            pid = {"rpm": 0x0C, "spd": 0x0D, "map": 0x0B, "tps": 0x11, "iat": 0x0F, "ect": 0x05}[what]
            d = self.be.get_pid(pid)
            if d is None:
                self._fail(); return {}, t
            out = {what: K.pid_value(pid, d)}
        self.fails = 0; tm = (t + time.perf_counter()) / 2
        if self.w:
            ts = time.time() - (time.perf_counter() - tm)
            for q, x in out.items():
                self.w.write(self.names[q][0], float(x), self.names[q][1], ts)
        return out, tm

    def _fail(self):
        self.fails += 1
        if self.fails >= 4:
            self.be.reinit(); self.fails = 0


PERF_INFO = {
    "dyno": "2. bieg od 2000 do 6000 rpm (ok. 28–85 km/h) albo 3. bieg od 2000 do 4000 rpm (ok. 90 km/h), gaz do podłogi. "
            "Potem ten sam odcinek w drugą stronę – wynik to średnia z pary.",
    "coast": "Rozpędź się do ok. 95 km/h, wrzuć luz (silnik pracuje) i tocz się do 50 km/h bez hamowania. Potem to samo w drugą stronę.",
    "accel": "Zatrzymaj się, poczekaj na GOTOWE, ruszaj na pełnym gazie. Koniec wykrywa się sam (zwolnienie o 6 km/h).",
}


def perf_test(be, out, mode="dyno", stop=lambda: False, csv_dir=None, tell=lambda *a: None, max_runs=6, wot=60.0):
    # wot i 'tps' w oknie: gaz 0-100 % (pelna skala z kalibracji przepustnicy), nie surowe 11-93 % PID 0111
    """mode 'dyno': krzywa mocy i momentu z rozpedzania na jednym biegu; 'accel': czasy 0-50 / 0-100 / 60-100 km/h, 100 m, 402 m;
    'coast': wybieg na luzie (opory). Hamownia i wybieg licza przejazdy parami: +1 = tam, -1 = z powrotem.
    Przejazdy wykrywane sa same - kierowca niczego nie klika. tell(stan, wartosci, przejazdy) aktualizuje okno.
    Zwraca (przejazdy, sciezka CSV)."""
    out(f"=== {({'dyno': 'Hamownia drogowa: moc i moment', 'coast': 'Wybieg: opory auta'}).get(mode, 'Przyspieszenie')} ({be.kind}) ===")
    out("  " + PERF_INFO[mode])
    w = CS.CsvWriter(csv_dir) if csv_dir else None; rd = PerfReader(be, w); runs = []; cur = {}; iat = None
    buf = {k: deque(maxlen=4000) for k in ("rpm", "spd", "map", "tps")}; state = "czekam"; i = 0; peak = 0.0; t_run = 0.0; low = 0

    def take(what):
        v, t = rd.get(what)
        for k, x in v.items():
            if k == "tps":
                x = P.tps_full(x)                          # gaz 0-100 % z kalibracji (w CSV zostaje surowy odczyt)
            cur[k] = x
            if k in buf:
                buf[k].append((t, x))
        return what in v

    def series(k, a, b):
        q = [(t, x) for t, x in buf[k] if a <= t <= b]
        return ([t for t, _ in q], [x for _, x in q])
    try:
        take("iat"); iat = cur.get("iat"); take("ect"); n_ect = 0; n0 = time.perf_counter(); cnt = 0
        while not stop() and len(runs) < max_runs:
            i += 1; cnt += 1
            if mode == "dyno":
                if state == "czekam":
                    n_ect += 1
                    take("ect" if n_ect % 40 == 0 else ("rpm", "tps", "spd")[i % 3])
                    if cur.get("tps", 0) >= wot and cur.get("rpm", 0) > 1200 and cur.get("spd", 0) > 8:
                        state = "pomiar"; t_run = time.perf_counter() - 1.0; peak = cur["rpm"]; low = 0; i = 0
                else:
                    seq = ("rpm", "map", "rpm", "rpm") if be.kind == "KKL" else ("rpm", "rpm", "rpm", "spd", "rpm", "rpm", "rpm", "map", "rpm", "rpm", "rpm", "tps")
                    if take(seq[i % len(seq)]) and seq[i % len(seq)] == "rpm":
                        r = cur["rpm"]; low = low + 1 if r < peak - 60 else 0; peak = max(peak, r)
                    if low >= 2 or time.perf_counter() - t_run > 40:
                        t1 = max((t for t, x in buf["rpm"] if t >= t_run and x >= peak - 1), default=time.perf_counter())
                        # poczatek = pierwszy odczyt RPM po pelnym otwarciu przepustnicy
                        tw = next((t for t, x in buf["tps"] if t >= t_run and x >= wot), t_run)
                        rp = series("rpm", tw, t1); bad = P.run_reject(rp, series("spd", tw, t1), cur.get("ect"))
                        d = None if bad else P.road_dyno(rp, series("spd", tw, t1), series("map", tw, t1 + 0.3), iat)
                        if d:
                            d["nr"] = len(runs) + 1; d["dir"] = -1 if len(runs) % 2 else 1; d["ect"] = cur.get("ect"); runs.append(d)
                            cur["msg"] = f"Przejazd {d['nr']} zaliczony. " + ("Zawróć i powtórz ten sam odcinek." if d["dir"] > 0 else "Para gotowa. Możesz zakończyć albo zrobić drugą parę.")
                            out(f"  przejazd {d['nr']}: {d['gear']}. bieg, {rp[1][0]:.0f} → {rp[1][-1]:.0f} rpm w {d['dur']:.1f} s ({d['n']} próbek): "
                                f"moc {d['ps']:.0f} KM @ {d['ps_rpm']:.0f}, moment {d['nm']:.0f} Nm @ {d['nm_rpm']:.0f}"
                                + (f", z MAP {d['ps_map']:.0f} KM" if d["ps_map"] else ""))
                        else:
                            bad = bad or "za mało próbek do obliczeń"; cur["msg"] = f"Przejazd odrzucony: {bad}. Powtórz w tę samą stronę."; out(f"  odrzucony przejazd: {bad}")
                        state = "czekam"; cur.pop("tps", None)
            elif mode == "coast":
                take("tps" if i % 9 == 5 else "rpm" if i % 9 in (2, 7) else "spd"); v, r = cur.get("spd", 0), cur.get("rpm", 9999)
                free = r < min(1500, v / P.GEARS[4] * 1000 * 0.75) and cur.get("tps", 100) < 8      # luz: obroty duzo nizsze niz na 5. biegu, gaz puszczony
                if state == "czekam":
                    if free and v >= 80:
                        state = "pomiar"; t_run = time.perf_counter(); low = 0; cur.pop("msg", None)
                else:
                    low = 0 if free or v < P.COAST[1] else low + 1
                    if v < P.COAST[1] or low >= 3 or time.perf_counter() - t_run > 120:
                        sp = series("spd", t_run, time.perf_counter()); fit = P.coast_fit(sp[0], [x + 0.5 for x in sp[1]]) if v < P.COAST[1] else None      # ECU obcina ulamek km/h
                        if fit:
                            runs.append({"fit": fit, "dir": -1 if len(runs) % 2 else 1, "nr": len(runs) + 1, "spd": sp})
                            cur["msg"] = f"Wybieg {len(runs)} zaliczony. " + ("Zawróć i powtórz ten sam odcinek." if len(runs) % 2 else "Para gotowa.")
                            out(f"  wybieg {len(runs)}: {sp[1][0]:.0f} → {sp[1][-1]:.0f} km/h w {sp[0][-1] - sp[0][0]:.0f} s ({len(sp[0])} próbek)")
                        else:
                            why = "za mało próbek" if v < P.COAST[1] else "dodano gazu albo wrzucono bieg przed 50 km/h"
                            cur["msg"] = f"Wybieg odrzucony: {why}. Powtórz w tę samą stronę."; out(f"  odrzucony wybieg: {why}")
                        state = "czekam"
            else:
                if state == "pomiar" and be.kind == "ELM":     # 5.11: w trakcie rozpedzania prawie tylko predkosc (RPM co 8.)
                    take("rpm" if i % 8 == 0 else "spd")
                else:
                    take("tps" if i % (12 if state == "pomiar" else 9) == 5 else ("rpm" if i % (4 if state == "pomiar" else 3) == 0 else "spd"))
                v = cur.get("spd")
                if v is None:
                    continue
                if state == "czekam" and v == 0:
                    state = "gotowe"
                elif state == "gotowe" and v > 0:
                    state = "pomiar"; t_run = time.perf_counter() - 3.0; peak = v
                elif state == "pomiar":
                    peak = max(peak, v)
                    if v <= peak - 6 or v == 0 or time.perf_counter() - t_run > 90:
                        t1 = max((t for t, x in buf["spd"] if t >= t_run and x >= peak), default=time.perf_counter())
                        sp = series("spd", t_run, t1); z = max((j for j, x in enumerate(sp[1]) if x == 0), default=0)
                        sp = (sp[0][z:], sp[1][z:]); res = P.accel_times(sp)
                        if peak >= 40 and any(isinstance(k, tuple) for k in res):
                            r = {"spd": sp, "rpm": series("rpm", sp[0][0], t1), "res": res, "nr": len(runs) + 1}; runs.append(r)
                            out(f"  przejazd {r['nr']}: " + ", ".join(f"{k[0]}–{k[1]}: {x:.1f} s" for k, x in res.items() if isinstance(k, tuple))
                                + "".join(f", {g:.0f} m: {q[0]:.1f} s" for g, q in res.get("dist", {}).items()))
                        state = "czekam"
            tell(state, dict(cur), runs)
        rate = cnt / max(time.perf_counter() - n0, 1e-6)
        out(f"  odczyt: {rate:.1f} zapytań/s")
        if mode == "accel" and runs:
            out(f"  dokładność czasów: ok. ±{0.1 + 1 / max(rate, 1):.1f} s")
    finally:
        if w:
            w.close(); out(f"  CSV: {w.path}")
        if be.kind == "KKL":
            be.link.close()
    return runs, (w.path if w else "")


# ------------------------------------------------------------------ baza czujnikow (nazwy jak w Car Scannerze / SAE J1979)
_P = "A*100/255"; _T = "A-40"; _TRIM = "A*100/128-100"; _W = "A*256+B"
STD_PIDS = (
    (0x01, "Monitor status (MIL, DTC count)", "A&127", ""), (0x02, "Freeze frame DTC", _W, ""), (0x03, "Fuel system status", "A", "code"),
    (0x04, "Calculated engine load value", _P, "%"), (0x05, "Engine coolant temperature", _T, "°C"),
    (0x06, "Short term fuel % trim - Bank 1", _TRIM, "%"), (0x07, "Long term fuel % trim - Bank 1", _TRIM, "%"),
    (0x08, "Short term fuel % trim - Bank 2", _TRIM, "%"), (0x09, "Long term fuel % trim - Bank 2", _TRIM, "%"),
    (0x0A, "Fuel pressure", "A*3", "kPa"), (0x0B, "Intake manifold absolute pressure", "A", "kPa"), (0x0C, "Engine RPM", "(A*256+B)/4", "rpm"),
    (0x0D, "Vehicle speed", "A", "km/h"), (0x0E, "Timing advance", "A/2-64", "°"), (0x0F, "Intake air temperature", _T, "°C"),
    (0x10, "MAF air flow rate", "(A*256+B)/100", "g/s"), (0x11, "Throttle position", _P, "%"), (0x12, "Commanded secondary air status", "A", "code"),
    (0x13, "Oxygen sensors present", "A", "bity"),
) + tuple((0x14 + i, f"Oxygen sensor {i % 4 + 1} Bank {i // 4 + 1} Voltage", "A/200", "V") for i in range(8)) + (
    (0x1C, "OBD standards this vehicle conforms to", "A", "code"), (0x1D, "Oxygen sensors present (4 banks)", "A", "bity"),
    (0x1E, "Auxiliary input status", "A&1", ""), (0x1F, "Run time since engine start", _W, "s"),
    (0x21, "Distance traveled with MIL on", _W, "km"), (0x22, "Fuel rail pressure (relative to manifold vacuum)", "(A*256+B)*0.079", "kPa"),
    (0x23, "Fuel rail pressure (diesel, or gasoline direct injection)", "(A*256+B)*10", "kPa"),
) + tuple((0x24 + i, f"Oxygen sensor {i + 1} Equivalence ratio (lambda)", "(A*256+B)/32768", "") for i in range(8)) + (
    (0x2C, "Commanded EGR", _P, "%"), (0x2D, "EGR error", _TRIM, "%"), (0x2E, "Commanded evaporative purge", _P, "%"),
    (0x2F, "Fuel level input", _P, "%"), (0x30, "Warm-ups since codes cleared", "A", ""), (0x31, "Distance traveled since codes cleared", _W, "km"),
    (0x32, "Evap. system vapor pressure", "(A*256+B)/4", "Pa"), (0x33, "Barometric pressure", "A", "kPa"),
) + tuple((0x34 + i, f"Oxygen sensor {i + 1} Current", "(C*256+D)/256-128", "mA") for i in range(8)) + (
    (0x3C, "Catalyst temperature Bank 1 Sensor 1", "(A*256+B)/10-40", "°C"), (0x3D, "Catalyst temperature Bank 2 Sensor 1", "(A*256+B)/10-40", "°C"),
    (0x3E, "Catalyst temperature Bank 1 Sensor 2", "(A*256+B)/10-40", "°C"), (0x3F, "Catalyst temperature Bank 2 Sensor 2", "(A*256+B)/10-40", "°C"),
    (0x41, "Monitor status this drive cycle", "A", ""), (0x42, "Control module voltage", "(A*256+B)/1000", "V"),
    (0x43, "Absolute load value", "(A*256+B)*100/255", "%"), (0x44, "Commanded equivalence ratio", "(A*256+B)/32768", ""),
    (0x45, "Relative throttle position", _P, "%"), (0x46, "Ambient air temperature", _T, "°C"), (0x47, "Absolute throttle position B", _P, "%"),
    (0x48, "Absolute throttle position C", _P, "%"), (0x49, "Accelerator pedal position D", _P, "%"), (0x4A, "Accelerator pedal position E", _P, "%"),
    (0x4B, "Accelerator pedal position F", _P, "%"), (0x4C, "Commanded throttle actuator", _P, "%"), (0x4D, "Time run with MIL on", _W, "min"),
    (0x4E, "Time since trouble codes cleared", _W, "min"), (0x51, "Fuel type", "A", "code"), (0x52, "Ethanol fuel %", _P, "%"),
    (0x53, "Absolute evap system vapor pressure", "(A*256+B)/200", "kPa"), (0x59, "Fuel rail absolute pressure", "(A*256+B)*10", "kPa"),
    (0x5A, "Relative accelerator pedal position", _P, "%"), (0x5B, "Hybrid battery pack remaining life", _P, "%"),
    (0x5C, "Engine oil temperature", _T, "°C"), (0x5D, "Fuel injection timing", "(A*256+B)/128-210", "°"), (0x5E, "Engine fuel rate", "(A*256+B)/20", "L/h"),
    (0x61, "Driver's demand engine - percent torque", "A-125", "%"), (0x62, "Actual engine - percent torque", "A-125", "%"),
    (0x63, "Engine reference torque", _W, "Nm"),
)
EJ6_PIDS = frozenset(K.SIM_SUPPORTED)       # zgloszone przez ECU w 0100 (raporty 27.12.2026): BE 3E B8 10
# wyliczane w aplikacji: (nazwa, klucz wyniku, potrzebne PID-y, jednostka, wzor)
CALC_SENSORS = (
    ("Total fuel trim - Bank 1", "TFT", (0x06, 0x07), "%", "STFT + LTFT"),
    ("Injector duty cycle (est.)", "IDC", (0x0C, 0x0B, 0x0F, 0x06, 0x07), "%", "paliwo / (4 × wtryskiwacz)"),
    ("Engine power (est.)", "ps", (0x0C, 0x0B, 0x0F, 0x11, 0x06, 0x07), "KM", "energia paliwa × 0,40 − tarcie − pompowanie"),
    ("Engine torque (est.)", "nm", (0x0C, 0x0B, 0x0F, 0x11, 0x06, 0x07), "Nm", "KM × 7023,5 / RPM"),
    ("Fuel rate (est.)", "lph", (0x0C, 0x0B, 0x0F, 0x11, 0x06, 0x07), "L/h", "powietrze / 14,7 × (1 + TFT)"),
    ("Fuel economy (est.)", "l100", (0x0C, 0x0B, 0x0F, 0x11, 0x0D, 0x06, 0x07), "L/100km", "L/h ÷ km/h × 100"),
)
HONDA_EN = {"RPM": "Engine RPM", "Speed": "Vehicle speed", "ECT": "Engine coolant temperature", "IAT": "Intake air temperature", "MAP": "Intake manifold absolute pressure",
            "Baro": "Barometric pressure", "TPS": "Throttle position", "O2": "Oxygen sensor 1 voltage", "Bateria": "Battery voltage", "ALTF": "Alternator FR",
            "ELD": "Electrical load (ELD)", "STFT": "Short term fuel trim", "LTFT": "Long term fuel trim", "Wtrysk": "Injector pulse width", "Zaplon": "Ignition advance",
            "IACV": "IACV duty", "CelJal": "Idle target", "Petla": "Fuel system status", "Load": "Calculated load", "O2S2": "Oxygen sensor 2 voltage"}


def honda_formula(a):
    """Wzor adresu Hondy w zapisie A, B (jak w Car Scannerze)."""
    return {0x00: "(A*256+B)/4", 0x02: "A", 0x10: "wielomian (NTC)", 0x11: "wielomian (NTC)", 0x12: "A*0.716-5", 0x13: "A*0.716-5", 0x14: "A*100/255",
            0x15: "A/51.3", 0x17: "A/10.45", 0x18: "A/2.55", 0x19: "77.06-A/2.5371", 0x20: "(A/128-1)*100", 0x22: "(A/128-1)*100", 0x24: "(A*256+B)/250",
            0x26: f"(A-{K.HV['ign_off']:g})/{K.HV['ign_div']:g}", 0x28: "A/2.55", 0x29: "A/2.55", 0x76: "(A*256+B)/4", 0x9A: "A", 0x9C: "A/2.55", 0xA0: "A/51.3"}.get(a, "A")


def sensor_catalog(sup=None, own=()):
    """Lista czujnikow do wyboru jak w telefonie: [{id, grp, name, req, header, formula, unit, kind}]."""
    sup = set(EJ6_PIDS if sup is None else sup); L = []
    mk = lambda i, g, n, rq, f, u, kd, **k: L.append(dict(id=i, grp=g, name=n, req=rq, header=k.pop("header", ""), formula=f, unit=u, kind=kd, **k))
    for p, n, f, u in STD_PIDS:
        if p in sup:
            mk(f"p{p:02X}", "ecu", n, f"01{p:02X}", f, u, "obd", pid=p)
    for i, (n, key, need, u, f) in enumerate(CALC_SENSORS):
        mk(f"c{i}", "calc", n, " ".join(f"{p:02X}" for p in need), f, u, "calc", key=key, need=need)
    for a, (nm, u, n, _fn, _) in sorted(K.HONDA_SENSORS.items()):
        mk(f"h{a:02X}", "honda", HONDA_EN.get(nm, nm), f"20 05 {a:02X} {n:02X}", honda_formula(a), u.replace("deg", "°").replace("C", "°C") if u in ("deg", "C") else u, "honda", addr=a, cnt=n, key=nm)
    for i, x in enumerate(own):
        mk(f"o{i}", "own", x["name"], x["req"], x.get("formula", "A"), x.get("unit", ""), "own", header=x.get("header", ""))
    for p, n, f, u in STD_PIDS:
        if p not in sup:
            mk(f"p{p:02X}", "std", n, f"01{p:02X}", f, u, "obd", pid=p)
    return L


def read_catalog(be, s, cache=None):
    """Jeden odczyt czujnika z sensor_catalog. Zwraca (wartosc albo None, opis surowy, ms). cache: {pid: dane} w jednym przebiegu listy."""
    t = time.perf_counter(); cache = {} if cache is None else cache; kd = s["kind"]
    ms = lambda: (time.perf_counter() - t) * 1000

    def pid(p):
        if p not in cache:
            cache[p] = be.get_pid(p)
        return cache[p]
    if kd == "honda":
        if be.kind != "KKL":
            return None, "tylko KKL", 0.0
        k = be.link
        if not k.honda_alive() and not k.honda_enter()[0]:
            return None, "brak wejścia w tryb Hondy", ms()
        d, _ = k.honda_read(s["addr"], s["cnt"])
        return (K.HONDA_SENSORS[s["addr"]][3](list(d)), hx(d), ms()) if d is not None else (None, "brak odpowiedzi", ms())
    if be.kind == "KKL" and be.link.mode == "honda":
        be.link.close()                                    # powrot do OBD: nowa inicjalizacja przy nastepnym zapytaniu
    if kd == "calc":
        v = {p: K.pid_value(p, d) for p in s["need"] for d in (pid(p),) if d is not None}
        if any(p not in v for p in s["need"] if p not in (0x06, 0x07)):
            return None, "brak danych z ECU", ms()
        if s["key"] in ("TFT", "IDC"):
            return K.calc_sensors(v).get(s["key"]), "wyliczone", ms()
        r = P.from_obd(v)
        return (r[s["key"]] if r else 0.0), "wyliczone", ms()
    if kd == "obd":
        d = pid(s["pid"])
        return (None, "NO DATA", ms()) if d is None else (eval_formula(s["formula"], d), hx(d), ms())
    q = parse_hex(s["req"]) or b""; hdr = parse_hex(s["header"]) if s["header"] else None
    if be.kind == "ELM":
        be.link.cmd("ATH1")
        if hdr:
            be.link.cmd("ATSH" + hx(hdr, False))
    try:
        res, raw, _ = _sensor_frames(be, hdr, q)
    finally:
        if be.kind == "ELM":
            if hdr:
                be.link.cmd("ATSH686AF1")
            be.link.cmd("ATH0")
    for _e, p, _ok in res:
        if len(p) >= len(q) and q and p[0] == q[0] + 0x40 and p[1:len(q)] == q[1:]:
            return eval_formula(s["formula"], p[len(q):]), hx(p[len(q):]), ms()
    return None, raw, ms()


# ------------------------------------------------------------------ most Wi-Fi: Car Scanner <- (TCP, udaje ELM327) <- KKL, dane Hondy
class ElmBridge:
    """Serwer TCP zachowujacy sie jak adapter ELM327 Wi-Fi. Zapytania OBD (010C...) wypelnia danymi z protokolu Hondy, a kazdy adres
    pamieci Hondy jest dostepny jako czujnik wlasny '21aa' (odpowiedz 61 aa B0 B1). Tylko odczyt: tryby 03/04/07 -> NO DATA.
    Jeden klient naraz. Dziala, dopoki nie nacisniesz Stop."""
    PIDS = (0x01, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x11, 0x14, 0x15)

    def __init__(self, link, out, port=35000, host="0.0.0.0"):
        self.link = link; self.out = out; self.port = port; self.host = host; self.cache = {}; self.n = 0; self.reset(); self.client = ""
        self.t0 = time.perf_counter()

    def reset(self):
        self.echo = True; self.headers = False; self.spaces = True; self.last = ""

    def page(self, addr, max_age=0.08):
        """16 bajtow strony z adresem addr; swieza strona obsluguje kilka PID-ow z jednego odczytu K-line."""
        a = addr & 0xF0; c = self.cache.get(a)
        if c and time.perf_counter() - c[0] <= max_age:
            return c[1]
        if not self.link.honda_alive() and not self.link.honda_enter()[0]:
            return None
        d, _ = self.link.honda_read(a, 0x10)
        if d is None:
            return None
        self.cache[a] = (time.perf_counter(), d); return d

    def mem(self, *addr):
        out = {}
        for a in addr:
            p = self.page(a)
            if p is None:
                return None
            out[a] = p[a & 0x0F]
        return out

    def pid(self, p):
        """Dane PID-u mode 01 z adresow Hondy albo None."""
        clip = lambda x: min(255, max(0, int(round(x))))
        S = K.HONDA_SENSORS
        def val(a):
            m = self.mem(*range(a, a + S[a][2]))
            return None if m is None else S[a][3]([m[a + i] for i in range(S[a][2])])
        if p == 0x0C:
            m = self.mem(0x00, 0x01); return None if m is None else bytes([m[0], m[1]])
        if p == 0x01:                                       # MIL z bitu 0x0B.5 (zgodne na P2P - do potwierdzenia na P2E)
            # liczba kodow nieznana: MIL ON -> 1, OFF -> 0. Monitory: brak danych (zera). Tryb 03 nadal NO DATA.
            m = self.mem(0x0B); return None if m is None else bytes([0x81 if m[0x0B] & 0x20 else 0x00, 0, 0, 0])
        raw = {0x04: 0x9C, 0x06: 0x20, 0x07: 0x22, 0x0D: 0x02, 0x11: 0x14}
        if p in raw:
            m = self.mem(raw[p]); return None if m is None else bytes([m[raw[p]]])
        if p == 0x03:
            m = self.mem(0x9A); return None if m is None else bytes([m[0x9A], 0])
        conv = {0x05: (0x10, lambda x: x + 40), 0x0F: (0x11, lambda x: x + 40), 0x0B: (0x12, lambda x: x), 0x0E: (0x26, lambda x: (x + 64) * 2)}
        if p in conv:
            x = val(conv[p][0]); return None if x is None else bytes([clip(conv[p][1](x))])
        if p in (0x14, 0x15):
            x = val(0x15 if p == 0x14 else 0xA0); return None if x is None else bytes([clip(x * 200), 0xFF])
        return None

    def _fmt(self, pl):
        b = bytes([0x48, 0x6B, 0x10]) + pl if self.headers else pl
        if self.headers:
            b += bytes([sum(b) & 0xFF])
        return hx(b, self.spaces)

    def answer(self, line):
        """Odpowiedz na jedna linie od Car Scannera (bez echa i znaku >)."""
        u = line.upper().replace(" ", "")
        if not u:
            u = self.last
        self.last = u
        if u.startswith("AT"):
            a = u[2:]
            if a in ("Z", "WS", "D"):
                self.reset(); return "OK" if a == "D" else "ELM327 v1.5"
            for k, attr in (("E", "echo"), ("H", "headers"), ("S", "spaces")):
                if a in (k + "0", k + "1"):
                    setattr(self, attr, a[1] == "1"); return "OK"
            if a == "I":
                return "ELM327 v1.5"
            if a == "@1":
                return "Honda KKL bridge"
            if a == "DP":
                return "ISO 9141-2"
            if a == "DPN":
                return "3"
            if a == "KW":
                return "1:08 2:08"
            if a == "RV":
                m = self.mem(0x17); return f"{K.HONDA_SENSORS[0x17][3]([m[0x17]]):.1f}V" if m else "0.0V"
            return "OK"
        if u.startswith("ST") or any(c not in "0123456789ABCDEF" for c in u):
            return "?"
        q = bytes.fromhex(u[:len(u) - len(u) % 2])
        if len(q) == 2 and q[0] == 0x01:
            if q[1] == 0x00:
                m = sum(1 << (32 - p) for p in self.PIDS); return self._fmt(bytes([0x41, 0]) + m.to_bytes(4, "big"))
            d = self.pid(q[1]) if q[1] in self.PIDS else None
            return "NO DATA" if d is None else self._fmt(bytes([0x41, q[1]]) + d)
        if len(q) == 2 and q[0] == 0x21:                    # 21aa -> dwa bajty pamieci Hondy od adresu aa
            hi = q[1] + 1 if (q[1] & 0x0F) < 0x0F else q[1]; m = self.mem(q[1], hi)
            return "NO DATA" if m is None else self._fmt(bytes([0x61, q[1], m[q[1]], m[hi]]))
        return "NO DATA"

    def run(self, stop, ready=None):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port)); srv.listen(1); srv.settimeout(0.3); self.port = srv.getsockname()[1]
        if ready:
            ready(self.port)
        if self.page(0x00) is None:
            self.out("  ! brak wejścia w tryb Hondy (zapłon ON?) – próbuję dalej w tle")
        else:
            self.out("  tryb Hondy aktywny – można łączyć telefon")
        try:
            while not stop():
                try:
                    c, adr = srv.accept()
                except socket.timeout:
                    self.page(0x00, 1.5)                   # podtrzymanie sesji, gdy telefon milczy (albo ponowne wejscie)
                    continue
                self.client = adr[0]; self.out(f"  telefon połączony: {adr[0]}"); self.reset(); self.n = 0; self.t0 = time.perf_counter()
                try:
                    self._serve(c, stop)
                except OSError as ex:
                    if isinstance(ex, K.LinkLost):
                        raise
                    self.out(f"  telefon rozłączony ({ex})")
                finally:
                    c.close(); self.client = ""
        finally:
            srv.close(); self.link.close()

    def _serve(self, c, stop):
        c.settimeout(0.2); buf = b""; t_log = time.perf_counter()
        while not stop():
            try:
                d = c.recv(1024)
            except socket.timeout:
                self.page(0x00, 1.5); continue
            if not d:
                self.out("  telefon rozłączony"); return
            buf += d
            while b"\r" in buf:
                ln, buf = buf.split(b"\r", 1); txt = ln.decode(errors="ignore").strip()
                echo = (txt + "\r") if self.echo else ""; r = self.answer(txt); self.n += 1
                c.sendall((echo + r + "\r\r>").encode())
            if time.perf_counter() - t_log > 15:
                t_log = time.perf_counter(); self.out(f"  {self.n} zapytań, {self.n / max(time.perf_counter() - self.t0, 1):.1f}/s")


def local_ips():
    """Adresy IPv4 tego komputera do wpisania w telefonie."""
    ips = set()
    try:
        ips |= {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        pass
    try:                                                    # adres interfejsu wyjsciowego (nic nie jest wysylane)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("192.168.137.2", 9)); ips.add(s.getsockname()[0]); s.close()
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


BRIDGE_SENSORS = (("ELD", "2119", "77.06-A/2.5371", "A"), ("Injector pulse width", "2124", "(A*256+B)/250", "ms"), ("IACV", "2128", "A/2.55", "%"),
                  ("Battery (ECU)", "2117", "A/10.45", "V"), ("Alternator FR", "2118", "A/2.55", "%"), ("Brake", "2108", "GetBit(A,3)", ""),
                  ("A/C clutch", "210B", "GetBit(A,1)", ""))
