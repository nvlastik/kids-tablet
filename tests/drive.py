"""Проверка на планшете: касания через XTest, замеры и снимки. drive.py <папка> <лог приложения> <сценарий>"""
import ctypes, glob, json, os, re, socket, subprocess, sys, time
out, logf, plan = sys.argv[1:4]; os.makedirs(out, exist_ok=True)
X, T = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
d = ctypes.c_void_p(X.XOpenDisplay(b":0")); pos = 0
def tap(x, y):
    global pos
    pos = os.path.getsize(logf)
    T.XTestFakeMotionEvent(d, -1, x, y, 0); X.XSync(d, 0); time.sleep(.03)
    T.XTestFakeButtonEvent(d, 1, 1, 0); X.XSync(d, 0); time.sleep(.05)
    T.XTestFakeButtonEvent(d, 1, 0, 0); X.XSync(d, 0)
def wait(name, pat, limit=12):
    t = time.monotonic()
    while time.monotonic() - t < limit:
        if re.search(pat, open(logf, "rb").read()[pos:].decode(errors="replace")):
            print(f"{name}: {time.monotonic() - t:.2f} с", flush=True); return True
        time.sleep(.03)
    print(f"{name}: НЕ ДОЖДАЛАСЬ {limit} с", flush=True)
def shot(n):
    subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-f","x11grab","-video_size","1280x800","-i",":0","-frames:v","1","-vf","scale=640:-1",f"{out}/{n}.png"])
def mpv(*cmd):
    s = socket.socket(socket.AF_UNIX); s.connect(max(glob.glob("/run/user/1000/kids-mpv-*.sock"), key=os.path.getmtime)); s.settimeout(3)
    s.sendall(json.dumps({"command": cmd, "request_id": 987}).encode() + b"\n")
    for line in s.makefile():
        m = json.loads(line)
        if m.get("request_id") == 987: return m.get("data")
def stats(sec=5):
    pid = mpv("get_property", "pid"); f = lambda: sum(map(int, open(f"/proc/{pid}/stat").read().rsplit(")",1)[1].split()[11:13]))
    a = f(); time.sleep(sec); b = f()
    print("   ", f"CPU {(b-a)/sec:.0f}%", {k: mpv("get_property", k) for k in ("hwdec-current","height","container-fps","frame-drop-count","decoder-frame-drop-count","time-pos","volume")}, flush=True)
exec(open(plan).read())
