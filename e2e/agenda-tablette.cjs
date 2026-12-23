// Agenda des agents sur une tablette de 10 pouces, dans Chromium : barre de l'agenda, menus « Ajouter ou modifier » et
// « Plus d'actions », grille à l'écran, jours cachés signalés, fenêtre de rappels repliable, liste de la cloche, toucher
// et clavier.
//
// Constats corrigés (audit du 27 novembre 2026, point 5) : en 1280 × 800, aucune partie de la grille n'était
// visible à l'arrivée ; samedi et dimanche étaient coupés sans le dire ; en 800 × 1280, pas de grille ni de choix
// Semaine / Liste ; la fenêtre de rappels (384 × 471 px) cachait « Nouveau rendez-vous », les filtres et
// Semaine / Liste, et la liste de la cloche s'ouvrait par-dessus ; rappels rangés par heure d'alerte.
//
// Le scénario échoue si, en 1280 × 800 et 800 × 1280 au doigt (et en 1280 × 900 à la souris, 390 × 844 au doigt pour
// la non-régression) :
// - les commandes principales (semaine précédente / suivante, aujourd'hui, « Nouveau rendez-vous » quand l'agent peut
//   en créer, date, professeur quand il y a un choix, Semaine / Liste) tiennent sur plus de deux lignes, ou font moins
//   de 44 px ; la page défile de côté ;
// - le haut de la grille n'est pas à l'écran à l'arrivée, ou son cadre dépasse le bas de l'écran (tablette) ;
// - une semaine plus large que l'écran ne nomme pas les jours cachés (« Voir samedi et dimanche → ») ;
// - « Ajouter ou modifier » ou « Plus d'actions » n'est pas un bouton à menu accessible (aria-expanded, Entrée,
//   flèches, Début / Fin, Échap qui rend le focus, Tab ou un appui à côté qui referme), ou ses liens ne sont pas
//   visibles sans script ; un menu ouvert sort de l'écran ou a des liens de moins de 44 px ; « Ajouter ou modifier »
//   n'a pas ses deux groupes (Ajouter : un rendez-vous, des créneaux ponctuels, des créneaux prioritaires, une
//   fermeture, un créneau personnel, des horaires habituels, et un professeur pour qui peut en ajouter ; Modifier : les horaires habituels, les créneaux
//   ponctuels et prioritaires, les fermetures, la durée, les catégories) pour qui gère l'agenda, ou apparaît pour un
//   lecteur ; « Plus d'actions » garde autre chose qu'Imprimer la liste, Afficher / Masquer les annulations,
//   Actualiser, Personnaliser mon agenda ; ouvrir un menu ne referme pas l'autre ;
// - la fenêtre de rappels couvre la barre de l'agenda, dépasse la moitié de l'écran, a des boutons de moins de
//   44 × 44 px, ne se replie pas en pastille (au doigt, gardée repliée d'une page à l'autre), ou se superpose à la
//   liste de la cloche ; Échap ne la replie pas en rendant le focus à l'élément d'origine ; « Ignorer » et
//   « Rappeler dans » n'envoient pas leur demande (jeton CSRF) ; la liste n'est pas relue avec X-Resco-Automatique ;
//   les rappels ne sont pas rangés par heure de l'élément ; la liste « Plus d'actions », ouverte alors que la fenêtre
//   est dépliée, a un lien caché ou impossible à toucher (elementFromPoint), ou la fenêtre ne se replie pas le temps
//   qu'elle est ouverte (et ne se déplie pas ensuite), ou Échap, Tab et le focus ne se comportent plus comme avant ;
// - axe-core trouve une violation (WCAG 2.2 AA et bonnes pratiques) ; une erreur JavaScript ou une violation de la
//   politique de sécurité du contenu apparaît ;
// - (relecture de la version candidate 0.7.0-rc2) la barre prend plus de deux lignes de commandes sur une tablette de
//   10,9 pouces en portrait (820 × 1180 au doigt) ou dans une fenêtre de 900 × 800 ; dans l'agenda d'un professeur
//   qui reçoit en créneaux de 15 minutes, le nom de l'élève d'un rendez-vous de 15 minutes n'est pas entier dans sa
//   case ; au doigt, la case ou les créneaux libres font moins de 44 px de haut ; à la souris (case compacte de
//   l'échelle normale), les créneaux libres font moins de 24 px ou la case ne s'agrandit pas au focus clavier ;
// - (choix du propriétaire du 1er décembre 2026) le même agenda, pour un agent qui a choisi la hauteur « Normale, sans
//   agrandissement », n'est pas dessiné à l'échelle normale (une classe agenda-scale-*, autre chose que 2,4 px par
//   minute, des cases de 15 minutes qui ne font pas 36 px), ou ses cases de 15 minutes se chevauchent ou sortent de
//   la colonne de leur jour.
//
// Utilisation : node e2e/agenda-tablette.cjs <dossier>
//   Le dossier vient de staff/tests/test_agenda_tablette_js.py : pages de l'agenda rendues par Django (*.html, heure
//   figée), réponses de la liste des rappels (<page>.rappels.json) et en-tête CSP (csp.txt). Les feuilles de style et
//   les scripts sont lus dans le dépôt ; aucun serveur n'est lancé. E2E_CHROMIUM : navigateur déjà installé.
// Sortie 0 si tout va bien, 1 sinon, 2 si Chromium manque.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const REPO = path.resolve(__dirname, '..');
const ORIGIN = 'http://resco.test';
const MODULES = ['core', 'public', 'personal', 'staff', 'accounts', 'administration', 'reports', 'notifications'];
const AXE = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const problems = [];
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const ok = (message) => console.log('  ok  ' + message);
const check = (where, condition, message, detail) => {
  if (condition) ok(message);
  else bad(`${where} — ${message}${detail !== undefined ? ' : ' + JSON.stringify(detail) : ''}`);
};

// Les deux boutons à menu de la barre (staff/agenda.js) : le bouton est créé par le script, relié à sa liste.
const MORE = { name: 'Plus d\'actions', listId: 'agenda-autres-actions' };
const EDIT = { name: 'Ajouter ou modifier', listId: 'agenda-ajouter-modifier' };
const MORE_ENTRIES = ['Imprimer la liste', 'Afficher les annulations', 'Actualiser', 'Personnaliser mon agenda'];
const EDIT_ENTRIES = {
  Ajouter: ['Un rendez-vous', 'Des créneaux ponctuels', 'Des créneaux prioritaires', 'Une fermeture', 'Un créneau personnel', 'Des horaires habituels'],
  Modifier: ['Les horaires habituels', 'Les créneaux ponctuels et prioritaires', 'Les fermetures (rouvrir)', 'La durée des rendez-vous', 'Les catégories de l\'agenda'],
};
// « Un professeur » : à la fin du groupe Ajouter, seulement pour qui peut ajouter un professeur (fiches des professeurs
// et comptes en Modification : administrateur, et gestionnaire depuis la version 1.4.0). La page rendue le dit
// (« adds_teacher » dans attendu.json, staff/tests/test_agenda_tablette_js.py).
function editEntries(target) {
  return {
    Ajouter: [...EDIT_ENTRIES.Ajouter, ...(target.adds_teacher ? ['Un professeur'] : [])],
    Modifier: EDIT_ENTRIES.Modifier,
  };
}

const DEVICES = [
  { name: 'tablette paysage 1280×800 (doigt)', key: 'paysage', viewport: { width: 1280, height: 800 }, isMobile: true, hasTouch: true },
  { name: 'tablette portrait 800×1280 (doigt)', key: 'portrait', viewport: { width: 800, height: 1280 }, isMobile: true, hasTouch: true },
  { name: 'ordinateur 1280×900 (souris, clavier)', key: 'bureau', viewport: { width: 1280, height: 900 } },
  { name: 'téléphone 390×844 (doigt)', key: 'telephone', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  { name: 'tablette 10,9 pouces portrait 820×1180 (doigt)', key: 'portrait-820', viewport: { width: 820, height: 1180 }, isMobile: true, hasTouch: true },
  { name: 'fenêtre 900×800 (souris, clavier)', key: 'fenetre-900', viewport: { width: 900, height: 800 } },
];

function staticFile(pathname) {
  const rest = pathname.replace(/^\/static\//, '');
  if (rest.includes('..')) return null;
  for (const module of MODULES) {
    const file = path.join(REPO, module, 'static', rest);
    if (fs.existsSync(file)) return file;
  }
  return null;
}

// Sert la page rendue par Django, les fichiers statiques du dépôt et une liste de rappels qui suit les demandes.
async function serve(page, target, folder, log) {
  const csp = fs.readFileSync(path.join(folder, 'csp.txt'), 'utf8').trim();
  const jsonFile = path.join(folder, `${target.label}.rappels.json`);
  let data = fs.existsSync(jsonFile) ? JSON.parse(fs.readFileSync(jsonFile, 'utf8')) : null;
  await page.route(ORIGIN + '/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.startsWith('/static/')) {
      const file = staticFile(url.pathname);
      if (!file) return route.fulfill({ status: 404, body: '' });
      const type = file.endsWith('.css') ? 'text/css' : file.endsWith('.js') ? 'application/javascript' : 'image/svg+xml';
      return route.fulfill({ status: 200, contentType: type, body: fs.readFileSync(file) });
    }
    if (url.pathname.endsWith('.css')) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
    if (url.pathname === '/gestion/agenda/rappels.json') {
      log.reads.push(request.headers()['x-resco-automatique'] || '');
      const body = data || { now: Date.now(), sound: false, pending: 0, reminders: [] };
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    }
    if (url.pathname === '/gestion/rappels/action/' && request.method() === 'POST') {
      const form = new URLSearchParams(request.postData() || '');
      log.actions.push({ cle: form.get('cle'), action: form.get('action'), minutes: form.get('minutes'), csrf: request.headers()['x-csrftoken'] || '' });
      if (data) {
        data = JSON.parse(JSON.stringify(data));
        for (const item of data.reminders) {
          if (item.key !== form.get('cle')) continue;
          if (form.get('action') === 'reporter') { item.alert_at = data.now + Number(form.get('minutes')) * 60000; item.snoozed = true; }
          else item.done = true;
        }
      }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(data || {}) });
    }
    if (request.resourceType() === 'fetch' || request.resourceType() === 'xhr') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    }
    return route.fulfill({
      status: 200, contentType: 'text/html; charset=utf-8', headers: { 'Content-Security-Policy': csp }, body: target.body,
    });
  });
}

async function axe(page, where, label) {
  await page.evaluate(AXE);
  const violations = await page.evaluate(async () => {
    const result = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
    return result.violations.map((v) => `${v.id} : ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
  });
  check(where, violations.length === 0, `axe-core sans violation (${label})`, violations);
}

// Positions des commandes de la barre (null si absente, « caché » si non affichée).
function toolbarFacts() {
  const rect = (element) => {
    if (!element) return null;
    const r = element.getBoundingClientRect();
    if (!r.width && !r.height) return 'caché';
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) };
  };
  const bar = document.querySelector('.agenda-toolbar');
  // Téléphone : agenda.js déplace les boutons d'action sous la liste des jours (audit UTI-06).
  const actions = document.querySelector('[data-agenda-actions-slot]');
  const named = (text) => [...bar.querySelectorAll('a, button'), ...(actions ? actions.querySelectorAll('a, button') : [])].find((e) => e.textContent.replace(/\s+/g, ' ').trim() === text);
  const grid = document.querySelector('.agenda-scroll');
  const list = document.querySelector('.agenda-day-list');
  return {
    barre: rect(bar),
    commandes: {
      precedente: rect(bar.querySelector('a[aria-label="Semaine précédente"]')),
      suivante: rect(bar.querySelector('a[aria-label="Semaine suivante"]')),
      aujourdhui: rect(named("Aujourd'hui")),
      nouveau: rect(named('Nouveau rendez-vous')),
      date: rect(document.getElementById('id_semaine')),
      professeur: rect(document.getElementById('id_prof')),
      semaine: rect(bar.querySelector('.agenda-view-switch a:first-child')),
      liste: rect(bar.querySelector('.agenda-view-switch a:last-child')),
    },
    grille: rect(grid),
    liste: rect(list),
    defile_de_cote: grid ? grid.scrollWidth > grid.clientWidth + 1 : false,
    page_de_cote: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}

function lines(boxes) {
  const centers = boxes.filter((b) => b && typeof b === 'object').map((b) => b.y + b.h / 2).sort((a, b) => a - b);
  const result = [];
  for (const y of centers) if (!result.length || y - result[result.length - 1] > 30) result.push(y);
  return result.length;
}

function overlap(a, b) {
  return a && b && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

async function checkToolbar(page, where, device, expect) {
  const facts = await page.evaluate(toolbarFacts);
  const { commandes } = facts;
  check(where, facts.page_de_cote <= 0, 'la page ne défile pas de côté', facts.page_de_cote);
  check(where, (commandes.nouveau !== null) === expect.creates, `« Nouveau rendez-vous » ${expect.creates ? 'présent' : 'absent'}`);
  check(where, (commandes.professeur !== null) === expect.chooses, `liste « Professeur » ${expect.chooses ? 'présente' : 'absente'}`);
  const phone = device.key === 'telephone';
  const shown = Object.entries(commandes).filter(([name, box]) => box !== null && !(phone && (name === 'semaine' || name === 'liste')));
  check(where, shown.every(([, box]) => box !== 'caché'), 'commandes principales affichées', shown.filter(([, box]) => box === 'caché').map(([n]) => n));
  check(where, shown.every(([, box]) => box === 'caché' || box.h >= 44), 'commandes principales de 44 px de haut au moins', shown);
  if (!phone) {
    const count = lines(shown.map(([, box]) => box));
    check(where, count <= 2, `commandes principales sur ${count} ligne(s)`, count);
  } else {
    check(where, commandes.semaine === 'caché' && facts.liste !== 'caché', 'téléphone : la semaine en liste');
  }
  if (device.key === 'paysage' || device.key === 'portrait') {
    check(where, facts.grille && facts.grille !== 'caché', 'tablette : la grille de la semaine (choix Semaine / Liste gardé)');
    if (facts.grille && facts.grille !== 'caché') {
      check(where, facts.grille.y < device.viewport.height - 220, `haut de la grille à l'écran à l'arrivée (${facts.grille.y} px)`);
      check(where, facts.grille.y + facts.grille.h <= device.viewport.height, 'cadre de la grille entier à l\'écran', facts.grille);
    }
  }
  return facts;
}

async function checkHiddenDays(page, where) {
  const state = await page.evaluate(() => {
    const box = document.querySelector('.agenda-scroll');
    const buttons = [...document.querySelectorAll('.agenda-side-days')].map((b) => ({ hidden: b.hidden, text: b.textContent.replace(/\s+/g, ' ').trim() }));
    return { wide: !!box && box.offsetParent !== null && box.scrollWidth > box.clientWidth + 1, buttons };
  });
  if (!state.wide) {
    check(where, state.buttons.every((b) => b.hidden), 'semaine entière en largeur : aucun jour signalé');
    return;
  }
  const right = state.buttons.find((b) => !b.hidden && /→/.test(b.text));
  check(where, right && /Voir .*dimanche/.test(right.text), 'jours cachés à droite nommés', state.buttons);
  if (!right) return;
  await page.locator('.agenda-side-days:visible', { hasText: '→' }).click();
  await page.waitForTimeout(150);
  const after = await page.evaluate(() => {
    const box = document.querySelector('.agenda-scroll');
    const headings = [...box.querySelectorAll('.agenda-day-heading')];
    const last = headings[headings.length - 1].getBoundingClientRect();
    return {
      // Dernier jour à l'écran (à la barre de défilement près, quand elle prend de la place).
      last: Math.round(last.right - box.getBoundingClientRect().right),
      focus: document.activeElement === box,
      shown: [...document.querySelectorAll('.agenda-side-days')].filter((b) => !b.hidden).map((b) => b.textContent.replace(/\s+/g, ' ').trim()),
    };
  });
  check(where, after.last <= 2 && after.focus, 'le bouton mène aux derniers jours et donne le focus à la grille', after);
  check(where, after.shown.length === 1 && /←\s*Voir lundi/.test(after.shown[0]), 'puis seuls les jours cachés à gauche sont nommés', after.shown);
}

async function checkMenu(page, where, device, menu) {
  const toggle = page.locator(`button[aria-controls="${menu.listId}"]`);
  const list = page.locator(`#${menu.listId}`);
  const label = `« ${menu.name} »`;
  const focusOnToggle = () => page.evaluate((id) => document.activeElement.getAttribute('aria-controls') === id, menu.listId);
  check(where, (await toggle.count()) === 1 && (await toggle.innerText()).trim() === menu.name, `bouton ${label} relié à sa liste`);
  check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await list.isHidden(), `${label} : liste fermée à l'arrivée`);
  if (!device.hasTouch) {
    await toggle.focus();
    await page.keyboard.press('Enter');
    check(where, (await toggle.getAttribute('aria-expanded')) === 'true' && await list.isVisible(), `${label} : Entrée ouvre la liste`);
    await page.keyboard.press('Escape');
    check(where, (await toggle.getAttribute('aria-expanded')) === 'false', `${label} : Échap la ferme`);
    check(where, await focusOnToggle(), `${label} : Échap rend le focus au bouton`);
    await page.keyboard.press('ArrowDown');
    const inList = (id) => (document.activeElement.closest('#' + id) ? document.activeElement.textContent.replace(/\s+/g, ' ').trim() : '');
    const first = await page.evaluate(inList, menu.listId);
    check(where, !!first, `${label} : Flèche bas ouvre la liste et va au premier lien`, first);
    const text = () => page.evaluate(() => document.activeElement.textContent.replace(/\s+/g, ' ').trim());
    await page.keyboard.press('End');
    const last = await text();
    await page.keyboard.press('ArrowDown');
    const wrapped = await text();
    await page.keyboard.press('Home');
    const home = await text();
    check(where, last !== first && wrapped === first && home === first, `${label} : Fin, Flèche bas (retour au début) et Début`, { first, last, wrapped, home });
    await page.keyboard.press('ArrowUp');
    check(where, (await text()) === last, `${label} : Flèche haut depuis le premier va au dernier`);
    const count = await list.locator('a:visible, button:visible').count();
    for (let i = 0; i < count + 1; i++) await page.keyboard.press('Tab');
    check(where, (await toggle.getAttribute('aria-expanded')) === 'false', `${label} : Tab hors de la liste la referme`);
    await toggle.click();
    await checkMenuBox(page, where, device, menu, list);
    await axe(page, where, `${menu.name} ouvert`);
    await page.mouse.click(4, device.viewport.height - 4);
    check(where, (await toggle.getAttribute('aria-expanded')) === 'false', `${label} : un clic à côté referme la liste`);
  } else {
    await toggle.tap();
    check(where, await list.isVisible(), `${label} : un appui ouvre la liste`);
    await checkMenuBox(page, where, device, menu, list);
    await page.tap('h1');
    check(where, await list.isHidden(), `${label} : un appui à côté la referme`);
  }
}

// Menu ouvert : dans l'écran (largeur et hauteur ; s'il est long, il défile en lui-même), liens de 44 px, entrées
// attendues.
async function checkMenuBox(page, where, device, menu, list) {
  const label = `« ${menu.name} »`;
  const box = await list.boundingBox();
  check(where, box && box.x >= 0 && box.x + box.width <= device.viewport.width && box.y >= 0 && box.y + box.height <= device.viewport.height,
    `${label} : liste entière dans l'écran`, box);
  const sizes = await list.locator('a:visible, button:visible').evaluateAll((items) => items.map((e) => [Math.round(e.getBoundingClientRect().width), Math.round(e.getBoundingClientRect().height)]));
  check(where, sizes.length > 0 && sizes.every(([w, h]) => w >= 44 && h >= 44), `${label} : liens de 44 px au moins`, sizes);
  if (menu === MORE) {
    const names = await list.locator('a:visible, button:visible').evaluateAll((items) => items.map((e) => e.textContent.replace(/\s+/g, ' ').trim()));
    check(where, JSON.stringify(names) === JSON.stringify(MORE_ENTRIES), `${label} : seulement ${MORE_ENTRIES.join(', ')}`, names);
  } else {
    const groups = await list.locator('.agenda-edit-group').evaluateAll((items) => items.map((g) => ({
      title: g.querySelector('.agenda-edit-title').textContent.trim(),
      names: [...g.querySelectorAll('.agenda-edit-name')].map((e) => e.textContent.trim()),
      hints: [...g.querySelectorAll('.agenda-edit-hint')].every((e) => e.textContent.trim().length > 0),
    })));
    const expected = Object.entries(menu.entries || EDIT_ENTRIES).map(([title, names]) => ({ title, names, hints: true }));
    check(where, JSON.stringify(groups) === JSON.stringify(expected), `${label} : groupes Ajouter et Modifier, chaque entrée avec sa phrase d'aide`, groups);
  }
}

// Rendez-vous de 15 minutes (créneaux de 15 minutes), hauteur « Normale » : le nom de l'élève est entier dans sa case.
// Au doigt, la semaine est agrandie : la case et les créneaux libres qui suivent font 44 px de haut au moins (cibles
// au doigt). À la souris, la semaine reste à l'échelle normale : la case est compacte (36 px), les créneaux libres
// font 24 px au moins, et la case s'agrandit au focus clavier pour montrer
// son détail (au survol, seule l'info-bulle : la case ne couvre pas la suivante).
async function checkShortCases(page, where, device, short) {
  const measure = (short) => {
    const cases = [...document.querySelectorAll('.agenda-grid-body .agenda-event')];
    const booking = cases.find((e) => (e.getAttribute('title') || '').startsWith(short.booking));
    if (!booking || !booking.getClientRects().length) return { missing: true };
    const box = booking.getBoundingClientRect();
    const name = [...booking.querySelectorAll('*')].find((e) => !e.children.length && e.textContent.trim() === short.name);
    const n = name && name.getBoundingClientRect();
    const free = short.free.map((time) => {
      const slot = cases.find((e) => e.classList.contains('agenda-free-slot') && (e.getAttribute('title') || '').startsWith(time));
      return slot ? [time, Math.round(slot.getBoundingClientRect().height)] : [time, 0];
    });
    return {
      compact: booking.classList.contains('compact-event'),
      height: Math.round(box.height),
      name: n ? [Math.round(n.top - box.top), Math.round(n.bottom - box.top)] : null,
      whole: !!n && n.top >= box.top - 0.5 && n.bottom <= box.bottom + 0.5 && n.width > 0,
      free,
    };
  };
  const facts = await page.evaluate(measure, short);
  if (facts.missing) { bad(`${where} — rendez-vous de 15 minutes absent de la grille`); return; }
  check(where, facts.whole, `rendez-vous de 15 minutes : « ${short.name} » entier dans sa case`, facts);
  if (device.hasTouch) {
    check(where, facts.height >= 44, 'au doigt : rendez-vous de 15 minutes de 44 px de haut au moins', facts.height);
    check(where, facts.free.every(([, h]) => h >= 44), 'au doigt : créneaux libres de 15 minutes de 44 px de haut au moins', facts.free);
    return;
  }
  check(where, facts.compact && Math.abs(facts.height - 36) <= 1, 'à la souris : rendez-vous de 15 minutes compact, de 36 px', facts);
  check(where, facts.free.every(([, h]) => h >= 24), 'à la souris : créneaux libres de 15 minutes de 24 px de haut au moins', facts.free);
  const booking = page.locator('.agenda-grid-body .agenda-event.compact-event', { hasText: short.name }).first();
  await booking.scrollIntoViewIfNeeded();
  await booking.hover();
  const hovered = await page.evaluate(measure, short);
  check(where, hovered.height === facts.height, 'à la souris : la case compacte ne s\'agrandit pas au survol', [facts.height, hovered.height]);
  await page.mouse.move(0, 0);
  await page.keyboard.press('Shift');
  await booking.focus();
  const focused = await page.evaluate(measure, short);
  await booking.blur();
  check(where, focused.height > facts.height && focused.whole, 'à la souris : la case compacte s\'agrandit au focus clavier', [facts.height, focused.height]);
}

// Hauteur « Normale, sans agrandissement » : la semaine de créneaux de 15 minutes reste à l'échelle normale (aucune
// classe d'échelle, 2,4 px par minute pour le glisser-déposer, 36 px pour 15 minutes) ; le rendez-vous et les créneaux
// libres qui le suivent se suivent sans se chevaucher et restent dans la colonne de leur jour.
async function checkFixedScale(page, where, fixed) {
  const facts = await page.evaluate((fixed) => {
    const scroll = document.querySelector('.agenda-scroll');
    const body = document.querySelector('.agenda-grid-body');
    const cases = [...document.querySelectorAll('.agenda-grid-body .agenda-event')];
    const find = (time, free) => cases.find((e) => (e.getAttribute('title') || '').startsWith(time) && e.classList.contains('agenda-free-slot') === free);
    const elements = [find(fixed.booking, false), ...fixed.free.map((time) => find(time, true))];
    if (elements.some((e) => !e || !e.getClientRects().length)) return { missing: elements.map((e) => !!e) };
    const boxes = elements.map((e) => e.getBoundingClientRect());
    const column = elements[0].closest('.agenda-day-column').getBoundingClientRect();
    return {
      classes: [...scroll.classList].filter((name) => name.startsWith('agenda-scale-')),
      ppm: body.getAttribute('data-pixels-per-minute'),
      heights: boxes.map((b) => Math.round(b.height)),
      overlaps: boxes.slice(1).filter((b, i) => b.top < boxes[i].bottom - 0.5).length,
      inside: boxes.every((b) => b.left >= column.left - 0.5 && b.right <= column.right + 0.5),
    };
  }, fixed);
  if (facts.missing) { bad(`${where} — rendez-vous ou créneaux de 15 minutes absents de la grille : ${JSON.stringify(facts.missing)}`); return; }
  check(where, !facts.classes.length && facts.ppm === '2.4', '« Normale, sans agrandissement » : grille à l\'échelle normale', facts);
  check(where, facts.heights.every((h) => Math.abs(h - 36) <= 1), 'cases de 15 minutes de 36 px', facts.heights);
  check(where, !facts.overlaps && facts.inside, 'cases de 15 minutes sans chevauchement, dans la colonne du jour', facts);
}

// Ouvrir un menu referme l'autre (souris).
async function checkOneMenuAtATime(page, where) {
  const edit = page.locator(`button[aria-controls="${EDIT.listId}"]`);
  const more = page.locator(`button[aria-controls="${MORE.listId}"]`);
  await edit.click();
  await more.click();
  check(where, (await edit.getAttribute('aria-expanded')) === 'false' && await page.locator(`#${EDIT.listId}`).isHidden()
    && (await more.getAttribute('aria-expanded')) === 'true', 'ouvrir « Plus d\'actions » referme « Ajouter ou modifier »');
  await page.keyboard.press('Escape');
}

// « Plus d'actions » ouvert alors que la fenêtre de rappels est dépliée (4 rappels) : la fenêtre se replie le temps
// que la liste est ouverte, comme pour la liste de la cloche ; chaque lien est à l'écran et c'est bien lui qui reçoit
// le doigt ou le clic en son centre ; la liste refermée (Échap, Tab, appui à côté, « Afficher »), la fenêtre se
// déplie de nouveau et le focus va où il doit.
async function checkMenuOverReminders(page, where, device) {
  const win = page.locator('#rappels-fenetre');
  await win.waitFor({ state: 'visible', timeout: 5000 }).catch(() => {});
  const windowList = page.locator('.reminder-window-list');
  if (!(await win.isVisible()) || !(await windowList.isVisible())) {
    bad(`${where} — fenêtre de rappels dépliée attendue avant d'ouvrir « Plus d'actions »`);
    return;
  }
  const toggle = page.locator('.agenda-more-toggle');
  const reachable = () => page.evaluate(() => {
    const menu = document.getElementById('agenda-autres-actions');
    const shown = document.getElementById('rappels-fenetre');
    const items = [...menu.querySelectorAll('a, button')].filter((item) => item.getClientRects().length);
    const m = menu.getBoundingClientRect();
    const w = shown.getBoundingClientRect();
    return {
      count: items.length,
      hidden: items.filter((item) => {
        const b = item.getBoundingClientRect();
        const x = b.left + b.width / 2;
        const y = b.top + b.height / 2;
        const top = y >= 0 && y < innerHeight && x >= 0 && x < innerWidth ? document.elementFromPoint(x, y) : null;
        return !top || !(top === item || item.contains(top));
      }).map((item) => item.textContent.replace(/\s+/g, ' ').trim()),
      overlap: !shown.hidden && m.left < w.right && w.left < m.right && m.top < w.bottom && w.top < m.bottom,
    };
  });
  const press = async (locator) => (device.hasTouch ? locator.tap() : locator.click());
  await press(toggle);
  let seen = await reachable();
  check(where, seen.count > 0 && seen.hidden.length === 0 && !seen.overlap, '« Plus d\'actions » sur la fenêtre de rappels : chaque lien visible et touchable', seen);
  check(where, await windowList.isHidden(), 'la fenêtre de rappels se replie le temps que la liste est ouverte');
  if (device.hasTouch) {
    await press(toggle);
    check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await windowList.isVisible(), 'liste refermée par son bouton : la fenêtre se déplie');
    await press(toggle);
    await page.tap('h1');
    check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await windowList.isVisible(), 'un appui à côté referme la liste et déplie la fenêtre');
    return;
  }
  await page.keyboard.press('Escape');
  check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await windowList.isVisible(), 'Échap referme la liste : la fenêtre se déplie');
  check(where, await page.evaluate(() => document.activeElement.classList.contains('agenda-more-toggle')), 'Échap rend toujours le focus au bouton « Plus d\'actions »');
  await page.keyboard.press('ArrowDown');
  seen = await reachable();
  const first = await page.evaluate(() => (document.activeElement.closest('#agenda-autres-actions') ? document.activeElement.textContent.trim() : ''));
  check(where, !!first && seen.hidden.length === 0 && await windowList.isHidden(), 'Flèche bas : liste ouverte, focus sur le premier lien, fenêtre repliée', { first, seen });
  const count = await page.locator('#agenda-autres-actions a:visible, #agenda-autres-actions button:visible').count();
  for (let i = 0; i < count; i++) await page.keyboard.press('Tab');
  check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await windowList.isVisible(), 'Tab hors de la liste : liste refermée, fenêtre dépliée');
  await toggle.click();
  await page.locator('.reminder-window-fold').click();
  check(where, (await toggle.getAttribute('aria-expanded')) === 'false' && await windowList.isVisible(), '« Afficher » sur la pastille : liste refermée, fenêtre dépliée');
}

async function checkReminders(page, where, device, target, log) {
  const win = page.locator('#rappels-fenetre');
  await win.waitFor({ state: 'visible', timeout: 5000 }).catch(() => {});
  check(where, await win.isVisible(), 'la fenêtre de rappels s\'ouvre');
  if (!(await win.isVisible())) return;
  const expected = target.order;
  const titles = await page.locator('#rappels-fenetre .reminder-item-title').evaluateAll((items) => items.map((e) => e.textContent.replace(/^\s*\d\d:\d\d · /, '').trim()));
  check(where, JSON.stringify(titles) === JSON.stringify(expected), 'rappels rangés par heure de l\'élément', titles);
  check(where, log.reads.length > 0 && log.reads.every((value) => value === '1'), 'liste relue avec X-Resco-Automatique: 1', log.reads);
  const bar = await page.locator('.agenda-toolbar').boundingBox();
  let box = await win.boundingBox();
  check(where, box.height <= device.viewport.height / 2 + 1, `hauteur bornée (${Math.round(box.height)} px)`);
  if (device.key !== 'telephone') check(where, !overlap(box, bar), 'la fenêtre ne couvre pas la barre de l\'agenda', { box, bar });
  const buttons = await page.locator('.reminder-window-fold, .reminder-window-close').evaluateAll((items) => items.map((e) => [Math.round(e.getBoundingClientRect().width), Math.round(e.getBoundingClientRect().height)]));
  check(where, buttons.length === 2 && buttons.every(([w, h]) => w >= 44 && h >= 44), '« Réduire » et la croix de 44 × 44 px au moins', buttons);
  const actions = await page.locator('#rappels-fenetre .reminder-item-actions button:visible').evaluateAll((items) => items.map((e) => Math.round(e.getBoundingClientRect().height)));
  check(where, actions.length > 0 && actions.every((h) => h >= 44), 'boutons des rappels de 44 px de haut', actions);
  const form = await page.locator('#rappels-fenetre form').first().evaluate((f) => ({
    // (f.action désignerait le champ caché nommé « action ».)
    method: f.method, action: f.getAttribute('action'), fields: [...f.querySelectorAll('input')].map((i) => i.name + '=' + (i.name === 'csrfmiddlewaretoken' ? (i.value ? 'jeton' : '') : i.value)),
  }));
  check(where, form.method === 'post' && form.action === '/gestion/rappels/action/' && form.fields.includes('action=ouvrir') && form.fields.includes('csrfmiddlewaretoken=jeton'), '« Ouvrir » reste un formulaire POST avec jeton', form);
  if (device.key !== 'telephone') await axe(page, where, 'fenêtre de rappels ouverte');
  const press = async (locator) => (device.hasTouch ? locator.tap() : locator.click());

  // Réduire en pastille, gardée repliée au rechargement, puis Afficher.
  await press(page.locator('.reminder-window-fold'));
  box = await win.boundingBox();
  const folded = await page.evaluate(() => ({
    list: document.querySelector('.reminder-window-list').hidden,
    expanded: document.querySelector('.reminder-window-fold').getAttribute('aria-expanded'),
    word: document.querySelector('.reminder-window-fold').textContent.trim(),
  }));
  check(where, folded.list && folded.expanded === 'false' && folded.word === 'Afficher' && box.height <= 70, `« Réduire » : pastille de ${Math.round(box.height)} px`, folded);
  await page.reload();
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(300);
  check(where, await win.isVisible() && (await page.locator('.reminder-window-list').isHidden()), 'repliée d\'une page à l\'autre');
  await press(page.locator('.reminder-window-fold'));
  check(where, await page.locator('.reminder-window-list').isVisible(), '« Afficher » la déplie');

  // La liste de la cloche replie la fenêtre ; elles ne se superposent pas ; Échap rend la fenêtre et le focus.
  await press(page.locator('#rappels-cloche'));
  const panel = await page.locator('#rappels-liste').boundingBox();
  box = await win.boundingBox();
  check(where, panel && await page.locator('.reminder-window-list').isHidden() && !overlap(panel, box), 'cloche ouverte : fenêtre repliée, sans superposition', { panel, box });
  const panelTitles = await page.locator('#rappels-liste .reminder-panel-name').evaluateAll((items) => items.map((e) => e.textContent.replace(/^\s*\d\d:\d\d · /, '').trim()));
  check(where, JSON.stringify(panelTitles) === JSON.stringify(expected), 'liste de la cloche dans le même ordre', panelTitles);
  if (device.key !== 'telephone') await axe(page, where, 'liste de la cloche ouverte');
  await page.locator('#rappels-liste button, #rappels-liste a').first().focus();
  await page.keyboard.press('Escape');
  check(where, await page.locator('#rappels-liste').isHidden() && await page.locator('.reminder-window-list').isVisible(), 'cloche refermée : la fenêtre se déplie');
  check(where, await page.evaluate(() => document.activeElement && document.activeElement.id === 'rappels-cloche'), 'Échap rend le focus à la cloche');

  if (!device.hasTouch) {
    // Raccourci depuis un lien de la barre, puis Échap : fenêtre repliée, focus rendu au lien.
    await page.locator('.agenda-toolbar a[aria-label="Semaine suivante"]').focus();
    await page.keyboard.press('Alt+Shift+R');
    const inside = await page.evaluate(() => !!document.activeElement.closest('#rappels-fenetre'));
    await page.keyboard.press('Escape');
    const back = await page.evaluate(() => document.activeElement.getAttribute('aria-label'));
    check(where, inside && back === 'Semaine suivante' && await page.locator('.reminder-window-list').isHidden(), 'Alt + Maj + R, puis Échap : repliée, focus rendu', { inside, back });
    await page.locator('.reminder-window-fold').click();
  }
  // « Rappeler dans 5 min » et « Ignorer » : demandes envoyées avec le jeton, rappels retirés de la fenêtre.
  const before = await page.locator('#rappels-fenetre .reminder-item').count();
  const first = page.locator('#rappels-fenetre .reminder-item').first();
  await press(first.getByRole('button', { name: /Rappeler dans/ }));
  await press(first.getByRole('button', { name: '5 min', exact: true }));
  await page.waitForTimeout(300);
  await press(page.locator('#rappels-fenetre .reminder-item').first().getByRole('button', { name: /Ignorer/ }));
  await page.waitForTimeout(300);
  const after = await page.locator('#rappels-fenetre .reminder-item').count();
  const sent = log.actions.map((a) => `${a.action}${a.minutes ? ' ' + a.minutes : ''}${a.csrf ? '' : ' SANS JETON'}`);
  check(where, after === before - 2 && sent.join(',') === 'reporter 5,ignorer', '« Rappeler dans 5 min » et « Ignorer » envoyés et appliqués', { before, after, sent });
}

async function checkWithoutScript(browser, target, folder) {
  const where = `${target.label} · sans script`;
  console.log(where);
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, javaScriptEnabled: false, locale: 'fr-FR' });
  const page = await context.newPage();
  await serve(page, target, folder, { reads: [], actions: [] });
  await page.goto(`${ORIGIN}/${target.label}.html`);
  const state = await page.evaluate(() => ({
    toggle: document.querySelectorAll('.agenda-menu-toggle').length,
    links: [...document.querySelectorAll('#agenda-autres-actions a')].filter((a) => a.getBoundingClientRect().height >= 44).length,
    edit: [...document.querySelectorAll('#agenda-ajouter-modifier a')].filter((a) => a.getBoundingClientRect().height >= 44).length,
    grid: !!document.querySelector('.agenda-scroll') && document.querySelector('.agenda-scroll').getBoundingClientRect().height > 0,
  }));
  const editCount = Object.values(editEntries(target)).reduce((total, names) => total + names.length, 0);
  const edits = target.edits ? state.edit === editCount : state.edit === 0;
  check(where, state.toggle === 0 && state.links >= 3 && edits && state.grid, 'actions des deux menus visibles en liens, grille affichée', state);
  await context.close();
}

(async () => {
  const folder = process.argv[2];
  if (!folder || !fs.existsSync(path.join(folder, 'csp.txt'))) {
    console.log('Usage : node e2e/agenda-tablette.cjs <dossier des pages rendues par staff/tests/test_agenda_tablette_js.py>');
    process.exit(2);
  }
  const expectations = JSON.parse(fs.readFileSync(path.join(folder, 'attendu.json'), 'utf8'));
  const targets = fs.readdirSync(folder).filter((name) => name.endsWith('.html')).sort().map((name) => {
    const label = name.replace(/\.html$/, '');
    return { label, body: fs.readFileSync(path.join(folder, name), 'utf8'), ...expectations[label] };
  });
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? { executablePath: process.env.E2E_CHROMIUM } : {});
  try {
    for (const target of targets) {
      for (const device of DEVICES) {
        const where = `${target.label} · ${device.name}`;
        console.log(where);
        const context = await browser.newContext({ ...device, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
        const page = await context.newPage();
        page.on('pageerror', (error) => bad(`${where} : erreur JavaScript ${error.message}`));
        page.on('console', (message) => {
          if (message.type() === 'error' || /Content Security Policy|Refused to/i.test(message.text())) bad(`${where} : console ${message.text().slice(0, 200)}`);
        });
        const log = { reads: [], actions: [] };
        await serve(page, target, folder, log);
        await page.goto(`${ORIGIN}/${target.label}.html`);
        await page.waitForLoadState('networkidle');
        await page.waitForTimeout(250);
        await checkToolbar(page, where, device, target);
        if (device.key !== 'telephone') await checkHiddenDays(page, where);
        if (target.short && device.key !== 'telephone') await checkShortCases(page, where, device, target.short);
        if (target.fixed && device.key !== 'telephone') await checkFixedScale(page, where, target.fixed);
        if (target.order) {
          await checkMenuOverReminders(page, where, device);
          await checkReminders(page, where, device, target, log);
          // Fenêtre repliée pour la suite : le menu et axe-core voient la page elle-même.
          if (await page.locator('.reminder-window-list').isVisible()) await page.locator('.reminder-window-fold').click();
        }
        await checkMenu(page, where, device, MORE);
        const editMenus = await page.locator(`#${EDIT.listId}`).count();
        check(where, editMenus === (target.edits ? 1 : 0), `« Ajouter ou modifier » ${target.edits ? 'présent' : 'absent'}`);
        if (target.edits) {
          await checkMenu(page, where, device, { ...EDIT, entries: editEntries(target) });
          if (!device.hasTouch) await checkOneMenuAtATime(page, where);
        }
        await axe(page, where, 'page');
        await context.close();
      }
      await checkWithoutScript(browser, target, folder);
    }
  } finally {
    await browser.close();
  }
  console.log(problems.length ? `\n${problems.length} problème(s).` : '\nAucun problème.');
  process.exit(problems.length ? 1 : 0);
})().catch((error) => {
  console.log(String(error && error.stack || error));
  process.exit(error && /Executable doesn't exist/.test(String(error)) ? 2 : 1);
});
