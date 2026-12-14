"""
Fichier    : tests/test_securite.py
Codeur     : Youssef Bahloul
Module     : Sécurité et connexion
Rôle       : Tests de sécurité : accès par rôle, CSRF, injection SQL, XSS, session
Dépend de  : tests/conftest.py, app/securite.py
Utilisé par: aucun fichier du projet
"""


import os
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes import auth

ADMIN = {"email": "admin@fibercheck.tn", "mot_de_passe": os.environ["FIBERCHECK_TEST_ADMIN_PASSWORD"]}


@pytest.fixture(autouse=True)
def oublier_les_echecs():
    """Chaque test repart sans essais ratés en mémoire."""
    auth._echecs.clear()
    yield
    auth._echecs.clear()


# ---------- Connexion ----------

def test_connexion_correcte(anonyme):
    r = anonyme.post("/api/auth/connexion", json=ADMIN)
    assert r.status_code == 200 and r.json()["role"] == "admin"
    assert anonyme.get("/api/auth/moi").json()["email"] == "admin@fibercheck.tn"


def test_email_insensible_a_la_casse(anonyme):
    r = anonyme.post("/api/auth/connexion", json={**ADMIN, "email": "  Admin@FiberCheck.tn "})
    assert r.status_code == 200


def test_meme_message_email_ou_mot_de_passe_faux(base):
    a, b = TestClient(app), TestClient(app)
    r1 = a.post("/api/auth/connexion", json={**ADMIN, "mot_de_passe": "mauvais"})
    r2 = b.post("/api/auth/connexion", json={"email": "inconnu@x.tn", "mot_de_passe": "mauvais"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"]      # on ne révèle pas quels emails existent


def test_blocage_apres_5_essais(anonyme):
    for _ in range(5):
        assert anonyme.post("/api/auth/connexion", json={**ADMIN, "mot_de_passe": "x"}).status_code == 401
    r = anonyme.post("/api/auth/connexion", json=ADMIN)      # même le bon mot de passe est refusé
    assert r.status_code == 429


def test_compte_desactive_refuse(admin, anonyme):
    from app.securite import hacher
    from app import db
    db.executer("""INSERT INTO utilisateurs (nom, email, mot_de_passe, role, gouvernorat, actif)
                   VALUES ('Ancien', 'ancien@test.tn', %s, 'technicien', 'SFAX', FALSE)
                   ON CONFLICT (email) DO NOTHING""", (hacher("Ancien2026"),))
    r = anonyme.post("/api/auth/connexion", json={"email": "ancien@test.tn", "mot_de_passe": "Ancien2026"})
    assert r.status_code == 403


def test_deconnexion(admin):
    admin.post("/api/auth/deconnexion")
    assert admin.get("/api/auth/moi").status_code == 401


def test_mot_de_passe_hache_en_base(base):
    from app import db
    mdp = db.un("SELECT mot_de_passe FROM utilisateurs WHERE email = 'admin@fibercheck.tn'")["mot_de_passe"]
    assert mdp.startswith("$2b$") and os.environ["FIBERCHECK_TEST_ADMIN_PASSWORD"] not in mdp


# ---------- Accès par rôle ----------

@pytest.mark.parametrize("url", ["/api/lignes", "/api/dashboard", "/api/anomalies", "/api/seuils", "/api/auth/moi"])
def test_visiteur_refuse(anonyme, url):
    assert anonyme.get(url).status_code == 401


@pytest.mark.parametrize("methode,url", [
    ("get", "/api/utilisateurs"), ("get", "/api/imports"), ("get", "/api/journal"),
    ("put", "/api/seuils"), ("post", "/api/seuils/defaut"), ("delete", "/api/lignes/1001"),
    ("get", "/api/anomalies/techniciens"),
])
def test_technicien_refuse_sur_les_routes_admin(technicien, methode, url):
    r = getattr(technicien, methode)(url, **({"json": []} if methode == "put" else {}))
    assert r.status_code == 403


def test_page_html_publique_mais_donnees_protegees(anonyme):
    # Les fichiers HTML sont publics ; ce sont les appels /api qui sont protégés
    assert anonyme.get("/login.html").status_code == 200
    assert anonyme.get("/api/lignes").status_code == 401


# ---------- CSRF ----------

def test_sans_jeton_csrf_refuse(admin):
    del admin.headers["X-CSRF-Token"]
    r = admin.post("/api/anomalies/signaler", json={"id_ligne": 1001, "probleme": "test sans jeton"})
    assert r.status_code == 403


def test_jeton_csrf_faux_refuse(admin):
    admin.headers["X-CSRF-Token"] = "faux"
    assert admin.delete("/api/lignes/1001").status_code == 403


# ---------- Injection SQL et XSS ----------

@pytest.mark.parametrize("valeur", ["1' OR '1'='1", "1; DROP TABLE lignes; --", "' UNION SELECT * FROM utilisateurs --"])
def test_injection_sql_sans_effet(admin, valeur):
    r = admin.get("/api/lignes", params={"recherche": valeur, "gouvernorat": valeur})
    assert r.status_code == 200 and r.json()["pagination"]["total"] == 0
    assert admin.get("/api/lignes").json()["pagination"]["total"] >= 4      # la table existe toujours
    r = admin.get("/api/journal", params={"recherche": valeur})
    assert r.status_code == 200


def test_connexion_injection_sql(anonyme):
    r = anonyme.post("/api/auth/connexion", json={"email": "' OR 1=1 --", "mot_de_passe": "' OR '1'='1"})
    assert r.status_code == 401


def test_xss_enregistre_tel_quel_et_jamais_interprete(technicien):
    # L'API renvoie du JSON (le texte n'est jamais du HTML) ; les pages l'affichent avec FC.echapper()
    script = "<script>alert('xss')</script>"
    r = technicien.post("/api/anomalies/signaler", json={"id_ligne": 1001, "probleme": script})
    assert r.status_code == 201
    r = technicien.get("/api/anomalies", params={"source": "manuel"})
    assert r.headers["content-type"].startswith("application/json")
    assert script in r.json()["anomalies"][0]["commentaire"]


def test_entetes_de_securite(anonyme):
    r = anonyme.get("/login.html")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"


# ---------- Session ----------

def test_cookie_de_session_httponly(anonyme):
    r = anonyme.post("/api/auth/connexion", json=ADMIN)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_session_expiree(admin):
    import time
    from app import securite
    # On recule l'horloge : 31 minutes sans activité
    vrai = time.time
    try:
        securite.time.time = lambda: vrai() + 31 * 60
        assert admin.get("/api/auth/moi").status_code == 401
    finally:
        securite.time.time = vrai


def test_cookie_falsifie_refuse(anonyme):
    anonyme.cookies.set("fibercheck", "eyJpZCI6IDF9.faux.signature")
    assert anonyme.get("/api/auth/moi").status_code == 401
