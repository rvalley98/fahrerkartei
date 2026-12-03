"""Background thread: reads the names on protocols that are waiting for recognition.

A Termin is queued by setting termin["erkennung"] = {"status": "wartet"}. If Ollama is not
reachable (still starting, model missing) it simply stays queued and is tried again later.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from PIL import Image

from . import images
from . import store
from .recognize import Recognizer, Unavailable

log = logging.getLogger("worker")
POLL_SECONDS = 5


def queued(data: dict[str, Any]) -> list[str]:
    return [t["id"] for t in data["termine"] if (t.get("erkennung") or {}).get("status") in ("wartet", "laeuft")]


def merge(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Results of the pages of one protocol -> one: first date/name found, all rows in order."""
    keys = ("titel", "fahrzeug", "kennzeichen", "datum", "unterweiser", "thema")
    out: dict[str, Any] = {**{k: "" for k in keys}, "personen": []}
    for r in results:
        for k in keys:
            out[k] = out[k] or r.get(k, "")
        out["personen"] += r.get("personen", [])
    return out


def orient(name: str, rec: Recognizer) -> None:
    """A photo taken sideways is turned upright (and saved so) before it is read: the text
    direction is measured, which of the two ways is right the model decides."""
    with Image.open(images.path(name)) as im:
        if not images.text_runs_vertically(im):
            return
        turned = im.rotate(-90, expand=True)
    if rec.upside_down(turned):
        images.rotate(name, 270)
    else:
        images.rotate(name, 90)
    log.info("Seite %s gedreht", name)


def process(termin_id: str, rec: Recognizer) -> None:
    data = store.load()
    try:
        files = [d["datei"] for d in store.find(data["termine"], termin_id)["dateien"]]
    except KeyError:
        return

    def set_state(**kw: Any) -> None:
        def fn(d: dict[str, Any]) -> None:
            try:
                t = store.find(d["termine"], termin_id)
            except KeyError:
                return
            t["erkennung"] = {**(t.get("erkennung") or {}), **kw}
        store.update(fn)

    set_state(status="laeuft", fertig=0, seiten=len(files), fehler="")
    results = []
    for n, name in enumerate(files, 1):
        try:
            orient(name, rec)
            with Image.open(images.path(name)) as im:
                results.append(rec.recognize(im))
        except Unavailable:
            set_state(status="wartet")
            raise
        except Exception as e:  # unreadable answer, timeout: report, keep the rest
            log.exception("Erkennung %s Seite %s", termin_id, n)
            set_state(status="fehler", fehler=f"Seite {n}: {e}")
            return
        set_state(fertig=n)
    set_state(status="fertig", ergebnis=merge(results), zeit=store.now(), uebernommen=False)


class Worker(threading.Thread):
    def __init__(self, rec: Recognizer):
        super().__init__(daemon=True, name="worker")
        self.rec = rec
        self.halt = threading.Event()
        self.wake = threading.Event()

    def run(self) -> None:
        while not self.halt.is_set():
            if self.rec.enabled:
                for termin_id in queued(store.load()):
                    try:
                        process(termin_id, self.rec)
                    except Unavailable:
                        break
            self.wake.wait(POLL_SECONDS)
            self.wake.clear()

    def stop(self) -> None:
        self.halt.set()
        self.wake.set()
