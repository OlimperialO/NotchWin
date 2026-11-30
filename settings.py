"""
Ayarlar penceresi
-----------------
Tepsi / dock sağ tık menüsündeki ayarları derli toplu bir pencerede gösterir.
Menüdeki eylemlerin kendisine bağlıdır: burada değişen menüde, menüde değişen burada görünür.

  Açılıp kapanan ayarlar   -> anahtar (toggle)
  Seçenek grupları          -> açılır liste (boyut, tema, vurgu rengi, açılma hızı, ekran)
  Tek seferlik eylemler     -> düğme (pano geçmişini temizle, uygulama / klasör ekle, çıkış)
"""

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QAction, QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import dock as D


class Toggle(QAbstractButton):
    """Windows 11 tarzı açma / kapama anahtarı."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._animate)

    def sizeHint(self):
        return QSize(44, 22)

    def setChecked(self, on: bool):
        super().setChecked(on)
        self._anim.stop()
        self._pos = 1.0 if on else 0.0
        self.update()

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _on_anim(self, v):
        self._pos = float(v)
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        t = D.THEME
        acc = t.accent()
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        if self.isChecked():
            p.fillPath(path, acc)
        else:
            p.setPen(t.fg(150))
            p.drawPath(path)
        k = self._pos
        d = r.height() - (6 if self.isChecked() else 8)
        x = r.x() + 4 + k * (r.width() - 8 - d)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255) if self.isChecked() else t.fg(200))
        p.drawEllipse(QRectF(x, r.center().y() - d / 2, d, d))


def _split(text: str):
    """'Başlık (açıklama)' -> ('Başlık', 'açıklama')"""
    text = text.replace("&", "").rstrip("…").strip()
    if " (" in text and text.endswith(")"):
        a, b = text.split(" (", 1)
        return a.strip(), b[:-1].strip()
    return text, ""


class SettingsWindow(QWidget):
    def __init__(self, menu, skip=()):
        super().__init__(None, Qt.WindowType.Window)
        self.menu = menu
        self.skip = set(skip)
        self.setWindowTitle("Çentik ve Dock ayarları")
        self.setObjectName("settingsRoot")
        self.resize(600, 760)
        self.setMinimumSize(480, 420)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.scroll)
        self._links = []  # (eylem, bağlantı) - pencere yeniden kurulunca kopar

    def showEvent(self, e):
        self.rebuild()  # tema / menü değişmiş olabilir
        super().showEvent(e)

    def open(self):
        self.show()
        self.raise_()
        self.activateWindow()

    # ---- kurulum ---------------------------------------------------------------
    def rebuild(self):
        for act, sig, fn in self._links:
            try:
                getattr(act, sig).disconnect(fn)
            except Exception:
                pass
        self._links = []
        t = D.THEME
        acc = t.accent()
        bg = t.solid().name()
        card = "rgba(255,255,255,0.05)" if t.dark else "rgba(255,255,255,0.85)"
        border = "rgba(255,255,255,0.08)" if t.dark else "rgba(0,0,0,0.08)"
        self.setStyleSheet(
            f"QWidget {{ background: transparent; color: {t.css(240)}; font: 10pt 'Segoe UI'; }}"
            f"QWidget#settingsRoot, QWidget#settingsHost {{ background: {bg}; }}"
            f"QFrame#card {{ background: {card}; border: 1px solid {border}; border-radius: 10px; }}"
            "QLabel { background: transparent; }"
            f"QLabel#desc {{ color: {t.css(140)}; font: 9pt 'Segoe UI'; }}"
            f"QLabel#section {{ color: {t.css(255)}; font: 600 11pt 'Segoe UI'; padding: 14px 4px 4px 4px; }}"
            f"QLabel#title {{ color: {t.css(255)}; font: 600 20pt 'Segoe UI'; padding: 4px; }}"
            f"QComboBox {{ background: {t.css(18)}; border: 1px solid {border}; border-radius: 6px; padding: 5px 10px; min-width: 150px; color: {t.css(240)}; }}"
            f"QComboBox QAbstractItemView {{ background: {bg}; color: {t.css(240)}; selection-background-color: {acc.name()}; border: 1px solid {border}; }}"
            f"QPushButton {{ background: {t.css(20)}; border: 1px solid {border}; border-radius: 6px; padding: 6px 14px; color: {t.css(240)}; }}"
            f"QPushButton:hover {{ background: {t.css(36)}; }}"
            "QPushButton#danger { color: #ff6b6b; }"
            f"QScrollBar:vertical {{ background: transparent; width: 8px; }} QScrollBar::handle:vertical {{ background: {t.css(60)}; border-radius: 3px; min-height: 30px; }}"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }"
        )
        host = QWidget()
        host.setObjectName("settingsHost")
        v = QVBoxLayout(host)
        v.setContentsMargins(24, 18, 24, 24)
        v.setSpacing(6)
        title = QLabel("Ayarlar")
        title.setObjectName("title")
        v.addWidget(title)

        groups, cur = [], []
        for a in self.menu.actions():
            if a.isSeparator():
                if cur:
                    groups.append(cur)
                cur = []
            elif a not in self.skip and a.isVisible():
                cur.append(a)
        if cur:
            groups.append(cur)
        names = ["Genel", "Dock", "Pano", "Çıkış"]
        for gi, group in enumerate(groups):
            sec = QLabel(names[gi] if gi < len(names) else "")
            sec.setObjectName("section")
            if sec.text():
                v.addWidget(sec)
            cardw = QFrame()
            cardw.setObjectName("card")
            cv = QVBoxLayout(cardw)
            cv.setContentsMargins(16, 8, 16, 8)
            cv.setSpacing(0)
            rows = [self._row(a) for a in group]
            rows = [r for r in rows if r is not None]
            for k, r in enumerate(rows):
                if k:
                    line = QFrame()
                    line.setFixedHeight(1)
                    line.setStyleSheet(f"background: {border};")
                    cv.addWidget(line)
                cv.addWidget(r)
            if rows:
                v.addWidget(cardw)
        v.addStretch()
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(host)

    def _row(self, a: QAction):
        title, desc = _split(a.text())
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 10, 0, 10)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        tl = QLabel(title)
        texts.addWidget(tl)
        if desc:
            dl = QLabel(desc[:1].upper() + desc[1:])
            dl.setObjectName("desc")
            dl.setWordWrap(True)
            texts.addWidget(dl)
        h.addLayout(texts, 1)
        sub = a.menu()
        if sub is not None:
            opts = [x for x in sub.actions() if not x.isSeparator()]
            if not opts or not all(x.isCheckable() for x in opts):
                return None
            box = QComboBox()
            for x in opts:
                box.addItem(x.text().replace("&", ""))
            box.setCurrentIndex(next((i for i, x in enumerate(opts) if x.isChecked()), 0))
            box.activated.connect(lambda i, o=opts: o[i].trigger())
            h.addWidget(box)
            for i, x in enumerate(opts):
                fn = (lambda on, i=i, b=box: on and b.setCurrentIndex(i))
                x.toggled.connect(fn)
                self._links.append((x, "toggled", fn))
        elif a.isCheckable():
            tg = Toggle()
            tg.setChecked(a.isChecked())
            tg.toggled.connect(lambda on, act=a: act.isChecked() != on and act.setChecked(on))
            fn = (lambda on, t_=tg: t_.isChecked() != on and t_.setChecked(on))
            a.toggled.connect(fn)
            self._links.append((a, "toggled", fn))
            h.addWidget(tg)
        else:
            btn = QPushButton(title if len(title) < 28 else "Uygula")
            if title.lower().startswith("çıkış"):
                btn.setObjectName("danger")
                tl.setText("Programı kapat")
            btn.clicked.connect(a.trigger)
            h.addWidget(btn)
        return row
