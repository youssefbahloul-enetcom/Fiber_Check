# FiberCheck

Projet de supervision des lignes fibre optique XPON de Youssef Bahloul et Haitham Chtourou à ENET’Com.

## État du dépôt

Cette première publication regroupe les modules de Youssef Bahloul. La [répartition des fichiers](docs/Architecture_FiberCheck.pdf) distingue les contributions de Youssef [Y] et de Haitham [H].

| Dossier | Contenu |
| --- | --- |
| app/ et app/routes/ | FastAPI, sessions, journal, règles, authentification, imports, seuils et anomalies |
| database/ | Schéma PostgreSQL et données initiales |
| static/ | Pages HTML et scripts JavaScript de connexion, import, paramètres et anomalies |
| tests/ | Tests Python et scénarios de sécurité |
| modele/, simulation/, static/css/ | Dossiers réservés aux contributions à venir |

Le démarrage de FastAPI et les tests d’intégration attendent notamment le module ML, les routes complémentaires et le fichier de préparation des tests de Haitham. Les pages dépendent également du JavaScript et du CSS partagés.

## Configuration locale

Utiliser Python 3.12, installer les dépendances avec `python -m pip install -r requirements.txt` et copier `.env.example` vers `.env`. Renseigner les secrets uniquement en local.

Sur une base PostgreSQL vide, appliquer `database/schema.sql` puis `database/donnees_initiales.sql`. Pour créer le premier administrateur, exécuter cette commande et remplacer `REMPLACER_PAR_HASH_BCRYPT` dans une copie privée du second script avant exécution.

```sh
python -c "import bcrypt,getpass; print(bcrypt.hashpw(getpass.getpass().encode(),bcrypt.gensalt()).decode())"
```

Sans remplacement, seuls les seuils sont initialisés. Pour les tests de sécurité, définir la variable d’environnement `FIBERCHECK_TEST_ADMIN_PASSWORD` avec le mot de passe du compte administrateur de la base de test.

## Contribution de Haitham

Cloner ce dépôt et créer une branche depuis main. Ajouter les fichiers [H] aux chemins prévus, retirer les fichiers .gitkeep des dossiers remplis et adapter les fixtures de test à la configuration locale. Ouvrir ensuite une pull request vers main.
