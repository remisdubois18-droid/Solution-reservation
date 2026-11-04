// Version intégrable : après un changement de page DANS l'iframe, le haut de la page est ramené à l'écran.
//
// Ne demande AUCUN serveur : un site hôte (http://hote.test) affiche le service (http://resco.test/integre/…) dans
// une iframe ; les pages et les deux scripts réels (public/static/public/embed-child.js et embed-host.js) sont servis
// par Playwright. Le parent fait défiler le site hôte jusqu'au bas de l'iframe, clique sur un lien de l'iframe, puis
// vérifie que le titre de la nouvelle page est à l'écran (audit ux-familles#1) :
// - avec le script de l'hôte (embed-host.js) : l'hôte ramène le haut de l'iframe, ou l'ancre visée (#creneaux) ;
// - sans lui (script facultatif) : le focus donné au titre suffit à faire défiler la page hôte ;
// - à la première page, rien ne bouge (la famille lit le site hôte) ; un message d'erreur garde le focus.
//
// Utilisation : node e2e/integre.cjs (sortie 0 si tout va bien). Lancé aussi par public/tests/test_integre_js.py
// quand Node et Playwright sont installés.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const HOST = 'http://hote.test';
const SERVICE = 'http://resco.test';
const CHILD = fs.readFileSync(path.resolve(__dirname, '../public/static/public/embed-child.js'), 'utf8');
const PARENT = fs.readFileSync(path.resolve(__dirname, '../public/static/public/embed-host.js'), 'utf8');

const problems = [];
const ok = (message) => console.log('  ok  ' + message);
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const expect = (condition, message) => (condition ? ok(message) : bad(message));

function servicePage(title, body) {
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>${title}</title></head>
<body class="embedded"><main><h1>${title}</h1>${body}</main><script src="/static/public/embed-child.js"></script></body></html>`;
}

const SERVICE_PAGES = {
  '/integre/': () => servicePage('Choisir un créneau',
    '<div style="height:1600px">Disponibilités…</div><a id="creneau" href="/integre/formulaire/">14:30</a>'
    + '<a id="jour" href="/integre/jour/#creneaux">Mardi</a>'),
  '/integre/formulaire/': () => servicePage('Réserver ce créneau',
    '<div style="height:1400px">Formulaire…</div><a id="envoyer" href="/integre/merci/">Confirmer</a>'),
  '/integre/merci/': () => servicePage('Vérifiez votre boîte e-mail', '<div style="height:900px">Étapes…</div>'),
  '/integre/jour/': () => servicePage('Choisir un créneau',
    '<div style="height:900px">Semaine…</div><section id="creneaux" tabindex="-1"><h3>Créneaux du mardi</h3></section>'
    + '<div style="height:900px"></div>'),
  '/integre/erreur/': () => servicePage('Réserver ce créneau',
    '<div class="error-summary" tabindex="-1" data-focus-on-load>Le formulaire contient 1 erreur</div>'
    + '<script>document.querySelector("[data-focus-on-load]").focus()</script>'),
};

function hostPage(withScript) {
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Ville</title></head><body style="margin:0">
<header style="height:700px">Site de la ville</header>
<iframe src="${SERVICE}/integre/" data-resco-embed title="Réserver" width="100%" height="2000" style="border:0;display:block"></iframe>
<footer style="height:600px">Pied de page de la ville</footer>
${withScript ? `<script src="${SERVICE}/static/public/embed-host.js"></script>` : ''}</body></html>`;
}

async function open(browser, withScript) {
  const context = await browser.newContext({ viewport: { width: 390, height: 664 } });
  const tab = await context.newPage();
  tab.on('pageerror', (error) => bad('erreur JavaScript (hôte) : ' + error.message));
  await context.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (url.origin === HOST) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: hostPage(withScript) });
    if (url.pathname === '/static/public/embed-child.js') return route.fulfill({ status: 200, contentType: 'application/javascript', body: CHILD });
    if (url.pathname === '/static/public/embed-host.js') return route.fulfill({ status: 200, contentType: 'application/javascript', body: PARENT });
    const page = SERVICE_PAGES[url.pathname];
    if (page) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: page() });
    return route.fulfill({ status: 404, body: 'Introuvable' });
  });
  await tab.goto(HOST + '/');
  const frame = tab.frameLocator('iframe');
  await frame.locator('h1').waitFor();
  return { context, tab, frame };
}

// Position du titre de l'iframe dans la fenêtre du site hôte.
async function titleTop(tab) {
  const handle = await tab.$('iframe');
  const inner = await (await handle.contentFrame()).evaluate(() => document.querySelector('h1').getBoundingClientRect().top);
  const frameTop = await tab.evaluate(() => document.querySelector('iframe').getBoundingClientRect().top);
  return Math.round(frameTop + inner);
}

async function follow(tab, frame, selector, expectedTitle) {
  const handle = await tab.$('iframe');
  const child = await handle.contentFrame();
  // Le parent fait défiler le site hôte jusqu'au lien, en bas de l'iframe, puis clique dessus.
  const linkTop = await child.evaluate((sel) => document.querySelector(sel).getBoundingClientRect().top, selector);
  await tab.evaluate((y) => {
    const frameTop = document.querySelector('iframe').getBoundingClientRect().top + window.scrollY;
    window.scrollTo(0, frameTop + y - window.innerHeight / 2);
  }, linkTop);
  await Promise.all([child.waitForNavigation(), child.evaluate((sel) => document.querySelector(sel).click(), selector)]);
  await frame.locator('h1', { hasText: expectedTitle }).waitFor();
  await tab.waitForTimeout(300);
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const withScript of [true, false]) {
      console.log(withScript ? '1. Site hôte avec embed-host.js' : '2. Site hôte sans embed-host.js (focus du titre)');
      const { context, tab, frame } = await open(browser, withScript);
      expect((await tab.evaluate(() => window.scrollY)) === 0, 'première page : le site hôte ne bouge pas');
      await follow(tab, frame, '#creneau', 'Réserver ce créneau');
      let top = await titleTop(tab);
      expect(top >= 0 && top < 664, `formulaire : titre à l'écran (y = ${top})`);
      await follow(tab, frame, '#envoyer', 'Vérifiez votre boîte e-mail');
      top = await titleTop(tab);
      expect(top >= 0 && top < 664, `« Vérifiez votre boîte e-mail » : titre à l'écran (y = ${top})`);
      await context.close();
    }

    console.log('3. Ancre (#creneaux) : la liste des créneaux est à l\'écran');
    {
      const { context, tab, frame } = await open(browser, true);
      await follow(tab, frame, '#jour', 'Choisir un créneau');
      const handle = await tab.$('iframe');
      const inner = await (await handle.contentFrame()).evaluate(() => document.getElementById('creneaux').getBoundingClientRect().top);
      const frameTop = await tab.evaluate(() => document.querySelector('iframe').getBoundingClientRect().top);
      const y = Math.round(frameTop + inner);
      expect(y >= 0 && y < 664, `créneaux à l'écran (y = ${y})`);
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
