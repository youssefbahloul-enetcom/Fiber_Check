/*
 * Fichier    : static/js/anomalies.js
 * Codeur     : Youssef Bahloul
 * Module     : Anomalies et interventions (F7)
 * Rôle       : Filtres, assignation et changement de statut sans rechargement
 * Dépend de  : static/js/commun.js, app/routes/anomalies.py
 * Utilisé par: static/anomalies.html
 */

/*
 * Page anomalies.html (administrateur et technicien) :
 *   GET  /api/anomalies?statut=&source=&gouvernorat=&recherche=&miennes=&page=
 *   POST /api/anomalies/{id}/assigner, POST /api/anomalies/{id}/suivi, POST /api/anomalies/signaler
 * Tout se fait sans recharger la page. Les filtres sont gardés dans l'adresse.
 * anomalies.html?signaler=<id_ligne> ouvre directement le signalement (bouton de la fiche ligne).
 */

const e = FC.echapper;
const corps = document.getElementById('corps-tableau');
const filtres = document.getElementById('filtres');
const fenetreSuivi = new bootstrap.Modal(document.getElementById('fenetre-suivi'));
const fenetreSignaler = new bootstrap.Modal(document.getElementById('fenetre-signaler'));
const formSuivi = document.getElementById('form-suivi');
const formSignaler = document.getElementById('form-signaler');

let moi = null;
let statutCourant = 'ouvertes';
let pageCourante = 1;
let anomalies = [];
let techniciens = [];
let enCours = null;      // anomalie ouverte dans la fenêtre de suivi
let minuterie;

const NOMS_REGLES = {
    OLT_POWER_TX: 'R1 · OLT TX', OLT_RX_ONT_POWER: 'R2 · OLT RX', ONU_POWER_TX: 'R3 · ONU TX',
    ONU_POWER_RX: 'R4 · ONU RX', REGLE_5: 'R5 · Statuts', ML_LOF: 'ML · LOF', ML_IFOREST: 'ML · Isolation Forest',
    SIGNALEMENT: 'Signalement terrain',
};
const RESULTATS = { faible: 'faible', elevee: 'élevée', incoherence: 'incohérence', anomalie: 'inhabituelle', terrain: '' };
const SOURCES = {
    regles: '<span class="badge text-bg-light border">Règles</span>',
    modele: '<span class="badge badge-ml badge-ml-forte">Modèle ML</span>',
    manuel: '<span class="badge text-bg-warning">Terrain</span>',
};
const STATUTS = {
    a_traiter: '<span class="badge statut-a_traiter">À traiter</span>',
    en_cours: '<span class="badge statut-en_cours">En cours</span>',
    resolue: '<span class="badge statut-resolue">Résolue</span>',
};

function libelleAnomalie(a) {
    const classe = { faible: 'faible', elevee: 'elevee', incoherence: 'incoherence' }[a.resultat];
    const resultat = RESULTATS[a.resultat] ?? a.resultat;
    return `<span class="fw-semibold">${e(NOMS_REGLES[a.regle] || a.regle)}</span>`
        + (classe ? ` <span class="diag diag-${classe}">${resultat}</span>` : resultat ? ` <span class="small text-muted">${resultat}</span>` : '')
        + (a.score_analyse !== null ? ` <span class="small text-muted">score ${FC.nombre(a.score_analyse, 2)}</span>` : '');
}

// ---------- Liste ----------

function lireFiltres() {
    const f = { statut: statutCourant };
    for (const nom of ['recherche', 'source', 'gouvernorat']) {
        const v = filtres.elements[nom].value.trim();
        if (v) f[nom] = v;
    }
    if (filtres.elements.miennes.checked) f.miennes = 'true';
    return f;
}

async function charger() {
    const params = new URLSearchParams({ ...lireFiltres(), page: pageCourante });
    history.replaceState(null, '', `?${params}`);
    try {
        const r = await FC.api(`/api/anomalies?${params}`);
        anomalies = r.anomalies;
        afficher(r);
    } catch (erreur) {
        corps.innerHTML = `<tr><td colspan="8" class="text-center text-danger py-4">${e(erreur.message)}</td></tr>`;
    }
}

function afficher({ compteurs, pagination }) {
    document.querySelectorAll('#onglets [data-statut]').forEach(lien => {
        lien.classList.toggle('active', lien.dataset.statut === statutCourant);
        lien.querySelector('.badge').textContent = FC.nombre(compteurs[lien.dataset.statut], 0);
    });
    document.getElementById('compteur').textContent =
        `${FC.nombre(pagination.total, 0)} anomalie(s) · page ${pagination.page} sur ${pagination.pages}`;

    corps.innerHTML = anomalies.length ? anomalies.map(a => `
        <tr>
            <td class="text-nowrap small">${FC.formaterDate(a.date_detection)}</td>
            <td><a href="/ligne.html?id=${a.id_ligne}" class="text-decoration-none">${e(a.id_ligne)}</a></td>
            <td>${e(a.gouvernorat)}</td>
            <td>${libelleAnomalie(a)}</td>
            <td>${SOURCES[a.source]}</td>
            <td>${STATUTS[a.statut]}</td>
            <td>${a.technicien ? e(a.technicien) : '<span class="text-muted small">non assignée</span>'}</td>
            <td class="text-end">
                <button class="btn btn-sm btn-outline-primary" data-traiter="${a.id_diagnostic}">
                    <i class="bi bi-pencil-square me-1"></i>${moi.role === 'admin' ? 'Gérer' : 'Traiter'}</button>
            </td>
        </tr>`).join('')
        : '<tr><td colspan="8" class="text-center text-muted py-4">Aucune anomalie pour ces filtres.</td></tr>';

    FC.pagination(document.getElementById('pagination'), pagination, p => { pageCourante = p; charger(); });
}

// ---------- Fenêtre de suivi ----------

function ouvrirSuivi(a) {
    enCours = a;
    formSuivi.reset();
    document.getElementById('titre-suivi').textContent = `Anomalie sur la ligne ${a.id_ligne}`;
    document.getElementById('lien-ligne').href = `/ligne.html?id=${a.id_ligne}`;
    document.getElementById('suivi-resume').innerHTML = `
        <div class="d-flex flex-wrap gap-3 align-items-center">
            <span>${libelleAnomalie(a)}</span><span>${SOURCES[a.source]}</span><span>${STATUTS[a.statut]}</span>
            <span class="small text-muted">${e(a.gouvernorat)} · détectée le ${FC.formaterDate(a.date_detection)}</span>
        </div>`;
    document.getElementById('suivi-commentaires').textContent = a.commentaire || 'Aucun commentaire pour le moment.';
    formSuivi.statut.value = a.statut;

    // Un technicien ne modifie pas l'anomalie d'un collègue
    const bloque = moi.role === 'technicien' && a.id_technicien && a.id_technicien !== moi.id;
    [...formSuivi.elements].forEach(el => { if (!el.dataset.bsDismiss) el.disabled = bloque; });
    if (bloque) FC.afficherMessage('info', `Cette anomalie est confiée à ${a.technicien}.`);

    // Assignation : administrateur seulement, parmi les techniciens du gouvernorat de la ligne
    const bloc = document.getElementById('bloc-assigner');
    bloc.classList.toggle('d-none', moi.role !== 'admin');
    if (moi.role === 'admin') {
        const zone = techniciens.filter(t => (t.gouvernorat || '').toUpperCase() === a.gouvernorat.toUpperCase());
        formSuivi.technicien.innerHTML = '<option value="">— Personne —</option>'
            + zone.map(t => `<option value="${t.id_utilisateur}">${e(t.nom)}</option>`).join('');
        formSuivi.technicien.value = a.id_technicien ?? '';
        formSuivi.technicien.disabled = !zone.length;
        document.getElementById('aide-technicien').textContent = zone.length
            ? `Techniciens de ${a.gouvernorat}.` : `Aucun technicien actif à ${a.gouvernorat}.`;
    }

    fenetreSuivi.show();
}

formSuivi.addEventListener('submit', async event => {
    event.preventDefault();
    const a = enCours;
    const commentaire = formSuivi.commentaire.value.trim();
    const technicien = moi.role === 'admin' ? formSuivi.technicien.value : '';
    const bouton = document.getElementById('enregistrer-suivi');
    bouton.disabled = true;
    try {
        const messages = [];
        // 1. Assignation (si l'administrateur a choisi un autre technicien)
        if (technicien && Number(technicien) !== a.id_technicien) {
            messages.push((await FC.api(`/api/anomalies/${a.id_diagnostic}/assigner`, {
                method: 'POST', body: { id_technicien: Number(technicien), commentaire },
            })).message);
        }
        // 2. Statut et commentaire
        const statutChange = formSuivi.statut.value !== a.statut;
        const commentaireRestant = technicien && Number(technicien) !== a.id_technicien ? '' : commentaire;
        if (statutChange || commentaireRestant) {
            messages.push((await FC.api(`/api/anomalies/${a.id_diagnostic}/suivi`, {
                method: 'POST', body: { statut: statutChange ? formSuivi.statut.value : null, commentaire: commentaireRestant },
            })).message);
        }
        fenetreSuivi.hide();
        FC.afficherMessage('success', messages.join(' ') || 'Aucun changement.');
        charger();
    } catch (erreur) {
        FC.afficherMessage('danger', erreur.message);
    } finally {
        bouton.disabled = false;
    }
});

// ---------- Signalement manuel ----------

function ouvrirSignalement(idLigne = '') {
    formSignaler.reset();
    formSignaler.classList.remove('was-validated');
    formSignaler.id_ligne.value = idLigne;
    fenetreSignaler.show();
}

document.getElementById('bouton-signaler').addEventListener('click', () => ouvrirSignalement());

formSignaler.addEventListener('submit', async event => {
    event.preventDefault();
    if (!FC.formulaireValide(formSignaler)) return;
    const bouton = document.getElementById('envoyer-signalement');
    bouton.disabled = true;
    try {
        const r = await FC.api('/api/anomalies/signaler', {
            method: 'POST',
            body: { id_ligne: Number(formSignaler.id_ligne.value), probleme: formSignaler.probleme.value.trim() },
        });
        fenetreSignaler.hide();
        FC.afficherMessage('success', `${r.message} Il apparaît dans les anomalies à traiter.`);
        statutCourant = 'ouvertes';
        pageCourante = 1;
        charger();
    } catch (erreur) {
        if (erreur.details.length) FC.erreursServeur(formSignaler, erreur.details);
        else FC.afficherMessage('danger', erreur.message);
    } finally {
        bouton.disabled = false;
    }
});

// ---------- Événements ----------

document.getElementById('onglets').addEventListener('click', event => {
    const lien = event.target.closest('[data-statut]');
    if (!lien) return;
    event.preventDefault();
    statutCourant = lien.dataset.statut;
    pageCourante = 1;
    charger();
});

filtres.addEventListener('submit', event => event.preventDefault());
filtres.recherche.addEventListener('input', () => {
    clearTimeout(minuterie);
    minuterie = setTimeout(() => { pageCourante = 1; charger(); }, 300);
});
filtres.querySelectorAll('select, input[type=checkbox]').forEach(el =>
    el.addEventListener('change', () => { pageCourante = 1; charger(); }));

corps.addEventListener('click', event => {
    const bouton = event.target.closest('[data-traiter]');
    if (bouton) ouvrirSuivi(anomalies.find(a => a.id_diagnostic === Number(bouton.dataset.traiter)));
});

// ---------- Démarrage ----------

FC.pret.then(async u => {
    moi = u;
    document.getElementById('sous-titre').textContent = u.role === 'admin'
        ? 'Tout le réseau : assignez les anomalies aux techniciens et suivez leur traitement.'
        : `Gouvernorat ${u.gouvernorat} : traitez vos anomalies et signalez les problèmes du terrain.`;

    // Filtres repris de l'adresse
    const p = new URLSearchParams(window.location.search);
    if (p.get('statut')) statutCourant = p.get('statut');
    pageCourante = Number(p.get('page')) || 1;
    filtres.recherche.value = p.get('recherche') || '';
    filtres.source.value = p.get('source') || '';
    filtres.miennes.checked = p.get('miennes') === 'true';

    if (u.role === 'admin') {
        const [listeTech, listes] = await Promise.all([FC.api('/api/anomalies/techniciens'), FC.api('/api/lignes/filtres')]);
        techniciens = listeTech;
        filtres.gouvernorat.insertAdjacentHTML('beforeend',
            listes.gouvernorats.map(g => `<option value="${e(g)}">${e(g)}</option>`).join(''));
        filtres.gouvernorat.value = p.get('gouvernorat') || '';
    } else {
        document.getElementById('bloc-gouvernorat').classList.add('d-none');
        document.getElementById('bloc-miennes').classList.remove('d-none');
    }

    await charger();
    if (p.get('signaler')) ouvrirSignalement(p.get('signaler'));
});
