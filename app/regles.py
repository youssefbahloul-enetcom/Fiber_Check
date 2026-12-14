"""
Fichier    : app/regles.py
Codeur     : Youssef Bahloul
Module     : Règles et seuils (F4, F8)
Rôle       : Moteur des 5 règles : controler_ligne(id_ligne) écrit les diagnostics source 'regles' (faible / elevee / incoherence)
Dépend de  : app/db.py
Utilisé par: app/routes/imports.py, app/routes/lignes.py, app/routes/seuils.py, app/routes/simulation.py, tests/test_regles.py
"""

from app import db

# Les 5 règles du cahier des charges (Infos.docx) :
#   R1 à R4 : chaque puissance de la dernière mesure doit rester entre les bornes de la table seuils
#             (modifiables par l'administrateur, page Paramètres) -> resultat 'faible' ou 'elevee'
#   R5      : une ligne suspendue (F_SUSP = 1) doit avoir son port désactivé (ADMIN_STATUS = 0)
#             -> resultat 'incoherence', sans mesure (id_mesure NULL) car elle ne dépend que des statuts
#
# Le contrôle porte sur la dernière mesure de chaque ligne. Les anomalies des anciennes mesures restent
# en base comme historique. On ne fait que le nécessaire :
#   - une anomalie qui doit exister et n'existe pas encore est créée ;
#   - une anomalie qui ne correspond plus aux mesures ou aux seuils est supprimée,
#     sauf si une intervention l'accompagne (on ne perd jamais le travail d'un technicien).
#
# Tout se fait en SQL, en quelques requêtes : contrôler les 8 915 lignes prend moins d'une seconde.

ANOMALIES_ATTENDUES = """
    WITH derniere AS (
        SELECT DISTINCT ON (m.id_ligne) m.*
        FROM mesures m
        WHERE {filtre_mesures}
        ORDER BY m.id_ligne, m.id_mesure DESC
    )
    -- R1 à R4 : une ligne par puissance hors des bornes
    SELECT d.id_ligne, d.id_mesure, UPPER(s.parametre) AS regle,
           CASE WHEN v.valeur < s.valeur_min THEN 'faible' ELSE 'elevee' END AS resultat
    FROM derniere d
    CROSS JOIN LATERAL (VALUES ('olt_power_tx', d.olt_power_tx), ('olt_rx_ont_power', d.olt_rx_ont_power),
                               ('onu_power_tx', d.onu_power_tx), ('onu_power_rx', d.onu_power_rx)) v (parametre, valeur)
    JOIN seuils s ON s.parametre = v.parametre
    WHERE v.valeur < s.valeur_min OR v.valeur > s.valeur_max
    UNION ALL
    -- R5 : ligne suspendue mais port toujours activé
    SELECT l.id_ligne, NULL, 'REGLE_5', 'incoherence'
    FROM lignes l
    WHERE l.f_susp = 1 AND l.admin_status = 1 AND {filtre_lignes}
"""


def controler_ligne(id_ligne: int) -> dict:
    """Contrôle une seule ligne (ajout, modification, nouvelle mesure). Renvoie {regle: resultat}."""
    _controler([id_ligne])
    anomalies = db.tous(
        """SELECT d.regle, d.resultat FROM diagnostics d
           WHERE d.id_ligne = %s AND d.source = 'regles'
             AND (d.id_mesure IS NULL OR d.id_mesure = (SELECT MAX(id_mesure) FROM mesures WHERE id_ligne = %s))""",
        (id_ligne, id_ligne))
    return {a["regle"]: a["resultat"] for a in anomalies}


def controler_lignes(ids: list[int]) -> dict:
    """Contrôle une liste de lignes (import d'un fichier)."""
    return _controler(ids) if ids else {"creees": 0, "supprimees": 0}


def controler_tout() -> dict:
    """Contrôle tout le réseau (après un changement de seuil)."""
    return _controler(None)


def _controler(ids: list[int] | None) -> dict:
    if ids is None:
        filtre_mesures, filtre_lignes, filtre_diag, params = "TRUE", "TRUE", "TRUE", {}
    else:
        filtre_mesures, filtre_lignes = "m.id_ligne = ANY(%(ids)s)", "l.id_ligne = ANY(%(ids)s)"
        filtre_diag, params = "d.id_ligne = ANY(%(ids)s)", {"ids": ids}

    attendues = ANOMALIES_ATTENDUES.format(filtre_mesures=filtre_mesures, filtre_lignes=filtre_lignes)

    with db.connexion() as conn:     # une seule transaction
        conn.execute(f"CREATE TEMP TABLE attendues ON COMMIT DROP AS {attendues}", params)

        # Anomalies actuelles (dernière mesure ou règle 5) qui ne sont plus justifiées
        supprimees = conn.execute(
            f"""DELETE FROM diagnostics d
                WHERE d.source = 'regles' AND {filtre_diag}
                  AND (d.id_mesure IS NULL
                       OR d.id_mesure = (SELECT MAX(m.id_mesure) FROM mesures m WHERE m.id_ligne = d.id_ligne))
                  AND NOT EXISTS (SELECT 1 FROM attendues a
                                  WHERE a.id_ligne = d.id_ligne AND a.regle = d.regle AND a.resultat = d.resultat
                                    AND a.id_mesure IS NOT DISTINCT FROM d.id_mesure)
                  AND NOT EXISTS (SELECT 1 FROM interventions i WHERE i.id_diagnostic = d.id_diagnostic)""",
            params).rowcount

        creees = conn.execute(
            """INSERT INTO diagnostics (id_ligne, id_mesure, regle, resultat, source)
               SELECT a.id_ligne, a.id_mesure, a.regle, a.resultat, 'regles' FROM attendues a
               WHERE NOT EXISTS (SELECT 1 FROM diagnostics d
                                 WHERE d.source = 'regles' AND d.id_ligne = a.id_ligne AND d.regle = a.regle
                                   AND d.resultat = a.resultat AND d.id_mesure IS NOT DISTINCT FROM a.id_mesure)""").rowcount

    return {"creees": creees, "supprimees": supprimees}
