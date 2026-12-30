"""
bt_scan.py - autodetekcja ELM327 przez Bluetooth (Windows).
1) porty COM Bluetooth (pyserial) - z hwid odczytywany MAC urzadzenia (port 'przychodzacy' ma MAC 000000000000 - pomijany),
2) sparowane urzadzenia z rejestru Windows (nazwa + MAC), takze bez portu COM,
3) proba: ATZ (i ATI) - urzadzenie, ktore odpowie 'ELM327', jest adapterem. Dla MAC bez COM - proba przez RFCOMM.
Tylko odczyt (komendy AT do adaptera). Nic nie wysyla do ECU.
"""
import re, time

MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def norm_mac(s):
    """'001DA568988B' / '00-1d-a5-68-98-8b' / '00:1D:A5:68:98:8B' -> '00:1D:A5:68:98:8B' (albo '' gdy niepoprawny)."""
    h = re.sub(r"[^0-9A-Fa-f]", "", s or "").upper()
    if len(h) != 12:
        return ""
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


def mac_from_hwid(hwid):
    """BTHENUM\\{00001101-...}_LOCALMFG&0002\\7&2A...&0&001DA568988B_C00000000 -> 00:1D:A5:68:98:8B"""
    m = re.search(r"&([0-9A-F]{12})_C[0-9A-F]+", (hwid or "").upper())
    if not m or m.group(1) == "000000000000":
        return ""
    return norm_mac(m.group(1))


def bt_com_ports():
    """[(port, mac, opis, przychodzacy)] - porty COM utworzone przez parowanie Bluetooth."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in list_ports.comports():
        d = f"{p.description} {p.hwid}".upper()
        if "BTHENUM" not in d and "BLUETOOTH" not in d:
            continue
        mac = mac_from_hwid(p.hwid)
        out.append((p.device, mac, p.description, "000000000000" in d))
    return out


def paired_devices():
    """{MAC: nazwa} z rejestru Windows (HKLM\\...\\BTHPORT\\Parameters\\Devices). Inny system / brak dostepu -> {}."""
    out = {}
    try:
        import winreg
    except ImportError:
        return out
    try:
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices")
    except OSError:
        return out
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(k, i)
        except OSError:
            break
        i += 1
        name = ""
        try:
            with winreg.OpenKey(k, sub) as dk:
                raw, _ = winreg.QueryValueEx(dk, "Name")
                if isinstance(raw, bytes):
                    name = raw.split(b"\x00")[0].decode("utf-8", "ignore")
                else:
                    name = str(raw)
        except OSError:
            pass
        mac = norm_mac(sub)
        if mac:
            out[mac] = name
    return out


def _talk(ser, cmd, wait=3.0):
    try:
        ser.reset_input_buffer()
    except Exception:
        pass
    ser.write((cmd + "\r").encode()); t = time.perf_counter(); buf = bytearray()
    while time.perf_counter() - t < wait:
        n = ser.in_waiting
        if n:
            buf += ser.read(n)
            if b">" in buf:
                break
        else:
            time.sleep(0.01)
    return buf.decode(errors="ignore").replace("\r", " ").replace("\n", " ").replace(">", "").strip()


def probe(port="", mac="", baud=38400, stop=lambda: False):
    """Czy pod portem / MAC jest ELM327? Zwraca (ok, opis, czas_s)."""
    t = time.perf_counter(); ser = None
    try:
        if mac and not port:
            import elm_core as E
            ser = E.RfcommSerial(mac)
        else:
            import serial
            ser = serial.Serial(port, baud, timeout=0.01, write_timeout=2)
        if stop():
            return False, "przerwano", time.perf_counter() - t
        r = _talk(ser, "ATZ", 4.0)
        if "ELM" not in r.upper():
            r2 = _talk(ser, "ATI", 2.0); r = (r + " " + r2).strip()
        ok = "ELM" in r.upper()
        info = re.sub(r"\s+", " ", r)[:60] or "brak odpowiedzi"
        if ok:
            v = _talk(ser, "ATRV", 2.0)
            if v:
                info += f" · {v.replace('ATRV', '').strip()}"
        return ok, info, time.perf_counter() - t
    except Exception as ex:
        return False, f"{type(ex).__name__}: {str(ex)[:70]}", time.perf_counter() - t
    finally:
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass


def scan(out=print, stop=lambda: False, probe_all=True, baud=38400):
    """Lista kandydatow [{'name','mac','port','ok','info'}], ELM na poczatku. probe_all=False -> bez prob (tylko lista)."""
    names = paired_devices(); rows = []; seen = set()
    ports = bt_com_ports()
    out(f"Bluetooth: porty COM {len(ports)}, sparowane urządzenia w rejestrze: {len(names)}")
    for port, mac, desc, incoming in ports:
        if incoming:
            out(f"  {port}: port przychodzący (MAC 000000000000) - pomijam, ELM używa wychodzącego"); continue
        rows.append({"name": names.get(mac, "") or desc, "mac": mac, "port": port, "ok": None, "info": ""})
        seen.add(mac)
    for mac, nm in names.items():
        if mac not in seen:
            rows.append({"name": nm, "mac": mac, "port": "", "ok": None, "info": ""})
    if probe_all:
        for r in rows:
            if stop():
                out("  przerwano"); break
            what = r["port"] or f"RFCOMM {r['mac']}"
            out(f"  sprawdzam {what} ({r['name'] or '?'})… (urządzenie wyłączone = do ok. 20 s)")
            ok, info, dt = probe(r["port"], r["mac"] if not r["port"] else "", baud, stop)
            r["ok"], r["info"] = ok, info
            out(f"    {'ELM327 ✓' if ok else 'nie ELM'}: {info} ({dt:.1f} s)")
    rows.sort(key=lambda r: (r["ok"] is not True, not r["port"], r["name"]))
    return rows


MAC_HELP = ("Sparuj adapter w Windows (PIN 1234 lub 0000), potem 'Skanuj BT' pokaże port COM i MAC. Połączenie po MAC nie zależy od numeru COM; "
            "gdy nie działa, użyj portu COM. Adaptery tylko BLE nie są obsługiwane.")
