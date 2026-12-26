"""Физические кнопки планшета напрямую из evdev: работают и в меню, и поверх видео."""
import glob, os, select, struct, threading, time

FMT = "llHHi"
SIZE = struct.calcsize(FMT)
EV_KEY = 1
ACTIONS = {125: "home", 126: "home", 172: "home", 115: "louder", 114: "quieter", 113: "mute"}


def decode(buf):
    """(код, это повтор) для нажатий; отпускания пропускаем."""
    for i in range(0, len(buf) - SIZE + 1, SIZE):
        _, _, kind, code, value = struct.unpack_from(FMT, buf, i)
        if kind == EV_KEY and value:
            yield code, value == 2


def watch(on_action, log):
    fds = {}

    def scan():
        for p in glob.glob("/dev/input/event*"):
            if p in fds.values():
                continue
            try:
                name = open(f"/sys/class/input/{os.path.basename(p)}/device/name").read().strip()
                if "Touch" not in name:
                    fds[os.open(p, os.O_RDONLY | os.O_NONBLOCK)] = p
            except OSError as e:
                log(f"кнопки: {p} {e}")

    def run():
        last = -99
        while True:
            if time.monotonic() - last > 15:  # клавиатуру могли подключить позже
                last = time.monotonic()
                scan()
            if not fds:
                time.sleep(5)
                continue
            for fd in select.select(list(fds), [], [], 15)[0]:
                try:
                    buf = os.read(fd, SIZE * 64)
                except OSError:
                    os.close(fd)
                    del fds[fd]
                    continue
                for code, repeat in decode(buf):
                    log(f"key {code} {fds[fd]}")
                    act = ACTIONS.get(code)
                    if act and not (repeat and act in ("home", "mute")):
                        on_action(act)
    threading.Thread(target=run, daemon=True).start()
