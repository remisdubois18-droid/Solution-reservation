// Calcul anti-robot du navigateur (core/static/resco/js/antirobot.js), dans Chromium.
//
// Ne demande AUCUN serveur : la page d'essai, le script et les défis sont simulés par Playwright ; chaque défi est
// fabriqué ici (SHA-256 de Node) et chaque réponse du navigateur y est revérifiée. Vérifie :
// - le calcul par lots donne la bonne réponse, sur une adresse non chiffrée (sans crypto.subtle) comme sur une
//   adresse sûre (empreinte comparée à celle du navigateur), sel court ou long (plusieurs blocs SHA-256) ;
// - la solution de repli (empreintes du navigateur par lots) fonctionne ;
// - un formulaire resté ouvert plus de 15 minutes redemande un défi avant l'envoi : la famille n'a pas à confirmer
//   deux fois (le serveur refuse un défi de plus de 20 minutes) ; avant 15 minutes, rien n'est redemandé ;
// - au retour sur l'onglet après une longue pause, le nouveau défi est demandé tout de suite.
//
// Utilisation : node e2e/antirobot.cjs (sortie 0 si tout va bien). Lancé aussi par core/tests/test_antirobot_js.py
// quand Node et Playwright sont installés.
const path = require('path');
const fs = require('fs');
const crypto = require('crypto');
const { chromium } = require('playwright');

const SCRIPT = fs.readFileSync(path.resolve(__dirname, '../core/static/resco/js/antirobot.js'), 'utf8');

const problems = [];
const ok = (message) => console.log('  ok  ' + message);
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const expect = (condition, message) => (condition ? ok(message) : bad(message));

const sha256 = (text) => crypto.createHash('sha256').update(text, 'utf8').digest('hex');

function challenge(options = {}) {
  const salt = options.salt || `${crypto.randomBytes(12).toString('hex')}?expires=${Math.floor(Date.now() / 1000) + 1200}`;
  const maxnumber = options.maxnumber || 50000;
  const number = options.number !== undefined ? options.number : crypto.randomInt(maxnumber + 1);
  return { algorithm: 'SHA-256', challenge: sha256(salt + number), maxnumber, salt, signature: 'sig-' + crypto.randomBytes(4).toString('hex'), number };
}

function decode(payload) {
  return JSON.parse(Buffer.from(payload, 'base64').toString('utf8'));
}

function isValid(payload, issued) {
  try {
    const data = decode(payload);
    const known = issued.find((c) => c.challenge === data.challenge);
    return Boolean(known) && data.signature === known.signature && data.salt === known.salt
      && sha256(data.salt + data.number) === data.challenge;
  } catch (error) {
    return false;
  }
}

const PAGE = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Essai</title></head><body><main>
<form method="post" action="/reserver">
<input type="hidden" name="antirobot" value="" data-antirobot="/anti-robot/defi">
<label for="nom">Nom</label><input id="nom" name="nom" value="Dupont">
<p data-antirobot-status role="status"></p>
<button type="submit">Confirmer la réservation</button></form></main>
<script src="/static/resco/js/antirobot.js"></script></body></html>`;

async function open(browser, origin, nextChallenge) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'fr-FR' });
  const tab = await context.newPage();
  // Horloge de la page décalable à la demande (les minuteurs restent réels).
  await tab.addInitScript(() => {
    const realNow = Date.now;
    window.__decalage = 0;
    Date.now = () => realNow() + window.__decalage;
  });
  const state = { issued: [], posted: [] };
  tab.on('pageerror', (error) => bad('erreur JavaScript : ' + error.message));
  await tab.route(origin + '/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/static/resco/js/antirobot.js') {
      return route.fulfill({ status: 200, contentType: 'application/javascript', body: SCRIPT });
    }
    if (url.pathname === '/formulaire') return route.fulfill({ status: 200, contentType: 'text/html', body: PAGE });
    if (url.pathname === '/anti-robot/defi') {
      const issued = nextChallenge();
      state.issued.push(issued);
      const { number, ...visible } = issued;  // le nombre cherché n'est jamais envoyé au navigateur
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(visible) });
    }
    if (url.pathname === '/reserver') {
      state.posted.push(new URLSearchParams(route.request().postData() || '').get('antirobot'));
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><title>Merci</title><h1>Merci</h1>' });
    }
    return route.fulfill({ status: 404, body: 'Introuvable' });
  });
  await tab.goto(origin + '/formulaire');
  return { context, tab, state };
}

async function solved(tab, timeout = 30000) {
  await tab.waitForFunction(() => document.querySelector('input[name="antirobot"]').value, null, { timeout });
  return tab.$eval('input[name="antirobot"]', (input) => input.value);
}

async function submitAndWait(tab) {
  await Promise.all([tab.waitForURL('**/reserver', { timeout: 30000 }), tab.click('button[type="submit"]')]);
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [label, origin] of [['adresse non chiffrée', 'http://resco.test'], ['adresse sûre', 'http://localhost:8799']]) {
      console.log(`1. Calcul juste (${label})`);
      const cases = [
        challenge({ number: 0 }),
        challenge({ number: 49999 }),
        challenge(),
        // Sel long : plus de 55 octets, l'empreinte porte sur deux blocs.
        challenge({ salt: 'a'.repeat(70) + '?expires=' + (Math.floor(Date.now() / 1000) + 1200) }),
      ];
      for (const issued of cases) {
        const { context, tab, state } = await open(browser, origin, () => issued);
        const payload = await solved(tab);
        expect(isValid(payload, state.issued) && decode(payload).number === issued.number,
          `nombre ${issued.number} retrouvé (sel de ${issued.salt.length} caractères)`);
        await context.close();
      }
    }

    console.log('2. Solution de repli : empreintes du navigateur par lots');
    {
      const issued = challenge({ salt: 'défi-é?expires=' + (Math.floor(Date.now() / 1000) + 1200), number: 777 });
      const { context, tab, state } = await open(browser, 'http://localhost:8799', () => issued);
      const payload = await solved(tab);
      expect(isValid(payload, state.issued) && decode(payload).number === 777, 'sel non ASCII : nombre retrouvé');
      await context.close();
    }

    console.log('3. Envoi rapide : aucun nouveau défi');
    {
      const { context, tab, state } = await open(browser, 'http://localhost:8799', () => challenge());
      await solved(tab);
      await tab.evaluate(() => { window.__decalage = 14 * 60 * 1000; });
      await submitAndWait(tab);
      expect(state.issued.length === 1, `un seul défi demandé (${state.issued.length})`);
      expect(state.posted.length === 1 && isValid(state.posted[0], state.issued), 'preuve envoyée valable');
      await context.close();
    }

    console.log('4. Formulaire ouvert plus de 15 minutes : nouveau défi avant l\'envoi, un seul clic');
    {
      const { context, tab, state } = await open(browser, 'http://localhost:8799', () => challenge());
      const first = await solved(tab);
      await tab.evaluate(() => { window.__decalage = 16 * 60 * 1000; });
      await submitAndWait(tab);
      expect(state.issued.length === 2, `un second défi a été demandé (${state.issued.length})`);
      expect(state.posted.length === 1, 'le formulaire est parti une seule fois, sans second clic');
      const sent = state.posted[0];
      expect(isValid(sent, state.issued) && decode(sent).challenge === state.issued[1].challenge && sent !== first,
        'la preuve envoyée est celle du nouveau défi');
      await context.close();
    }

    console.log('5. Retour sur l\'onglet après une longue pause : nouveau défi tout de suite');
    {
      const { context, tab, state } = await open(browser, 'http://localhost:8799', () => challenge());
      await solved(tab);
      await tab.evaluate(() => {
        window.__decalage = 30 * 60 * 1000;
        document.dispatchEvent(new Event('visibilitychange'));
      });
      await tab.waitForFunction(() => document.querySelector('input[name="antirobot"]').value === '', null, { timeout: 5000 })
        .catch(() => {});
      const renewed = await solved(tab);
      expect(state.issued.length === 2 && decode(renewed).challenge === state.issued[1].challenge,
        'le champ porte la preuve du nouveau défi');
      await submitAndWait(tab);
      expect(state.issued.length === 2 && state.posted.length === 1, 'envoi direct, sans troisième défi');
      await context.close();
    }

    console.log('6. Défi momentanément indisponible : nouvel essai à l\'envoi');
    {
      let calls = 0;
      const { context, tab, state } = await open(browser, 'http://localhost:8799', () => challenge());
      await solved(tab);
      await tab.route('http://localhost:8799/anti-robot/defi', async (route) => {
        calls += 1;
        if (calls === 1) return route.fulfill({ status: 502, body: 'Erreur' });
        const issued = challenge();
        state.issued.push(issued);
        const { number, ...visible } = issued;
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(visible) });
      });
      await tab.evaluate(() => { window.__decalage = 16 * 60 * 1000; });
      await submitAndWait(tab);
      expect(state.posted.length === 1 && isValid(state.posted[0], state.issued), 'la réservation part après un nouvel essai');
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
})();
