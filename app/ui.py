"""Рисование и кнопки. Всё нажимаемое - ниже TOUCH_TOP: верх тачскрина этого планшета почти не чувствует касаний."""
import queue, sys, threading

import pygame

import sources
from net import BASE, HERE

W, H = 1280, 800
TOUCH_TOP = 300
BAR_Y = 745
PER_PAGE = 8
MAX_PICTURES = 24 << 20  # байт в памяти: три-четыре страницы
BG, CARD, INK, ACCENT, WHITE = (255, 246, 224), (255, 255, 255), (52, 48, 84), (255, 140, 60), (255, 255, 255)
COLORS = [(74, 144, 226), (255, 140, 60), (155, 100, 210), (90, 180, 90), (236, 95, 120), (245, 165, 35), (60, 175, 185), (120, 120, 200)]


class Thumbs:
    """Картинки грузятся в фоне; последние запрошенные - первыми."""

    def __init__(self, notify):
        self.notify, self.q, self.ready, self.asked, self.failed = notify, queue.LifoQueue(), {}, set(), {}
        for _ in range(2):
            threading.Thread(target=self._work, daemon=True).start()

    def get(self, url, size):
        key = (url, size)
        if key in self.ready:
            self.ready[key] = surf = self.ready.pop(key)
            return surf
        if key not in self.asked and self.failed.get(key, 0) < 3:
            self.asked.add(key)
            self.q.put(key)
        return None

    def retry(self):
        self.failed.clear()

    @staticmethod
    def path(url):
        if url.startswith("covers/"):
            return HERE / url if (HERE / url).exists() else BASE / url
        return sources.thumb_file(url)

    def _work(self):
        while True:
            url, (w, h) = key = self.q.get()
            try:
                path = self.path(url)
                try:
                    img = pygame.image.load(str(path))
                except pygame.error:
                    if not url.startswith("covers/"):
                        path.unlink(missing_ok=True)
                    raise
                iw, ih = img.get_size()
                if url.startswith("http") and iw / ih < 1.5:  # VK дополняет картинку чёрными полосами до 4:3
                    nh = iw * 9 // 16
                    img = img.subsurface((0, (ih - nh) // 2, iw, nh))
                k = max(w / img.get_width(), h / img.get_height())
                img = pygame.transform.smoothscale(img, (max(w, round(img.get_width() * k)), max(h, round(img.get_height() * k))))
                cut = img.subsurface(((img.get_width() - w) // 2, (img.get_height() - h) // 2, w, h)).copy()
                # key и cut - через значения по умолчанию: цикл успевает подменить их до вызова
                self.notify(lambda key=key, cut=cut: self._store(key, cut))
            except Exception as e:
                print("картинка:", repr(e)[:200], file=sys.stderr)
                self.notify(lambda key=key: self._fail(key), redraw=False)

    def _store(self, key, img):
        self.asked.discard(key)
        self.failed.pop(key, None)
        self.ready[key] = img.convert()
        used = sum(s.get_width() * s.get_height() * s.get_bytesize() for s in self.ready.values())
        while used > MAX_PICTURES and len(self.ready) > 1:
            old = self.ready.pop(next(iter(self.ready)))
            used -= old.get_width() * old.get_height() * old.get_bytesize()

    def _fail(self, key):
        self.asked.discard(key)
        if len(self.failed) > 500:
            self.failed.clear()
        self.failed[key] = self.failed.get(key, 0) + 1


class Canvas:
    def text(self, s, size, color, center=None, left=None, width=None):
        f = self.fonts[size]
        s = "".join(c for c in s if 32 <= ord(c) < 0x2600)  # эмодзи шрифт не рисует
        if width and f.size(s)[0] > width:
            while s and f.size(s + "…")[0] > width:
                s = s[:-1]
            s = s.rstrip() + "…"
        img = f.render(s, True, color)
        r = img.get_rect()
        if center:
            r.center = center
        else:
            r.midleft = left
        self.screen.blit(img, r)

    def button(self, rect, fn):
        self.buttons.append((pygame.Rect(rect), fn))

    def key(self, rect, label, color, fn, size=44):
        pygame.draw.rect(self.screen, color, rect, border_radius=20)
        self.text(label, size, WHITE, center=(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2), width=rect[2] - 10)
        self.button(rect, fn)

    def round_button(self, x, y, r, color, icon, fn):
        pygame.draw.circle(self.screen, color, (x, y), r)
        icon(x, y, r)
        self.button((x - r - 8, y - r - 8, 2 * r + 16, 2 * r + 16), fn)

    def poly(self, pts, color=WHITE):
        pygame.draw.polygon(self.screen, color, pts)

    def i_left(self, x, y, r):
        self.poly([(x - .5 * r, y), (x + .25 * r, y - .5 * r), (x + .25 * r, y + .5 * r)])

    def i_right(self, x, y, r):
        self.poly([(x + .5 * r, y), (x - .25 * r, y - .5 * r), (x - .25 * r, y + .5 * r)])

    def i_home(self, x, y, r):
        self.poly([(x - .6 * r, y), (x, y - .6 * r), (x + .6 * r, y)])
        pygame.draw.rect(self.screen, WHITE, (x - .4 * r, y - 2, .8 * r, .5 * r))

    def i_find(self, x, y, r):
        pygame.draw.circle(self.screen, WHITE, (x - .12 * r, y - .12 * r), .4 * r, 7)
        pygame.draw.line(self.screen, WHITE, (x + .18 * r, y + .18 * r), (x + .52 * r, y + .52 * r), 10)

    def i_again(self, x, y, r):
        pygame.draw.arc(self.screen, WHITE, (x - .5 * r, y - .5 * r, r, r), 0.6, 5.6, 9)
        self.poly([(x + .2 * r, y - .3 * r), (x + .65 * r, y - .3 * r), (x + .5 * r, y + .1 * r)])

    def i_menu(self, x, y, r):
        for d in (-.3, 0, .3):
            pygame.draw.rect(self.screen, WHITE, (x - .4 * r, y + d * r - 3, .8 * r, 6))

    def card(self, x, y, thumb, title, color, fn, progress=0):
        w, h = 290, 190
        img = self.thumbs.get(thumb, (w - 12, h - 12))
        pygame.draw.rect(self.screen, color, (x, y, w, h), border_radius=18)
        if img:
            self.screen.blit(img, (x + 6, y + 6))
        pygame.draw.rect(self.screen, CARD, (x + 6, y + h - 42, w - 12, 36))
        self.text(title, 20, INK, center=(x + w // 2, y + h - 24), width=w - 24)
        if progress:
            pygame.draw.rect(self.screen, ACCENT, (x + 6, y + h - 50, (w - 12) * min(1, progress), 8))
        self.button((x, y, w, h), fn)

    @staticmethod
    def slot(i):
        return 30 + (i % 4) * 310, TOUCH_TOP + (i // 4) * 200

    def dots(self, y=H // 2):
        for i in range(3):
            pygame.draw.circle(self.screen, COLORS[i], (W // 2 + (i - 1) * 70, y), 24)

    def page_dots(self, page, pages, x=640):
        if pages > 1:
            step = min(26, 340 // pages)
            for i in range(pages):
                pygame.draw.circle(self.screen, ACCENT if i == page else (220, 205, 175), (x + (i * 2 - pages + 1) * step // 2, BAR_Y), min(8, step // 2 - 1))

    def trouble(self, s):
        """Понятно без чтения: красный крест и большая кнопка «ещё раз»."""
        c = (W // 2, 360)
        pygame.draw.circle(self.screen, COLORS[4], c, 80)
        for a, b in (((-35, -35), (35, 35)), ((-35, 35), (35, -35))):
            pygame.draw.line(self.screen, WHITE, (c[0] + a[0], c[1] + a[1]), (c[0] + b[0], c[1] + b[1]), 18)
        self.text("Не получилось открыть. Проверьте интернет", 34, INK, center=(W // 2, 480))
        self.round_button(W // 2, 610, 80, COLORS[3], self.i_again, s["retry"])
