// Test de bout en bout dans un vrai navigateur (Chromium) : parcours famille, lien personnel,
// connexion agent avec TOTP, agenda, audit d'accessibilité (axe-core). Voir e2e/README.md.
const { chromium } = require('playwright');
const fs = require('fs');
const { execSync } = require('child_process');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8801';
const OUT = process.env.E2E_OUT || __dirname + '/shots';
const REPO = require('path').resolve(__dirname, '..');
const DB = process.env.E2E_DB || 'resco_e2e';
const AXE = fs.readFileSync(__dirname + '/node_modules/axe-core/axe.min.js', 'utf8');
fs.mkdirSync(OUT, { recursive: true });

const problems = [];
const note = (m) => { console.log(m); };
const bad = (m) => { problems.push(m); console.log('  ✗ ' + m); };
const ok = (m) => console.log('  ✓ ' + m);

function py(code) {
  return execSync(`cd ${REPO} && RESCO_ENV=dev RESCO_DB_NAME=${DB} RESCO_SITE_URL=${BASE} .venv/bin/python -c "${code.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();
}
function manage(args) {
  return execSync(`cd ${REPO} && RESCO_ENV=dev RESCO_DB_NAME=${DB} RESCO_SITE_URL=${BASE} .venv/bin/python manage.py ${args}`, { encoding: 'utf8' });
}
function totp() {
  return py("import os,django;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();from accounts import totp;print(totp.current_code('JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'))");
}

async function watch(page, label) {
  page.on('console', (msg) => {
    const t = msg.text();
    if (msg.type() === 'error' || /Content Security Policy|Refused to/i.test(t)) bad(`[${label}] console: ${t.slice(0, 200)}`);
  });
  page.on('pageerror', (e) => bad(`[${label}] erreur JS: ${e.message.slice(0, 200)}`));
  page.on('requestfailed', (r) => { if (!/favicon/.test(r.url())) bad(`[${label}] requête échouée: ${r.url()} ${r.failure()?.errorText}`); });
}

async function axeCheck(page, name) {
  await page.evaluate(AXE);
  const result = await page.evaluate(async () => {
    const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.slice(0, 3).map((n) => n.target.join(' ') + ' :: ' + (n.failureSummary || '').split('\n').slice(1, 2).join(' ')) }));
  });
  if (result.length === 0) ok(`axe ${name} : aucune violation`);
  for (const v of result) bad(`axe ${name} [${v.impact}] ${v.id} — ${v.help} → ${v.nodes.join(' | ')}`);
}

// Pages de l'administration ouvertes par l'administrateur (statut 200, axe-core, aucun ancien nom affiché).
const ADMIN_PAGES = [
  ['/gestion/reservations', '14-reservations'],
  ['/gestion/administration/', '15-admin-a-traiter'],
  ['/gestion/administration/que-voulez-vous-faire', '15b-que-voulez-vous-faire'],
  ['/gestion/administration/professeurs', '15c-professeurs'],
  ['/gestion/administration/professeurs/ordre', '15d-professeurs-changer-l-ordre'],
  ['/gestion/administration/comptes', '15e-comptes'],
  ['/gestion/administration/comptes/droits-des-roles', '15e2-droits-de-chaque-role'],
  ['/gestion/administration/courriels', '15f-e-mails'],
  ['/gestion/administration/parametres', '15g-reglages'],
  ['/gestion/administration/parametres/reservation', '15h-reglages-reservation-et-rappels'],
  ['/gestion/administration/parametres/etablissement', '15i-reglages-etablissement'],
  ['/gestion/administration/integration', '15j-integration'],
  ['/gestion/administration/listes', '15l-formulaire-de-reservation'],
  ['/gestion/administration/listes/instruments/ordre', '15m-instruments-changer-l-ordre'],
  ['/gestion/administration/donnees-et-securite', '15n-donnees-et-securite'],
  ['/gestion/administration/donnees-et-securite/informations', '15o-informations-aux-familles'],
  ['/gestion/administration/liste-de-blocage', '15p-adresses-bloquees'],
  ['/gestion/administration/disponibilites', '16-disponibilites'],
  ['/gestion/administration/disponibilites/ouvertures/nouvelle?cible=horaires-habituels', '16a-pour-quel-professeur'],
  ['/gestion/administration/consultations', '16b-consultations'],
  ['/gestion/administration/donnees-personnelles', '16c-demandes-des-familles'],
  ['/gestion/rapports/', '17-rapports'],
];
// Anciens noms qui ne doivent plus s'afficher (noms retenus de la version 0.7.0).
const OLD_NAMES = [/\bplannings?\b/i, /habilitation/i, /ouvertures? (ponctuelle|prioritaire)/i, /Paramètres du site/,
  /Liste de blocage/i, /File des e-mails/, /Échec définitif/, /Durée par défaut/, /Gérer ses disponibilités/,
  /Données personnelles \(RGPD\)/, /horaires? hebdomadaires?/i,
  // État d'un professeur sans accord et verbe de la fenêtre de l'agenda (choix du 1er décembre 2026). « proposé aux
  // familles » en minuscules reste juste pour un créneau ; « Proposé aux familles pour toute question » parle du contact.
  /Proposé aux familles(?! pour toute question)/, /Retiré de la réservation/, /\(retiré de la réservation\)/,
  /Il n'est plus proposé aux familles/, /Changer les horaires habituels/,
  // Mêmes tournures en phrase (core/tests/test_noms_retenus.py).
  /\best retirée? de la réservation/, /\ble remettre dans la réservation/, /plus aucun professeur n['’]est proposé/,
  /\bil ne sera plus proposé aux familles(?!\. Vous verrez les rendez-vous concernés)/];

async function shot(page, name, full = true) {
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: full });
}

(async () => {
  const browser = await chromium.launch();

  // ------------------------------------------------------------------ FAMILLE (ordinateur)
  note('\n=== 1. Parcours famille (ordinateur 1280 px) ===');
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const page = await ctx.newPage();
  await watch(page, 'famille');
  await page.goto(BASE + '/');
  await shot(page, '01-accueil');
  ok('accueil : ' + (await page.title()));
  await axeCheck(page, 'accueil');
  const teacherLinks = await page.locator('a[href*="/professeur/"]').count();
  if (teacherLinks < 3) bad(`accueil : ${teacherLinks} professeurs affichés (attendu 3)`); else ok(`${teacherLinks} professeurs proposés`);
  await page.locator('a[href*="/professeur/"]').first().click();
  await page.waitForLoadState('networkidle');
  await shot(page, '02-disponibilites');
  await axeCheck(page, 'disponibilités');
  // Premier créneau libre (avancer de semaine si besoin)
  let slot = page.locator('a[href*="/reserver/"]').first();
  for (let i = 0; i < 6 && (await slot.count()) === 0; i++) {
    const next = page.getByRole('link', { name: /suivante/i }).first();
    if ((await next.count()) === 0) break;
    await next.click(); await page.waitForLoadState('networkidle');
    slot = page.locator('a[href*="/reserver/"]').first();
  }
  if ((await slot.count()) === 0) { bad('aucun créneau trouvé'); }
  else {
    ok('créneau trouvé : ' + (await slot.innerText()).replace(/\s+/g, ' '));
    await slot.click(); await page.waitForLoadState('networkidle');
    await shot(page, '03-formulaire');
    await axeCheck(page, 'formulaire');
    // erreurs de validation : soumettre vide
    await page.waitForFunction(() => document.querySelector('input[name="antirobot"]')?.value, null, { timeout: 30000 }).then(() => ok('anti-robot résolu par le navigateur')).catch(() => bad('anti-robot non résolu en 30 s'));
    await page.evaluate(() => { document.querySelector('form[method="post"]').noValidate = true; });
    await page.getByRole('button', { name: /Confirmer la réservation/ }).click();
    await page.waitForLoadState('networkidle');
    await shot(page, '04-formulaire-erreurs');
    const summary = await page.locator('.error-summary').count();
    if (summary) ok('résumé des erreurs affiché'); else bad('pas de résumé d\'erreurs après envoi vide');
    const focused = await page.evaluate(() => document.activeElement?.className + ' / ' + document.activeElement?.id);
    note('  focus après erreur : ' + focused);
    await axeCheck(page, 'formulaire en erreur');
    // remplir
    await page.getByLabel(/Nom de l.élève/).fill('Dupont');
    await page.getByLabel(/Prénom de l.élève/).fill('Camille');
    await page.getByLabel(/E-mail de contact/).fill('camille.famille@example.invalid');
    const instr = page.getByLabel(/Instrument/);
    if ((await instr.evaluate((e) => e.tagName)) === 'SELECT') await instr.selectOption({ index: 1 }); else await instr.fill('Piano');
    await page.waitForFunction(() => document.querySelector('input[name="antirobot"]')?.value, null, { timeout: 30000 }).catch(() => {});
    await page.getByRole('button', { name: /Confirmer la réservation/ }).click();
    await page.waitForLoadState('networkidle');
    await shot(page, '05-confirmation');
    const body = await page.innerText('body');
    if (/Référence/i.test(body) && /Dupont/.test(body)) ok('réservation confirmée dans un vrai navigateur (CSRF/Origin OK)'); else bad('la confirmation n\'apparaît pas : ' + body.slice(0, 300).replace(/\s+/g, ' '));
    await axeCheck(page, 'confirmation');
  }

  // ------------------------------------------------------------------ LIEN PERSONNEL
  note('\n=== 2. Lien personnel ===');
  manage('send_emails -v 0');
  const mailDir = REPO + '/var/mail';
  const files = fs.existsSync(mailDir) ? fs.readdirSync(mailDir).map((f) => mailDir + '/' + f).sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs) : [];
  let link = null;
  // Seul le chemin du lien compte : il est rejoué sur E2E_BASE (l'adresse écrite dans l'e-mail dépend de RESCO_SITE_URL).
  for (const f of files) {
    const t = fs.readFileSync(f, 'utf8');
    if (/camille\.famille@example\.invalid/.test(t) && /\/rendez-vous\/[A-Za-z0-9_-]{20,}\//.test(t)) { link = BASE + t.match(/\/rendez-vous\/[A-Za-z0-9_-]{20,}\//)[0]; break; }
  }
  if (!link) bad('aucun e-mail de confirmation avec lien personnel trouvé dans var/mail');
  else {
    ok('e-mail de confirmation envoyé, lien : ' + link.replace(/\/[A-Za-z0-9_-]{20,}\//, '/***/'));
    const p2 = await ctx.newPage(); await watch(p2, 'lien');
    await p2.goto(link); await p2.waitForLoadState('networkidle');
    if (/\/rendez-vous\/[A-Za-z0-9_-]{20,}/.test(p2.url())) bad('le jeton est resté dans l\'adresse : ' + p2.url()); else ok('jeton retiré de l\'adresse : ' + p2.url());
    await shot(p2, '06-mon-rendez-vous');
    await axeCheck(p2, 'mon rendez-vous');
    const t = await p2.innerText('body');
    if (/camille\.famille@/.test(t)) bad('e-mail affiché en clair sur la page du lien'); else ok('e-mail masqué');
    await p2.getByRole('link', { name: /Déplacer/ }).first().click(); await p2.waitForLoadState('networkidle');
    await shot(p2, '07-deplacer');
    await axeCheck(p2, 'déplacer');
    await p2.goBack(); await p2.waitForLoadState('networkidle');
    await p2.getByRole('link', { name: /Annuler le rendez-vous/ }).first().click(); await p2.waitForLoadState('networkidle');
    await shot(p2, '08-annuler');
    await axeCheck(p2, 'annuler (motif à choisir)');
    // Motif obligatoire : sans choix, le navigateur bloque l'envoi ; « Maladie » suffit, sans autre détail.
    await p2.getByRole('button', { name: /Oui, annuler/ }).click(); await p2.waitForLoadState('networkidle');
    if (await p2.getByRole('radio', { name: 'Maladie', exact: true }).count()) ok('annulation sans motif refusée'); else bad('annulation partie sans motif');
    await p2.getByRole('radio', { name: 'Maladie', exact: true }).check();
    await p2.getByRole('button', { name: /Oui, annuler/ }).click(); await p2.waitForLoadState('networkidle');
    await shot(p2, '09-annule');
    if (/annulé/i.test(await p2.innerText('body'))) ok('annulation par la famille OK'); else bad('annulation non confirmée');
  }

  // ------------------------------------------------------------------ AGENT
  note('\n=== 3. Espace agents (connexion + TOTP, ordinateur) ===');
  const ctx2 = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const a = await ctx2.newPage(); await watch(a, 'agent');
  await a.goto(BASE + '/gestion/agenda');
  if (!/connexion/.test(a.url())) bad('/gestion/agenda accessible sans connexion : ' + a.url()); else ok('redirigé vers la connexion');
  await shot(a, '10-connexion');
  await axeCheck(a, 'connexion');
  await a.getByLabel(/Adresse e-mail/).fill('admin@demo.invalid');
  await a.getByLabel(/Mot de passe/).fill('Demonstration-2026!');
  await a.getByRole('button', { name: /Se connecter/ }).click(); await a.waitForLoadState('networkidle');
  await shot(a, '11-code-totp');
  await axeCheck(a, 'code TOTP');
  await a.getByLabel(/Code/).fill(totp());
  await a.getByRole('button').filter({ hasText: /Valider|Vérifier|Continuer|Se connecter/ }).first().click(); await a.waitForLoadState('networkidle');
  note('  URL après connexion : ' + a.url());
  await shot(a, '12-agenda');
  if (/\/gestion\/(agenda)?\/?(\?|$)/.test(a.url())) ok('connexion avec double authentification OK'); else bad('connexion non aboutie : ' + a.url());
  await axeCheck(a, 'agenda');
  const events = a.locator('a[href*="/gestion/reservations/"]');
  note('  rendez-vous affichés : ' + (await events.count()));
  // Dialogue de détail (en fin de semaine, les rendez-vous de démonstration sont la semaine suivante)
  if ((await a.locator('.agenda-event').count()) === 0) {
    await a.getByRole('link', { name: 'Semaine suivante' }).click(); await a.waitForLoadState('networkidle');
  }
  const first = a.locator('.agenda-event').first();
  if (await first.count()) {
    await first.click(); await a.waitForTimeout(800);
    await shot(a, '13-detail-dialog', false);
    const open = await a.locator('dialog[open]').count();
    if (open) ok('détail ouvert dans une boîte de dialogue'); else note('  (pas de dialog : page complète ouverte → ' + a.url() + ')');
    await axeCheck(a, 'détail');
  } else bad('aucun rendez-vous cliquable dans l\'agenda');
  // Administration (onglets « À traiter », « Que voulez-vous faire ? », Réglages par sujet, Données et sécurité) et
  // page Disponibilités (durée d'un rendez-vous, horaires habituels, créneaux ponctuels et prioritaires, fermetures).
  for (const [path, name] of ADMIN_PAGES) {
    const r = await a.goto(BASE + path); await a.waitForLoadState('networkidle');
    if (r.status() !== 200) bad(`${path} → HTTP ${r.status()}`); else ok(`${path} → 200`);
    await shot(a, name);
    await axeCheck(a, name);
    const body = await a.innerText('body');
    const old = OLD_NAMES.filter((word) => word.test(body));
    if (old.length) bad(`${path} : ancien nom affiché ${old.join(', ')}`);
  }
  // Lien avec Outlook retiré : plus de sujet dans les Réglages ; l'ancienne adresse ramène à la liste avec un message.
  await a.goto(BASE + '/gestion/administration/parametres'); await a.waitForLoadState('networkidle');
  if (/Outlook/.test(await a.innerText('body'))) bad('Réglages : « Outlook » encore affiché'); else ok('Réglages : aucun sujet « Lien avec Outlook »');
  await a.goto(BASE + '/gestion/administration/parametres/outlook'); await a.waitForLoadState('networkidle');
  if (new URL(a.url()).pathname === '/gestion/administration/parametres' && /Le lien avec Outlook n.existe plus/.test(await a.innerText('body'))) ok('ancienne adresse du sujet Outlook → Réglages, avec un message'); else bad('ancienne adresse du sujet Outlook : ' + a.url());
  // Onglets de l'administration : sept onglets dans l'ordre, l'onglet de la page en cours marqué (aria-current).
  await a.goto(BASE + '/gestion/administration/'); await a.waitForLoadState('networkidle');
  const tabs = await a.locator('.admin-tabs a').evaluateAll((items) => items.map((e) => ({ text: e.textContent.replace(/\s+/g, ' ').trim(), current: e.getAttribute('aria-current') })));
  const tabNames = tabs.map((t) => t.text.replace(/\s*\d+$/, '').replace(/\s*\(\d+\)$/, ''));
  const expectedTabs = ['À traiter', 'Que voulez-vous faire ?', 'Professeurs', 'Comptes', 'E-mails', 'Réglages', 'Données et sécurité'];
  if (expectedTabs.every((t, i) => (tabNames[i] || '').startsWith(t.replace(' ?', '')))) ok('onglets : ' + expectedTabs.join(' · ')); else bad('onglets inattendus : ' + JSON.stringify(tabNames));
  if (tabs[0] && tabs[0].current === 'page') ok('« À traiter » marqué comme page en cours'); else bad('aria-current absent sur « À traiter » : ' + JSON.stringify(tabs[0]));
  // Agenda : menu « Ajouter ou modifier » (deux groupes), « Plus d'actions » réduit.
  await a.goto(BASE + '/gestion/agenda'); await a.waitForLoadState('networkidle');
  const editToggle = a.locator('button[aria-controls="agenda-ajouter-modifier"]');
  if (await editToggle.count()) {
    await editToggle.click();
    const groups = await a.locator('#agenda-ajouter-modifier .agenda-edit-title').evaluateAll((items) => items.map((e) => e.textContent.trim()));
    if (JSON.stringify(groups) === JSON.stringify(['Ajouter', 'Modifier'])) ok('menu « Ajouter ou modifier » : Ajouter, Modifier'); else bad('menu « Ajouter ou modifier » : ' + JSON.stringify(groups));
    await shot(a, '17b-agenda-ajouter-ou-modifier', false);
    await axeCheck(a, 'agenda, menu « Ajouter ou modifier » ouvert');
    await a.keyboard.press('Escape');
  } else bad('agenda : pas de bouton « Ajouter ou modifier » pour l\'administrateur');

  // Relecture de la version candidate 0.7.0-rc2 (administration, 1280 px).
  // « Retirer de la réservation » / « Remettre… » et « Retirer du formulaire » / « Remettre… » : après l'action, le
  // message est à l'écran et reçoit le focus (le retour vers une ancre le faisait sortir de l'écran). Chaque bouton
  // est utilisé deux fois de suite, pour rendre la démonstration dans son état de départ.
  const toastState = () => a.evaluate(() => {
    const t = document.querySelector('#notifications .toast');
    if (!t) return null;
    const r = t.getBoundingClientRect();
    return { inView: r.top >= 0 && r.bottom <= innerHeight, focused: document.activeElement === t, text: t.textContent.replace(/\s+/g, ' ').trim().slice(0, 90) };
  });
  for (const [listPath, label] of [['/gestion/administration/professeurs', 'professeur'], ['/gestion/administration/listes', 'instrument']]) {
    for (let i = 0; i < 2; i++) {
      await a.goto(BASE + listPath); await a.waitForLoadState('networkidle');
      const row = a.locator('li.item-row').last();
      await row.locator('summary').click();
      const button = row.locator('form[action$="/activation"] button');
      const action = (await button.innerText()).replace(/\s+/g, ' ').trim();
      await button.click(); await a.waitForLoadState('networkidle');
      const toast = await toastState();
      if (toast && toast.inView && toast.focused) ok(`${label} : « ${action} » → message à l'écran, avec le focus`);
      else bad(`${label} : « ${action} » → message hors de l'écran ou sans focus ${JSON.stringify(toast)}`);
    }
  }
  // Menus « Autres actions » : Échap referme et rend le focus au bouton ; un seul ouvert ; un clic à côté referme.
  for (const listPath of ['/gestion/administration/professeurs', '/gestion/administration/comptes', '/gestion/administration/listes']) {
    await a.goto(BASE + listPath); await a.waitForLoadState('networkidle');
    const menus = a.locator('details.more-actions');
    if ((await menus.count()) < 2) { bad(`${listPath} : moins de deux menus « Autres actions »`); continue; }
    const opened = () => a.evaluate(() => document.querySelectorAll('details.more-actions[open]').length);
    await menus.nth(0).locator('summary').focus();
    await a.keyboard.press('Enter');
    await a.keyboard.press('Tab');
    await a.keyboard.press('Escape');
    const esc = await a.evaluate(() => ({ open: document.querySelectorAll('details.more-actions[open]').length, onButton: document.activeElement.tagName === 'SUMMARY' }));
    await menus.nth(0).locator('summary').click();
    await menus.nth(1).locator('summary').click();
    const one = await opened();
    await a.mouse.click(5, 300);
    const none = await opened();
    if (esc.open === 0 && esc.onButton && one === 1 && none === 0) ok(`${listPath} : « Autres actions » se referme (Échap, clic à côté), un seul ouvert`);
    else bad(`${listPath} : menus « Autres actions » ${JSON.stringify({ esc, one, none })}`);
  }
  // Fiche d'un professeur et détail d'un e-mail : liens soulignés dans les listes de détails ; « Durée habituelle ».
  await a.goto(BASE + '/gestion/administration/professeurs'); await a.waitForLoadState('networkidle');
  const sheetUrl = await a.locator('li.item-row a', { hasText: 'Ouvrir la fiche' }).first().getAttribute('href');
  await a.goto(BASE + '/gestion/administration/courriels?state=tous'); await a.waitForLoadState('networkidle');
  const mailUrls = await a.evaluate(() => [...new Set([...document.querySelectorAll('main a[href]')].map((x) => x.getAttribute('href')).filter((h) => /\/courriels\/\d+$/.test(h)))].slice(0, 10));
  let inLists = 0;
  for (const detail of [sheetUrl, ...mailUrls].filter(Boolean)) {
    await a.goto(BASE + detail); await a.waitForLoadState('networkidle');
    const links = await a.evaluate(() => [...document.querySelectorAll('main dd a:not(.button)')].map((l) => ({ text: l.textContent.trim(), line: getComputedStyle(l).textDecorationLine })));
    inLists += links.length;
    const plain = links.filter((l) => !l.line.includes('underline')).map((l) => l.text);
    if (plain.length) bad(`${detail} : liens non soulignés dans une liste de détails ${JSON.stringify(plain)}`);
  }
  // La fiche d'un professeur (« Changer ») et le détail d'un e-mail lié à un rendez-vous (« ouvrir le rendez-vous »).
  if (inLists >= 2) ok(`fiche et e-mails : ${inLists} liens de listes de détails, tous soulignés`); else bad(`liens de listes de détails : ${inLists} trouvé(s)`);
  if (sheetUrl) {
    await a.goto(BASE + sheetUrl); await a.waitForLoadState('networkidle');
    const head = await a.locator('.teacher-head .detail-list').innerText();
    if (/Durée habituelle/.test(head)) ok('fiche du professeur : « Durée habituelle »'); else bad('fiche du professeur : ' + head.replace(/\s+/g, ' '));
  }

  // ------------------------------------------------------------------ ANNULATION EN MASSE
  note('\n=== 3 bis. Annulation en masse puis adresses bloquées (administrateur) ===');
  // Trois réservations « parasites » loin dans le futur, la nuit (aucun créneau de démonstration ne les gêne).
  // Les traces d'une exécution précédente sont d'abord neutralisées : le script peut être relancé sur la même base.
  py("import os,django,datetime as dt;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();" +
     "from django.utils import timezone;from core.models import Booking,Teacher,BlockedEmail;t=Teacher.objects.order_by('pk').first();" +
     "Booking.objects.filter(email__endswith='@spam.example').update(status='cancelled');" +
     "BlockedEmail.objects.filter(value__endswith='spam.example').delete();" +
     "base=(timezone.now()+dt.timedelta(days=300)).replace(hour=2,minute=0,second=0,microsecond=0);" +
     "[Booking.objects.create(teacher=t,starts_at=base+dt.timedelta(minutes=30*i),ends_at=base+dt.timedelta(minutes=30*i+30)," +
     "student_last_name='Robot',student_first_name='N%d'%i,instrument='Piano',email='robot%d@spam.example'%i) for i in range(3)]");
  await a.goto(BASE + '/gestion/reservations/annulation-en-masse/'); await a.waitForLoadState('networkidle');
  await axeCheck(a, 'annulation en masse (recherche)');
  await a.getByLabel(/Domaine de l.adresse/).fill('spam.example');
  await a.getByRole('button', { name: /Rechercher/ }).click(); await a.waitForLoadState('networkidle');
  await shot(a, '18-masse-recherche');
  const found = await a.locator('input[name="rdv"]').count();
  if (found === 3) ok('3 réservations parasites trouvées'); else bad(`annulation en masse : ${found} rendez-vous trouvés (attendu 3)`);
  await a.getByRole('button', { name: 'Tout décocher' }).click();
  if ((await a.locator('input[name="rdv"]:checked').count()) === 0) ok('« Tout décocher » fonctionne'); else bad('« Tout décocher » sans effet');
  await a.getByRole('button', { name: 'Tout cocher' }).click();
  const counter = await a.locator('[data-bulk-count]').innerText();
  if (/3 rendez-vous cochés sur 3/.test(counter)) ok('compteur : ' + counter); else bad('compteur inattendu : ' + counter);
  await axeCheck(a, 'annulation en masse (résultats)');
  await a.getByRole('button', { name: /Vérifier la sélection/ }).click(); await a.waitForLoadState('networkidle');
  await shot(a, '19-masse-recapitulatif');
  await axeCheck(a, 'annulation en masse (récapitulatif)');
  if (await a.locator('input[name="prevenir"][value="non"]').isChecked()) ok('par défaut : familles non prévenues (fraude)'); else bad('« ne pas prévenir » n\'est pas coché par défaut');
  await a.getByRole('radio', { name: /Autre motif/ }).check();
  if (await a.locator('input[name="prevenir"][value="oui"]').isChecked()) ok('« Autre motif » propose de prévenir les familles'); else bad('le choix « prévenir » ne suit pas le motif');
  await a.getByRole('radio', { name: /Réservations frauduleuses/ }).check();
  await a.getByRole('button', { name: /Annuler ces 3 rendez-vous/ }).click(); await a.waitForLoadState('networkidle');
  await shot(a, '19b-masse-resultat');
  if (/Rendez-vous annulés\s*: 3/.test(await a.innerText('body'))) ok('3 rendez-vous annulés en une fois'); else bad('résultat de l\'annulation en masse inattendu');
  await axeCheck(a, 'annulation en masse (résultat)');
  await a.getByRole('link', { name: /Bloquer ces adresses/ }).click(); await a.waitForLoadState('networkidle');
  await axeCheck(a, 'blocage depuis une annulation');
  await a.getByRole('button', { name: /Bloquer la sélection/ }).click(); await a.waitForLoadState('networkidle');
  await shot(a, '19c-adresses-bloquees');
  if (/spam\.example/.test(await a.innerText('body'))) ok('adresses bloquées (domaines jamais cochés d\'office)'); else bad('aucune adresse bloquée après « Bloquer la sélection »');
  await axeCheck(a, 'adresses bloquées');

  // ------------------------------------------------------------------ MOBILE
  note('\n=== 4. Téléphone (390 px) ===');
  const ctx3 = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const m = await ctx3.newPage(); await watch(m, 'mobile');
  await m.goto(BASE + '/');
  await shot(m, '20-mobile-accueil');
  const overflow = await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  if (overflow) bad('mobile : défilement horizontal sur l\'accueil'); else ok('mobile : pas de défilement horizontal (accueil)');
  await m.locator('a[href*="/professeur/"]').first().click(); await m.waitForLoadState('networkidle');
  await shot(m, '21-mobile-disponibilites');
  const overflow2 = await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  if (overflow2) bad('mobile : défilement horizontal sur les disponibilités'); else ok('mobile : pas de défilement horizontal (disponibilités)');
  await axeCheck(m, 'mobile disponibilités');
  await m.goto(BASE + '/gestion/connexion');
  await m.getByLabel(/Adresse e-mail/).fill('gestion@demo.invalid');
  await m.getByLabel(/Mot de passe/).fill('Demonstration-2026!');
  await m.getByRole('button', { name: /Se connecter/ }).click(); await m.waitForLoadState('networkidle');
  await m.getByLabel(/Code/).fill(totp());
  await m.getByRole('button').filter({ hasText: /Valider|Vérifier|Continuer|Se connecter/ }).first().click(); await m.waitForLoadState('networkidle');
  await m.goto(BASE + '/gestion/agenda'); await m.waitForLoadState('networkidle');
  await shot(m, '22-mobile-agenda');
  const overflow3 = await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  if (overflow3) bad('mobile : défilement horizontal dans l\'agenda'); else ok('mobile : pas de défilement horizontal (agenda)');
  await axeCheck(m, 'mobile agenda');
  // Pages « À propos » et « Composants tiers » (pied de page) : accessibles et sans défilement horizontal.
  for (const [path, name] of [['/a-propos', '23-mobile-a-propos'], ['/a-propos/composants-tiers', '24-mobile-composants-tiers']]) {
    const r = await m.goto(BASE + path); await m.waitForLoadState('networkidle');
    if (r.status() !== 200) bad(`${path} → HTTP ${r.status()}`); else ok(`${path} → 200`);
    await shot(m, name);
    const overflowPage = await m.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    if (overflowPage) bad(`mobile : défilement horizontal sur ${path}`); else ok(`mobile : pas de défilement horizontal (${path})`);
    await axeCheck(m, name);
  }

  // ------------------------------------------------------------------ 320 PX ET ZOOM À 200 %
  // Espace agents à 320 px (WCAG 1.4.10) et à 640 px (1280 px zoomé à 200 %) : aucune page ne défile de côté (les
  // tableaux larges défilent dans leur propre zone ; l'en-tête passe à la ligne au lieu de cacher « Se déconnecter »).
  // Aussi à 820 px (tablette de 10,9 pouces en portrait) et 900 px : l'en-tête et les rubriques tiennent dans la largeur.
  note('\n=== 5. Espace agents à 320 px et zoom à 200 % ===');
  const adminState = await ctx2.storageState();
  const narrowPages = ['/gestion/agenda', '/gestion/agenda?vue=liste', '/gestion/reservations', '/gestion/reservations/nouveau/',
    '/gestion/notifications', '/gestion/administration/', '/gestion/administration/comptes', '/gestion/administration/professeurs',
    '/gestion/administration/listes', '/gestion/administration/parametres', '/gestion/administration/courriels',
    '/gestion/administration/liste-de-blocage', '/gestion/administration/securite', '/gestion/administration/consultations',
    '/gestion/administration/donnees-personnelles', '/gestion/administration/disponibilites', '/gestion/rapports/',
    '/gestion/rapports/generateur/', '/gestion/mes-sessions', '/gestion/administration/que-voulez-vous-faire',
    '/gestion/administration/parametres/reservation', '/gestion/administration/donnees-et-securite',
    '/gestion/administration/donnees-et-securite/conservation', '/gestion/administration/professeurs/ordre',
    '/gestion/administration/listes/instruments/ordre', '/gestion/administration/comptes/nouveau',
    '/gestion/administration/disponibilites/ouvertures/nouvelle?cible=horaires-habituels'];
  // Rendez-vous pris sur un créneau prioritaire avec la réponse « Non » : la question (intitulé long) passe à la ligne,
  // la réponse reste à l'écran (détail, fenêtre de l'agenda, « Modifier »).
  const priorityBooking = py([
    "import os,django,datetime as dt;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup()",
    'from core import timeutils;from core.models import AvailabilityException,Booking,Teacher',
    'from core.services.booking import StudentInput,create_booking',
    't=Teacher.objects.filter(active=True).order_by(\'pk\').first();d=timeutils.local_today()+dt.timedelta(days=9)',
    's=timeutils.aware(d,dt.time(7,0));AvailabilityException.objects.get_or_create(teacher=t,kind=\'open\',starts_at=s,ends_at=s+dt.timedelta(hours=1),defaults=dict(priority=True,replace_hours=1))',
    'b=Booking.objects.filter(teacher=t,starts_at=s).exclude(status=\'cancelled\').first() or create_booking(teacher_id=t.pk,starts_at=s,student=StudentInput(\'Essai\',\'Prioritaire\',\'prioritaire.e2e@example.invalid\',\'Piano\'),priority_answer=\'no\')[0]',
    'print(b.pk)',
  ].join(';'));
  narrowPages.push(`/gestion/reservations/${priorityBooking}/`, `/gestion/reservations/${priorityBooking}/modifier/`,
    `/gestion/reservations/${priorityBooking}/?fragment=1`);
  for (const width of [320, 640, 820, 900]) {
    const ctxN = await browser.newContext({ viewport: { width, height: 700 }, locale: 'fr-FR', timezoneId: 'Europe/Paris', storageState: adminState });
    const n = await ctxN.newPage(); await watch(n, `${width} px`);
    for (const path of narrowPages) {
      await n.goto(BASE + path); await n.waitForLoadState('networkidle');
      const wide = await n.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (wide > 1) bad(`${width} px : ${path} défile de côté (${wide} px de trop)`);
    }
    ok(`${width} px : ${narrowPages.length} pages de l'espace agents vérifiées`);
    await ctxN.close();
  }

  // ------------------------------------------------------------------ TABLETTE ET TÉLÉPHONE : RÉGLAGES, TÂCHES, DURÉE
  // Relecture de la version candidate 0.7.0-rc2. Réglages par sujet : au clavier, aucun élément qui a le focus n'est
  // caché sous la barre « Enregistrer / Annuler » collée en bas de l'écran (WCAG 2.2, 2.4.11). « Que voulez-vous
  // faire ? » : liens de 44 px de haut. Formulaires des Disponibilités : « Autre durée [__] minutes » sur une ligne,
  // sans le cadre gris du navigateur ; horaires habituels qui changeraient la durée de créneaux déjà proposés :
  // avertissement avant d'enregistrer (choix du propriétaire du 1er décembre 2026).
  note('\n=== 5 bis. Tablette et téléphone : réglages au clavier, tâches, durée d\'un rendez-vous ===');
  const teacherId = py("import os,django;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();from core.models import Teacher;print(Teacher.objects.filter(active=True).order_by('pk').first().pk)");
  // Horaires habituels d'Inès Lambert le mardi de 14:00 à 16:00, en rendez-vous d'une heure (seed_demo) : passés en
  // durée habituelle (30 minutes), ils changeraient la durée de créneaux déjà proposés aux familles.
  const inesRule = () => py("import os,django;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();import datetime as dt;from core.models import WeeklyAvailability as W;r=W.objects.filter(teacher__display_name='Inès Lambert',weekday=1,start_time=dt.time(14)).first();print(f'{r.pk} {r.duration}' if r else '')");
  const inesTuesday = inesRule().split(' ')[0];
  const SIZES = [
    ['800×1280 (doigt)', { viewport: { width: 800, height: 1280 }, isMobile: true, hasTouch: true }],
    ['1280×800 (doigt)', { viewport: { width: 1280, height: 800 }, isMobile: true, hasTouch: true }],
    ['390×844 (doigt)', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
  ];
  for (const [size, options] of SIZES) {
    const ctxT = await browser.newContext({ ...options, locale: 'fr-FR', timezoneId: 'Europe/Paris', storageState: adminState });
    const t = await ctxT.newPage(); await watch(t, size);
    for (const subject of ['/gestion/administration/parametres/reservation', '/gestion/administration/parametres/etablissement', '/gestion/administration/donnees-et-securite/conservation']) {
      await t.goto(BASE + subject); await t.waitForLoadState('networkidle');
      const hidden = [];
      for (let i = 0; i < 60; i++) {
        await t.keyboard.press('Tab');
        // Défilement doux (scroll-behavior: smooth) : on attend que la page ne bouge plus avant de mesurer.
        let last = -1;
        for (let k = 0; k < 20; k++) {
          await t.waitForTimeout(80);
          const y = await t.evaluate(() => window.scrollY);
          if (y === last) break;
          last = y;
        }
        const r = await t.evaluate(() => {
          const el = document.activeElement;
          const bar = document.querySelector('.settings-form .form-actions');
          if (!el || el === document.body || !bar || bar.contains(el) || !el.closest('main')) return null;
          const e = el.getBoundingClientRect(); const b = bar.getBoundingClientRect();
          const covered = Math.max(0, Math.min(e.bottom, b.bottom) - Math.max(e.top, b.top));
          return covered > 0 ? `${el.tagName} ${el.name || el.textContent.trim().slice(0, 30)} (${Math.round(covered)} px)` : null;
        });
        if (r) hidden.push(r);
      }
      if (hidden.length === 0) ok(`${size} ${subject} : aucun élément qui a le focus sous « Enregistrer »`);
      else bad(`${size} ${subject} : focus caché sous la barre « Enregistrer » : ${hidden.slice(0, 4).join(' | ')}`);
    }
    await t.goto(BASE + '/gestion/administration/que-voulez-vous-faire'); await t.waitForLoadState('networkidle');
    const small = await t.locator('main .task-list a').evaluateAll((links) => links.filter((l) => l.getBoundingClientRect().height < 44).map((l) => `${l.textContent.trim()} ${Math.round(l.getBoundingClientRect().height)}`));
    if (small.length === 0) ok(`${size} « Que voulez-vous faire ? » : liens de 44 px au moins`); else bad(`${size} « Que voulez-vous faire ? » : liens trop petits ${JSON.stringify(small)}`);
    await t.goto(BASE + `/gestion/administration/disponibilites/${teacherId}/horaires/nouveau`); await t.waitForLoadState('networkidle');
    const duration = await t.evaluate(() => {
      const other = document.querySelector('input[name="duration_choice"][value="autre"]').getBoundingClientRect();
      const minutes = document.querySelector('input[name="duration"]').getBoundingClientRect();
      const group = getComputedStyle(document.getElementById('id_duration_choice'));
      return { sameLine: Math.abs((other.top + other.bottom) / 2 - (minutes.top + minutes.bottom) / 2) < 12, border: group.borderTopStyle };
    });
    if (duration.sameLine && duration.border === 'none') ok(`${size} durée d'un rendez-vous : « Autre durée [__] minutes » sur une ligne`);
    else bad(`${size} durée d'un rendez-vous : ${JSON.stringify(duration)}`);
    await axeCheck(t, `${size} ajouter des horaires habituels`);
    // Avant d'enregistrer des horaires habituels qui changeraient la durée de créneaux libres : avertissement, focus,
    // bouton « Enregistrer quand même » de 44 px. Premier envoi seulement : rien n'est enregistré.
    if (inesTuesday) {
      await t.goto(BASE + `/gestion/administration/disponibilites/horaires/${inesTuesday}`); await t.waitForLoadState('networkidle');
      await t.check('input[name="duration_choice"][value="habituelle"]', { force: true });
      await t.getByRole('button', { name: 'Enregistrer les modifications' }).click(); await t.waitForLoadState('networkidle');
      const warning = await t.evaluate(() => {
        const box = document.getElementById('changements-de-duree');
        const button = document.querySelector('button[name="confirmer"]');
        return {
          lines: box ? box.querySelectorAll('li').length : 0,
          focused: !!box && document.activeElement === box,
          button: button ? Math.round(button.getBoundingClientRect().height) : 0,
          wide: document.documentElement.scrollWidth - window.innerWidth,
        };
      });
      const saved = inesRule().split(' ')[1];
      if (warning.lines > 0 && warning.focused && warning.button >= 44 && warning.wide <= 1 && saved === '60') {
        ok(`${size} horaires habituels : avertissement avant d'enregistrer (${warning.lines} lignes, focus, bouton de ${warning.button} px), rien enregistré`);
      } else bad(`${size} avertissement des horaires habituels : ${JSON.stringify({ ...warning, saved })}`);
      await axeCheck(t, `${size} avertissement avant d'enregistrer des horaires habituels`);
    } else bad('horaires habituels du mardi d\'Inès Lambert introuvables (seed_demo)');
    await ctxT.close();
  }

  await browser.close();
  console.log('\n===== RÉSUMÉ : ' + problems.length + ' problème(s) =====');
  problems.forEach((p, i) => console.log(`${i + 1}. ${p}`));
  fs.writeFileSync(OUT + '/problems.json', JSON.stringify(problems, null, 1));
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error('ÉCHEC DU SCRIPT', e); process.exit(1); });
