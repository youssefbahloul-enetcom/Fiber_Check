-- Fichier    : database/schema.sql
-- Codeur     : Youssef Bahloul
-- Module     : Base de données
-- Rôle       : Les 8 tables du cahier des charges (6.2) en PostgreSQL pour Neon, clés étrangères, index, trigger date_modif
-- Dépend de  : aucun fichier du projet
-- Utilisé par: database/donnees_initiales.sql

-- Base de données de FiberCheck (PostgreSQL, hébergée sur Neon).
-- À exécuter une fois dans Neon : SQL Editor, coller ce fichier, Run.
-- Attention : le script supprime puis recrée les tables (toutes les données sont effacées).

DROP TABLE IF EXISTS journal, imports, interventions, diagnostics, mesures, seuils, lignes, utilisateurs CASCADE;

-- Comptes : administrateurs et techniciens.
-- Un technicien est rattaché à un gouvernorat : il ne voit que les lignes de sa zone.
CREATE TABLE utilisateurs (
  id_utilisateur  INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nom             VARCHAR(100) NOT NULL,
  email           VARCHAR(150) NOT NULL UNIQUE,
  mot_de_passe    VARCHAR(255) NOT NULL,                 -- hash bcrypt
  role            VARCHAR(20)  NOT NULL DEFAULT 'technicien' CHECK (role IN ('admin', 'technicien')),
  gouvernorat     VARCHAR(50),                           -- NULL pour un administrateur
  actif           BOOLEAN      NOT NULL DEFAULT TRUE,
  date_creation   TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- Lignes fibre. id_ligne vient du fichier importé, ce n'est pas un compteur.
CREATE TABLE lignes (
  id_ligne      BIGINT PRIMARY KEY,
  id_carte_olt  INTEGER  NOT NULL,
  no_port       SMALLINT NOT NULL,
  onu_id        SMALLINT NOT NULL,
  f_susp        SMALLINT NOT NULL DEFAULT 0 CHECK (f_susp IN (0, 1)),
  admin_status  SMALLINT NOT NULL DEFAULT 1 CHECK (admin_status IN (0, 1)),
  oper_status   SMALLINT NOT NULL DEFAULT 1 CHECK (oper_status IN (0, 1)),
  gouvernorat   VARCHAR(50) NOT NULL
);
CREATE INDEX idx_lignes_gouvernorat ON lignes (gouvernorat);
CREATE INDEX idx_lignes_carte ON lignes (id_carte_olt);

-- Mesures de puissance (dBm). Une ligne peut avoir plusieurs mesures dans le temps.
-- NULL = mesure absente (fréquent quand la ligne est hors ligne).
CREATE TABLE mesures (
  id_mesure         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_ligne          BIGINT NOT NULL REFERENCES lignes (id_ligne) ON DELETE CASCADE,
  olt_power_tx      NUMERIC(7,3),
  olt_rx_ont_power  NUMERIC(7,3),
  onu_power_tx      NUMERIC(7,3),
  onu_power_rx      NUMERIC(7,3),
  date_mesure       TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_mesures_ligne ON mesures (id_ligne, id_mesure DESC);

-- Bornes des 4 règles de plage, modifiables par l'administrateur (F8).
-- La règle 5 (F_SUSP = 1 impose ADMIN_STATUS = 0) n'a pas de borne : elle est codée dans app/regles.py.
CREATE TABLE seuils (
  id_seuil    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  parametre   VARCHAR(30)  NOT NULL UNIQUE,     -- nom de la colonne mesurée, ex. olt_power_tx
  libelle     VARCHAR(100) NOT NULL,
  valeur_min  NUMERIC(7,3) NOT NULL,
  valeur_max  NUMERIC(7,3) NOT NULL,
  date_modif  TIMESTAMP    NOT NULL DEFAULT NOW(),
  CHECK (valeur_min < valeur_max)
);

-- Anomalies trouvées par les règles, par le modèle ML ou signalées par un technicien.
--   source = 'regles' : regle = OLT_POWER_TX | OLT_RX_ONT_POWER | ONU_POWER_TX | ONU_POWER_RX | REGLE_5
--                       resultat = faible | elevee | incoherence
--   source = 'modele' : regle = ML_LOF | ML_IFOREST, resultat = anomalie, score_analyse = score du modèle
--   source = 'manuel' : signalement d'un technicien depuis le terrain
CREATE TABLE diagnostics (
  id_diagnostic   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_ligne        BIGINT  NOT NULL REFERENCES lignes (id_ligne) ON DELETE CASCADE,
  id_mesure       INTEGER REFERENCES mesures (id_mesure) ON DELETE SET NULL,
  regle           VARCHAR(30) NOT NULL,
  resultat        VARCHAR(30) NOT NULL,
  source          VARCHAR(10) NOT NULL CHECK (source IN ('regles', 'modele', 'manuel')),
  score_analyse   NUMERIC(10,4),
  date_detection  TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_diag_ligne ON diagnostics (id_ligne);
CREATE INDEX idx_diag_mesure ON diagnostics (id_mesure);
CREATE INDEX idx_diag_source ON diagnostics (source);

-- Suivi du traitement d'une anomalie.
CREATE TABLE interventions (
  id_intervention  INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_diagnostic    INTEGER NOT NULL REFERENCES diagnostics (id_diagnostic) ON DELETE CASCADE,
  id_technicien    INTEGER REFERENCES utilisateurs (id_utilisateur) ON DELETE SET NULL,
  id_admin         INTEGER REFERENCES utilisateurs (id_utilisateur) ON DELETE SET NULL,
  statut           VARCHAR(10) NOT NULL DEFAULT 'a_traiter' CHECK (statut IN ('a_traiter', 'en_cours', 'resolue')),
  commentaire      TEXT,
  date_creation    TIMESTAMP NOT NULL DEFAULT NOW(),
  date_cloture     TIMESTAMP
);
CREATE INDEX idx_interv_statut ON interventions (statut);

-- Historique des fichiers importés.
CREATE TABLE imports (
  id_import       INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_utilisateur  INTEGER REFERENCES utilisateurs (id_utilisateur) ON DELETE SET NULL,
  nom_fichier     VARCHAR(255) NOT NULL,
  date_import     TIMESTAMP NOT NULL DEFAULT NOW(),
  nb_lignes       INTEGER NOT NULL DEFAULT 0,
  nb_rejets       INTEGER NOT NULL DEFAULT 0
);

-- Journal d'activité (traçabilité des actions sensibles).
CREATE TABLE journal (
  id_log          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  id_utilisateur  INTEGER REFERENCES utilisateurs (id_utilisateur) ON DELETE SET NULL,
  action          VARCHAR(255) NOT NULL,
  adresse_ip      VARCHAR(45),
  date_action     TIMESTAMP NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_journal_date ON journal (date_action);

-- PostgreSQL n'a pas « ON UPDATE CURRENT_TIMESTAMP » : un trigger met à jour date_modif des seuils.
CREATE OR REPLACE FUNCTION maj_date_modif() RETURNS TRIGGER AS $$
BEGIN
  NEW.date_modif := NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_seuils_date_modif
  BEFORE UPDATE ON seuils
  FOR EACH ROW EXECUTE FUNCTION maj_date_modif();
