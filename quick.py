"""
Hızlı ayarlar paneli (dock'un sağ altındaki Wi-Fi / ses / pil simgeleri)
-----------------------------------------------------------------------
Windows'un hızlı ayarlar paneli yerine dock'la aynı cam görünümde bir panel.

  Kutucuklar : Wi-Fi (ağ adı; ok = ağ listesi), Bluetooth, Uçak modu, Gece ışığı,
               Erişilebilirlik, Enerji tasarrufu.
               Wi-Fi / Bluetooth / Uçak modu, "winrt-Windows.Devices.Radios" paketi yüklüyse
               doğrudan açılıp kapanır; değilse ilgili Windows ayar sayfası açılır.
  Kaydırıcılar: parlaklık (destekleyen ekranlarda) ve ses (simgeye tıkla = sessize al)
  Ağ listesi : yakındaki Wi-Fi ağları; kayıtlı ağa tıkla = bağlan, bağlı ağa tıkla = bağlantıyı kes,
               yeni ağ = Windows'un şifre penceresi
  Alt çubuk  : pil durumu, Windows hızlı ayarları, Ayarlar
"""

import asyncio
import os
import re
import subprocess
import threading

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication

import dock as D

try:  # isteğe bağlı: Wi-Fi / Bluetooth / Uçak modunu doğrudan açıp kapatmak için
    from winrt.windows.devices.radios import Radio, RadioKind, RadioState

    HAS_RADIOS = True
except Exception:
    HAS_RADIOS = False

W = 380
PAD = 20
GAP = 12
TILE_H = 54
LABEL_H = 34
SLIDER_H = 46
BOTTOM_H = 54
RADIUS = 18
NO_WINDOW = 0x08000000

G_WIFI, G_WIFI_OFF = "", ""
G_BT = ""
G_PLANE = ""
G_NIGHT = ""
G_ACCESS = ""
G_LEAF = ""
G_SUN = ""
G_VOL, G_MUTE = "", ""
G_GEAR = ""
G_MORE = ""
G_BACK = ""
G_CHEV = ""
G_LOCK = ""
G_BATTERY = 0xEBA0


def run(args, timeout=10) -> str:
    """Komut çalıştır (pencere açmadan), çıktıyı Türkçe/İngilizce kod sayfalarında çöz."""
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    except Exception:
        return ""
    for enc in ("utf-8", "cp857", "cp1254"):
        try:
            return r.stdout.decode(enc)
        except UnicodeDecodeError:
            pass
    return r.stdout.decode("utf-8", "replace")


def accent_color() -> QColor:
    """Windows vurgu rengi (yoksa mavi)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
            v = winreg.QueryValueEx(k, "AccentColor")[0]  # ABGR
        return QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
    except Exception:
        return QColor(80, 140, 255)


# ---- Wi-Fi (netsh) ---------------------------------------------------------------
def wifi_status() -> dict:
    out = run(["netsh", "wlan", "show", "interfaces"])
    ssid = re.findall(r"^\s*SSID\s*:\s*(.+?)\s*$", out, re.M)
    sig = re.findall(r"(\d+)\s*%", out)
    return {"ssid": ssid[0] if ssid else "", "signal": int(sig[0]) if sig else 0}


def wifi_networks() -> list:
    """Yakındaki ağlar: [(ad, sinyal %, güvenli mi)] sinyale göre sıralı."""
    out = run(["netsh", "wlan", "show", "networks", "mode=bssid"])
    nets = {}
    for block in re.split(r"^SSID \d+\s*:", out, flags=re.M)[1:]:
        lines = block.splitlines()
        name = lines[0].strip() if lines else ""
        if not name:
            continue
        sig = [int(x) for x in re.findall(r"(\d+)\s*%", block)]
        secure = not re.search(r":\s*(Open|Açık)\s*$", block, re.M)
        best = max(sig) if sig else 0
        if name not in nets or best > nets[name][0]:
            nets[name] = (best, secure)
    return sorted(((n, s, sec) for n, (s, sec) in nets.items()), key=lambda t: -t[1])


def wifi_profiles() -> set:
    out = run(["netsh", "wlan", "show", "profiles"])
    names = set()
    for line in out.splitlines():
        if ":" in line:
            v = line.split(":", 1)[1].strip()
            if v and line.startswith("    "):
                names.add(v)
    return names


# ---- parlaklık (WMI: dizüstü / destekleyen ekranlar) --------------------------------
def brightness_get():
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness -ErrorAction Stop | Select-Object -First 1).CurrentBrightness"])
    try:
        return int(out.strip().splitlines()[-1])
    except Exception:
        return None


def brightness_set(v: int):
    run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
         f"Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods | "
         f"Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=0; Brightness={int(v)}}} | Out-Null"])


# ---- radyolar (isteğe bağlı paket) --------------------------------------------------
def radios_state() -> dict:
    """{'wifi': True/False/None, 'bt': ..., 'all_off': bool}"""
    if not HAS_RADIOS:
        return {}

    async def go():
        await Radio.request_access_async()
        rs = await Radio.get_radios_async()
        out = {}
        for r in rs:
            on = r.state == RadioState.ON
            if r.kind == RadioKind.WI_FI:
                out["wifi"] = on
            elif r.kind == RadioKind.BLUETOOTH:
                out["bt"] = on
        out["all_off"] = bool(rs) and all(r.state != RadioState.ON for r in rs)
        return out

    try:
        return asyncio.run(go())
    except Exception:
        return {}


def radios_set(kind: str, on: bool):
    """kind: 'wifi' / 'bt' / 'all'"""

    async def go():
        await Radio.request_access_async()
        for r in await Radio.get_radios_async():
            if kind == "all" or (kind == "wifi" and r.kind == RadioKind.WI_FI) or (kind == "bt" and r.kind == RadioKind.BLUETOOTH):
                await r.set_state_async(RadioState.ON if on else RadioState.OFF)

    try:
        asyncio.run(go())
    except Exception:
        pass


class _Bridge(QObject):
    """Arka plan iş parçacığından ana iş parçacığına güvenli geri çağırma."""

    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn())


_bridge = None


def in_background(work, done=None):
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    bridge = _bridge

    def runner():
        try:
            res = work()
        except Exception:
            res = None
        if done is not None:
            bridge.call.emit(lambda: done(res))

    threading.Thread(target=runner, daemon=True).start()


# --------------------------------------------------------------------------- #
class QuickPanel(D.GlassWindow):
    def __init__(self, dock: "D.Dock"):
        super().__init__(QGuiApplication.primaryScreen())
        self.dock = dock
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.blur_factor = 30
        self.accent = D.THEME.accent()
        self.icon_font = QFont(D.icon_family() or "Segoe UI", 13)
        self.small_icon = QFont(D.icon_family() or "Segoe UI", 11)
        self.label_font = QFont("Segoe UI", 9)
        self.title_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self.page = "main"
        self.wifi = {"ssid": "", "signal": 0}
        self.radios = {}
        self.networks = None  # None = yükleniyor
        self.profiles = set()
        self.brightness = None
        self._bright_pending = None
        self._bright_busy = False
        self.hits = []  # (QRectF, eylem)
        self.hover = None
        self.pressed = None
        self.dragging = None  # "bright" / "vol"
        self.menu_open = False
        self._closing = False
        self._was_active = False
        self._base_pos = QPoint()
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(self._on_anim_done)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(self._poll)

    # ---- yükseklik / yerleşim -------------------------------------------------------
    def _height(self) -> int:
        if self.page == "wifi":
            n = 1 if self.networks is None else max(1, min(7, len(self.networks) + (1 if self.wifi.get("ssid") and self.wifi["ssid"] not in [x[0] for x in self.networks] else 0)))
            return max(260, PAD + 44 + n * 50 + 20 + BOTTOM_H)
        rows = 2
        h = PAD + rows * (TILE_H + LABEL_H) + (rows - 1) * 4 + 14  # kutucuklar
        h += (1 if self.brightness is None else 2) * SLIDER_H + 18  # kaydırıcılar
        return h + BOTTOM_H

    def _place(self):
        g = self.screen_.geometry()
        h = self._height()
        x = g.x() + g.width() - D.MARGIN - 2 - W
        y = g.y() + g.height() - D.MARGIN - D.PLATE_H - 12 - h
        self._base_pos = QPoint(x, y)
        self.setFixedSize(W, h)

    # ---- aç / kapat ---------------------------------------------------------------
    def toggle(self, screen=None):
        if self.isVisible() and not self._closing:
            self.close_panel()
        else:
            self.open_panel(screen)

    def open_panel(self, screen=None):
        self.screen_ = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.page = "main"
        self.accent = D.THEME.accent()
        self._poll()
        self._place()
        self._closing = False
        self._was_active = False
        self.setWindowOpacity(0.0)
        self.move(self._base_pos.x(), self._base_pos.y() + 14)
        self.show()
        self.raise_()
        self.activateWindow()
        if D.WIN:
            D.activate_window(int(self.winId()))
        self._run_anim(0.0, 1.0, 180, QEasingCurve.Type.OutCubic)
        self.status_timer.start()
        if self.brightness is None:
            in_background(brightness_get, self._got_brightness)

    def close_panel(self):
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self.status_timer.stop()
        self._run_anim(1.0, 0.0, 120, QEasingCurve.Type.InCubic)

    def _run_anim(self, a, b, ms, curve):
        self.anim.stop()
        self.anim.blockSignals(True)  # duran animasyonun eski değeri bir an yayınlanmasın
        self.anim.setStartValue(a)
        self.anim.setEndValue(b)
        self.anim.setDuration(ms)
        self.anim.setEasingCurve(curve)
        self.anim.setCurrentTime(0)
        self.anim.blockSignals(False)
        self.anim.start()

    def _on_anim(self, v):
        v = float(v)
        self.setWindowOpacity(v)
        self.move(self._base_pos.x(), self._base_pos.y() + int((1.0 - v) * 14))

    def _on_anim_done(self):
        if self._closing:
            self.hide()
            self._closing = False

    def refresh_backdrop(self):
        self.capture(QRect(self._base_pos, self.size()))

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and not self.menu_open:
                QTimer.singleShot(0, self._close_if_inactive)

    def _close_if_inactive(self):
        if not self.isActiveWindow() and not self.menu_open and QApplication.activePopupWidget() is None:
            self.close_panel()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.page != "main":
                self._set_page("main")
            else:
                self.close_panel()
        else:
            super().keyPressEvent(e)

    def _set_page(self, page: str):
        self.page = page
        if page == "wifi":
            self.networks = None
            in_background(lambda: (wifi_networks(), wifi_profiles()), self._got_networks)
        old_bottom = self._base_pos.y() + self.height()
        self._place()
        self.move(self._base_pos)
        _ = old_bottom
        self.refresh_backdrop()
        self.update()

    # ---- veri ----------------------------------------------------------------------
    def _poll(self):
        in_background(lambda: (wifi_status(), radios_state()), self._got_status)
        self.update()

    def _got_status(self, res):
        if res:
            self.wifi, self.radios = res
            self.update()

    def _got_brightness(self, v):
        if v is not None and self.brightness is None:
            self.brightness = v
            if self.isVisible() and self.page == "main":
                self._place()
                self.move(self._base_pos)
                self.refresh_backdrop()
        self.update()

    def _got_networks(self, res):
        if res:
            self.networks, self.profiles = res
        else:
            self.networks = []
        if self.isVisible() and self.page == "wifi":  # ağ sayısına göre boyutlan
            self._place()
            self.move(self._base_pos)
            self.refresh_backdrop()
        self.update()

    def _volume(self):
        v = getattr(self.dock, "volume", None)
        if v is None:
            return None, False
        try:
            return v.get(), v.is_muted()
        except Exception:
            return None, False

    # ---- eylemler ------------------------------------------------------------------
    def _open(self, uri: str):
        try:
            os.startfile(uri)
        except Exception:
            pass
        self.close_panel()

    def _toggle_radio(self, kind: str):
        if not HAS_RADIOS:
            self._open({"wifi": "ms-settings:network-wifi", "bt": "ms-settings:bluetooth", "all": "ms-settings:network-airplanemode"}[kind])
            return
        if kind == "all":
            want = not self.radios.get("all_off", False)  # uçak modu açılacaksa tüm radyolar kapanır
            in_background(lambda: radios_set("all", not want), lambda _r: self._poll())
            self.radios["all_off"] = want
        else:
            on = not self.radios.get(kind, False)
            in_background(lambda: radios_set(kind, on), lambda _r: self._poll())
            self.radios[kind] = on
        self.update()

    def _connect(self, name: str, connected: bool):
        if connected:
            in_background(lambda: run(["netsh", "wlan", "disconnect"]), lambda _r: self._after_wifi_change())
        elif name in self.profiles:
            in_background(lambda: run(["netsh", "wlan", "connect", f"name={name}"]), lambda _r: self._after_wifi_change())
        else:
            self._open("ms-availablenetworks:")  # yeni ağ: Windows'un şifre penceresi
            return
        self.wifi = {"ssid": "…", "signal": 0}
        self.update()

    def _after_wifi_change(self):
        QTimer.singleShot(1500, self._poll)
        QTimer.singleShot(1600, lambda: self.page == "wifi" and self._set_page("wifi"))

    def _set_brightness(self, v: int):
        self.brightness = max(0, min(100, v))
        self._bright_pending = self.brightness
        if not self._bright_busy:
            self._bright_busy = True
            in_background(self._bright_worker, lambda _r: setattr(self, "_bright_busy", False))

    def _bright_worker(self):
        # kaydırırken çok sayıda istek gelebilir: her seferinde sadece en son değeri uygula
        while self._bright_pending is not None:
            v, self._bright_pending = self._bright_pending, None
            brightness_set(v)

    def _set_volume(self, v: int):
        vol = getattr(self.dock, "volume", None)
        if vol is not None:
            vol.set(max(0, min(100, v)))
            if v > 0 and vol.is_muted():
                vol.set_muted(False)
        self.update()

    def _toggle_mute(self):
        vol = getattr(self.dock, "volume", None)
        if vol is not None:
            vol.set_muted(not vol.is_muted())
        self.update()

    # ---- çizim ---------------------------------------------------------------------
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        self.paint_glass(p, r, RADIUS)
        dark = QPainterPath()
        dark.addRoundedRect(r.adjusted(1, 1, -1, -1), RADIUS - 1, RADIUS - 1)
        p.fillPath(dark, D.THEME.overlay(125))
        self.hits = []
        if self.page == "wifi":
            self._paint_wifi(p)
        else:
            self._paint_main(p)

    def _hl(self, p, rect, action, radius=10, base=None):
        """Üzerine gelince / basınca hafif vurgu."""
        if base is not None:
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            p.fillPath(path, base)
        if self.hover == action or self.pressed == action:
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            p.fillPath(path, D.THEME.fg(40 if self.pressed == action else 22))
        self.hits.append((rect, action))

    def _tile(self, p, rect, glyph, label, on, action, arrow_action=None):
        off_bg = D.THEME.fg(22)
        on_bg = QColor(self.accent)
        on_bg.setAlpha(235)
        fg = D.THEME.fg(255) if not on else (QColor(20, 20, 20) if self.accent.lightness() > 150 else QColor(255, 255, 255))
        if arrow_action:
            main = QRectF(rect.x(), rect.y(), rect.width() * 0.55, rect.height())
            arr = QRectF(main.right() + 1, rect.y(), rect.width() - main.width() - 1, rect.height())
            # tek parça yuvarlak kutu, ortada ince ayırıcı
            path = QPainterPath()
            path.addRoundedRect(rect, 8, 8)
            p.fillPath(path, on_bg if on else off_bg)
            for sub, act in ((main, action), (arr, arrow_action)):
                if self.hover == act or self.pressed == act:
                    p.save()
                    p.setClipPath(path)
                    p.fillRect(sub, D.THEME.fg(40 if self.pressed == act else 24))
                    p.restore()
                self.hits.append((sub, act))
            p.setPen(QPen(QColor(0, 0, 0, 40) if on else D.THEME.fg(30), 1))
            p.drawLine(QPointF(main.right() + 0.5, rect.y() + 10), QPointF(main.right() + 0.5, rect.bottom() - 10))
            p.setFont(self.icon_font)
            p.setPen(fg)
            p.drawText(main, Qt.AlignmentFlag.AlignCenter, glyph)
            p.setFont(self.small_icon)
            p.drawText(arr, Qt.AlignmentFlag.AlignCenter, G_CHEV)
        else:
            self._hl(p, rect, action, 8, on_bg if on else off_bg)
            p.setFont(self.icon_font)
            p.setPen(fg)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)
        p.setFont(self.label_font)
        p.setPen(D.THEME.fg(225))
        fm = QFontMetrics(self.label_font)
        lr = QRectF(rect.x() - 4, rect.bottom() + 5, rect.width() + 8, LABEL_H - 4)
        lines = _wrap2(label, fm, lr.width())
        for k, line in enumerate(lines):
            p.drawText(QRectF(lr.x(), lr.y() + k * fm.height(), lr.width(), fm.height()), Qt.AlignmentFlag.AlignHCenter, line)

    def _paint_main(self, p):
        tw = (W - 2 * PAD - 2 * GAP) / 3.0
        connected = bool(self.wifi.get("ssid"))
        wifi_on = self.radios.get("wifi", True) if self.radios else True
        tiles = [
            (G_WIFI if wifi_on else G_WIFI_OFF, self.wifi.get("ssid") or ("Wi-Fi" if wifi_on else "Wi-Fi kapalı"),
             connected if not self.radios else bool(self.radios.get("wifi")), "wifi", "wifi_list"),
            (G_BT, "Bluetooth", bool(self.radios.get("bt")), "bt", None),
            (G_PLANE, "Uçak modu", bool(self.radios.get("all_off")), "plane", None),
            (G_NIGHT, "Gece ışığı", False, "night", None),
            (G_ACCESS, "Erişilebilirlik", False, "access", None),
            (G_LEAF, "Enerji tasarrufu", False, "energy", None),
        ]
        y = PAD
        for i, (g, label, on, act, arrow) in enumerate(tiles):
            col, row = i % 3, i // 3
            rect = QRectF(PAD + col * (tw + GAP), y + row * (TILE_H + LABEL_H + 4), tw, TILE_H)
            self._tile(p, rect, g, label, on, act, arrow)
        y += 2 * (TILE_H + LABEL_H) + 4 + 6
        p.setPen(QPen(D.THEME.fg(26), 1))
        p.drawLine(QPointF(0, y + 0.5), QPointF(W, y + 0.5))
        y += 12
        if self.brightness is not None:
            self._slider(p, y, G_SUN, self.brightness, False, "bright", None)
            y += SLIDER_H
        vol, muted = self._volume()
        self._slider(p, y, G_MUTE if (muted or vol == 0) else G_VOL, vol if vol is not None else 0, muted, "vol", "mute")
        y += SLIDER_H + 6
        # alt çubuk
        by = self.height() - BOTTOM_H
        p.fillRect(QRectF(1, by, W - 2, BOTTOM_H - 1), QColor(0, 0, 0, 40))
        p.setPen(QPen(D.THEME.fg(22), 1))
        p.drawLine(QPointF(0, by + 0.5), QPointF(W, by + 0.5))
        bat = self.dock.status.get("battery")
        p.setFont(self.small_icon)
        p.setPen(D.THEME.fg(220))
        if bat:
            pct, plugged = bat
            p.drawText(QRectF(PAD, by, 24, BOTTOM_H), Qt.AlignmentFlag.AlignCenter, chr(G_BATTERY + min(10, int(pct) // 10) + (11 if plugged else 0)))
            p.setFont(self.label_font)
            p.drawText(QRectF(PAD + 30, by, 160, BOTTOM_H), Qt.AlignmentFlag.AlignVCenter, f"%{int(pct)}" + ("  şarj oluyor" if plugged else ""))
        for k, (g, act) in enumerate(((G_GEAR, "settings"), (G_MORE, "native"))):
            rr = QRectF(W - PAD - 36 - k * 42, by + 9, 36, 36)
            self._hl(p, rr, act, 8)
            p.setFont(self.small_icon)
            p.setPen(D.THEME.fg(220))
            p.drawText(rr, Qt.AlignmentFlag.AlignCenter, g)

    def _slider(self, p, y, glyph, value, muted, action, icon_action):
        ir = QRectF(PAD - 6, y + 5, 36, 36)
        if icon_action:
            self._hl(p, ir, icon_action, 8)
        p.setFont(self.small_icon)
        p.setPen(D.THEME.fg(220))
        p.drawText(ir, Qt.AlignmentFlag.AlignCenter, glyph)
        tr = QRectF(PAD + 40, y + 21, W - 2 * PAD - 40 - 44, 4)
        path = QPainterPath()
        path.addRoundedRect(tr, 2, 2)
        p.fillPath(path, D.THEME.fg(60))
        frac = max(0.0, min(1.0, value / 100.0))
        fill = QRectF(tr.x(), tr.y(), tr.width() * frac, tr.height())
        fp = QPainterPath()
        fp.addRoundedRect(fill, 2, 2)
        col = QColor(self.accent) if not muted else QColor(160, 160, 170)
        p.fillPath(fp, col)
        kx = tr.x() + tr.width() * frac
        big = self.dragging == action or self.hover == action
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(D.THEME.knob())
        p.drawEllipse(QPointF(kx, tr.center().y()), 10, 10)
        p.setBrush(col)
        p.drawEllipse(QPointF(kx, tr.center().y()), 6.5 if big else 5, 6.5 if big else 5)
        p.setFont(self.label_font)
        p.setPen(D.THEME.fg(200))
        p.drawText(QRectF(tr.right() + 8, y, 40, SLIDER_H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{int(value)}")
        self.hits.append((QRectF(tr.x() - 10, y + 4, tr.width() + 20, SLIDER_H - 8), action))
        self._slider_rects = getattr(self, "_slider_rects", {})
        self._slider_rects[action] = tr

    def _paint_wifi(self, p):
        # başlık
        br = QRectF(PAD - 8, PAD - 6, 36, 36)
        self._hl(p, br, "back", 8)
        p.setFont(self.small_icon)
        p.setPen(D.THEME.fg(230))
        p.drawText(br, Qt.AlignmentFlag.AlignCenter, G_BACK)
        p.setFont(self.title_font)
        p.drawText(QRectF(PAD + 36, PAD - 6, 200, 36), Qt.AlignmentFlag.AlignVCenter, "Wi-Fi")
        y = PAD + 44
        cur = self.wifi.get("ssid", "")
        nets = self.networks
        p.setFont(self.label_font)
        if nets is None:
            p.setPen(D.THEME.fg(150))
            p.drawText(QRectF(0, y + 20, W, 30), Qt.AlignmentFlag.AlignCenter, "Ağlar aranıyor…")
        else:
            items = list(nets)
            if cur and cur not in [n for n, _s, _x in items]:
                items.insert(0, (cur, self.wifi.get("signal", 0), True))
            items.sort(key=lambda t: (t[0] != cur, -t[1]))
            if not items:
                p.setPen(D.THEME.fg(150))
                p.drawText(QRectF(0, y + 20, W, 30), Qt.AlignmentFlag.AlignCenter, "Ağ bulunamadı")
            fm = QFontMetrics(self.label_font)
            for name, sig, secure in items[:7]:
                rr = QRectF(PAD - 6, y, W - 2 * PAD + 12, 46)
                connected = name == cur
                self._hl(p, rr, ("net", name, connected), 10, D.THEME.fg(30) if connected else None)
                _signal_bars(p, QRectF(rr.x() + 12, rr.y() + 13, 22, 20), sig)
                p.setFont(self.label_font)
                p.drawText(QRectF(rr.x() + 48, rr.y() + 5, rr.width() - 90, 20), Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(name, Qt.TextElideMode.ElideRight, int(rr.width() - 100)))
                p.setPen(D.THEME.fg(140))
                sub = "Bağlı — tıkla: bağlantıyı kes" if connected else ("Kayıtlı ağ — tıkla: bağlan" if name in self.profiles else ("Güvenli" if secure else "Açık ağ"))
                p.drawText(QRectF(rr.x() + 48, rr.y() + 23, rr.width() - 90, 18), Qt.AlignmentFlag.AlignVCenter, sub)
                if secure:
                    p.setFont(self.small_icon)
                    p.drawText(QRectF(rr.right() - 34, rr.y(), 28, rr.height()), Qt.AlignmentFlag.AlignCenter, G_LOCK)
                y += 50
        by = self.height() - BOTTOM_H
        p.fillRect(QRectF(1, by, W - 2, BOTTOM_H - 1), QColor(0, 0, 0, 40))
        lr = QRectF(PAD - 6, by + 9, 200, 36)
        self._hl(p, lr, "wifi_settings", 8)
        p.setFont(self.label_font)
        p.setPen(D.THEME.fg(220))
        p.drawText(lr.adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Diğer Wi-Fi ayarları")

    # ---- fare ----------------------------------------------------------------------
    def _hit(self, pos):
        for rect, act in self.hits:
            if rect.contains(pos):
                return act
        return None

    def _slider_value(self, action, x) -> int:
        tr = self._slider_rects.get(action)
        if tr is None:
            return 0
        return int(round(max(0.0, min(1.0, (x - tr.x()) / tr.width())) * 100))

    def mouseMoveEvent(self, e):
        if self.dragging:
            v = self._slider_value(self.dragging, e.position().x())
            (self._set_brightness if self.dragging == "bright" else self._set_volume)(v)
            self.update()
            return
        h = self._hit(e.position())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, _e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hit(e.position())
        if h in ("bright", "vol"):
            self.dragging = h
            self.mouseMoveEvent(e)
            return
        self.pressed = h
        self.update()

    def mouseReleaseEvent(self, e):
        if self.dragging:
            self.dragging = None
            self.update()
            return
        h = self._hit(e.position())
        pressed, self.pressed = self.pressed, None
        self.update()
        if h is None or h != pressed:
            return
        if h == "wifi":
            self._toggle_radio("wifi")
        elif h == "wifi_list":
            self._set_page("wifi")
        elif h == "bt":
            self._toggle_radio("bt")
        elif h == "plane":
            self._toggle_radio("all")
        elif h == "night":
            self._open("ms-settings:nightlight")
        elif h == "access":
            self._open("ms-settings:easeofaccess")
        elif h == "energy":
            self._open("ms-settings:batterysaver")
        elif h == "mute":
            self._toggle_mute()
        elif h == "settings":
            self._open("ms-settings:")
        elif h == "native":
            self._open("ms-actioncenter:controlcenter/&showFooter=true")
        elif h == "back":
            self._set_page("main")
        elif h == "wifi_settings":
            self._open("ms-settings:network-wifi")
        elif isinstance(h, tuple) and h[0] == "net":
            self._connect(h[1], h[2])

    def wheelEvent(self, e):
        h = self._hit(e.position())
        step = 2 if e.angleDelta().y() > 0 else -2
        if h in ("vol", "mute"):
            v, _m = self._volume()
            if v is not None:
                self._set_volume(v + step)
        elif h == "bright" and self.brightness is not None:
            self._set_brightness(self.brightness + step * 2)
            self.update()


def _signal_bars(p: QPainter, r: QRectF, signal: int):
    """Dört çubuklu Wi-Fi sinyal göstergesi."""
    lit = 1 + min(3, max(0, (signal - 1) // 25))
    bw = (r.width() - 3 * 3) / 4.0
    for i in range(4):
        h = r.height() * (0.35 + 0.65 * (i + 1) / 4.0)
        br = QRectF(r.x() + i * (bw + 3), r.bottom() - h, bw, h)
        path = QPainterPath()
        path.addRoundedRect(br, 1.5, 1.5)
        p.fillPath(path, D.THEME.fg(235 if i < lit else 60))


def _wrap2(text: str, fm: QFontMetrics, width: float) -> list:
    """En fazla iki satır; sığmayanı '…' ile kısalt."""
    if fm.horizontalAdvance(text) <= width:
        return [text]
    words = text.replace("_", "_ ").split(" ")
    first = ""
    rest = list(words)
    while rest and fm.horizontalAdvance((first + rest[0]).replace("_ ", "_")) <= width:
        first += rest.pop(0) + ("" if first.endswith("_") else " ")
    if not first:  # tek uzun kelime: harf harf böl
        cut = len(text)
        while cut > 1 and fm.horizontalAdvance(text[:cut]) > width:
            cut -= 1
        return [text[:cut], fm.elidedText(text[cut:], Qt.TextElideMode.ElideRight, int(width))]
    second = " ".join(rest).replace("_ ", "_")
    return [first.replace("_ ", "_").strip(), fm.elidedText(second.strip(), Qt.TextElideMode.ElideRight, int(width))]
