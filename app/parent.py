"""Родительские экраны за PIN: Wi-Fi, предел громкости, обновление, выключение."""
import hashlib, os, secrets, subprocess, sys, time

import pygame

import updater, wifi
from ui import BAR_Y, CARD, COLORS, INK, ACCENT, TOUCH_TOP, W, WHITE

ROWS = {"abc": ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"],
        "ABC": ["1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"],
        "#+=": ["!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~№ "],
        "абв": ["йцукенгшщзхъ", "фывапролджэё", "ячсмитьбю"]}
LAYOUTS = list(ROWS)


def pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 50000).hex()


class ParentScreens:
    pin_fails, pin_wait = 0, 0

    # --- PIN ---
    def open_parent(self):
        if self.settings.get("pin"):
            self.stack.append({"kind": "pin", "mode": "enter", "typed": "", "note": "Введите PIN"})
        else:
            self.stack.append({"kind": "pin", "mode": "new", "typed": "", "note": "Придумайте PIN из 4 цифр"})

    def draw_pin(self):
        s = self.top
        self.bar()
        self.text("Для взрослых", 44, INK, center=(W // 2, 70))
        self.text(s["note"], 26, INK, center=(W // 2, 135))
        for i in range(4):
            pygame.draw.circle(self.screen, INK, (W // 2 - 105 + i * 70, 215), 20, 0 if i < len(s["typed"]) else 4)
        for i, ch in enumerate("1234567890"):
            self.key((90 + (i % 5) * 225, TOUCH_TOP + 10 + (i // 5) * 185, 200, 165), ch, COLORS[i % 8], lambda ch=ch: self.pin_digit(ch))

    def pin_digit(self, ch):
        s = self.top
        if s["kind"] != "pin" or time.monotonic() < self.pin_wait:
            return
        s["typed"] += ch
        if len(s["typed"]) < 4:
            return
        typed, s["typed"] = s["typed"], ""
        if s["mode"] == "new":
            s.update(mode="repeat", first=typed, note="Повторите PIN")
        elif s["mode"] == "repeat":
            if typed != s["first"]:
                s.update(mode="new", note="Не совпало. Придумайте PIN ещё раз")
                return
            salt = secrets.token_hex(16)
            self.settings["pin"] = {"salt": salt, "hash": pin_hash(typed, salt)}
            self.save_state()
            self.enter_parent()
        else:
            p = self.settings["pin"]
            if secrets.compare_digest(pin_hash(typed, p["salt"]), p["hash"]):
                ParentScreens.pin_fails = 0
                self.enter_parent()
                return
            ParentScreens.pin_fails += 1
            s["note"] = "Неверный PIN"
            if self.pin_fails % 5 == 0:
                ParentScreens.pin_wait = time.monotonic() + 60
                s["note"] = "Слишком много попыток, подождите минуту"

    def enter_parent(self):
        self.stack[-1] = {"kind": "parent", "wifi": "…", "note": ""}
        scr = self.top
        self.background(lambda: (wifi.current(), wifi.address()),
                        lambda r: scr.update(wifi=f"{r[0] or 'нет подключения'} · {r[1]}" if r[1] else r[0] or "нет подключения"))

    # --- меню ---
    def draw_parent(self):
        s = self.top
        self.bar()
        self.text("Для взрослых", 44, INK, left=(40, 55))
        self.text(f"Wi-Fi: {s['wifi']}", 26, INK, left=(40, 125), width=1180)
        self.text(f"Версия {updater.version()} · свободно {self.free_space()}", 26, INK, left=(40, 175), width=1180)
        self.text(s["note"], 26, COLORS[4], left=(40, 230), width=1180)
        items = [("Сеть Wi-Fi", self.open_wifi), ("Обновить", self.update_now), ("Сменить PIN", self.change_pin),
                 ("Выключить планшет", self.power_off)]
        for i, (name, fn) in enumerate(items):
            self.key((40 + (i % 2) * 610, TOUCH_TOP + (i // 2) * 125, 590, 110), name, COLORS[i], fn, 34)
        lim = self.settings["max_volume"]
        self.text(f"Предел громкости: {lim}%", 34, INK, left=(60, 610))
        self.key((700, 560, 270, 100), "−", INK, lambda: self.limit(-5))
        self.key((980, 560, 270, 100), "+", INK, lambda: self.limit(5))

    @staticmethod
    def free_space():
        try:
            st = os.statvfs(updater.DATA)
            return f"{st.f_bavail * st.f_frsize / 1e9:.1f} ГБ"
        except OSError:
            return "?"

    def limit(self, d):
        self.settings["max_volume"] = max(10, min(100, self.settings["max_volume"] + d))
        self.set_volume(self.volume)
        self.save_state()

    def change_pin(self):
        self.stack[-1] = {"kind": "pin", "mode": "new", "typed": "", "note": "Придумайте новый PIN из 4 цифр"}

    def power_off(self):
        self.top["note"] = "Выключаюсь…"
        self.save_state()
        self.background(lambda: subprocess.run(["systemctl", "poweroff"], timeout=20), lambda r: None)

    def update_now(self):
        s = self.top
        s["note"] = "Проверяю обновление…"

        def done(new):
            s["note"] = f"Версия {new} установлена, перезапускаюсь…" if new else "Установлена последняя версия"
            if new:
                self.restart_at = time.monotonic() + 2
        self.background(lambda: updater.check(self.cfg.get("update_url")), done,
                        lambda: s.update(note="Не получилось проверить обновление"))

    # --- Wi-Fi ---
    def open_wifi(self):
        scr = {"kind": "wifi", "nets": None, "page": 0, "note": ""}
        self.stack.append(scr)
        self.rescan(scr)

    def rescan(self, scr):
        scr["nets"] = None

        def failed():
            scr["nets"], scr["note"] = [], "Не удалось получить список сетей"
        self.background(wifi.scan, lambda nets: scr.update(nets=nets), failed)

    def draw_wifi(self):
        s = self.top
        self.bar()
        self.text("Сети Wi-Fi", 44, INK, left=(40, 70))
        self.text(s["note"] or "Планшет видит только сети 2,4 ГГц", 26, INK, left=(40, 150), width=1180)
        self.round_button(1065, BAR_Y, 46, COLORS[3], self.i_again, lambda: self.rescan(s))
        if s["nets"] is None:
            return self.dots()
        pages = max(1, -(-len(s["nets"]) // 6))
        if pages > 1:
            self.round_button(1190, BAR_Y, 46, ACCENT, self.i_right, lambda: s.update(page=(s["page"] + 1) % pages))
        for i, n in enumerate(s["nets"][s["page"] * 6:s["page"] * 6 + 6]):
            x, y = 40 + (i % 2) * 610, TOUCH_TOP + (i // 2) * 128
            pygame.draw.rect(self.screen, COLORS[3] if n["used"] else CARD, (x, y, 590, 116), border_radius=20)
            pygame.draw.rect(self.screen, INK, (x, y, 590, 116), 4, border_radius=20)
            ink = WHITE if n["used"] else INK
            self.text(n["ssid"], 34, ink, left=(x + 25, y + 42), width=540)
            state = "подключено" if n["used"] else "сохранена" if n["saved"] else "с паролем" if n["secure"] else "без пароля"
            self.text(f"{state} · сигнал {n['signal']}%", 20, ink, left=(x + 25, y + 88))
            self.button((x, y, 590, 116), lambda n=n: self.pick_net(n))

    def pick_net(self, n):
        s = self.top
        if n["enterprise"]:
            s["note"] = "Сети с логином и паролем не поддерживаются"
        elif n["secure"] and (not n["saved"] or n["used"]):
            self.stack.append({"kind": "password", "ssid": n["ssid"], "typed": "", "layout": 0, "note": "", "busy": False})
        else:
            self.join(s, n["ssid"], None)

    def join(self, scr, ssid, password):
        scr["busy"], scr["note"] = True, f"Подключаюсь к {ssid}…"

        def done(_):
            scr["busy"] = False
            if self.top is scr:
                while self.top["kind"] in ("password", "wifi"):
                    self.stack.pop()
                self.top.update(wifi=ssid, note="Wi-Fi подключён")

        def failed():
            scr["busy"], scr["note"] = False, "Не подключилось. Проверьте пароль и сигнал"
            if scr["kind"] == "wifi" and self.top is scr:  # сохранённый пароль мог устареть
                self.stack.append({"kind": "password", "ssid": ssid, "typed": "", "layout": 0, "note": scr["note"], "busy": False})
        self.background(lambda: wifi.connect(ssid, password), done, failed)

    def draw_password(self):
        s = self.top
        self.bar()
        self.text(s["ssid"], 34, INK, left=(40, 45), width=1180)
        pygame.draw.rect(self.screen, CARD, (40, 85, 1200, 90), border_radius=22)
        pygame.draw.rect(self.screen, INK, (40, 85, 1200, 90), 4, border_radius=22)
        self.text(s["typed"][-40:] or " ", 34, INK, left=(65, 130))
        self.text(s["note"], 26, COLORS[4], left=(40, 220), width=1180)
        if s["busy"]:
            return self.dots()
        for r, row in enumerate(ROWS[LAYOUTS[s["layout"]]]):
            w = 1200 // max(10, len(row))
            x0 = (W - w * len(row)) // 2
            for c, ch in enumerate(row):
                self.key((x0 + c * w, TOUCH_TOP + r * 97, w - 8, 90), "␣" if ch == " " else ch, COLORS[r], lambda ch=ch: self.pw_type(ch), 34)
        nxt = LAYOUTS[(s["layout"] + 1) % len(LAYOUTS)]
        self.key((290, 702, 190, 86), nxt, COLORS[6], lambda: s.update(layout=(s["layout"] + 1) % len(LAYOUTS)), 34)
        self.key((490, 702, 250, 86), "пробел", (150, 140, 120), lambda: self.pw_type(" "), 26)
        self.key((750, 702, 170, 86), "стереть", COLORS[4], lambda: s.update(typed=s["typed"][:-1]), 26)
        self.key((930, 702, 310, 86), "Подключить", COLORS[3], self.pw_done, 34)

    def pw_type(self, ch):
        if len(self.top["typed"]) < 63:
            self.top["typed"] += ch

    def pw_done(self):
        s = self.top
        if len(s["typed"]) < 8:
            s["note"] = "В пароле Wi-Fi не меньше 8 символов"
        elif not s["busy"]:
            self.join(s, s["ssid"], s["typed"])
