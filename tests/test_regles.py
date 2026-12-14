"""
Fichier    : tests/test_regles.py
Codeur     : Youssef Bahloul
Module     : Règles et seuils (F4, F8)
Rôle       : Tests du moteur des 5 règles et du changement de seuils
Dépend de  : tests/conftest.py, app/regles.py, app/routes/seuils.py
Utilisé par: aucun fichier du projet
"""

import pytest

from app import db, regles


@pytest.fixture
def ligne_test(admin):
    """Une ligne neuve, supprimée après le test."""
    def creer(**valeurs):
        corps = {"id_ligne": 5001, "id_carte_olt": 1, "no_port": 1, "onu_id": 1, "gouvernorat": "SFAX",
                 "olt_power_tx": 3.5, "olt_rx_ont_power": -23, "onu_power_tx": 2.3, "onu_power_rx": -20} | valeurs
        assert admin.post("/api/lignes", json=corps).status_code == 201
        return regles.controler_ligne(5001)
    yield creer
    db.executer("DELETE FROM lignes WHERE id_ligne = 5001")


def test_ligne_conforme(ligne_test):
    assert ligne_test() == {}


@pytest.mark.parametrize("colonne,valeur,attendu", [
    ("olt_power_tx", 1.5, "faible"), ("olt_power_tx", 7.5, "elevee"),
    ("olt_rx_ont_power", -33, "faible"), ("olt_rx_ont_power", -11, "elevee"),
    ("onu_power_tx", 1.9, "faible"), ("onu_power_tx", 5.1, "elevee"),
    ("onu_power_rx", -29, "faible"), ("onu_power_rx", -6, "elevee"),
])
def test_regles_1_a_4(ligne_test, colonne, valeur, attendu):
    assert ligne_test(**{colonne: valeur}) == {colonne.upper(): attendu}


def test_bornes_incluses(ligne_test):
    # Valeurs exactement sur les bornes : conformes
    assert ligne_test(olt_power_tx=2, olt_rx_ont_power=-12, onu_power_tx=5, onu_power_rx=-28) == {}


def test_mesure_absente_ignoree(ligne_test):
    assert ligne_test(onu_power_rx=None) == {}


def test_regle_5(ligne_test):
    assert ligne_test(f_susp=1, admin_status=1) == {"REGLE_5": "incoherence"}


def test_regle_5_coherente(ligne_test):
    assert ligne_test(f_susp=1, admin_status=0) == {}


def test_correction_leve_l_anomalie(admin, ligne_test):
    assert ligne_test(onu_power_rx=-30) == {"ONU_POWER_RX": "faible"}
    corps = {"id_ligne": 5001, "id_carte_olt": 1, "no_port": 1, "onu_id": 1, "gouvernorat": "SFAX",
             "olt_power_tx": 3.5, "olt_rx_ont_power": -23, "onu_power_tx": 2.3, "onu_power_rx": -20}
    admin.put("/api/lignes/5001", json=corps)
    assert regles.controler_ligne(5001) == {}


def test_changement_de_seuil_recontrole_le_reseau(admin, ligne_test):
    ligne_test(onu_power_rx=-27)                       # conforme avec la borne -28
    seuils = admin.get("/api/seuils").json()
    nouveaux = [{**s, "valeur_min": -26 if s["parametre"] == "onu_power_rx" else s["valeur_min"]} for s in seuils]
    try:
        r = admin.put("/api/seuils", json=nouveaux)
        assert r.status_code == 200 and r.json()["modifies"] == 1
        assert regles.controler_ligne(5001) == {"ONU_POWER_RX": "faible"}
    finally:
        assert admin.post("/api/seuils/defaut").json()["modifies"] == 1
    assert regles.controler_ligne(5001) == {}


def test_seuil_min_superieur_au_max_refuse(admin):
    r = admin.put("/api/seuils", json=[{"parametre": "olt_power_tx", "valeur_min": 8, "valeur_max": 2}])
    assert r.status_code == 422


def test_seuil_inconnu_refuse(admin):
    r = admin.put("/api/seuils", json=[{"parametre": "pas_une_colonne", "valeur_min": 1, "valeur_max": 2}])
    assert r.status_code == 422


def test_changement_de_seuil_journalise(admin):
    admin.put("/api/seuils", json=[{"parametre": "olt_power_tx", "valeur_min": 2.5, "valeur_max": 7}])
    admin.post("/api/seuils/defaut")
    actions = [x["action"] for x in admin.get("/api/journal", params={"recherche": "Seuil"}).json()["entrees"]]
    assert any("OLT_POWER_TX 2..7 -> 2.5..7" in a for a in actions)


def test_anomalie_suivie_jamais_effacee(admin, technicien, ligne_test):
    """Une anomalie confiée à un technicien reste, même si la mesure redevient bonne."""
    ligne_test(onu_power_rx=-30)
    d = db.un("SELECT id_diagnostic FROM diagnostics WHERE id_ligne = 5001 AND source = 'regles'")
    tech = db.un("SELECT id_utilisateur FROM utilisateurs WHERE email = 'tech@test.tn'")
    assert admin.post(f"/api/anomalies/{d['id_diagnostic']}/assigner",
                      json={"id_technicien": tech["id_utilisateur"]}).status_code == 200
    regles.controler_tout()
    assert db.un("SELECT 1 AS ok FROM diagnostics WHERE id_diagnostic = %s", (d["id_diagnostic"],))
