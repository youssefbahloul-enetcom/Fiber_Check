"""
Fichier    : app/routes/auth.py
Codeur     : Youssef Bahloul
Module     : Sécurité et connexion
Rôle       : POST /api/auth/connexion, POST /api/auth/deconnexion, GET /api/auth/moi
Dépend de  : app/securite.py, app/journal.py, app/db.py
Utilisé par: app/main.py, static/js/commun.js, static/js/login.js
"""

import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import config, db
from app.journal import journaliser
from app.securite import connecter, deconnecter, hacher, utilisateur_courant, verifier_mot_de_passe

router = APIRouter(prefix="/auth", tags=["Connexion"])

# Protection contre les essais de mots de passe en série :
# après 5 échecs pour le même email depuis la même adresse IP, la connexion est bloquée 5 minutes.
# (Gardé en mémoire : remis à zéro si le serveur redémarre, suffisant pour ce projet.)
ESSAIS_MAX = 5
BLOCAGE = 5 * 60
_echecs: dict[tuple[str, str], list[float]] = {}

# Hash calculé une fois : quand l'email n'existe pas, on vérifie quand même un mot de passe,
# pour que la réponse prenne le même temps (on ne révèle pas quels emails existent).
_HASH_FICTIF = hacher("mot-de-passe-fictif")


class Identifiants(BaseModel):
    email: str = Field(min_length=3, max_length=150)
    mot_de_passe: str = Field(min_length=1, max_length=200)


def _cle(request: Request, email: str) -> tuple[str, str]:
    return (email, request.client.host if request.client else "")


def _bloque(cle) -> int:
    """Secondes restantes de blocage (0 si la connexion est permise)."""
    maintenant = time.time()
    recents = [t for t in _echecs.get(cle, []) if maintenant - t < BLOCAGE]
    _echecs[cle] = recents
    if len(recents) >= ESSAIS_MAX:
        return int(BLOCAGE - (maintenant - recents[0])) + 1
    return 0


@router.post("/connexion")
def connexion(identifiants: Identifiants, request: Request):
    email = identifiants.email.strip().lower()
    cle = _cle(request, email)

    attente = _bloque(cle)
    if attente:
        raise HTTPException(429, f"Trop d'essais. Réessayez dans {-(-attente // 60)} minute(s).")

    compte = db.un("SELECT * FROM utilisateurs WHERE email = %s", (email,))
    correct = verifier_mot_de_passe(identifiants.mot_de_passe, compte["mot_de_passe"] if compte else _HASH_FICTIF)

    if not compte or not correct:
        _echecs.setdefault(cle, []).append(time.time())
        journaliser(request, f"Échec de connexion pour {email}"[:255], compte["id_utilisateur"] if compte else None)
        # Même message dans les deux cas : on ne dit pas si l'email existe
        raise HTTPException(401, "Email ou mot de passe incorrect.")

    if not compte["actif"]:
        raise HTTPException(403, "Ce compte est désactivé. Contactez l'administrateur.")

    _echecs.pop(cle, None)
    connecter(request, compte)
    journaliser(request, "Connexion")
    return {"role": compte["role"], "nom": compte["nom"]}


@router.post("/deconnexion")
def deconnexion(request: Request):
    if request.session.get("id"):
        journaliser(request, "Déconnexion")
    deconnecter(request)
    return {"message": "Déconnecté."}


@router.get("/moi")
def moi(request: Request, u: dict = Depends(utilisateur_courant)):
    """Utilisé par commun.js sur chaque page : qui est connecté, et le jeton CSRF pour les requêtes."""
    return {**u, "csrf": request.session["csrf"],
            "simulation": {"active": config.SIMULATION_AUTO, "intervalle": config.SIMULATION_INTERVALLE}}
