-- Fichier    : database/donnees_initiales.sql
-- Codeur     : Youssef Bahloul
-- Module     : Base de données
-- Rôle       : Seuils par défaut des 4 règles de plage et premier compte administrateur
-- Dépend de  : database/schema.sql
-- Utilisé par: aucun fichier du projet

-- À exécuter après schema.sql (Neon : SQL Editor).

-- Bornes par défaut, reprises d'Infos.docx (règles 1 à 4).
INSERT INTO seuils (parametre, libelle, valeur_min, valeur_max) VALUES
  ('olt_power_tx',     'Puissance émise par l''OLT',     2,   7),
  ('olt_rx_ont_power', 'Puissance reçue par l''OLT',   -32, -12),
  ('onu_power_tx',     'Puissance émise par l''ONU',      2,   5),
  ('onu_power_rx',     'Puissance reçue par l''ONU',    -28,  -7);

-- Premier compte administrateur. Remplacer le marqueur par un hachage bcrypt privé.
-- Sans remplacement, aucun compte administrateur n'est créé.
INSERT INTO utilisateurs (nom, email, mot_de_passe, role, gouvernorat)
SELECT 'Administrateur', 'admin@fibercheck.tn', hache, 'admin', NULL
FROM (VALUES ('REMPLACER_PAR_HASH_BCRYPT')) AS initial(hache)
WHERE length(hache) = 60 AND left(hache, 4) = '$2b$';
