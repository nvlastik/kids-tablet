import hashlib, io, json, os, struct, subprocess, sys, tarfile, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
os.environ.update(SDL_VIDEODRIVER="dummy", KIDS_DATA=str(TMP / "data"), KIDS_USB=str(TMP / "usb"))
sys.path.insert(0, str(ROOT / "app"))
import keys, kids, net, parent, sources, ui, updater, wifi

RT = json.loads((ROOT / "research/search.json").read_text("utf-8"))
VK = json.loads((ROOT / "research/vk_search.json").read_text("utf-8"))
CFG = json.loads((ROOT / "app/config.json").read_text("utf-8"))
pg = kids.pygame


class FakePlayer:
    def __init__(self, on_event, device=None): self.calls, self.n = [], 0
    def start(self): self.calls.append("start")
    def alive(self): return False
    def play(self, url, start=0):
        self.calls.append((url, start)); self.n += 1
        return self.n
    def set_volume(self, v): self.vol = v
    mem = 100
    def memory(self): return self.mem
    def restart(self): self.calls.append("restart"); self.mem = 100
    def stop(self): self.calls.append("stop")
    def close(self): pass


def fake_fetch(url, timeout=0, data=None, **kw):
    from urllib.parse import parse_qs
    if data:
        q = parse_qs(data.decode()).get("q", [""])[0]
        if q in VK:
            return json.dumps({"payload": [0, [40, "x", {"list": VK[q]}]]}).encode()
    q = parse_qs(url.split("?")[-1]).get("query", [""])[0]
    if q in RT:
        return json.dumps({"results": RT[q]}).encode()
    raise OSError("нет сети")


class Base(unittest.TestCase):
    def setUp(self):
        subprocess.run(["rm", "-rf", str(TMP / "data"), str(TMP / "usb")])
        (TMP / "usb").mkdir(exist_ok=True); (TMP / "data").mkdir(exist_ok=True)
        p = mock.patch.object(net, "fetch", fake_fetch); p.start(); self.addCleanup(p.stop)


class Sources(Base):
    base = {"author": {"id": 1}, "category": {"id": 7}, "pg_rating": {"age": 0}, "duration": 300, "title": "т", "thumbnail_url": "u"}

    def ok(self, **kw):
        return sources.rt_safe({**self.base, **kw}, 6, trusted={5}, blocked={9})

    def test_rules(self):
        self.assertTrue(self.ok())
        self.assertTrue(self.ok(category={"id": 5}, author={"id": 5}))
        for bad in ({"pg_rating": {"age": 12}}, {"pg_rating": None}, {"is_adult": True}, {"is_paid": True}, {"title": None},
                    {"category": {"id": 5}}, {"author": {"id": 9}}, {"duration": 20}, {"is_livestream": True}):
            self.assertFalse(self.ok(**bad), bad)

    def test_every_hero_with_saved_data_has_videos(self):
        lib = sources.Library(CFG)
        for h in CFG["heroes"]:
            if h["query"] in RT or h["query"] in VK:
                self.assertGreater(len(lib.hero(h)), 8, h["name"])

    def test_vk_replaces_broken_rutube(self):
        h = next(h for h in CFG["heroes"] if h["name"] == "Фиксики")
        self.assertTrue(sources.Library(CFG).hero(h)[0]["id"].startswith("rt:"))
        subprocess.run(["rm", "-rf", str(TMP / "data/cache")])
        with mock.patch.object(sources, "rt_query", side_effect=KeyError("API поменялся")):
            self.assertTrue(sources.Library(CFG).hero(h)[0]["id"].startswith("vk:"))

    def test_search_vk_only_trusted_and_no_duplicates(self):
        rows = [dict(owner=-1, id="-1_1", thumb="t", title="Чужое", duration=100), dict(owner=-22277933, id="-22277933_1", thumb="t", title="Маша", duration=100)]
        with mock.patch.object(sources, "vk_query", return_value=rows + rows), mock.patch.object(sources, "rt_query", side_effect=OSError):
            self.assertEqual([v["title"] for v in sources.Library(CFG).search("маша")], ["Маша"])
        with mock.patch.object(sources, "vk_query", side_effect=OSError), mock.patch.object(sources, "rt_query", side_effect=OSError):
            self.assertRaises(OSError, sources.Library(CFG).search, "другое")

    def test_stale_list_survives_no_network(self):
        lib, h = sources.Library(CFG), CFG["heroes"][0]
        n = len(lib.hero(h))
        for p in (TMP / "data/cache/search").iterdir(): os.utime(p, (1, 1))
        with mock.patch.object(net, "fetch", side_effect=OSError):
            self.assertEqual(len(lib.hero(h)), n); time.sleep(.1)
            self.assertEqual(len(lib.hero(h)), n)

    def test_vk_streams(self):
        params = {"url1080": "u1080", "url480": "u480", "url720": "u720", "hls": "h", "duration": 5}
        with mock.patch.object(sources, "vk_call", return_value=[0, {"player": {"params": [params]}}]):
            self.assertEqual(sources.vk_streams("1_2", 720), ["u720", "u480", "h"])
        self.assertEqual([sources.seconds(x) for x in ("5:19", "1:13:47", "", None)], [319, 4427, 0, 0])

    def test_thumb_keys_differ_for_every_vk_video(self):
        for rows in VK.values():
            self.assertGreater(len({sources.thumb_key(r[2]) for r in rows}), len(rows) * 0.9)
        self.assertEqual(sources.thumb_key("https://a/x.jpg?sign=1&size=2"), sources.thumb_key("https://b/x.jpg?sign=9&size=2"))

    def test_variants(self):
        m = "".join(f"#EXT-X-STREAM-INF:BANDWIDTH=1,RESOLUTION={w}x{h}\nhttps://{s}/{h}\n"
                    for h, w in ((240, 426), (720, 1280), (1080, 1920)) for s in "ab")
        self.assertEqual(sources.pick_variants(m, "http://x/", 720)[:3], ["https://a/720", "https://b/720", "https://a/240"])

    def test_usb(self):
        d = TMP / "usb/sdc1"; (d / "Сказки").mkdir(parents=True); (d / ".Trash").mkdir()
        for f in ("серия 10.mp4", "серия 2.MKV", "2 кот.mp4", "a.txt", "._x.mp4", "Сказки/б.avi", ".Trash/z.mp4"): (d / f).write_bytes(b"x")
        self.assertEqual([(n, [v["title"] for v in vs]) for n, vs in sources.usb_scan()],
                         [("Флешка", ["2 кот", "серия 2", "серия 10"]), ("Сказки", ["б"])])
        self.assertEqual(sources.Library(CFG).streams(f"usb:{d}/серия 2.MKV"), [f"{d}/серия 2.MKV"])
        self.assertRaises(OSError, sources.Library(CFG).streams, f"usb:{d}/нет.mp4")


class Wifi(unittest.TestCase):
    def test_parse(self):
        got = wifi.parse_scan("*:Дом:70:WPA2\n:Дом:90:WPA2\n:Кафе\\: Уют\\\\:55:\n::40:WPA2\n:Офис:30:WPA2 802.1X\n")
        self.assertEqual([(n["ssid"], n["signal"], n["secure"], n["used"], n["enterprise"]) for n in got],
                         [("Дом", 70, True, True, False), ("Кафе: Уют\\", 55, False, False, False), ("Офис", 30, True, False, True)])

    def test_wrong_password_keeps_old_profile(self):
        names = {"Дом"}
        def nm(*a, timeout=0):
            if a[:2] == ("-t", "-f"): return "".join(f"{n}:802-11-wireless\n" for n in names)
            if a[:2] == ("con", "modify") and "connection.id" in a: names.discard(a[3]); names.add(a[5])
            if a[:2] == ("con", "delete"): names.discard(a[3])
            if "connect" in a:
                names.add("Дом")
                if "bad" in " ".join(a): raise OSError("secrets")
            return ""
        with mock.patch.object(wifi, "nmcli", nm):
            self.assertRaises(OSError, wifi.connect, "Дом", "badbadbad"); self.assertEqual(names, {"Дом"})
            wifi.connect("Дом", "goodgood"); self.assertEqual(names, {"Дом"})


class Update(Base):
    def setUp(self):
        super().setUp()
        k = TMP / "key"
        if not k.exists():
            for f in ("key", "evil"): subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(TMP / f)], check=True)
            (TMP / "signers").write_text("owner " + (TMP / "key.pub").read_text())

    def release(self, ver, key="key", spoil=False, inside=None):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for n, c in (("VERSION", str(inside or ver)), ("kids.py", "x = 1\n")):
                i = tarfile.TarInfo(n); i.size = len(c); t.addfile(i, io.BytesIO(c.encode()))
        m = json.dumps({"version": ver, "sha256": hashlib.sha256(b.getvalue()).hexdigest()}).encode()
        sig = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(TMP / key), "-n", "kids-update"], input=m, capture_output=True, check=True).stdout
        files = {"manifest.json": m, "manifest.json.sig": sig, f"kids-{ver}.tar.gz": b.getvalue() + (b"!" if spoil else b"")}
        return mock.patch.object(net, "fetch", lambda u, **k: files[u.split("/")[-1]])

    def run_check(self, *a, **k):
        real = updater.verify
        with self.release(*a, **k), mock.patch.object(updater, "verify", lambda m, s: real(m, s, TMP / "signers")):
            return updater.check("https://x")

    def test_good_and_bad(self):
        cur = lambda: (updater.APPS / "current").read_text() if (updater.APPS / "current").exists() else None
        for kw in ({"key": "evil"}, {"spoil": True}, {"inside": 98}):
            self.assertRaises(ValueError, self.run_check, 99, **kw); self.assertIsNone(cur()); self.assertFalse((updater.APPS / "99").exists())
        self.assertEqual(self.run_check(99), 99); self.assertEqual(cur(), "99")
        self.assertIsNone(self.run_check(99))
        self.assertIsNone(self.run_check(updater.version()))
        self.assertIsNone(updater.check(""))

    def test_session_rolls_back_broken_version(self):
        sh = (ROOT / "app/session.sh").read_text()
        funcs = sh[sh.index("number()"):sh.index("while :;")]
        apps = updater.APPS
        for v in ("7", "8"):
            (apps / v).mkdir(parents=True); (apps / v / "kids.py").write_text("")
        (apps / "current").write_text("8")
        def pick():
            r = subprocess.run(["sh", "-c", f'BASE="{ROOT}/app"; APPS="{apps}"\n{funcs}\npick; echo $VER $DIR'], capture_output=True, text=True)
            self.assertEqual(r.stderr, ""); return r.stdout.split()[0]
        self.assertEqual([pick() for _ in range(4)], ["8", "8", "8", "7"])
        (apps / "7.tries").unlink(); self.assertEqual(pick(), "7")
        (apps / "current").write_text("мусор"); self.assertEqual(pick(), "0")


class Flow(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(sources.Library, "streams", lambda s, i: [f"{i}-1", f"{i}-2"]); p.start(); self.addCleanup(p.stop)
        parent.ParentScreens.pin_fails = parent.ParentScreens.pin_wait = 0
        self.app = kids.App(FakePlayer, windowed=True)
        self.vs = [{"id": f"rt:{c}", "title": c, "duration": 300, "thumb": "covers/fiksiki.jpg"} for c in "abcdef"]
        self.addCleanup(lambda: setattr(self.app, "running", False))

    def until(self, cond):
        end = time.time() + 5
        while not cond():
            self.assertLess(time.time(), end, "не дождались")
            self.app.step(10)

    def ev(self, event, **m): self.app.on_player({"event": event, **m})

    def loaded(self):
        """mpv принял файл: ответ на loadfile и start-file."""
        self.until(lambda: self.app.playing and self.app.playing["opened"])
        n = self.app.player.n
        self.ev("loaded", load=n, ok=True, entry=n); self.ev("start-file", playlist_entry_id=n)
        return n

    def started(self, pos=50):
        n = self.loaded()
        self.ev("playback-restart"); self.ev("property-change", name="time-pos", data=pos)
        return n

    def end(self, reason, n=None): self.ev("end-file", reason=reason, playlist_entry_id=n or self.app.player.n)

    def test_fallback_server_resume_and_finish(self):
        a = self.app
        a.play(self.vs[0], 40); self.loaded()
        self.assertEqual(a.player.calls[-1], ("rt:a-1", 40))
        self.end("error"); self.assertEqual(a.player.calls[-1], ("rt:a-2", 40))
        self.started(90.5); self.end("stop")
        self.assertEqual((a.top["kind"], a.recent[0]["pos"]), ("home", 90))
        a.load_state(); self.assertEqual(a.recent[0]["pos"], 90)
        a.play(self.vs[0], 90); self.started(299); self.end("eof")
        self.assertEqual(a.recent, [])

    def test_late_event_of_previous_video_is_ignored(self):
        a = self.app
        a.play(self.vs[0]); old = self.started()
        a.go_home(); a.play(self.vs[1]); self.until(lambda: a.playing["opened"])
        self.end("stop", old); self.assertIsNotNone(a.playing)
        self.started(); self.end("eof", old); self.assertEqual(a.playing["video"]["id"], "rt:b")

    def test_all_servers_fail_and_retry(self):
        a = self.app
        a.play(self.vs[0]); self.loaded(); self.end("error"); self.loaded(); self.end("error")
        self.assertTrue(a.top["error"]); a.draw()
        a.top["retry"](); self.started(); self.assertEqual(len(a.stack), 2)

    def test_network_drop_reopens_at_same_place(self):
        a = self.app
        a.play(self.vs[0]); self.started(120)
        with mock.patch.object(kids.threading, "Timer", lambda t, f: mock.Mock(start=f)):
            self.end("eof"); self.started(130)
            self.assertEqual(a.player.calls[-1], ("rt:a-1", 120))
            a.playing["urls"] = []
            for _ in range(2): self.end("error"); self.loaded(); a.playing["urls"] = []
            self.end("error")
        self.assertIsNone(a.playing); self.assertTrue(a.top["error"])

    def test_back_during_reconnect_cancels(self):
        a = self.app
        a.play(self.vs[0]); self.started(120); a.playing["urls"] = []; self.end("error")
        a.back(); self.assertIsNone(a.playing); self.assertEqual(a.top["kind"], "home")
        n = a.player.n
        for _ in range(5): a.step(10)
        self.assertEqual(a.player.n, n)

    def test_autoplay_whole_list_without_limit(self):
        a = self.app
        a.open_list("М", lambda: self.vs); self.until(lambda: a.top["videos"])
        a.play(self.vs[0], 0, self.vs)
        for v in self.vs:
            self.started(299); self.assertEqual(a.playing["video"]["id"], v["id"]); self.assertEqual(len(a.stack), 3); self.end("eof")
        self.assertIsNone(a.playing); self.assertEqual(a.top["kind"], "grid")

    def test_autoplay_skips_broken_but_not_forever(self):
        a = self.app
        a.play(self.vs[0], 0, self.vs); self.started(299)
        with mock.patch.object(sources.Library, "streams", side_effect=OSError):
            self.end("eof"); self.until(lambda: a.playing is None)
        self.assertTrue(a.top["error"]); self.assertEqual(a.top["video"]["id"], "rt:e")

    def test_continue_from_home_goes_on_with_hero(self):
        a, h = self.app, CFG["heroes"][1]
        vids = a.api.hero(h)
        a.recent = [{"video": vids[2], "pos": 10, "duration": 300, "hero": h["name"]}]
        a.draw(); a.tap((100, 745)); self.started(vids[2]["duration"] - 1); self.end("eof")
        self.until(lambda: a.playing); self.assertEqual(a.playing["video"]["id"], vids[3]["id"])

    def test_stalled_network_without_error(self):
        a, far = self.app, time.monotonic() + kids.STALL + 1
        a.play(self.vs[0], 30); self.loaded()
        a.check_playback(time.monotonic()); self.assertEqual(a.player.n, 1)
        a.check_playback(far); self.assertEqual(a.player.calls[-1], ("rt:a-2", 30))
        a.playing["urls"] = []; self.started(100)
        with mock.patch.object(kids.threading, "Timer", lambda t, f: mock.Mock(start=f)):
            a.check_playback(far); self.loaded()
        self.assertEqual(a.player.calls[-1], ("rt:a-1", 100))

    def test_forgotten_pause_returns_to_menu_and_keeps_place(self):
        a = self.app
        a.play(self.vs[0]); self.started(80); self.ev("property-change", name="pause", data=True)
        a.check_playback(time.monotonic() + kids.STALL + 5); self.assertIsNotNone(a.playing)
        a.check_playback(time.monotonic() + kids.PAUSE_LIMIT + 5)
        self.assertIsNone(a.playing); self.assertEqual((a.top["kind"], a.recent[0]["pos"]), ("home", 80))

    def test_retry_continues_from_last_place(self):
        a = self.app
        a.play(self.vs[0], 0); self.started(140); a.playing.update(urls=[], reopened=3); self.end("error")
        a.top["retry"](); self.loaded(); self.assertEqual(a.player.calls[-1], ("rt:a-1", 140))

    def test_dead_disk_keeps_lists_and_pictures(self):
        real, lib = net.write_atomic, sources.Library(CFG)
        def ro(path, data):
            if str(path).startswith(str(TMP)): raise OSError(30, "только чтение")
            real(path, data)
        with mock.patch.object(net, "write_atomic", ro), mock.patch.object(net, "SPARE", Path(tempfile.mkdtemp())):
            self.assertGreater(len(lib.hero(CFG["heroes"][0])), 8)
            with mock.patch.object(net, "fetch", return_value=b"jpg") as f:
                self.assertEqual(sources.thumb_file("https://x/a.jpg").read_bytes(), b"jpg")
                sources.thumb_file("https://x/a.jpg"); self.assertEqual(f.call_count, 1)
            self.app.save_state()

    def test_one_broken_screen_does_not_kill_app(self):
        a = self.app
        a.stack.append({"kind": "нет такого"}); a.dirty = True; a.step(1); a.step(1)
        self.assertEqual(a.top["kind"], "home")
        a.recent = [{"video": {"id": "rt:x"}, "pos": 1}]
        for _ in range(8): a.dirty = True; a.step(1)
        self.assertEqual(a.recent, []); self.assertTrue(a.running)

    def test_strange_usb_names(self):
        a, v = self.app, {"id": "usb:/x/\udcff\u200b🎄.mp4", "title": "\udcff🎄\x00", "duration": 0, "thumb": "covers/kote.jpg"}
        a.open_list("\udcff", lambda: [v]); self.until(lambda: a.top["videos"]); a.draw()
        a.play(v, 0, [v]); self.started(9); a.go_home(); a.load_state(); self.assertEqual(a.recent[0]["video"]["id"], v["id"]); a.draw()

    def test_long_use_stays_small(self):
        """Тысячи страниц и сотни серий: память картинок, очередь и экраны не растут."""
        a, big = self.app, [{"id": f"rt:{i}", "title": str(i), "duration": 300, "thumb": f"http://t/{i}"} for i in range(400)]
        pic = TMP / "pic.png"; pg.image.save(pg.Surface((400, 225)), str(pic))
        with mock.patch.object(sources, "thumb_file", lambda u: pic):
            for _ in range(3):
                a.open_list("М", lambda: big); self.until(lambda: a.top["videos"])
                for i in range(49): a.turn(1); a.draw(); a.step(1)
                a.go_home()
            a.play(big[0], 0, big)
            for _ in range(150): self.started(299); a.draw(); self.end("eof")
            self.until(lambda: not a.thumbs.asked)
        used = sum(s.get_width() * s.get_height() * s.get_bytesize() for s in a.thumbs.ready.values())
        self.assertLessEqual(used, ui.MAX_PICTURES); self.assertEqual(len(a.stack), 2); self.assertLessEqual(len(a.recent), 30)

    def test_repeated_video_does_not_loop(self):
        v = self.vs; self.assertEqual([x["id"] for x in sources.unique([v[0], v[1], v[0], v[2]])], ["rt:a", "rt:b", "rt:c"])

    def test_swollen_player_is_renewed(self):
        a = self.app
        a.play(self.vs[0], 0, self.vs); self.started(299); a.player.mem = 400
        a.check_playback(time.monotonic()); self.assertNotIn("restart", a.player.calls)  # посреди серии не мешаем
        self.end("eof"); self.loaded(); self.assertEqual(a.player.calls[-2:], ["restart", ("rt:b-1", 0)])
        self.started(150); a.player.mem = 700
        with mock.patch.object(kids.threading, "Timer", lambda t, f: mock.Mock(start=f)):
            a.check_playback(time.monotonic() + 61); self.loaded()
        self.assertEqual(a.player.calls[-2:], ["restart", ("rt:b-1", 150)])

    def test_resumes_itself_when_network_returns(self):
        a, t = self.app, time.monotonic()
        a.play(self.vs[0]); self.started(140); a.playing.update(urls=[], reopened=3); self.end("error")
        a.check_playback(t + 5); self.assertIsNone(a.playing)
        with mock.patch.object(sources.Library, "streams", side_effect=OSError):
            for i in range(1, 60): a.check_playback(t + 25 * i + 1e4 * i); self.until(lambda: a.playing is None)
        self.assertEqual(a.retries, kids.RETRY_TIMES); self.assertEqual(len(a.stack), 2)
        a.retries = 0; a.check_playback(t + 1e7); self.loaded(); self.assertEqual(a.player.calls[-1], ("rt:a-1", 140))

    def test_mpv_crash_recovers(self):
        a = self.app
        a.play(self.vs[0]); self.started(77)
        with mock.patch.object(kids.threading, "Timer", lambda t, f: mock.Mock(start=f)):
            self.ev("player-gone"); self.loaded()
        self.assertEqual(a.player.calls[-1], ("rt:a-1", 77))

    def test_win_volume_and_limit(self):
        a = self.app
        a.play(self.vs[0]); self.started(50); a.on_key("home")
        self.assertEqual((a.top["kind"], a.player.calls[-1], a.recent[0]["pos"]), ("home", "stop", 50))
        a.settings["max_volume"] = 60
        for _ in range(30): a.on_player({"event": "client-message", "args": ["kids", "louder"]})
        self.assertEqual(a.player.vol, 60)
        for _ in range(30): a.on_key("quieter")
        self.assertEqual(a.player.vol, 0); a.draw(); a.save_state()
        a.settings["max_volume"] = 100; a.load_state(); self.assertEqual(a.settings["max_volume"], 60)
        ev = lambda c, v: struct.pack(keys.FMT, 0, 0, 1, c, v)
        self.assertEqual(list(keys.decode(ev(125, 1) + ev(125, 0) + ev(115, 2))), [(125, False), (115, True)])

    def pin(self, code):
        for ch in code: self.app.pin_digit(ch)

    def test_pin(self):
        a = self.app
        with mock.patch.object(wifi, "current", return_value="Дом"):
            a.open_parent(); self.pin("1234"); self.pin("1111"); self.assertEqual(a.top["mode"], "new")
            self.pin("1234"); self.pin("1234"); self.assertEqual(a.top["kind"], "parent")
            self.assertNotIn("1234", (TMP / "data/state.json").read_text().split('"pin"')[1].split('"hash"')[0])
            self.until(lambda: a.top["wifi"].startswith("Дом")); a.draw()
            a.go_home(); a.open_parent()
            for _ in range(5): self.pin("0000")
            self.pin("1234"); self.assertEqual(a.top["kind"], "pin")
            parent.ParentScreens.pin_wait = 0; self.pin("1234"); self.assertEqual(a.top["kind"], "parent")

    def test_wifi_screens(self):
        a = self.app
        nets = [{"ssid": "Дом", "signal": 80, "secure": True, "used": False, "enterprise": False, "saved": False}]
        a.stack.append({"kind": "parent", "wifi": "", "note": ""})
        with mock.patch.object(wifi, "scan", return_value=nets), mock.patch.object(wifi, "connect") as c:
            a.open_wifi(); self.until(lambda: a.top["nets"]); a.draw(); a.tap((100, 350))
            self.assertEqual(a.top["kind"], "password")
            for i in range(4): a.top["layout"] = i; a.draw(); self.assertTrue(all(r.right <= 1280 and r.bottom <= 800 for r, _ in a.buttons))
            for ch in "пароль": a.pw_type(ch)
            a.pw_done(); c.assert_not_called(); a.top["typed"] = "secret123"
            c.side_effect = OSError; a.pw_done(); self.until(lambda: not a.top["busy"]); self.assertIn("Не подключилось", a.top["note"])
            c.side_effect = None; a.pw_done(); self.until(lambda: a.top["kind"] == "parent"); self.assertEqual(a.top["wifi"], "Дом")

    def test_everything_is_in_working_touch_area(self):
        a = self.app
        zones = lambda: (a.draw(), [r for r, _ in a.buttons if r.centery < ui.TOUCH_TOP])[1]
        a.recent = [{"video": self.vs[0], "pos": 10, "duration": 300, "hero": None}]
        self.assertEqual(len(zones()), 1)  # большая картинка дублирует кнопку внизу
        a.stack.append({"kind": "search"}); self.assertEqual(zones(), [])
        a.open_list("М", lambda: self.vs); self.until(lambda: a.top["videos"]); self.assertEqual(zones(), [])
        a.play(self.vs[0]); a.top["error"] = True; self.assertEqual(zones(), [])
        a.stack.append({"kind": "pin", "typed": "1", "note": ""}); self.assertEqual(zones(), [])
        a.stack.append({"kind": "parent", "wifi": "", "note": ""}); self.assertEqual(zones(), [])

    def test_home_pages_swipe_and_usb_tile(self):
        a = self.app
        a.draw(); a.last_down = 0
        E = pg.event.Event
        a.handle(E(pg.MOUSEBUTTONDOWN, button=1, pos=(900, 400))); a.handle(E(pg.MOUSEBUTTONUP, button=1, pos=(500, 410)))
        self.assertEqual(a.home_page, 1); a.draw(); a.turn(5); self.assertEqual(a.home_page, 1); a.turn(-1)
        a.usb = [("Флешка", self.vs)]; a.draw(); a.tap((100, 400)); self.until(lambda: a.top.get("videos"))
        self.assertEqual(a.top["title"], "Флешка")
        a.go_home(); a.usb = [("А", self.vs), ("Б", self.vs)]; a.open_usb(); a.draw(); a.tap((400, 400))
        self.until(lambda: a.top.get("videos")); self.assertEqual(a.top["title"], "Б")

    def test_only_ctrl_q_leaves_the_session(self):
        self.app.handle(pg.event.Event(pg.QUIT)); self.assertEqual((self.app.running, self.app.exit_code), (False, 0))
        self.app.handle(pg.event.Event(pg.KEYDOWN, key=pg.K_q, mod=pg.KMOD_LCTRL, unicode="q"))
        self.assertEqual(self.app.exit_code, kids.EXIT_TO_CONSOLE)
        self.assertIn(f"-eq {kids.EXIT_TO_CONSOLE} ", (ROOT / "app/session.sh").read_text())

    def test_broken_state_and_full_disk(self):
        for bad in ("", "{", "[]", '{"recent": 5}', '{"volume": "x"}', '{"recent":[{"video":{"id":"rt:1"}}]}'):
            (TMP / "data/state.json").write_text(bad); self.app.load_state(); self.app.draw()
        with mock.patch.object(net, "write_atomic", side_effect=OSError(28, "нет места")): self.app.save_state()

    def test_thumbs_are_not_mixed_up(self):
        """Регрессия: картинки уезжали на чужие карточки, если главный поток не успевал."""
        got, files = [], {}
        for i in range(12):
            img = pg.Surface((40, 40)); img.fill((i * 20, 0, 0))
            files[f"http://{i}"] = TMP / f"{i}.png"; pg.image.save(img, str(files[f"http://{i}"]))
        with mock.patch.object(sources, "thumb_file", files.__getitem__):
            t = ui.Thumbs(lambda fn, redraw=True: got.append(fn))
            for u in files: t.get(u, (20, 20))
            end = time.time() + 5
            while len(got) < 12 and time.time() < end: time.sleep(.01)
            for fn in got: fn()
        for i in range(12): self.assertAlmostEqual(t.ready[(f"http://{i}", (20, 20))].get_at((10, 10))[0], i * 20, delta=5)


if __name__ == "__main__":
    unittest.main()
