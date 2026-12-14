"""
Fichier    : app/routes/anomalies.py
Codeur     : Youssef Bahloul
Module     : Anomalies et interventions (F7)
Rôle       : /api/anomalies : liste, assignation, statut, commentaires, signalement manuel
Dépend de  : app/securite.py, app/journal.py, app/db.py
Utilisé par: app/main.py, static/js/anomalies.js
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from app import db
from app.config import PAR_PAGE, maintenant
from app.journal import journaliser
from app.securite import admin_seulement, gouvernorat_autorise, peut_voir, utilisateur_courant, verifier_csrf

# Anomalies et interventions (F7).
#   GET  /api/anomalies                    : anomalies actuelles + leur intervention (filtres, pagination)
#   GET  /api/anomalies/techniciens        : techniciens actifs, pour l'assignation (administrateur)
#   POST /api/anomalies/{id}/assigner      : confier une anomalie à un technicien (administrateur)
#   POST /api/anomalies/{id}/suivi         : changer le statut et/ou ajouter un commentaire
#   POST /api/anomalies/signaler           : signalement manuel d'un problème constaté sur le terrain
#
# Une anomalie = une ligne de diagnostics. Elle est « actuelle » si elle porte sur la dernière mesure
# de la ligne, si c'est la règle 5 (sans mesure) ou un signalement manuel. Son suivi est la ligne
# d'interventions la plus récente qui la concerne : à traiter -> en cours -> résolue.
# Le technicien ne voit et ne traite que les anomalies de son gouvernorat.

router = APIRouter(prefix="/anomalies", tags=["Anomalies"])

STATUTS = ("a_traiter", "en_cours", "resolue")
LIBELLES = {"a_traiter": "à traiter", "en_cours": "en cours", "resolue": "résolue"}

# Anomalies actuelles, avec la ligne et la dernière intervention
REQUETE = """
    FROM diagnostics d
    JOIN lignes l ON l.id_ligne = d.id_ligne
    LEFT JOIN LATERAL (
        SELECT * FROM interventions i2 WHERE i2.id_diagnostic = d.id_diagnostic
        ORDER BY i2.id_intervention DESC LIMIT 1
    ) i ON TRUE
    LEFT JOIN utilisateurs t ON t.id_utilisateur = i.id_technicien
    WHERE (d.source = 'manuel' OR d.id_mesure IS NULL
           OR d.id_mesure = (SELECT MAX(m.id_mesure) FROM mesures m WHERE m.id_ligne = d.id_ligne))
"""


def _filtres(u: dict, statut: str, source: str, gouvernorat: str, recherche: str, miennes: bool):
    where, params = [], []
    zone = gouvernorat_autorise(u)
    if zone or gouvernorat:
        where.append("l.gouvernorat = %s")
        params.append(zone or gouvernorat)
    if statut == "ouvertes":
        where.append("(i.statut IS NULL OR i.statut <> 'resolue')")
    elif statut == "non_assignees":
        where.append("i.id_technicien IS NULL AND (i.statut IS NULL OR i.statut <> 'resolue')")
    elif statut in STATUTS:
        where.append("i.statut = %s" if statut != "a_traiter" else "(i.statut IS NULL OR i.statut = %s)")
        params.append(statut)
    if source in ("regles", "modele", "manuel"):
        where.append("d.source = %s")
        params.append(source)
    if recherche.isdigit():
        where.append("d.id_ligne::text LIKE %s")
        params.append(recherche + "%")
    if miennes:
        where.append("i.id_technicien = %s")
        params.append(u["id"])
    return "".join(f" AND {w}" for w in where), params


@router.get("")
def lister(statut: str = "ouvertes", source: str = "", gouvernorat: str = "", recherche: str = "",
           miennes: bool = False, page: int = Query(1, ge=1), u: dict = Depends(utilisateur_courant)):
    condition, params = _filtres(u, statut, source, gouvernorat, recherche.strip(), miennes)

    # Compteurs pour les onglets (sans le filtre de statut)
    cond_compteurs, params_compteurs = _filtres(u, "", source, gouvernorat, recherche.strip(), miennes)
    compteurs = db.un(f"""
        SELECT COUNT(*) FILTER (WHERE i.statut IS NULL OR i.statut <> 'resolue') AS ouvertes,
               COUNT(*) FILTER (WHERE i.id_technicien IS NULL AND (i.statut IS NULL OR i.statut <> 'resolue')) AS non_assignees,
               COUNT(*) FILTER (WHERE i.statut IS NULL OR i.statut = 'a_traiter') AS a_traiter,
               COUNT(*) FILTER (WHERE i.statut = 'en_cours') AS en_cours,
               COUNT(*) FILTER (WHERE i.statut = 'resolue') AS resolue
        {REQUETE} {cond_compteurs}""", params_compteurs)

    total = db.un(f"SELECT COUNT(*) AS n {REQUETE} {condition}", params)["n"]
    pages = max(1, -(-total // PAR_PAGE))
    page = min(page, pages)
    lignes = db.tous(f"""
        SELECT d.id_diagnostic, d.id_ligne, d.regle, d.resultat, d.source, d.score_analyse, d.date_detection,
               l.gouvernorat, l.id_carte_olt, i.id_intervention, i.statut, i.commentaire, i.id_technicien,
               t.nom AS technicien, i.date_creation AS date_intervention, i.date_cloture
        {REQUETE} {condition}
        ORDER BY COALESCE(i.statut = 'resolue', FALSE), d.date_detection DESC, d.id_diagnostic DESC
        LIMIT %s OFFSET %s""", [*params, PAR_PAGE, (page - 1) * PAR_PAGE])

    return {
        "anomalies": [{**a, "id_ligne": str(a["id_ligne"]),
                       "score_analyse": None if a["score_analyse"] is None else float(a["score_analyse"]),
                       "statut": a["statut"] or "a_traiter", "assignee": a["id_technicien"] is not None}
                      for a in lignes],
        "compteurs": compteurs,
        "pagination": {"page": page, "pages": pages, "total": total, "par_page": PAR_PAGE},
    }


@router.get("/techniciens")
def techniciens(u: dict = Depends(admin_seulement)):
    return db.tous("""SELECT id_utilisateur, nom, gouvernorat FROM utilisateurs
                      WHERE role = 'technicien' AND actif ORDER BY gouvernorat, nom""")


# ---------- Actions ----------

def _anomalie(id_diagnostic: int, u: dict) -> dict:
    a = db.un("""SELECT d.*, l.gouvernorat FROM diagnostics d JOIN lignes l ON l.id_ligne = d.id_ligne
                 WHERE d.id_diagnostic = %s""", (id_diagnostic,))
    if not a or not peut_voir(u, a["gouvernorat"]):
        raise HTTPException(404, "Anomalie introuvable.")
    a["intervention"] = db.un("""SELECT * FROM interventions WHERE id_diagnostic = %s
                                 ORDER BY id_intervention DESC LIMIT 1""", (id_diagnostic,))
    return a


def _ajouter_commentaire(ancien: str | None, u: dict, texte: str) -> str:
    """Les commentaires s'ajoutent les uns sous les autres, datés et signés."""
    ligne = f"[{maintenant().strftime('%d/%m/%Y %H:%M')} · {u['nom']}] {texte.strip()}"
    return f"{ancien}\n{ligne}" if ancien else ligne


class Assignation(BaseModel):
    id_technicien: int
    commentaire: str = Field("", max_length=1000)


@router.post("/{id_diagnostic}/assigner", dependencies=[Depends(verifier_csrf)])
def assigner(id_diagnostic: int, e: Assignation, request: Request, u: dict = Depends(admin_seulement)):
    a = _anomalie(id_diagnostic, u)
    tech = db.un("""SELECT * FROM utilisateurs WHERE id_utilisateur = %s AND role = 'technicien' AND actif""",
                 (e.id_technicien,))
    if not tech:
        raise HTTPException(422, "Technicien introuvable ou désactivé.")
    if (tech["gouvernorat"] or "").upper() != a["gouvernorat"].upper():
        raise HTTPException(422, f"{tech['nom']} travaille à {tech['gouvernorat']} : il ne voit pas les lignes de {a['gouvernorat']}.")

    i = a["intervention"]
    if i and i["statut"] != "resolue":
        commentaire = _ajouter_commentaire(i["commentaire"], u, e.commentaire) if e.commentaire.strip() else i["commentaire"]
        db.executer("""UPDATE interventions SET id_technicien = %s, id_admin = %s, commentaire = %s
                       WHERE id_intervention = %s""", (tech["id_utilisateur"], u["id"], commentaire, i["id_intervention"]))
    else:   # première assignation, ou anomalie résolue qui revient : nouvelle intervention
        commentaire = _ajouter_commentaire(None, u, e.commentaire) if e.commentaire.strip() else None
        db.executer("""INSERT INTO interventions (id_diagnostic, id_technicien, id_admin, commentaire)
                       VALUES (%s, %s, %s, %s)""", (id_diagnostic, tech["id_utilisateur"], u["id"], commentaire))

    journaliser(request, f"Anomalie {id_diagnostic} (ligne {a['id_ligne']}) assignée à {tech['nom']}")
    return {"message": f"Anomalie assignée à {tech['nom']}."}


class Suivi(BaseModel):
    statut: Literal["a_traiter", "en_cours", "resolue"] | None = None
    commentaire: str = Field("", max_length=1000)


@router.post("/{id_diagnostic}/suivi", dependencies=[Depends(verifier_csrf)])
def suivre(id_diagnostic: int, e: Suivi, request: Request, u: dict = Depends(utilisateur_courant)):
    if e.statut is None and not e.commentaire.strip():
        raise HTTPException(422, "Rien à enregistrer : choisissez un statut ou écrivez un commentaire.")
    a = _anomalie(id_diagnostic, u)
    i = a["intervention"]

    # Un technicien ne modifie pas une intervention confiée à un collègue
    if u["role"] == "technicien" and i and i["id_technicien"] not in (None, u["id"]):
        raise HTTPException(403, "Cette anomalie est confiée à un autre technicien.")

    statut = e.statut or (i["statut"] if i else "a_traiter")
    commentaire = _ajouter_commentaire(i["commentaire"] if i else None, u, e.commentaire) \
        if e.commentaire.strip() else (i["commentaire"] if i else None)
    cloture = "NOW()" if statut == "resolue" else "NULL"

    if i:
        db.executer(f"""UPDATE interventions SET statut = %s, commentaire = %s, date_cloture = {cloture},
                               id_technicien = COALESCE(id_technicien, %s)
                        WHERE id_intervention = %s""",
                    (statut, commentaire, u["id"] if u["role"] == "technicien" else None, i["id_intervention"]))
    else:   # le technicien prend en charge une anomalie que personne ne lui a confiée
        db.executer(f"""INSERT INTO interventions (id_diagnostic, id_technicien, statut, commentaire, date_cloture)
                        VALUES (%s, %s, %s, %s, {cloture})""",
                    (id_diagnostic, u["id"] if u["role"] == "technicien" else None, statut, commentaire))

    if e.statut:
        journaliser(request, f"Anomalie {id_diagnostic} (ligne {a['id_ligne']}) : {LIBELLES[statut]}")
    return {"message": f"Suivi enregistré : {LIBELLES[statut]}."}


class Signalement(BaseModel):
    id_ligne: int = Field(ge=1)
    probleme: str = Field(min_length=5, max_length=1000)

    @field_validator("probleme")
    @classmethod
    def nettoyer(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 5:
            raise ValueError("Décrivez le problème en quelques mots (5 caractères au minimum).")
        return v


@router.post("/signaler", status_code=201, dependencies=[Depends(verifier_csrf)])
def signaler(e: Signalement, request: Request, u: dict = Depends(utilisateur_courant)):
    ligne = db.un("SELECT gouvernorat FROM lignes WHERE id_ligne = %s", (e.id_ligne,))
    if not ligne or not peut_voir(u, ligne["gouvernorat"]):
        raise HTTPException(404, "Ligne introuvable.")

    with db.connexion() as conn:
        id_diagnostic = conn.execute(
            """INSERT INTO diagnostics (id_ligne, regle, resultat, source)
               VALUES (%s, 'SIGNALEMENT', 'terrain', 'manuel') RETURNING id_diagnostic""",
            (e.id_ligne,)).fetchone()["id_diagnostic"]
        # Le technicien qui signale garde la main ; un signalement de l'administrateur reste à assigner
        conn.execute("""INSERT INTO interventions (id_diagnostic, id_technicien, id_admin, commentaire)
                        VALUES (%s, %s, %s, %s)""",
                     (id_diagnostic, u["id"] if u["role"] == "technicien" else None,
                      u["id"] if u["role"] == "admin" else None, _ajouter_commentaire(None, u, e.probleme)))

    journaliser(request, f"Signalement manuel sur la ligne {e.id_ligne}")
    return {"message": "Problème signalé.", "id_diagnostic": id_diagnostic}
