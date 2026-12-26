"""Детская оболочка: картинки вместо меню, никакого браузера."""
import json, os, queue, subprocess, sys, threading, time, traceback

os.environ.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame

import keys, net, sources, updater
from net import BASE, DATA, HERE
from parent import ParentScreens
from player import Player
from ui import ACCENT, BAR_Y, BG, CARD, COLORS, H, INK, PER_PAGE, TOUCH_TOP, W, WHITE, Canvas, Thumbs

EXIT_TO_CONSOLE = 42  # session.sh выходит только с этим кодом
LETTERS = ["йцукенгшщзх", "фывапролджэ", "ячсмитьбюъё"]
STATE = DATA / "state.json"
IDLE_SCREEN_OFF = 15 * 60
PAUSE_LIMIT = 15 * 60  # забытая пауза: запоминаем место и выходим в меню, там экран погаснет
STALL = 45  # столько секунд без движения - связь зависла, даже если ошибки нет
PLAYER_HEAVY, PLAYER_LIMIT = 330, 600  # МБ: перезапуск mpv между сериями и посреди очень длинного ролика
RETRY_EVERY, RETRY_TIMES = 20, 30  # после обрыва сети пробуем сами 10 минут
FRESH_START = 24 * 3600  # раз в сутки, когда никто не смотрит, перезапускаемся начисто
DEBUG = bool(os.environ.get("KIDS_DEBUG"))


def log(msg):
    if DEBUG:
        print(f"{time.monotonic():.2f} {msg}", flush=True)


class App(Canvas, ParentScreens):
    def __init__(self, player_factory=Player, windowed=False):
        pygame.display.init()
        pygame.font.init()
        self.screen = pygame.display.set_mode((W, H), 0 if windowed else pygame.FULLSCREEN)
        pygame.mouse.set_visible(windowed)
        font = pygame.font.match_font("dejavusans,arial", bold=True)
        self.fonts = {s: pygame.font.Font(font, s) for s in (20, 26, 34, 44)}
        self.cfg = json.loads((HERE / "config.json").read_text("utf-8"))
        self.api = sources.Library(self.cfg)
        self.jobs = queue.SimpleQueue()
        self.thumbs = Thumbs(self.post)
        self.stack = [{"kind": "home"}]
        self.home_page = 0
        self.buttons, self.dirty, self.running, self.token = [], True, True, 0
        self.exit_code = 0
        self.down = None
        self.last_down = 0
        self.playing = None
        self.query = ""
        self.load_state()
        self.volume_until = 0
        self.usb = []
        self.restart_at = None
        self.last_touch = self.started_at = time.monotonic()
        self.healthy = False
        self.player = player_factory(lambda m: self.post(lambda: self.on_player(m), redraw=False),
                                     os.environ.get("KIDS_AUDIO"))
        self.player.start()
        self.player.set_volume(self.volume)
        keys.watch(lambda a: self.post(lambda: self.on_key(a), redraw=False), log)
        if not windowed:
            self.blanking(True)
        for work in (self.warm_up, self.watch_usb, self.watch_updates):
            threading.Thread(target=work, daemon=True).start()

    # --- фоновые задачи ---
    def post(self, fn, redraw=True):
        self.jobs.put((fn, redraw))

    def background(self, work, done, failed=None):
        def run():
            try:
                res = work()
            except Exception as e:
                print("ошибка:", repr(e)[:300], file=sys.stderr)
                if failed:
                    self.post(failed)
            else:
                self.post(lambda: done(res))
        threading.Thread(target=run, daemon=True).start()

    def warm_up(self):
        """Списки заранее, по одному, чтобы не тормозить касания."""
        try:
            sources.prune()
        except OSError as e:
            print("кэш:", repr(e), file=sys.stderr)
        for h in self.cfg["heroes"]:
            time.sleep(1.5)
            try:
                self.api.hero(h)
            except Exception as e:
                print("список:", h["name"], repr(e)[:200], file=sys.stderr)

    def watch_usb(self):
        seen = None
        while self.running:
            now = sources.usb_signature()
            if now != seen:
                seen = now
                try:
                    if now:
                        folders = sources.usb_scan()
                        if any((sources.USB_ROOT / d / "reset-pin.txt").is_file() for d in now):
                            self.post(self.forget_pin)
                    else:
                        folders = []
                    self.post(lambda f=folders: setattr(self, "usb", f))
                except OSError as e:
                    print("флешка:", repr(e), file=sys.stderr)
            time.sleep(2)

    def watch_updates(self):
        time.sleep(90)
        while self.running:
            try:
                new = updater.check(self.cfg.get("update_url"))
                if new:
                    print("установлено обновление", new, flush=True)
                    self.post(lambda: setattr(self, "update_ready", True), redraw=False)
                pause = 12 * 3600
            except Exception as e:
                print("обновление:", repr(e)[:200], file=sys.stderr)
                pause = 3600
            time.sleep(pause)
            try:
                sources.prune()  # планшет может не выключаться месяцами
            except OSError as e:
                print("кэш:", repr(e), file=sys.stderr)

    update_ready = False
    troubles = []
    retry_at, retries, memory_at = 0, 0, 0
    entry = None

    # --- состояние ---
    def load_state(self):
        """Любая порча файла даёт настройки по умолчанию, а не вечный перезапуск."""
        try:
            d = json.loads(STATE.read_text("utf-8"))
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        recent, saved, volume = d.get("recent"), d.get("settings"), d.get("volume")

        def good(r):
            v = r.get("video") if isinstance(r, dict) else None
            return (isinstance(v, dict) and all(isinstance(v.get(k), str) for k in ("id", "title", "thumb")) and ":" in v["id"]
                    and isinstance(v.get("duration"), (int, float)) and isinstance(r.get("pos"), (int, float)))
        self.recent = [r for r in recent if good(r)] if isinstance(recent, list) else []
        saved = saved if isinstance(saved, dict) else {}
        limit, pin = saved.get("max_volume"), saved.get("pin")
        self.settings = {"max_volume": limit if type(limit) is int and 10 <= limit <= 100 else 100,
                         "pin": pin if isinstance(pin, dict) and {"salt", "hash"} <= pin.keys() else None}
        self.volume = max(0, min(volume if type(volume) is int else 45, self.settings["max_volume"]))

    def save_state(self):
        data = {"recent": self.recent[:30], "volume": self.volume, "settings": self.settings}
        try:
            net.write_atomic(STATE, json.dumps(data).encode())
        except OSError as e:  # полный или сломанный диск не должен мешать смотреть
            print("не сохранилось:", repr(e), file=sys.stderr)

    def forget_pin(self):
        self.settings["pin"] = None
        self.save_state()

    def remember(self, finished=False):
        p = self.playing
        if not p or (p["pos"] < 5 and not finished):
            return
        v = p["video"]
        self.recent = [r for r in self.recent if r["video"]["id"] != v["id"]]
        if not finished and p["pos"] < (p["duration"] or 1e9) - 20:
            self.recent.insert(0, {"video": v, "pos": int(p["pos"]), "duration": int(p["duration"]), "hero": p["hero"]})
        self.save_state()

    # --- переходы ---
    @property
    def top(self):
        return self.stack[-1]

    def go_home(self):
        """Кнопка Win: из любого места, в том числе из видео."""
        self.stop_playing()
        self.token += 1
        self.stack = [{"kind": "home"}]
        self.dirty = True

    def stop_playing(self):
        if self.playing:
            self.remember()
            self.playing = None
            self.player.stop()
            self.blanking(True)

    def on_key(self, action):
        self.last_touch = time.monotonic()
        if action == "home":
            return self.go_home()
        if action == "mute":
            self.set_volume(0 if self.volume else 40)
        else:
            self.set_volume(self.volume + (5 if action == "louder" else -5))
        self.volume_until = time.monotonic() + 1.5
        self.dirty = True

    def set_volume(self, v):
        self.volume = max(0, min(self.settings["max_volume"], v))
        self.player.set_volume(self.volume)

    def back(self):
        self.token += 1
        self.stop_playing()  # ушли, пока серия открывалась или переподключалась
        if len(self.stack) > 1:
            self.stack.pop()

    def open_list(self, title, load, cover=None, hero=None):
        self.token += 1
        token = self.token
        scr = {"kind": "grid", "title": title, "videos": None, "page": 0, "error": False, "cover": cover, "hero": hero}
        scr["retry"] = lambda: (self.stack.pop(), self.thumbs.retry(), self.open_list(title, load, cover, hero))
        self.stack.append(scr)

        def done(videos):
            if token == self.token:
                scr["videos"] = videos
                self.retries = 0

        def failed():
            if token == self.token:
                scr["error"] = True
                self.retry_at = time.monotonic() + RETRY_EVERY
        self.background(load, done, failed)

    def open_hero(self, h):
        self.open_list(h["name"], lambda: self.api.hero(h), h["cover"], h["name"])

    def open_usb(self):
        folders = self.usb
        if len(folders) == 1:
            return self.open_list(folders[0][0], lambda: folders[0][1])
        self.stack.append({"kind": "folders", "page": 0, "folders": folders})

    def do_search(self):
        q = self.query.strip()
        if q:
            self.open_list(q, lambda: self.api.search(q))

    # --- просмотр ---
    def play(self, video, pos=0, queue_=None, hero=None, auto=0):
        """queue_ - список, из которого серии идут подряд; auto - сколько серий подряд не открылось само."""
        self.token += 1
        token = self.token
        scr = {"kind": "loading", "video": video, "error": False}
        scr["retry"] = lambda: (self.stack.pop(), self.play(video, pos, queue_, hero))
        self.stack.append(scr)
        self.dirty = True
        self.playing = {"video": video, "pos": 0, "start": pos, "urls": [], "duration": video["duration"], "queue": queue_,
                        "hero": hero, "started": False, "token": token, "paused": False, "alive": time.monotonic(), "saved": time.monotonic(), "reopened": 0, "auto": auto}
        self.open_streams()

    def open_streams(self):
        p = self.playing
        p["opened"] = False

        def done(urls):
            if self.playing is p:
                if p["reopened"] > 1:  # связь рвётся повторно: берём качество пониже
                    urls = urls[2:] or urls
                p["urls"], p["opened"] = urls[1:4], True
                self.load(p, urls[0])

        def failed():
            if self.playing is p:
                self.play_failed()
        self.background(lambda: self.api.streams(p["video"]["id"]), done, failed)

    def load(self, p, url):
        if self.player.memory() > PLAYER_HEAVY:
            self.renew_player()
        p["alive"] = time.monotonic()
        p["entry"], p["load"] = None, self.player.play(url, p["pos"] or p["start"])

    def renew_player(self):
        print("плеер занял", self.player.memory(), "МБ, перезапускаю", file=sys.stderr)
        self.player.restart()
        self.player.set_volume(self.volume)

    def on_player(self, m):
        p, ev = self.playing, m.get("event")
        if ev == "client-message":
            args = m.get("args") or []
            if len(args) == 2 and args[0] == "kids":
                self.on_key(args[1])
            return
        if ev == "player-gone":
            if not self.running or self.player.alive():
                return
            self.player.start()  # mpv упал: поднимаем и продолжаем с того же места
            self.player.set_volume(self.volume)
            if p:
                self.reopen()
            return
        if ev == "start-file":
            self.entry = m.get("playlist_entry_id")
        if not p or not p["opened"]:
            return
        if ev == "loaded":
            if m["load"] == p["load"]:
                p["entry"] = m["entry"]
                if not m["ok"]:
                    self.on_end(p, "error")
            return
        entry = m.get("playlist_entry_id") if ev == "end-file" else self.entry
        if p["entry"] is None or entry != p["entry"]:
            return  # запоздалое событие предыдущего ролика
        if ev == "playback-restart" and not p["started"]:
            p["started"] = True
            p["auto"] = 0
            self.retries = 0
            p["alive"] = time.monotonic()
            self.blanking(False)
            log("video started")
        elif ev == "property-change" and m.get("name") == "duration" and m.get("data"):
            p["duration"] = m["data"]
        elif ev == "property-change" and m.get("name") == "time-pos" and m.get("data"):
            p["pos"] = m["data"]
            p["alive"] = time.monotonic()
            if time.monotonic() - p["saved"] > 20:
                p["saved"] = time.monotonic()
                self.remember()
            if p["reopened"] and p["pos"] > p["reopened_pos"] + 60:
                p["reopened"] = 0
        elif ev == "property-change" and m.get("name") == "pause":
            p["paused"] = bool(m.get("data"))
            p["alive"] = time.monotonic()
        elif ev == "end-file":
            self.on_end(p, m.get("reason"))

    def on_end(self, p, reason):
        if reason == "stop":
            self.finish()
        elif reason == "error" and p["urls"]:
            self.load(p, p["urls"].pop(0))
        elif reason == "error" and not p["started"]:
            self.play_failed()
        elif reason == "error" or (reason == "eof" and p["duration"] and p["pos"] < p["duration"] - 30):
            self.reopen()  # оборвалась сеть или устарел адрес после долгой паузы
        elif reason == "eof":
            self.next_episode(p)

    def reopen(self):
        p = self.playing
        self.remember()
        if p["reopened"] >= 3:
            return self.play_failed()
        p["reopened"] += 1
        p["reopened_pos"] = p["pos"]
        self.dirty = True
        p["opened"] = False
        threading.Timer(2 * p["reopened"], lambda: self.post(lambda: self.open_streams() if self.playing is p else None)).start()

    def play_failed(self):
        """Своя серия - показываем ошибку; включённая автоматически - пробуем следующую, но не бесконечно."""
        p = self.playing
        if p["auto"] and p["auto"] < 4 and p["queue"]:
            return self.next_episode(p, failed=True)
        self.playing = None
        self.blanking(True)
        if self.top["kind"] == "loading":  # «ещё раз» продолжит с того места, где оборвалось
            at = p["pos"] or p["start"]
            self.top["error"] = True
            self.retry_at = time.monotonic() + RETRY_EVERY
            self.top["retry"] = lambda: (self.stack.pop(), self.play(p["video"], at, p["queue"], p["hero"]))
        self.player.stop()
        self.dirty = True

    def finish(self):
        self.remember()
        self.playing = None
        self.blanking(True)
        if self.top["kind"] == "loading":
            self.stack.pop()
        self.dirty = True
        log("video ended")

    def next_episode(self, p, failed=False):
        if not failed:
            self.remember(finished=True)
        self.playing = None
        if self.top["kind"] == "loading":
            self.stack.pop()
        self.dirty = True

        def go(videos):
            ids = [v["id"] for v in videos or []]
            here = ids.index(p["video"]["id"]) if p["video"]["id"] in ids else -1
            if here + 1 < len(ids):
                self.follow(here + 1, len(ids))
                self.play(videos[here + 1], 0, videos, p["hero"], p["auto"] + 1)
            else:
                self.blanking(True)
        if p["queue"]:
            return go(p["queue"])
        hero = next((h for h in self.cfg["heroes"] if h["name"] == p["hero"]), None)
        token = self.token
        if hero:  # продолжили с главного экрана: серии берём из списка этого мультика
            self.background(lambda: self.api.hero(hero), lambda v: go(v) if token == self.token else None, lambda: self.blanking(True))
        else:
            self.blanking(True)

    def follow(self, i, total):
        if self.top["kind"] == "grid" and len(self.top["videos"] or []) == total:
            self.top["page"] = i // PER_PAGE

    # --- рисование ---
    def draw(self):
        t = time.monotonic()
        self.buttons = []
        self.screen.fill(BG)
        getattr(self, "draw_" + self.top["kind"])()
        if time.monotonic() < self.volume_until:
            pygame.draw.rect(self.screen, INK, (340, 20, 600, 60), border_radius=30)
            pygame.draw.rect(self.screen, (110, 105, 140), (370, 40, 540, 20), border_radius=10)
            pygame.draw.rect(self.screen, ACCENT, (370, 40, 540 * self.volume // 100, 20), border_radius=10)
        pygame.display.flip()
        s = self.top
        log(f"draw {s['kind']} {1000 * (time.monotonic() - t):.0f}ms ready={s.get('videos', 0) is not None} waiting={len(self.thumbs.asked)}")

    def home_tiles(self):
        usb = [{"name": "Флешка", "cover": self.usb[0][1][0]["thumb"], "usb": True}] if self.usb else []
        return usb + self.cfg["heroes"]

    def draw_home(self):
        tiles = self.home_tiles()
        pages = -(-len(tiles) // PER_PAGE)
        self.home_page = min(self.home_page, pages - 1)
        r = next((r for r in self.recent if not r["video"]["id"].startswith("usb:") or self.usb), None)
        if r:
            v = r["video"]
            go = lambda: self.play(v, r["pos"], None, r.get("hero"))
            img = self.thumbs.get(v["thumb"], (462, 260))
            if img:
                self.screen.blit(img, (409, 20))
            self.button((409, 20, 462, 260), go)
            pygame.draw.rect(self.screen, ACCENT, (30, 702, 560, 86), border_radius=43)
            self.i_right(85, BAR_Y, 50)
            self.text(v["title"], 26, WHITE, left=(140, BAR_Y), width=420)
            self.button((30, 702, 560, 86), go)
        else:
            self.text("Что посмотрим?", 44, INK, center=(W // 2, 150))
        self.page_dots(self.home_page, pages, 745)
        first = self.home_page * PER_PAGE
        for i, h in enumerate(tiles[first:first + PER_PAGE]):
            self.card(*self.slot(i), h["cover"], h["name"], COLORS[(first + i) % 8], self.open_usb if h.get("usb") else lambda h=h: self.open_hero(h))
        if pages > 1:
            last = self.home_page == pages - 1
            self.round_button(945, BAR_Y, 46, ACCENT, self.i_left if last else self.i_right, lambda: self.turn(-self.home_page if last else 1))
        self.round_button(1070, BAR_Y, 46, COLORS[3], self.i_find, lambda: self.stack.append({"kind": "search"}))
        self.round_button(1195, BAR_Y, 40, (190, 180, 160), self.i_menu, self.open_parent)

    def bar(self):
        self.round_button(85, BAR_Y, 46, INK, self.i_left, self.back)
        self.round_button(205, BAR_Y, 46, INK, self.i_home, self.go_home)

    def arrows(self, page, pages):
        if page > 0:
            self.round_button(1065, BAR_Y, 46, ACCENT, self.i_left, lambda: self.turn(-1))
        if page < pages - 1:
            self.round_button(1190, BAR_Y, 46, ACCENT, self.i_right, lambda: self.turn(1))
        self.page_dots(page, pages)

    def draw_folders(self):
        s = self.top
        self.bar()
        self.text("Флешка", 44, INK, left=(40, 150))
        first = s["page"] * PER_PAGE
        for i, (name, videos) in enumerate(s["folders"][first:first + PER_PAGE]):
            self.card(*self.slot(i), videos[0]["thumb"], name, COLORS[(first + i) % 8],
                      lambda n=name, v=videos: self.open_list(n, lambda: v))
        self.arrows(s["page"], self.pages(s))

    def draw_grid(self):
        s = self.top
        self.bar()
        cover = s["cover"]
        img = cover and self.thumbs.get(cover, (272, 260))
        if img:
            self.screen.blit(img, (30, 20))
        self.text(s["title"], 44, INK, left=(340 if cover else 40, 150), width=900)
        if s["error"]:
            return self.trouble(s)
        if s["videos"] is None:
            return self.dots()
        if not s["videos"]:
            return self.text("Ничего не нашлось", 44, INK, center=(W // 2, H // 2))
        shown = {r["video"]["id"]: r for r in self.recent}
        first = s["page"] * PER_PAGE
        for v in s["videos"][first + PER_PAGE:first + 2 * PER_PAGE]:
            self.thumbs.get(v["thumb"], (278, 178))
        for i, v in enumerate(s["videos"][first:first + PER_PAGE]):
            r = shown.get(v["id"], {})
            pos, dur = r.get("pos", 0), r.get("duration") or v["duration"]
            self.card(*self.slot(i), v["thumb"], self.short(v["title"], s["title"]), COLORS[(first + i) % 8],
                      lambda v=v, p=pos: self.play(v, p, s["videos"], s["hero"]), pos / dur if dur else 0)
        self.arrows(s["page"], self.pages(s))

    @staticmethod
    def short(title, name):
        """«Маша и Медведь. Сезон 8. Серия 2» в списке «Маша и Медведь» - просто «Сезон 8. Серия 2»."""
        if title.lower().startswith(name.lower()):
            return title[len(name):].lstrip(" .,:|-–—!") or title
        return title

    @staticmethod
    def pages(s):
        return max(1, -(-len(s.get("videos") or s.get("folders") or []) // PER_PAGE))

    def turn(self, d):
        s = self.top
        if s["kind"] in ("grid", "folders") and 0 <= s["page"] + d < self.pages(s):
            s["page"] += d
        elif s["kind"] == "home":
            self.home_page = max(0, min(-(-len(self.home_tiles()) // PER_PAGE) - 1, self.home_page + d))

    def draw_loading(self):
        s = self.top
        self.bar()
        if s["error"]:
            self.text(s["video"]["title"], 34, INK, center=(W // 2, 150), width=1200)
            return self.trouble(s)
        img = self.thumbs.get(s["video"]["thumb"], (960, 540))
        if img:
            self.screen.blit(img, (160, 25))
        self.text(s["video"]["title"], 34, INK, center=(W // 2, 605), width=1200)
        self.dots(BAR_Y)

    def draw_search(self):
        self.bar()
        pygame.draw.rect(self.screen, CARD, (40, 100, 1200, 100), border_radius=24)
        pygame.draw.rect(self.screen, INK, (40, 100, 1200, 100), 5, border_radius=24)
        self.text(self.query or " ", 44, INK, left=(75, 150), width=1120)
        self.round_button(1190, BAR_Y, 46, COLORS[3], self.i_find, self.do_search)
        for r, row in enumerate(LETTERS):
            for c, ch in enumerate(row):
                self.key((36 + c * 110, TOUCH_TOP + r * 98, 100, 90), ch.upper(), COLORS[(c + r * 3) % 8], lambda ch=ch: self.type(ch))
        self.key((256, 594, 540, 86), " ", (190, 180, 160), lambda: self.type(" "))
        self.key((816, 594, 208, 86), " ", COLORS[4], lambda: setattr(self, "query", self.query[:-1]))
        self.i_left(920, 637, 60)

    def type(self, ch):
        if len(self.query) < 40:
            self.query += ch

    # --- цикл ---
    def blanking(self, on):
        """Экран гаснет сам только в меню, не во время мультика."""
        if os.environ.get("SDL_VIDEODRIVER") == "dummy":
            return
        self.last_touch = time.monotonic()
        args = ["dpms", "0", "0", str(IDLE_SCREEN_OFF), "dpms", "force", "on"] if on else ["-dpms"]
        self.background(lambda: subprocess.run(["xset", *args], timeout=5), lambda r: None)

    def tap(self, pos):
        log(f"tap {pos}")
        self.retries = 0
        for rect, fn in reversed(self.buttons):
            if rect.collidepoint(pos):
                fn()
                return

    def handle(self, e):
        was, self.dirty = self.dirty, True
        if e.type == pygame.QUIT:
            self.running = False
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
            now = time.monotonic()
            if now - self.last_down > 0.2:  # тачскрин может прислать касание дважды
                self.down = e.pos if now - self.last_touch < IDLE_SCREEN_OFF - 5 else None  # первое касание только будит экран
            self.last_down = self.last_touch = now
        elif e.type == pygame.MOUSEBUTTONUP and e.button == 1 and self.down:
            dx, dy = e.pos[0] - self.down[0], e.pos[1] - self.down[1]
            start, self.down = self.down, None
            if abs(dx) > 120 and abs(dx) > abs(dy):
                self.turn(-1 if dx > 0 else 1)
            elif abs(dx) < 60 and abs(dy) < 60:
                self.tap(start)
        elif e.type == pygame.KEYDOWN:
            self.last_touch = time.monotonic()
            if e.key == pygame.K_q and e.mod & pygame.KMOD_CTRL:
                self.running, self.exit_code = False, EXIT_TO_CONSOLE
            elif e.key == pygame.K_ESCAPE:
                self.back()
            elif self.top["kind"] == "search":
                if e.key == pygame.K_BACKSPACE:
                    self.query = self.query[:-1]
                elif e.key == pygame.K_RETURN:
                    self.do_search()
                elif e.unicode and e.unicode.isprintable():
                    self.type(e.unicode.lower())
        else:
            self.dirty = was or e.type in (pygame.WINDOWEXPOSED, pygame.WINDOWFOCUSGAINED)

    def check_playback(self, now):
        p = self.playing
        s = self.top
        if s.get("error") and now > self.retry_at and self.retries < RETRY_TIMES and not s.get("video", {}).get("id", "").startswith("usb:"):
            self.retries += 1
            self.retry_at = now + RETRY_EVERY
            self.dirty = True
            s["retry"]()
            return
        if p and p["started"] and p["opened"] and now > self.memory_at:
            self.memory_at = now + 60
            if self.player.memory() > PLAYER_LIMIT:
                self.renew_player()
                self.reopen()
                return
        if not p or not p["opened"]:
            return
        still = now - p["alive"]
        if p["paused"]:
            if still > PAUSE_LIMIT:
                self.player.stop()
                self.finish()
        elif still > STALL:
            print("связь зависла", p["video"]["id"], file=sys.stderr)
            if p["started"]:
                self.reopen()
            elif p["urls"]:
                self.load(p, p["urls"].pop(0))
            else:
                self.play_failed()

    def housekeeping(self):
        now = time.monotonic()
        self.check_playback(now)
        if now - self.started_at > FRESH_START and not self.playing and now - self.last_touch > 3600:
            self.running = False
        if not self.healthy and now - self.started_at > 45:
            self.healthy = True
            updater.mark_good()
        if self.volume_until and now > self.volume_until:
            self.volume_until = 0
            self.dirty = True
            self.save_state()
        if self.restart_at and now > self.restart_at or (self.update_ready and not self.playing and now - self.last_touch > 600):
            self.running = False  # session.sh поднимет новую версию

    def step(self, timeout=None):
        """Ждём на своей очереди: pygame.event.wait будит процессор тысячу раз в секунду."""
        if timeout is None:
            timeout = 200 if self.playing and self.playing["started"] else 25
        jobs = []
        try:
            jobs.append(self.jobs.get(timeout=timeout / 1000))
            while True:
                jobs.append(self.jobs.get_nowait())
        except queue.Empty:
            pass
        for fn, redraw in jobs:
            self.guard(fn)
            self.dirty |= redraw
        for e in pygame.event.get():
            self.guard(lambda: self.handle(e))
        self.guard(self.housekeeping)
        if self.dirty and self.running:
            self.dirty = False
            self.guard(self.draw)

    def guard(self, fn):
        """Ошибка на одном экране возвращает на главный, а не роняет всё; повторная подряд - чистый перезапуск."""
        try:
            fn()
        except Exception:
            traceback.print_exc()
            now = time.monotonic()
            self.troubles = [t for t in self.troubles if now - t < 20] + [now]
            if len(self.troubles) == 3:
                self.recent = []  # возможно, дело в сохранённом ролике
            if len(self.troubles) > 5:
                raise
            self.go_home()

    def run(self):
        try:
            while self.running:
                self.step()
        finally:
            self.running = False
            self.remember()
            self.player.close()
            pygame.quit()
        return self.exit_code


if __name__ == "__main__":
    sys.exit(App(windowed="--window" in sys.argv).run())
