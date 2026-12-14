"""
Fichier    : app/main.py
Codeur     : Youssef Bahloul
Module     : Sécurité et connexion
Rôle       : Création de l'application FastAPI : sessions, en-têtes de sécurité, routes /api, pages statiques, connexion de test (MODE_DEV)
Dépend de  : app/config.py, app/db.py, app/modele_ml.py, app/routes/auth.py, app/routes/utilisateurs.py, app/routes/imports.py, app/routes/seuils.py, app/routes/anomalies.py, app/routes/lignes.py, app/routes/dashboard.py, app/routes/export.py, app/routes/simulation.py
Utilisé par: tests/conftest.py
"""

from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app import config, db, modele_ml
from app.config import RACINE
from app.routes import anomalies, auth, dashboard, export, imports, lignes, seuils, simulation, utilisateurs

# Lancement (depuis le dossier Web) :
#   uvicorn app.main:app --reload
# puis http://localhost:8000


@asynccontextmanager
async def cycle_de_vie(app: FastAPI):
    db.ouvrir()
    modele_ml.charger()      # si le modèle manque, l'application marche quand même (cahier des charges 4.3)
    yield
    db.fermer()


app = FastAPI(title="FiberCheck", lifespan=cycle_de_vie, docs_url="/api/docs" if config.MODE_DEV else None)

app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    session_cookie="fibercheck",
    same_site="lax",
    https_only=config.COOKIE_SECURISE,
    max_age=8 * 3600,
)


@app.middleware("http")
async def entetes_securite(request: Request, call_next):
    reponse = await call_next(request)
    reponse.headers["X-Content-Type-Options"] = "nosniff"
    reponse.headers["X-Frame-Options"] = "DENY"
    reponse.headers["Referrer-Policy"] = "same-origin"
    return reponse


# Routes de l'API : toutes sous /api
for module in (auth, utilisateurs, imports, seuils, anomalies, lignes, dashboard, export, simulation):
    app.include_router(module.router, prefix="/api")


@app.get("/", include_in_schema=False)
def accueil():
    return RedirectResponse("/dashboard.html")


if config.MODE_DEV:
    # Connexion de test, SANS mot de passe : uniquement quand MODE_DEV=1 dans .env.
    @app.get("/dev/connexion", include_in_schema=False)
    def connexion_dev(request: Request, role: str = "admin"):
        from app.securite import connecter
        compte = db.un("SELECT * FROM utilisateurs WHERE role = %s AND actif ORDER BY id_utilisateur LIMIT 1", (role,))
        if not compte:
            raise HTTPException(404, f"Aucun compte actif avec le rôle {role}.")
        connecter(request, compte)
        return RedirectResponse("/lignes.html")


# Pages HTML, CSS et JavaScript (à monter en dernier : il capture toutes les autres adresses)
app.mount("/", StaticFiles(directory=RACINE / "static", html=True), name="static")
