import datetime as dt

from app import faellig as FA
from app import store

D = dt.date
S = {"fs_monate": 6, "blaulicht_monate": 12, "modus": "abstand", "vorwarnung_tage": 30}


def fahrer(**kw):
    return store.new_fahrer(id="f1", name="Muster", vorname="Max", **kw)


def termin(art, datum, ids=("f1",), **kw):
    return store.new_termin(art, datum=datum, teilnehmer=list(ids), **kw)


def by_typ(items):
    return {i["typ"] if i["typ"] != "klasse" else i["was"]: i for i in items}


def test_add_months_clamps_month_end():
    assert FA.add_months(D(2026, 8, 31), 6) == D(2027, 2, 28)
    assert FA.add_months(D(2027, 8, 31), 6) == D(2028, 2, 29)
    assert FA.add_months(D(2026, 12, 15), 1) == D(2027, 1, 15)
    assert FA.add_months(D(2026, 3, 15), 12) == D(2027, 3, 15)


def test_calendar_mode():
    assert FA.next_due(D(2026, 3, 10), 6, "kalender") == D(2026, 12, 31)
    assert FA.next_due(D(2026, 7, 1), 6, "kalender") == D(2027, 6, 30)
    assert FA.next_due(D(2026, 1, 2), 12, "kalender") == D(2027, 12, 31)
    assert FA.next_due(D(2026, 12, 31), 12, "kalender") == D(2027, 12, 31)


def test_never_checked_is_overdue_for_both():
    items = by_typ(FA.items_for(fahrer(), [], S, D(2026, 12, 3)))
    assert items["fs"]["status"] == FA.UEBERFAELLIG and items["fs"]["hinweis"] == "noch nie erfasst"
    assert items["blaulicht"]["status"] == FA.UEBERFAELLIG


def test_fs_and_blaulicht_are_independent():
    termine = [termin("fs", "2026-10-01"), termin("blaulicht", "2025-11-01")]
    items = by_typ(FA.items_for(fahrer(), termine, S, D(2026, 12, 3)))
    assert items["fs"]["faellig"] == D(2027, 4, 1) and items["fs"]["status"] == FA.OK
    assert items["blaulicht"]["faellig"] == D(2026, 11, 1) and items["blaulicht"]["status"] == FA.UEBERFAELLIG


def test_boundaries():
    termine = [termin("fs", "2026-06-03")]  # due 2026-12-03
    assert by_typ(FA.items_for(fahrer(), termine, S, D(2026, 12, 3)))["fs"]["status"] == FA.BALD
    assert by_typ(FA.items_for(fahrer(), termine, S, D(2026, 12, 4)))["fs"]["status"] == FA.UEBERFAELLIG
    assert by_typ(FA.items_for(fahrer(), termine, S, D(2026, 11, 2)))["fs"]["status"] == FA.OK
    assert by_typ(FA.items_for(fahrer(), termine, S, D(2026, 11, 3)))["fs"]["status"] == FA.BALD


def test_latest_counts_others_and_undated_ignored():
    termine = [termin("fs", "2026-01-10"), termin("fs", "2026-09-01"), termin("fs", ""),
               termin("fs", "2026-11-30", ids=("f2",))]
    assert by_typ(FA.items_for(fahrer(), termine, S, D(2026, 12, 3)))["fs"]["letzte"] == D(2026, 9, 1)


def test_inactive_and_no_sonderrechte():
    assert FA.items_for(fahrer(aktiv=False), [], S, D(2026, 12, 3)) == []
    items = by_typ(FA.items_for(fahrer(blaulicht=False), [], S, D(2026, 12, 3)))
    assert "blaulicht" not in items and "fs" in items


def test_mangel_overrides():
    t = termin("fs", "2026-11-01", maengel={"f1": "Klasse C abgelaufen"})
    it = by_typ(FA.items_for(fahrer(), [t], S, D(2026, 12, 3)))["fs"]
    assert it["status"] == FA.MANGEL and "abgelaufen" in it["hinweis"]


def test_class_expiry():
    f = fahrer(klassen=[{"klasse": "B", "gueltig_bis": ""}, {"klasse": "CE", "gueltig_bis": "2027-01-15"},
                        {"klasse": "C1", "gueltig_bis": ""}, {"klasse": "D1", "gueltig_bis": "2026-12-02"}])
    items = by_typ(FA.items_for(f, [], S, D(2026, 12, 3)))
    assert items["Klasse CE gültig bis"]["status"] == FA.BALD  # within 90 days
    assert items["Klasse C1 gültig bis"]["status"] == FA.FEHLT
    assert items["Klasse D1 gültig bis"]["status"] == FA.UEBERFAELLIG
    assert "Klasse B gültig bis" not in items
    f["klassen"][3]["gueltig_bis"] = "2026-12-03"  # valid through its last day
    assert by_typ(FA.items_for(f, [], S, D(2026, 12, 3)))["Klasse D1 gültig bis"]["status"] == FA.BALD


def test_vehicles():
    f = fahrer(klassen=[{"klasse": "CE", "gueltig_bis": "2030-01-01"}])
    v1 = {"id": "v1", "bezeichnung": "GW", "klasse": "C1", "aktiv": True}
    v2 = {"id": "v2", "bezeichnung": "MTW+Anh", "klasse": "BE", "aktiv": True}
    t = termin("fahrzeug", "2026-05-01", fahrzeuge=["v1"])
    out = {v["fahrzeug"]["id"]: v for v in FA.vehicles_for(f, [v1, v2], [t], D(2026, 12, 3))}
    assert out["v1"]["frei"] and out["v1"]["eingewiesen"] == D(2026, 5, 1)
    assert not out["v2"]["frei"] and out["v2"]["klasse_ok"]
    f["klassen"][0]["gueltig_bis"] = "2026-01-01"  # expired: CE no longer includes C1
    assert not {v["fahrzeug"]["id"]: v for v in FA.vehicles_for(f, [v1], [t], D(2026, 12, 3))}["v1"]["frei"]
