"""Native Windows touch injection mapped to the selected display."""
import ctypes as ct
from ctypes import wintypes as wt


class PointerInfo(ct.Structure):
    _fields_ = [("pointerType", wt.DWORD), ("pointerId", wt.UINT),
                ("frameId", wt.UINT), ("pointerFlags", wt.DWORD),
                ("sourceDevice", wt.HANDLE), ("hwndTarget", wt.HWND),
                ("ptPixelLocation", wt.POINT), ("ptHimetricLocation", wt.POINT),
                ("ptPixelLocationRaw", wt.POINT), ("ptHimetricLocationRaw", wt.POINT),
                ("dwTime", wt.DWORD), ("historyCount", wt.UINT),
                ("inputData", ct.c_int32), ("dwKeyStates", wt.DWORD),
                ("performanceCount", ct.c_uint64), ("buttonChangeType", wt.DWORD)]


class TouchInfo(ct.Structure):
    _fields_ = [("pointerInfo", PointerInfo), ("touchFlags", wt.DWORD),
                ("touchMask", wt.DWORD), ("rcContact", wt.RECT),
                ("rcContactRaw", wt.RECT), ("orientation", wt.UINT),
                ("pressure", wt.UINT)]


DOWN, UPDATE, UP = 0x10000, 0x20000, 0x40000
CONTACT = 0x2 | 0x4


class TouchSurface:
    description = "Windows multitouch"
    slot_count = 10

    def __init__(self, monitor):
        self.monitor = monitor
        self.active = {}
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.user.InitializeTouchInjection.argtypes = [wt.UINT, wt.DWORD]
        self.user.InjectTouchInput.argtypes = [wt.UINT, ct.POINTER(TouchInfo)]
        if not self.user.InitializeTouchInjection(self.slot_count, 3):
            raise ct.WinError(ct.get_last_error())

    def _point(self, x, y):
        m = self.monitor
        return (m.x + round(min(1, max(0, x)) * (m.width - 1)),
                m.y + round(min(1, max(0, y)) * (m.height - 1)))

    def _inject(self, slot, point, action):
        contacts = dict(self.active)
        contacts[slot] = point
        frame = (TouchInfo * len(contacts))()
        for item, (ident, (x, y)) in zip(frame, contacts.items()):
            info = item.pointerInfo
            info.pointerType = 2  # PT_TOUCH
            info.pointerId = ident + 1
            event = action if ident == slot else UPDATE
            info.pointerFlags = event if event == UP else event | CONTACT
            info.ptPixelLocation = wt.POINT(x, y)
            item.touchMask = 1  # contact area
            item.rcContact = wt.RECT(x-2, y-2, x+2, y+2)
        if not self.user.InjectTouchInput(len(frame), frame):
            raise ct.WinError(ct.get_last_error())
        if action == UP:
            self.active.pop(slot, None)
        else:
            self.active[slot] = point

    def down(self, slot, x, y):
        self._inject(slot, self._point(x, y), UPDATE if slot in self.active else DOWN)

    def move(self, slot, x, y):
        if slot in self.active:
            self._inject(slot, self._point(x, y), UPDATE)

    def up(self, slot):
        if slot in self.active:
            self._inject(slot, self.active[slot], UP)

    def release_all(self):
        for slot in list(self.active):
            self.up(slot)

    close = release_all


class Pointer:
    description = "Windows mouse"
    buttons = {0x110: (0x2, 0x4), 0x111: (0x8, 0x10), 0x112: (0x20, 0x40)}

    def __init__(self, monitor):
        self.monitor = monitor
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.user.mouse_event.argtypes = [wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, ct.c_size_t]
        self.held = set()

    def move(self, x, y):
        m = self.monitor
        self.user.SetCursorPos(m.x + round(x * (m.width-1)), m.y + round(y * (m.height-1)))

    def button(self, code, pressed):
        self.user.mouse_event(self.buttons[code][0 if pressed else 1], 0, 0, 0, 0)
        if pressed:
            self.held.add(code)
        else:
            self.held.discard(code)

    def scroll(self, dx, dy):
        if dx:
            self.user.mouse_event(0x1000, 0, 0, round(dx), 0)
        if dy:
            self.user.mouse_event(0x800, 0, 0, -round(dy), 0)

    def release_all(self):
        for code in list(self.held):
            self.button(code, False)

    close = release_all


class KeyInput(ct.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ct.c_size_t)]


class MouseInput(ct.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD),
                ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ct.c_size_t)]


class InputData(ct.Union):
    _fields_ = [("key", KeyInput), ("mouse", MouseInput)]


class InputEvent(ct.Structure):
    _fields_ = [("type", wt.DWORD), ("data", InputData)]


class Keyboard:
    description = "Windows keyboard"
    specials = {0xFF08: 0x08, 0xFF09: 0x09, 0xFF0D: 0x0D, 0xFF1B: 0x1B,
                0xFF50: 0x24, 0xFF51: 0x25, 0xFF52: 0x26, 0xFF53: 0x27,
                0xFF54: 0x28, 0xFF55: 0x21, 0xFF56: 0x22, 0xFF57: 0x23,
                0xFF63: 0x2D, 0xFF67: 0x5D, 0xFFFF: 0x2E, 0xFFE1: 0xA0,
                0xFFE2: 0xA1, 0xFFE3: 0xA2, 0xFFE4: 0xA3, 0xFFE5: 0x14,
                0xFFE9: 0xA4, 0xFFEA: 0xA5, 0xFFEB: 0x5B, 0xFFEC: 0x5C,
                **{0xFFBE + i: 0x70+i for i in range(12)}}
    extended = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
                0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0xA3, 0xA5}

    def __init__(self):
        self.user = ct.WinDLL("user32", use_last_error=True)
        self.user.SendInput.argtypes = [wt.UINT, ct.POINTER(InputEvent), ct.c_int]
        self.user.SendInput.restype = wt.UINT
        self.held = {}

    def _send(self, events, pressed):
        array = (InputEvent * len(events))()
        for event, (vk, scan, flags) in zip(array, events):
            event.type = 1
            event.data.key = KeyInput(vk, scan, flags | (0 if pressed else 2), 0, 0)
        if self.user.SendInput(len(array), array, ct.sizeof(InputEvent)) != len(array):
            raise ct.WinError(ct.get_last_error())

    def key(self, keysym, pressed):
        if not pressed:
            events = self.held.pop(keysym, None)
            if events:
                self._send(events, False)
            return
        events = self.held.get(keysym)
        if events is None:
            vk = self.specials.get(keysym)
            if vk is not None:
                events = [(vk, 0, int(vk in self.extended))]
            else:
                cp = keysym & 0xFFFFFF if keysym >> 24 == 1 else keysym
                if not (0x20 <= cp <= 0x10FFFF) or 0xD800 <= cp <= 0xDFFF:
                    return
                shortcuts = {0xFFE3, 0xFFE4, 0xFFE9, 0xFFEA, 0xFFEB, 0xFFEC}
                if shortcuts.intersection(self.held) and cp < 128:
                    vk = self.user.VkKeyScanW(ct.c_wchar(chr(cp))) & 0xFF
                    if vk == 0xFF:
                        return
                    events = [(vk, 0, 0)]
                else:
                    encoded = chr(cp).encode("utf-16-le")
                    events = [(0, int.from_bytes(encoded[i:i+2], "little"), 4)
                              for i in range(0, len(encoded), 2)]
            self.held[keysym] = events
        self._send(events, True)

    def release_all(self):
        for keysym in list(self.held):
            self.key(keysym, False)

    close = release_all
