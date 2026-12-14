"""
Fichier    : app/config.py
Codeur     : Youssef Bahloul
Module     : Base de données
Rôle       : Lecture du fichier .env : DATABASE_URL, SECRET_KEY, MODELE_ML, MODE_DEV, constantes
Dépend de  : .env.example
Utilisé par: app/db.py, app/main.py, app/modele_ml.py, app/routes/simulation.py, app/securite.py
"""

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# Le fichier .env (à la racine du dossier Web) contient les secrets : il n'est jamais poussé sur GitHub.
# Voir .env.example pour la liste des variables.
RACINE = Path(__file__).resolve().parent.parent
load_dotenv(RACINE / ".env")


def _obligatoire(nom: str) -> str:
    valeur = os.getenv(nom)
    if not valeur:
        raise RuntimeError(f"La variable {nom} manque dans le fichier .env (voir .env.example).")
    return valeur


# Adresse de connexion Neon (bouton « Connect », version pooled, avec ?sslmode=require)
DATABASE_URL = _obligatoire("DATABASE_URL")

# Clé qui signe le cookie de session : une longue chaîne aléatoire, différente pour chacun
SECRET_KEY = _obligatoire("SECRET_KEY")

# Paquet des deux modèles ML. Par défaut : Web/modele/ (copie du modèle final, aussi envoyée
# sur Vercel), sinon le dossier ML du projet (Projet ML et JS/ML/)
_MODELE_LOCAL = RACINE / "modele" / "modele_fibercheck_final.joblib"
MODELE_ML = Path(os.getenv("MODELE_ML") or (_MODELE_LOCAL if _MODELE_LOCAL.exists()
                                             else RACINE.parent / "ML" / "modele_fibercheck_final.joblib"))

# Clé partagée avec le simulateur de flux lancé à la main (simulation/simulateur_flux.py)
CLE_SIMULATION = os.getenv("CLE_SIMULATION", "")

# Simulation de flux : tant qu'une page du site est ouverte, une mesure simulée est produite
# toutes les SIMULATION_INTERVALLE secondes (routes/simulation.py, /tick). Mettre 0 pour l'arrêter.
SIMULATION_AUTO = os.getenv("SIMULATION_AUTO", "1") == "1"
SIMULATION_INTERVALLE = float(os.getenv("SIMULATION_INTERVALLE", "3"))

# Mode développement : active /dev/connexion pour tester avant que la vraie connexion existe.
# À laisser à 0 pour la démo et en production.
MODE_DEV = os.getenv("MODE_DEV", "0") == "1"

# Cookie de session envoyé seulement en HTTPS (mettre 1 si le site est mis en ligne)
COOKIE_SECURISE = os.getenv("COOKIE_SECURISE", "0") == "1"

# Heure affichée et écrite par l'application (commentaires, rapports) : celle de la Tunisie,
# même quand le serveur est réglé sur UTC (cas de Vercel)
FUSEAU = ZoneInfo("Africa/Tunis")


def maintenant() -> datetime:
    return datetime.now(FUSEAU)


PAR_PAGE = 25
DUREE_SESSION = 30 * 60        # secondes d'inactivité avant déconnexion
TAILLE_MAX_IMPORT_MO = 10
