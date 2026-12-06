import datetime as dt
import io
import urllib.parse

from fastapi.testclient import TestClient
from PIL import Image

from app import main, store, worker
from app.recognize import NoneRecognizer


class FakeRecognizer(NoneRecognizer):
    enabled = True

    def state(self):
        return "ok"

    def status(self):
        return True, "bereit"

    def recognize(self, image):
        return {"datum": "14.03.2026", "unterweiser": "Kim Lehr", "thema": "Sonderrechte",
                "personen": [{"name": "Muster", "vorname": "Max", "klassen": "B, BE, C1E", "gueltig_bis": "", "unterschrieben": "ja"},
                             {"name": "Neu", "vorname": "Lea", "klassen": "B, C1", "gueltig_bis": "01.02.30", "unterschrieben": "ja"}]}


def client(rec=None):
    c = TestClient(main.app)
    c.__enter__()
    main.state["recognizer"] = rec or NoneRecognizer()
    return c


def jpg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(buf, "JPEG")
    return buf.getvalue()


def new_driver(c, **extra):
    form = {"name": "Muster", "vorname": "Max", "aktiv": "1", "blaulicht": "1", "s_count": "1",
            "s_bez_0": "Halle", "s_nr_0": "7", "s_aus_0": "2026-01-05", **extra}
    r = c.post("/fahrer/neu", data=form, follow_redirects=False)
    assert r.status_code == 303
    return store.load()["fahrer"][-1]


def test_driver_control_overview_flow():
    c = client()
    assert "Noch keine Fahrer" in c.get("/").text
    b_index = store_index("B")
    f = new_driver(c, **{f"k_{b_index}": "1"})
    assert f["klassen"] == [{"klasse": "B", "gueltig_bis": ""}]
    assert f["schluessel"][0]["nummer"] == "7"
    page = c.get("/").text
    assert "Muster, Max" in page and "noch nie erfasst" in page

    today = dt.date.today().isoformat()
    r = c.post(f"/fahrer/{f['id']}/erledigt", data={"art": "fs", "datum": today, "durch": "Kim"}, follow_redirects=False)
    assert r.status_code == 303
    page = c.get("/?typ=fs").text
    assert "noch nie erfasst" not in page  # fs done, only blaulicht left (filtered out)
    assert "noch nie erfasst" in c.get("/?typ=blaulicht").text
    assert "Muster, Max" in c.get("/fahrer").text
    for url in ("/fahrer", f"/fahrer/{f['id']}", "/termine", "/fahrzeuge", "/einstellungen", "/hilfe", "/druck"):
        assert c.get(url).status_code == 200, url
    x = c.get("/export.xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def store_index(k):
    from app import klassen
    return klassen.KLASSEN.index(k)


def test_batch_control_with_upload_and_mangel():
    c = client()
    f1 = new_driver(c)
    f2 = new_driver(c, name="Weber", vorname="Tobias")
    r = c.post("/termine/neu", data={"art": "fs", "datum": "2026-11-20"},
               files=[("dateien", ("liste.jpg", jpg(), "image/jpeg"))], follow_redirects=False)
    tid = r.headers["location"].split("/termin/")[1].split("?")[0]
    assert c.get(f"/termin/{tid}").status_code == 200
    c.post(f"/termin/{tid}", data={"art": "fs", "datum": "2026-11-20", "teilnehmer": [f1["id"], f2["id"]],
                                   f"mangel_{f2['id']}": "FS nicht dabei"})
    t = store.find(store.load()["termine"], tid)
    assert t["teilnehmer"] == [f1["id"], f2["id"]] and t["maengel"] == {f2["id"]: "FS nicht dabei"}
    assert len(t["dateien"]) == 1
    datei = t["dateien"][0]["datei"]
    assert c.get(f"/nachweis/{datei}").status_code == 200
    assert c.post(f"/termin/{tid}/datei/{datei}/drehen", data={"grad": "90"}).status_code == 200
    assert "Mangel" in c.get("/").text


def test_recognition_suggests_and_creates_driver():
    c = client(FakeRecognizer())
    f = new_driver(c, **{f"k_{store_index('B')}": "1"})
    r = c.post("/termine/neu", data={"art": "blaulicht", "erkennen": "1"},
               files=[("dateien", ("p.jpg", jpg(), "image/jpeg"))], follow_redirects=False)
    tid = r.headers["location"].split("/termin/")[1].split("?")[0]
    assert store.find(store.load()["termine"], tid)["erkennung"]["status"] == "wartet"
    worker.process(tid, FakeRecognizer())
    t = store.find(store.load()["termine"], tid)
    assert t["erkennung"]["status"] == "fertig" and t["teilnehmer"] == []  # nothing counted yet

    page = c.get(f"/termin/{tid}").text
    assert "nicht gefunden" in page and "Klassen ergänzen: BE, C1E" in page
    assert 'value="2026-03-14"' in page  # date suggested from the protocol
    assert "auf Prüfung" in c.get("/").text

    c.post(f"/termin/{tid}/neuer-fahrer", data={"index": "1"})
    lea = next(x for x in store.load()["fahrer"] if x["name"] == "Neu")
    assert {"klasse": "C1", "gueltig_bis": "2030-02-01"} in lea["klassen"]

    c.post(f"/termin/{tid}", data={"art": "blaulicht", "datum": "2026-03-14", "teilnehmer": [f["id"], lea["id"]],
                                   "klassen_0": f["id"]})
    data = store.load()
    t = store.find(data["termine"], tid)
    assert set(t["teilnehmer"]) == {f["id"], lea["id"]} and t["erkennung"]["uebernommen"]
    assert [e["klasse"] for e in store.find(data["fahrer"], f["id"])["klassen"]] == ["B", "BE", "C1E"]
    assert "auf Prüfung" not in c.get("/").text


def _recognised_termin(c, rec, art="blaulicht"):
    r = c.post("/termine/neu", data={"art": art, "erkennen": "1"},
               files=[("dateien", ("p.jpg", jpg(), "image/jpeg"))], follow_redirects=False)
    tid = r.headers["location"].split("/termin/")[1].split("?")[0]
    worker.process(tid, rec)
    return tid


def test_deleting_a_termin_undoes_what_it_put_into_the_drivers():
    c = client(FakeRecognizer())
    f = new_driver(c, **{f"k_{store_index('B')}": "1"})
    keep = _recognised_termin(c, FakeRecognizer())
    tid = _recognised_termin(c, FakeRecognizer())
    # the other Termin took over C1E too (not BE): C1E stays when this one is deleted
    store.update(lambda d: store.find(d["termine"], keep).__setitem__("uebernommen", {f["id"]: ["C1E"]}))
    c.post(f"/termin/{tid}/neuer-fahrer", data={"index": "1"})
    lea = next(x for x in store.load()["fahrer"] if x["name"] == "Neu")
    c.post(f"/termin/{tid}", data={"art": "blaulicht", "datum": "2026-03-14", "teilnehmer": [f["id"], lea["id"]],
                                   "klassen_0": f["id"]})
    assert [e["klasse"] for e in store.find(store.load()["fahrer"], f["id"])["klassen"]] == ["B", "BE", "C1E"]

    r = c.post(f"/termin/{tid}/loeschen", data={"sicher": "1"}, follow_redirects=False)
    note = urllib.parse.unquote_plus(r.headers["location"])
    assert "1 übernommene Klasse(n) entfernt" in note and "(Neu, Lea)" in note, note
    data = store.load()
    assert [e["klasse"] for e in store.find(data["fahrer"], f["id"])["klassen"]] == ["B", "C1E"]
    assert lea["id"] not in {x["id"] for x in data["fahrer"]}  # created from it and used nowhere else
    assert [t["id"] for t in data["termine"]] == [keep]


def test_deleting_an_einweisung_removes_the_derived_blaulicht_but_keeps_used_drivers():
    c = client(FormRecognizer())
    f = new_driver(c)
    tid = _recognised_termin(c, FormRecognizer(), art="fahrer")
    c.post(f"/termin/{tid}/neuer-fahrer", data={"index": "0"})
    neu = next(x for x in store.load()["fahrer"] if x["id"] != f["id"])
    c.post(f"/termin/{tid}", data={"art": "fahrer", "datum": "2026-03-21", "teilnehmer": [neu["id"]],
                                   "sonderrechte_0": neu["id"]})
    store.update(lambda d: d["termine"].append(store.new_termin("fs", datum="2026-04-01", teilnehmer=[neu["id"]])))
    assert len([t for t in store.load()["termine"] if t["art"] == "blaulicht"]) == 1

    r = c.post("/termine/loeschen", data={"auswahl": [tid], "sicher": "1"}, follow_redirects=False)
    assert "1 daraus abgeleitete Blaulichtunterweisung(en) gelöscht" in urllib.parse.unquote_plus(r.headers["location"])
    data = store.load()
    assert not [t for t in data["termine"] if t["art"] == "blaulicht"]
    kept = store.find(data["fahrer"], neu["id"])  # still on the Führerscheinkontrolle: stays
    assert kept["klassen"] == []  # but the classes it got from the deleted form are gone


def test_vehicles_and_settings():
    c = client()
    c.post("/fahrzeuge", data={"bez_neu": "MTW", "kz_neu": "XX-DL 1", "kl_neu": "B"})
    v = store.load()["fahrzeuge"][0]
    assert v["klasse"] == "B" and v["aktiv"]
    c.post("/einstellungen", data={"fs_monate": "6", "blaulicht_monate": "12", "vorwarnung_tage": "45", "modus": "kalender"})
    e = store.load()["einstellungen"]
    assert e["modus"] == "kalender" and e["vorwarnung_tage"] == 45


def test_delete_driver_removes_from_termine():
    c = client()
    f = new_driver(c)
    c.post(f"/fahrer/{f['id']}/erledigt", data={"art": "fs", "datum": "2026-11-01"})
    c.post(f"/fahrer/{f['id']}/loeschen", data={})  # without confirmation: nothing happens
    assert store.load()["fahrer"]
    c.post(f"/fahrer/{f['id']}/loeschen", data={"sicher": "1"})
    data = store.load()
    assert not data["fahrer"] and data["termine"][0]["teilnehmer"] == []


def test_save_during_recognition_keeps_suggestions():
    c = client(FakeRecognizer())
    new_driver(c)
    r = c.post("/termine/neu", data={"art": "blaulicht", "erkennen": "1"},
               files=[("dateien", ("p.jpg", jpg(), "image/jpeg"))], follow_redirects=False)
    tid = r.headers["location"].split("/termin/")[1].split("?")[0]
    c.post(f"/termin/{tid}", data={"art": "blaulicht", "datum": "2026-03-14"})  # saved while still waiting
    worker.process(tid, FakeRecognizer())
    assert not store.find(store.load()["termine"], tid)["erkennung"]["uebernommen"]
    assert "auf Prüfung" in c.get("/").text


class FormRecognizer(FakeRecognizer):
    """A single-person Einweisungsbogen for a vehicle."""

    def recognize(self, image):
        return {"titel": "Fahrereinweisung Gerätewagen Wasserrettung", "fahrzeug": "Transit GW-W", "kennzeichen": "ST-P 3581",
                "datum": "21.03.2026", "unterweiser": "Kim Lehr", "thema": "",
                "personen": [{"name": "Muster", "vorname": "Max", "geburtsdatum": "", "klassen": "B, BE", "gueltig_bis": "",
                              "registernummer": "123", "sonderrechte": "01.02.2025", "funk": "ja", "rsa": "", "anhaenger": "",
                              "unterschrieben": "ja"}]}


def test_batch_of_single_forms_queue_vehicle_and_sonderrechte():
    c = client(FormRecognizer())
    f = new_driver(c)
    r = c.post("/termine/neu", data={"art": "fahrer", "einzeln": "1", "erkennen": "1"},
               files=[("dateien", (f"IMG_{i}.jpg", jpg(), "image/jpeg")) for i in range(3)], follow_redirects=False)
    assert r.headers["location"].startswith("/termine")
    termine = store.load()["termine"]
    assert len(termine) == 3 and all(len(t["dateien"]) == 1 and t["erkennung"]["status"] == "wartet" for t in termine)
    for t in termine:
        worker.process(t["id"], FormRecognizer())
    first = termine[0]["id"]
    page = c.get(f"/termin/{first}").text
    assert "als Fahrzeug anlegen" in page and "Speichern &amp; nächstes (2 offen)" in page
    assert "als Blaulichtunterweisung übernehmen" in page

    c.post(f"/termin/{first}/fahrzeug-anlegen")
    data = store.load()
    v = data["fahrzeuge"][0]
    assert v["kennzeichen"] == "ST-P 3581" and store.find(data["termine"], first)["fahrzeuge"] == [v["id"]]
    # the second form is matched to the vehicle by its number plate (spacing ignored)
    page = c.get(f"/termin/{termine[1]['id']}").text
    assert "= Transit GW-W" in page

    r = c.post(f"/termin/{first}", data={"art": "fahrzeug", "datum": "2026-03-21", "fahrzeuge": [v["id"]],
                                          "teilnehmer": [f["id"]], "sonderrechte_0": f["id"], "weiter": "1"},
               follow_redirects=False)
    assert r.headers["location"].startswith(f"/termin/{termine[1]['id']}")
    data = store.load()
    bl = [t for t in data["termine"] if t["art"] == "blaulicht"]
    assert len(bl) == 1 and bl[0]["datum"] == "2025-02-01" and bl[0]["teilnehmer"] == [f["id"]]
    # saving again does not create a second one
    c.post(f"/termin/{first}", data={"art": "fahrzeug", "datum": "2026-03-21", "fahrzeuge": [v["id"]],
                                      "teilnehmer": [f["id"]], "sonderrechte_0": f["id"]})
    assert len([t for t in store.load()["termine"] if t["art"] == "blaulicht"]) == 1
    fz = {x["fahrzeug"]["id"]: x for x in __import__("app.faellig", fromlist=["x"]).vehicles_for(
        store.find(store.load()["fahrer"], f["id"]), store.load()["fahrzeuge"], store.load()["termine"], dt.date.today())}
    assert fz[v["id"]]["eingewiesen"] == dt.date(2026, 3, 21)


def test_vehicle_match_by_short_name():
    from app.main import _vehicle_match
    vs = [{"id": "a", "bezeichnung": "GW-W", "kennzeichen": "XX-A-1234"}, {"id": "b", "bezeichnung": "GW-TAU", "kennzeichen": ""}]
    assert _vehicle_match({"fahrzeug": "Transit GW-W", "kennzeichen": "XX-P-1234"}, vs) == "a"
    assert _vehicle_match({"fahrzeug": "ELW 1", "kennzeichen": ""}, vs) is None


def test_bulk_delete_termine_fahrer_fahrzeuge():
    c = client()
    f1, f2 = new_driver(c), new_driver(c, name="Weber", vorname="Tobias")
    for f in (f1, f2):
        c.post(f"/fahrer/{f['id']}/erledigt", data={"art": "fs", "datum": "2026-11-01"},
               files=[("dateien", ("x.jpg", jpg(), "image/jpeg"))])
    c.post("/fahrzeuge", data={"bez_neu": "MTW"})
    ts = store.load()["termine"]
    datei = ts[0]["dateien"][0]["datei"]
    c.post("/termine/loeschen", data={"auswahl": [ts[0]["id"]]})  # not confirmed
    assert len(store.load()["termine"]) == 2
    c.post("/termine/loeschen", data={"auswahl": [ts[0]["id"]], "sicher": "1"})
    assert len(store.load()["termine"]) == 1
    assert c.get(f"/nachweis/{datei}").status_code == 404
    c.post("/fahrerliste/loeschen", data={"auswahl": [f2["id"]], "sicher": "1"})
    data = store.load()
    assert [f["id"] for f in data["fahrer"]] == [f1["id"]] and data["termine"][0]["teilnehmer"] == []
    v = data["fahrzeuge"][0]
    c.post("/fahrzeuge", data={f"bez_{v['id']}": "MTW", f"loeschen_{v['id']}": "1"})
    assert store.load()["fahrzeuge"] == []


def test_participants_visible_on_list_and_termin():
    c = client()
    f1, f2 = new_driver(c), new_driver(c, name="Weber", vorname="Tobias")
    r = c.post("/termine/neu", data={"art": "blaulicht", "datum": "2026-03-14"}, follow_redirects=False)
    tid = r.headers["location"].split("/termin/")[1].split("?")[0]
    assert "Noch niemand gespeichert" in c.get(f"/termin/{tid}").text
    c.post(f"/termin/{tid}", data={"art": "blaulicht", "datum": "2026-03-14", "teilnehmer": [f1["id"], f2["id"]]})
    page = c.get(f"/termin/{tid}").text
    assert "Eingewiesen (2)" in page and "Weber, Tobias" in page
    lst = c.get("/termine").text
    assert "Muster, Max" in lst and "Weber, Tobias" in lst
