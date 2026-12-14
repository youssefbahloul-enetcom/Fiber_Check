"""
Fichier    : tests/test_anomalies.py
Codeur     : Youssef Bahloul
Module     : Anomalies et interventions (F7)
Rôle       : Tests : liste par zone, assignation, statut, commentaires, signalement manuel
Dépend de  : tests/conftest.py, app/routes/anomalies.py
Utilisé par: aucun fichier du projet
"""

import pytest

from app import db


@pytest.fixture
def id_tech(base):
    return db.un("SELECT id_utilisateur FROM utilisateurs WHERE email = 'tech@test.tn'")["id_utilisateur"]


@pytest.fixture
def tunisien(base):
    """Un technicien de Tunis, pour vérifier les zones."""
    db.executer("""INSERT INTO utilisateurs (nom, email, mot_de_passe, role, gouvernorat)
                   VALUES ('Tech Tunis', 'tech.tunis@test.tn', 'x', 'technicien', 'TUNIS') ON CONFLICT DO NOTHING""")
    return db.un("SELECT id_utilisateur FROM utilisateurs WHERE email = 'tech.tunis@test.tn'")["id_utilisateur"]


def _diag(id_ligne, regle):
    return db.un("SELECT id_diagnostic FROM diagnostics WHERE id_ligne = %s AND regle = %s", (id_ligne, regle))["id_diagnostic"]


def test_liste_admin(admin):
    r = admin.get("/api/anomalies").json()
    regles = {(a["id_ligne"], a["regle"]) for a in r["anomalies"]}
    assert {("1002", "OLT_RX_ONT_POWER"), ("1002", "ML_LOF"), ("1003", "REGLE_5")} <= regles
    assert r["compteurs"]["ouvertes"] >= 4


def test_technicien_limite_a_sa_zone(technicien):
    anomalies = technicien.get("/api/anomalies", params={"gouvernorat": "TUNIS"}).json()["anomalies"]
    assert anomalies and all(a["gouvernorat"] == "SFAX" for a in anomalies)


def test_assigner_puis_traiter(admin, technicien, id_tech):
    d = _diag(1002, "OLT_RX_ONT_POWER")
    r = admin.post(f"/api/anomalies/{d}/assigner", json={"id_technicien": id_tech, "commentaire": "Urgent"})
    assert r.status_code == 200

    miennes = technicien.get("/api/anomalies", params={"miennes": "true"}).json()["anomalies"]
    assert [a["id_diagnostic"] for a in miennes] == [d]

    assert technicien.post(f"/api/anomalies/{d}/suivi", json={"statut": "en_cours"}).status_code == 200
    r = technicien.post(f"/api/anomalies/{d}/suivi", json={"statut": "resolue", "commentaire": "Connecteur nettoyé"})
    assert r.status_code == 200

    i = db.un("SELECT * FROM interventions WHERE id_diagnostic = %s", (d,))
    assert i["statut"] == "resolue" and i["date_cloture"] is not None and i["id_admin"] is not None
    assert "Urgent" in i["commentaire"] and "Connecteur nettoyé" in i["commentaire"]
    resolues = admin.get("/api/anomalies", params={"statut": "resolue"}).json()["anomalies"]
    assert d in [a["id_diagnostic"] for a in resolues]


def test_assigner_hors_zone_refuse(admin, tunisien):
    r = admin.post(f"/api/anomalies/{_diag(1003, 'REGLE_5')}/assigner", json={"id_technicien": tunisien})
    assert r.status_code == 422 and "TUNIS" in r.json()["detail"]


def test_technicien_ne_peut_pas_assigner(technicien, id_tech):
    r = technicien.post(f"/api/anomalies/{_diag(1003, 'REGLE_5')}/assigner", json={"id_technicien": id_tech})
    assert r.status_code == 403


def test_technicien_hors_zone_ne_voit_pas_l_anomalie(technicien):
    db.executer("""INSERT INTO diagnostics (id_ligne, regle, resultat, source)
                   VALUES (2001, 'SIGNALEMENT', 'terrain', 'manuel')""")
    d = db.un("SELECT MAX(id_diagnostic) AS d FROM diagnostics WHERE id_ligne = 2001")["d"]
    assert technicien.post(f"/api/anomalies/{d}/suivi", json={"statut": "en_cours"}).status_code == 404


def test_suivi_vide_refuse(technicien):
    assert technicien.post(f"/api/anomalies/{_diag(1003, 'REGLE_5')}/suivi", json={}).status_code == 422


def test_statut_inconnu_refuse(technicien):
    r = technicien.post(f"/api/anomalies/{_diag(1003, 'REGLE_5')}/suivi", json={"statut": "termine"})
    assert r.status_code == 422


def test_signalement_manuel(technicien, id_tech):
    r = technicien.post("/api/anomalies/signaler", json={"id_ligne": 1001, "probleme": "Boîtier ouvert au 2e étage"})
    assert r.status_code == 201
    d = r.json()["id_diagnostic"]
    i = db.un("SELECT * FROM interventions WHERE id_diagnostic = %s", (d,))
    assert i["id_technicien"] == id_tech and "Boîtier ouvert" in i["commentaire"]
    # Un signalement n'est pas une anomalie de mesure : la ligne reste conforme
    en_anomalie = technicien.get("/api/lignes", params={"etat": "anomalie"}).json()["lignes"]
    assert "1001" not in [l["id_ligne"] for l in en_anomalie]


def test_signalement_hors_zone_refuse(technicien):
    r = technicien.post("/api/anomalies/signaler", json={"id_ligne": 2001, "probleme": "Pas ma zone du tout"})
    assert r.status_code == 404


def test_signalement_trop_court(technicien):
    r = technicien.post("/api/anomalies/signaler", json={"id_ligne": 1001, "probleme": "  ok "})
    assert r.status_code == 422
