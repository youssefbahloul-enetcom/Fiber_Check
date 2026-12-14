"""
Fichier    : app/routes/seuils.py
Codeur     : Youssef Bahloul
Module     : Règles et seuils (F4, F8)
Rôle       : /api/seuils : lire et modifier les bornes ; /api/journal : consultation du journal (administrateur)
Dépend de  : app/securite.py, app/journal.py, app/db.py, app/regles.py
Utilisé par: app/main.py, static/js/parametres.js
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

from app import db, regles
from app.journal import journaliser
from app.securite import admin_seulement, utilisateur_courant, verifier_csrf

# Paramétrage des seuils (F8) et journal d'activité.
#   GET  /api/seuils           : les bornes des règles 1 à 4 (tout utilisateur connecté, pour l'affichage)
#   PUT  /api/seuils           : modifier des bornes (administrateur), puis tout le réseau est recontrôlé
#   POST /api/seuils/defaut    : revenir aux valeurs de référence (Infos.docx)
#   GET  /api/journal          : journal d'activité, paginé, avec recherche (administrateur)

router = APIRouter(prefix="", tags=["Seuils et journal"])

# Valeurs de référence d'Infos.docx (les mêmes que database/donnees_initiales.sql)
VALEURS_DEFAUT = {
    "olt_power_tx": (2, 7),
    "olt_rx_ont_power": (-32, -12),
    "onu_power_tx": (2, 5),
    "onu_power_rx": (-28, -7),
}
JOURNAL_PAR_PAGE = 50


def _nombre(v) -> str:
    return f"{float(v):g}"


@router.get("/seuils")
def lister_seuils(u: dict = Depends(utilisateur_courant)):
    seuils = db.tous("SELECT parametre, libelle, valeur_min, valeur_max, date_modif FROM seuils ORDER BY id_seuil")
    return [{**s, "valeur_min": float(s["valeur_min"]), "valeur_max": float(s["valeur_max"]),
             "defaut_min": VALEURS_DEFAUT[s["parametre"]][0], "defaut_max": VALEURS_DEFAUT[s["parametre"]][1]}
            for s in seuils]


class SeuilEntree(BaseModel):
    parametre: str
    valeur_min: float = Field(ge=-60, le=20)
    valeur_max: float = Field(ge=-60, le=20)

    @model_validator(mode="after")
    def bornes_dans_l_ordre(self):
        if self.parametre not in VALEURS_DEFAUT:
            raise ValueError(f"Paramètre inconnu : {self.parametre}.")
        if self.valeur_min >= self.valeur_max:
            raise ValueError("La borne minimale doit être inférieure à la borne maximale.")
        return self


@router.put("/seuils", dependencies=[Depends(verifier_csrf)])
def modifier_seuils(seuils: list[SeuilEntree], request: Request, u: dict = Depends(admin_seulement)):
    if not seuils:
        raise HTTPException(422, "Aucun seuil envoyé.")
    return _appliquer({s.parametre: (s.valeur_min, s.valeur_max) for s in seuils}, request)


@router.post("/seuils/defaut", dependencies=[Depends(verifier_csrf)])
def seuils_par_defaut(request: Request, u: dict = Depends(admin_seulement)):
    return _appliquer(VALEURS_DEFAUT, request)


def _appliquer(nouveaux: dict, request: Request) -> dict:
    actuels = {s["parametre"]: s for s in db.tous("SELECT * FROM seuils")}
    changements = []
    with db.connexion() as conn:
        for parametre, (bas, haut) in nouveaux.items():
            ancien = actuels.get(parametre)
            if ancien is None or (float(ancien["valeur_min"]), float(ancien["valeur_max"])) == (bas, haut):
                continue
            conn.execute("UPDATE seuils SET valeur_min = %s, valeur_max = %s WHERE parametre = %s",
                         (bas, haut, parametre))
            changements.append(f"{parametre.upper()} {_nombre(ancien['valeur_min'])}..{_nombre(ancien['valeur_max'])}"
                               f" -> {_nombre(bas)}..{_nombre(haut)}")

    if not changements:
        return {"message": "Aucun changement.", "modifies": 0}

    # Les nouvelles bornes s'appliquent tout de suite à tout le réseau
    bilan = regles.controler_tout()
    for c in changements:
        journaliser(request, f"Seuil modifié : {c}")
    return {
        "message": f"{len(changements)} seuil(s) modifié(s). Réseau recontrôlé : "
                   f"{bilan['creees']} nouvelle(s) anomalie(s), {bilan['supprimees']} anomalie(s) levée(s).",
        "modifies": len(changements),
        **bilan,
    }


@router.get("/journal")
def journal(page: int = Query(1, ge=1), recherche: str = "", u: dict = Depends(admin_seulement)):
    condition, params = "TRUE", []
    if recherche.strip():
        condition = "(j.action ILIKE %s OR u.nom ILIKE %s OR u.email ILIKE %s OR j.adresse_ip ILIKE %s)"
        motif = f"%{recherche.strip()}%"
        params = [motif] * 4

    total = db.un(f"""SELECT COUNT(*) AS n FROM journal j
                      LEFT JOIN utilisateurs u ON u.id_utilisateur = j.id_utilisateur WHERE {condition}""", params)["n"]
    pages = max(1, -(-total // JOURNAL_PAR_PAGE))
    page = min(page, pages)
    entrees = db.tous(
        f"""SELECT j.date_action, j.action, j.adresse_ip, u.nom, u.email
            FROM journal j LEFT JOIN utilisateurs u ON u.id_utilisateur = j.id_utilisateur
            WHERE {condition}
            ORDER BY j.id_log DESC LIMIT %s OFFSET %s""",
        [*params, JOURNAL_PAR_PAGE, (page - 1) * JOURNAL_PAR_PAGE])
    return {"entrees": entrees, "pagination": {"page": page, "pages": pages, "total": total}}
