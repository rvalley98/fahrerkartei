import datetime as dt

from app import klassen as K
from app import match


def test_normalize_and_split():
    assert K.normalize("c1 e") == "C1E"
    assert K.normalize("Kl. ce") == "CE"
    assert K.normalize("xyz") == ""
    assert K.split("B, BE, C1E") == ["B", "BE", "C1E"]
    assert K.split("B BE C") == ["B", "BE", "C"]
    assert K.split("B/BE") == ["B", "BE"]


def test_closure():
    assert {"C", "C1", "C1E", "BE", "B"} <= K.closure({"CE"})
    assert "C" not in K.closure({"C1E"})


def test_parse_date():
    assert K.parse_date("1.3.2026") == dt.date(2026, 3, 1)
    assert K.parse_date("01.03.26") == dt.date(2026, 3, 1)
    assert K.parse_date("2026-03-01") == dt.date(2026, 3, 1)
    assert K.parse_date("31.02.2026") is None
    assert K.parse_date("") is None
    assert K.parse_date("01.02.30") == dt.date(1930, 2, 1)  # a birthday
    assert K.parse_date("01.02.30", zukunft=True) == dt.date(2030, 2, 1)  # an expiry date


FAHRER = [
    {"id": "a", "name": "Müller", "vorname": "Jürgen"},
    {"id": "b", "name": "Schmidt", "vorname": "Anna"},
    {"id": "c", "name": "Schmitt", "vorname": "Anna"},
    {"id": "d", "name": "Weber", "vorname": "Tobias"},
]


def test_match_both_orders_and_umlauts():
    assert match.best({"name": "Mueller", "vorname": "Juergen"}, FAHRER)[0]["id"] == "a"
    assert match.best({"name": "Tobias", "vorname": "Weber"}, FAHRER)[0]["id"] == "d"
    assert match.best({"name": "Webr", "vorname": "Tobias"}, FAHRER)[0]["id"] == "d"


def test_match_birthdate():
    fahrer = FAHRER + [{"id": "e", "name": "Schmidt", "vorname": "Jan", "geburtsdatum": "1990-10-08"}]
    # badly read surname, but the birth date fits
    assert match.best({"name": "Schnidl", "vorname": "Jan", "geburtsdatum": "08.10.1990"}, fahrer)[0]["id"] == "e"
    # same name, other birth date: not the same person
    assert match.best({"name": "Schmidt", "vorname": "Jan", "geburtsdatum": "01.01.1970"}, fahrer)[0] is None


def test_match_ambiguous_or_unknown():
    assert match.best({"name": "Schmit", "vorname": "Anna"}, FAHRER)[0] is None  # Schmidt or Schmitt?
    assert match.best({"name": "Neumann", "vorname": "Lea"}, FAHRER)[0] is None


def test_split_name():
    from app.recognize import split_name
    assert split_name("Sommer, Jonas", "Jonas") == ("Sommer", "Jonas")
    assert split_name("Muster, Max", "") == ("Muster", "Max")
    assert split_name("Ansgar Brink", "Ansgar") == ("Brink", "Ansgar")
    assert split_name("Weber", "Tobias") == ("Weber", "Tobias")


def test_clean_drops_club_as_instructor():
    from app.recognize import clean
    assert clean({"unterweiser": "DLRG-Greven e.V."})["unterweiser"] == ""
    assert clean({"unterweiser": "Kim Lehr"})["unterweiser"] == "Kim Lehr"


def test_old_class_3_and_slash():
    assert K.split("BE/C1E") == ["BE", "C1E"]
    assert set(K.split("B/3")) == {"B", "BE", "C1", "C1E", "AM", "L"}
    assert "C1E" in K.split("Kl. 3")


def test_pick_date():
    from app.recognize import pick_date
    assert pick_date({"unterschrift_ausbilder": "", "unterschrift_eingewiesener": "", "erledigt": "21.3.26",
                      "feld_datum": "24.03.26"}) == "21.03.2026"
    assert pick_date({"unterschrift_ausbilder": "12.10.18", "unterschrift_eingewiesener": "18.10.18",
                      "erledigt": "", "feld_datum": ""}) == "12.10.2018"
    assert pick_date({"unterschrift_ausbilder": "Datum", "feld_datum": ""}) == ""


def test_match_registernummer():
    fahrer = [{"id": "x", "name": "Wiedemeier", "vorname": "Klaus", "registernummer": "234000C3094"},
              {"id": "y", "name": "Wiedemann", "vorname": "Klara", "registernummer": ""}]
    assert match.best({"name": "Wiedenmeyer", "vorname": "Klaus", "registernummer": "234000 C3094"}, fahrer)[0]["id"] == "x"


def test_list_names_both_orders():
    from app.recognize import split_list_names
    rows = [{"name": n, "vorname": ""} for n in ("Hollmann Andreas", "Terbeck Markus", "Dransfeld", "Overkamp Julius")]
    split_list_names(rows)
    assert [(r["name"], r["vorname"]) for r in rows] == [("Hollmann", "Andreas"), ("Terbeck", "Markus"), ("Dransfeld", ""),
                                                         ("Overkamp", "Julius")]
    rows = [{"name": n, "vorname": ""} for n in ("Lars Hagedorn", "Thomas", "Frau Wessling", "Tizian Brockmann", "Lara Kemper")]
    split_list_names(rows)
    assert [(r["name"], r["vorname"]) for r in rows] == [("Hagedorn", "Lars"), ("", "Thomas"), ("Wessling", ""),
                                                         ("Brockmann", "Tizian"), ("Kemper", "Lara")]
    rows = [{"name": "Weber", "vorname": "Tobias"}]  # already split: untouched
    split_list_names(rows)
    assert rows == [{"name": "Weber", "vorname": "Tobias"}]
