"""Wi-Fi через nmcli: список сетей, подключение, состояние."""
import os, socket, subprocess

ENV = {**os.environ, "LC_ALL": "C.UTF-8"}
OLD = " (старый)"


def nmcli(*args, timeout=20):
    try:
        r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout, env=ENV, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:  # в тексте исключения были бы аргументы, а среди них пароль
        raise OSError("nmcli не ответил вовремя") from None
    if r.returncode:
        raise OSError(r.stderr.strip() or r.stdout.strip() or f"nmcli {r.returncode}")
    return r.stdout


def split(line):
    """nmcli -t разделяет поля двоеточием, а двоеточия и косые черты внутри полей экранирует."""
    fields, i = [""], 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line):
            i += 1
            fields[-1] += line[i]
        elif line[i] == ":":
            fields.append("")
        else:
            fields[-1] += line[i]
        i += 1
    return fields


def parse_scan(text):
    best = {}
    for line in text.splitlines():
        f = split(line)
        if len(f) < 4 or not f[1]:
            continue
        used, ssid, signal, security = f[0] == "*", f[1], int(f[2] or 0), f[3].strip()
        old = best.get(ssid)
        if not old or used or (signal > old["signal"] and not old["used"]):
            best[ssid] = {"ssid": ssid, "signal": signal, "secure": security not in ("", "--"), "used": used,
                          "enterprise": "802.1X" in security}
    return sorted(best.values(), key=lambda n: (not n["used"], -n["signal"]))


def saved():
    """Имя профиля совпадает с именем сети: так их создаём мы и setup.sh."""
    return {f[0] for f in map(split, nmcli("-t", "-f", "NAME,TYPE", "con", "show").splitlines())
            if len(f) > 1 and "wireless" in f[1]}


def scan():
    nets = parse_scan(nmcli("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes", timeout=30))
    known = saved()
    for n in nets:
        n["saved"] = n["ssid"] in known
    return nets


def connect(ssid, password=None):
    """Без пароля - сохранённая или открытая сеть. Неверный пароль не ломает сохранённый профиль."""
    known = ssid in saved()
    if password is None and known:
        nmcli("-w", "35", "con", "up", "id", ssid, timeout=40)
        return
    if known:
        nmcli("con", "modify", "id", ssid, "connection.id", ssid + OLD, "connection.autoconnect", "no")
    try:
        nmcli("-w", "40", "dev", "wifi", "connect", ssid, *(["password", password] if password else []), "name", ssid, timeout=50)
        nmcli("con", "modify", "id", ssid, "connection.autoconnect-retries", "0")
    except OSError:
        if ssid in saved():
            nmcli("con", "delete", "id", ssid)
        if known:
            nmcli("con", "modify", "id", ssid + OLD, "connection.id", ssid, "connection.autoconnect", "yes")
        raise
    if known:
        nmcli("con", "delete", "id", ssid + OLD)


def current():
    try:
        for line in nmcli("-t", "-f", "TYPE,STATE,CONNECTION", "dev", timeout=8).splitlines():
            f = split(line)
            if f[0] == "wifi" and f[1] == "connected":
                return f[2]
    except OSError:
        pass
    return None


def address():
    """Свой адрес в сети; пакеты при этом не отправляются."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
    except OSError:
        return ""
