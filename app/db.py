"""
Fichier    : app/db.py
Codeur     : Youssef Bahloul
Module     : Base de données
Rôle       : Pool de connexions vers Neon (psycopg) et fonctions un(), tous(), executer(), connexion()
Dépend de  : app/config.py
Utilisé par: app/journal.py, app/main.py, app/regles.py, app/routes/anomalies.py, app/routes/auth.py, app/routes/dashboard.py, app/routes/export.py, app/routes/imports.py, app/routes/lignes.py, app/routes/seuils.py, app/routes/simulation.py, app/routes/utilisateurs.py, app/securite.py
"""

import time
from contextlib import contextmanager

from datetime import timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from psycopg import adapters
from psycopg.rows import dict_row
from psycopg.types.datetime import TimestampBinaryLoader, TimestampLoader
from psycopg_pool import ConnectionPool

from app.config import DATABASE_URL

# Pool de connexions vers Neon : ouvrir une connexion à chaque requête serait lent
# (Neon est sur internet, chaque aller-retour coûte environ 0,3 s depuis la Tunisie).
# Le pool en garde quelques-unes ouvertes et les réutilise.
#
# Deux réglages pour limiter les allers-retours :
#  - autocommit : une requête seule (un, tous, executer) part en un seul aller-retour,
#    sans BEGIN ni COMMIT ; connexion() ouvre une vraie transaction quand il en faut une ;
#  - Neon met la base en veille après quelques minutes sans activité et coupe alors les
#    connexions du pool. Une connexion restée inutilisée plus de 60 s est donc testée avant
#    d'être prêtée, et remplacée si elle est morte (sinon : erreur 500 après une pause).
#    Une connexion utilisée à l'instant n'est pas retestée.
INACTIVITE_AVANT_TEST = 60
_derniere_utilisation: dict[int, float] = {}


def _verifier(conn) -> None:
    if time.monotonic() - _derniere_utilisation.get(id(conn), 0) > INACTIVITE_AVANT_TEST:
        ConnectionPool.check_connection(conn)


pool = ConnectionPool(
    DATABASE_URL,
    min_size=1,
    max_size=5,
    kwargs={"row_factory": dict_row, "autocommit": True},   # chaque ligne revient sous forme de dict
    check=_verifier,
    max_idle=120,
    open=False,
)


# Heures : les colonnes sont des TIMESTAMP sans fuseau, remplies par NOW() à l'heure du serveur
# PostgreSQL (UTC sur Neon). Chaque date lue reçoit donc le fuseau du serveur : FastAPI l'envoie
# avec son décalage (« +00:00 ») et le navigateur l'affiche à l'heure de Tunis.
# Sans cela, toutes les heures avaient une heure de retard.
def _fuseau(loader) -> tzinfo:
    nom = loader.connection.info.parameter_status("TimeZone") if loader.connection else None
    try:
        return ZoneInfo(nom) if nom else timezone.utc
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


class _TimestampUTC(TimestampLoader):
    def load(self, data):
        valeur = super().load(data)
        return valeur.replace(tzinfo=_fuseau(self)) if valeur is not None else None


class _TimestampBinaireUTC(TimestampBinaryLoader):
    def load(self, data):
        valeur = super().load(data)
        return valeur.replace(tzinfo=_fuseau(self)) if valeur is not None else None


adapters.register_loader("timestamp", _TimestampUTC)
adapters.register_loader("timestamp", _TimestampBinaireUTC)


def ouvrir():
    pool.open(wait=True)


def fermer():
    pool.close()


@contextmanager
def connexion():
    """
    with connexion() as c:
        c.execute("SELECT ... WHERE id = %s", (id,))

    Toujours des paramètres %s : jamais de valeurs collées dans le SQL (injection SQL).
    La transaction est validée à la sortie du bloc, annulée en cas d'erreur.
    """
    with _emprunter() as c, c.transaction():
        yield c


@contextmanager
def _emprunter():
    with pool.connection() as c:
        try:
            yield c
        finally:
            _derniere_utilisation[id(c)] = time.monotonic()


def un(sql: str, params=()) -> dict | None:
    with _emprunter() as c:
        return c.execute(sql, params).fetchone()


def tous(sql: str, params=()) -> list[dict]:
    with _emprunter() as c:
        return c.execute(sql, params).fetchall()


def executer(sql: str, params=()) -> int:
    """Pour INSERT / UPDATE / DELETE : renvoie le nombre de lignes touchées."""
    with _emprunter() as c:
        return c.execute(sql, params).rowcount
