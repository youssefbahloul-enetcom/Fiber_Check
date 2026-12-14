"""
Fichier    : app/securite.py
Codeur     : Youssef Bahloul
Module     : Sécurité et connexion
Rôle       : Mots de passe bcrypt, session, utilisateur_courant, admin_seulement, CSRF, zone du technicien
Dépend de  : app/db.py, app/config.py
Utilisé par: app/routes/anomalies.py, app/routes/auth.py, app/routes/dashboard.py, app/routes/export.py, app/routes/imports.py, app/routes/lignes.py, app/routes/seuils.py, app/routes/utilisateurs.py, tests/test_securite.py
"""

import secrets
import time

import bcrypt
from fastapi import Depends, HTTPException, Request

from app import db
from app.config import DUREE_SESSION

# La session est un cookie signé (SessionMiddleware dans main.py) :
# le navigateur ne peut pas le modifier sans que la signature devienne fausse.
# On y garde l'id de l'utilisateur, son rôle, son gouvernorat et le jeton CSRF.


# ---------- Mots de passe ----------

def hacher(mot_de_passe: str) -> str:
    return bcrypt.hashpw(mot_de_passe.encode(), bcrypt.gensalt()).decode()


def verifier_mot_de_passe(mot_de_passe: str, hache: str) -> bool:
    try:
        return bcrypt.checkpw(mot_de_passe.encode(), hache.encode())
    except ValueError:      # hash mal formé en base
        return False


# ---------- Session ----------

def connecter(request: Request, compte: dict) -> None:
    """Appelé après un mot de passe correct (routes/auth.py)."""
    request.session.clear()      # on repart d'une session neuve
    request.session.update({
        "id": compte["id_utilisateur"],
        "nom": compte["nom"],
        "email": compte["email"],
        "role": compte["role"],
        "gouvernorat": compte["gouvernorat"],
        "csrf": secrets.token_hex(32),
        "activite": int(time.time()),
    })


def deconnecter(request: Request) -> None:
    request.session.clear()


def utilisateur_courant(request: Request) -> dict:
    """
    Dépendance FastAPI : à mettre sur chaque route protégée.
        @router.get("/...")
        def ma_route(u: dict = Depends(utilisateur_courant)): ...
    Vérifie aussi en base que le compte est toujours actif.
    """
    s = request.session
    if not s.get("id"):
        raise HTTPException(401, "Session expirée, reconnectez-vous.")

    if time.time() - s.get("activite", 0) > DUREE_SESSION:
        s.clear()
        raise HTTPException(401, "Session expirée après 30 minutes d'inactivité.")
    s["activite"] = int(time.time())

    compte = db.un("SELECT actif FROM utilisateurs WHERE id_utilisateur = %s", (s["id"],))
    if not compte or not compte["actif"]:
        s.clear()
        raise HTTPException(401, "Compte désactivé.")

    return {k: s[k] for k in ("id", "nom", "email", "role", "gouvernorat")}


def admin_seulement(u: dict = Depends(utilisateur_courant)) -> dict:
    if u["role"] != "admin":
        raise HTTPException(403, "Accès réservé à l'administrateur.")
    return u


# ---------- CSRF ----------

def verifier_csrf(request: Request) -> None:
    """
    Dépendance à mettre sur chaque route qui modifie des données (POST, PUT, DELETE).
    commun.js envoie le jeton dans l'en-tête X-CSRF-Token.
    """
    attendu = request.session.get("csrf", "")
    recu = request.headers.get("X-CSRF-Token", "")
    if not attendu or not secrets.compare_digest(attendu, recu):
        raise HTTPException(403, "Jeton de sécurité invalide, rechargez la page.")


# ---------- Zone du technicien ----------

def gouvernorat_autorise(u: dict) -> str | None:
    """None pour un administrateur (il voit tout), sinon le gouvernorat du technicien."""
    return None if u["role"] == "admin" else u["gouvernorat"]


def peut_voir(u: dict, gouvernorat: str) -> bool:
    zone = gouvernorat_autorise(u)
    return zone is None or zone.upper() == (gouvernorat or "").upper()
