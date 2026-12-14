"""
Fichier    : tests/test_imports.py
Codeur     : Youssef Bahloul
Module     : Import (F3)
Rôle       : Tests de l'import Excel/CSV : format, NULL, doublons, rejets, historique
Dépend de  : tests/conftest.py, app/routes/imports.py
Utilisé par: aucun fichier du projet
"""

import io

import pytest
from openpyxl import Workbook

from app import db

ENTETE = "ID_LIGNE;ID_CARTE_OLT;NO_PORT;ONU_ID;F_SUSP;ADMIN_STATUS;OPER_STATUS;OLT_POWER_TX;OLT_RX_ONT_POWER;ONU_POWER_TX;ONU_POWER_RX;DESGOUV"


@pytest.fixture(autouse=True)
def nettoyage(base):
    yield
    db.executer("DELETE FROM lignes WHERE id_ligne BETWEEN 7000 AND 7999")


def envoyer(client, texte: str, nom="reseau.csv"):
    return client.post("/api/imports", files={"fichier": (nom, texte.encode("utf-8"), "text/csv")})


def test_import_csv_complet(admin):
    r = envoyer(admin, "\n".join([
        ENTETE,
        "7001;20940;1;1;0;1;1;3,5;-23,1;2,3;-20,5;SFAX",            # correcte (virgules décimales)
        "7002;20940;1;2;0;1;1;3.5;-35;2.3;-32;sfax ",               # correcte, hors seuils
        "7003;20940;1;3;0;0;0;;;;-;SFAX",                           # hors ligne, mesures absentes
        "7001;20940;1;1;0;1;1;3,5;-23,1;2,3;-20,5;SFAX",            # doublon identique
        "7004;20940;1;4;0;1;1;3.5;-23;2.3;-20;SFAX",                # même ID que la suivante,
        "7004;20940;1;4;0;1;1;3.5;-25;2.3;-22;SFAX",                #   valeurs différentes : rejet x2
        "7005;20940;1;5;2;1;1;3.5;-23;2.3;-20;SFAX",                # F_SUSP = 2 : rejet
        "7006;20940;1;6;0;1;1;abc;-23;2.3;-20;SFAX",                # texte : rejet
        "7007;20940;1;7;0;1;1;3.5;-99;2.3;-20;SFAX",                # -99 dBm impossible : rejet
        "7008;20940;1;8;1;1;1;3.5;-23;2.3;-20;",                    # gouvernorat vide : rejet
    ]))
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["lues"], d["acceptees"], d["nouvelles"], d["doublons_identiques"], d["nb_rejets"]) == (10, 3, 3, 1, 6)
    assert d["mesures"] == 2                                   # 7003 n'a aucune mesure
    motifs = {x["ligne"]: x["motif"] for x in d["rejets"]}
    assert "plusieurs fois" in motifs[6] and "plusieurs fois" in motifs[7]
    assert "F_SUSP" in motifs[8] and "nombre" in motifs[9] and "impossible" in motifs[10] and "gouvernorat" in motifs[11]

    assert db.un("SELECT gouvernorat FROM lignes WHERE id_ligne = 7002")["gouvernorat"] == "SFAX"
    regles_7002 = {x["regle"] for x in db.tous("SELECT regle FROM diagnostics WHERE id_ligne = 7002 AND source = 'regles'")}
    assert regles_7002 == {"OLT_RX_ONT_POWER", "ONU_POWER_RX"}


def test_reimport_met_a_jour(admin):
    envoyer(admin, f"{ENTETE}\n7010;1;1;1;0;1;1;3.5;-23;2.3;-20;SFAX")
    d = envoyer(admin, f"{ENTETE}\n7010;1;1;1;0;1;1;3.5;-24;2.3;-21;SFAX").json()
    assert (d["nouvelles"], d["mises_a_jour"]) == (0, 1)
    assert db.un("SELECT COUNT(*) AS n FROM mesures WHERE id_ligne = 7010")["n"] == 2      # historique gardé


def test_import_excel(admin):
    classeur = Workbook()
    feuille = classeur.active
    feuille.append(ENTETE.split(";"))
    feuille.append([7020, 63, 1, 6, 0, 1, 1, 5.5, -24.0, 2.3, "-", "TUNIS"])
    tampon = io.BytesIO()
    classeur.save(tampon)
    r = admin.post("/api/imports", files={"fichier": ("reseau.xlsx", tampon.getvalue())})
    assert r.status_code == 200 and r.json()["acceptees"] == 1
    assert db.un("SELECT onu_power_rx FROM mesures WHERE id_ligne = 7020")["onu_power_rx"] is None


def test_colonne_manquante(admin):
    r = envoyer(admin, "ID_LIGNE;DESGOUV\n7030;SFAX")
    assert r.status_code == 422 and "Colonnes manquantes" in r.json()["detail"]


def test_mauvais_format(admin):
    r = admin.post("/api/imports", files={"fichier": ("virus.exe", b"MZ...")})
    assert r.status_code == 422


def test_faux_excel(admin):
    r = admin.post("/api/imports", files={"fichier": ("faux.xlsx", b"ceci n'est pas un classeur")})
    assert r.status_code == 422


def test_fichier_vide(admin):
    assert envoyer(admin, "").status_code == 422


def test_historique_et_journal(admin):
    envoyer(admin, f"{ENTETE}\n7040;1;1;1;0;1;1;3.5;-23;2.3;-20;SFAX", nom="mars.csv")
    assert admin.get("/api/imports").json()[0]["nom_fichier"] == "mars.csv"
    assert any("mars.csv" in x["action"] for x in admin.get("/api/journal").json()["entrees"])


def test_technicien_ne_peut_pas_importer(technicien):
    assert envoyer(technicien, f"{ENTETE}\n7050;1;1;1;0;1;1;3.5;-23;2.3;-20;SFAX").status_code == 403
