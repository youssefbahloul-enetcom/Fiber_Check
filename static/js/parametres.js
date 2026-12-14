/*
 * Fichier    : static/js/parametres.js
 * Codeur     : Youssef Bahloul
 * Module     : Règles et seuils (F4, F8)
 * Rôle       : Modification des seuils, affichage du journal
 * Dépend de  : static/js/commun.js, app/routes/seuils.py
 * Utilisé par: static/parametres.html
 */

/*
 * Page parametres.html (administrateur) :
 *  - seuils des règles 1 à 4 : GET /api/seuils, PUT /api/seuils, POST /api/seuils/defaut ;
 *  - journal d'activité : GET /api/journal?page=&recherche=
 */

const e = FC.echapper;
const formSeuils = document.getElementById('form-seuils');
let seuils = [];

// ---------- Seuils ----------

const NOMS = {
    olt_power_tx: 'R1 · OLT TX',
    olt_rx_ont_power: 'R2 · OLT RX',
    onu_power_tx: 'R3 · ONU TX',
    onu_power_rx: 'R4 · ONU RX',
};

function champ(s, borne) {
    const valeur = s[`valeur_${borne}`];
    const defaut = s[`defaut_${borne}`];
    return `
        <input class="form-control form-control-sm text-end" name="${s.parametre}_${borne}" data-type="decimal"
               data-min="-60" data-max="20" value="${valeur}" required inputmode="decimal"
               aria-label="${NOMS[s.parametre]} ${borne === 'min' ? 'minimum' : 'maximum'}">
        <div class="invalid-feedback">Nombre entre -60 et 20.</div>
        ${valeur !== defaut ? `<div class="form-text">réf. ${defaut}</div>` : ''}`;
}

function afficherSeuils() {
    document.getElementById('corps-seuils').innerHTML = seuils.map(s => `
        <tr>
            <td><div class="fw-semibold">${NOMS[s.parametre]}</div>
                <div class="small text-muted">${e(s.libelle)}</div></td>
            <td>${champ(s, 'min')}</td>
            <td>${champ(s, 'max')}</td>
        </tr>`).join('');
}

async function chargerSeuils() {
    try {
        seuils = await FC.api('/api/seuils');
        formSeuils.classList.remove('was-validated');
        afficherSeuils();
    } catch (erreur) {
        FC.afficherMessage('danger', erreur.message);
    }
}

function lireSeuils() {
    return seuils.map(s => ({
        parametre: s.parametre,
        valeur_min: Number(formSeuils.elements[`${s.parametre}_min`].value),
        valeur_max: Number(formSeuils.elements[`${s.parametre}_max`].value),
    }));
}

async function envoyer(requete) {
    const boutons = formSeuils.querySelectorAll('button');
    boutons.forEach(b => { b.disabled = true; });
    try {
        const r = await requete();
        FC.afficherMessage(r.modifies ? 'success' : 'info', r.message);
        await chargerSeuils();
        chargerJournal();
    } catch (erreur) {
        FC.afficherMessage('danger', erreur.message);
    } finally {
        boutons.forEach(b => { b.disabled = false; });
    }
}

formSeuils.addEventListener('submit', event => {
    event.preventDefault();
    if (!FC.formulaireValide(formSeuils)) return;

    const valeurs = lireSeuils();
    const inverse = valeurs.find(v => v.valeur_min >= v.valeur_max);
    if (inverse) {
        FC.afficherMessage('warning', `${NOMS[inverse.parametre]} : le minimum doit être plus petit que le maximum.`);
        return;
    }
    envoyer(() => FC.api('/api/seuils', { method: 'PUT', body: valeurs }));
});

document.getElementById('defaut').addEventListener('click', () =>
    envoyer(() => FC.api('/api/seuils/defaut', { method: 'POST' })));

// ---------- Journal ----------

let pageJournal = 1;
let minuterie;

async function chargerJournal() {
    const recherche = document.getElementById('recherche-journal').value.trim();
    const corps = document.getElementById('corps-journal');
    try {
        const j = await FC.api(`/api/journal?${new URLSearchParams({ page: pageJournal, recherche })}`);
        corps.innerHTML = j.entrees.length ? j.entrees.map(x => `
            <tr>
                <td class="text-nowrap">${FC.formaterDate(x.date_action)}</td>
                <td>${x.nom ? e(x.nom) : '<span class="text-muted">—</span>'}</td>
                <td>${e(x.action)}</td>
                <td class="text-muted small">${e(x.adresse_ip || '')}</td>
            </tr>`).join('')
            : '<tr><td colspan="4" class="text-center text-muted py-3">Aucune action trouvée.</td></tr>';
        document.getElementById('compteur-journal').textContent = `${FC.nombre(j.pagination.total, 0)} action(s)`;
        FC.pagination(document.getElementById('pagination-journal'), j.pagination, p => { pageJournal = p; chargerJournal(); });
    } catch (erreur) {
        corps.innerHTML = `<tr><td colspan="4" class="text-center text-danger py-3">${e(erreur.message)}</td></tr>`;
    }
}

document.getElementById('recherche-journal').addEventListener('input', () => {
    clearTimeout(minuterie);
    minuterie = setTimeout(() => { pageJournal = 1; chargerJournal(); }, 300);
});

// ---------- Démarrage ----------

FC.pret.then(() => {
    chargerSeuils();
    chargerJournal();
});
