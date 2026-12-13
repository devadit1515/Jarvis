from PIL import Image

from jarvis.geometry import Monitor, Rect
from jarvis.platform.base import InputDriver, MouseButton, ScreenSource, WindowInfo


class FakeDriver(InputDriver):
    def __init__(self):
        self.pos = (100, 100)
        self.log = []

    def cursor_position(self):
        return self.pos

    def move_to(self, x, y):
        self.pos = (x, y)
        self.log.append(("move", x, y))

    def button(self, button, down):
        self.log.append(("button", MouseButton(button).value, down))

    def scroll(self, dx, dy):
        self.log.append(("scroll", dx, dy))

    def key(self, name, down):
        self.log.append(("key", name, down))

    def type_char(self, ch):
        self.log.append(("char", ch))

    def foreground_window(self):
        return WindowInfo(1, "Notepad", "notepad.exe", 42, False)

    def window_at(self, x, y):
        return WindowInfo(1, "Notepad", "notepad.exe", 42, False)


class FakeScreen(ScreenSource):
    def __init__(self):
        self.mons = [
            Monitor(0, Rect(-1920, 0, 1920, 1080), 1.0, False),
            Monitor(1, Rect(0, 0, 2560, 1440), 1.25, True),
        ]

    def monitors(self):
        return self.mons

    def capture(self, monitor):
        return Image.new("RGB", (monitor.rect.width, monitor.rect.height), (30, 60, 90))
