/*
 * Fichier    : static/js/login.js
 * Codeur     : Youssef Bahloul
 * Module     : Sécurité et connexion
 * Rôle       : Envoi du formulaire de connexion à /api/auth/connexion et redirection
 * Dépend de  : app/routes/auth.py
 * Utilisé par: static/login.html
 */

/*
 * Page login.html, la seule accessible sans être connecté (<body data-public>).
 * POST /api/auth/connexion, puis redirection vers le tableau de bord, ou vers la page
 * demandée avant la connexion (login.html?suite=/lignes.html).
 */

const form = document.getElementById('formulaire');
const bouton = document.getElementById('connexion');

function destination() {
    // Seulement une page de ce site, jamais une adresse extérieure
    const suite = FC.parametre('suite');
    return suite && /^\/[a-z_]+\.html(\?\S*)?$/i.test(suite) ? suite : '/dashboard.html';
}

// Déjà connecté : inutile de rester ici
fetch('/api/auth/moi', { credentials: 'same-origin' })
    .then(r => { if (r.ok) window.location.replace(destination()); })
    .catch(() => {});

FC.afficherFlashs();

document.getElementById('voir').addEventListener('click', () => {
    const champ = form.mot_de_passe;
    const visible = champ.type === 'text';
    champ.type = visible ? 'password' : 'text';
    document.querySelector('#voir i').className = visible ? 'bi bi-eye' : 'bi bi-eye-slash';
});

form.addEventListener('submit', async event => {
    event.preventDefault();
    document.getElementById('flashs').innerHTML = '';
    if (!FC.formulaireValide(form)) return;

    bouton.disabled = true;
    document.getElementById('attente').classList.remove('d-none');
    try {
        await FC.api('/api/auth/connexion', {
            method: 'POST',
            body: { email: form.email.value.trim(), mot_de_passe: form.mot_de_passe.value },
        });
        window.location.replace(destination());
    } catch (erreur) {
        FC.afficherMessage('danger', erreur.message);
        form.mot_de_passe.value = '';
        form.classList.remove('was-validated');
        form.mot_de_passe.focus();
        bouton.disabled = false;
        document.getElementById('attente').classList.add('d-none');
    }
});
