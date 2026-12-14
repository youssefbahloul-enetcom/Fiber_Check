"""
Fichier    : app/journal.py
Codeur     : Youssef Bahloul
Module     : Sécurité et connexion
Rôle       : journaliser(request, action) : enregistre les actions sensibles dans la table journal
Dépend de  : app/db.py
Utilisé par: app/routes/anomalies.py, app/routes/auth.py, app/routes/imports.py, app/routes/lignes.py, app/routes/seuils.py, app/routes/utilisateurs.py
"""

import logging

from fastapi import Request

from app import db

log = logging.getLogger("fibercheck")


def journaliser(request: Request, action: str, id_utilisateur: int | None = None) -> None:
    """
    Enregistre une action sensible : connexion, import, suppression, changement de seuil...
        journaliser(request, f"Suppression de la ligne {id_ligne}")

    Une erreur d'écriture dans le journal ne doit jamais bloquer l'action elle-même.
    """
    if id_utilisateur is None:
        id_utilisateur = request.session.get("id")
    ip = request.client.host if request.client else None

    try:
        db.executer(
            "INSERT INTO journal (id_utilisateur, action, adresse_ip) VALUES (%s, %s, %s)",
            (id_utilisateur, action[:255], ip),
        )
    except Exception as e:      # noqa: BLE001 - on ne veut jamais casser l'action
        log.error("Journal : %s", e)
