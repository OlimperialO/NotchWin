"""
NotchWin — Windows için çentik (notch) uygulaması
---------------------------------
Ekranın üst ortasında duran, fareyle üzerine gelince açılan bir çentik.

  Kapalıyken : saat; müzik çalıyorsa küçük kapak + kayan şarkı adı + kapak renginde ekolayzer;
               sayaç çalışıyorsa kalan süre
  Üst çubuk  : sekmeler (ana sayfa / pano / raf / sayaç), saat, ses çubuğu (+ sessize al)
  Ana sayfa  : müzik çalarken büyük kapak, şarkı adı, ilerleme çubuğu (tıkla/sürükle = sar),
               önceki / oynat-duraklat / sonraki. Arka plan ve çubuklar kapağın rengini alır.
               Müzik yokken sade saat, tarih ve pil ekranı.
  Pano       : son kopyalananlar (metin ve resim). Tıkla = tekrar kopyala,
               sağ tık = sabitle / sabitlemeyi kaldır. Sadece bellekte tutulur.
  Dosya rafı : dosyaları çentiğe sürükleyip bırakın, sonra başka yere sürükleyip alın.
               Dosyalar kopyalanmaz, sadece yolları hatırlanır.
  Sayaç      : 5 / 10 / 25 / 45 dakikalık geri sayım; bitince çentik kendiliğinden açılır.
  Kısayol    : Ctrl+Alt+N çentiği açar / kapatır (tam ekran oyunda da çalışır).
  Tepsi menüsü: Windows ile başlat, tam ekranda gizle, kısayol, ekran seçimi, açılma hızı.
  Dock       : görev çubuğunun yerine alt ortada cam efektli dock (ayrıntılar dock.py'de).
               Sağ tık menüsünde tüm ayarlar da var (görev çubuğu gizliyken tepsiye ulaşılamaz).

Her şey yerel çalışır, internete bağlanmaz.
"""

import asyncio
import atexit
import calendar
import math
import os
import random
import sys
import time
from datetime import date, datetime, timedelta

import psutil
from dock import WATCHDOG_ARG, Dock, run_watchdog, show_taskbar
from PySide6.QtCore import (
    QObject,
    QAbstractAnimation,
    QAbstractNativeEventFilter,
    QEasingCurve,
    QMimeData,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    QSettings,
    Qt,
    QThread,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QDrag,
    QFont,
    QFontMetrics,
    QImageReader,
    QPen,
    QGuiApplication,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileIconProvider,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

# Windows medya kontrolü (isteğe bağlı: yoksa uygulama yine çalışır, sadece müzik kısmı pasif olur)
try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as MediaManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )

    HAS_WINRT = True
except Exception:
    HAS_WINRT = False

# Albüm kapağını okumak için (isteğe bağlı)
try:
    from winrt.windows.storage.streams import Buffer, DataReader, InputStreamOptions

    HAS_THUMB = True
except Exception:
    HAS_THUMB = False

# Windows ses kontrolü (isteğe bağlı)
try:
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    HAS_AUDIO = True
except Exception:
    HAS_AUDIO = False

try:
    import winreg
except ImportError:  # Windows dışı sistemlerde (test için)
    winreg = None

# Windows takvimindeki etkinlikler (isteğe bağlı: yoksa takvim sadece ay görünümü)
try:
    from winrt.windows.applicationmodel.appointments import AppointmentManager, AppointmentStoreAccessType

    HAS_APPOINTMENTS = True
except Exception:
    HAS_APPOINTMENTS = False

HOTKEY_ID = 0x4E54
HOTKEY_TEXT = "Ctrl+Alt+N"

# Tam ekran algılama ve kısayol için Windows API (sadece Windows'ta)
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
    _WS_CAPTION = 0x00C00000
    _GWL_STYLE = -16
    _MONITOR_DEFAULTTONEAREST = 2

    def foreground_is_fullscreen(own_hwnd: int) -> bool:
        """Önde duran pencere (kendimiz ve masaüstü hariç) tüm monitörü kaplıyor mu?"""
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd or hwnd == own_hwnd:
                return False
            cls = ctypes.create_unicode_buffer(256)
            _user32.GetClassNameW(hwnd, cls, 256)
            if cls.value in _SHELL_CLASSES:
                return False
            # Başlık çubuğu olan (normal, büyütülmüş) pencereler tam ekran sayılmaz
            style = _user32.GetWindowLongW(hwnd, _GWL_STYLE)
            if style & _WS_CAPTION == _WS_CAPTION:
                return False
            rect = wintypes.RECT()
            _user32.GetWindowRect(hwnd, ctypes.byref(rect))
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            monitor = _user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST)
            _user32.GetMonitorInfoW(monitor, ctypes.byref(info))
            m = info.rcMonitor
            return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom
        except Exception:
            return False

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    def foreground_under_notch(own_hwnd: int) -> bool:
        """Önde bir program penceresi var ve çentiğin bulunduğu yeri (ekranın üst ortası) kaplıyor mu?
        Masaüstü, görev çubuğu ve bu uygulamanın kendi pencereleri sayılmaz."""
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd or hwnd == own_hwnd or not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
                return False
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                return False  # kendi menülerimiz vb.
            cls = ctypes.create_unicode_buffer(256)
            _user32.GetClassNameW(hwnd, cls, 256)
            if cls.value in _SHELL_CLASSES:
                return False
            own_mon = _user32.MonitorFromWindow(own_hwnd, _MONITOR_DEFAULTTONEAREST)
            if _user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST) != own_mon:
                return False  # başka ekrandaki pencere
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            _user32.GetMonitorInfoW(own_mon, ctypes.byref(info))
            m = info.rcMonitor
            r = wintypes.RECT()
            _user32.GetWindowRect(hwnd, ctypes.byref(r))
            cx = (m.left + m.right) // 2
            return r.top <= m.top + 12 and r.left < cx < r.right and r.bottom > m.top + 60
        except Exception:
            return False

    def register_hotkey() -> bool:
        # MOD_ALT | MOD_CONTROL | MOD_NOREPEAT, VK_N
        return bool(_user32.RegisterHotKey(None, HOTKEY_ID, 0x0001 | 0x0002 | 0x4000, 0x4E))

    def unregister_hotkey():
        _user32.UnregisterHotKey(None, HOTKEY_ID)

else:

    def foreground_is_fullscreen(own_hwnd: int) -> bool:
        return False

    def foreground_under_notch(own_hwnd: int) -> bool:
        return False

    def register_hotkey() -> bool:
        return False

    def unregister_hotkey():
        pass


class HotkeyFilter(QAbstractNativeEventFilter):
    """WM_HOTKEY mesajını yakalar ve callback'i çağırır."""

    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, eventType, message):
        if sys.platform == "win32":
            try:
                if bytes(eventType) == b"windows_generic_MSG":
                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0312 and msg.wParam == HOTKEY_ID:
                        QTimer.singleShot(0, self.callback)
            except Exception:
                pass
        return False, 0


APP_NAME = "WindowsNotch"
COLLAPSED_SIZE = (180, 32)
TIMER_SIZE = (210, 32)
MUSIC_SIZE = (290, 32)
EXPANDED_SIZE = (500, 200)
ANIM_MS = 260
COLLAPSE_DELAY_MS = 350
HOVER_DELAY_MS = 90  # fare çentiğin üzerinden sadece geçiyorsa açılmasın
EAR = 8  # üst köşelerdeki içe kıvrık "kulak" genişliği (gerçek çentik görünümü)
# Pencere hep bu sabit boyutta durur; sadece içindeki siyah şekil büyüyüp küçülür.
# (Pencereyi her karede yeniden boyutlandırmak/taşımak Windows'ta takılma ve titreme yapıyordu.)
# Saydam pikseller tıklamayı alttaki pencereye geçirir, yani boş alan hiçbir şeyi engellemez.
WIN_W = EXPANDED_SIZE[0] + 2 * EAR + 48  # açık genişlik + kulaklar + yaylanma payı
WIN_H = EXPANDED_SIZE[1] + 16
MINI_W = 320  # kapalı yazı alanının sabit genişliği (ortalı)
NEUTRAL = QColor(235, 235, 240)  # kapak rengi yokken kullanılan renk
CLIP_MAX = 6  # sabitlenmemiş en fazla kaç öğe tutulsun
CLIP_IMAGE_MAX = 3
SHELF_MAX = 10  # rafta en fazla kaç dosya (fazlası yana kaydırılarak görülür)
CARD_W, CARD_H = 104, 112  # pano kartı
TILE_W, TILE_H = 84, 112  # raf kutucuğu
ART_SIZE = 92
TOAST_SIZES = {"notif": (420, 72), "osd": (300, 38), "info": (340, 38)}  # bildirim kartı boyutları
TIMER_PRESETS = [5, 10, 25, 45]

DAYS_TR = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
MONTHS_TR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def _running(anim) -> bool:
    """Animasyon şu an çalışıyor mu? (PySide6'da state() her zaman 'doğru' sayıldığı için açıkça karşılaştır.)"""
    return anim.state() == QAbstractAnimation.State.Running


def fmt_time(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


# --------------------------------------------------------------------------- #
# Medya arka ucu
# --------------------------------------------------------------------------- #
class MediaWorker(QThread):
    """Windows'un 'şu an çalıyor' bilgisini okur ve komut gönderir."""

    changed = Signal(str, str, bool, bool)  # başlık, sanatçı, çalıyor mu, oturum var mı
    art = Signal(bytes)  # albüm kapağı (boşsa yok)
    timeline = Signal(float, float)  # konum (sn), süre (sn; 0 = bilinmiyor)

    def __init__(self):
        super().__init__()
        self._loop = None
        self._manager = None
        self._running = True
        self._last_key = None
        self._art_tries = 0

    def run(self):
        if not HAS_WINRT:
            self.changed.emit("", "", False, False)
            return
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        except Exception:
            self.changed.emit("", "", False, False)

    async def _main(self):
        self._manager = await MediaManager.request_async()
        while self._running:
            try:
                await self._poll()
            except Exception:
                self.changed.emit("", "", False, False)
            await asyncio.sleep(1)

    async def _poll(self):
        session = self._manager.get_current_session()
        if session is None:
            self.changed.emit("", "", False, False)
            self.timeline.emit(0.0, 0.0)
            if self._last_key is not None:
                self._last_key = None
                self.art.emit(b"")
            return
        props = await session.try_get_media_properties_async()
        status = session.get_playback_info().playback_status
        playing = status == PlaybackStatus.PLAYING
        title, artist = props.title or "", props.artist or ""
        self.changed.emit(title, artist, playing, True)

        try:
            tl = session.get_timeline_properties()
            duration = (tl.end_time - tl.start_time).total_seconds()
            position = (tl.position - tl.start_time).total_seconds()
            self.timeline.emit(max(0.0, position), max(0.0, duration))
        except Exception:
            self.timeline.emit(0.0, 0.0)

        key = (title, artist)
        if key != self._last_key:
            data = await self._read_thumbnail(props)
            self._art_tries += 1
            if data or self._art_tries >= 4:  # kapak geç gelebilir, birkaç kez dene
                self._last_key = key
                self._art_tries = 0
                self.art.emit(data)

    async def _read_thumbnail(self, props) -> bytes:
        if not HAS_THUMB or props.thumbnail is None:
            return b""
        try:
            stream = await props.thumbnail.open_read_async()
            size = stream.size
            if not size or size > 8_000_000:
                return b""
            buf = Buffer(size)
            await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
            reader = DataReader.from_buffer(buf)
            data = bytearray(buf.length)
            reader.read_bytes(data)
            return bytes(data)
        except Exception:
            return b""

    def command(self, name: str):
        if self._loop and self._manager:
            asyncio.run_coroutine_threadsafe(self._run_command(name), self._loop)

    def seek(self, seconds: float):
        if self._loop and self._manager:
            asyncio.run_coroutine_threadsafe(self._run_command(f"seek:{seconds}"), self._loop)

    async def _run_command(self, name: str):
        session = self._manager.get_current_session()
        if session is None:
            return
        try:
            if name == "toggle":
                await session.try_toggle_play_pause_async()
            elif name == "next":
                await session.try_skip_next_async()
            elif name == "prev":
                await session.try_skip_previous_async()
            elif name.startswith("seek:"):
                await session.try_change_playback_position_async(int(float(name[5:]) * 10_000_000))
            # oynatıcı durumu biraz geç günceller: kısa aralıklarla tekrar bak
            for delay in (0.05, 0.25, 0.6):
                await asyncio.sleep(delay)
                await self._poll()
        except Exception:
            pass

    def stop(self):
        self._running = False
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: None)
        self.wait(1500)


# --------------------------------------------------------------------------- #
# Ses seviyesi
# --------------------------------------------------------------------------- #
class Volume:
    """Varsayılan hoparlörün ana ses seviyesi (0-100)."""

    def __init__(self):
        self.endpoint = None
        self.refresh()

    def refresh(self):
        """Varsayılan hoparlörü yeniden bağla (kulaklık takılınca vb. varsayılan cihaz değişebilir)."""
        if not HAS_AUDIO:
            return
        try:
            device = AudioUtilities.GetSpeakers()
            if hasattr(device, "EndpointVolume"):  # yeni pycaw sürümleri
                self.endpoint = device.EndpointVolume
            else:
                iface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                self.endpoint = cast(iface, POINTER(IAudioEndpointVolume))
        except Exception:
            self.endpoint = None

    @property
    def available(self) -> bool:
        return self.endpoint is not None

    def get(self):
        try:
            return int(round(self.endpoint.GetMasterVolumeLevelScalar() * 100))
        except Exception:
            self.refresh()
            return None

    def set(self, percent: int):
        try:
            self.endpoint.SetMasterVolumeLevelScalar(max(0.0, min(1.0, percent / 100.0)), None)
        except Exception:
            pass

    def is_muted(self) -> bool:
        try:
            return bool(self.endpoint.GetMute())
        except Exception:
            return False

    def set_muted(self, muted: bool):
        try:
            self.endpoint.SetMute(1 if muted else 0, None)
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #
def autostart_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.QueryValueEx(key, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool):
    if winreg is None:
        return
    path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if getattr(sys, "frozen", False):  # PyInstaller ile .exe yapıldıysa
                cmd = f'"{sys.executable}"'
            else:
                exe = sys.executable
                if exe.lower().endswith("python.exe"):
                    exe = exe[: -len("python.exe")] + "pythonw.exe"  # konsol penceresi açılmasın
                script = os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0] else __file__)
                cmd = f'"{exe}" "{script}"'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except OSError:
                pass


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#111111"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(6, 6, 52, 52), 14, 14)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(18, 14, 28, 9), 4.5, 4.5)
    p.end()
    return QIcon(pm)


def _dpr() -> float:
    scr = QGuiApplication.primaryScreen()
    return scr.devicePixelRatio() if scr else 1.0


def art_pixmap(image: QImage | None, size: int = ART_SIZE, radius: float = 16) -> QPixmap:
    """Albüm kapağını yuvarlak köşeli kareye çevirir; kapak yoksa nota işaretli yer tutucu çizer.
    Ekran ölçeğine göre (ör. %150) keskin çizilir."""
    dpr = _dpr()
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    p.setClipPath(path)
    if image is not None and not image.isNull():
        px = int(size * dpr)
        scaled = QPixmap.fromImage(image).scaled(
            px, px, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
        )
        scaled.setDevicePixelRatio(dpr)
        sw, sh = scaled.width() / dpr, scaled.height() / dpr
        p.drawPixmap(QPointF((size - sw) / 2, (size - sh) / 2), scaled)
    else:
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0, QColor(58, 58, 66))
        grad.setColorAt(1, QColor(26, 26, 30))
        p.fillRect(QRectF(0, 0, size, size), grad)
        p.setPen(QColor(255, 255, 255, 120))
        p.setFont(QFont("Segoe UI Symbol", max(7, int(size * 0.3))))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "♪")
    p.end()
    return pm


def extract_accent(image: QImage | None) -> QColor | None:
    """Kapağın baskın canlı rengini bulur (gri/siyah/beyaz kapaklarda None döner).
    Renk, siyah zemin üzerinde okunaklı olacak şekilde aydınlatılır."""
    if image is None or image.isNull():
        return None
    small = image.scaled(24, 24, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    bins = {}
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            h, sat, val = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
            if h < 0 or sat < 0.25 or val < 0.2:
                continue
            w = sat * sat * val
            acc = bins.setdefault(int(h * 16) % 16, [0.0, 0.0, 0.0, 0.0])
            acc[0] += w
            acc[1] += c.redF() * w
            acc[2] += c.greenF() * w
            acc[3] += c.blueF() * w
    if not bins:
        return None
    best = max(bins.values(), key=lambda a: a[0])
    if best[0] < 4.0:  # renkli piksel çok az: kapak aslında gri tonlu
        return None
    col = QColor.fromRgbF(best[1] / best[0], best[2] / best[0], best[3] / best[0])
    return QColor.fromHslF(
        max(0.0, col.hslHueF()), max(0.55, min(0.9, col.hslSaturationF())), max(0.6, min(0.72, col.lightnessF()))
    )


# Windows'un kendi simge yazı tipi (Win11: Segoe Fluent Icons, Win10: Segoe MDL2 Assets).
# Yoksa düz Unicode simgelere düşer.
_ICON_GLYPHS = {
    "play": ("", "▶"),
    "pause": ("", "⏸"),
    "prev": ("", "⏮"),
    "next": ("", "⏭"),
    "back": ("", "←"),
    "home": ("", "⌂"),
    "pin": ("", "📌"),
    "check": ("", "✓"),
    "drop": ("", "⬇"),
    "vol0": ("", "🔈"),
    "vol1": ("", "🔈"),
    "vol2": ("", "🔉"),
    "vol3": ("", "🔊"),
    "mute": ("", "🔇"),
    "clip": ("", "📋"),
    "shelf": ("", "🗂"),
    "cal": ("\ue787", "📅"),
    "timer": ("", "⏱"),
}
_icon_family = None


def icon_family() -> str:
    global _icon_family
    if _icon_family is None:
        from PySide6.QtGui import QFontDatabase

        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _icon_family


def glyph(name: str) -> str:
    fluent, fallback = _ICON_GLYPHS[name]
    return fluent if icon_family() else fallback


def icon_font(size: int) -> QFont:
    fam = icon_family()
    if fam:
        f = QFont(fam)
        f.setPixelSize(size)
        return f
    return QFont("Segoe UI Symbol", max(8, int(size * 0.75)))


def control_button(text: str, size: int = 34, glyph_px: int = 16) -> QPushButton:
    b = QPushButton(glyph(text) if text in _ICON_GLYPHS else text)
    b.setFixedSize(size, size)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFont(icon_font(glyph_px) if text in _ICON_GLYPHS else QFont("Segoe UI Symbol", 13))
    b.setStyleSheet(
        """
        QPushButton { color: white; background: transparent; border: none; border-radius: %dpx; }
        QPushButton:hover { background: rgba(255,255,255,0.14); }
        QPushButton:pressed { background: rgba(255,255,255,0.24); }
        QPushButton:disabled { color: rgba(255,255,255,0.3); }
        """
        % (size // 2)
    )
    return b


TEXT_BUTTON_STYLE = """
QPushButton { color: rgba(255,255,255,0.86); background: rgba(255,255,255,0.06);
              border: none; border-radius: 10px; padding: 3px 12px; text-align: %s; }
QPushButton:hover { background: rgba(255,255,255,0.13); }
QPushButton:pressed { background: rgba(255,255,255,0.22); }
"""


class RBButton(QPushButton):
    """Sağ tıklamayı da bildiren düğme (pano sabitleme, raftan kaldırma için)."""

    rightClicked = Signal()

    def __init__(self, *args):
        super().__init__(*args)
        # Sağ tık çentiğin "Çıkış" menüsüne de gitmesin
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)


def text_button(text: str, align: str = "left", cls=RBButton) -> QPushButton:
    b = cls(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFont(QFont("Segoe UI", 9))
    b.setStyleSheet(TEXT_BUTTON_STYLE % align)
    return b


class RoundBar(QWidget):
    """Yuvarlak uçlu çubuk (ses ve ilerleme için). Fareyle üzerine gelince kalınlaşır.
    Tıklama, sürükleme, fare tekerleği ve ok tuşlarıyla ayarlanır."""

    userChanged = Signal(int)  # sadece kullanıcı değiştirince
    released = Signal(int)  # sürükleme/tıklama bitince

    def __init__(self, maximum=100, base=8.0, extra=6.0, height=24, wheel_step=4):
        super().__init__()
        self._max = maximum
        self._base = base
        self._extra = extra
        self._wheel_step = wheel_step
        self._value = 0
        self._muted = False
        self._dragging = False
        self._hover = 0.0
        self._color = QColor(NEUTRAL)
        self.setFixedHeight(height)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.valueChanged.connect(self._on_hover_anim)

    def value(self) -> int:
        return self._value

    def isSliderDown(self) -> bool:
        return self._dragging

    def setColor(self, c: QColor):
        self._color = QColor(c)
        self.update()

    def setMuted(self, muted: bool):
        self._muted = muted
        self.update()

    def setValue(self, v: int):
        """Programdan ayarlama: sinyal göndermez."""
        v = max(0, min(self._max, int(v)))
        if v != self._value:
            self._value = v
            self.update()

    def _user_set(self, v: int):
        v = max(0, min(self._max, int(v)))
        if v != self._value:
            self._value = v
            self.update()
            self.userChanged.emit(v)

    def _on_hover_anim(self, val):
        self._hover = float(val)
        self.update()

    def _animate_hover(self, target: float):
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, _e):
        self._animate_hover(1.0)

    def leaveEvent(self, _e):
        if not self._dragging:
            self._animate_hover(0.0)

    def _from_x(self, x: float):
        if self.width() > 0:
            self._user_set(round(x / self.width() * self._max))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._dragging = True
            self._from_x(e.position().x())

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._from_x(e.position().x())

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            self.released.emit(self._value)
            if not self.underMouse():
                self._animate_hover(0.0)

    def wheelEvent(self, e):
        if self.isEnabled():
            self._user_set(self._value + int(e.angleDelta().y() / 120 * self._wheel_step))
            self.released.emit(self._value)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.4)
        h = self._base + self._extra * self._hover
        y = (self.height() - h) / 2.0
        r = h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 48))
        p.drawRoundedRect(QRectF(0, y, self.width(), h), r, r)
        if self._value > 0:
            w = max(h, self.width() * self._value / self._max)
            grad = QLinearGradient(0, 0, self.width(), 0)
            if self._muted:
                grad.setColorAt(0, QColor(140, 140, 140))
                grad.setColorAt(1, QColor(170, 170, 170))
            else:
                grad.setColorAt(0, self._color.darker(118))
                grad.setColorAt(1, self._color.lighter(112))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(0, y, w, h), r, r)


class Theme:
    """O anki kapak rengi (kartlar ve vurgular buradan okur)."""

    accent = QColor(NEUTRAL)


def time_ago(t: float) -> str:
    d = max(0, int(time.time() - t))
    if d < 60:
        return "şimdi"
    if d < 3600:
        return f"{d // 60} dk önce"
    return f"{d // 3600} sa önce"


def wrap_text(text: str, fm: QFontMetrics, width: int, max_lines: int) -> list:
    """Metni kelime kelime satırlara böler; sığmayan son satır '…' ile biter."""
    words = text.split()
    lines, cur, i = [], "", 0
    while i < len(words) and len(lines) < max_lines:
        test = (cur + " " + words[i]).strip()
        if not cur or fm.horizontalAdvance(test) <= width:
            cur = test
            i += 1
        else:
            lines.append(cur)
            cur = ""
    if cur and len(lines) < max_lines:
        lines.append(cur)
    out = [fm.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines]
    if i < len(words) and out:
        out[-1] = fm.elidedText(lines[-1] + " " + " ".join(words[i : i + 4]), Qt.TextElideMode.ElideRight, width)
    return out


class Tile(QWidget):
    """Üzerine gelince parlayan, basınca hafifçe küçülen kart tabanı."""

    clicked = Signal()
    rightClicked = Signal()

    def __init__(self, w: int, h: int):
        super().__init__()
        self.setFixedSize(w, h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self._hover = 0.0
        self._pressed = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.valueChanged.connect(self._on_hover)

    def _on_hover(self, v):
        self._hover = float(v)
        self.update()

    def _animate(self, target: float):
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def enterEvent(self, _e):
        self._animate(1.0)

    def leaveEvent(self, _e):
        self._pressed = False
        self._animate(0.0)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit()
        elif e.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()

    def mouseReleaseEvent(self, e):
        if self._pressed and e.button() == Qt.MouseButton.LeftButton:
            self._pressed = False
            self.update()
            if self.rect().contains(e.position().toPoint()):
                self.clicked.emit()

    def _begin(self) -> QPainter:
        """Ortak çizim: basılıyken hafif küçült."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._pressed:
            c = QPointF(self.width() / 2, self.height() / 2)
            p.translate(c)
            p.scale(0.96, 0.96)
            p.translate(-c)
        return p

    def _card_path(self, radius: float = 14) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), radius, radius)
        return path


class ClipCard(Tile):
    """Pano öğesi: resimse küçük önizleme, metinse ilk satırlar."""

    def __init__(self, item: dict, copied: bool):
        super().__init__(CARD_W, CARD_H)
        self.item = item
        self.copied = copied
        self.setToolTip(item["data"][:300] if item["kind"] == "text" else "")
        self._title_font = QFont("Segoe UI", 9)
        self._cap_font = QFont("Segoe UI", 7)
        if item["kind"] == "image" and "thumb" not in item:
            dpr = _dpr()
            img = item["data"].scaled(
                int(CARD_W * dpr), int(CARD_H * dpr),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation,
            )
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            item["thumb"] = pm

    def paintEvent(self, _e):
        p = self._begin()
        path = self._card_path()
        w, h = self.width(), self.height()
        it = self.item
        p.save()
        p.setClipPath(path)
        if it["kind"] == "image":
            pm = it["thumb"]
            pw, ph = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.drawPixmap(QPointF((w - pw) / 2, (h - ph) / 2), pm)
            shade = QLinearGradient(0, h * 0.45, 0, h)
            shade.setColorAt(0, QColor(0, 0, 0, 0))
            shade.setColorAt(1, QColor(0, 0, 0, 200))
            p.fillRect(QRectF(0, 0, w, h), shade)
            if self._hover > 0:
                p.fillRect(QRectF(0, 0, w, h), QColor(255, 255, 255, int(22 * self._hover)))
            caption = f"{it['data'].width()}×{it['data'].height()}"
            cap_color = QColor(255, 255, 255, 210)
        else:
            p.fillRect(QRectF(0, 0, w, h), QColor(255, 255, 255, int(16 + 16 * self._hover)))
            p.setFont(self._title_font)
            p.setPen(QColor(255, 255, 255, 228))
            fm = QFontMetrics(self._title_font)
            y = 10 + fm.ascent()
            for line in wrap_text(it["data"], fm, w - (44 if it["pinned"] else 20), 4):
                p.drawText(QPointF(10, y), line)
                y += fm.height()
            caption = time_ago(it.get("time", time.time()))
            cap_color = QColor(255, 255, 255, 105)
        p.restore()
        # alt yazı
        p.setFont(self._cap_font)
        p.setPen(cap_color)
        p.drawText(QRectF(10, h - 20, w - 20, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)
        # kenar çizgisi
        p.setPen(QPen(QColor(255, 255, 255, int(14 + 40 * self._hover)), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        # sabitlenmiş rozeti
        if it["pinned"]:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawEllipse(QRectF(w - 26, 6, 20, 20))
            p.setFont(icon_font(11))
            p.setPen(Theme.accent)
            p.drawText(QRectF(w - 26, 6, 20, 20), Qt.AlignmentFlag.AlignCenter, glyph("pin"))
        # kopyalandı geri bildirimi
        if self.copied:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 175))
            p.drawPath(path)
            p.setPen(Theme.accent)
            p.setFont(icon_font(22))
            p.drawText(QRectF(0, h / 2 - 26, w, 28), Qt.AlignmentFlag.AlignCenter, glyph("check"))
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            p.setPen(QColor(255, 255, 255, 230))
            p.drawText(QRectF(0, h / 2 + 4, w, 18), Qt.AlignmentFlag.AlignCenter, "Kopyalandı")


_icon_provider = None
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


def file_pixmap(path: str, size: int = 44) -> QPixmap:
    """Dosyanın Windows simgesi; resim dosyalarında küçük önizleme."""
    global _icon_provider
    dpr = _dpr()
    if os.path.splitext(path)[1].lower() in _IMAGE_EXT:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
            k = size * dpr / max(sz.width(), sz.height())
            reader.setScaledSize(sz * k)
            img = reader.read()
            if not img.isNull():
                pm = QPixmap(int(size * dpr), int(size * dpr))
                pm.setDevicePixelRatio(dpr)
                pm.fill(Qt.GlobalColor.transparent)
                p = QPainter(pm)
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                iw, ih = img.width() / dpr, img.height() / dpr
                r = QRectF((size - iw) / 2, (size - ih) / 2, iw, ih)
                clip = QPainterPath()
                clip.addRoundedRect(r, 6, 6)
                p.setClipPath(clip)
                p.drawImage(r, img)
                p.end()
                return pm
    if _icon_provider is None:
        from PySide6.QtCore import QFileInfo

        _icon_provider = (QFileIconProvider(), QFileInfo)
    provider, QFileInfo = _icon_provider
    return provider.icon(QFileInfo(path)).pixmap(QSize(size, size), dpr)


class ShelfTile(Tile):
    """Raftaki dosya: tıkla = aç, sürükle = başka yere bırak, sağ tık = raftan kaldır."""

    dragStarted = Signal(bool)

    def __init__(self, path: str):
        super().__init__(TILE_W, TILE_H)
        self.path = path
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(path)
        self._pm = file_pixmap(path, 44)
        self._name = os.path.basename(path) or path
        self._font = QFont("Segoe UI", 8)
        self._press_pos = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (
            self._press_pos is not None
            and e.buttons() & Qt.MouseButton.LeftButton
            and (e.position().toPoint() - self._press_pos).manhattanLength() > QApplication.startDragDistance()
        ):
            self._press_pos = None
            self._pressed = False
            self.update()
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(self.path)])
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(self._pm)
            drag.setHotSpot(QPoint(22, 22))
            self.dragStarted.emit(True)
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
            self.dragStarted.emit(False)

    def mouseReleaseEvent(self, e):
        self._press_pos = None
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        p = self._begin()
        w = self.width()
        path = self._card_path()
        p.fillPath(path, QColor(255, 255, 255, int(10 + 22 * self._hover)))
        if self._hover > 0:
            p.setPen(QPen(QColor(255, 255, 255, int(40 * self._hover)), 1))
            p.drawPath(path)
        # simge (üzerine gelince hafifçe yukarı kalkar)
        lift = 2.0 * self._hover
        p.drawPixmap(QPointF((w - 44) / 2, 14 - lift), self._pm)
        # ad: en fazla 2 satır, ortalı
        p.setFont(self._font)
        p.setPen(QColor(255, 255, 255, 220))
        fm = QFontMetrics(self._font)
        lines = self._wrap_name(fm, w - 12)
        y = 66 + fm.ascent()
        for line in lines:
            p.drawText(QRectF(6, y - fm.ascent(), w - 12, fm.height()), Qt.AlignmentFlag.AlignHCenter, line)
            y += fm.height()

    def _wrap_name(self, fm: QFontMetrics, width: int) -> list:
        name = self._name
        if fm.horizontalAdvance(name) <= width:
            return [name]
        # karakter karakter iki satıra böl, ikinci satırı ortadan kısalt (uzantı görünsün)
        cut = len(name)
        while cut > 1 and fm.horizontalAdvance(name[:cut]) > width:
            cut -= 1
        space = name.rfind(" ", 0, cut + 1)
        if space > cut // 2:  # mümkünse kelime arasından böl
            cut = space + 1
        return [name[:cut].rstrip(), fm.elidedText(name[cut:], Qt.TextElideMode.ElideMiddle, width)]


class CardStrip(QWidget):
    """Kartları yan yana dizer; sığmayanlar fare tekerleğiyle yumuşakça kaydırılır."""

    def __init__(self, gap: int = 8):
        super().__init__()
        self._gap = gap
        self._cards = []
        self._offset = 0.0
        self.active = False  # dosya sürüklenirken vurgulu kenar
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def set_cards(self, cards):
        for c in self._cards:
            c.hide()
            c.deleteLater()
        self._cards = list(cards)
        for c in self._cards:
            c.setParent(self)
            c.show()
        self._offset = max(0.0, min(self._offset, self._max_offset()))
        self._relayout()

    def _total(self) -> int:
        return sum(c.width() for c in self._cards) + self._gap * max(0, len(self._cards) - 1)

    def _max_offset(self) -> float:
        return float(max(0, self._total() - self.width()))

    def _relayout(self):
        x = -self._offset
        for c in self._cards:
            c.move(int(round(x)), (self.height() - c.height()) // 2)
            x += c.width() + self._gap
        self.update()

    def _on_anim(self, v):
        self._offset = float(v)
        self._relayout()

    def resizeEvent(self, _e):
        self._offset = max(0.0, min(self._offset, self._max_offset()))
        self._relayout()

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if not d or self._max_offset() <= 0:
            return
        start = self._anim.endValue() if _running(self._anim) else self._offset
        target = max(0.0, min(self._max_offset(), float(start) - d / 120 * (CARD_W + self._gap)))
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def paintEvent(self, _e):
        if not self.active:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(Theme.accent, 1.5, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5), 14, 14)


class EmptyState(QWidget):
    """Boş sayfa: simge + açıklama. drop=True ise kesik çizgili bırakma alanı gibi görünür."""

    def __init__(self, icon: str, text: str, drop: bool = False):
        super().__init__()
        self._icon, self._text, self._drop = glyph(icon), text, drop
        self.active = False

    def set_active(self, on: bool):
        if on != self.active:
            self.active = on
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        col = QColor(Theme.accent) if self.active else QColor(255, 255, 255, 70)
        if self._drop:
            if self.active:
                fill = QColor(Theme.accent)
                fill.setAlpha(28)
                p.setBrush(fill)
            else:
                p.setBrush(QColor(255, 255, 255, 8))
            p.setPen(QPen(col, 1.5, Qt.PenStyle.DashLine))
            p.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), 16, 16)
        p.setPen(col if self.active else QColor(255, 255, 255, 110))
        p.setFont(icon_font(22))
        p.drawText(QRectF(0, h / 2 - 30, w, 30), Qt.AlignmentFlag.AlignCenter, self._icon)
        p.setFont(QFont("Segoe UI", 9))
        p.setPen(QColor(255, 255, 255, 200 if self.active else 120))
        p.drawText(QRectF(10, h / 2 + 4, w - 20, 36), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._text)


class MediaButton(QPushButton):
    """Kendisi çizilen medya düğmesi (önceki / oynat-duraklat / sonraki).
    Dolu simgeler, üzerine gelince yumuşak daire, basınca küçülme, oynat↔duraklat geçiş animasyonu."""

    def __init__(self, kind: str, size: int, icon: float):
        super().__init__()
        self.kind, self._icon = kind, icon
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = self._press = 0.0
        self._t = 0.0  # 0 = oynat simgesi, 1 = duraklat simgesi
        self._playing = False
        self._anims = {}
        for name, ms in (("_hover", 150), ("_press", 110), ("_t", 260)):
            a = QVariantAnimation(self)
            a.setDuration(ms)
            a.setEasingCurve(QEasingCurve.Type.OutCubic)
            a.valueChanged.connect(lambda v, n=name: self._set(n, v))
            self._anims[name] = a

    def _set(self, name, v):
        setattr(self, name, float(v))
        self.update()

    def _go(self, name, target):
        a = self._anims[name]
        a.stop()
        a.setStartValue(getattr(self, name))
        a.setEndValue(float(target))
        a.start()

    def setPlaying(self, playing: bool):
        if playing != self._playing:
            self._playing = playing
            self._go("_t", 1.0 if playing else 0.0)

    def isPlaying(self) -> bool:
        return self._playing

    def enterEvent(self, e):
        self._go("_hover", 1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._go("_hover", 0.0)
        self._go("_press", 0.0)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._go("_press", 1.0)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._go("_press", 0.0)
        super().mouseReleaseEvent(e)

    @staticmethod
    def _triangle(cx, cy, w, h, left=False) -> QPainterPath:
        path = QPainterPath()
        if left:
            path.moveTo(cx + w / 2, cy - h / 2)
            path.lineTo(cx - w / 2, cy)
            path.lineTo(cx + w / 2, cy + h / 2)
        else:
            path.moveTo(cx - w / 2, cy - h / 2)
            path.lineTo(cx + w / 2, cy)
            path.lineTo(cx - w / 2, cy + h / 2)
        path.closeSubpath()
        return path

    def _fill_round(self, p: QPainter, path: QPainterPath, k: float):
        """Dolu çiz, köşeleri yuvarlat (aynı renkte kalın, yuvarlak birleşimli kenar)."""
        pen = QPen(QColor(255, 255, 255), k * 0.16)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QColor(255, 255, 255))
        p.drawPath(path)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if not self.isEnabled():
            p.setOpacity(0.32)
        # üzerine gelince yumuşak daire
        bg = 0.10 * self._hover + 0.08 * self._press
        if bg > 0.002:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, int(255 * bg)))
            p.drawEllipse(QRectF(0, 0, w, h))
        p.translate(w / 2, h / 2)
        s = 1.0 - 0.12 * self._press
        p.scale(s, s)
        k = self._icon
        if self.kind == "play":
            t = self._t
            if t < 0.999:  # oynat üçgeni (optik olarak biraz sağa)
                p.save()
                p.setOpacity(p.opacity() * (1 - t))
                p.scale(1 - 0.45 * t, 1 - 0.45 * t)
                self._fill_round(p, self._triangle(k * 0.08, 0, k * 0.82, k * 0.94), k)
                p.restore()
            if t > 0.001:  # duraklat çubukları
                p.save()
                p.setOpacity(p.opacity() * t)
                sc = 0.55 + 0.45 * t
                p.scale(sc, sc)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255))
                bw, bh = k * 0.3, k * 0.95
                for x in (-k * 0.2, k * 0.2):
                    p.drawRoundedRect(QRectF(x - bw / 2, -bh / 2, bw, bh), bw * 0.3, bw * 0.3)
                p.restore()
        else:
            left = self.kind == "prev"
            tw, th = k * 0.52, k * 0.62
            for dx in (-tw / 2, tw / 2):
                self._fill_round(p, self._triangle(dx, 0, tw, th, left), k)


class AlbumArt(QWidget):
    """Albüm kapağı: şarkı değişince eski kapaktan yenisine yumuşak geçiş yapar."""

    def __init__(self, size: int = ART_SIZE, radius: float = 16):
        super().__init__()
        self._size, self._radius = size, radius
        self.setFixedSize(size, size)
        self._cur = art_pixmap(None, size, radius)
        self._old = None
        self._t = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(420)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_anim)

    def set_image(self, image):
        self._old = self._cur
        self._cur = art_pixmap(image, self._size, self._radius)
        self._anim.stop()
        self._anim.start()

    def _on_anim(self, v):
        self._t = float(v)
        if self._t >= 1.0:
            self._old = None
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._old is not None and self._t < 1.0:
            p.drawPixmap(0, 0, self._old)
            p.setOpacity(self._t)
        # yeni kapak hafifçe büyüyerek gelsin
        s = 0.94 + 0.06 * self._t if self._old is not None else 1.0
        off = self._size * (1 - s) / 2
        p.drawPixmap(QRectF(off, off, self._size * s, self._size * s), self._cur, QRectF(self._cur.rect()))


class ElideLabel(QWidget):
    """Sığmayan metni '...' ile kısaltan, düzeni genişletmeyen etiket."""

    def __init__(self, text="", size=10, color=QColor(255, 255, 255), weight=QFont.Weight.Normal):
        super().__init__()
        self._text = text
        self._font = QFont("Segoe UI", size, weight)
        self._color = QColor(color)
        fm = QFontMetrics(self._font)
        self.setFixedHeight(fm.height() + 2)
        self.setMinimumWidth(10)

    def text(self) -> str:
        return self._text

    def setText(self, t: str):
        if t != self._text:
            self._text = t
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self._font)
        p.setPen(self._color)
        txt = QFontMetrics(self._font).elidedText(self._text, Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)


class TabBar(QWidget):
    """Üst çubuktaki simge sekmeleri; seçili sekmenin arka planı kayarak geçer."""

    selected = Signal(int)
    CELL_W, CELL_H, GAP = 32, 26, 4

    def __init__(self, names, tips):
        super().__init__()
        self._glyphs = [glyph(n) for n in names]
        self._tips = tips
        self._cur = 0
        self._x = 0.0  # vurgunun konumu (sekme indeksi cinsinden, ondalıklı)
        self._hover = -1
        self._font = icon_font(14) if icon_family() else QFont("Segoe UI Emoji", 10)
        n = len(names)
        self.setFixedSize(n * self.CELL_W + (n - 1) * self.GAP, self.CELL_H)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def set_current(self, i: int):
        if i == self._cur:
            return
        self._cur = i
        self._anim.stop()
        self._anim.setStartValue(self._x)
        self._anim.setEndValue(float(i))
        self._anim.start()
        self.update()

    def _on_anim(self, v):
        self._x = float(v)
        self.update()

    def _index_at(self, x: float) -> int:
        i = int(x // (self.CELL_W + self.GAP))
        return i if 0 <= i < len(self._glyphs) else -1

    def mousePressEvent(self, e):
        i = self._index_at(e.position().x())
        if e.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.selected.emit(i)

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        if i != self._hover:
            self._hover = i
            self.setToolTip(self._tips[i] if i >= 0 else "")
            self.update()

    def leaveEvent(self, _e):
        self._hover = -1
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        step = self.CELL_W + self.GAP
        r = self.CELL_H / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        if self._hover >= 0 and self._hover != self._cur:
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawRoundedRect(QRectF(self._hover * step, 0, self.CELL_W, self.CELL_H), r, r)
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawRoundedRect(QRectF(self._x * step, 0, self.CELL_W, self.CELL_H), r, r)
        p.setFont(self._font)
        for i, g in enumerate(self._glyphs):
            # seçiliye yaklaştıkça parlaklaşsın
            near = max(0.0, 1.0 - abs(self._x - i))
            p.setPen(QColor(255, 255, 255, int(120 + 135 * near)))
            p.drawText(QRectF(i * step, 0, self.CELL_W, self.CELL_H), Qt.AlignmentFlag.AlignCenter, g)


class ToastWidget(QWidget):
    """Çentikte kısa süre beliren kart: bildirim, ses göstergesi, kulaklık / şarj uyarısı."""

    def __init__(self, notch):
        super().__init__(notch)
        self.notch = notch
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.alpha = 0.0
        self.data = None
        self.title_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self.body_font = QFont("Segoe UI", 9)
        self.small_font = QFont("Segoe UI", 8)

    def paintEvent(self, _e):
        d = self.data
        if not d or self.alpha <= 0.01:
            return
        bw, h = self.notch._body
        left = WIN_W / 2.0 - bw / 2.0
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(self.alpha)
        p.setClipRect(QRectF(left, 0, bw, h))
        kind = d["kind"]
        if kind == "notif":
            icon = d.get("icon")
            ir = QRectF(left + 18, (h - 40) / 2 + 2, 40, 40)
            if icon is not None:
                p.drawImage(ir, icon)
            else:
                path = QPainterPath()
                path.addRoundedRect(ir, 10, 10)
                p.fillPath(path, QColor(80, 130, 255))
                p.setFont(icon_font(18))
                p.setPen(QColor("white"))
                p.drawText(ir, Qt.AlignmentFlag.AlignCenter, "\ue7e7")
            x = ir.right() + 12
            w = left + bw - x - 18
            p.setFont(self.small_font)
            p.setPen(QColor(255, 255, 255, 140))
            p.drawText(QRectF(x, 10, w - 40, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, d.get("app", ""))
            p.drawText(QRectF(x, 10, w, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "şimdi")
            fm_t, fm_b = QFontMetrics(self.title_font), QFontMetrics(self.body_font)
            p.setFont(self.title_font)
            p.setPen(QColor("white"))
            p.drawText(QRectF(x, 25, w, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm_t.elidedText(d.get("title", ""), Qt.TextElideMode.ElideRight, int(w)))
            p.setFont(self.body_font)
            p.setPen(QColor(255, 255, 255, 190))
            p.drawText(QRectF(x, 45, w, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm_b.elidedText(d.get("body", ""), Qt.TextElideMode.ElideRight, int(w)))
        elif kind == "osd":
            value, muted = d.get("value", 0), d.get("muted", False)
            g = "vol0" if muted or value == 0 else ("vol1" if value < 34 else ("vol2" if value < 67 else "vol3"))
            p.setFont(icon_font(14))
            p.setPen(QColor("white"))
            p.drawText(QRectF(left + 14, 0, 28, h), Qt.AlignmentFlag.AlignCenter, glyph(g))
            tr = QRectF(left + 52, h / 2 - 2.5, bw - 52 - 54, 5)
            path = QPainterPath()
            path.addRoundedRect(tr, 2.5, 2.5)
            p.fillPath(path, QColor(255, 255, 255, 50))
            fill = QRectF(tr.x(), tr.y(), tr.width() * max(0.0, min(1.0, value / 100.0)), tr.height())
            fp = QPainterPath()
            fp.addRoundedRect(fill, 2.5, 2.5)
            accent = self.notch.accent if self.notch._has_accent else QColor(255, 255, 255)
            p.fillPath(fp, QColor(150, 150, 160) if muted else accent)
            p.setFont(self.title_font)
            p.drawText(QRectF(tr.right() + 6, 0, 40, h), Qt.AlignmentFlag.AlignCenter, "—" if muted else str(int(value)))
        else:  # info
            p.setFont(icon_font(13))
            p.setPen(QColor(120, 220, 140) if d.get("good", True) else QColor(255, 180, 90))
            p.drawText(QRectF(left + 14, 0, 28, h), Qt.AlignmentFlag.AlignCenter, d.get("glyph", "\ue946"))
            p.setFont(self.title_font)
            p.setPen(QColor("white"))
            fm = QFontMetrics(self.title_font)
            p.drawText(QRectF(left + 48, 0, bw - 64, h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(d.get("text", ""), Qt.TextElideMode.ElideRight, int(bw - 64)))


class MiniWidget(QWidget):
    """Kapalı çentiğin içi: saat, ya da dalga animasyonu + kayan şarkı adı, ya da sayaç."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.mode = "clock"
        self.text = ""
        self._font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self._offset = 0.0
        self._pause = 0
        self._bars = [0.3, 0.5, 0.4, 0.6]  # dalga çubuklarının şu anki yüksekliği (0-1)
        self._targets = list(self._bars)
        self._fade = 1.0  # içerik değişince yumuşak geçiş
        self._alpha = 1.0  # çentik açılırken/kapanırken genel opaklık
        self.body_w = float(COLLAPSED_SIZE[0])
        self._art = None  # küçük kapak resmi
        self._accent = QColor(NEUTRAL)
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._step)

    def set_content(self, mode: str, text: str):
        if mode != self.mode or text != self.text:
            if mode != self.mode or (mode == "music" and text != self.text):
                self._offset = 0.0
                self._pause = 45
                self._fade = 0.0  # yeni içerik belirerek gelsin
            self.mode, self.text = mode, text
            self.update()
        self._sync_timer()

    def _sync_timer(self):
        animating = self.mode == "music" or self._fade < 1.0
        if animating and self.isVisible():
            if not self._timer.isActive():
                self._timer.start(16)  # ~60 fps
        else:
            self._timer.stop()

    def set_alpha(self, a: float):
        a = max(0.0, min(1.0, a))
        if a != self._alpha:
            self._alpha = a
            self.setVisible(a > 0.0)
            self.update()

    def showEvent(self, e):
        self._sync_timer()

    def hideEvent(self, e):
        self._timer.stop()

    def set_art(self, pm):
        self._art = pm
        self.update()

    def set_accent(self, c: QColor):
        self._accent = QColor(c)
        if self.mode == "music":
            self.update()

    def set_body_width(self, w: float):
        """Pencere sabit genişlikte; görünen siyah gövdenin genişliği ayrı tutulur (ortalı)."""
        if w != self.body_w:
            self.body_w = w
            self.update()

    def _left(self) -> float:
        return (self.width() - self.body_w) / 2.0

    def _area(self):
        return self._left() + 38, max(10.0, self.body_w - 38 - 38)

    def _step(self):
        if self._fade < 1.0:
            self._fade = min(1.0, self._fade + 0.08)
        if self.mode == "music":
            # her çubuk rastgele hedefe doğru yumuşakça gider: canlı bir ekolayzer hissi
            for i in range(len(self._bars)):
                if abs(self._bars[i] - self._targets[i]) < 0.05 or random.random() < 0.04:
                    self._targets[i] = random.uniform(0.15, 1.0)
                self._bars[i] += (self._targets[i] - self._bars[i]) * 0.22
            tw = QFontMetrics(self._font).horizontalAdvance(self.text)
            if tw > self._area()[1]:
                if self._pause > 0:
                    self._pause -= 1
                else:
                    self._offset += 0.55
                    if self._offset >= tw + 40:
                        self._offset = 0.0
                        self._pause = 60
        else:
            self._sync_timer()
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setOpacity((0.25 + 0.75 * self._fade) * self._alpha)
        p.setFont(self._font)
        p.setPen(QColor("white"))
        h = self.height()
        if self.mode != "music":
            dy = (1.0 - self._fade) * 4  # hafifçe aşağıdan yukarı kayarak gelsin
            p.drawText(QRectF(self._left(), dy, self.body_w, h), Qt.AlignmentFlag.AlignCenter, self.text)
            return
        left = self._left()
        # solda küçük kapak
        if self._art is not None:
            p.drawPixmap(QPointF(left + 10, (h - 20) / 2), self._art)
        # sağda kapak rengiyle ekolayzer
        p.setPen(Qt.PenStyle.NoPen)
        grad = QLinearGradient(0, h / 2 - 7, 0, h / 2 + 7)
        grad.setColorAt(0, self._accent.lighter(115))
        grad.setColorAt(1, self._accent.darker(125))
        p.setBrush(grad)
        bx = left + self.body_w - 12 - 18
        for i, level in enumerate(self._bars):
            bar_h = 3 + 11 * level
            p.drawRoundedRect(QRectF(bx + i * 5, (h - bar_h) / 2, 3, bar_h), 1.5, 1.5)
        # kayan yazı
        p.setPen(QColor("white"))
        x0, avail = self._area()
        fm = QFontMetrics(self._font)
        tw = fm.horizontalAdvance(self.text)
        base_y = (h + fm.ascent() - fm.descent()) / 2
        p.setClipRect(QRectF(x0, 0, avail, h))
        if tw <= avail:
            p.drawText(QPointF(x0 + (avail - tw) / 2, base_y), self.text)
        else:
            x = x0 - self._offset
            p.drawText(QPointF(x, base_y), self.text)
            p.drawText(QPointF(x + tw + 40, base_y), self.text)


def fetch_events(days: int = 45) -> list:
    """Windows takvimindeki etkinlikler (bugünden itibaren): [(başlangıç, bitiş, başlık, tüm gün mü, yer), ...]"""
    if not HAS_APPOINTMENTS:
        return []
    from datetime import timezone

    async def go():
        store = await AppointmentManager.request_store_async(AppointmentStoreAccessType.ALL_CALENDARS_READ_ONLY)
        if store is None:
            return []
        start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        items = await store.find_appointments_async(start, timedelta(days=days + 1))
        out = []
        for a in list(items):
            try:
                st = a.start_time.astimezone()  # yerel saat
                en = st + a.duration
                out.append((st.replace(tzinfo=None), en.replace(tzinfo=None), a.subject or "(başlıksız)", bool(a.all_day), a.location or ""))
            except Exception:
                continue
        return sorted(out, key=lambda e: e[0])

    try:
        return asyncio.run(go())
    except Exception:
        return []


class _EventBridge(QObject):
    done = Signal(list)


class CalendarPage(QWidget):
    """Takvim sekmesi: solda bugün, sağda ay görünümü (‹ › ile aylar arasında gezin, başlığa tıkla = bugün)."""

    DAYS_SHORT = ["Pt", "Sa", "Ça", "Pe", "Cu", "Ct", "Pz"]

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.view = date.today().replace(day=1)
        self.selected = date.today()
        self.events = []  # fetch_events() sonucu
        self.hover = None
        self.big = QFont("Segoe UI Light", 34)
        self.mid = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self.small = QFont("Segoe UI", 8)
        self.day_font = QFont("Segoe UI", 8)

    def showEvent(self, e):
        self.view = date.today().replace(day=1)  # sekme her açıldığında bu aya dön
        self.selected = date.today()
        super().showEvent(e)

    def set_events(self, events: list):
        self.events = events
        self.update()

    def events_on(self, day: date) -> list:
        return [ev for ev in self.events if ev[0].date() <= day <= (ev[1] - timedelta(seconds=1)).date()]

    def _rects(self):
        left_w = 140
        gx = left_w + 10
        gw = self.width() - gx - 4
        return left_w, gx, gw

    def _arrow_rects(self):
        _lw, gx, gw = self._rects()
        return QRectF(gx + gw - 52, 0, 24, 20), QRectF(gx + gw - 26, 0, 24, 20), QRectF(gx, 0, gw - 60, 20)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        today = date.today()
        left_w, gx, gw = self._rects()
        # sol: seçili gün (varsayılan bugün) ve o günün etkinlikleri
        sel = self.selected
        p.setPen(QColor(255, 255, 255, 150))
        p.setFont(self.small)
        head = DAYS_TR[sel.weekday()].upper() + ("" if sel == today else f"  •  {MONTHS_TR[sel.month - 1]}")
        p.drawText(QRectF(4, 2, left_w, 16), Qt.AlignmentFlag.AlignLeft, head)
        p.setPen(QColor("white"))
        p.setFont(self.big)
        p.drawText(QRectF(2, 12, left_w, 50), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(sel.day))
        evs = self.events_on(sel)
        fm = QFontMetrics(self.small)
        y = 66
        if not HAS_APPOINTMENTS:
            p.setFont(self.small)
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(QRectF(4, y, left_w - 8, 16), Qt.AlignmentFlag.AlignLeft, f"{sel.isocalendar()[1]}. hafta")
        elif not evs:
            p.setFont(self.small)
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(QRectF(4, y, left_w - 8, 16), Qt.AlignmentFlag.AlignLeft, "Etkinlik yok")
        else:
            for st, en, title, all_day, _loc in evs[:3]:
                when = "Tüm gün" if all_day else st.strftime("%H:%M")
                p.setBrush(QColor(110, 170, 255))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(4, y + 2, 3, 26), 1.5, 1.5)
                p.setFont(self.small)
                p.setPen(QColor(255, 255, 255, 230))
                p.drawText(QRectF(12, y, left_w - 16, 14), Qt.AlignmentFlag.AlignLeft,
                           fm.elidedText(title, Qt.TextElideMode.ElideRight, left_w - 18))
                p.setPen(QColor(255, 255, 255, 130))
                p.drawText(QRectF(12, y + 14, left_w - 16, 14), Qt.AlignmentFlag.AlignLeft, when)
                y += 32
            if len(evs) > 3:
                p.setPen(QColor(255, 255, 255, 120))
                p.drawText(QRectF(12, y - 2, left_w - 16, 14), Qt.AlignmentFlag.AlignLeft, f"+{len(evs) - 3} etkinlik daha")
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        p.drawLine(QPointF(left_w, 6), QPointF(left_w, self.height() - 6))
        # sağ: ay başlığı ve oklar
        prev_r, next_r, title_r = self._arrow_rects()
        p.setFont(self.mid)
        p.setPen(QColor("white"))
        p.drawText(title_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{MONTHS_TR[self.view.month - 1]} {self.view.year}")
        for r, g, key in ((prev_r, "\ue76b", "prev"), (next_r, "\ue76c", "next")):
            if self.hover == key:
                hp = QPainterPath()
                hp.addRoundedRect(r, 6, 6)
                p.fillPath(hp, QColor(255, 255, 255, 30))
            p.setFont(icon_font(9) if icon_family() else self.small)
            p.setPen(QColor(255, 255, 255, 210))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, g if icon_family() else ("‹" if key == "prev" else "›"))
        # gün başlıkları
        cw = gw / 7.0
        top = 24
        p.setFont(self.small)
        for i, dname in enumerate(self.DAYS_SHORT):
            p.setPen(QColor(255, 255, 255, 110 if i < 5 else 80))
            p.drawText(QRectF(gx + i * cw, top, cw, 14), Qt.AlignmentFlag.AlignCenter, dname)
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(self.view.year, self.view.month)
        rh = (self.height() - top - 16) / max(5, len(weeks))
        p.setFont(self.day_font)
        for wi, wk in enumerate(weeks):
            for di, day in enumerate(wk):
                r = QRectF(gx + di * cw, top + 16 + wi * rh, cw, rh)
                inside = day.month == self.view.month
                c = r.center()
                rad = min(r.width(), r.height()) / 2 - 1
                if day == today:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("white"))
                    p.drawEllipse(c, rad, rad)
                    p.setPen(QColor(10, 10, 10))
                else:
                    if day == self.selected:
                        p.setPen(QPen(QColor(255, 255, 255, 140), 1.2))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawEllipse(c, rad, rad)
                    p.setPen(QColor(255, 255, 255, (230 if di < 5 else 160) if inside else 55))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(day.day))
                if self.events and inside and self.events_on(day):  # etkinlik noktası
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(10, 10, 10) if day == today else QColor(110, 170, 255))
                    p.drawEllipse(QPointF(c.x(), c.y() + rad - 2.5), 1.6, 1.6)

    def _hit(self, pos):
        prev_r, next_r, title_r = self._arrow_rects()
        if prev_r.contains(pos):
            return "prev"
        if next_r.contains(pos):
            return "next"
        if title_r.contains(pos):
            return "title"
        # gün hücresi
        _lw, gx, gw = self._rects()
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(self.view.year, self.view.month)
        cw, top = gw / 7.0, 24
        rh = (self.height() - top - 16) / max(5, len(weeks))
        if pos.x() >= gx and pos.y() >= top + 16:
            wi, di = int((pos.y() - top - 16) // rh), int((pos.x() - gx) // cw)
            if 0 <= wi < len(weeks) and 0 <= di < 7:
                return weeks[wi][di]
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if isinstance(h, date):
            h = "day"
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseReleaseEvent(self, e):
        h = self._hit(e.position())
        y, m = self.view.year, self.view.month
        if h == "prev":
            self.view = date(y - 1, 12, 1) if m == 1 else date(y, m - 1, 1)
        elif h == "next":
            self.view = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        elif h == "title":
            self.view = date.today().replace(day=1)
            self.selected = date.today()
        elif isinstance(h, date):
            self.selected = h
            if h.month != self.view.month:
                self.view = h.replace(day=1)
        self.update()

    def wheelEvent(self, e):
        y, m = self.view.year, self.view.month
        if e.angleDelta().y() < 0:
            self.view = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        else:
            self.view = date(y - 1, 12, 1) if m == 1 else date(y, m - 1, 1)
        self.update()


# --------------------------------------------------------------------------- #
# Çentik penceresi
# --------------------------------------------------------------------------- #
class Notch(QWidget):
    PAGE_MAIN, PAGE_CLIP, PAGE_SHELF, PAGE_TIMER, PAGE_CAL = 0, 1, 2, 3, 4

    def __init__(self, media: MediaWorker):
        super().__init__()
        self.media = media
        self.volume = Volume()
        self.settings = QSettings("WindowsNotch", "Notch")
        self.playing = False
        self.has_session = False
        self.expanded = False
        self.title_text = ""
        self.artist_text = ""
        self.clip_items = []
        self._copied_key = None
        self._watched_screens = []
        self._optimistic = None  # (beklenen çalma durumu, geçerlilik sonu)
        self._media_state = None
        self.shelf_files = []
        self.timer_end = None  # time.monotonic() cinsinden bitiş anı
        self.timer_done = False
        self._dragging_out = False
        self._tl_pos = 0.0
        self._tl_dur = 0.0
        self._tl_stamp = time.monotonic()
        self.hide_in_fullscreen = self.settings.value("hide_fullscreen", True, type=bool)
        # program penceresi çentiğin altındayken çentik yukarı saklanır, fareyi en üste götürünce açılır
        self.hide_under_window = self.settings.value("hide_under_window", True, type=bool)
        self._hiding = False  # yukarı saklanma animasyonu sürüyor
        self._edge_since = None  # imleç en üst kenara ne zaman geldi
        self._want_hidden = False  # son kontrolde saklanmalı mıydı
        self._want_count = 0
        self.anim_ms = self.settings.value("anim_ms", ANIM_MS, type=int)
        # ekran adıyla hatırlanır (sıra numarası programdan programa değişebiliyor); seçim yoksa ana ekran
        self.screen_name = self.settings.value("screen_name", "", type=str)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus  # tıklayınca oyunun/uygulamanın odağını çalmasın
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

        self._body = COLLAPSED_SIZE  # siyah gövdenin şu anki boyutu (kulaklar hariç)
        self._content_op = 0.0  # açık içerik opaklığı (açılma animasyonuna bağlı)
        self._page_op = 1.0  # sayfa geçişi opaklığı
        self._build_ui()
        self._place_window()

        self.anim = QVariantAnimation(self)
        self.anim.setDuration(self.anim_ms)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(self._on_anim_finished)

        self.page_anim = QVariantAnimation(self)
        self.page_anim.setDuration(180)
        self.page_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.page_anim.setStartValue(0.0)
        self.page_anim.setEndValue(1.0)
        self.page_anim.valueChanged.connect(self._on_page_anim)

        # kapak rengi: şarkı değişince renk yumuşakça geçsin
        self.accent = QColor(NEUTRAL)
        self._has_accent = False
        self.accent_anim = QVariantAnimation(self)
        self.accent_anim.setDuration(700)
        self.accent_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.accent_anim.valueChanged.connect(self._on_accent)
        self._glow = 0.0  # arka plandaki renkli parıltının gücü (0-1)
        self.glow_anim = QVariantAnimation(self)
        self.glow_anim.setDuration(600)
        self.glow_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.glow_anim.valueChanged.connect(self._on_glow)

        self.collapse_timer = QTimer(self)
        self.collapse_timer.setSingleShot(True)
        self.collapse_timer.timeout.connect(self._collapse)

        self._seen_inside = False  # açıldıktan sonra imleç çentiğin üzerine geldi mi
        self._hover_close = False
        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.timeout.connect(self._hover_expand)

        # açıkken: ilerleme çubuğu akıcı ilerlesin, ses tuşları anında yansısın
        self.live_timer = QTimer(self)
        self.live_timer.timeout.connect(self._live_tick)
        self._live_count = 0

        self.clock_timer = QTimer(self)
        self.clock_timer.timeout.connect(self._tick)
        self.clock_timer.start(1000)

        # Tam ekran davranışı: gizle, fareyle üst ortaya gelince göster
        self._fs_hidden = False  # tam ekran yüzünden gizli mi
        self._peeking = False  # gizliyken geçici olarak açıldı mı
        self.fs_timer = QTimer(self)
        self.fs_timer.timeout.connect(self._check_fullscreen)
        self.fs_timer.start(400)
        self.peek_timer = QTimer(self)  # sadece gizliyken çalışır, bu yüzden yük getirmez
        self.peek_timer.timeout.connect(self._peek_tick)

        self.stats_timer = QTimer(self)
        self.stats_timer.timeout.connect(self._update_stats)
        self.stats_timer.start(2000)

        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self._on_clipboard)

        # ses tuşları / kulaklık / şarj: çentikte kısa gösterge
        self._vol_last = None
        self._vol_prog = 0.0  # bu uygulama sesi en son ne zaman değiştirdi (kendi değişikliğimizde gösterge çıkmasın)
        if self.volume.available:
            _set, _mute = self.volume.set, self.volume.set_muted

            def _set_wrap(v, _f=_set):
                self._vol_prog = time.monotonic()
                _f(v)

            def _mute_wrap(m, _f=_mute):
                self._vol_prog = time.monotonic()
                _f(m)

            self.volume.set, self.volume.set_muted = _set_wrap, _mute_wrap
        self.osd_enabled = self.settings.value("osd", True, type=bool)
        self.vol_poll = QTimer(self)
        self.vol_poll.timeout.connect(self._poll_volume)
        self.vol_poll.start(250)
        self._dev_name = None
        self._plugged = None
        self.dev_poll = QTimer(self)
        self.dev_poll.timeout.connect(self._poll_devices)
        self.dev_poll.start(2000)

        # takvim etkinlikleri: 5 dakikada bir arka planda oku; yaklaşan etkinliği hatırlat
        self._event_bridge = _EventBridge()
        self._event_bridge.done.connect(self._on_events)
        self._reminded = set()
        self.events_timer = QTimer(self)
        self.events_timer.timeout.connect(self._refresh_events)
        if HAS_APPOINTMENTS:
            self.events_timer.start(5 * 60 * 1000)
            QTimer.singleShot(4000, self._refresh_events)

        self.media.changed.connect(self._on_media)
        self.media.art.connect(self._on_art)
        self.media.timeline.connect(self._on_timeline)

        # monitör takılıp çıkarılınca / çözünürlük değişince yerini koru
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._reposition)
        app.screenRemoved.connect(self._reposition)
        app.primaryScreenChanged.connect(self._reposition)
        self._reposition()
        self._stats_count = 0
        self._tick()
        self._update_stats()
        self._sync_volume()
        self._refresh_clip_page()
        self._refresh_shelf_page()
        self._update_timer_ui()

    # ------------------------------------------------------------------ #
    # Arayüz
    # ------------------------------------------------------------------ #
    def _build_ui(self):
        self.mini = MiniWidget(self)
        self.mini.setGeometry((WIN_W - MINI_W) // 2, 0, MINI_W, COLLAPSED_SIZE[1])
        # bildirim kartı (bildirimler, ses göstergesi, kulaklık / şarj uyarıları)
        self.toast = None
        self.toast_w = ToastWidget(self)
        self.toast_w.setGeometry(0, 0, WIN_W, WIN_H)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self._end_toast)
        self.toast_fade = QVariantAnimation(self)
        self.toast_fade.setDuration(200)
        self.toast_fade.valueChanged.connect(self._on_toast_fade)

        # clipper = gövdenin görünen dikdörtgeni; içerik bunun içinde sabit yerde durur ve kırpılır
        self.clipper = QWidget(self)
        self.clipper.setStyleSheet("background: transparent;")
        self.full = QWidget(self.clipper)
        self.full.setFixedSize(*EXPANDED_SIZE)
        self.full.setStyleSheet("background: transparent;")
        self.full_fx = QGraphicsOpacityEffect(self.full)
        self.full_fx.setOpacity(0.0)
        self.full.setGraphicsEffect(self.full_fx)
        self.full.hide()

        # üst çubuk: solda sekmeler, sağda (müzik çalarken) saat ve ses
        self.tabs = TabBar(["home", "clip", "shelf", "timer", "cal"], ["Ana sayfa", "Pano geçmişi", "Dosya rafı", "Zamanlayıcı", "Takvim"])
        self.tabs.selected.connect(self.go_page)
        self.head_time = self._label("", 10, "rgba(255,255,255,0.7)", QFont.Weight.DemiBold)
        self.vol_icon = control_button("vol3", 26, 14)
        self.vol_icon.setEnabled(self.volume.available)
        self.vol_icon.clicked.connect(self._toggle_mute)
        self.vol_icon.setToolTip("Sessize al")
        self.vol_slider = RoundBar(100, base=5.0, extra=4.0, height=22)
        self.vol_slider.setFixedWidth(84)
        self.vol_slider.setEnabled(self.volume.available)
        self.vol_slider.userChanged.connect(self._on_volume_changed)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        header.addWidget(self.tabs)
        header.addStretch()
        header.addWidget(self.head_time)
        header.addSpacing(10)
        header.addWidget(self.vol_icon)
        header.addWidget(self.vol_slider)

        self.stack = QStackedWidget()
        self.stack.setStyleSheet("background: transparent;")
        self.stack.addWidget(self._build_main_page())
        self.stack.addWidget(self._build_clip_page())
        self.stack.addWidget(self._build_shelf_page())
        self.stack.addWidget(self._build_timer_page())
        self.calendar = CalendarPage()
        self.stack.addWidget(self.calendar)
        self.stack.currentChanged.connect(self.tabs.set_current)

        outer = QVBoxLayout(self.full)
        outer.setContentsMargins(22, 7, 22, 16)
        outer.setSpacing(8)
        outer.addLayout(header)
        outer.addWidget(self.stack, 1)

    def _label(self, text="", size=9, color="rgba(255,255,255,0.6)", weight=QFont.Weight.Normal, align=None):
        lbl = QLabel(text)
        lbl.setStyleSheet(f"color: {color}; background: transparent;")
        lbl.setFont(QFont("Segoe UI", size, weight))
        if align is not None:
            lbl.setAlignment(align)
        return lbl

    def _page_top(self, hint: str, extra_widget=None):
        """Alt sayfaların üst satırı: kısa ipucu + (varsa) sağda bir düğme."""
        top = QHBoxLayout()
        top.setContentsMargins(2, 0, 0, 0)
        top.addWidget(self._label(hint, 8, "rgba(255,255,255,0.38)"))
        top.addStretch()
        if extra_widget is not None:
            top.addWidget(extra_widget)
        return top

    # ---- ana sayfa ------------------------------------------------------ #
    def _build_main_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        self.main_modes = QStackedWidget()
        self.main_modes.setStyleSheet("background: transparent;")

        # --- müzik yokken: sade saat ekranı
        idle = QWidget()
        self.big_time = self._label("", 38, "white", QFont.Weight.Light)
        self.date_lbl = self._label("", 10, "rgba(255,255,255,0.62)")
        self.stats_lbl = self._label("", 9, "rgba(255,255,255,0.42)")
        self.idle_hint = self._label("", 9, "rgba(255,255,255,0.32)", align=Qt.AlignmentFlag.AlignRight)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addStretch()
        col.addWidget(self.big_time)
        col.addWidget(self.date_lbl)
        col.addSpacing(4)
        col.addWidget(self.stats_lbl)
        col.addStretch()
        side = QVBoxLayout()
        side.addStretch()
        side.addWidget(self.idle_hint)
        il = QHBoxLayout(idle)
        il.setContentsMargins(4, 0, 2, 0)
        il.addLayout(col)
        il.addStretch()
        il.addLayout(side)

        # --- müzik çalarken: kapak + bilgi + kontroller
        music = QWidget()
        self.art_lbl = AlbumArt(ART_SIZE, 16)
        self.title = ElideLabel("", 13, QColor(255, 255, 255), QFont.Weight.DemiBold)
        self.artist = ElideLabel("", 10, QColor(255, 255, 255, 150))

        self.t_elapsed = self._label("", 8, "rgba(255,255,255,0.5)")
        self.t_elapsed.setFixedWidth(30)
        self.t_total = self._label("", 8, "rgba(255,255,255,0.5)", align=Qt.AlignmentFlag.AlignRight)
        self.t_total.setFixedWidth(30)
        self.prog = RoundBar(1000, base=4.0, extra=4.0, height=16, wheel_step=10)
        self.prog.setEnabled(False)
        self.prog.released.connect(self._seek_to)
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        prog_row.addWidget(self.t_elapsed)
        prog_row.addWidget(self.prog, 1)
        prog_row.addWidget(self.t_total)

        self.btn_prev = MediaButton("prev", 38, 17)
        self.btn_play = MediaButton("play", 46, 20)
        self.btn_next = MediaButton("next", 38, 17)
        self.btn_prev.clicked.connect(lambda: self.media.command("prev"))
        self.btn_play.clicked.connect(self._toggle_play)
        self.btn_next.clicked.connect(lambda: self.media.command("next"))
        controls = QHBoxLayout()
        controls.setSpacing(10)
        controls.addStretch()
        controls.addWidget(self.btn_prev)
        controls.addWidget(self.btn_play)
        controls.addWidget(self.btn_next)
        controls.addStretch()

        info = QVBoxLayout()
        info.setSpacing(0)
        info.addWidget(self.title)
        info.addWidget(self.artist)
        info.addStretch()
        info.addLayout(prog_row)
        info.addSpacing(2)
        info.addLayout(controls)
        ml = QHBoxLayout(music)
        ml.setContentsMargins(0, 2, 0, 0)
        ml.setSpacing(18)
        ml.addWidget(self.art_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        ml.addLayout(info, 1)

        self.main_modes.addWidget(idle)
        self.main_modes.addWidget(music)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.main_modes)
        return page

    # ---- pano sayfası --------------------------------------------------- #
    def _build_clip_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        self.clip_count = self._label("", 8, "rgba(255,255,255,0.38)")
        self.clip_empty = EmptyState("clip", "Kopyaladığınız metin ve resimler\nburada görünür")
        self.clip_strip = CardStrip()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addLayout(self._page_top("Tıkla: kopyala  ·  Sağ tık: sabitle", self.clip_count))
        lay.addWidget(self.clip_empty, 1)
        lay.addWidget(self.clip_strip, 1)
        return page

    # ---- dosya rafı ------------------------------------------------------ #
    def _build_shelf_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")
        self.shelf_clear = text_button("Temizle", "center")
        self.shelf_clear.setFixedHeight(20)
        self.shelf_clear.setFont(QFont("Segoe UI", 8))
        self.shelf_clear.clicked.connect(self._clear_shelf)
        self.shelf_empty = EmptyState("drop", "Dosyaları buraya sürükleyip bırakın", drop=True)
        self.shelf_strip = CardStrip()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addLayout(self._page_top("Tıkla: aç  ·  Sürükle: taşı  ·  Sağ tık: kaldır", self.shelf_clear))
        lay.addWidget(self.shelf_empty, 1)
        lay.addWidget(self.shelf_strip, 1)
        return page

    # ---- sayaç sayfası --------------------------------------------------- #
    def _build_timer_page(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet("background: transparent;")

        # boşta: hazır süreler
        self.timer_idle = QWidget()
        idle = QHBoxLayout(self.timer_idle)
        idle.setContentsMargins(0, 0, 0, 0)
        idle.setSpacing(10)
        for minutes in TIMER_PRESETS:
            b = text_button(f"{minutes}\ndk", "center")
            b.setFixedHeight(64)
            b.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
            b.setStyleSheet(TEXT_BUTTON_STYLE.replace("border-radius: 10px", "border-radius: 16px") % "center")
            b.clicked.connect(lambda _=False, m=minutes: self._start_timer(m))
            idle.addWidget(b, 1)

        # çalışıyor / bitti
        self.timer_run = QWidget()
        run = QVBoxLayout(self.timer_run)
        run.setContentsMargins(0, 0, 0, 0)
        run.setSpacing(6)
        self.timer_big = self._label("0:00", 32, "white", QFont.Weight.Light)
        self.timer_sub = self._label("", 9, "rgba(255,255,255,0.5)")
        self.timer_bar = RoundBar(1000, base=5.0, extra=0.0, height=10)
        self.timer_bar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.timer_bar.setCursor(Qt.CursorShape.ArrowCursor)
        self.timer_cancel = text_button("İptal", "center")
        self.timer_cancel.setFixedSize(84, 28)
        self.timer_cancel.clicked.connect(self._cancel_timer)
        top = QHBoxLayout()
        top.addWidget(self.timer_big)
        top.addStretch()
        sub_col = QVBoxLayout()
        sub_col.addStretch()
        sub_col.addWidget(self.timer_sub, 0, Qt.AlignmentFlag.AlignRight)
        sub_col.addWidget(self.timer_cancel, 0, Qt.AlignmentFlag.AlignRight)
        top.addLayout(sub_col)
        run.addLayout(top)
        run.addWidget(self.timer_bar)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch()
        lay.addWidget(self.timer_idle)
        lay.addWidget(self.timer_run)
        lay.addStretch()
        return page

    # ------------------------------------------------------------------ #
    # Boyut, konum, çizim
    # ------------------------------------------------------------------ #
    def _screen(self):
        if self.screen_name:
            for sc in QGuiApplication.screens():
                if sc.name() == self.screen_name:
                    return sc
        return QGuiApplication.primaryScreen()

    def set_screen(self, index: int):
        screens = QGuiApplication.screens()
        if 0 <= index < len(screens):
            sc = screens[index]
            self.screen_name = "" if sc is QGuiApplication.primaryScreen() else sc.name()
            self.settings.setValue("screen_name", self.screen_name)
        self._reposition()

    def _reposition(self, *_):
        for s in QGuiApplication.screens():  # yeni takılan ekranları da izle
            if s not in self._watched_screens:
                self._watched_screens.append(s)
                s.geometryChanged.connect(self._reposition)
        self._place_window()

    def _place_window(self):
        screen = self._screen().geometry()
        x = screen.x() + (screen.width() - WIN_W) // 2
        self.setGeometry(x, screen.y(), WIN_W, WIN_H)
        self._apply_size(*self._body)

    def set_anim_ms(self, ms: int):
        self.anim_ms = ms
        self.anim.setDuration(ms)
        self.settings.setValue("anim_ms", ms)

    def _apply_size(self, w: float, h: float):
        """Gövde boyutunu uygula (ondalıklı: alt piksel hassasiyetinde akıcı animasyon).
        Pencere yerinden oynamaz; sadece şekil ve kırpma alanı değişir."""
        old = getattr(self, "_body", None)
        self._body = (float(w), float(h))
        cx = WIN_W / 2.0
        self.mini.set_body_width(float(w))
        # içerik hep aynı yerde durur (yeniden yerleşim / titreme yok), clipper sadece onu kırpar
        left = int(math.floor(cx - w / 2.0))
        cw = int(math.ceil(cx + w / 2.0)) - left
        ch = max(0, min(WIN_H, int(math.ceil(h))))
        self.clipper.setGeometry(left, 0, max(0, cw), ch)
        ew = EXPANDED_SIZE[0]
        self.full.move(int(cx - ew / 2.0) - left, 0)
        # sadece değişen bölgeyi yeniden çiz
        if old is None:
            self.update()
        else:
            mw = max(old[0], w) / 2.0 + EAR + 2
            mh = max(old[1], h) + 2
            self.update(int(cx - mw) - 1, 0, int(2 * mw) + 3, int(mh) + 1)

    def _expand_fraction(self) -> float:
        """0 = kapalı yükseklik, 1 = tam açık (taşmada 1'i geçebilir)."""
        ch, eh = COLLAPSED_SIZE[1], EXPANDED_SIZE[1]
        return (self._body[1] - ch) / float(eh - ch)

    def _collapsed_size(self):
        if getattr(self, "toast", None):
            return TOAST_SIZES[self.toast["kind"]]
        if self.timer_end is not None or self.timer_done:
            return TIMER_SIZE
        if self.playing and self.title_text:
            return MUSIC_SIZE
        return COLLAPSED_SIZE

    def paintEvent(self, _event):
        bw, h = self._body
        if h <= 0.5:
            return
        e = float(min(EAR, h))
        frac = max(0.0, min(1.0, self._expand_fraction()))
        r = min(10.0 + 12.0 * frac, h / 2.0)  # açıldıkça alt köşeler daha yuvarlak
        cx = WIN_W / 2.0
        left, right = cx - bw / 2.0, cx + bw / 2.0
        path = QPainterPath()
        path.moveTo(left - e, 0)
        path.lineTo(right + e, 0)
        path.quadTo(right, 0, right, e)  # sağ üst kulak (içe kıvrık)
        path.lineTo(right, h - r)
        path.arcTo(right - 2 * r, h - 2 * r, 2 * r, 2 * r, 0, -90)
        path.lineTo(left + r, h)
        path.arcTo(left, h - 2 * r, 2 * r, 2 * r, 270, -90)
        path.lineTo(left, e)
        path.quadTo(left, 0, left - e, 0)  # sol üst kulak
        path.closeSubpath()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(path, QColor(0, 0, 0))
        glow = self._glow * self._content_op
        if glow > 0.01:
            # kapağın arkasından yayılan renkli parıltı + alttan hafif renk
            ew, eh = EXPANDED_SIZE
            center = QPointF(cx - ew / 2.0 + 22 + ART_SIZE / 2.0, 7 + 26 + 8 + 2 + ART_SIZE / 2.0)
            rg = QRadialGradient(center, 250)
            c0, c1, c2 = QColor(self.accent), QColor(self.accent), QColor(self.accent)
            c0.setAlphaF(0.34 * glow)
            c1.setAlphaF(0.10 * glow)
            c2.setAlphaF(0.0)
            rg.setColorAt(0.0, c0)
            rg.setColorAt(0.45, c1)
            rg.setColorAt(1.0, c2)
            p.save()
            p.setClipPath(path)
            p.fillRect(QRectF(left, 0, bw, h), rg)
            lg = QLinearGradient(0, h * 0.4, 0, h)
            b0, b1 = QColor(self.accent), QColor(self.accent)
            b0.setAlphaF(0.0)
            b1.setAlphaF(0.10 * glow)
            lg.setColorAt(0, b0)
            lg.setColorAt(1, b1)
            p.fillRect(QRectF(left, 0, bw, h), lg)
            p.restore()
        if frac > 0.02:  # açıkken çok hafif bir kenar çizgisi: koyu arka planlarda da şekil belli olsun
            p.setPen(QColor(255, 255, 255, int(22 * frac)))
            p.drawPath(path)

    # ------------------------------------------------------------------ #
    # Açılma / kapanma
    # ------------------------------------------------------------------ #
    def enterEvent(self, _event):
        self.collapse_timer.stop()
        if self.toast and self.toast["kind"] == "notif":
            self.toast_timer.stop()  # okurken kaybolmasın; tıklayınca bildirim merkezi açılır
            return
        if not self.expanded:
            self.hover_timer.start(HOVER_DELAY_MS)

    def mousePressEvent(self, e):
        if self.toast and self.toast["kind"] == "notif" and e.button() == Qt.MouseButton.LeftButton:
            self._end_toast()
            if sys.platform == "win32":
                for vk, up in ((0x5B, 0), (0x4E, 0), (0x4E, 2), (0x5B, 2)):  # Win+N: bildirim merkezi
                    _user32.keybd_event(vk, 0, up, 0)
            return
        super().mousePressEvent(e)

    def leaveEvent(self, _event):
        if self.toast and self.toast["kind"] == "notif":
            self.toast_timer.start(1800)
        self.hover_timer.stop()
        if self.vol_slider.isSliderDown() or self.prog.isSliderDown():
            return  # çubuğu sürüklerken fare dışarı taşsa da kapanmasın
        if self.expanded:
            self.collapse_timer.start(COLLAPSE_DELAY_MS)

    def _hover_expand(self):
        if not self.expanded and self._body_rect_global().contains(QCursor.pos()):
            self._expand()

    def _body_rect_global(self):
        bw, h = self._body
        g = self.geometry()
        return QRectF(g.x() + WIN_W / 2.0 - bw / 2.0 - EAR, g.y(), bw + 2 * EAR, h + 1).toRect()

    def _animate_to(self, size, curve=QEasingCurve.Type.OutCubic, duration=None):
        target = QPointF(*size)
        if self._body == (target.x(), target.y()) and not _running(self.anim):
            return
        if _running(self.anim) and self.anim.endValue() == target:
            return  # zaten oraya gidiyor: baştan başlatıp takılmasın
        self.anim.stop()
        self.anim.setEasingCurve(QEasingCurve(curve))
        self.anim.setDuration(duration or self.anim_ms)
        self.anim.setStartValue(QPointF(*self._body))
        self.anim.setEndValue(target)
        self.anim.start()

    def _set_content_opacity(self, op: float):
        op = max(0.0, min(1.0, op))
        self._content_op = op
        self.full_fx.setOpacity(op * self._page_op)
        if op <= 0.0 and not self.expanded:
            self.full.hide()

    def go_page(self, page: int):
        if self.stack.currentIndex() == page:
            return
        self.stack.setCurrentIndex(page)
        if self.expanded and self._content_op > 0.5:
            self.page_anim.stop()
            self._on_page_anim(0.0)  # ilk karede eski opaklıkla parlamasın
            self.page_anim.start()

    def _on_page_anim(self, value):
        self._page_op = float(value)
        self.full_fx.setOpacity(self._content_op * self._page_op)

    def _expand(self, page: int = 0):
        self.hover_timer.stop()
        if self.toast:  # çentik açılıyorsa kartı hemen kaldır
            self.toast = None
            self.toast_timer.stop()
            self.toast_fade.stop()
            self._on_toast_fade(0.0)
        self.expanded = True
        self._hiding = False
        self._seen_inside = self._cursor_in_body()
        self._hover_close = False
        if self.stack.currentIndex() != page:
            self._page_op = 1.0
            self.stack.setCurrentIndex(page)
        self._sync_volume()
        self._update_progress()
        self.full.show()
        self.full.raise_()
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(0.9)  # hafif "yaylanma"
        self._animate_to(EXPANDED_SIZE, curve, int(self.anim_ms * 1.25))
        if not _running(self.anim):  # zaten açık boyuttaydı
            self._on_anim_finished()
        self.live_timer.start(100)

    def _collapse(self, force: bool = False):
        if not force and (
            self._cursor_in_body() or self.vol_slider.isSliderDown() or self.prog.isSliderDown() or self._dragging_out
        ):
            return
        self.expanded = False
        self.live_timer.stop()
        self._animate_to(self._collapsed_size(), QEasingCurve.Type.InOutCubic)
        if not _running(self.anim):
            self._on_anim_finished()

    def _cursor_in_body(self) -> bool:
        return self._body_rect_global().adjusted(-2, 0, 2, 2).contains(QCursor.pos())

    def _track_hover(self):
        """Açıkken imleci doğrudan izle. Çentik tıklama geçirirken açıldıysa Qt'nin
        'fare girdi/çıktı' olayları gelmeyebilir; kapanmayı bu güvenceye alır."""
        if self._cursor_in_body():
            self._seen_inside = True
            if self.collapse_timer.isActive() and self.collapse_timer.remainingTime() > 0 and self._hover_close:
                self.collapse_timer.stop()
                self._hover_close = False
        elif self._seen_inside and not self.collapse_timer.isActive():
            if not (self.vol_slider.isSliderDown() or self.prog.isSliderDown() or self._dragging_out):
                self._hover_close = True
                self.collapse_timer.start(COLLAPSE_DELAY_MS)

    def _live_tick(self):
        """Sadece açıkken, saniyede 10 kez."""
        self._track_hover()
        self._live_count += 1
        if self.playing:
            self._update_progress()
        if self.timer_end is not None:
            self._update_timer_bar()
        if self._live_count % 4 == 0:
            self._sync_volume()

    def _reveal(self, page: int, ms: int):
        """Çentiği (gizliyse bile) belirli bir sayfada aç, ms sonra kapat."""
        if self._fs_hidden:
            self._peeking = True
        if not self.isVisible():
            self._apply_size(self._collapsed_size()[0], 0)  # en üstten büyüyerek açılsın
            self.show()
        self._expand(page)
        self.collapse_timer.start(ms)

    def hotkey_toggle(self):
        if self.expanded and self.isVisible():
            self._collapse(force=True)
        else:
            self._reveal(self.PAGE_MAIN, 6000)

    def _on_anim(self, value):
        self._apply_size(value.x(), value.y())
        frac = self._expand_fraction()
        if self.expanded:
            # gövde büyüdükçe içerik belirsin; kapalı yazı hemen kaybolsun
            self._set_content_opacity((frac - 0.4) / 0.5)
            self.mini.set_alpha(1.0 - frac / 0.2)
        else:
            # kapanırken içerik çabuk sönsün, kapalı yazı en sonda belirsin
            self._set_content_opacity((frac - 0.65) / 0.3)
            self.mini.set_alpha(1.0 - frac / 0.25)
        ch = COLLAPSED_SIZE[1]
        if value.y() < ch:  # yukarı saklanırken / inerken kapalı yazı da sönsün
            self.mini.set_alpha(min(self.mini._alpha, (value.y() / ch) ** 2))
        if self.toast_w.alpha > 0 and not self.expanded:
            self.mini.set_alpha(min(self.mini._alpha, 1.0 - self.toast_w.alpha))
            self.toast_w.update()

    def _on_anim_finished(self):
        if self.expanded:
            self._set_content_opacity(1.0)
            self.mini.set_alpha(0.0)
        else:
            self._set_content_opacity(0.0)
            self.mini.set_alpha(1.0 - self.toast_w.alpha)
            if self._hiding:  # yukarı saklanma bitti
                self._hiding = False
                self.hide()
            elif self._fs_hidden and self._peeking and not self.toast:  # fareyle geçici açılmıştı, işi bitti: tekrar sakla
                # (bildirim kartı gösterilirken saklama: kart bitince _end_toast saklıyor)
                self._peeking = False
                if self._should_hide():
                    self._slide_up()
                else:
                    self._leave_fullscreen_mode()

    # ---- tam ekran: gizle / fareyle göster ------------------------------- #
    def set_hide_in_fullscreen(self, enabled: bool):
        self.hide_in_fullscreen = enabled
        self.settings.setValue("hide_fullscreen", enabled)
        self._check_fullscreen()

    def set_hide_under_window(self, enabled: bool):
        self.hide_under_window = enabled
        self.settings.setValue("hide_under_window", enabled)
        self._check_fullscreen()

    def _cursor_pos(self) -> QPoint:
        return QCursor.pos()

    def _is_fullscreen_now(self) -> bool:
        return foreground_is_fullscreen(int(self.winId()))

    def _should_hide(self) -> bool:
        hwnd = int(self.winId())
        if self.hide_in_fullscreen and foreground_is_fullscreen(hwnd):
            return True
        return self.hide_under_window and foreground_under_notch(hwnd)

    def _check_fullscreen(self):
        if not (self._peeking or self.expanded):  # kullanıcı çentiği kullanırken karışma
            want = self._should_hide()
            # Pencere sürüklenirken durum hızla değişebilir: iki kontrol üst üste aynıysa uygula
            if want == self._want_hidden:
                self._want_count += 1
            else:
                self._want_hidden, self._want_count = want, 1
            if self._want_count >= 2:
                if want and not self._fs_hidden:
                    self._fs_hidden = True
                    self.collapse_timer.stop()
                    self._slide_up()
                    self.peek_timer.start(50)
                elif not want and self._fs_hidden:
                    self._leave_fullscreen_mode()
        self._reconcile()

    def _reconcile(self):
        """Görünüm ile olması gereken durumu eşitle; bir şey yarıda kaldıysa düzeltir."""
        if self.expanded or _running(self.anim):
            return
        if self._fs_hidden and not self._peeking:
            if self.isVisible():  # saklı olmalı
                self._hiding = False
                self.hide()
            return
        target = tuple(float(v) for v in self._collapsed_size())
        if not self.isVisible():
            self._apply_size(target[0], 0)
            self.show()
        if self._body != target:
            self._hiding = False
            self._animate_to(target, QEasingCurve.Type.OutCubic)
        else:
            self.mini.set_alpha(1.0 - self.toast_w.alpha)  # bildirim kartı varken kapalı yazı gizli kalsın

    def _slide_up(self):
        """Çentiği yukarı doğru küçülterek sakla."""
        if not self.isVisible():
            return
        self._hiding = True
        self._animate_to((self._collapsed_size()[0], 0), QEasingCurve.Type.InCubic, 200)
        if not _running(self.anim):
            self._hiding = False
            self.hide()

    def _leave_fullscreen_mode(self):
        self._fs_hidden = False
        self._peeking = False
        self._hiding = False
        self.peek_timer.stop()
        if not self.isVisible():
            self._apply_size(self._collapsed_size()[0], 0)
            self.show()
        self._animate_to(self._collapsed_size(), QEasingCurve.Type.OutBack, 260)  # yukarıdan inerek gelsin

    def _peek_tick(self):
        """Saklıyken: fare ekranın en üst kenarına, çentiğin hizasına gelince çentiği aç."""
        if self.isVisible() and not self._hiding:
            return
        screen = self._screen().geometry()
        pos = self._cursor_pos()
        half = MUSIC_SIZE[0] // 2 + 30
        center = screen.x() + screen.width() // 2
        at_edge = pos.y() <= screen.y() + 1 and abs(pos.x() - center) <= half and screen.contains(pos)
        if not at_edge:
            self._edge_since = None
            return
        now = time.monotonic()
        if self._edge_since is None:
            self._edge_since = now
        elif now - self._edge_since >= 0.12:  # kısa bir an beklesin: kenardan kayıp geçerken açılmasın
            self._edge_since = None
            self._reveal(self.PAGE_MAIN, 1500)  # fare üzerine gelmezse kendiliğinden kapansın

    # ------------------------------------------------------------------ #
    # Periyodik güncellemeler
    # ------------------------------------------------------------------ #
    def _tick(self):
        now = datetime.now()
        if now.minute != getattr(self, "_rem_min", None):  # dakikada bir: yaklaşan etkinlik var mı
            self._rem_min = now.minute
            if self.calendar.events:
                self._check_reminders()
        self.big_time.setText(now.strftime("%H:%M"))
        self.head_time.setText(now.strftime("%H:%M"))
        self.date_lbl.setText(f"{DAYS_TR[now.weekday()]}, {now.day} {MONTHS_TR[now.month - 1]}")
        self._tick_timer()
        self._refresh_mini()
        self._update_progress()

    # ------------------------------------------------------------------ #
    # Bildirim kartı
    # ------------------------------------------------------------------ #
    def show_toast(self, kind: str, duration_ms: int, **data):
        """Çentikte kısa süre kart göster. kind: 'notif' (bildirim), 'osd' (ses), 'info' (uyarı)."""
        if self.expanded:
            return
        if kind == "osd" and self.toast and self.toast["kind"] == "osd":
            self.toast.update(data)  # aynı göstergeyi güncelle (yeniden animasyon yok)
            self.toast_w.data = self.toast
            self.toast_w.update()
            self.toast_timer.start(duration_ms)
            return
        if self.toast and self.toast["kind"] == "notif" and kind != "notif":
            return  # okunan bildirimin üstüne ses göstergesi binmesin
        if self._fs_hidden:
            if kind != "notif":
                return  # tam ekranda / saklıyken sadece bildirimler görünsün
            self._peeking = True
            if not self.isVisible():
                self._apply_size(TOAST_SIZES[kind][0], 0)
                self.show()
        self.toast = dict(kind=kind, **data)
        self.toast_w.data = self.toast
        self.toast_w.raise_()
        self.toast_timer.start(duration_ms)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(1.1)
        self._animate_to(self._collapsed_size(), curve, 340)
        self._fade_toast(1.0)

    def _fade_toast(self, target: float):
        self.toast_fade.stop()
        self.toast_fade.blockSignals(True)
        self.toast_fade.setStartValue(self.toast_w.alpha)
        self.toast_fade.setEndValue(target)
        self.toast_fade.setCurrentTime(0)
        self.toast_fade.blockSignals(False)
        self.toast_fade.start()

    def _on_toast_fade(self, v):
        self.toast_w.alpha = float(v)
        if not self.expanded:
            self.mini.set_alpha(1.0 - self.toast_w.alpha)
        self.toast_w.update()

    def _end_toast(self):
        if not self.toast:
            return
        self.toast = None
        self.toast_timer.stop()
        self._fade_toast(0.0)
        if self.expanded:
            return
        if self._fs_hidden and self._peeking and not self._cursor_in_body():
            self._peeking = False
            self._slide_up()
            return
        self._animate_to(self._collapsed_size(), QEasingCurve.Type.InOutCubic, 300)

    def _poll_volume(self):
        if not self.volume.available or self.expanded or not self.osd_enabled:
            self._vol_last = None
            return
        level = self.volume.get()
        if level is None:
            return
        state = (level, self.volume.is_muted())
        last, self._vol_last = self._vol_last, state
        if last is not None and state != last and time.monotonic() - self._vol_prog > 1.0:
            self.show_toast("osd", 1600, value=state[0], muted=state[1])

    def _poll_devices(self):
        if not HAS_AUDIO:
            return
        try:
            name = AudioUtilities.GetSpeakers().FriendlyName or ""
        except Exception:
            name = ""
        if name and self._dev_name is not None and name != self._dev_name:
            self.volume.refresh()  # varsayılan hoparlör değişti: ses kontrolünü yeni aygıta bağla
            if self.osd_enabled:
                head = any(w in name.lower() for w in ("kulak", "head", "earbud", "airpods", "buds"))
                self.show_toast("info", 2600, glyph="\ue7f6" if head else "\ue767", text=f"Ses çıkışı: {name}")
        if name:
            self._dev_name = name
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        if bat is not None:
            plugged = bool(bat.power_plugged)
            if self._plugged is not None and plugged != self._plugged and self.osd_enabled:
                if plugged:
                    self.show_toast("info", 2400, glyph="\uebb5", text=f"Şarj oluyor  •  %{int(bat.percent)}")
                else:
                    self.show_toast("info", 2400, glyph="\ueba7", text=f"Şarj kablosu çıkarıldı  •  %{int(bat.percent)}", good=False)
            self._plugged = plugged

    def _refresh_events(self):
        import threading

        bridge = self._event_bridge
        threading.Thread(target=lambda: bridge.done.emit(fetch_events()), daemon=True).start()

    def _on_events(self, events: list):
        self.calendar.set_events(events)
        self._check_reminders()

    def _check_reminders(self):
        """Etkinliğe 15 dakika kala çentikte kısa hatırlatma (her etkinlik için bir kez)."""
        now = datetime.now()
        for st, _en, title, all_day, loc in self.calendar.events:
            if all_day:
                continue
            mins = (st - now).total_seconds() / 60
            key = (st, title)
            if 0 <= mins <= 15 and key not in self._reminded:
                self._reminded.add(key)
                when = "şimdi başlıyor" if mins < 1 else f"{int(round(mins))} dakika sonra"
                self.show_toast("notif", 7000, app="Takvim", title=title, body=f"{st.strftime('%H:%M')}  •  {when}" + (f"  •  {loc}" if loc else ""),
                                icon=None)

    def set_osd_enabled(self, on: bool):
        self.osd_enabled = on
        self.settings.setValue("osd", on)

    def _refresh_mini(self):
        if self.timer_done:
            self.mini.set_content("timer", "⏱  Süre doldu")
        elif self.timer_end is not None:
            self.mini.set_content("timer", "⏱  " + fmt_time(self.timer_end - time.monotonic() + 0.999))
        elif self.playing and self.title_text:
            label = f"{self.title_text} — {self.artist_text}" if self.artist_text else self.title_text
            self.mini.set_content("music", label)
        else:
            self.mini.set_content("clock", datetime.now().strftime("%H:%M"))
        if not self.expanded and self.isVisible() and not self._hiding and not self._fs_hidden:
            self._animate_to(self._collapsed_size(), QEasingCurve.Type.OutCubic)

    def _update_stats(self):
        self._stats_count += 1
        if self._stats_count % 5 == 0:
            self.volume.refresh()  # varsayılan ses cihazı değişmiş olabilir
        try:
            battery = psutil.sensors_battery()
        except Exception:
            battery = None
        if battery is not None:
            state = "şarj oluyor" if battery.power_plugged else "pil"
            self.stats_lbl.setText(f"%{battery.percent:.0f} {state}")
        self.stats_lbl.setVisible(battery is not None)
        was = self.vol_slider.isEnabled()
        self.vol_icon.setEnabled(self.volume.available)
        self.vol_slider.setEnabled(self.volume.available)
        if was != self.volume.available:
            self._update_volume_ui()
        self._sync_volume()

    # ------------------------------------------------------------------ #
    # Ses
    # ------------------------------------------------------------------ #
    def _sync_volume(self):
        """Başka yerden (klavye tuşları vb.) değişen ses seviyesini çubuğa yansıt."""
        if not self.volume.available or self.vol_slider.isSliderDown():
            return
        level = self.volume.get()
        if level is not None:
            self.vol_slider.setValue(level)
        self._update_volume_ui()

    def _on_volume_changed(self, value: int):
        self.volume.set(value)
        if value > 0 and self.volume.is_muted():
            self.volume.set_muted(False)  # sesi açınca sessiz modu da kapat
        self._update_volume_ui()

    def _toggle_mute(self):
        self.volume.set_muted(not self.volume.is_muted())
        self._update_volume_ui()

    def _update_volume_ui(self):
        value = self.vol_slider.value()
        muted = self.volume.available and self.volume.is_muted()
        if muted or value == 0:
            icon = "mute"
        elif value < 34:
            icon = "vol1"
        elif value < 67:
            icon = "vol2"
        else:
            icon = "vol3"
        self.vol_icon.setText(glyph(icon))
        self.vol_slider.setMuted(muted)
        self.vol_slider.setToolTip("" if not self.volume.available else ("Ses kapalı" if muted else f"Ses %{value}"))

    # ------------------------------------------------------------------ #
    # Müzik
    # ------------------------------------------------------------------ #
    def _toggle_play(self):
        """Simgeyi hemen değiştir (Windows'un onayını beklemeden), komutu arkada gönder."""
        want = not self.playing
        self._optimistic = (want, time.monotonic() + 1.5)
        self.media.command("toggle")
        self._on_media(self.title_text, self.artist_text, want, self.has_session, local=True)

    def _on_media(self, title: str, artist: str, playing: bool, available: bool, local: bool = False):
        if not local and self._optimistic is not None:
            want, until = self._optimistic
            if time.monotonic() < until and playing != want:
                playing = want  # eski (henüz güncellenmemiş) durumu yok say
            else:
                self._optimistic = None
        if local:
            now = time.monotonic()
            if self.playing and not playing:
                self._tl_pos += now - self._tl_stamp  # duraklatınca çubuk olduğu yerde kalsın
            self._tl_stamp = now  # devam edince de duraklatılmış süre eklenmesin
        state = (title, artist, playing, available)
        if state == self._media_state:
            return  # her saniye aynı bilgi geliyor: boşuna yeniden çizme
        self._media_state = state
        self.playing = playing and available
        self.has_session = available
        self.title_text = title if available else ""
        self.artist_text = artist if available else ""
        has_music = bool(available and title)
        if has_music:
            self.title.setText(title)
            self.artist.setText(artist)
        self.idle_hint.setText("♪  Müzik çalmıyor" if HAS_WINRT else "Medya modülü yüklü değil")
        self.main_modes.setCurrentIndex(1 if has_music else 0)
        self.head_time.setVisible(has_music)  # saat ekranında zaten büyük saat var
        self.btn_play.setPlaying(playing)
        for b in (self.btn_prev, self.btn_play, self.btn_next):
            b.setEnabled(available)
        self._update_glow()
        self._refresh_mini()

    # ---- kapak rengi ---- #
    def _set_accent(self, c: QColor):
        self.accent_anim.stop()
        self.accent_anim.setStartValue(QColor(self.accent))
        self.accent_anim.setEndValue(QColor(c))
        self.accent_anim.start()

    def _on_accent(self, v):
        self.accent = QColor(v)
        Theme.accent = self.accent
        for bar in (self.prog, self.vol_slider, self.timer_bar):
            bar.setColor(self.accent)
        self.mini.set_accent(self.accent)
        if self._glow > 0:
            self.update()

    def _update_glow(self):
        target = 1.0 if (self._has_accent and self.has_session and self.title_text) else 0.0
        if _running(self.glow_anim) and self.glow_anim.endValue() == target:
            return
        if abs(self._glow - target) < 1e-3:
            return
        self.glow_anim.stop()
        self.glow_anim.setStartValue(self._glow)
        self.glow_anim.setEndValue(target)
        self.glow_anim.start()

    def _on_glow(self, v):
        self._glow = float(v)
        self.update()

    def _on_art(self, data: bytes):
        image = None
        if data:
            img = QImage()
            if img.loadFromData(data):
                image = img
        self.art_lbl.set_image(image)
        self.mini.set_art(art_pixmap(image, 20, 6) if image is not None else None)
        accent = extract_accent(image)
        self._has_accent = accent is not None
        self._set_accent(accent or NEUTRAL)
        self._update_glow()

    def _on_timeline(self, position: float, duration: float):
        self._tl_pos = position
        self._tl_dur = duration
        self._tl_stamp = time.monotonic()
        self._update_progress()

    def _update_progress(self):
        has_duration = self._tl_dur > 1
        self.prog.setEnabled(has_duration and self.has_session)
        if not has_duration:
            self.prog.setValue(0)
            self.t_elapsed.setText("")
            self.t_total.setText("")
            return
        pos = self._tl_pos + ((time.monotonic() - self._tl_stamp) if self.playing else 0.0)
        pos = max(0.0, min(self._tl_dur, pos))
        if not self.prog.isSliderDown():
            self.prog.setValue(round(pos / self._tl_dur * 1000))
            self.t_elapsed.setText(fmt_time(pos))
        else:
            self.t_elapsed.setText(fmt_time(self.prog.value() / 1000 * self._tl_dur))
        self.t_total.setText(fmt_time(self._tl_dur))

    def _seek_to(self, value: int):
        if self._tl_dur > 1:
            seconds = value / 1000 * self._tl_dur
            self._tl_pos = seconds
            self._tl_stamp = time.monotonic()
            self.media.seek(seconds)

    # ------------------------------------------------------------------ #
    # Pano geçmişi (metin + resim, sabitleme)
    # ------------------------------------------------------------------ #
    @staticmethod
    def _image_key(img: QImage):
        try:
            data = img.constBits()
            return ("i", img.width(), img.height(), hash(bytes(data[::1009])))
        except Exception:
            return ("i", img.width(), img.height(), img.cacheKey())

    def _on_clipboard(self):
        try:
            mime = self.clipboard.mimeData()
            if mime is None:
                return
            if mime.hasImage():
                img = self.clipboard.image()
                if img.isNull():
                    return
                item = {
                    "kind": "image",
                    "data": img,
                    "key": self._image_key(img),
                    "pinned": False,
                    "label": f"Resim {img.width()}×{img.height()}",
                    "time": time.time(),
                }
            elif mime.hasText() and mime.text().strip():
                text = mime.text()
                item = {
                    "kind": "text",
                    "data": text,
                    "key": ("t", text),
                    "pinned": False,
                    "label": " ".join(text.split()),
                    "time": time.time(),
                }
            else:
                return
        except Exception:
            return
        for old in self.clip_items:
            if old["key"] == item["key"]:
                item["pinned"] = old["pinned"]
                self.clip_items.remove(old)
                break
        self.clip_items.insert(0, item)
        self._trim_clips()
        self._refresh_clip_page()

    def _trim_clips(self):
        kept, unpinned, images = [], 0, 0
        for it in self.clip_items:
            if it["pinned"]:
                kept.append(it)
            elif unpinned < CLIP_MAX and (it["kind"] != "image" or images < CLIP_IMAGE_MAX):
                kept.append(it)
                unpinned += 1
                images += it["kind"] == "image"
        self.clip_items = kept

    def _clip_view(self):
        return [i for i in self.clip_items if i["pinned"]] + [i for i in self.clip_items if not i["pinned"]]

    def _refresh_clip_page(self):
        view = self._clip_view()
        self.clip_empty.setVisible(not view)
        self.clip_strip.setVisible(bool(view))
        self.clip_count.setText(f"{len(view)} öğe" if view else "")
        cards = []
        for idx, it in enumerate(view):
            c = ClipCard(it, it["key"] == self._copied_key)
            c.clicked.connect(lambda i=idx: self._copy_clip_item(i))
            c.rightClicked.connect(lambda i=idx: self._toggle_pin(i))
            cards.append(c)
        self.clip_strip.set_cards(cards)

    def _copy_clip_item(self, idx: int):
        view = self._clip_view()
        if idx < len(view):
            it = view[idx]
            if it["kind"] == "image":
                self.clipboard.setImage(it["data"])
            else:
                self.clipboard.setText(it["data"])
            # kısa bir "Kopyalandı" geri bildirimi
            self._copied_key = it["key"]
            self._refresh_clip_page()
            QTimer.singleShot(900, self._clear_copied_flash)

    def _clear_copied_flash(self):
        self._copied_key = None
        self._refresh_clip_page()

    def _toggle_pin(self, idx: int):
        view = self._clip_view()
        if idx < len(view):
            view[idx]["pinned"] = not view[idx]["pinned"]
            self._trim_clips()
            self._refresh_clip_page()

    def clear_clipboard_history(self):
        self.clip_items = [i for i in self.clip_items if i["pinned"]]
        self._refresh_clip_page()

    # ------------------------------------------------------------------ #
    # Dosya rafı
    # ------------------------------------------------------------------ #
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.collapse_timer.stop()
            self._set_drop_active(True)
            if not self.expanded:
                self._expand(self.PAGE_SHELF)
            else:
                self.go_page(self.PAGE_SHELF)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, _e):
        self._set_drop_active(False)
        self.collapse_timer.start(800)

    def _set_drop_active(self, on: bool):
        self.shelf_empty.set_active(on)
        self.shelf_strip.active = on
        self.shelf_strip.update()

    def dropEvent(self, e):
        self._set_drop_active(False)
        for url in e.mimeData().urls():
            if url.isLocalFile():
                self.add_to_shelf(url.toLocalFile())
        e.acceptProposedAction()
        self.stack.setCurrentIndex(self.PAGE_SHELF)

    def add_to_shelf(self, path: str):
        path = os.path.normpath(path)
        if path in self.shelf_files:
            self.shelf_files.remove(path)
        self.shelf_files.insert(0, path)
        del self.shelf_files[SHELF_MAX:]
        self._refresh_shelf_page()

    def _refresh_shelf_page(self):
        self.shelf_files = [f for f in self.shelf_files if os.path.exists(f)]  # silinenleri düşür
        has = bool(self.shelf_files)
        self.shelf_empty.setVisible(not has)
        self.shelf_strip.setVisible(has)
        self.shelf_clear.setVisible(has)
        tiles = []
        for idx, path in enumerate(self.shelf_files):
            t = ShelfTile(path)
            t.clicked.connect(lambda i=idx: self._open_shelf_item(i))
            t.rightClicked.connect(lambda i=idx: self._remove_shelf_item(i))
            t.dragStarted.connect(self._on_drag_out)
            tiles.append(t)
        self.shelf_strip.set_cards(tiles)

    def _open_shelf_item(self, idx: int):
        if idx < len(self.shelf_files) and hasattr(os, "startfile"):
            try:
                os.startfile(self.shelf_files[idx])
            except OSError:
                pass

    def _remove_shelf_item(self, idx: int):
        if idx < len(self.shelf_files):
            del self.shelf_files[idx]
            self._refresh_shelf_page()

    def _clear_shelf(self):
        self.shelf_files = []
        self._refresh_shelf_page()

    def _on_drag_out(self, started: bool):
        self._dragging_out = started
        if not started:
            self.collapse_timer.start(1200)

    # ------------------------------------------------------------------ #
    # Sayaç
    # ------------------------------------------------------------------ #
    def _start_timer(self, minutes: int):
        self.timer_done = False
        self.timer_total = minutes * 60
        self.timer_end = time.monotonic() + self.timer_total
        self._update_timer_ui()
        self._refresh_mini()

    def _cancel_timer(self):
        self.timer_end = None
        self.timer_done = False
        self._update_timer_ui()
        self._refresh_mini()

    def _tick_timer(self):
        if self.timer_end is not None:
            if self.timer_end - time.monotonic() <= 0:
                self.timer_end = None
                self.timer_done = True
                self._alarm()
                self._update_timer_ui()
                self._reveal(self.PAGE_TIMER, 12000)
        self._update_timer_ui(light=True)

    @staticmethod
    def _alarm():
        """Süre dolunca duyulur bir uyarı sesi (3 kez)."""
        try:
            import winsound

            for i in range(3):
                QTimer.singleShot(i * 700, lambda: winsound.MessageBeep(winsound.MB_ICONASTERISK))
        except Exception:
            QApplication.beep()

    def _update_timer_bar(self):
        if self.timer_end is not None and getattr(self, "timer_total", 0):
            left = max(0.0, self.timer_end - time.monotonic())
            self.timer_bar.setValue(round(left / self.timer_total * 1000))

    def _update_timer_ui(self, light: bool = False):
        running = self.timer_end is not None
        if running:
            self.timer_big.setText(fmt_time(self.timer_end - time.monotonic() + 0.999))
            self._update_timer_bar()
        if light:
            return
        self.timer_bar.setVisible(running)
        busy = running or self.timer_done
        self.timer_idle.setVisible(not busy)
        self.timer_run.setVisible(busy)
        if self.timer_done:
            self.timer_big.setText("Süre doldu")
            self.timer_sub.setText("")
            self.timer_cancel.setText("Tamam")
        elif running:
            self.timer_sub.setText("kalan süre")
            self.timer_cancel.setText("İptal")

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.addAction("Çıkış", QApplication.quit)
        menu.exec(event.globalPos())


# --------------------------------------------------------------------------- #
def build_tray(app: QApplication, notch: Notch, hotkey_filter: HotkeyFilter, dock: Dock):
    tray = QSystemTrayIcon(make_icon(), app)
    tray.setToolTip("NotchWin")
    menu = QMenu()

    # ayarlar penceresi (menüdeki tüm ayarlar tek yerde)
    settings_action = QAction("Ayarlar…", menu)
    menu.addAction(settings_action)
    holder = {}

    def open_settings():
        if "w" not in holder:
            from settings import SettingsWindow

            holder["w"] = SettingsWindow(menu, skip=[settings_action])
            holder["w"].setWindowIcon(make_icon())
        holder["w"].open()

    settings_action.triggered.connect(open_settings)
    tray.activated.connect(lambda reason: reason == QSystemTrayIcon.ActivationReason.DoubleClick and open_settings())
    font = settings_action.font()
    font.setBold(True)
    settings_action.setFont(font)

    auto_action = QAction("Windows ile başlat", menu)
    auto_action.setCheckable(True)
    auto_action.setChecked(autostart_enabled())
    auto_action.toggled.connect(set_autostart)
    menu.addAction(auto_action)

    uw_action = QAction("Program açıkken yukarı sakla (fareyi en üst ortaya götürünce açılır)", menu)
    uw_action.setCheckable(True)
    uw_action.setChecked(notch.hide_under_window)
    uw_action.toggled.connect(notch.set_hide_under_window)
    menu.addAction(uw_action)

    fs_action = QAction("Tam ekranda gizle (fareyle üst ortaya gelince görünür)", menu)
    fs_action.setCheckable(True)
    fs_action.setChecked(notch.hide_in_fullscreen)
    fs_action.toggled.connect(notch.set_hide_in_fullscreen)
    menu.addAction(fs_action)

    # kısayol
    hotkey_action = QAction(f"Kısayol: {HOTKEY_TEXT}", menu)
    hotkey_action.setCheckable(True)
    want_hotkey = notch.settings.value("hotkey", True, type=bool)

    def apply_hotkey(enabled: bool):
        notch.settings.setValue("hotkey", enabled)
        if enabled:
            if not register_hotkey():
                if sys.platform == "win32":
                    tray.showMessage("NotchWin", f"{HOTKEY_TEXT} başka bir uygulama tarafından kullanılıyor.")
                hotkey_action.blockSignals(True)
                hotkey_action.setChecked(False)
                hotkey_action.blockSignals(False)
        else:
            unregister_hotkey()

    hotkey_action.setChecked(want_hotkey)
    hotkey_action.toggled.connect(apply_hotkey)
    menu.addAction(hotkey_action)
    if want_hotkey:
        apply_hotkey(True)

    # ekran seçimi
    screens = QGuiApplication.screens()
    if len(screens) > 1:
        screen_menu = menu.addMenu("Ekran")
        group = QActionGroup(screen_menu)
        group.setExclusive(True)
        for i, s in enumerate(screens):
            main = " — ana ekran" if s is QGuiApplication.primaryScreen() else ""
            act = QAction(f"{i + 1}. ekran ({s.geometry().width()}×{s.geometry().height()}){main}", screen_menu)
            act.setCheckable(True)
            act.setChecked(s is notch._screen())
            act.triggered.connect(lambda _=False, idx=i: notch.set_screen(idx))
            group.addAction(act)
            screen_menu.addAction(act)

    # açılma hızı
    speed_menu = menu.addMenu("Açılma hızı")
    speed_group = QActionGroup(speed_menu)
    speed_group.setExclusive(True)
    speeds = (("Hızlı", 160), ("Normal", ANIM_MS), ("Yavaş", 420))
    if notch.anim_ms not in [ms for _, ms in speeds]:  # eski sürümden kalan değer
        notch.set_anim_ms(ANIM_MS)
    for label, ms in speeds:
        act = QAction(label, speed_menu)
        act.setCheckable(True)
        act.setChecked(notch.anim_ms == ms)
        act.triggered.connect(lambda _=False, v=ms: notch.set_anim_ms(v))
        speed_group.addAction(act)
        speed_menu.addAction(act)

    notif_action = QAction("Bildirimleri çentikte göster (yeni bildirim gelince çentik kısa süre genişler)", menu)
    notif_action.setCheckable(True)
    notif_action.setChecked(notch.settings.value("notif_toasts", True, type=bool))
    notif_action.toggled.connect(lambda on: notch.settings.setValue("notif_toasts", on))
    menu.addAction(notif_action)
    osd_action = QAction("Ses ve kulaklık göstergesi (ses tuşları, kulaklık takınca, şarj)", menu)
    osd_action.setCheckable(True)
    osd_action.setChecked(notch.osd_enabled)
    osd_action.toggled.connect(notch.set_osd_enabled)
    menu.addAction(osd_action)

    dock.add_menu_actions(menu)  # dock ayarları (açık/kapalı, akıllı gizle, ekranlar, boyut, uygulama ekle)

    clear_action = QAction("Pano geçmişini temizle (sabitlenenler kalır)", menu)
    clear_action.triggered.connect(notch.clear_clipboard_history)
    menu.addAction(clear_action)

    menu.addSeparator()
    quit_action = QAction("Çıkış", menu)
    quit_action.triggered.connect(app.quit)
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.show()
    return tray, menu


_instance_mutex = None


def _already_running() -> bool:
    """Aynı anda iki kopya çalışmasın (iki dock / iki çentik birbirini bozar)."""
    if sys.platform != "win32":
        return False
    global _instance_mutex
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _instance_mutex = k32.CreateMutexW(None, False, r"Local\WindowsNotchSingleInstance")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def main():
    if WATCHDOG_ARG in sys.argv:  # görev çubuğu bekçisi (dock.py)
        try:
            pid = int(sys.argv[sys.argv.index(WATCHDOG_ARG) + 1])
        except (IndexError, ValueError):
            return
        run_watchdog(pid, QSettings("WindowsNotch", "Notch"))
        return
    if "--restore-taskbar" in sys.argv:  # kaldırma sırasında: görev çubuğunu kesin geri getir
        show_taskbar(QSettings("WindowsNotch", "Notch"))
        return
    if _already_running():
        return
    if getattr(sys, "frozen", False) and autostart_enabled():
        try:  # exe adı/yeri değiştiyse (ör. Notch.exe -> NotchWin.exe) başlangıç kaydını güncelle
            set_autostart(True)
        except OSError:
            pass
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)

    media = MediaWorker()
    notch = Notch(media)
    notch.show()
    media.start()

    hotkey_filter = HotkeyFilter(notch.hotkey_toggle)
    app.installNativeEventFilter(hotkey_filter)
    # Dock: açıksa görev çubuğunu gizler; kapalıysa (ya da önceki çalıştırma çöktüyse) görev çubuğunu geri getirir
    dock = Dock(notch.settings, notch._screen, volume_fn=lambda: (notch.volume.get(), notch.volume.is_muted()), volume=notch.volume)
    if notch.settings.value("dock/enabled", True, type=bool):
        dock.enable()
    else:
        show_taskbar(notch.settings)
    atexit.register(dock.shutdown)

    # Windows bildirimleri: yenileri çentikte kart olarak, okunmamış sayıları dock'ta rozet olarak
    from notif import NotificationWatcher

    watcher = NotificationWatcher()

    def on_toast(info):
        if notch.settings.value("notif_toasts", True, type=bool):
            notch.show_toast("notif", 5500, app=info["app"], title=info["title"], body=info["body"], icon=info["icon"])

    watcher.toast.connect(on_toast)
    watcher.badges.connect(dock.set_badges)
    watcher.start()
    app._notif_watcher = watcher  # referansı canlı tut

    tray, menu = build_tray(app, notch, hotkey_filter, dock)  # referansları canlı tut
    dock.set_settings_menu(menu)  # görev çubuğu gizliyken ayarlara dock'un sağ tık menüsünden ulaşılır

    app.aboutToQuit.connect(dock.shutdown)
    app.aboutToQuit.connect(media.stop)
    app.aboutToQuit.connect(unregister_hotkey)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
