"""
Cam efektli Dock (görev çubuğunun yerine)
-----------------------------------------
Her ekranın alt ortasında duran, arkasını canlı bulanıklaştıran cam görünümlü bir dock
ve sağ altta saat / tepsi kutusu.

  Sol baş   : Başlat düğmesi (Windows menüsünü açar)
  Ortada    : sabitlenen uygulamalar + açık olan programlar (altında nokta = açık,
              uzun çizgi = şu an öndeki program)
  Sağ uç    : Geri Dönüşüm Kutusu (dosya sürükleyip bırakınca çöpe atar)
  Sağ alt   : ^ (gizli tepsi simgeleri: gerçek görev çubuğunu kısa süre gösterir),
              Wi-Fi / ses / pil (hızlı ayarları açar), saat ve tarih (bildirimler + takvim)

  Tıklama        : kapalıysa açar (zıplar), açıksa öne getirir, zaten öndeyse küçültür
  Orta tık       : yeni pencere
  Sağ tık        : pencere listesi, Dock'ta tut, dosya konumu, kapat, Uygulama ekle, ayarlar
  Uygulama ekle  : Başlat menüsündeki tüm programlar içinde ara (örn. "steam"), tıkla = dock'a ekle
  Dosya bırakma  : uygulamanın üzerine = o uygulamayla aç, boş yere .exe/.lnk = sabitle
  Fare üzerinde  : simgeler macOS'taki gibi büyür, adı üstte görünür
  Akıllı gizleme : bir pencere dock'un üstüne gelince aşağı saklanır,
                   fareyi ekranın en altına götürünce geri çıkar
  Ayarlar        : boyut (küçük / orta / büyük), tüm ekranlarda göster, akıllı gizle

Dock açıkken Windows görev çubuğu gizlenir; dock kapatılınca / uygulama çıkınca geri gelir.
"""

import math
import os
import subprocess
import sys
import time

import psutil
from PySide6.QtCore import QEasingCurve, QEvent, QFileInfo, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFileIconProvider,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QVBoxLayout,
    QWidget,
)

WIN = sys.platform == "win32"
BS = "\\"  # ters bölü (shell:AppsFolder\kimlik yolları için)

MARGIN = 6  # ekranın alt kenarından uzaklık
MAG = 1.6  # fare üzerindeyken en büyük simge kaç kat büyüsün
RANGE = 2.6  # büyüme kaç simge ötesine kadar yayılsın
LABEL_H = 36  # büyüyen simgenin üstündeki isim etiketi için yer
SEP_W = 1  # ayırıcı çizgi kalınlığı

# Boyuta bağlı değerler apply_size() ile ayarlanır
SIZES = {"small": ("Küçük", 34), "medium": ("Orta", 42), "large": ("Büyük", 50)}
ICON = GAP = PAD_X = PAD_TOP = PAD_BOT = PLATE_H = RADIUS = WIN_H = EXTRA_W = 0


def apply_size(icon: int):
    """Simge boyutunu ve ona bağlı tüm ölçüleri ayarla."""
    global ICON, GAP, PAD_X, PAD_TOP, PAD_BOT, PLATE_H, RADIUS, WIN_H, EXTRA_W
    ICON = icon  # simge boyutu (mantıksal piksel)
    GAP = max(5, round(icon * 0.16))  # simgeler arası boşluk
    PAD_X = max(7, round(icon * 0.2))  # cam plakanın yan iç boşluğu
    PAD_TOP = max(6, round(icon * 0.18))
    PAD_BOT = max(9, round(icon * 0.26))  # alttaki "açık" noktası için biraz daha fazla
    PLATE_H = PAD_TOP + ICON + PAD_BOT
    RADIUS = round(PLATE_H * 0.3)  # cam plakanın köşe yarıçapı
    WIN_H = LABEL_H + int(ICON * MAG) + PAD_BOT + 6  # dock penceresinin yüksekliği
    EXTRA_W = int((MAG - 1) * RANGE * (ICON + GAP)) + 30  # büyüme için iki yana ayrılan pay


apply_size(SIZES["medium"][1])


class _Theme:
    """Açık / koyu tema ve vurgu rengi (dock, saat kutusu, Başlat paneli, hızlı ayarlar, yığınlar).
    Çentik donanımdaki gibi her zaman siyah kalır."""

    MODES = {"auto": "Sistem (otomatik)", "dark": "Koyu", "light": "Açık"}
    ACCENTS = {
        "system": ("Windows vurgu rengi", None),
        "blue": ("Mavi", (64, 140, 255)),
        "purple": ("Mor", (150, 95, 255)),
        "pink": ("Pembe", (255, 90, 160)),
        "orange": ("Turuncu", (255, 145, 50)),
        "green": ("Yeşil", (52, 185, 105)),
        "red": ("Kırmızı", (235, 70, 70)),
    }

    def __init__(self):
        self.mode = "auto"
        self.accent_key = "system"
        self._sys = (0.0, False, None)  # (okuma zamanı, sistem açık temada mı, sistem vurgu rengi)

    def load(self, settings):
        self.mode = settings.value("theme/mode", "auto", type=str)
        self.accent_key = settings.value("theme/accent", "system", type=str)
        if self.mode not in self.MODES:
            self.mode = "auto"
        if self.accent_key not in self.ACCENTS:
            self.accent_key = "system"

    def _system(self):
        t, light, acc = self._sys
        if time.monotonic() - t > 2.0:
            light, acc = False, None
            try:
                import winreg

                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                    light = bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as k:
                    v = winreg.QueryValueEx(k, "AccentColor")[0]  # ABGR
                acc = QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
            except Exception:
                pass
            self._sys = (time.monotonic(), light, acc)
        return self._sys[1], self._sys[2]

    @property
    def dark(self) -> bool:
        if self.mode == "auto":
            return not self._system()[0]
        return self.mode == "dark"

    def fg(self, a: int = 255) -> QColor:
        """Yazı / simge / ince çizgi rengi (koyu temada beyaz, açık temada koyu)."""
        return QColor(255, 255, 255, a) if self.dark else QColor(26, 26, 32, a)

    def tint(self, a: int) -> QColor:
        return QColor(22, 22, 28, a) if self.dark else QColor(246, 246, 250, min(255, a + 80))

    def overlay(self, a: int) -> QColor:
        return QColor(14, 14, 22, a) if self.dark else QColor(250, 250, 253, min(255, a + 20))

    def solid(self, a: int = 255) -> QColor:
        return QColor(32, 32, 38, a) if self.dark else QColor(243, 243, 247, a)

    def knob(self) -> QColor:
        return QColor(60, 60, 66) if self.dark else QColor(255, 255, 255)

    def accent(self) -> QColor:
        if self.accent_key == "system":
            return self._system()[1] or QColor(80, 140, 255)
        return QColor(*self.ACCENTS[self.accent_key][1])

    def css(self, a: int) -> str:
        """Stil sayfaları için yazı rengi."""
        return f"rgba(255,255,255,{a / 255:.2f})" if self.dark else f"rgba(26,26,32,{a / 255:.2f})"


THEME = _Theme()

# Windows'un kendi kabuğuna ait pencere sınıfları (öndeki pencere sayılmaz)
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "XamlExplorerHostIslandWindow"}

# --------------------------------------------------------------------------- #
# Windows API
# --------------------------------------------------------------------------- #
if WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    shell32 = ctypes.windll.shell32
    dwmapi = ctypes.windll.dwmapi
    version = ctypes.windll.version

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class _APPBARDATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uCallbackMessage", wintypes.UINT),
            ("uEdge", wintypes.UINT),
            ("rc", wintypes.RECT),
            ("lParam", wintypes.LPARAM),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _SHSTOCKICONINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hIcon", wintypes.HICON),
            ("iSysImageIndex", ctypes.c_int),
            ("iIcon", ctypes.c_int),
            ("szPath", wintypes.WCHAR * 260),
        ]

    class _SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    version.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
    shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(_APPBARDATA)]
    shell32.SHAppBarMessage.restype = ctypes.c_size_t
    shell32.SHQueryRecycleBinW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_SHQUERYRBINFO)]

    def exclude_from_capture(hwnd: int) -> bool:
        """Pencereyi ekran yakalamalarından hariç tut (Windows 10 2004+). Böylece dock kendi arkasını
        yakalayıp bulanıklaştırabilir: yakalanan görüntüde dock yoktur, arkasındaki her şey vardır."""
        try:
            return bool(user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), 0x11))  # WDA_EXCLUDEFROMCAPTURE
        except Exception:
            return False

    # ---- görev çubuğu --------------------------------------------------------
    def _taskbar_windows() -> list:
        hs = []
        h = user32.FindWindowW("Shell_TrayWnd", None)
        if h:
            hs.append(h)
        h2 = None
        while True:
            h2 = user32.FindWindowExW(None, h2, "Shell_SecondaryTrayWnd", None)
            if not h2:
                break
            hs.append(h2)
        return hs

    def _appbar_state() -> int:
        abd = _APPBARDATA()
        abd.cbSize = ctypes.sizeof(_APPBARDATA)
        abd.hWnd = user32.FindWindowW("Shell_TrayWnd", None)
        return int(shell32.SHAppBarMessage(4, ctypes.byref(abd)))  # ABM_GETSTATE

    def _set_appbar_state(state: int):
        abd = _APPBARDATA()
        abd.cbSize = ctypes.sizeof(_APPBARDATA)
        abd.hWnd = user32.FindWindowW("Shell_TrayWnd", None)
        abd.lParam = state
        shell32.SHAppBarMessage(10, ctypes.byref(abd))  # ABM_SETSTATE

    def hide_taskbar(settings):
        """Görev çubuğunu otomatik gizlemeye al (pencereler tüm ekranı kullanabilsin) ve tamamen sakla."""
        if not settings.contains("dock/orig_appbar_state"):
            settings.setValue("dock/orig_appbar_state", _appbar_state())
            settings.sync()
        if not _appbar_state() & 1:
            _set_appbar_state(1)  # ABS_AUTOHIDE
        keep_taskbar_hidden()

    def keep_taskbar_hidden():
        """Explorer yeniden başlarsa ya da çubuk kendiliğinden belirirse tekrar sakla."""
        for h in _taskbar_windows():
            if user32.IsWindowVisible(h):
                user32.ShowWindow(h, 0)  # SW_HIDE

    def show_taskbar(settings):
        if settings.contains("dock/orig_appbar_state"):
            _set_appbar_state(settings.value("dock/orig_appbar_state", 2, type=int))
            settings.remove("dock/orig_appbar_state")
        settings.remove("dock/active_pid")
        settings.sync()
        set_taskbar_invisible(False)
        for h in _taskbar_windows():
            user32.ShowWindow(h, 8)  # SW_SHOWNA

    # ---- pencereler ----------------------------------------------------------
    def _class_name(h) -> str:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, buf, 256)
        return buf.value

    def _window_pid(h) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return pid.value

    def _is_cloaked(h) -> bool:
        v = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(wintypes.HWND(h), 14, ctypes.byref(v), ctypes.sizeof(v))  # DWMWA_CLOAKED
        return bool(v.value)

    def window_title(h) -> str:
        n = user32.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, buf, n + 1)
        return buf.value

    def list_app_windows() -> list:
        """Görev çubuğunda görünecek pencereler, öndekinden arkadakine: [(hwnd, pid), ...]"""
        out = []
        own = os.getpid()

        def cb(h, _):
            if not h or not user32.IsWindowVisible(h) or user32.GetWindow(h, 4):  # GW_OWNER
                return True
            ex = user32.GetWindowLongW(h, -20)
            if ex & 0x80 and not ex & 0x40000:  # WS_EX_TOOLWINDOW (WS_EX_APPWINDOW değilse)
                return True
            if ex & 0x08000000 and not ex & 0x40000:  # WS_EX_NOACTIVATE
                return True
            if user32.GetWindowTextLengthW(h) == 0 or _is_cloaked(h):
                return True
            if _class_name(h) in _SHELL_CLASSES:
                return True
            pid = _window_pid(h)
            if pid == own:
                return True
            out.append((h, pid))
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return out

    def uwp_child_pid(h, host_pid: int) -> int:
        """ApplicationFrameHost içindeki asıl (UWP) uygulamanın işlem numarası."""
        found = []

        def cb(c, _):
            p = _window_pid(c)
            if p != host_pid:
                found.append(p)
                return False
            return True

        user32.EnumChildWindows(h, WNDENUMPROC(cb), 0)
        return found[0] if found else host_pid

    def foreground_window():
        return user32.GetForegroundWindow()

    def activate_window(h):
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)  # SW_RESTORE
        if not user32.SetForegroundWindow(h) or user32.GetForegroundWindow() != h:
            # Windows'un "odak çalma" kilidini aşmak için kısa bir Alt dokunuşu
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(h)
            user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(h)

    def minimize_window(h):
        user32.ShowWindow(h, 6)  # SW_MINIMIZE

    def close_window(h):
        user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE

    def is_minimized(h) -> bool:
        return bool(user32.IsIconic(h))

    def open_start_menu():
        user32.keybd_event(0x5B, 0, 0, 0)  # VK_LWIN
        user32.keybd_event(0x5B, 0, 2, 0)

    def _monitor_rect(h):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        mon = user32.MonitorFromWindow(h, 2)
        user32.GetMonitorInfoW(mon, ctypes.byref(info))
        return mon, info.rcMonitor

    def monitor_at(x: int, y: int):
        """Fiziksel noktadaki monitör: (tanıtıcı, RECT)."""
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
        user32.GetMonitorInfoW(mon, ctypes.byref(info))
        return mon, info.rcMonitor

    def key_combo(*vks):
        """Tuş kombinasyonu gönder (örn. Win+N)."""
        for v in vks:
            user32.keybd_event(v, 0, 0, 0)
        for v in reversed(vks):
            user32.keybd_event(v, 0, 2, 0)

    def show_primary_taskbar():
        h = user32.FindWindowW("Shell_TrayWnd", None)
        if h:
            user32.ShowWindow(h, 8)  # SW_SHOWNA
        return h

    # ---- canlı pencere önizlemeleri (DWM küçük resimleri, görev çubuğunun kullandığı sistem) ----
    class _THUMBPROPS(ctypes.Structure):
        _fields_ = [
            ("dwFlags", wintypes.DWORD),
            ("rcDestination", wintypes.RECT),
            ("rcSource", wintypes.RECT),
            ("opacity", ctypes.c_ubyte),
            ("fVisible", wintypes.BOOL),
            ("fSourceClientAreaOnly", wintypes.BOOL),
        ]

    dwmapi.DwmRegisterThumbnail.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.POINTER(ctypes.c_void_p)]
    dwmapi.DwmUnregisterThumbnail.argtypes = [ctypes.c_void_p]
    dwmapi.DwmQueryThumbnailSourceSize.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.SIZE)]
    dwmapi.DwmUpdateThumbnailProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(_THUMBPROPS)]

    def thumb_register(dest_hwnd: int, src_hwnd: int):
        """Kaynak pencerenin canlı küçük resmini hedef pencerede göster: (tanıtıcı, (genişlik, yükseklik))."""
        h = ctypes.c_void_p()
        if dwmapi.DwmRegisterThumbnail(wintypes.HWND(dest_hwnd), wintypes.HWND(src_hwnd), ctypes.byref(h)) != 0 or not h:
            return None, (0, 0)
        sz = wintypes.SIZE()
        dwmapi.DwmQueryThumbnailSourceSize(h, ctypes.byref(sz))
        return h.value, (sz.cx, sz.cy)

    def thumb_place(handle, x0: int, y0: int, x1: int, y1: int):
        props = _THUMBPROPS()
        props.dwFlags = 0x1 | 0x4 | 0x8 | 0x10  # hedef dikdörtgen, opaklık, görünür, sadece pencere içi
        props.rcDestination = wintypes.RECT(x0, y0, x1, y1)
        props.opacity = 255
        props.fVisible = True
        props.fSourceClientAreaOnly = False
        dwmapi.DwmUpdateThumbnailProperties(ctypes.c_void_p(handle), ctypes.byref(props))

    def thumb_unregister(handle):
        dwmapi.DwmUnregisterThumbnail(ctypes.c_void_p(handle))

    def round_corners(hwnd: int):
        v = ctypes.c_int(2)  # DWMWCP_ROUND (Windows 11)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(v), ctypes.sizeof(v))

    def is_window(h) -> bool:
        return bool(user32.IsWindow(h))

    def toggle_desktop():
        """Masaüstünü göster / pencereleri geri getir. Win+D görev çubuğu gizliyken çalışmıyor;
        gizli görev çubuğu yine de komut alıyor: WM_COMMAND 407 = "Masaüstünü göster"."""
        tray = user32.FindWindowW("Shell_TrayWnd", None)
        if tray:
            user32.PostMessageW(tray, 0x0111, 407, 0)
        else:
            key_combo(0x5B, 0x44)

    def taskbar_focused() -> bool:
        """Ana görev çubuğunun kendisi odakta mı? (Win+B sonrası odak tepsideki "Gizli simgeleri göster"de olur;
        sadece içindeki bir parça odaktaysa henüz yerleşmemiştir, o an Enter'a basmak yanlış düğmeye gidebilir.)"""
        fg = user32.GetForegroundWindow()
        return bool(fg) and _class_name(fg) == "Shell_TrayWnd"

    _taskbar_ex = {}

    def set_taskbar_invisible(on: bool):
        """Ana görev çubuğunu tamamen saydam yap / eski haline getir. Gizli simgeler panelini
        açmak için görev çubuğu bir an "açık" olmalı; saydamken bunu kullanıcı hiç görmez."""
        h = user32.FindWindowW("Shell_TrayWnd", None)
        if not h:
            return
        if on:
            ex = user32.GetWindowLongW(h, -20)
            _taskbar_ex[h] = ex
            user32.SetWindowLongW(h, -20, ex | 0x80000)  # WS_EX_LAYERED
            user32.SetLayeredWindowAttributes(h, 0, 0, 2)  # LWA_ALPHA = 0
        elif h in _taskbar_ex:
            user32.SetLayeredWindowAttributes(h, 0, 255, 2)
            user32.SetWindowLongW(h, -20, _taskbar_ex.pop(h))

    def foreground_blocks(own_mon, span_phys) -> str:
        """Öndeki pencere dock'u kapatıyor mu? '' / 'overlap' / 'fullscreen'
        own_mon = dock'un monitörü, span_phys = (sol, sağ, üst) fiziksel piksel aralığı."""
        try:
            h = user32.GetForegroundWindow()
            if not h or not user32.IsWindowVisible(h) or user32.IsIconic(h):
                return ""
            if _window_pid(h) == os.getpid() or _class_name(h) in _SHELL_CLASSES:
                return ""
            mon, m = _monitor_rect(h)
            if mon != own_mon:
                return ""
            r = wintypes.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            if r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom:
                style = user32.GetWindowLongW(h, -16)
                if style & 0x00C00000 != 0x00C00000:  # başlık çubuğu yok = gerçek tam ekran
                    return "fullscreen"
            left, right, top = span_phys
            if r.bottom > top and r.left < right and r.right > left:
                return "overlap"
        except Exception:
            pass
        return ""

    # ---- simgeler / dosyalar -------------------------------------------------
    def extract_icon(path: str, index: int, size: int) -> QImage | None:
        try:
            h = wintypes.HICON()
            iid = wintypes.UINT()
            n = user32.PrivateExtractIconsW(path, index, size, size, ctypes.byref(h), ctypes.byref(iid), 1, 0)
            if n < 1 or not h:
                return None
            img = QImage.fromHICON(h.value)
            user32.DestroyIcon(h)
            return None if img.isNull() else img
        except Exception:
            return None

    def stock_icon(siid: int, size: int) -> QImage | None:
        info = _SHSTOCKICONINFO()
        info.cbSize = ctypes.sizeof(_SHSTOCKICONINFO)
        if shell32.SHGetStockIconInfo(siid, 0, ctypes.byref(info)) != 0:
            return None
        return extract_icon(info.szPath, info.iIcon, size)

    def window_icon(h, size: int) -> QImage | None:
        """Pencerenin kendi simgesi (exe'de simge yoksa, örn. bazı UWP uygulamaları)."""
        try:
            res = ctypes.c_size_t(0)
            for kind in (1, 2, 0):  # ICON_BIG, ICON_SMALL2, ICON_SMALL
                if user32.SendMessageTimeoutW(h, 0x007F, kind, 0, 2, 50, ctypes.byref(res)) and res.value:
                    break
            hicon = res.value or user32.GetClassLongPtrW(h, -14)  # GCLP_HICON
            if not hicon:
                return None
            img = QImage.fromHICON(hicon)
            return None if img.isNull() else img
        except Exception:
            return None

    # ---- Store (paket) uygulamaları ------------------------------------------
    class _GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

    def _guid(text: str) -> "_GUID":
        import uuid

        u = uuid.UUID(text)
        g = _GUID()
        g.a, g.b, g.c = u.fields[0], u.fields[1], u.fields[2]
        g.d[:] = list(u.bytes[8:])
        return g

    _IID_IShellItemImageFactory = _guid("bcc18b79-ba16-442f-80c4-8a59c30c463b")

    class _SIZE(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

    class _BITMAP(ctypes.Structure):
        _fields_ = [
            ("bmType", ctypes.c_long),
            ("bmWidth", ctypes.c_long),
            ("bmHeight", ctypes.c_long),
            ("bmWidthBytes", ctypes.c_long),
            ("bmPlanes", ctypes.c_ushort),
            ("bmBitsPixel", ctypes.c_ushort),
            ("bmBits", ctypes.c_void_p),
        ]

    class _BIH(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long),
            ("biPlanes", ctypes.c_ushort),
            ("biBitCount", ctypes.c_ushort),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    _GetImageProto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, _SIZE, ctypes.c_int, ctypes.POINTER(wintypes.HBITMAP))
    _ReleaseProto = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    shell32.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    # tanıtıcılar 64 bit olabilir: türleri açıkça belirt (yoksa büyük değerlerde taşma hatası olur)
    _gdi_GetObjectW = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)(("GetObjectW", gdi32))
    _gdi_GetDIBits = ctypes.WINFUNCTYPE(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint
    )(("GetDIBits", gdi32))
    _gdi_DeleteObject = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(("DeleteObject", gdi32))
    _u32_GetDC = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(("GetDC", user32))
    _u32_ReleaseDC = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(("ReleaseDC", user32))

    def _hbitmap_image(hbm) -> QImage:
        """32 bit HBITMAP -> QImage (saydamlık korunur)."""
        bm = _BITMAP()
        _gdi_GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm))
        w, h = bm.bmWidth, bm.bmHeight
        bih = _BIH()
        bih.biSize = ctypes.sizeof(_BIH)
        bih.biWidth, bih.biHeight, bih.biPlanes, bih.biBitCount = w, -h, 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        dc = _u32_GetDC(None)
        _gdi_GetDIBits(dc, hbm, 0, h, buf, ctypes.byref(bih), 0)
        _u32_ReleaseDC(None, dc)
        return QImage(buf.raw, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()

    def packaged_icon(aumid: str, size: int) -> QImage | None:
        """Store uygulamasının simgesi (Başlat menüsündekiyle aynı), saydam arka planlı."""
        try:
            ptr = ctypes.c_void_p()
            hr = shell32.SHCreateItemFromParsingName(
                "shell:AppsFolder" + BS + aumid, None, ctypes.byref(_IID_IShellItemImageFactory), ctypes.byref(ptr)
            )
            if hr != 0 or not ptr:
                return None
            vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            hbm = wintypes.HBITMAP()
            hr = _GetImageProto(vtbl[3])(ptr, _SIZE(size, size), 0x4, ctypes.byref(hbm))  # SIIGBF_ICONONLY
            _ReleaseProto(vtbl[2])(ptr)
            if hr != 0 or not hbm:
                return None
            img = _hbitmap_image(hbm.value)
            _gdi_DeleteObject(hbm.value)
            return None if img.isNull() else img
        except Exception:
            return None

    _k32 = ctypes.windll.kernel32

    def process_aumid(pid: int) -> str:
        """İşlem bir Store (paket) uygulamasıysa kimliği (örn. Microsoft.WindowsStore_8wekyb3d8bbwe!App)."""
        h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            n = ctypes.c_uint32(256)
            buf = ctypes.create_unicode_buffer(256)
            return buf.value if _k32.GetApplicationUserModelId(h, ctypes.byref(n), buf) == 0 else ""
        except Exception:
            return ""
        finally:
            _k32.CloseHandle(h)

    def file_description(path: str) -> str:
        """exe'nin kullanıcıya görünen adı (örn. chrome.exe -> 'Google Chrome')."""
        try:
            size = version.GetFileVersionInfoSizeW(path, None)
            if not size:
                return ""
            buf = ctypes.create_string_buffer(size)
            if not version.GetFileVersionInfoW(path, 0, size, buf):
                return ""
            ptr, ln = ctypes.c_void_p(), wintypes.UINT()
            langs = []
            if version.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value >= 4:
                pair = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort * 2)).contents
                langs.append((pair[0], pair[1]))
            langs += [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x041F, 0x04B0)]
            for lang, cp in langs:
                key = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                if version.VerQueryValueW(buf, key, ctypes.byref(ptr), ctypes.byref(ln)) and ln.value > 1:
                    s = ctypes.wstring_at(ptr.value, ln.value).strip("\0 ").strip()
                    if s:
                        return s
        except Exception:
            pass
        return ""

    def recycle_bin_count() -> int:
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(_SHQUERYRBINFO)
        if shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
            return 0
        return int(info.i64NumItems)

    def move_files(paths: list, folder: str):
        """Dosyaları klasöre taşı (Windows'un kendi taşıma işlemi: çakışmada sorar, geri alınabilir)."""
        op = _SHFILEOPSTRUCTW()
        op.wFunc = 1  # FO_MOVE
        op.pFrom = "\0".join(paths) + "\0\0"
        op.pTo = folder + "\0\0"
        op.fFlags = 0x0040  # FOF_ALLOWUNDO
        shell32.SHFileOperationW(ctypes.byref(op))

    def send_to_recycle_bin(paths: list):
        """Dosyaları Geri Dönüşüm Kutusu'na taşı (geri alınabilir)."""
        op = _SHFILEOPSTRUCTW()
        op.wFunc = 3  # FO_DELETE
        op.pFrom = "\0".join(paths) + "\0\0"
        op.fFlags = 0x0040 | 0x0010  # FOF_ALLOWUNDO | FOF_NOCONFIRMATION
        shell32.SHFileOperationW(ctypes.byref(op))

else:  # Windows dışında (test için) her şey sessizce pasif

    def exclude_from_capture(hwnd):
        return False

    def hide_taskbar(settings):
        pass

    def keep_taskbar_hidden():
        pass

    def show_taskbar(settings):
        pass

    def list_app_windows():
        return []

    def uwp_child_pid(h, host_pid):
        return host_pid

    def foreground_window():
        return 0

    def activate_window(h):
        pass

    def minimize_window(h):
        pass

    def close_window(h):
        pass

    def is_minimized(h):
        return False

    def window_title(h):
        return ""

    def open_start_menu():
        pass

    def foreground_blocks(own_mon, span_phys):
        return ""

    def monitor_at(x, y):
        return 0, None

    def key_combo(*vks):
        pass

    def show_primary_taskbar():
        return 0

    def taskbar_focused():
        return False

    def toggle_desktop():
        pass

    def thumb_register(dest_hwnd, src_hwnd):
        return None, (0, 0)

    def thumb_place(handle, x0, y0, x1, y1):
        pass

    def thumb_unregister(handle):
        pass

    def round_corners(hwnd):
        pass

    def is_window(h):
        return False

    def set_taskbar_invisible(on):
        pass

    def extract_icon(path, index, size):
        return None

    def stock_icon(siid, size):
        return None

    def window_icon(h, size):
        return None

    def file_description(path):
        return ""

    def recycle_bin_count():
        return 0

    def send_to_recycle_bin(paths):
        pass

    def move_files(paths, folder):
        pass

    def packaged_icon(aumid, size):
        return None

    def process_aumid(pid):
        return ""


# --------------------------------------------------------------------------- #
# Bekçi: program nasıl kapanırsa kapansın (Görev Yöneticisi, konsolu kapatmak, çökme)
# görev çubuğu geri gelsin. Ayrı, küçük bir işlem ana programın bitmesini bekler.
# --------------------------------------------------------------------------- #
WATCHDOG_ARG = "--taskbar-watchdog"


def start_watchdog(settings):
    pid = os.getpid()
    settings.setValue("dock/active_pid", pid)
    settings.sync()
    if not WIN:
        return
    if getattr(sys, "frozen", False):  # Notch.exe
        cmd = [sys.executable, WATCHDOG_ARG, str(pid)]
    else:
        exe = sys.executable
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        cmd = [pyw if os.path.isfile(pyw) else exe, os.path.join(os.path.dirname(os.path.abspath(__file__)), "notch.py"), WATCHDOG_ARG, str(pid)]
    try:
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: konsol kapansa da bekçi yaşamaya devam eder
        subprocess.Popen(cmd, creationflags=0x00000008 | 0x00000200, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def run_watchdog(pid: int, settings):
    """Ana program bitince, görev çubuğunu kendisi geri getirmediyse bekçi getirir."""
    try:
        psutil.Process(pid).wait()
    except psutil.NoSuchProcess:
        pass
    except Exception:
        return
    settings.sync()
    if settings.value("dock/active_pid", 0, type=int) == pid:
        show_taskbar(settings)


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def resolve_shortcut(path: str) -> str:
    """.lnk kısayolunun hedefi (Qt, Windows kısayollarını sembolik bağlantı gibi çözer)."""
    if path.lower().endswith(".lnk"):
        target = QFileInfo(path).symLinkTarget()
        if target:
            return target
    return path


def default_pins() -> list:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    pins = [os.path.join(windir, "explorer.exe")]
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    browsers = [
        os.path.join(pf, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(local, r"Google\Chrome\Application\chrome.exe"),
        os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(pf, r"Mozilla Firefox\firefox.exe"),
    ]
    for b in browsers:
        if os.path.isfile(b):
            pins.append(b)
            break
    return pins


def network_kind() -> str:
    """'wifi' / 'ethernet' / '' (bağlantı yok)."""
    try:
        stats = psutil.net_if_stats()
    except Exception:
        return ""
    kind = ""
    for name, st in stats.items():
        if not st.isup:
            continue
        low = name.lower()
        if any(w in low for w in ("loopback", "vethernet", "virtual", "vmware", "bluetooth", "hyper-v", "tailscale", "vpn")):
            continue
        if any(w in low for w in ("wi-fi", "wifi", "wlan", "wireless", "kablosuz")):
            return "wifi"
        if "ethernet" in low or "yerel ağ" in low:
            kind = "ethernet"
    return kind


# --------------------------------------------------------------------------- #
# Dock öğeleri
# --------------------------------------------------------------------------- #
class DockItem:
    START, APP, SEP, TRASH, FOLDER = "start", "app", "sep", "trash", "folder"

    def __init__(self, kind: str, path: str = "", match: str = "", name: str = ""):
        self.kind = kind
        self.path = path  # başlatılacak dosya (.exe ya da .lnk)
        self.match = match or path  # açık pencereleri eşlemek için exe
        self.key = norm(self.match) if self.match else kind
        self.name = name
        self.image: QImage | None = None
        self.pinned = False
        self.windows = []  # öndekinden arkadakine hwnd listesi
        self.bounce_t = None  # zıplama başlangıcı (time.monotonic)

    @property
    def running(self) -> bool:
        return bool(self.windows)

    def base_w(self) -> float:
        return float(SEP_W if self.kind == self.SEP else ICON)

    def scalable(self) -> bool:
        return self.kind != self.SEP


_icon_cache = {}
_name_cache = {}
_icon_family = None


def icon_family() -> str:
    global _icon_family
    if _icon_family is None:
        fams = set(QFontDatabase.families())
        _icon_family = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _icon_family


def app_image(path: str, size: int, fallback_path: str = "") -> QImage | None:
    key = (norm(path), size)
    if key not in _icon_cache:
        img = extract_icon(path, 0, size) if path.lower().endswith(".exe") else None
        if img is None:
            icon = QFileIconProvider().icon(QFileInfo(fallback_path or path))
            pm = icon.pixmap(QSize(size, size))
            img = None if pm.isNull() else pm.toImage()
        _icon_cache[key] = img
    return _icon_cache[key]


def app_name(path: str) -> str:
    key = norm(path)
    if key not in _name_cache:
        name = file_description(path)
        if not name or len(name) > 40:
            name = os.path.splitext(os.path.basename(path))[0].replace("_", " ").title()
        _name_cache[key] = name
    return _name_cache[key]


def letter_icon(name: str, size: int) -> QImage:
    """Simgesi bulunamayan uygulamalar için baş harfli yuvarlak kare."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    hue = (sum(map(ord, name)) * 37) % 360
    g = QLinearGradient(0, 0, 0, size)
    g.setColorAt(0, QColor.fromHsv(hue, 120, 235))
    g.setColorAt(1, QColor.fromHsv(hue, 170, 175))
    path = QPainterPath()
    m = size * 0.06
    path.addRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.22, size * 0.22)
    p.fillPath(path, g)
    p.setPen(QColor(255, 255, 255))
    p.setFont(QFont("Segoe UI", max(6, int(size * 0.36)), QFont.Weight.DemiBold))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, (name[:1] or "?").upper())
    p.end()
    return img


def start_icon(size: int) -> QImage:
    """Başlat düğmesi: degrade zemin üzerinde dört yuvarlak kare."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    m = size * 0.06
    bg = QPainterPath()
    bg.addRoundedRect(QRectF(m, m, size - 2 * m, size - 2 * m), size * 0.24, size * 0.24)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor(80, 170, 255))
    g.setColorAt(1, QColor(40, 90, 230))
    p.fillPath(bg, g)
    hl = QLinearGradient(0, m, 0, size * 0.55)
    hl.setColorAt(0, QColor(255, 255, 255, 70))
    hl.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillPath(bg, hl)
    q = size * 0.17
    gap = size * 0.05
    c = size / 2.0
    for dx in (-1, 1):
        for dy in (-1, 1):
            x = c + (gap / 2 if dx > 0 else -gap / 2 - q)
            y = c + (gap / 2 if dy > 0 else -gap / 2 - q)
            sq = QPainterPath()
            sq.addRoundedRect(QRectF(x, y, q, q), q * 0.22, q * 0.22)
            p.fillPath(sq, QColor(255, 255, 255, 240))
    p.end()
    return img


# ---- Başlat menüsündeki programlar ("Uygulama ekle" için) ------------------------
_SKIP_WORDS = ("uninstall", "kaldır", "readme", "help", "yardım", "website", "web site", "documentation", "release notes")


def start_menu_apps() -> list:
    """Başlat menüsü kısayolları: [(ad, .lnk yolu, hedef exe), ...] ada göre sıralı, tekrarsız."""
    dirs = [
        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
    ]
    found = {}
    for base in dirs:
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for f in files:
                if not f.lower().endswith(".lnk"):
                    continue
                name = f[:-4]
                low = name.lower()
                if any(w in low for w in _SKIP_WORDS):
                    continue
                lnk = os.path.join(root, f)
                target = resolve_shortcut(lnk)
                if not target.lower().endswith(".exe") or not os.path.isfile(target):
                    continue
                k = norm(target)
                if k not in found or len(name) < len(found[k][0]):
                    found[k] = (name, lnk, target)
    return sorted(found.values(), key=lambda t: t[0].casefold())


AUMID = "aumid:"  # Store uygulamaları için eşleşme ön eki
FOLDER = "folder:"  # dock'taki klasör yığınları için eşleşme ön eki
_store_apps = None  # [(ad, kimlik)] - ilk okumadan sonra önbellekte


def store_apps() -> list:
    """Başlat menüsündeki Store (paket) uygulamaları: [(ad, kimlik), ...]. Yavaş (~1-2 sn): arka planda çağırın."""
    global _store_apps
    if not WIN:
        return []
    cmd = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "Get-StartApps | Where-Object { $_.AppID -like '*!*' } | Select-Object Name, AppID | ConvertTo-Json -Compress"
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            timeout=20,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        ).stdout.decode("utf-8", "replace").strip()
        import json

        data = json.loads(out) if out else []
        if isinstance(data, dict):
            data = [data]
        _store_apps = sorted(((d["Name"], d["AppID"]) for d in data if d.get("AppID")), key=lambda t: t[0].casefold())
    except Exception:
        _store_apps = _store_apps or []
    return _store_apps


def load_store_apps_async():
    import threading

    threading.Thread(target=store_apps, daemon=True).start()


def store_app_name(aumid: str) -> str:
    for name, a in _store_apps or []:
        if a.lower() == aumid.lower():
            return name
    return ""


# --------------------------------------------------------------------------- #
# Cam pencere temeli
# --------------------------------------------------------------------------- #
_WIN_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
)


def blur_image(img: QImage, factor: int = 12) -> QImage:
    """Hızlı bulanıklaştırma: iki adımda küçült, iki adımda büyüt (yumuşak, kutu bulanıklığına benzer)."""
    w, h = img.width(), img.height()
    if w < 4 or h < 4:
        return img
    smooth = Qt.TransformationMode.SmoothTransformation
    keep = Qt.AspectRatioMode.IgnoreAspectRatio
    mid = img.scaled(max(1, w // 4), max(1, h // 4), keep, smooth)
    small = mid.scaled(max(1, w // factor), max(1, h // factor), keep, smooth)
    mid = small.scaled(max(1, w // 4), max(1, h // 4), keep, smooth)
    return mid.scaled(w, h, keep, smooth)


class GlassWindow(QWidget):
    """Arkasını yakalayıp bulanıklaştıran cam pencere. Pencere ekran yakalamasından hariç tutulur,
    böylece yakalanan görüntüde kendisi yoktur, sadece arkasındaki her şey vardır."""

    def __init__(self, screen):
        super().__init__(None, _WIN_FLAGS)
        self.screen_ = screen
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.excluded = None  # ekran yakalamasından hariç tutulabildi mi (None = henüz denenmedi)
        self.backdrop = None  # bulanık arka plan (QImage)
        self.backdrop_rect = QRect()  # yakalandığı yer (global, mantıksal piksel)

    def showEvent(self, e):
        super().showEvent(e)
        if self.excluded is None:
            self.excluded = exclude_from_capture(int(self.winId()))
        self.refresh_backdrop()

    def refresh_backdrop(self):
        pass

    def capture(self, strip: QRect):
        """Ekranın verilen (global) şeridini yakala ve bulanıklaştır."""
        if not self.excluded:
            return
        sg = self.screen_.geometry()
        pm = self.screen_.grabWindow(0, strip.x() - sg.x(), strip.y() - sg.y(), strip.width(), strip.height())
        if pm.isNull():
            return
        self.backdrop = blur_image(pm.toImage(), getattr(self, "blur_factor", 12))
        self.backdrop_rect = QRect(strip)
        self.update()

    def paint_glass(self, p: QPainter, plate: QRectF, radius: float):
        path = QPainterPath()
        path.addRoundedRect(plate, radius, radius)
        p.save()
        p.setClipPath(path)
        if self.backdrop is not None:
            # arka plan ekranda sabit durur; dock kayarken cam üzerinden geçiyormuş gibi görünür
            tl = self.mapFromGlobal(self.backdrop_rect.topLeft())
            p.drawImage(QRectF(tl.x(), tl.y(), self.backdrop_rect.width(), self.backdrop_rect.height()), self.backdrop)
            p.fillPath(path, THEME.tint(92))  # cam tonu (koyu / açık tema)
        else:
            p.fillPath(path, QColor(28, 28, 34, 220))  # yakalama yoksa (eski Windows) koyu yarı saydam
        hl = QLinearGradient(0, plate.top(), 0, plate.bottom())  # üstten süzülen ışık
        hl.setColorAt(0.0, QColor(255, 255, 255, 40))
        hl.setColorAt(0.5, QColor(255, 255, 255, 10))
        hl.setColorAt(1.0, QColor(255, 255, 255, 4))
        p.fillPath(path, hl)
        p.restore()
        # açık zeminlerde de belli olsun: dışta koyu, içte parlak ince kenar
        p.setPen(QPen(QColor(0, 0, 0, 55), 1.0))
        p.drawPath(path)
        inner = QPainterPath()
        inner.addRoundedRect(plate.adjusted(1, 1, -1, -1), radius - 1, radius - 1)
        edge = QLinearGradient(0, plate.top(), 0, plate.bottom())
        edge.setColorAt(0.0, QColor(255, 255, 255, 110))
        edge.setColorAt(1.0, QColor(255, 255, 255, 30))
        p.setPen(QPen(edge, 1.0))
        p.drawPath(inner)

    def cursor_near(self, pad: int = 6) -> bool:
        return self.isVisible() and self.geometry().adjusted(-pad, -pad, pad, pad).contains(QCursor.pos())


# --------------------------------------------------------------------------- #
# Sağ alttaki saat / tepsi kutusu
# --------------------------------------------------------------------------- #
GLYPH_CHEVRON = "\ue70e"
GLYPH_WIFI = "\ue701"
GLYPH_ETHERNET = "\ue839"
GLYPH_MUTE = "\ue74f"
GLYPH_VOLUME = ["\ue992", "\ue993", "\ue994", "\ue995"]  # 0 / 1-33 / 34-66 / 67-100
GLYPH_BATTERY = 0xEBA0  # +0..10 (şarjda +11)


class StatusPill(GlassWindow):
    """Sağ altta: ^ (tepsi), Wi-Fi / ses / pil (hızlı ayarlar), saat ve tarih (bildirimler)."""

    def __init__(self, dock: "Dock", screen, bar: "DockBar"):
        super().__init__(screen)
        self.dock = dock
        self.bar = bar
        self.segs = []  # [(tür, QRectF)]
        self.hover_seg = None
        self.pressed_seg = None
        self.total_w = 100
        self.geom = None
        self.time_font = QFont("Segoe UI", 9)
        self.date_font = QFont("Segoe UI", 8)
        self.icon_font = QFont(icon_family() or "Segoe UI", 11)

    def is_primary(self) -> bool:
        return self.screen_ is QGuiApplication.primaryScreen()

    def glyphs(self) -> list:
        st = self.dock.status
        out = []
        net = st.get("net")
        out.append((GLYPH_ETHERNET if net == "ethernet" else GLYPH_WIFI, 255 if net else 90))
        vol, muted = st.get("vol", (None, False))
        if vol is not None:
            if muted or vol == 0:
                out.append((GLYPH_MUTE, 255))
            else:
                out.append((GLYPH_VOLUME[min(3, 1 + (vol - 1) // 33)], 255))
        bat = st.get("battery")
        if bat is not None:
            pct, plugged = bat
            out.append((chr(GLYPH_BATTERY + min(10, int(pct) // 10) + (11 if plugged else 0)), 255))
        return out

    def build(self):
        h = PLATE_H
        top, sh = 5.0, h - 10.0
        x = 5.0
        segs = []
        if self.is_primary():
            segs.append(("tray", QRectF(x, top, 30, sh)))
            x += 32
        qw = len(self.glyphs()) * 22 + 14
        segs.append(("quick", QRectF(x, top, qw, sh)))
        x += qw + 2
        now = time.localtime()
        fm_t, fm_d = QFontMetrics(self.time_font), QFontMetrics(self.date_font)
        tw = max(fm_t.horizontalAdvance(time.strftime("%H:%M", now)), fm_d.horizontalAdvance(time.strftime("%d.%m.%Y", now))) + 22
        segs.append(("clock", QRectF(x, top, tw, sh)))
        x += tw + 3
        segs.append(("desktop", QRectF(x, top, 12, sh)))  # Windows'taki gibi sağ uçta: masaüstünü göster
        x += 12 + 4
        self.segs = segs
        self.total_w = int(math.ceil(x))

    def place(self):
        self.build()
        g = self.screen_.geometry()
        w, h = self.total_w, PLATE_H
        x = g.x() + g.width() - MARGIN - 2 - w
        y = g.y() + g.height() - MARGIN - h
        geom = (x, y, w, h)
        off = self.bar.slide_offset()
        if geom != self.geom:
            self.geom = geom
            self.setGeometry(x, y + off, w, h)
            if self.isVisible():
                self.refresh_backdrop()
        self.update()

    def refresh_backdrop(self):
        if self.geom:
            x, y, w, h = self.geom
            self.capture(QRect(x, y, w, h + MARGIN))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint_glass(p, QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), RADIUS)
        for kind, r in self.segs:
            if kind == self.hover_seg:
                path = QPainterPath()
                path.addRoundedRect(r, 8, 8)
                p.fillPath(path, THEME.fg(46 if kind == self.pressed_seg else 26))
            if kind == "tray":
                p.setFont(self.icon_font)
                p.setPen(THEME.fg(230))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, GLYPH_CHEVRON)
            elif kind == "quick":
                p.setFont(self.icon_font)
                x = r.x() + 7
                for g, a in self.glyphs():
                    p.setPen(THEME.fg(a))
                    p.drawText(QRectF(x, r.y(), 22, r.height()), Qt.AlignmentFlag.AlignCenter, g)
                    x += 22
            elif kind == "desktop":
                p.setPen(QPen(THEME.fg(70 if kind == self.hover_seg else 40), 1.2))
                p.drawLine(QPointF(r.x() + 1.5, r.y() + 8), QPointF(r.x() + 1.5, r.bottom() - 8))
            elif kind == "clock":
                now = time.localtime()
                p.setPen(THEME.fg(240))
                p.setFont(self.time_font)
                half = r.height() / 2.0
                p.drawText(QRectF(r.x(), r.y() + half - 17, r.width() - 10, 17), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, time.strftime("%H:%M", now))
                p.setFont(self.date_font)
                p.setPen(THEME.fg(200))
                p.drawText(QRectF(r.x(), r.y() + half + 1, r.width() - 10, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, time.strftime("%d.%m.%Y", now))

    def _seg_at(self, pos):
        for kind, r in self.segs:
            if r.adjusted(-1, -5, 1, 5).contains(pos):
                return kind
        return None

    def mouseMoveEvent(self, e):
        s = self._seg_at(e.position())
        if s != self.hover_seg:
            self.hover_seg = s
            self.update()

    def leaveEvent(self, _e):
        self.hover_seg = self.pressed_seg = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.pressed_seg = self._seg_at(e.position())
            self.update()

    def mouseReleaseEvent(self, e):
        s = self._seg_at(e.position())
        pressed, self.pressed_seg = self.pressed_seg, None
        self.update()
        if e.button() != Qt.MouseButton.LeftButton or s is None or s != pressed:
            return
        if s == "tray":
            self.dock.reveal_tray()
        elif s == "quick":
            self.dock.toggle_quick(self.screen_)  # cam hızlı ayarlar paneli (quick.py)
        elif s == "clock":
            key_combo(0x5B, 0x4E)  # Win+N: bildirimler + takvim
        elif s == "desktop":
            toggle_desktop()  # masaüstünü göster / pencereleri geri getir

    def contextMenuEvent(self, e):
        self.dock.show_menu(self.bar, -1, e.globalPos())


# --------------------------------------------------------------------------- #
# Ekran başına bir dock çubuğu
# --------------------------------------------------------------------------- #
class DockBar(GlassWindow):
    """Bir ekranın dock'u: cam plaka, simgeler, büyüme efekti, isim etiketi, sürükle-bırak,
    akıllı gizleme. Saydam pikseller tıklamayı alttaki pencereye geçirir."""

    def __init__(self, dock: "Dock", screen):
        super().__init__(screen)
        self.dock = dock
        self.setAcceptDrops(True)
        fams = set(QFontDatabase.families())
        fam = "Segoe UI Variable Text" if "Segoe UI Variable Text" in fams else "Segoe UI"
        self.label_font = QFont(fam, 10, QFont.Weight.DemiBold)
        self.label_font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        # isim etiketi: yumuşakça belirir/kaybolur, simgeler arasında kayarak geçer
        self.label_alpha = 0.0
        self.label_cx = -1.0
        self.label_text = ""
        self.mouse_x = -1.0
        self.hover = 0.0  # büyüme miktarı 0-1 (yumuşak)
        self.hover_target = 0.0
        self.hover_index = -1
        self.pressed = -1
        self.xs, self.ws = [], []  # öğelerin o anki konum / genişlikleri
        self.plate_rect = QRect(0, 0, 10, PLATE_H)
        self.geom = None
        # gizlenme: 0 = görünür, 1 = tamamen aşağıda
        self.slide = 0.0
        self.shown = True
        self.last_inside = 0.0
        self.edge_since = None
        self.slide_anim = QVariantAnimation(self)
        self.slide_anim.valueChanged.connect(self._on_slide)
        self.slide_anim.finished.connect(self._on_slide_done)
        self.pill = StatusPill(dock, screen, self)
        # sürükleyerek sıralama / dışarı sürükleyerek kaldırma
        self._press_pos = None
        self._press_idx = -1
        self.drag_item = None
        self.drag_pos = QPointF()
        self.drag_off = QPointF()
        self.drag_out = False

    # ---- yerleşim ------------------------------------------------------------------
    def slide_offset(self) -> int:
        return int(self.slide * (WIN_H + MARGIN + 4))

    def place(self):
        g = self.screen_.geometry()
        w = int(self.dock.base_width()) + 2 * EXTRA_W
        x = g.x() + (g.width() - w) // 2
        y = g.y() + g.height() - MARGIN - WIN_H
        geom = (x, y, w, WIN_H)
        if geom != self.geom:
            self.geom = geom
            self.setGeometry(x, y + self.slide_offset(), w, WIN_H)
            if self.isVisible():
                self.refresh_backdrop()
        self.pill.place()
        self.layout()

    def refresh_backdrop(self):
        if self.geom:
            x, y, w, h = self.geom  # tüm pencere: plaka + üstteki isim etiketi alanı
            self.capture(QRect(x, y, w, h + MARGIN))

    def layout(self):
        """Simgelerin konum ve boyutlarını fare konumuna göre hesapla (macOS büyütmesi).
        İmlecin altındaki nokta yerinde kalacak şekilde kaydırılır, böylece simgeler kaçmaz."""
        items = self.dock.items
        if not items:
            return
        win_w = self.width()
        base_w = self.dock.base_width()
        left0 = (win_w - base_w) / 2.0 + PAD_X
        bx = []
        x = left0
        for it in items:
            bx.append(x)
            x += it.base_w() + GAP
        right0 = x - GAP
        mx = self.mouse_x
        radius = RANGE * (ICON + GAP)
        h = self.hover
        widths = []
        for it, b in zip(items, bx):
            s = 1.0
            if it.scalable() and h > 0:
                dist = abs(mx - (b + it.base_w() / 2.0))
                if dist < radius:
                    s = 1.0 + (MAG - 1.0) * h * (math.cos(math.pi * dist / radius) + 1.0) / 2.0
            widths.append(it.base_w() * s)
        rel = []
        x = 0.0
        for w in widths:
            rel.append(x)
            x += w + GAP
        total = x - GAP
        # çapa: imlecin taban yerleşimdeki yeri, büyümüş yerleşimde de imlecin altında kalsın
        mc = min(max(mx, left0), right0 - 0.001)
        offset = left0
        for i, b in enumerate(bx):
            slot = items[i].base_w() + GAP
            if b <= mc < b + slot or i == len(items) - 1:
                f = max(0.0, min(1.0, (mc - b) / slot))
                offset = mc - (rel[i] + f * (widths[i] + GAP))
                break
        offset = max(PAD_X + 1.0, min(win_w - PAD_X - 1.0 - total, offset))
        self.xs = [offset + r for r in rel]
        self.ws = widths
        self.hover_index = -1
        if h > 0:
            for i, (x0, w) in enumerate(zip(self.xs, self.ws)):
                if x0 - GAP / 2 <= mx < x0 + w + GAP / 2:
                    self.hover_index = i
        plate = QRect(int(math.floor(offset - PAD_X)), 0, 0, PLATE_H)
        plate.setRight(int(math.ceil(offset + total + PAD_X)) - 1)
        self.plate_rect = plate

    def index_at(self, pos: QPointF) -> int:
        x, y = pos.x(), pos.y()
        if y < self.height() - PLATE_H - ICON * (MAG - 1) - 6:
            return -1
        for i, it in enumerate(self.dock.items):
            if i < len(self.xs) and it.kind != DockItem.SEP and self.xs[i] - GAP / 2 <= x < self.xs[i] + self.ws[i] + GAP / 2:
                return i
        return -1

    # ---- çizim ---------------------------------------------------------------------
    def paintEvent(self, _e):
        d = self.dock
        if len(self.xs) != len(d.items):
            self.layout()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        plate = self.plate_rect
        top = self.height() - PLATE_H
        # büyürken simgelerin üstündeki boşluğa neredeyse görünmez dolgu: fare oradayken de olayları alsın
        if self.hover > 0.01:
            zone = QRectF(plate.x(), top + PAD_TOP + ICON - ICON * (1 + (MAG - 1) * self.hover) - 4, plate.width(), PLATE_H)
            p.fillRect(zone, QColor(0, 0, 0, 1))
        self.paint_glass(p, QRectF(plate.x() + 0.5, top + 0.5, plate.width() - 1.0, PLATE_H - 1.0), RADIUS)

        base_y = top + PAD_TOP + ICON  # simgelerin alt kenarı
        now = time.monotonic()
        dot_y = self.height() - max(4.0, PAD_BOT * 0.42)
        for i, it in enumerate(d.items):
            x0, size = self.xs[i], self.ws[i]
            if it.kind == DockItem.SEP:
                p.setPen(QPen(THEME.fg(70), 1.0))
                p.drawLine(QPointF(x0 + 0.5, top + PAD_TOP + 5), QPointF(x0 + 0.5, base_y - 3))
                continue
            if it is self.drag_item:
                continue  # yeri boş kalsın; imleçle birlikte ayrıca çizilir
            lift = 0.0
            if it.bounce_t is not None:
                t = now - it.bounce_t
                if t <= 1.6 and not (it.running and t > 0.55):
                    lift = abs(math.sin(t * math.pi * 1.9)) * ICON * 0.32 * max(0.0, 1 - t / 1.6)
            if it.image is not None:
                if i == self.pressed:
                    p.setOpacity(0.62)
                p.drawImage(QRectF(x0, base_y - size - lift, size, size), it.image)
                p.setOpacity(1.0)
            badge = d.badge_for(it)
            if badge:  # okunmamış bildirim rozeti (sağ üst köşe)
                txt = "99+" if badge > 99 else str(badge)
                bf = QFont("Segoe UI", max(7, int(size * 0.2)), QFont.Weight.Bold)
                bh = max(15.0, size * 0.36)
                bw = max(bh, QFontMetrics(bf).horizontalAdvance(txt) + bh * 0.55)
                br = QRectF(x0 + size - bw * 0.72, base_y - size - lift - bh * 0.22, bw, bh)
                bp = QPainterPath()
                bp.addRoundedRect(br, bh / 2, bh / 2)
                p.fillPath(bp, QColor(235, 60, 55))
                p.setPen(QPen(QColor(255, 255, 255, 60), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(bp)
                p.setPen(QColor(255, 255, 255))
                p.setFont(bf)
                p.drawText(br, Qt.AlignmentFlag.AlignCenter, txt)
            # açık programın altındaki nokta / öndeki programın çizgisi
            if it.running:
                cx = x0 + size / 2.0
                p.setPen(Qt.PenStyle.NoPen)
                if d.is_active(it):
                    p.setBrush(THEME.fg(235))
                    p.drawRoundedRect(QRectF(cx - 6, dot_y - 1.5, 12, 3), 1.5, 1.5)
                else:
                    p.setBrush(THEME.fg(170))
                    p.drawEllipse(QPointF(cx, dot_y), 1.8, 1.8)

        # sürüklenen simge
        if self.drag_item is not None and self.drag_item.image is not None:
            size = ICON * 1.12
            tl = self.drag_pos - self.drag_off
            r = QRectF(tl.x(), tl.y(), size, size)
            p.setOpacity(0.45 if self.drag_out else 0.95)
            p.drawImage(r, self.drag_item.image)
            p.setOpacity(1.0)
            if self.drag_out:  # bırakınca kaldırılacak: kırmızı eksi işareti
                c = QPointF(r.right() - 4, r.top() + 4)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(235, 60, 55))
                p.drawEllipse(c, 9, 9)
                p.setPen(QPen(QColor(255, 255, 255), 2.2))
                p.drawLine(QPointF(c.x() - 4.5, c.y()), QPointF(c.x() + 4.5, c.y()))

        # isim etiketi (buzlu cam, sabit yükseklikte)
        if self.label_alpha > 0.01 and self.label_text and self.label_cx >= 0:
            fm = QFontMetrics(self.label_font)
            text = fm.elidedText(self.label_text, Qt.TextElideMode.ElideRight, 280)
            tw, th = fm.horizontalAdvance(text) + 28.0, 30.0
            ty = base_y - ICON * MAG - th - 8  # büyüyen simgenin üstünde, hep aynı yükseklikte
            lx = max(4.0, min(self.width() - tw - 4.0, self.label_cx - tw / 2.0))
            r = QRectF(lx, ty, tw, th)
            a = self.label_alpha
            p.save()
            p.setOpacity(a)
            p.translate(0, (1.0 - a) * 6)  # belirirken hafifçe yukarı kayar
            for i, al in ((3, 10), (2, 16), (1, 24)):  # yumuşak gölge
                sh = QPainterPath()
                sh.addRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), 10 + i, 10 + i)
                p.fillPath(sh, QColor(0, 0, 0, al))
            self.paint_glass(p, r, 10)
            dark = QPainterPath()  # yazı her zeminde okunsun: biraz daha yoğun cam
            dark.addRoundedRect(r.adjusted(1, 1, -1, -1), 9, 9)
            p.fillPath(dark, THEME.overlay(120))
            p.setFont(self.label_font)
            p.setPen(QColor(0, 0, 0, 90) if THEME.dark else QColor(255, 255, 255, 120))  # okunurluk için hafif gölge
            p.drawText(r.translated(0, 1), Qt.AlignmentFlag.AlignCenter, text)
            p.setPen(THEME.fg(250))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
            p.restore()

    # ---- animasyon -----------------------------------------------------------------
    def set_hovering(self, on: bool):
        if on:
            self.last_inside = time.monotonic()
            if self.mouse_x < 0:
                self.mouse_x = self.mapFromGlobal(QCursor.pos()).x()
        self.hover_target = 1.0 if on else 0.0
        self.dock.request_frame()

    def frame_step(self, dt: float) -> bool:
        """Bir animasyon karesi; hâlâ hareket varsa True."""
        k = 1.0 - math.exp(-dt * 16.0)
        self.hover += (self.hover_target - self.hover) * k
        if abs(self.hover - self.hover_target) < 0.002:
            self.hover = self.hover_target
        if self.hover == 0.0 and self.hover_target == 0.0:
            self.mouse_x = -1.0
        self.layout()
        moving = self.hover != self.hover_target
        # isim etiketi
        d = self.dock
        hi = self.hover_index
        show = (
            self.hover > 0.5
            and 0 <= hi < len(d.items)
            and d.items[hi].kind != DockItem.SEP
            and self.pressed < 0
            and self.drag_item is None
            and not d.preview_showing_for(self)
            and not d.menu_open
        )
        if show:
            target_cx = self.xs[hi] + self.ws[hi] / 2.0
            self.label_text = d.label_for(d.items[hi])
            if self.label_alpha < 0.05 or self.label_cx < 0:
                self.label_cx = target_cx  # görünmezken doğrudan yerine geç
            else:
                self.label_cx += (target_cx - self.label_cx) * (1.0 - math.exp(-dt * 22.0))
            if abs(self.label_cx - target_cx) > 0.3:
                moving = True
        ta = 1.0 if show else 0.0
        self.label_alpha += (ta - self.label_alpha) * (1.0 - math.exp(-dt * (18.0 if show else 24.0)))
        if abs(self.label_alpha - ta) < 0.01:
            self.label_alpha = ta
        else:
            moving = True
        self.update()
        return moving

    # ---- akıllı gizleme --------------------------------------------------------------
    def _blocked(self) -> str:
        if not WIN or not self.geom:
            return ""
        g = self.screen_.geometry()
        dpr = self.screen_.devicePixelRatio()
        # Qt'de ekranın sol üst köşesi fiziksel koordinattadır, boyutu mantıksaldır
        mon, m = monitor_at(g.x() + g.width() * dpr / 2, g.y() + g.height() * dpr / 2)
        if m is None:
            return ""
        p = self.plate_rect
        gx = self.geom[0] - g.x()
        span = (m.left + (gx + p.x()) * dpr, m.left + (gx + p.x() + p.width()) * dpr, m.bottom - (PLATE_H + MARGIN) * dpr)
        return foreground_blocks(mon, span)

    def _cursor_in_zone(self) -> bool:
        if not self.geom:
            return False
        pos = QCursor.pos()
        x, y, w, h = self.geom
        p = self.plate_rect
        zone = QRect(x + p.x() - 10, y + h - PLATE_H - 20, p.width() + 20, PLATE_H + MARGIN + 30)
        return zone.contains(pos) and self.shown

    def check_visibility(self, now: float):
        d = self.dock
        blocked = self._blocked() if d.smart_hide else ""
        inside = self._cursor_in_zone() or self.pill.cursor_near() or d.menu_open or self.pressed >= 0
        if inside:
            self.last_inside = now
        if blocked:
            if self.shown:
                if not inside and now - self.last_inside > 0.6:
                    self.slide_to(True)
            else:
                # gizliyken: fare ekranın en alt kenarına gelirse geri çıkar
                g = self.screen_.geometry()
                pos = QCursor.pos()
                at_edge = g.contains(pos) and pos.y() >= g.y() + g.height() - 2
                if not at_edge:
                    self.edge_since = None
                elif self.edge_since is None:
                    self.edge_since = now
                elif now - self.edge_since >= 0.1:
                    self.edge_since = None
                    self.last_inside = now
                    self.slide_to(False)
        elif not self.shown:
            self.slide_to(False)

    def slide_to(self, hidden: bool):
        running = self.slide_anim.state() == QVariantAnimation.State.Running
        if hidden == (not self.shown) and not running:
            return
        self.shown = not hidden
        self.slide_anim.stop()
        # Ayarlarken sinyali sustur: duran animasyonun saati bir önceki animasyonun sonunda kalıyor,
        # yeni bitiş değeri girilince Qt o ana göre değeri hemen yayınlıyor ve dock bir an hedefe
        # atlayıp geri dönüyordu (açılırken "önce gelip gidip sonra kayarak gelme" hatası).
        self.slide_anim.blockSignals(True)
        self.slide_anim.setStartValue(self.slide)
        self.slide_anim.setEndValue(1.0 if hidden else 0.0)
        self.slide_anim.setDuration(220 if hidden else 260)
        self.slide_anim.setEasingCurve(QEasingCurve.Type.InCubic if hidden else QEasingCurve.Type.OutCubic)
        self.slide_anim.setCurrentTime(0)
        self.slide_anim.blockSignals(False)
        if not hidden and not self.isVisible():
            self.show()
            self.pill.show()
            self.refresh_backdrop()
            self.pill.refresh_backdrop()
        self.slide_anim.start()

    def _on_slide(self, v):
        self.slide = float(v)
        if self.geom:
            x, y, _, _ = self.geom
            self.move(x, y + self.slide_offset())
        if self.pill.geom:
            x, y, _, _ = self.pill.geom
            self.pill.move(x, y + self.slide_offset())

    def _on_slide_done(self):
        if not self.shown:
            self.hide()
            self.pill.hide()
            self.hover = self.hover_target = 0.0
            self.layout()

    def show_all(self):
        self.show()
        self.pill.show()
        self.place()

    def close_all(self):
        self.slide_anim.stop()
        self.pill.close()
        self.close()
        self.pill.deleteLater()
        self.deleteLater()

    # ---- fare ----------------------------------------------------------------------
    def enterEvent(self, _e):
        self.set_hovering(True)

    def leaveEvent(self, _e):
        self.set_hovering(False)

    def mouseMoveEvent(self, e):
        self.mouse_x = e.position().x()
        self.set_hovering(True)
        if e.buttons() & Qt.MouseButton.LeftButton and self._press_idx >= 0:
            self._drag_move(e.position())

    def mousePressEvent(self, e):
        idx = self.index_at(e.position())
        if e.button() == Qt.MouseButton.LeftButton and idx >= 0:
            self.pressed = idx
            self._press_pos = e.position()
            self._press_idx = idx
            self.update()
            self.dock.request_frame()

    # ---- sürükle: sırala / dışarı çek = kaldır --------------------------------------
    def _drag_move(self, pos: QPointF):
        d = self.dock
        if self.drag_item is None:
            if (pos - self._press_pos).manhattanLength() < 8:
                return
            it = d.items[self._press_idx] if self._press_idx < len(d.items) else None
            if it is None or it.kind != DockItem.APP:
                self._press_idx = -1
                return
            self.drag_item = it
            self.pressed = -1
            i = self._press_idx
            top = self.height() - PLATE_H + PAD_TOP + ICON - self.ws[i]
            self.drag_off = self._press_pos - QPointF(self.xs[i], top)
        self.drag_pos = pos
        # dock'un epey üstüne çekildiyse: bırakınca kaldırılacak
        self.drag_out = pos.y() < self.height() - PLATE_H - ICON * 0.9 and self.drag_item.pinned
        if not self.drag_out:
            # yeni yer: uygulamalar arasında imlece en yakın aralık
            apps = [k for k, x in enumerate(d.items) if x.kind == DockItem.APP]
            if apps:
                cur = d.items.index(self.drag_item)
                best = min(apps, key=lambda k: abs(self.xs[k] + self.ws[k] / 2 - pos.x()))
                if best != cur:
                    d.items.insert(best, d.items.pop(cur))
                    self.layout()
        self.update()
        d.request_frame()

    def _drag_finish(self):
        d = self.dock
        it, out = self.drag_item, self.drag_out
        over_trash = self.index_at(self.drag_pos) == d.items.index(d.trash_item)
        self.drag_item, self.drag_out, self._press_idx = None, False, -1
        if (out or over_trash) and it.pinned:
            d.unpin(it.match)  # dock'tan kaldır (program açıksa nokta ile sağda kalmaya devam eder)
        else:
            it.pinned = True  # sabitlenmemiş açık programı aralara taşıdıysan sabitlenir
            d.pinned = [(x.path, x.match, x.name if x.match.startswith(AUMID) else "")
                        for x in d.items if x.kind == DockItem.APP and x.pinned] + \
                       [(x.path, x.match, x.name) for x in d.items if x.kind == DockItem.FOLDER]
            d._save_pins()
            d._refresh_windows()
        self.update()

    def mouseReleaseEvent(self, e):
        d = self.dock
        if self.drag_item is not None and e.button() == Qt.MouseButton.LeftButton:
            self.pressed = -1
            self._drag_finish()
            return
        self._press_idx = -1
        idx = self.index_at(e.position())
        pressed, self.pressed = self.pressed, -1
        if e.button() == Qt.MouseButton.LeftButton and idx >= 0 and idx == pressed:
            d.activate(d.items[idx])
        elif e.button() == Qt.MouseButton.MiddleButton and idx >= 0:
            d.launch(d.items[idx])
        self.update()

    def contextMenuEvent(self, e):
        self.dock.show_menu(self, self.index_at(QPointF(e.pos())), e.globalPos())

    # ---- sürükle-bırak -------------------------------------------------------------
    @staticmethod
    def _drop_paths(e) -> list:
        md = e.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]

    def dragEnterEvent(self, e):
        if self._drop_paths(e):
            self.set_hovering(True)
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.mouse_x = e.position().x()
        self.dock.request_frame()
        e.acceptProposedAction()

    def dragLeaveEvent(self, _e):
        self.set_hovering(False)

    def dropEvent(self, e):
        paths = self._drop_paths(e)
        idx = self.index_at(e.position())
        self.set_hovering(False)
        if paths:
            self.dock.drop_files(idx, paths)
            e.acceptProposedAction()


# --------------------------------------------------------------------------- #
# Uygulama ekle: Başlat menüsündeki programlar içinde ara, tıkla = dock'a ekle
# --------------------------------------------------------------------------- #
class AppPicker(QWidget):
    def __init__(self, dock: "Dock"):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.dock = dock
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(380, 470)
        self.apps = []
        self._icon_queue = []
        self.icon_timer = QTimer(self)
        self.icon_timer.setInterval(0)
        self.icon_timer.timeout.connect(self._load_icons)
        self.store_timer = QTimer(self)
        self.store_timer.setInterval(150)
        self.store_timer.timeout.connect(self._poll_store)

        title = self.title_lbl = QLabel("Dock'a uygulama ekle")
        title.setStyleSheet("color: white; font: 600 11pt 'Segoe UI'; background: transparent;")
        hint = self.hint_lbl = QLabel("Tıkla = ekle  •  tekrar tıkla = kaldır  •  Enter = ilk sonucu ekle")
        hint.setStyleSheet("color: rgba(255,255,255,0.45); font: 8pt 'Segoe UI'; background: transparent;")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Ara… (örn. steam)")
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,0.08); color: white; border: 1px solid rgba(255,255,255,0.14);"
            " border-radius: 9px; padding: 7px 10px; font: 10pt 'Segoe UI'; selection-background-color: #3b7cff; }"
            "QLineEdit:focus { border: 1px solid rgba(110,160,255,0.8); }"
        )
        self.list = QListWidget()
        self.list.setIconSize(QSize(26, 26))
        self.list.setUniformItemSizes(True)
        self.list.setStyleSheet(
            "QListWidget { background: transparent; border: none; color: white; font: 10pt 'Segoe UI'; outline: none; }"
            "QListWidget::item { padding: 5px 6px; border-radius: 7px; }"
            "QListWidget::item:hover { background: rgba(255,255,255,0.08); }"
            "QListWidget::item:selected { background: rgba(80,140,255,0.35); color: white; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.25); border-radius: 3px; min-height: 30px; }"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        lay.addWidget(title)
        lay.addWidget(self.search)
        lay.addWidget(self.list, 1)
        lay.addWidget(hint)

        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._add_first)
        self.list.itemClicked.connect(self._toggle)
        self.list.itemActivated.connect(self._toggle)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 16, 16)
        p.fillPath(path, THEME.solid(246))
        p.setPen(QPen(THEME.fg(40), 1))
        p.drawPath(path)

    def _apply_style(self):
        t = THEME
        self.title_lbl.setStyleSheet(f"color: {t.css(255)}; font: 600 11pt 'Segoe UI'; background: transparent;")
        self.hint_lbl.setStyleSheet(f"color: {t.css(115)}; font: 8pt 'Segoe UI'; background: transparent;")
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {t.css(20)}; color: {t.css(255)}; border: 1px solid {t.css(36)};"
            " border-radius: 9px; padding: 7px 10px; font: 10pt 'Segoe UI'; selection-background-color: #3b7cff; }"
            "QLineEdit:focus { border: 1px solid rgba(110,160,255,0.8); }"
        )
        self.list.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; color: {t.css(255)}; font: 10pt 'Segoe UI'; outline: none; }}"
            "QListWidget::item { padding: 5px 6px; border-radius: 7px; }"
            f"QListWidget::item:hover {{ background: {t.css(20)}; }}"
            f"QListWidget::item:selected {{ background: rgba(80,140,255,0.35); color: {t.css(255)}; }}"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }"
            f"QScrollBar::handle:vertical {{ background: {t.css(64)}; border-radius: 3px; min-height: 30px; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
        )

    def open_on(self, screen):
        self._apply_style()
        # öğe verisi: (ad, başlatılacak, eşleşme, simge kaynağı)
        apps = [(name, lnk, target, target) for name, lnk, target in start_menu_apps()]
        self._fill(apps)
        if _store_apps is None:  # Store uygulamaları henüz okunmadı: arka planda oku, gelince ekle
            load_store_apps_async()
            self.store_timer.start()
        else:
            self._add_store_apps()
        self.search.clear()
        g = screen.geometry()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() + g.height() - self.height() - WIN_H - 10)
        self.show()
        self.activateWindow()
        self.search.setFocus()
        self.icon_timer.start()

    def _fill(self, apps):
        self.list.clear()
        self._icon_queue = []
        for app in sorted(apps, key=lambda a: a[0].casefold()):
            it = QListWidgetItem(app[0])
            it.setData(Qt.ItemDataRole.UserRole, app)
            it.setToolTip("Microsoft Store uygulaması" if app[2].startswith(AUMID) else app[2])
            self.list.addItem(it)
            self._icon_queue.append(it)
        self._refresh_marks()
        self._filter(self.search.text())
        if self._icon_queue:
            self.icon_timer.start()

    def _poll_store(self):
        if _store_apps is not None:
            self.store_timer.stop()
            self._add_store_apps()

    def _add_store_apps(self):
        apps = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]
        names = {a[0].casefold() for a in apps}
        for name, aumid in _store_apps or []:
            if name.casefold() not in names:  # aynı ad zaten kısayol olarak varsa tekrar ekleme
                apps.append((name, "shell:AppsFolder" + BS + aumid, AUMID + aumid, ""))
        if len(apps) != self.list.count():
            self._fill(apps)

    def _load_icons(self):
        prov = QFileIconProvider()
        for _ in range(12):
            if not self._icon_queue:
                self.icon_timer.stop()
                return
            it = self._icon_queue.pop(0)
            _name, _launch, match, icon_src = it.data(Qt.ItemDataRole.UserRole)
            if match.startswith(AUMID):
                img = packaged_icon(match[len(AUMID):], 32)
                if img is not None:
                    it.setIcon(QIcon(QPixmap.fromImage(img)))
            else:
                it.setIcon(prov.icon(QFileInfo(icon_src)))  # kısayol oku olmadan

    def _refresh_marks(self):
        keys = self.dock.pinned_keys()
        for i in range(self.list.count()):
            it = self.list.item(i)
            name, _launch, match, _src = it.data(Qt.ItemDataRole.UserRole)
            on = norm(match) in keys
            it.setText(f"{name}    ✓ dock'ta" if on else name)

    def _filter(self, text: str):
        q = text.strip().casefold()
        first = None
        for i in range(self.list.count()):
            it = self.list.item(i)
            name = it.data(Qt.ItemDataRole.UserRole)[0]
            hide = bool(q) and q not in name.casefold()
            it.setHidden(hide)
            if not hide and first is None:
                first = it
        if first is not None:
            self.list.setCurrentItem(first)

    def _add_first(self):
        it = self.list.currentItem()
        if it is not None and not it.isHidden():
            self._toggle(it)

    def _toggle(self, it):
        name, launch, match, _src = it.data(Qt.ItemDataRole.UserRole)
        if norm(match) in self.dock.pinned_keys():
            self.dock.unpin(match)
        else:
            self.dock.pin(launch, match, name if match.startswith(AUMID) else "")
        self._refresh_marks()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        elif e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.search.hasFocus():
            self.list.setFocus()
            self.list.keyPressEvent(e)
        else:
            super().keyPressEvent(e)


# --------------------------------------------------------------------------- #
# Klasör yığını: dock'taki klasöre tıklayınca içindeki son dosyalar
# --------------------------------------------------------------------------- #
class StackPopup(GlassWindow):
    COLS, CELL_W, CELL_H, PADDING, HEADER, FOOTER, LIMIT = 4, 100, 100, 16, 44, 44, 16

    def __init__(self, dock: "Dock"):
        super().__init__(QGuiApplication.primaryScreen())
        self.dock = dock
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.blur_factor = 30
        self.entries = []  # [(ad, yol, QImage)]
        self.cells = []
        self.folder = ""
        self.item = None
        self.hover = None
        self._icons = {}
        self._was_active = False
        self._closing = False
        self._base = QPoint()
        self.name_font = QFont("Segoe UI", 9)
        self.title_font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(lambda: self._closing and (self.hide(), setattr(self, "_closing", False)))

    def _icon(self, path: str) -> QImage:
        if path not in self._icons:
            pm = QFileIconProvider().icon(QFileInfo(path)).pixmap(QSize(96, 96))
            self._icons[path] = pm.toImage()
        return self._icons[path]

    def toggle(self, bar: "DockBar", idx: int):
        it = self.dock.items[idx]
        if self.isVisible() and not self._closing and self.item is it:
            self.close_stack()
            return
        self.open_for(bar, idx)

    def open_for(self, bar: "DockBar", idx: int):
        it = self.dock.items[idx]
        self.item, self.folder = it, it.path
        try:
            ents = [e for e in os.scandir(it.path) if not e.name.startswith(".") and e.name.lower() != "desktop.ini"]
            ents.sort(key=lambda e: e.stat().st_mtime, reverse=True)
        except Exception:
            ents = []
        self.total = len(ents)
        self.entries = [(e.name, e.path, self._icon(e.path)) for e in ents[: self.LIMIT]]
        n = max(1, len(self.entries))
        cols = min(self.COLS, n)
        rows = math.ceil(n / cols)
        P = self.PADDING
        w = int(max(300, cols * self.CELL_W + 2 * P))
        h = int(self.HEADER + rows * self.CELL_H + self.FOOTER + P)
        g = bar.screen_.geometry()
        cx = bar.x() + bar.xs[idx] + bar.ws[idx] / 2
        x = int(max(g.x() + 8, min(g.x() + g.width() - w - 8, cx - w / 2)))
        y = int(bar.y() + bar.height() - PLATE_H - 12 - h)
        self.screen_ = bar.screen_
        self._base = QPoint(x, y)
        self.setFixedSize(w, h)
        left = (w - cols * self.CELL_W) / 2
        self.cells = [(QRectF(left + (k % cols) * self.CELL_W, self.HEADER + (k // cols) * self.CELL_H, self.CELL_W, self.CELL_H), e)
                      for k, e in enumerate(self.entries)]
        self._closing = False
        self._was_active = False
        self.setWindowOpacity(0.0)
        self.move(x, y + 12)
        self.show()
        self.raise_()
        self.activateWindow()
        activate_window(int(self.winId()))
        self._run(0.0, 1.0, 170)

    def close_stack(self):
        if self.isVisible() and not self._closing:
            self._closing = True
            self._run(1.0, 0.0, 120)

    def _run(self, a, b, ms):
        self.anim.stop()
        self.anim.blockSignals(True)
        self.anim.setStartValue(a)
        self.anim.setEndValue(b)
        self.anim.setDuration(ms)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic if b > a else QEasingCurve.Type.InCubic)
        self.anim.setCurrentTime(0)
        self.anim.blockSignals(False)
        self.anim.start()

    def _on_anim(self, v):
        v = float(v)
        self.setWindowOpacity(v)
        self.move(self._base.x(), self._base.y() + int((1 - v) * 12))

    def refresh_backdrop(self):
        self.capture(QRect(self._base, self.size()))

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active:
                QTimer.singleShot(0, lambda: (not self.isActiveWindow()) and self.close_stack())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_stack()

    def _footer_rect(self) -> QRectF:
        return QRectF(self.PADDING - 6, self.height() - self.FOOTER + 4, 200, self.FOOTER - 12)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        self.paint_glass(p, r, 16)
        dark = QPainterPath()
        dark.addRoundedRect(r.adjusted(1, 1, -1, -1), 15, 15)
        p.fillPath(dark, THEME.overlay(110))
        p.setFont(self.title_font)
        p.setPen(THEME.fg(240))
        p.drawText(QRectF(self.PADDING + 2, 8, self.width() - 120, 30), Qt.AlignmentFlag.AlignVCenter, self.item.name if self.item else "")
        p.setFont(self.name_font)
        p.setPen(THEME.fg(140))
        p.drawText(QRectF(0, 8, self.width() - self.PADDING - 2, 30), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   f"{getattr(self, 'total', 0)} öğe")
        if not self.entries:
            p.drawText(QRectF(0, self.HEADER, self.width(), self.CELL_H), Qt.AlignmentFlag.AlignCenter, "Klasör boş")
        fm = QFontMetrics(self.name_font)
        for cell, (name, path, img) in self.cells:
            if self.hover == path:
                hp = QPainterPath()
                hp.addRoundedRect(cell.adjusted(4, 2, -4, -2), 10, 10)
                p.fillPath(hp, THEME.fg(30))
            ir = QRectF(cell.center().x() - 24, cell.y() + 10, 48, 48)
            p.drawImage(ir, img)
            p.setPen(THEME.fg(230))
            words, lines, cur = name.split(), [], ""
            for wd in words:
                t = (cur + " " + wd).strip()
                if fm.horizontalAdvance(t) <= cell.width() - 12 or not cur:
                    cur = t
                else:
                    lines.append(cur)
                    cur = wd
            if cur:
                lines.append(cur)
            for k, line in enumerate(lines[:2]):
                if k == 1 and len(lines) > 2:
                    line += " …"
                p.drawText(QRectF(cell.x() + 6, ir.bottom() + 4 + k * fm.height(), cell.width() - 12, fm.height()),
                           Qt.AlignmentFlag.AlignHCenter, fm.elidedText(line, Qt.TextElideMode.ElideRight, int(cell.width() - 12)))
        fr = self._footer_rect()
        if self.hover == "__footer__":
            fp = QPainterPath()
            fp.addRoundedRect(fr, 8, 8)
            p.fillPath(fp, THEME.fg(26))
        p.setPen(THEME.fg(220))
        p.drawText(fr.adjusted(10, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "Klasörde aç  ›")

    def _hit(self, pos):
        if self._footer_rect().contains(pos):
            return "__footer__"
        for cell, (_n, path, _i) in self.cells:
            if cell.contains(pos):
                return path
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if h != self.hover:
            self.hover = h
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        h = self._hit(e.position())
        if h is None:
            return
        try:
            os.startfile(self.folder if h == "__footer__" else h)
        except Exception:
            pass
        self.close_stack()


# --------------------------------------------------------------------------- #
# Canlı pencere önizlemeleri
# --------------------------------------------------------------------------- #
class WindowPreview(QWidget):
    """Açık programın simgesinin üstünde durunca: pencerelerinin canlı küçük resimleri.
    Tıkla = o pencereye geç, sağ üstteki × = pencereyi kapat."""

    TW, TH, PADDING, TITLE = 236, 148, 12, 28

    def __init__(self, dock: "Dock"):
        super().__init__(None, _WIN_FLAGS)
        self.dock = dock
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.title_font = QFont("Segoe UI", 9)
        self.cells = []  # [(hwnd, hücre QRectF, küçük resim tanıtıcısı)]
        self.item = None
        self.bar = None
        self.hover = None
        self._rounded = False

    def show_for(self, bar: "DockBar", idx: int):
        it = bar.dock.items[idx]
        wins = [h for h in it.windows if is_window(h)][:4]
        if not wins:
            return
        if self.isVisible() and self.item is it and [c[0] for c in self.cells] == wins:
            return
        self.hide_preview()
        self.item, self.bar = it, bar
        n = len(wins)
        P = self.PADDING
        w = int(n * self.TW + (n + 1) * P)
        h = int(self.TITLE + self.TH + 2 * P)
        g = bar.screen_.geometry()
        cx = bar.x() + bar.xs[idx] + bar.ws[idx] / 2
        x = int(max(g.x() + 8, min(g.x() + g.width() - w - 8, cx - w / 2)))
        y = int(bar.y() + bar.height() - PLATE_H - ICON * (MAG - 1) - h - 14)
        self.setGeometry(x, y, w, h)
        self.cells = [(hw, QRectF(P + k * (self.TW + P), P, self.TW, self.TITLE + self.TH), None) for k, hw in enumerate(wins)]
        self.show()
        if not self._rounded:
            round_corners(int(self.winId()))
            self._rounded = True
        dpr = self.devicePixelRatioF()
        cells = []
        for hw, cell, _t in self.cells:
            th, (sw, sh) = thumb_register(int(self.winId()), hw)
            if th and sw > 0 and sh > 0:
                area = QRectF(cell.x() + 6, cell.y() + self.TITLE, cell.width() - 12, self.TH - 8)
                k = min(area.width() / sw, area.height() / sh)
                tw, tht = sw * k, sh * k
                r = QRectF(area.center().x() - tw / 2, area.y() + (area.height() - tht) / 2, tw, tht)
                thumb_place(th, round(r.x() * dpr), round(r.y() * dpr), round(r.right() * dpr), round(r.bottom() * dpr))
            cells.append((hw, cell, th))
        self.cells = cells
        self.update()

    def hide_preview(self):
        for _hw, _cell, th in self.cells:
            if th:
                thumb_unregister(th)
        self.cells = []
        self.item = None
        self.hover = None
        self.hide()

    def contains_cursor(self) -> bool:
        return self.isVisible() and self.geometry().adjusted(-4, -4, 4, 24).contains(QCursor.pos())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), THEME.solid())
        p.setPen(QPen(THEME.fg(40), 1))
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))
        fm = QFontMetrics(self.title_font)
        for hw, cell, _th in self.cells:
            if self.hover == hw:
                path = QPainterPath()
                path.addRoundedRect(cell, 8, 8)
                p.fillPath(path, THEME.fg(26))
                # kapat düğmesi
                cr = self._close_rect(cell)
                cp = QPainterPath()
                cp.addRoundedRect(cr, 5, 5)
                p.fillPath(cp, QColor(196, 43, 28) if self._hover_close else THEME.fg(30))
                p.setPen(QPen(QColor(255, 255, 255), 1.4))
                c = cr.center()
                p.drawLine(QPointF(c.x() - 4, c.y() - 4), QPointF(c.x() + 4, c.y() + 4))
                p.drawLine(QPointF(c.x() + 4, c.y() - 4), QPointF(c.x() - 4, c.y() + 4))
            if self.item is not None and self.item.image is not None:
                p.drawImage(QRectF(cell.x() + 8, cell.y() + 6, 16, 16), self.item.image)
            p.setFont(self.title_font)
            p.setPen(THEME.fg(225))
            title = window_title(hw) or (self.item.name if self.item else "")
            p.drawText(QRectF(cell.x() + 30, cell.y() + 4, cell.width() - 64, 20), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(title, Qt.TextElideMode.ElideRight, int(cell.width() - 64)))

    _hover_close = False

    @staticmethod
    def _close_rect(cell: QRectF) -> QRectF:
        return QRectF(cell.right() - 28, cell.y() + 4, 22, 20)

    def _cell_at(self, pos):
        for hw, cell, _th in self.cells:
            if cell.contains(pos):
                return hw, cell
        return None, None

    def mouseMoveEvent(self, e):
        hw, cell = self._cell_at(e.position())
        hc = bool(cell is not None and self._close_rect(cell).contains(e.position()))
        if hw != self.hover or hc != self._hover_close:
            self.hover, self._hover_close = hw, hc
            self.update()

    def leaveEvent(self, _e):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        hw, cell = self._cell_at(e.position())
        if hw is None:
            return
        if self._close_rect(cell).contains(e.position()):
            close_window(hw)
            QTimer.singleShot(400, self.dock._refresh_windows)
            self.hide_preview()
            return
        self.hide_preview()
        activate_window(hw)
        QTimer.singleShot(150, self.dock._refresh_windows)


# --------------------------------------------------------------------------- #
class Dock:
    def __init__(self, settings, screen_fn, settings_menu: QMenu | None = None, volume_fn=None, volume=None):
        self.settings = settings
        self.screen_fn = screen_fn  # "sadece bir ekranda" seçiliyken dock'un duracağı ekran (çentikle aynı)
        self.settings_menu = settings_menu
        self.volume_fn = volume_fn  # () -> (yüzde ya da None, sessiz mi)
        self.volume = volume  # get / set / is_muted / set_muted (hızlı ayarlar kaydırıcısı için)
        self.enabled = False
        self._watchdog = False
        self.smart_hide = self.settings.value("dock/smart_hide", True, type=bool)
        self.all_screens = self.settings.value("dock/all_screens", True, type=bool)
        THEME.load(self.settings)
        self.size_key = self.settings.value("dock/size", "medium", type=str)
        if self.size_key not in SIZES:
            self.size_key = "medium"
        apply_size(SIZES[self.size_key][1])

        self.bars: list[DockBar] = []
        self.items: list[DockItem] = []
        self.pinned: list[tuple] = self._load_pins()  # [(başlatılacak, eşleşme: exe ya da "aumid:..", ad)]
        self.menu_open = False
        self.badges = {}  # uygulama kimliği (küçük harf) -> okunmamış sayısı (notif.py)
        self.status = {}
        self.tray_mode = False  # gizli simgeler paneli açılıyor (görev çubuğu bir an saydam açık)
        self._tray_prev_fg = 0
        self._tray_t0 = 0.0
        self._tray_retried = False
        self._fg = 0
        self._pid_exe = {}
        self._trash_full = None
        self._img_size = 128
        self.picker = None
        self.launcher = None
        self.quick = None
        self.preview = None
        self.stack = None
        self.previews_enabled = self.settings.value("dock/previews", True, type=bool)
        self._pv = (None, -1, 0.0, 0.0)  # (bar, öğe, üstünde durmaya başlama, dışarı çıkma zamanı)

        self.frame_timer = QTimer()
        self.frame_timer.setInterval(16)
        self.frame_timer.timeout.connect(self._frame)
        self._last_frame = time.monotonic()
        self.poll_timer = QTimer()  # açık pencereler, ekranlar, görev çubuğu
        self.poll_timer.setInterval(800)
        self.poll_timer.timeout.connect(self._poll)
        self.vis_timer = QTimer()  # akıllı gizleme / en alttan çağırma
        self.vis_timer.setInterval(120)
        self.vis_timer.timeout.connect(self._check_visibility)
        self.backdrop_timer = QTimer()  # camın arkasındaki görüntüyü tazele
        self.backdrop_timer.setInterval(250)
        self.backdrop_timer.timeout.connect(self._refresh_backdrops)
        self.status_timer = QTimer()  # saat, ağ, ses, pil
        self.status_timer.setInterval(1000)
        self.status_timer.timeout.connect(self._update_status)
        self._status_count = 0

        app = QGuiApplication.instance()
        app.screenAdded.connect(lambda *_: QTimer.singleShot(500, self._sync_bars))
        app.screenRemoved.connect(lambda *_: QTimer.singleShot(0, self._sync_bars))
        app.primaryScreenChanged.connect(lambda *_: QTimer.singleShot(0, self._sync_bars))

        self._build_static_items()
        load_store_apps_async()

    # ---- sabitlenenler ---------------------------------------------------------------
    def _load_pins(self) -> list:
        if not self.settings.contains("dock/pinned"):
            return [(p, p, "") for p in default_pins()]
        v = self.settings.value("dock/pinned", [])
        if isinstance(v, str):
            v = [v] if v else []
        out = []
        for entry in v or []:
            parts = str(entry).split("|")
            launch = parts[0]
            match = parts[1] if len(parts) > 1 and parts[1] else launch
            name = parts[2] if len(parts) > 2 else ""
            out.append((launch, match, name))
        return out

    def _save_pins(self):
        out = []
        for launch, match, name in self.pinned:
            if name:
                out.append(f"{launch}|{match}|{name}")
            else:
                out.append(launch if launch == match else f"{launch}|{match}")
        self.settings.setValue("dock/pinned", out)

    def pinned_keys(self) -> set:
        return {norm(m) for _, m, _ in self.pinned}

    def pin(self, launch: str, match: str = "", name: str = ""):
        match = match or launch
        if norm(match) in self.pinned_keys():
            return
        self.pinned.append((launch, match, name))
        self._save_pins()
        self._refresh_windows()

    def unpin(self, match: str):
        k = norm(match)
        self.pinned = [(l, m, n) for l, m, n in self.pinned if norm(m) != k]
        self._save_pins()
        self._refresh_windows()

    def toggle_pin(self, it: DockItem):
        if it.key in self.pinned_keys():
            self.unpin(it.match)
        else:
            self.pin(it.path, it.match, it.name if it.match.startswith(AUMID) else "")

    # ---- ayarlar ---------------------------------------------------------------------
    def set_settings_menu(self, menu: QMenu):
        self.settings_menu = menu

    def set_smart_hide(self, on: bool):
        self.smart_hide = on
        self.settings.setValue("dock/smart_hide", on)

    def set_previews(self, on: bool):
        self.previews_enabled = on
        self.settings.setValue("dock/previews", on)
        if not on and self.preview is not None:
            self.preview.hide_preview()

    def set_all_screens(self, on: bool):
        self.all_screens = on
        self.settings.setValue("dock/all_screens", on)
        self._sync_bars()

    def set_size(self, key: str):
        if key not in SIZES:
            return
        self.size_key = key
        self.settings.setValue("dock/size", key)
        apply_size(SIZES[key][1])
        for bar in self.bars:
            bar.geom = None
            bar.pill.geom = None
            bar.place()
            bar.update()

    def set_theme(self, mode: str | None = None, accent: str | None = None):
        if mode is not None:
            THEME.mode = mode
            self.settings.setValue("theme/mode", mode)
        if accent is not None:
            THEME.accent_key = accent
            self.settings.setValue("theme/accent", accent)
        THEME._sys = (0.0, False, None)  # sistem ayarını hemen yeniden oku
        for bar in self.bars:
            bar.update()
            bar.pill.update()
        for w in (self.launcher, self.quick, self.stack, self.picker, self.preview):
            if w is not None:
                w.update()

    def add_menu_actions(self, menu: QMenu):
        """Tepsi menüsüne dock ayarlarını ekle (aynı menü dock'un sağ tık menüsünde de görünür)."""
        menu.addSeparator()
        act = menu.addAction("Dock (görev çubuğu yerine)")
        act.setCheckable(True)
        act.setChecked(self.enabled)
        act.toggled.connect(lambda on: self.enable() if on else self.disable())
        act = menu.addAction("Dock'u akıllı gizle (pencere üstüne gelince, en alta gidince çıkar)")
        act.setCheckable(True)
        act.setChecked(self.smart_hide)
        act.toggled.connect(self.set_smart_hide)
        act = menu.addAction("Pencere önizlemeleri (açık programın simgesinde durunca canlı görüntü)")
        act.setCheckable(True)
        act.setChecked(self.previews_enabled)
        act.toggled.connect(self.set_previews)
        act = menu.addAction("Dock tüm ekranlarda")
        act.setCheckable(True)
        act.setChecked(self.all_screens)
        act.toggled.connect(self.set_all_screens)
        from PySide6.QtGui import QActionGroup

        size_menu = menu.addMenu("Dock boyutu")

        group = QActionGroup(size_menu)
        group.setExclusive(True)
        for key, (label, _px) in SIZES.items():
            a = size_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(key == self.size_key)
            a.triggered.connect(lambda _=False, k=key: self.set_size(k))
            group.addAction(a)
        size_menu.setProperty("_group", group)  # grup silinmesin
        theme_menu = menu.addMenu("Tema")
        tg = QActionGroup(theme_menu)
        for key, label in THEME.MODES.items():
            a = theme_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(THEME.mode == key)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(mode=k))
            tg.addAction(a)
        theme_menu.setProperty("_group", tg)
        acc_menu = menu.addMenu("Vurgu rengi")
        ag = QActionGroup(acc_menu)
        for key, (label, _rgb) in THEME.ACCENTS.items():
            a = acc_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(THEME.accent_key == key)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(accent=k))
            ag.addAction(a)
        acc_menu.setProperty("_group", ag)
        menu.addAction("Dock'a uygulama ekle…", self.open_picker)
        menu.addAction("Dock'a klasör ekle…", self.ask_folder)
        menu.addSeparator()

    # ---- aç / kapat --------------------------------------------------------------------
    def enable(self):
        if self.enabled:
            return
        self.enabled = True
        self.settings.setValue("dock/enabled", True)
        hide_taskbar(self.settings)
        if not self._watchdog:
            self._watchdog = True
            start_watchdog(self.settings)
        else:
            self.settings.setValue("dock/active_pid", os.getpid())
        QTimer.singleShot(300, keep_taskbar_hidden)  # otomatik gizlemeye geçerken Explorer bir an geri gösterebiliyor
        self._update_status(force=True)
        self._refresh_windows()
        self._sync_bars()
        for t in (self.poll_timer, self.vis_timer, self.backdrop_timer, self.status_timer):
            t.start()
        QTimer.singleShot(3000, self._warm_panels)  # Başlat paneli ilk tıklamada beklemeden açılsın

    def disable(self, remember: bool = True):
        if remember:
            self.settings.setValue("dock/enabled", False)
        if not self.enabled:
            show_taskbar(self.settings)
            return
        self.enabled = False
        for t in (self.poll_timer, self.vis_timer, self.backdrop_timer, self.status_timer, self.frame_timer):
            t.stop()
        self.tray_mode = False
        if self.preview is not None:
            self.preview.hide_preview()
        for bar in self.bars:
            bar.close_all()
        self.bars = []
        show_taskbar(self.settings)

    def shutdown(self):
        """Uygulama kapanırken: görev çubuğunu geri getir (dock ayarı açık kalır)."""
        try:
            self.disable(remember=False)
        except Exception:  # Qt nesneleri silinmiş olabilir (atexit); görev çubuğu yine de gelsin
            self.enabled = False
            show_taskbar(self.settings)

    def _sync_bars(self):
        """Her ekrana bir dock (ya da sadece seçili ekrana)."""
        if not self.enabled:
            return
        screens = QGuiApplication.screens()
        if not self.all_screens:
            one = self.screen_fn() or QGuiApplication.primaryScreen()
            screens = [one]
        for bar in [b for b in self.bars if b.screen_ not in screens]:
            bar.close_all()
            self.bars.remove(bar)
        have = {b.screen_ for b in self.bars}
        for s in screens:
            if s not in have:
                bar = DockBar(self, s)
                self.bars.append(bar)
                bar.show_all()
        for bar in self.bars:
            bar.pill.geom = None  # ana ekran değiştiyse ^ düğmesi yer değiştirir
            bar.place()

    # ---- öğeler ----------------------------------------------------------------------
    def _build_static_items(self):
        dpr = max((s.devicePixelRatio() for s in QGuiApplication.screens()), default=1.0)
        self._img_size = 128 if SIZES["large"][1] * MAG * dpr <= 128 else 256
        self.start_item = DockItem(DockItem.START, name="Başlat")  # tıklayınca Başlat paneli
        self.start_item.image = start_icon(self._img_size)
        self.sep_item = DockItem(DockItem.SEP)
        self.trash_item = DockItem(DockItem.TRASH, name="Geri Dönüşüm Kutusu")
        self._update_trash()

    def _update_trash(self):
        full = recycle_bin_count() > 0
        if full != self._trash_full:
            self._trash_full = full
            img = stock_icon(32 if full else 31, self._img_size)  # SIID_RECYCLERFULL / SIID_RECYCLER
            self.trash_item.image = img or letter_icon("Ç", self._img_size)
            self._update_bars()

    def _update_bars(self):
        for bar in self.bars:
            bar.update()

    @staticmethod
    def _main_app_exe(pid: int, exe: str) -> str:
        """Pencereyi bir yardımcı program açtıysa ana programı bul. Örn. Steam'in penceresi
        Steam\\bin\\cef\\...\\steamwebhelper.exe'ye aittir ama onu Steam\\steam.exe başlatır: ana programın
        klasörü yardımcının klasörünü kapsıyorsa pencere ana programa sayılır (dock'ta tek simge)."""
        # sadece "yardımcı" programlar: Steam'in başlattığı oyunlar (Steam\steamapps\...) kendi simgesiyle kalsın
        base = os.path.basename(exe).lower()
        if not any(w in base for w in ("helper", "webview", "cefsharp", "browser_subprocess")):
            return exe
        try:
            proc = psutil.Process(pid)
            child_dir = norm(os.path.dirname(exe))
            for _ in range(3):
                parent = proc.parent()
                if parent is None:
                    break
                pexe = parent.exe()
                pdir = norm(os.path.dirname(pexe))
                if not pexe or pdir == child_dir and norm(pexe) == norm(exe):
                    proc = parent
                    continue
                # aynı kurulum klasörünün içinden başlatıldıysa (sistem klasörleri hariç) ana program odur
                windir = norm(os.environ.get("WINDIR", r"C:\Windows"))
                if (child_dir == pdir or child_dir.startswith(pdir + os.sep)) and not pdir.startswith(windir):
                    exe, child_dir, proc = pexe, pdir, parent
                    continue
                break
        except Exception:
            pass
        return exe

    def _exe_for(self, hwnd, pid: int) -> tuple:
        """Pencerenin programı: (exe yolu, Store uygulaması kimliği ya da '')."""
        info = self._pid_exe.get(pid)
        if info is None:
            real = pid
            try:
                exe = psutil.Process(pid).exe()
            except Exception:
                exe = ""
            if exe.lower().endswith("applicationframehost.exe"):
                real = uwp_child_pid(hwnd, pid)
                if real == pid:
                    return "", ""  # UWP uygulaması henüz yüklenmedi (askıda); şimdilik gösterme, önbelleğe alma
                try:
                    exe = psutil.Process(real).exe()
                except Exception:
                    pass
            elif exe:
                exe = self._main_app_exe(pid, exe)
            info = (exe, process_aumid(real) if exe else "")
            self._pid_exe[pid] = info
        return info

    def _refresh_windows(self):
        wins = list_app_windows()
        groups = {}  # anahtar -> (exe, kimlik, [hwnd...])
        order = []
        seen_pids = set()
        pinned_keys = self.pinned_keys()
        for h, pid in wins:
            seen_pids.add(pid)
            exe, aumid = self._exe_for(h, pid)
            if not exe:
                continue
            k = norm(exe)
            if aumid and k not in pinned_keys:  # Store uygulaması: kimliğiyle eşle (exe ile sabitlenmediyse)
                k = norm(AUMID + aumid)
            if k not in groups:
                groups[k] = (exe, aumid, [])
                order.append(k)
            groups[k][2].append(h)
        for pid in list(self._pid_exe):  # kapanan işlemleri önbellekten at
            if pid not in seen_pids:
                del self._pid_exe[pid]

        old = {it.key: it for it in self.items if it.kind == DockItem.APP}
        old_folders = {it.key: it for it in self.items if it.kind == DockItem.FOLDER}
        apps = []
        folders = []
        used = set()
        for launch, match, name in self.pinned:
            if match.startswith(FOLDER):  # klasör yığını: sağda, çöpün yanında
                k = norm(match)
                it = old_folders.get(k) or self._make_folder(launch)
                folders.append(it)
                continue
            k = norm(match)
            if k in used:
                continue
            used.add(k)
            it = old.get(k)
            if it is None or it.path != launch:
                it = self._make_app(launch, match, name=name)
            it.pinned = True
            it.windows = groups[k][2] if k in groups else []
            apps.append(it)
        # sabitlenmemiş açık programlar: önceki sırayı koru, yeniler sona
        prev_order = [it.key for it in self.items if it.kind == DockItem.APP and not it.pinned]
        rest = [k for k in prev_order if k in groups and k not in used] + [k for k in order if k not in used and k not in prev_order]
        for k in rest:
            used.add(k)
            it = old.get(k)
            if it is None or it.pinned:
                exe, aumid, hw = groups[k]
                if aumid:
                    it = self._make_app("shell:AppsFolder" + BS + aumid, AUMID + aumid, hw[0], exe=exe)
                else:
                    it = self._make_app(exe, exe, hw[0])
            it.pinned = False
            it.windows = groups[k][2]
            apps.append(it)

        new_items = [self.start_item] + apps + [self.sep_item] + folders + [self.trash_item]
        changed = [it.key for it in new_items] != [it.key for it in self.items]
        self.items = new_items
        self._fg = foreground_window()
        if changed:
            for bar in self.bars:
                bar.place()
        self.request_frame()
        self._update_bars()

    def _make_folder(self, path: str) -> DockItem:
        name = os.path.basename(os.path.normpath(path)) or path
        it = DockItem(DockItem.FOLDER, path, FOLDER + path, name)
        it.pinned = True
        pm = QFileIconProvider().icon(QFileInfo(path)).pixmap(QSize(self._img_size, self._img_size))
        it.image = pm.toImage() if not pm.isNull() else letter_icon(name, self._img_size)
        return it

    def pin_folder(self, path: str):
        path = os.path.normpath(path)
        if os.path.isdir(path):
            self.pin(path, FOLDER + path, os.path.basename(path))

    def ask_folder(self):
        from PySide6.QtWidgets import QFileDialog

        self.menu_open = True
        try:
            path = QFileDialog.getExistingDirectory(None, "Dock'a eklenecek klasörü seç", os.path.expanduser("~"))
        finally:
            self.menu_open = False
        if path:
            self.pin_folder(path)

    def _make_app(self, launch: str, match: str, hwnd=None, name: str = "", exe: str = "") -> DockItem:
        if match.startswith(AUMID):  # Store uygulaması
            aumid = match[len(AUMID):]
            name = name or store_app_name(aumid) or (app_name(exe) if exe else aumid.split("!")[0].split("_")[0])
            it = DockItem(DockItem.APP, launch, match, name)
            img = packaged_icon(aumid, self._img_size)
            if img is None and hwnd:
                img = window_icon(hwnd, self._img_size)
            it.image = img or letter_icon(name, self._img_size)
            return it
        is_lnk = launch.lower().endswith(".lnk")
        name = os.path.splitext(os.path.basename(launch))[0] if is_lnk else app_name(match)
        it = DockItem(DockItem.APP, launch, match, name)
        img = app_image(match, self._img_size, launch if is_lnk else "")
        if img is None and hwnd:
            img = window_icon(hwnd, self._img_size)
        it.image = img or letter_icon(it.name, self._img_size)
        return it

    def set_badges(self, counts: dict):
        self.badges = counts
        self._update_bars()

    def badge_for(self, it: DockItem) -> int:
        """Uygulamanın okunmamış bildirim sayısı (Windows bildirimlerinden)."""
        if it.kind != DockItem.APP or not self.badges:
            return 0
        if it.match.startswith(AUMID):
            return self.badges.get(it.match[len(AUMID):].lower(), 0)
        stem = os.path.splitext(os.path.basename(it.match))[0].lower()
        name = it.name.lower().replace(" ", "")
        for k, v in self.badges.items():
            kk = k.replace(" ", "")
            if (len(stem) > 3 and stem in kk) or (len(name) > 3 and name in kk):
                return v
        return 0

    def is_active(self, it: DockItem) -> bool:
        return bool(self._fg) and self._fg in it.windows

    def label_for(self, it: DockItem) -> str:
        if it.kind == DockItem.TRASH:
            return it.name + ("" if self._trash_full else " (boş)")
        return it.name

    def base_width(self) -> float:
        n = len(self.items)
        return sum(it.base_w() for it in self.items) + GAP * max(0, n - 1) + 2 * PAD_X

    # ---- animasyon / periyodik ----------------------------------------------------------
    def request_frame(self):
        if not self.frame_timer.isActive():
            self._last_frame = time.monotonic()
            self.frame_timer.start()

    def _frame(self):
        now = time.monotonic()
        dt = min(0.05, now - self._last_frame)
        self._last_frame = now
        moving = False
        for bar in self.bars:
            moving = bar.frame_step(dt) or moving
        for it in self.items:
            if it.bounce_t is not None and (now - it.bounce_t > 1.6 or (it.running and now - it.bounce_t > 0.55)):
                it.bounce_t = None
        if not moving and not any(it.bounce_t is not None for it in self.items):
            self.frame_timer.stop()

    def _check_visibility(self):
        if not self.enabled:
            return
        fg = foreground_window()
        if fg != self._fg:
            self._fg = fg
            self._update_bars()
        now = time.monotonic()
        for bar in self.bars:
            bar.check_visibility(now)
        self._check_preview(now)

    def _check_preview(self, now: float):
        """Açık programın simgesinin üstünde ~0,6 sn durunca canlı önizlemeyi göster; uzaklaşınca kapat."""
        if not self.previews_enabled:
            return
        cand_bar, cand = None, -1
        for bar in self.bars:
            hi = bar.hover_index
            if (bar.hover > 0.9 and 0 <= hi < len(self.items) and self.items[hi].kind == DockItem.APP
                    and self.items[hi].windows and bar.drag_item is None and bar.pressed < 0 and not self.menu_open):
                cand_bar, cand = bar, hi
        pv_bar, pv_idx, since, out_since = self._pv
        showing = self.preview is not None and self.preview.isVisible()
        if showing and self.preview.contains_cursor():
            self._pv = (pv_bar, pv_idx, since, 0.0)
            return
        if cand_bar is None:
            if showing:
                if not out_since:
                    self._pv = (pv_bar, pv_idx, since, now)
                elif now - out_since > 0.35:
                    self.preview.hide_preview()
                    self._pv = (None, -1, 0.0, 0.0)
                    self._update_bars()
            else:
                self._pv = (None, -1, 0.0, 0.0)
            return
        if (cand_bar, cand) != (pv_bar, pv_idx):
            self._pv = (cand_bar, cand, now, 0.0)
            if showing:  # başka simgeye geçti: hemen onun önizlemesi
                self.preview.show_for(cand_bar, cand)
            return
        self._pv = (pv_bar, pv_idx, since, 0.0)
        if not showing and now - since > 0.6:
            if self.preview is None:
                self.preview = WindowPreview(self)
            self.preview.show_for(cand_bar, cand)
            self._update_bars()

    def preview_showing_for(self, bar) -> bool:
        return self.preview is not None and self.preview.isVisible() and self._pv[0] is bar

    def _refresh_backdrops(self):
        for bar in self.bars:
            if bar.isVisible() and bar.shown and bar.slide == 0.0:
                bar.refresh_backdrop()
                bar.pill.refresh_backdrop()

    def _poll(self):
        if not self.enabled:
            return
        if not self.tray_mode:
            keep_taskbar_hidden()
        self._refresh_windows()
        self._update_trash()
        for it in self.items:  # Store adları arka planda yüklendiyse açık uygulamaların adını düzelt
            if it.kind == DockItem.APP and it.match.startswith(AUMID):
                name = store_app_name(it.match[len(AUMID):])
                if name and name != it.name:
                    it.name = name
        for bar in self.bars:
            bar.place()  # ekran / çözünürlük değiştiyse

    def _update_status(self, force: bool = False):
        self._status_count += 1
        if force or self._status_count % 3 == 1:  # ağ / pil her 3 saniyede bir yeter
            self.status["net"] = network_kind()
            try:
                b = psutil.sensors_battery()
                self.status["battery"] = (b.percent, bool(b.power_plugged)) if b else None
            except Exception:
                self.status["battery"] = None
        if self.volume_fn is not None:
            try:
                self.status["vol"] = self.volume_fn()
            except Exception:
                self.status["vol"] = (None, False)
        for bar in self.bars:
            bar.pill.place()  # saat genişliği değiştiyse yeniden boyutlanır

    # ---- gizli tepsi simgeleri ---------------------------------------------------------
    # Windows gizli simgeler panelini sadece görev çubuğundan açtırıyor. Görev çubuğunu
    # tamamen saydam yapıp bir an açıyoruz, Win+B ile odağı "Gizli simgeleri göster"e getirip
    # Enter'a basıyoruz, sonra görev çubuğunu yine gizliyoruz. Panel açık kalır, çubuk hiç görünmez.
    def reveal_tray(self):
        if not WIN or self.tray_mode:
            return
        self.tray_mode = True
        self._tray_prev_fg = foreground_window()
        set_taskbar_invisible(True)
        show_primary_taskbar()
        self._tray_t0 = time.monotonic()
        self._tray_retried = False
        QTimer.singleShot(80, lambda: key_combo(0x5B, 0x42))  # Win+B
        QTimer.singleShot(200, self._open_overflow)
        QTimer.singleShot(2400, self._end_tray)  # ne olursa olsun en geç 2,4 sn sonra eski haline dön

    def _open_overflow(self):
        """Görev çubuğu odağı alınca (süresi değişken) Enter'a bas; alana kadar kısa aralıklarla bak."""
        if not self.tray_mode:
            return
        if taskbar_focused():
            key_combo(0x0D)  # Enter = "Gizli simgeleri göster"
            QTimer.singleShot(250, self._end_tray)
        else:
            waited = time.monotonic() - self._tray_t0
            if waited > 0.7 and not self._tray_retried:  # ilk Win+B bazen boşa gidiyor: bir kez daha
                self._tray_retried = True
                show_primary_taskbar()
                key_combo(0x5B, 0x42)
            if waited < 1.7:
                QTimer.singleShot(50, self._open_overflow)
            else:
                self._end_tray()

    def _end_tray(self):
        if not self.tray_mode:
            return
        keep_taskbar_hidden()
        set_taskbar_invisible(False)
        self.tray_mode = False
        prev = self._tray_prev_fg
        if taskbar_focused() and prev and user32.IsWindow(prev):
            activate_window(prev)  # panel açılamadıysa odak görev çubuğunda kalmasın

    # ---- eylemler --------------------------------------------------------------------
    def activate(self, it: DockItem):
        if self.preview is not None and self.preview.isVisible():
            self.preview.hide_preview()
        if it.kind == DockItem.START:
            self.toggle_launcher()
            return
        if it.kind == DockItem.TRASH:
            os.startfile("shell:RecycleBinFolder")
            return
        if it.kind == DockItem.FOLDER:
            self.toggle_stack(it)
            return
        if it.kind != DockItem.APP:
            return
        if not it.windows:
            self.launch(it)
            return
        fg = foreground_window()
        if fg in it.windows:
            if len(it.windows) == 1:
                minimize_window(fg)  # zaten öndeyse küçült
            else:
                activate_window(it.windows[-1])  # birden çok pencere: sıradakine geç
        else:
            target = next((h for h in it.windows if not is_minimized(h)), it.windows[0])
            activate_window(target)
        QTimer.singleShot(150, self._refresh_windows)

    def launch(self, it: DockItem, args: list | None = None):
        if it.kind == DockItem.FOLDER:
            os.startfile(it.path)
            return
        if it.kind != DockItem.APP:
            self.activate(it)
            return
        try:
            if it.match.startswith(AUMID):
                os.startfile(it.path)  # shell:AppsFolder ile başlat
            elif args:
                subprocess.Popen([it.match, *args], cwd=os.path.dirname(it.match) or None)
            elif it.key.endswith("explorer.exe"):
                subprocess.Popen([it.match])  # yeni Dosya Gezgini penceresi
            else:
                os.startfile(it.path)
        except Exception:
            return
        it.bounce_t = time.monotonic()
        self.request_frame()
        for ms in (600, 1500, 3000):
            QTimer.singleShot(ms, self._refresh_windows)

    def drop_files(self, idx: int, paths: list):
        it = self.items[idx] if 0 <= idx < len(self.items) else None
        if it is not None and it.kind == DockItem.TRASH:
            send_to_recycle_bin(paths)
            QTimer.singleShot(300, self._update_trash)
        elif it is not None and it.kind == DockItem.APP:
            self.launch(it, paths)
        elif it is not None and it.kind == DockItem.FOLDER:
            # klasöre bırakılan dosyalar: o klasöre taşı (Windows'un kendi taşıma penceresiyle, geri alınabilir)
            move_files(paths, it.path)
        else:
            # boş bir yere bırakılan program / kısayol / klasör: dock'a sabitle
            for p in paths:
                if os.path.isdir(p):
                    self.pin_folder(p)
                    continue
                target = resolve_shortcut(p)
                if target.lower().endswith(".exe") and os.path.isfile(target):
                    self.pin(p, target)

    def toggle_stack(self, it: DockItem):
        bar = next((b for b in self.bars if b.geometry().contains(QCursor.pos())), self.bars[0] if self.bars else None)
        if bar is None:
            return
        if self.stack is None:
            self.stack = StackPopup(self)
        self.stack.toggle(bar, self.items.index(it))

    def toggle_quick(self, screen=None):
        """Saat kutusundaki Wi-Fi / ses / pil simgeleri: cam hızlı ayarlar paneli (quick.py)."""
        if self.quick is None:
            import quick  # dock.py'yi içe aktardığı için burada yükleniyor

            self.quick = quick.QuickPanel(self)
        self.quick.toggle(screen)

    def _warm_panels(self):
        """Başlat panelini ve uygulama listesini arka planda hazırla (ilk açılış gecikmesin)."""
        try:
            import launcher

            if self.launcher is None:
                self.launcher = launcher.Launcher(self)
            launcher.cached_apps()  # simgeler panel açılınca görünenlerden başlayarak parça parça yüklenir
        except Exception:
            pass

    def toggle_launcher(self):
        """Dock'taki Başlat düğmesi: cam Başlat paneli (launcher.py)."""
        if self.launcher is None:
            import launcher  # dock.py'yi içe aktardığı için burada yükleniyor

            self.launcher = launcher.Launcher(self)
        self.launcher.toggle(QGuiApplication.screenAt(QCursor.pos()))

    def open_picker(self):
        if self.picker is None:
            self.picker = AppPicker(self)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.picker.open_on(screen)

    def show_menu(self, bar, idx: int, global_pos):
        it = self.items[idx] if 0 <= idx < len(self.items) else None
        menu = QMenu()
        if it is not None and it.kind == DockItem.APP:
            for h in it.windows[:12]:
                title = window_title(h) or it.name
                if len(title) > 60:
                    title = title[:57] + "…"
                menu.addAction(title, lambda hw=h: activate_window(hw))
            if it.windows:
                menu.addSeparator()
            menu.addAction("Yeni pencere" if it.windows else "Aç", lambda: self.launch(it))
            pin = menu.addAction("Dock'ta tut")
            pin.setCheckable(True)
            pin.setChecked(it.pinned)
            pin.triggered.connect(lambda: self.toggle_pin(it))
            if not it.match.startswith(AUMID):
                menu.addAction("Dosya konumunu aç", lambda: subprocess.Popen(["explorer.exe", "/select,", it.match]))
            if it.windows:
                menu.addSeparator()
                n = len(it.windows)
                menu.addAction("Kapat" if n == 1 else f"Tüm pencereleri kapat ({n})", lambda: [close_window(h) for h in it.windows])
        elif it is not None and it.kind == DockItem.FOLDER:
            menu.addAction("Yığını göster", lambda: self.toggle_stack(it))
            menu.addAction("Klasörü aç", lambda: os.startfile(it.path))
            menu.addAction("Dock'tan kaldır", lambda: self.unpin(it.match))
        elif it is not None and it.kind == DockItem.TRASH:
            menu.addAction("Aç", lambda: self.activate(it))
            empty = menu.addAction("Geri Dönüşüm Kutusu'nu boşalt…", self._empty_trash)
            empty.setEnabled(bool(self._trash_full))
        elif it is not None and it.kind == DockItem.START:
            menu.addAction("Başlat paneli", self.toggle_launcher)
            menu.addAction("Windows Başlat menüsü", open_start_menu)
            menu.addAction("Görev Yöneticisi", lambda: subprocess.Popen(["taskmgr.exe"]))
            menu.addAction("Ayarlar", lambda: os.startfile("ms-settings:"))
            menu.addAction("Dosya Gezgini", lambda: subprocess.Popen(["explorer.exe"]))
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction("Dock'a uygulama ekle…", self.open_picker)
        menu.addAction("Dock'a klasör ekle…", self.ask_folder)
        if self.settings_menu is not None:
            sub = menu.addMenu("Çentik ve Dock ayarları")
            for a in self.settings_menu.actions():
                sub.addAction(a)
        self.menu_open = True
        self._update_bars()
        self.request_frame()  # isim etiketi kaybolsun
        try:
            menu.exec(global_pos)
        finally:
            self.menu_open = False
            if bar is not None:
                bar.set_hovering(bar.geometry().contains(QCursor.pos()))

    def _empty_trash(self):
        # Windows'un kendi onay penceresiyle boşaltır (kullanıcı onaylamazsa hiçbir şey silinmez)
        if WIN:
            shell32.SHEmptyRecycleBinW(None, None, 0)
            QTimer.singleShot(500, self._update_trash)
