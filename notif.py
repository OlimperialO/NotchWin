"""
Windows bildirimlerini izleyen modül
------------------------------------
Windows'un yerel bildirim veritabanını (sadece okuyarak) yoklar:
  - yeni gelen bildirimler -> çentikte kısa kart (uygulama simgesi, başlık, içerik)
  - uygulamaların okunmamış sayıları (rozet / bildirim merkezindeki bildirim sayısı) -> dock'ta kırmızı rozet
Hiçbir şey değiştirmez, internete bağlanmaz.
"""

import html
import os
import pathlib
import re
import sqlite3

from PySide6.QtCore import QObject, QTimer, Signal

import dock as D

DB = os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Windows\Notifications\wpndatabase.db")
_TEXT = re.compile(r"<text\b[^>]*>(.*?)</text>", re.S | re.I)
_BADGE = re.compile(r'<badge\b[^>]*\bvalue="([^"]*)"', re.I)

KNOWN_NAMES = {
    "windows.defender.securitycenter": "Windows Güvenliği",
    "microsoft.windows.explorer": "Dosya Gezgini",
    "windows.systemtoast.securityandmaintenance": "Güvenlik ve Bakım",
}


def _payload_text(payload) -> str:
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return bytes(payload).decode("utf-8", "replace")
    return str(payload or "")


def app_display_name(app_id: str) -> str:
    low = app_id.lower()
    if low in KNOWN_NAMES:
        return KNOWN_NAMES[low]
    if "!" in app_id:
        n = D.store_app_name(app_id)
        if n:
            return n
    for name, _lnk, target in _start_apps():
        stem = os.path.splitext(os.path.basename(target))[0].lower()
        if name.lower().replace(" ", "") in low.replace(" ", "") or (len(stem) > 3 and stem in low):
            return name
    base = app_id.split("!")[0].split("_")[0]
    base = base.split(".")[-1] if "." in base else base
    return base[:1].upper() + base[1:]


_start_cache = None


def _start_apps():
    global _start_cache
    if _start_cache is None:
        try:
            _start_cache = D.start_menu_apps()
        except Exception:
            _start_cache = []
    return _start_cache


_icon_cache = {}


def app_icon(app_id: str, size: int = 80):
    if app_id in _icon_cache:
        return _icon_cache[app_id]
    img = None
    if "!" in app_id:
        img = D.packaged_icon(app_id, size)
    if img is None:
        low = app_id.lower()
        for name, _lnk, target in _start_apps():
            stem = os.path.splitext(os.path.basename(target))[0].lower()
            if name.lower().replace(" ", "") in low.replace(" ", "") or (len(stem) > 3 and stem in low):
                img = D.app_image(target, size)
                break
    _icon_cache[app_id] = img
    return img


class NotificationWatcher(QObject):
    toast = Signal(dict)  # {app_id, app, title, body, icon}
    badges = Signal(dict)  # {app_id (küçük harf): sayı}

    def __init__(self, interval_ms: int = 1200):
        super().__init__()
        self.last_id = None
        self._badges = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.interval = interval_ms

    def start(self):
        if os.path.exists(DB):
            self.poll()
            self.timer.start(self.interval)

    def _connect(self):
        return sqlite3.connect(pathlib.Path(DB).as_uri() + "?mode=ro", uri=True, timeout=0.3)

    def poll(self):
        try:
            con = self._connect()
        except Exception:
            return
        try:
            cur = con.cursor()
            top = cur.execute("select coalesce(max(Id), 0) from Notification").fetchone()[0]
            if self.last_id is None:
                self.last_id = top  # açılışta eski bildirimleri gösterme
            elif top > self.last_id:
                rows = cur.execute(
                    "select n.Id, h.PrimaryId, n.Payload from Notification n "
                    "join NotificationHandler h on h.RecordId = n.HandlerId "
                    "where n.Type = 'toast' and n.Id > ? order by n.Id",
                    (self.last_id,),
                ).fetchall()
                self.last_id = top
                for _id, app_id, payload in rows[-3:]:  # aynı anda çok gelirse son üçü
                    texts = [html.unescape(re.sub(r"<[^>]+>", "", t)).strip() for t in _TEXT.findall(_payload_text(payload))]
                    texts = [t for t in texts if t]
                    if not texts:
                        continue
                    self.toast.emit(dict(
                        app_id=app_id,
                        app=app_display_name(app_id),
                        title=texts[0],
                        body=" ".join(texts[1:]),
                        icon=app_icon(app_id),
                    ))
            # rozetler: uygulamanın kendi rozeti varsa o, yoksa bildirim merkezindeki bildirim sayısı
            counts = {}
            for app_id, n in cur.execute(
                "select h.PrimaryId, count(*) from Notification n join NotificationHandler h on h.RecordId = n.HandlerId "
                "where n.Type = 'toast' group by h.PrimaryId"
            ):
                counts[app_id.lower()] = int(n)
            for app_id, payload in cur.execute(
                "select h.PrimaryId, n.Payload from Notification n join NotificationHandler h on h.RecordId = n.HandlerId "
                "where n.Type = 'badge'"
            ):
                m = _BADGE.search(_payload_text(payload))
                if m:
                    v = m.group(1)
                    if v.isdigit():
                        counts[app_id.lower()] = int(v)
                    elif v and v != "none":
                        counts[app_id.lower()] = max(counts.get(app_id.lower(), 0), 1)  # simge rozeti (●)
                    else:
                        counts.pop(app_id.lower(), None)
            counts = {k: v for k, v in counts.items() if v > 0}
            if counts != self._badges:
                self._badges = counts
                self.badges.emit(dict(counts))
        except Exception:
            pass
        finally:
            con.close()
