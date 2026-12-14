/*
 * Fichier    : static/js/import.js
 * Codeur     : Youssef Bahloul
 * Module     : Import (F3)
 * Rôle       : Envoi du fichier, affichage du rapport d'import
 * Dépend de  : static/js/commun.js, app/routes/imports.py
 * Utilisé par: static/import.html
 */

/*
 * Page import.html (administrateur) : POST /api/imports (multipart), rapport, rejets
 * téléchargeables en CSV, historique (GET /api/imports).
 */

const e = FC.echapper;
const form = document.getElementById('formulaire');
const champ = document.getElementById('fichier');
const zone = document.getElementById('zone-depot');
const bouton = document.getElementById('importer');
const TAILLE_MAX = 10 * 1024 * 1024;

// ---------- Choix du fichier ----------

function choisir(fichier) {
    let erreur = '';
    if (fichier && !/\.(xlsx|csv)$/i.test(fichier.name)) erreur = 'Seuls les fichiers .xlsx et .csv sont acceptés.';
    else if (fichier && fichier.size > TAILLE_MAX) erreur = 'Fichier trop gros (10 Mo au maximum).';

    if (erreur) {
        FC.afficherMessage('warning', erreur);
        champ.value = '';
        fichier = null;
    }
    document.getElementById('nom-fichier').textContent = fichier
        ? `${fichier.name} (${(fichier.size / 1024).toFixed(0)} Ko)` : 'Choisir un fichier';
    zone.classList.toggle('choisi', !!fichier);
    bouton.disabled = !fichier;
}

champ.addEventListener('change', () => choisir(champ.files[0]));

['dragenter', 'dragover'].forEach(type => zone.addEventListener(type, event => {
    event.preventDefault();
    zone.classList.add('survol');
}));
['dragleave', 'drop'].forEach(type => zone.addEventListener(type, () => zone.classList.remove('survol')));
zone.addEventListener('drop', event => {
    event.preventDefault();
    const fichier = event.dataTransfer.files[0];
    if (!fichier) return;
    const transfert = new DataTransfer();
    transfert.items.add(fichier);
    champ.files = transfert.files;
    choisir(fichier);
});

// ---------- Envoi ----------

function attente(active) {
    bouton.disabled = active;
    document.getElementById('attente').classList.toggle('d-none', !active);
    document.getElementById('icone-importer').classList.toggle('d-none', active);
}

form.addEventListener('submit', async event => {
    event.preventDefault();
    const fichier = champ.files[0];
    if (!fichier) return;

    attente(true);
    const donnees = new FormData();
    donnees.append('fichier', fichier);
    try {
        const reponse = await fetch('/api/imports', {
            method: 'POST', body: donnees, credentials: 'same-origin',
            headers: { 'X-CSRF-Token': (await FC.pret).csrf, 'Accept': 'application/json' },
        });
        const r = await reponse.json().catch(() => ({}));
        if (reponse.status === 401) { window.location.href = '/login.html'; return; }
        if (!reponse.ok) throw new Error(typeof r.detail === 'string' ? r.detail : `Erreur ${reponse.status}`);

        afficherRapport(r);
        FC.afficherMessage(r.nb_rejets ? 'warning' : 'success',
            `Import terminé : ${r.acceptees} ligne(s) acceptée(s)` + (r.nb_rejets ? `, ${r.nb_rejets} rejetée(s).` : '.'));
        chargerHistorique();
        champ.value = '';
        choisir(null);
    } catch (erreur) {
        FC.afficherMessage('danger', `Import refusé : ${erreur.message}`);
        bouton.disabled = false;
    } finally {
        document.getElementById('attente').classList.add('d-none');
        document.getElementById('icone-importer').classList.remove('d-none');
    }
});

// ---------- Rapport ----------

let derniersRejets = [];

function chiffre(valeur, libelle, classe = '') {
    return `<div class="col-6 col-md-3"><div class="fs-4 fw-semibold ${classe}">${FC.nombre(valeur, 0)}</div>
            <div class="small text-muted">${libelle}</div></div>`;
}

function afficherRapport(r) {
    document.getElementById('rapport').classList.remove('d-none');
    document.getElementById('rapport-fichier').textContent = `${r.fichier} · ${r.duree} s`;

    let html = chiffre(r.lues, 'lignes lues')
        + chiffre(r.acceptees, `acceptées (${r.nouvelles} nouvelles, ${r.mises_a_jour} mises à jour)`, 'text-success')
        + chiffre(r.nb_rejets, 'rejetées', r.nb_rejets ? 'text-danger' : '')
        + chiffre(r.doublons_identiques, 'doublons identiques ignorés')
        + chiffre(r.mesures, 'mesures enregistrées')
        + chiffre(r.lignes_en_anomalie, 'lignes en anomalie (règles)', 'text-warning');
    html += r.modele_ml
        ? chiffre(r.modele_ml.ALERTE_FORTE || 0, 'ML : alerte forte', 'texte-ml')
          + chiffre(r.modele_ml.A_SURVEILLER || 0, 'ML : à surveiller', 'text-primary')
        : '<div class="col-md-6 small text-muted align-self-center">Modèle ML indisponible : seules les règles ont été appliquées.</div>';
    document.getElementById('rapport-chiffres').innerHTML = html;

    derniersRejets = r.rejets;
    document.getElementById('rapport-rejets').innerHTML = r.nb_rejets ? `
        <div class="d-flex justify-content-between align-items-center mb-2">
            <span class="fw-semibold small">Lignes rejetées${r.nb_rejets > r.rejets.length ? ` (${r.rejets.length} premières sur ${r.nb_rejets})` : ''}</span>
            <button class="btn btn-sm btn-outline-secondary" id="telecharger-rejets">
                <i class="bi bi-download me-1"></i>Rejets en CSV</button>
        </div>
        <div class="table-responsive" style="max-height: 18rem">
            <table class="table table-sm table-striped small mb-0">
                <thead class="sticky-top bg-white"><tr><th>Ligne du fichier</th><th>ID_LIGNE</th><th>Motif</th></tr></thead>
                <tbody>${r.rejets.map(x => `<tr><td>${x.ligne}</td><td>${e(x.id_ligne)}</td><td>${e(x.motif)}</td></tr>`).join('')}</tbody>
            </table>
        </div>`
        : '<p class="text-success small mb-0"><i class="bi bi-check-circle me-1"></i>Aucune ligne rejetée.</p>';
}

document.getElementById('rapport-rejets').addEventListener('click', event => {
    if (!event.target.closest('#telecharger-rejets')) return;
    const texte = '﻿LIGNE_FICHIER;ID_LIGNE;MOTIF\r\n'
        + derniersRejets.map(x => [x.ligne, x.id_ligne, `"${x.motif.replaceAll('"', '""')}"`].join(';')).join('\r\n');
    const lien = document.createElement('a');
    lien.href = URL.createObjectURL(new Blob([texte], { type: 'text/csv;charset=utf-8' }));
    lien.download = 'rejets_import.csv';
    lien.click();
    URL.revokeObjectURL(lien.href);
});

// ---------- Historique ----------

async function chargerHistorique() {
    const corps = document.getElementById('corps-historique');
    try {
        const imports = await FC.api('/api/imports');
        corps.innerHTML = imports.length ? imports.map(i => `
            <tr>
                <td class="text-nowrap">${FC.formaterDate(i.date_import)}</td>
                <td>${e(i.nom_fichier)}</td>
                <td>${e(i.utilisateur || '—')}</td>
                <td class="text-end">${FC.nombre(i.nb_lignes, 0)}</td>
                <td class="text-end ${i.nb_rejets ? 'text-danger' : ''}">${FC.nombre(i.nb_rejets, 0)}</td>
            </tr>`).join('')
            : '<tr><td colspan="5" class="text-center text-muted py-3">Aucun import pour le moment.</td></tr>';
    } catch (erreur) {
        corps.innerHTML = `<tr><td colspan="5" class="text-center text-danger py-3">${e(erreur.message)}</td></tr>`;
    }
}

FC.pret.then(chargerHistorique);
