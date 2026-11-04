// Avertissement avant la déconnexion pour inactivité (core/static/resco/js/session.js), dans Chromium.
//
// Ne demande AUCUN serveur : la page d'essai, le script et les réponses du serveur (temps restant, prolongation,
// page de connexion) sont simulés par Playwright, et l'horloge de la page est avancée à la demande. Vérifie :
// - une panne passagère (502, réseau coupé) ne déclare pas la session expirée : nouvel essai, fenêtre gardée ;
// - « Rester connecté(e) » en échec : la fenêtre reste, avec un mot d'explication, et un second clic réussit ;
// - une redirection vers la connexion affiche bien « Votre session a expiré » ;
// - « Me reconnecter » alors que la session vivait encore : la saisie est remise dans le formulaire ;
// - après une vraie reconnexion (autre connexion), la saisie est remise ; après un envoi réussi, rien n'est remis.
//
// Utilisation : node e2e/session.cjs (sortie 0 si tout va bien). Lancé aussi par core/tests/test_session_js.py
// quand Node et Playwright sont installés.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const ORIGIN = 'http://resco.test';
const SCRIPT = fs.readFileSync(path.resolve(__dirname, '../core/static/resco/js/session.js'), 'utf8');
const TEXT = "Brouillon : l'équipe de Saint-Éloi — à relire avant jeudi.";

const problems = [];
const ok = (message) => console.log('  ok  ' + message);
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const expect = (condition, message) => (condition ? ok(message) : bad(message));

function page(loginAt) {
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Essai</title></head><body>
<div id="notifications"></div>
<main><form method="post" action="/gestion/enregistrer">
<label for="texte">Texte</label><textarea id="texte" name="texte"></textarea>
<button type="submit">Enregistrer</button></form></main>
<div id="session-timer" hidden data-user="7" data-login-at="${loginAt}" data-idle-left="1800" data-max-left="28800"
 data-status-url="/gestion/session/etat" data-extend-url="/gestion/session/prolonger"
 data-login-url="/gestion/connexion" data-csrf="jeton"></div>
<script src="/static/resco/js/session.js"></script>
</body></html>`;
}

// État simulé du serveur, modifié par chaque scénario.
function server() {
  return {
    loginAt: 1000,
    status: { kind: 'json', idle: 1800, max: 28800 },
    extend: { kind: 'json', idle: 1800, max: 28800 },
    loginRedirect: '/gestion/page',
    statusCalls: 0,
  };
}

async function respond(route, behaviour) {
  if (behaviour.kind === 'abort') return route.abort('internetdisconnected');
  if (behaviour.kind === 'status') return route.fulfill({ status: behaviour.code, body: 'Erreur' });
  if (behaviour.kind === 'redirect') {
    return route.fulfill({ status: 302, headers: { Location: ORIGIN + '/gestion/connexion?suite=/gestion/page' } });
  }
  return route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ controlled: true, idle_left: behaviour.idle, max_left: behaviour.max }),
  });
}

async function open(browser) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'fr-FR' });
  const tab = await context.newPage();
  const state = server();
  tab.on('pageerror', (error) => bad('erreur JavaScript : ' + error.message));
  await tab.route(ORIGIN + '/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/static/resco/js/session.js') {
      return route.fulfill({ status: 200, contentType: 'application/javascript', body: SCRIPT });
    }
    if (url.pathname === '/gestion/page') {
      return route.fulfill({ status: 200, contentType: 'text/html', body: page(state.loginAt) });
    }
    if (url.pathname === '/gestion/session/etat') {
      state.statusCalls += 1;
      return respond(route, state.status);
    }
    if (url.pathname === '/gestion/session/prolonger') return respond(route, state.extend);
    if (url.pathname === '/gestion/connexion') {
      // Session encore valable : la page de connexion renvoie aussitôt vers la page demandée (une redirection 302
      // simulée n'est pas suivie par Playwright vers une adresse elle-même simulée : actualisation immédiate).
      return route.fulfill({
        status: 200,
        contentType: 'text/html',
        body: `<!doctype html><meta http-equiv="refresh" content="0;url=${state.loginRedirect}"><title>Connexion</title>`,
      });
    }
    return route.fulfill({ status: 404, body: 'Introuvable' });
  });
  await tab.clock.install({ time: new Date('2026-11-04T10:00:00+01:00') });
  await tab.goto(ORIGIN + '/gestion/page');
  await tab.fill('#texte', TEXT);
  return { context, tab, state };
}

async function dialogText(tab) {
  const dialog = await tab.$('dialog.session-dialog');
  return dialog ? (await dialog.innerText()).replace(/\s+/g, ' ') : '';
}

async function settle(tab, ms = 300) {
  await tab.waitForTimeout(ms);  // réponses simulées et promesses : temps réel, l'horloge de la page est arrêtée
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log('1. Panne passagère pendant la consultation du temps restant');
    {
      const { context, tab, state } = await open(browser);
      state.status = { kind: 'status', code: 502 };
      await tab.clock.fastForward((1800 - 120) * 1000);
      await settle(tab);
      expect((await dialogText(tab)) === '', 'aucune fenêtre « session expirée » sur une réponse 502');
      state.status = { kind: 'abort' };
      await tab.clock.fastForward(10 * 1000);
      await settle(tab);
      expect(!(await dialogText(tab)).includes('expiré'), 'aucune fenêtre « session expirée » sur un réseau coupé');
      expect(state.statusCalls >= 2, 'nouvel essai automatique');
      state.status = { kind: 'json', idle: 90, max: 20000 };
      await tab.clock.fastForward(20 * 1000);
      await settle(tab);
      expect((await dialogText(tab)).includes('va bientôt expirer'), 'serveur revenu : avertissement normal');
      // Le serveur retombe en panne à l'échéance : la fenêtre reste, avec un mot d'explication.
      state.status = { kind: 'status', code: 503 };
      await tab.clock.fastForward(95 * 1000);
      await settle(tab);
      const text = await dialogText(tab);
      expect(text.includes('va bientôt expirer') && text.includes('ne répond pas'), 'fenêtre gardée, panne expliquée');
      expect(!text.includes('a expiré'), 'toujours pas de « session expirée » sans réponse du serveur');
      // Le serveur répond enfin : la session a bien expiré (redirection vers la connexion).
      state.status = { kind: 'redirect' };
      await tab.clock.fastForward(60 * 1000);
      await settle(tab);
      expect((await dialogText(tab)).includes('Votre session a expiré'), 'redirection : fenêtre « session expirée »');
      await context.close();
    }

    console.log('2. « Rester connecté(e) » en échec');
    {
      const { context, tab, state } = await open(browser);
      state.status = { kind: 'json', idle: 100, max: 20000 };
      await tab.clock.fastForward((1800 - 120) * 1000);
      await settle(tab);
      expect((await dialogText(tab)).includes('Rester connecté(e)'), 'avertissement affiché');
      state.extend = { kind: 'abort' };
      await tab.click('dialog.session-dialog button');
      await settle(tab);
      let text = await dialogText(tab);
      expect(text.includes("n'a pas répondu") && !text.includes('a expiré'), 'fenêtre gardée, nouvel essai proposé');
      state.extend = { kind: 'status', code: 502 };
      await tab.click('dialog.session-dialog button');
      await settle(tab);
      text = await dialogText(tab);
      expect(text.includes("n'a pas répondu") && !text.includes('a expiré'), 'réponse 502 : même chose');
      state.extend = { kind: 'json', idle: 1800, max: 20000 };
      await tab.click('dialog.session-dialog button');
      await settle(tab);
      expect((await dialogText(tab)) === '', 'second essai réussi : fenêtre fermée');
      expect((await tab.inputValue('#texte')) === TEXT, 'saisie intacte');
      await context.close();
    }

    console.log('3. « Me reconnecter » alors que la session vivait encore');
    {
      const { context, tab, state } = await open(browser);
      state.status = { kind: 'redirect' };
      await tab.clock.fastForward((1800 - 120) * 1000);
      await settle(tab);
      expect((await dialogText(tab)).includes('Votre session a expiré'), 'fenêtre « session expirée »');
      await Promise.all([tab.waitForURL(ORIGIN + '/gestion/page'), tab.click('dialog.session-dialog button')]);
      await settle(tab);
      expect((await tab.inputValue('#texte')) === TEXT, 'même connexion : saisie remise dans le formulaire');
      expect((await tab.innerText('#notifications')).includes('a été remise'), 'message « saisie remise »');
      const left = await tab.evaluate(() => sessionStorage.getItem('resco-brouillon'));
      expect(left === null, 'brouillon effacé une fois remis');
      await context.close();
    }

    console.log('4. Vraie reconnexion, puis envoi réussi');
    {
      const { context, tab, state } = await open(browser);
      state.status = { kind: 'redirect' };
      await tab.clock.fastForward((1800 - 120) * 1000);
      await settle(tab);
      state.loginAt = 2000;  // nouvelle connexion
      await Promise.all([tab.waitForURL(ORIGIN + '/gestion/page'), tab.click('dialog.session-dialog button')]);
      await settle(tab);
      expect((await tab.inputValue('#texte')) === TEXT, 'nouvelle connexion : saisie remise');
      // Brouillon gardé par un envoi après l'échéance, dans une session qui vivait encore : l'envoi a abouti, rien
      // n'est remis à la page suivante.
      await tab.evaluate((loginAt) => sessionStorage.setItem('resco-brouillon', JSON.stringify({
        path: '/gestion/page', user: '7', login: String(loginAt), at: Date.now(), manual: false,
        forms: [{ index: 0, action: '/gestion/enregistrer', fields: [{ n: 'texte', v: 'ancien' }] }],
      })), state.loginAt);
      await tab.goto(ORIGIN + '/gestion/page');
      await settle(tab);
      expect((await tab.inputValue('#texte')) === '', 'envoi réussi dans la même session : rien de remis');
      await context.close();
    }
  } finally {
    await browser.close();
  }
  if (problems.length) {
    console.log(`\n${problems.length} problème(s).`);
    process.exit(1);
  }
  console.log('\nTout est conforme.');
})().catch((error) => {
  console.error(error);
  process.exit(2);
});
