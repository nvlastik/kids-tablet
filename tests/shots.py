"""Снимки экранов с живым Rutube: shots.py <папка>"""
import os, sys, time, tempfile
from pathlib import Path
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
os.environ.update(SDL_VIDEODRIVER="dummy", KIDS_DATA=os.environ.get("KIDS_DATA") or tempfile.mkdtemp())
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]
import kids
class P:
    def __init__(s, *a): pass
    def start(s): pass
    def alive(s): return True
    def play(s, *a): return 1
    def set_volume(s, v): pass
    def stop(s): pass
    def close(s): pass
a = kids.App(P, windowed=True)
def settle(sec=6):
    end = time.time() + sec
    while time.time() < end:
        a.step(100)
        if a.thumbs.q.empty() and not a.thumbs.asked and a.top.get("videos", 1) is not None: break
    a.draw()
def shot(n): kids.pygame.image.save(a.screen, str(out / f"{n}.png"))
settle(12); shot("home"); a.turn(1); a.draw(); settle(); shot("home2"); a.turn(-1)
v = a.api.hero(a.cfg["heroes"][8])
a.recent = [{"video": v[0], "pos": 120, "duration": 400, "hero": "Маша и Медведь"}]; a.draw(); settle()
a.open_hero(a.cfg["heroes"][8]); settle(); shot("vk"); a.go_home()
a.query = "три кота"; a.do_search(); settle(); shot("found"); a.go_home()
a.stack.append({"kind": "pin", "mode": "enter", "typed": "12", "note": "Введите PIN"}); a.draw(); shot("pin")
a.stack.append({"kind": "parent", "wifi": "Дом · 192.168.1.5", "note": ""}); a.draw(); shot("parent")
N = [("Дом", 82, 1, 1), ("Соседи", 55, 0, 1), ("Кафе", 40, 0, 0)]
a.stack.append({"kind": "wifi", "page": 0, "note": "", "nets": [{"ssid": s, "signal": q, "used": bool(u), "saved": bool(u), "secure": bool(k), "enterprise": False} for s, q, u, k in N]}); a.draw(); shot("wifi")
a.stack.append({"kind": "password", "ssid": "Соседи", "typed": "parol123", "layout": 0, "note": "", "busy": False}); a.draw(); shot("password")
a.running = False
