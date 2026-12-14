"""
Fichier    : app/routes/imports.py
Codeur     : Youssef Bahloul
Module     : Import (F3)
Rôle       : /api/imports : lecture Excel/CSV, NULL, doublons, rapport des rejets, historique ; lance règles et modèle ML
Dépend de  : app/securite.py, app/journal.py, app/db.py, app/regles.py, app/modele_ml.py
Utilisé par: app/main.py, static/js/import.js
"""

import io
import math
import re
import time

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from app import db, modele_ml, regles
from app.config import TAILLE_MAX_IMPORT_MO
from app.journal import journaliser
from app.securite import admin_seulement, verifier_csrf

# Import d'un fichier du réseau (F3), réservé à l'administrateur.
#   POST /api/imports   : envoie un fichier .xlsx ou .csv (même format que XPON_QUALIF.xlsx)
#   GET  /api/imports   : historique des imports
#
# Ce que fait l'import, ligne par ligne du fichier :
#   - ligne correcte et nouvelle      -> la ligne est créée, avec sa mesure ;
#   - ligne correcte et déjà connue   -> ses statuts sont mis à jour et sa nouvelle mesure est ajoutée
#                                        (l'ancienne reste dans l'historique) ;
#   - valeur absente (vide, « - »)    -> enregistrée comme NULL, la ligne n'est pas rejetée ;
#   - ligne en double à l'identique   -> gardée une seule fois ;
#   - même ID_LIGNE avec des valeurs différentes -> toutes ces lignes sont rejetées (on ne sait pas laquelle croire) ;
#   - valeur impossible (statut 3, texte à la place d'un nombre, puissance hors -60..20 dBm) -> ligne rejetée.
# Une ligne rejetée n'arrête jamais l'import : elle apparaît dans le rapport avec son motif.
# Ensuite : les 5 règles et les 2 modèles ML contrôlent les lignes importées.

router = APIRouter(prefix="/imports", tags=["Import"])

ENTIERS = ["ID_LIGNE", "ID_CARTE_OLT", "NO_PORT", "ONU_ID"]
STATUTS = ["F_SUSP", "ADMIN_STATUS", "OPER_STATUS"]
MESURES = ["OLT_POWER_TX", "OLT_RX_ONT_POWER", "ONU_POWER_TX", "ONU_POWER_RX"]
COLONNES = ENTIERS + STATUTS + MESURES + ["DESGOUV"]
# Autres noms acceptés pour une colonne
SYNONYMES = {"GOUVERNORAT": "DESGOUV", "GOUV": "DESGOUV"}
VALEURS_ABSENTES = {"", "-", "--", "NA", "N/A", "NAN", "NULL", "NONE"}
REJETS_MAX_AFFICHES = 500


# ---------- Lecture du fichier ----------

def _lire(nom: str, contenu: bytes) -> pd.DataFrame:
    """Lit le fichier en texte (on contrôle nous-mêmes chaque valeur). Lève 422 si le fichier est illisible."""
    extension = nom.rsplit(".", 1)[-1].lower() if "." in nom else ""
    try:
        if extension == "xlsx":
            if not contenu.startswith(b"PK"):           # un vrai .xlsx est une archive zip
                raise ValueError("ce n'est pas un vrai fichier Excel")
            df = pd.read_excel(io.BytesIO(contenu), dtype=str, engine="openpyxl")
        elif extension == "csv":
            try:
                texte = contenu.decode("utf-8-sig")
            except UnicodeDecodeError:
                texte = contenu.decode("latin-1")
            separateur = ";" if texte.split("\n", 1)[0].count(";") > texte.split("\n", 1)[0].count(",") else ","
            df = pd.read_csv(io.StringIO(texte), sep=separateur, dtype=str, keep_default_na=False)
        else:
            raise HTTPException(422, "Format non accepté : envoyez un fichier .xlsx ou .csv.")
    except HTTPException:
        raise
    except Exception as e:      # noqa: BLE001
        raise HTTPException(422, f"Fichier illisible ({e}).") from None

    # Noms de colonnes : majuscules, sans espaces, synonymes
    df.columns = [SYNONYMES.get(c, c) for c in (re.sub(r"\s+", "_", str(c).strip()).upper() for c in df.columns)]
    manquantes = [c for c in COLONNES if c not in df.columns]
    if manquantes:
        raise HTTPException(422, f"Colonnes manquantes : {', '.join(manquantes)}. "
                                 f"Colonnes attendues : {', '.join(COLONNES)}.")
    if df.empty:
        raise HTTPException(422, "Le fichier ne contient aucune ligne.")
    return df[COLONNES]


def _texte(v) -> str:
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v).strip()


def _entier(v):
    t = _texte(v).replace(" ", "")
    if re.fullmatch(r"-?\d+(\.0+)?", t):        # Excel écrit parfois 63.0
        return int(float(t))
    raise ValueError


def _controler_ligne(brute: dict) -> tuple[tuple | None, str | None]:
    """Renvoie (valeurs propres, None) ou (None, motif du rejet)."""
    valeurs = {}
    for c in ENTIERS + STATUTS:
        try:
            valeurs[c] = _entier(brute[c])
        except ValueError:
            return None, f"{c} absent ou non entier ({_texte(brute[c]) or 'vide'})"
    if valeurs["ID_LIGNE"] <= 0:
        return None, "ID_LIGNE doit être positif"
    for c in STATUTS:
        if valeurs[c] not in (0, 1):
            return None, f"{c} doit valoir 0 ou 1 (lu : {valeurs[c]})"
    if not (0 <= valeurs["NO_PORT"] <= 255 and 0 <= valeurs["ONU_ID"] <= 255 and valeurs["ID_CARTE_OLT"] >= 0):
        return None, "NO_PORT, ONU_ID ou ID_CARTE_OLT hors limites"

    for c in MESURES:
        t = _texte(brute[c]).replace(",", ".")
        if t.upper() in VALEURS_ABSENTES:
            valeurs[c] = None                          # mesure absente : NULL
            continue
        try:
            valeurs[c] = float(t)
        except ValueError:
            return None, f"{c} n'est pas un nombre ({t})"
        if not -60 <= valeurs[c] <= 20:
            return None, f"{c} = {t} dBm, impossible (attendu entre -60 et 20)"

    gouvernorat = re.sub(r"\s+", " ", _texte(brute["DESGOUV"])).upper()
    if not gouvernorat or len(gouvernorat) > 50:
        return None, "gouvernorat absent"
    valeurs["DESGOUV"] = gouvernorat
    return tuple(valeurs[c] for c in COLONNES), None


# ---------- Routes ----------

@router.post("", dependencies=[Depends(verifier_csrf)])
async def importer(request: Request, fichier: UploadFile = File(...), u: dict = Depends(admin_seulement)):
    debut = time.time()
    nom = (fichier.filename or "fichier").replace("\\", "/").rsplit("/", 1)[-1][:255]
    contenu = await fichier.read(TAILLE_MAX_IMPORT_MO * 1024 * 1024 + 1)
    if len(contenu) > TAILLE_MAX_IMPORT_MO * 1024 * 1024:
        raise HTTPException(413, f"Fichier trop gros (maximum {TAILLE_MAX_IMPORT_MO} Mo).")
    if not contenu:
        raise HTTPException(422, "Le fichier est vide.")

    df = _lire(nom, contenu)

    # 1. Contrôle de chaque ligne (numéro = ligne dans le tableur, l'en-tête est la ligne 1)
    bonnes, rejets = {}, []
    occurrences: dict[int, list[int]] = {}
    doublons_identiques = 0
    for numero, brute in enumerate(df.to_dict("records"), start=2):
        valeurs, motif = _controler_ligne(brute)
        if motif:
            rejets.append({"ligne": numero, "id_ligne": _texte(brute["ID_LIGNE"]), "motif": motif})
            continue
        id_ligne = valeurs[0]
        deja = bonnes.get(id_ligne, "absent")
        if deja != "absent" and deja is not None and deja[1] == valeurs:
            doublons_identiques += 1                   # copie exacte : on la garde une fois
            continue
        occurrences.setdefault(id_ligne, []).append(numero)
        # Même identifiant avec des valeurs différentes : None marque la ligne à rejeter
        bonnes[id_ligne] = (numero, valeurs) if deja == "absent" else None

    for id_ligne, valeur in list(bonnes.items()):
        if valeur is None:
            del bonnes[id_ligne]
            for numero in occurrences[id_ligne]:
                rejets.append({"ligne": numero, "id_ligne": str(id_ligne),
                               "motif": "ID_LIGNE présent plusieurs fois avec des valeurs différentes"})
    rejets.sort(key=lambda r: r["ligne"])
    lignes = [v for _, v in bonnes.values()]

    # 2. Enregistrement, en une seule transaction
    nouvelles = mises_a_jour = nb_mesures = 0
    niveaux_ml = {}
    with db.connexion() as conn:
        conn.execute("""CREATE TEMP TABLE import_lignes (
                            id_ligne BIGINT, id_carte_olt INTEGER, no_port SMALLINT, onu_id SMALLINT,
                            f_susp SMALLINT, admin_status SMALLINT, oper_status SMALLINT,
                            olt_power_tx NUMERIC(7,3), olt_rx_ont_power NUMERIC(7,3),
                            onu_power_tx NUMERIC(7,3), onu_power_rx NUMERIC(7,3), gouvernorat VARCHAR(50)
                        ) ON COMMIT DROP""")
        with conn.cursor() as cur, cur.copy("COPY import_lignes FROM STDIN") as copie:
            for l in lignes:
                copie.write_row(l)

        nouvelles = conn.execute(
            """SELECT COUNT(*) AS n FROM import_lignes i
               WHERE NOT EXISTS (SELECT 1 FROM lignes l WHERE l.id_ligne = i.id_ligne)""").fetchone()["n"]
        mises_a_jour = len(lignes) - nouvelles
        conn.execute(
            """INSERT INTO lignes (id_ligne, id_carte_olt, no_port, onu_id, f_susp, admin_status, oper_status, gouvernorat)
               SELECT id_ligne, id_carte_olt, no_port, onu_id, f_susp, admin_status, oper_status, gouvernorat
               FROM import_lignes
               ON CONFLICT (id_ligne) DO UPDATE SET
                   id_carte_olt = EXCLUDED.id_carte_olt, no_port = EXCLUDED.no_port, onu_id = EXCLUDED.onu_id,
                   f_susp = EXCLUDED.f_susp, admin_status = EXCLUDED.admin_status,
                   oper_status = EXCLUDED.oper_status, gouvernorat = EXCLUDED.gouvernorat""")
        # Une mesure par ligne qui a au moins une puissance
        nouvelles_mesures = conn.execute(
            """INSERT INTO mesures (id_ligne, olt_power_tx, olt_rx_ont_power, onu_power_tx, onu_power_rx)
               SELECT id_ligne, olt_power_tx, olt_rx_ont_power, onu_power_tx, onu_power_rx FROM import_lignes
               WHERE COALESCE(olt_power_tx, olt_rx_ont_power, onu_power_tx, onu_power_rx) IS NOT NULL
               RETURNING id_mesure, id_ligne, olt_power_tx, olt_rx_ont_power, onu_power_tx, onu_power_rx""").fetchall()
        nb_mesures = len(nouvelles_mesures)

        # 3. Les 2 modèles ML (sans effet si le modèle est indisponible)
        statut = {l[0]: l[6] for l in lignes}
        niveaux_ml = modele_ml.enregistrer_lot(conn, [
            (m["id_ligne"], m["id_mesure"],
             {c: m[c] for c in ("olt_power_tx", "olt_rx_ont_power", "onu_power_tx", "onu_power_rx")}
             | {"oper_status": statut[m["id_ligne"]]})
            for m in nouvelles_mesures])

        conn.execute("INSERT INTO imports (id_utilisateur, nom_fichier, nb_lignes, nb_rejets) VALUES (%s, %s, %s, %s)",
                     (u["id"], nom, len(lignes), len(rejets)))

    # 4. Les 5 règles, sur les lignes importées
    bilan_regles = regles.controler_lignes([l[0] for l in lignes])
    anomalies = db.un(
        """SELECT COUNT(DISTINCT d.id_ligne) AS n FROM diagnostics d
           WHERE d.source = 'regles' AND d.id_ligne = ANY(%s)
             AND (d.id_mesure IS NULL OR d.id_mesure = (SELECT MAX(id_mesure) FROM mesures m WHERE m.id_ligne = d.id_ligne))""",
        ([l[0] for l in lignes],))["n"] if lignes else 0

    journaliser(request, f"Import de {nom} : {len(lignes)} ligne(s) acceptée(s), {len(rejets)} rejetée(s)"[:255])
    return {
        "fichier": nom,
        "lues": len(df),
        "acceptees": len(lignes),
        "nouvelles": nouvelles,
        "mises_a_jour": mises_a_jour,
        "mesures": nb_mesures,
        "doublons_identiques": doublons_identiques,
        "nb_rejets": len(rejets),
        "rejets": rejets[:REJETS_MAX_AFFICHES],
        "lignes_en_anomalie": anomalies,
        "nouvelles_anomalies": bilan_regles["creees"],
        "modele_ml": niveaux_ml if modele_ml.disponible() else None,
        "duree": round(time.time() - debut, 1),
    }


@router.get("")
def historique(u: dict = Depends(admin_seulement)):
    return db.tous(
        """SELECT i.id_import, i.nom_fichier, i.date_import, i.nb_lignes, i.nb_rejets, u.nom AS utilisateur
           FROM imports i LEFT JOIN utilisateurs u ON u.id_utilisateur = i.id_utilisateur
           ORDER BY i.id_import DESC LIMIT 50""")
