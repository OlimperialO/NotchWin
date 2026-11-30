"""
Başlat paneli (dock'taki Başlat düğmesi)
----------------------------------------
Windows'un Başlat menüsü yerine dock'la aynı cam görünümde bir panel.

  Arama          : yazınca uygulamalar anında süzülür; Enter = seçili / ilk sonucu aç, ok tuşları = gezin
  Sabitlenenler  : sağ tık > "Başlat'a sabitle" ile eklenir / çıkarılır
  En son         : son açılan dosyalar (Windows'un "Son kullanılanlar" klasöründen)
  Tüm uygulamalar: Başlat menüsündeki programlar + Microsoft Store uygulamaları
  Alt çubuk      : kullanıcı adı, güç menüsü (kilitle, uyku, oturumu kapat, yeniden başlat, kapat)
  Kapatma        : Esc, dışarı tıklama ya da tekrar Başlat düğmesi
"""

import math
import os
import subprocess
import sys
import time

from PySide6.QtCore import QEasingCurve, QEvent, QFileInfo, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QFileIconProvider, QHBoxLayout, QLineEdit, QMenu, QScrollArea, QVBoxLayout, QWidget

import dock as D

PANEL_W, PANEL_H = 800, 690
PAD = 32  # içerik yan boşluğu
TILE_W, TILE_H = 104, 96
ICON_PX = 44
HEADER_H = 40
FILE_ROW_H = 54
RADIUS = 20

# ilk açılışta (kullanıcı henüz bir şey sabitlemediyse) sabitlenecekler, ada göre
DEFAULT_PINS = [
    ("microsoft edge",),
    ("microsoft store",),
    ("ayarlar", "settings"),
    ("dosya gezgini", "file explorer"),
    ("photos", "fotoğraflar"),
    ("whatsapp",),
    ("paint",),
    ("calculator", "hesap makinesi"),
    ("notepad", "not defteri"),
    ("snipping tool", "ekran alıntısı aracı"),
    ("steam",),
    ("terminal",),
]

if D.WIN:
    import ctypes

    def display_name() -> str:
        """Windows'taki tam ad (örn. 'Ad Soyad'); yoksa kullanıcı adı."""
        try:
            n = ctypes.c_ulong(256)
            buf = ctypes.create_unicode_buffer(256)
            if ctypes.windll.secur32.GetUserNameExW(3, buf, ctypes.byref(n)) and buf.value:  # NameDisplay
                return buf.value
        except Exception:
            pass
        return os.environ.get("USERNAME", "")

    def power_action(kind: str):
        if kind == "lock":
            ctypes.windll.user32.LockWorkStation()
        elif kind == "sleep":
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
        elif kind == "logoff":
            ctypes.windll.user32.ExitWindowsEx(0, 0)
        elif kind == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "0"], creationflags=0x08000000)
        elif kind == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=0x08000000)

else:

    def display_name() -> str:
        return os.environ.get("USER", "")

    def power_action(kind: str):
        pass


def time_ago(t: float) -> str:
    s = max(0, time.time() - t)
    if s < 60:
        return "az önce"
    if s < 3600:
        return f"{int(s // 60)} dakika önce"
    if s < 86400:
        return f"{int(s // 3600)} saat önce"
    return f"{int(s // 86400)} gün önce"


def recent_files(limit: int = 6) -> list:
    """Son açılan dosyalar: [(ad, yol, zaman), ...] (klasörler hariç)."""
    folder = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Recent")
    out = []
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.stat().st_mtime, reverse=True)
    except Exception:
        return out
    seen = set()
    for e in entries:
        if not e.name.lower().endswith(".lnk"):
            continue
        target = D.resolve_shortcut(e.path)
        if target == e.path or not os.path.isfile(target):
            continue
        k = D.norm(target)
        if k in seen:
            continue
        seen.add(k)
        out.append((os.path.basename(target), target, e.stat().st_mtime))
        if len(out) >= limit:
            break
    return out


_apps_cache = None


def cached_apps() -> list:
    """Son taranan uygulama listesi (yoksa şimdi tara). Panel hemen açılsın diye tarama sonra tazelenir."""
    global _apps_cache
    if _apps_cache is None:
        _apps_cache = all_apps()
    return _apps_cache


def all_apps() -> list:
    """Başlat menüsü kısayolları + Store uygulamaları. Her öğe: dict(name, launch, match, src)."""
    apps = [dict(name=n, launch=lnk, match=t, src=t) for n, lnk, t in D.start_menu_apps()]
    names = {a["name"].casefold() for a in apps}
    for name, aumid in D._store_apps or []:
        if name.casefold() not in names:
            apps.append(dict(name=name, launch="shell:AppsFolder" + D.BS + aumid, match=D.AUMID + aumid, src=""))
    apps.sort(key=lambda a: a["name"].casefold())
    return apps


_img_cache = {}


def app_icon(app: dict, px: int) -> QImage | None:
    key = (D.norm(app["match"]), px)
    if key not in _img_cache:
        img = None
        if app["match"].startswith(D.AUMID):
            img = D.packaged_icon(app["match"][len(D.AUMID):], px)
        else:
            img = D.app_image(app["src"], px)
        _img_cache[key] = img or D.letter_icon(app["name"], px)
    return _img_cache[key]


_file_icons = {}


def file_icon(path: str) -> QImage:
    if path not in _file_icons:
        pm = QFileIconProvider().icon(QFileInfo(path)).pixmap(QSize(64, 64))
        _file_icons[path] = pm.toImage()
    return _file_icons[path]


# --------------------------------------------------------------------------- #
class LauncherContent(QWidget):
    """Kaydırılabilir içerik: bölüm başlıkları, uygulama kutucukları, son dosyalar. Kendisi çizer."""

    app_clicked = Signal(dict)
    file_clicked = Signal(str)
    app_menu = Signal(dict, QPoint)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.sections = []  # (başlık, tür, öğeler)
        self.hits = []  # (QRectF, tür, öğe)
        self.tiles = []  # klavye ile gezinilen uygulama kutucukları: (QRectF, öğe)
        self.hover = None
        self.pressed = None
        self.selected = 0
        self.empty_text = ""
        self.title_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self.name_font = QFont("Segoe UI", 9)
        self.sub_font = QFont("Segoe UI", 8)

    def set_sections(self, sections, empty_text=""):
        self.sections = sections
        self.empty_text = empty_text
        self.selected = 0
        self._layout()
        self.update()

    def _cols(self) -> int:
        return max(1, (self.width() - 2 * PAD + 8) // TILE_W)

    def _layout(self):
        self.hits, self.tiles = [], []
        y = 6.0
        cols = self._cols()
        left = (self.width() - cols * TILE_W) / 2.0
        for title, kind, items in self.sections:
            if not items:
                continue
            y += HEADER_H
            if kind == "apps":
                for i, app in enumerate(items):
                    r = QRectF(left + (i % cols) * TILE_W, y + (i // cols) * TILE_H, TILE_W, TILE_H)
                    self.hits.append((r, "app", app))
                    self.tiles.append((r, app))
                y += math.ceil(len(items) / cols) * TILE_H + 10
            else:  # dosyalar: iki sütun liste
                colw = (self.width() - 2 * PAD) / 2.0
                for i, f in enumerate(items):
                    r = QRectF(PAD + (i % 2) * colw, y + (i // 2) * FILE_ROW_H, colw - 8, FILE_ROW_H - 6)
                    self.hits.append((r, "file", f))
                y += math.ceil(len(items) / 2) * FILE_ROW_H + 12
        self.setMinimumHeight(int(y + 16))
        self._header_ys = None

    def resizeEvent(self, _e):
        self._layout()

    def visible_icons(self, view: QRectF | None = None) -> list:
        """Simgesi henüz yüklenmemiş kutucuklar; view verilirse sadece o alandakiler (+ biraz pay)."""
        area = view.adjusted(0, -TILE_H * 2, 0, TILE_H * 2) if view is not None else None
        return [
            app
            for r, app in self.tiles
            if (D.norm(app["match"]), ICON_PX * 2) not in _img_cache and (area is None or r.intersects(area))
        ]

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        clip = QRectF(e.rect()).adjusted(-TILE_W, -TILE_H, TILE_W, TILE_H)
        # bölüm başlıkları
        y = 6.0
        cols = self._cols()
        for title, kind, items in self.sections:
            if not items:
                continue
            p.setFont(self.title_font)
            p.setPen(D.THEME.fg(235))
            p.drawText(QRectF(PAD + 4, y + 8, 400, HEADER_H - 12), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            y += HEADER_H
            if kind == "apps":
                y += math.ceil(len(items) / cols) * TILE_H + 10
            else:
                y += math.ceil(len(items) / 2) * FILE_ROW_H + 12
        if not self.hits and self.empty_text:
            p.setFont(self.name_font)
            p.setPen(D.THEME.fg(150))
            p.drawText(QRectF(0, 40, self.width(), 60), Qt.AlignmentFlag.AlignCenter, self.empty_text)
        sel = self.tiles[self.selected][1] if 0 <= self.selected < len(self.tiles) else None
        fm = QFontMetrics(self.name_font)
        for r, kind, obj in self.hits:
            if not r.intersects(clip):
                continue
            hovered = self.hover is not None and self.hover[1] is obj
            if hovered or obj is sel:
                path = QPainterPath()
                path.addRoundedRect(r.adjusted(3, 2, -3, -2), 12, 12)
                a = 34 if (self.pressed is obj) else (26 if hovered else 18)
                p.fillPath(path, D.THEME.fg(a))
            if kind == "app":
                img = _img_cache.get((D.norm(obj["match"]), ICON_PX * 2))
                ir = QRectF(r.center().x() - ICON_PX / 2, r.y() + 12, ICON_PX, ICON_PX)
                if img is not None:
                    p.drawImage(ir, img)
                else:
                    path = QPainterPath()
                    path.addRoundedRect(ir, 10, 10)
                    p.fillPath(path, D.THEME.fg(20))
                p.setFont(self.name_font)
                p.setPen(D.THEME.fg(235))
                tr = QRectF(r.x() + 6, ir.bottom() + 6, r.width() - 12, 30)
                lines = D_wrap(obj["name"], fm, tr.width(), 2)
                for k, line in enumerate(lines):
                    p.drawText(QRectF(tr.x(), tr.y() + k * (fm.height()), tr.width(), fm.height()), Qt.AlignmentFlag.AlignHCenter, line)
            else:
                name, path_, mtime = obj
                p.drawImage(QRectF(r.x() + 10, r.center().y() - 16, 32, 32), file_icon(path_))
                p.setFont(self.name_font)
                p.setPen(D.THEME.fg(235))
                p.drawText(QRectF(r.x() + 52, r.y() + 6, r.width() - 60, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                           fm.elidedText(name, Qt.TextElideMode.ElideRight, int(r.width() - 60)))
                p.setFont(self.sub_font)
                p.setPen(D.THEME.fg(140))
                p.drawText(QRectF(r.x() + 52, r.y() + 25, r.width() - 60, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, time_ago(mtime))

    def _hit(self, pos):
        for r, kind, obj in self.hits:
            if r.contains(pos):
                return (kind, obj)
        return None

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if (h and h[1]) is not (self.hover and self.hover[1]):
            self.hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if h else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        h = self._hit(e.position())
        if e.button() == Qt.MouseButton.LeftButton and h:
            self.pressed = h[1]
            self.update()

    def mouseReleaseEvent(self, e):
        h = self._hit(e.position())
        pressed, self.pressed = self.pressed, None
        self.update()
        if e.button() == Qt.MouseButton.LeftButton and h and h[1] is pressed:
            if h[0] == "app":
                self.app_clicked.emit(h[1])
            else:
                self.file_clicked.emit(h[1][1])

    def contextMenuEvent(self, e):
        h = self._hit(e.pos().toPointF())
        if h and h[0] == "app":
            self.app_menu.emit(h[1], e.globalPos())

    def move_selection(self, dx: int, dy: int):
        if not self.tiles:
            return
        cols = self._cols()
        i = self.selected + dx + dy * cols
        self.selected = max(0, min(len(self.tiles) - 1, i))
        self.update()
        return self.tiles[self.selected][0]

    def selected_app(self):
        return self.tiles[self.selected][1] if 0 <= self.selected < len(self.tiles) else None


def D_wrap(text: str, fm: QFontMetrics, width: float, max_lines: int) -> list:
    """Kelimeleri satırlara böl; son satır sığmazsa '…' ile kısalt."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if fm.horizontalAdvance(t) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1] + " …"
    return [fm.elidedText(l, Qt.TextElideMode.ElideRight, int(width)) for l in lines]


# --------------------------------------------------------------------------- #
class Launcher(D.GlassWindow):
    def __init__(self, dock: "D.Dock"):
        super().__init__(QGuiApplication.primaryScreen())
        self.dock = dock
        self.settings = dock.settings
        # klavyeden yazılabilsin: odak alabilen pencere
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setFixedSize(PANEL_W, PANEL_H)
        self.blur_factor = 40  # büyük panel: dock'tan çok daha güçlü buzlu cam
        self.apps = []
        self.recent = []
        self.menu_open = False
        self._was_active = False
        self._closing = False
        self._opened_at = 0.0

        self.search = QLineEdit()
        self.search.setPlaceholderText("Uygulama ara…")
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(
            "QLineEdit { background: rgba(255,255,255,0.10); color: white; border: 1px solid rgba(255,255,255,0.16);"
            " border-radius: 18px; padding: 8px 16px 8px 40px; font: 11pt 'Segoe UI'; selection-background-color: #3b7cff; }"
            "QLineEdit:focus { border: 1px solid rgba(120,170,255,0.85); background: rgba(255,255,255,0.13); }"
        )
        self.search.setFixedHeight(40)
        self.search_icon = QWidget(self.search)  # büyüteç simgesi (çizilir)
        self.search_icon.setGeometry(12, 8, 24, 24)
        self.search_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.search_icon.paintEvent = self._paint_search_icon

        self.content = LauncherContent()
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 2px; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.22); border-radius: 3px; min-height: 40px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(255,255,255,0.35); }"
            "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { height: 0; background: none; }"
        )
        self.scroll.viewport().setAutoFillBackground(False)

        self.bottom = QWidget()
        self.bottom.setFixedHeight(64)
        self.bottom.paintEvent = self._paint_bottom
        self.bottom.setMouseTracking(True)
        self.bottom.mousePressEvent = self._bottom_click
        self.bottom.mouseMoveEvent = lambda e: (setattr(self, "_power_hover", self._power_rect().contains(e.position())), self.bottom.update())
        self.bottom.leaveEvent = lambda e: (setattr(self, "_power_hover", False), self.bottom.update())
        self._power_hover = False
        self.user_name = display_name()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(PAD - 6, 26, PAD - 6, 0)
        lay.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(self.search)
        lay.addLayout(top)
        lay.addWidget(self.scroll, 1)
        lay.addWidget(self.bottom)

        self.search.textChanged.connect(self._refresh)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _v: self.icon_timer.start())  # kaydırınca yeni simgeler
        self.search.installEventFilter(self)
        self.content.app_clicked.connect(self._launch)
        self.content.file_clicked.connect(self._open_file)
        self.content.app_menu.connect(self._app_menu)

        self.icon_timer = QTimer(self)
        self.icon_timer.setInterval(12)
        self.icon_timer.timeout.connect(self._load_icons)
        self.store_timer = QTimer(self)
        self.store_timer.setInterval(200)
        self.store_timer.timeout.connect(self._poll_store)

        self.anim = QVariantAnimation(self)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(self._on_anim_done)
        self._base_pos = QPoint()

    # ---- veri ------------------------------------------------------------------
    def _pinned_keys(self) -> list:
        v = self.settings.value("launcher/pinned", None)
        if v is None:
            keys = []
            for names in DEFAULT_PINS:
                for app in self.apps:
                    if app["name"].casefold() in names:
                        keys.append(D.norm(app["match"]))
                        break
            return keys
        if isinstance(v, str):
            v = [v] if v else []
        return [str(x) for x in v]

    def _set_pinned_keys(self, keys: list):
        self.settings.setValue("launcher/pinned", keys)

    def _refresh(self):
        q = self.search.text().strip().casefold()
        if q:
            hits = [a for a in self.apps if q in a["name"].casefold()]
            hits.sort(key=lambda a: (not a["name"].casefold().startswith(q), a["name"].casefold()))
            self.content.set_sections([("Sonuçlar", "apps", hits)], "Sonuç yok")
        else:
            by_key = {D.norm(a["match"]): a for a in self.apps}
            pinned = [by_key[k] for k in self._pinned_keys() if k in by_key]
            self.content.set_sections(
                [("Sabitlenenler", "apps", pinned), ("En son", "files", self.recent), ("Tüm uygulamalar", "apps", self.apps)]
            )
        self.scroll.verticalScrollBar().setValue(0)
        self.icon_timer.start()

    def _view_rect(self) -> QRectF:
        vp = self.scroll.viewport()
        return QRectF(0, self.scroll.verticalScrollBar().value(), vp.width(), vp.height())

    def _load_icons(self):
        """Simgeleri parça parça yükle: sadece görünen kutucuklar, açılış/kapanış animasyonu sırasında bekle
        (aynı anda hepsini yüklemek ana iş parçacığını kilitleyip animasyonu ve Esc'i geciktiriyordu)."""
        if self.anim.state() == QVariantAnimation.State.Running:
            return
        todo = self.content.visible_icons(self._view_rect())
        if not todo or not self.isVisible() or self._closing:
            self.icon_timer.stop()
            return
        for app in todo[:3]:
            app_icon(app, ICON_PX * 2)
        self.content.update()

    def _rescan(self):
        global _apps_cache
        fresh = all_apps()
        if [a["match"] for a in fresh] != [a["match"] for a in (_apps_cache or [])]:
            _apps_cache = fresh
            if self.isVisible() and not self._closing:
                self.apps = fresh
                self._refresh()
        else:
            _apps_cache = fresh

    def _poll_store(self):
        if D._store_apps is not None:
            self.store_timer.stop()
            global _apps_cache
            _apps_cache = all_apps()
            self.apps = _apps_cache
            self._refresh()

    # ---- aç / kapat --------------------------------------------------------------
    def toggle(self, screen=None):
        if self.isVisible() and not self._closing:
            self.close_panel()
        else:
            self.open_panel(screen)

    def _apply_style(self):
        t = D.THEME
        self.search.setStyleSheet(
            f"QLineEdit {{ background: {t.css(26)}; color: {t.css(255)}; border: 1px solid {t.css(40)};"
            " border-radius: 18px; padding: 8px 16px 8px 40px; font: 11pt 'Segoe UI'; selection-background-color: #3b7cff; }"
            f"QLineEdit:focus {{ border: 1px solid rgba(120,170,255,0.85); background: {t.css(34)}; }}"
        )
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 2px; }"
            f"QScrollBar::handle:vertical {{ background: {t.css(56)}; border-radius: 3px; min-height: 40px; }}"
            f"QScrollBar::handle:vertical:hover {{ background: {t.css(90)}; }}"
            "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { height: 0; background: none; }"
        )

    def open_panel(self, screen=None):
        self._apply_style()
        screen = screen or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self.screen_ = screen
        self.apps = cached_apps()
        self.recent = recent_files()
        QTimer.singleShot(250, self._rescan)  # açıldıktan sonra yeni kurulan uygulamaları da yakala
        if D._store_apps is None:
            D.load_store_apps_async()
            self.store_timer.start()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._refresh()
        g = screen.geometry()
        x = g.x() + (g.width() - PANEL_W) // 2
        y = g.y() + g.height() - D.MARGIN - D.PLATE_H - 14 - PANEL_H
        self._base_pos = QPoint(x, y)
        self._closing = False
        self._was_active = False
        self._opened_at = time.monotonic()
        self.setWindowOpacity(0.0)
        self.move(x, y + 18)
        self.show()
        self.raise_()
        self.activateWindow()
        if D.WIN:
            D.activate_window(int(self.winId()))
        self.search.setFocus()
        self._run_anim(0.0, 1.0, 190, QEasingCurve.Type.OutCubic)

    def close_panel(self):
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self.icon_timer.stop()
        self._run_anim(1.0, 0.0, 130, QEasingCurve.Type.InCubic)

    def _run_anim(self, a, b, ms, curve):
        self.anim.stop()
        self.anim.blockSignals(True)  # bkz. dock: duran animasyonun eski değeri bir an yayınlanmasın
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
        self.move(self._base_pos.x(), self._base_pos.y() + int((1.0 - v) * 18))

    def _on_anim_done(self):
        if self._closing:
            self.hide()
            self._closing = False

    def refresh_backdrop(self):
        self.capture(QRect(self._base_pos, QSize(PANEL_W, PANEL_H)))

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

    def eventFilter(self, obj, e):
        if obj is self.search and e.type() == QEvent.Type.KeyPress:
            k = e.key()
            moves = {Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Down: (0, 1), Qt.Key.Key_Up: (0, -1)}
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.search.text():
                return False  # yazı varken sol/sağ imleci hareket ettirsin
            if k in moves:
                r = self.content.move_selection(*moves[k])
                if r is not None:
                    self.scroll.ensureVisible(int(r.center().x()), int(r.center().y()), 0, int(TILE_H * 0.7))
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                app = self.content.selected_app()
                if app:
                    self._launch(app)
                return True
            if k == Qt.Key.Key_Escape:
                if self.search.text():
                    self.search.clear()
                else:
                    self.close_panel()
                return True
        return super().eventFilter(obj, e)

    # ---- eylemler ----------------------------------------------------------------
    def _launch(self, app: dict):
        try:
            os.startfile(app["launch"])
        except Exception:
            return
        self.close_panel()

    def _open_file(self, path: str):
        try:
            os.startfile(path)
        except Exception:
            return
        self.close_panel()

    def _app_menu(self, app: dict, pos):
        key = D.norm(app["match"])
        menu = QMenu(self)
        menu.addAction("Aç", lambda: self._launch(app))
        pinned = self._pinned_keys()
        if key in pinned:
            menu.addAction("Başlat'tan kaldır", lambda: (self._set_pinned_keys([k for k in pinned if k != key]), self._refresh()))
        else:
            menu.addAction("Başlat'a sabitle", lambda: (self._set_pinned_keys(pinned + [key]), self._refresh()))
        in_dock = key in self.dock.pinned_keys()
        if in_dock:
            menu.addAction("Dock'tan kaldır", lambda: self.dock.unpin(app["match"]))
        else:
            store = app["match"].startswith(D.AUMID)
            menu.addAction("Dock'a ekle", lambda: self.dock.pin(app["launch"], app["match"], app["name"] if store else ""))
        if not app["match"].startswith(D.AUMID):
            menu.addSeparator()
            menu.addAction("Dosya konumunu aç", lambda: subprocess.Popen(["explorer.exe", "/select,", app["launch"]]))
        self.menu_open = True
        try:
            menu.exec(pos)
        finally:
            self.menu_open = False
            self.activateWindow()
            self.search.setFocus()

    # ---- alt çubuk ---------------------------------------------------------------
    def _power_rect(self) -> QRectF:
        return QRectF(self.bottom.width() - 52, 12, 40, 40)

    def _bottom_click(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._power_rect().contains(e.position()):
            menu = QMenu(self)
            menu.addAction("Kilitle", lambda: (self.close_panel(), power_action("lock")))
            menu.addAction("Uyku", lambda: (self.close_panel(), power_action("sleep")))
            menu.addAction("Oturumu kapat", lambda: (self.close_panel(), power_action("logoff")))
            menu.addSeparator()
            menu.addAction("Yeniden başlat", lambda: (self.close_panel(), power_action("restart")))
            menu.addAction("Bilgisayarı kapat", lambda: (self.close_panel(), power_action("shutdown")))
            self.menu_open = True
            try:
                r = self._power_rect()
                menu.exec(self.bottom.mapToGlobal(QPoint(int(r.right()) - 160, int(r.top()) - 190)))
            finally:
                self.menu_open = False
                if self.isVisible():
                    self.activateWindow()

    def _paint_bottom(self, _e):
        w = self.bottom
        p = QPainter(w)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(D.THEME.fg(28), 1))
        p.drawLine(QRectF(0, 0.5, w.width(), 0).topLeft(), QRectF(0, 0.5, w.width(), 0).topRight())
        # avatar: baş harfler
        name = self.user_name or "?"
        initials = "".join(part[0] for part in name.split()[:2]).upper() or "?"
        ar = QRectF(10, 14, 36, 36)
        path = QPainterPath()
        path.addEllipse(ar)
        p.fillPath(path, QColor(80, 130, 255, 200))
        p.setPen(QColor(255, 255, 255))
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        p.drawText(ar, Qt.AlignmentFlag.AlignCenter, initials)
        p.setFont(QFont("Segoe UI", 10))
        p.setPen(D.THEME.fg(235))
        p.drawText(QRectF(58, 14, 400, 36), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        # güç düğmesi
        r = self._power_rect()
        if self._power_hover:
            hp = QPainterPath()
            hp.addRoundedRect(r, 10, 10)
            p.fillPath(hp, D.THEME.fg(30))
        p.setFont(QFont(D.icon_family() or "Segoe UI", 13))
        p.setPen(D.THEME.fg(235))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, "" if D.icon_family() else "⏻")

    def _paint_search_icon(self, _e):
        p = QPainter(self.search_icon)
        p.setFont(QFont(D.icon_family() or "Segoe UI", 11))
        p.setPen(D.THEME.fg(170))
        p.drawText(QRectF(0, 0, 24, 24), Qt.AlignmentFlag.AlignCenter, "" if D.icon_family() else "⌕")

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        self.paint_glass(p, r, RADIUS)
        dark = QPainterPath()  # okunurluk için biraz daha koyu cam
        dark.addRoundedRect(r.adjusted(1, 1, -1, -1), RADIUS - 1, RADIUS - 1)
        p.fillPath(dark, D.THEME.overlay(125))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.close_panel()
        else:
            super().keyPressEvent(e)


if __name__ == "__main__":  # tek başına deneme
    from PySide6.QtCore import QSettings

    app = QApplication(sys.argv)
    d = D.Dock(QSettings("WindowsNotchTest", "Launcher"), QGuiApplication.primaryScreen)
    lw = Launcher(d)
    lw.open_panel()
    app.exec()
