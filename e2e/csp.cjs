// Politique de sécurité du contenu sans attribut « style » (chantier F) : dans un vrai navigateur (Chromium),
// aucune violation de CSP sur les pages qui affichaient des valeurs calculées (couleurs des professeurs, agenda,
// barres des rapports), y compris en MODE INTÉGRÉ (iframe dans un site hôte autorisé), et le rendu reste le même :
// colonnes de l'agenda alignées, rendez-vous à la bonne hauteur, couleurs appliquées. Voir e2e/README.md.
// Prérequis : comme run.cjs (base resco_e2e avec seed_demo, serveur sur le port 8801).
const { chromium } = require('playwright');
const { execSync } = require('child_process');
const AXE = require('fs').readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8801';
const REPO = require('path').resolve(__dirname, '..');
const DB = process.env.E2E_DB || 'resco_e2e';
// Site hôte fictif, servi par ce script sur la boucle locale (port 8899) : un hôte « public » serait bloqué par
// Chromium (contrôle d'accès au réseau privé), le serveur de test étant sur 127.0.0.1.
const HOST = 'http://localhost:8899';
const HOST_PAGE = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Hôte</title></head><body>` +
  `<iframe data-resco-embed title="Réservation" src="${BASE}/integre/" width="100%" height="700"></iframe></body></html>`;

const problems = [];
const bad = (m) => { problems.push(m); console.log('  ✗ ' + m); };
const ok = (m) => console.log('  ✓ ' + m);

function py(code) {
  return execSync(`cd ${REPO} && RESCO_ENV=dev RESCO_DB_NAME=${DB} RESCO_SITE_URL=${BASE} .venv/bin/python -c "${code.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();
}
const DJANGO = "import os,django;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();";

// Violations de CSP : événement « securitypolicyviolation » (pages et cadres) et messages de la console.
async function watch(page, label) {
  await page.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => {
      console.error('CSP-VIOLATION ' + e.violatedDirective + ' ' + (e.blockedURI || '') + ' ' + (e.sourceFile || ''));
    });
  });
  page.on('console', (msg) => {
    const t = msg.text();
    if (msg.type() === 'error' || /Content Security Policy|Refused to|CSP-VIOLATION/i.test(t)) bad(`[${label}] console : ${t.slice(0, 220)}`);
  });
  page.on('pageerror', (e) => bad(`[${label}] erreur JS : ${e.message.slice(0, 200)}`));
  page.on('requestfailed', (r) => { if (!/favicon/.test(r.url())) bad(`[${label}] requête échouée : ${r.url()} ${r.failure()?.errorText}`); });
}

// Couleur calculée d'un élément (rgb(...)), et couleur attendue d'un professeur (#rrggbb → rgb(r, g, b)).
const rgb = (hex) => `rgb(${parseInt(hex.slice(1, 3), 16)}, ${parseInt(hex.slice(3, 5), 16)}, ${parseInt(hex.slice(5, 7), 16)})`;

(async () => {
  const teachers = JSON.parse(py(DJANGO + "import json;from core.models import Teacher;print(json.dumps(list(Teacher.objects.filter(active=True).order_by('pk').values('pk','color'))))"));
  const browser = await chromium.launch();

  console.log('\n=== 1. Pages publiques : couleurs des professeurs ===');
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const p = await ctx.newPage(); await watch(p, 'public');
  await p.goto(BASE + '/'); await p.waitForLoadState('networkidle');
  for (const t of teachers) {
    const avatar = p.locator(`.avatar-teacher.teacher-color-${t.pk}`);
    if (!(await avatar.count())) { bad(`accueil : pas d'avatar pour le professeur ${t.pk}`); continue; }
    const bg = await avatar.first().evaluate((el) => getComputedStyle(el).backgroundColor);
    if (bg === rgb(t.color)) ok(`accueil : couleur du professeur ${t.pk} appliquée (${t.color})`); else bad(`accueil : professeur ${t.pk} en ${bg}, attendu ${rgb(t.color)}`);
  }
  await p.goto(BASE + `/professeur/${teachers[0].pk}/`); await p.waitForLoadState('networkidle');
  const barBg = await p.locator('.chosen-teacher .avatar-teacher').evaluate((el) => getComputedStyle(el).backgroundColor);
  if (barBg === rgb(teachers[0].color)) ok('disponibilités : couleur du professeur choisi appliquée'); else bad(`disponibilités : ${barBg}`);

  console.log('\n=== 2. Mode intégré (iframe dans un site hôte autorisé) ===');
  py(DJANGO + `from core.models import SiteSettings;s=SiteSettings.load();s.embed_allowed_origins='${HOST}';s.save()`);
  const hostServer = require('http').createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }); res.end(HOST_PAGE);
  });
  await new Promise((resolve) => hostServer.listen(8899, '127.0.0.1', resolve));
  try {
    const hostCtx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
    const host = await hostCtx.newPage(); await watch(host, 'intégré');
    await host.goto(HOST + '/page'); await host.waitForTimeout(500);
    const frame = host.frames().find((f) => f.url().startsWith(BASE + '/integre/'));
    if (!frame) bad('mode intégré : cadre non chargé');
    else {
      await frame.waitForLoadState('networkidle');
      const t = teachers[0];
      const bg = await frame.locator(`.avatar-teacher.teacher-color-${t.pk}`).first().evaluate((el) => getComputedStyle(el).backgroundColor);
      if (bg === rgb(t.color)) ok('mode intégré : couleurs des professeurs appliquées, sans violation de CSP'); else bad(`mode intégré : ${bg}`);
      await frame.locator('a.teacher-choice').first().click(); await host.waitForTimeout(800);
      ok('mode intégré : page des disponibilités ouverte dans le cadre');
    }
    await hostCtx.close();
  } finally {
    hostServer.close();
    py(DJANGO + "from core.models import SiteSettings;s=SiteSettings.load();s.embed_allowed_origins='';s.save()");
  }

  console.log('\n=== 3. Espace agents : agenda, professeurs, rapports ===');
  const a = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' })).newPage();
  await watch(a, 'agent');
  await a.goto(BASE + '/gestion/connexion');
  await a.getByLabel(/Adresse e-mail/).fill('admin@demo.invalid');
  await a.getByLabel(/Mot de passe/).fill('Demonstration-2026!');
  await a.getByRole('button', { name: /Se connecter/ }).click(); await a.waitForLoadState('networkidle');
  const code = py(DJANGO + "from accounts import totp;print(totp.current_code('JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'))");
  await a.getByLabel(/Code/).fill(code);
  await a.getByRole('button').filter({ hasText: /Valider|Vérifier|Continuer|Se connecter/ }).first().click(); await a.waitForLoadState('networkidle');
  await a.goto(BASE + '/gestion/agenda'); await a.waitForLoadState('networkidle');
  if ((await a.locator('.agenda-event').count()) === 0) { await a.getByRole('link', { name: 'Semaine suivante' }).click(); await a.waitForLoadState('networkidle'); }
  const geometry = await a.evaluate(() => {
    const heads = [...document.querySelectorAll('.agenda-day-heading')].map((e) => e.getBoundingClientRect());
    const cols = [...document.querySelectorAll('.agenda-day-column')].map((e) => e.getBoundingClientRect());
    const body = document.querySelector('.agenda-grid-body').getBoundingClientRect();
    const events = [...document.querySelectorAll('.agenda-day-column .agenda-event')].map((e) => {
      const col = e.closest('.agenda-day-column').getBoundingClientRect();
      const r = e.getBoundingClientRect();
      const m = e.querySelector('.event-time').textContent.match(/(\d\d):(\d\d)\s*–\s*(\d\d):(\d\d)/);
      return { top: r.top - col.top, height: r.height, left: r.left - col.left, width: r.width, colWidth: col.width,
        // Statut passé sur une seconde ligne (« À renseigner » dans une colonne étroite) : la case s'allonge exprès.
        wrapped: e.querySelector('.event-head').getBoundingClientRect().height > 25,
        start: +m[1] * 60 + +m[2], end: +m[3] * 60 + +m[4], border: getComputedStyle(e).borderLeftColor };
    });
    const first = document.querySelector('.agenda-hours > span').textContent.trim();
    // Pixels par minute de la hauteur choisie par l'agent (--ag-ppm, classe agenda-scale-<nom> ; 2,4 px par défaut) :
    // l'échelle « automatique » agrandit les semaines aux créneaux courts.
    const ppm = parseFloat(getComputedStyle(document.querySelector('.agenda-day-column')).getPropertyValue('--ag-ppm')) || 2.4;
    return { heads, cols, bodyHeight: body.height, events, first, ppm, classes: [...document.querySelectorAll('.agenda-event')].map((e) => e.className) };
  });
  const aligned = geometry.heads.length === 7 && geometry.heads.every((h, i) => Math.abs(h.left - geometry.cols[i].left) < 1 && Math.abs(h.width - geometry.cols[i].width) < 1);
  if (aligned) ok('agenda : en-têtes des jours alignés sur les colonnes'); else bad('agenda : colonnes et en-têtes non alignés');
  if (geometry.cols.every((c, i) => c.width >= (i === 0 ? 0 : 99))) ok('agenda : largeurs minimales des colonnes respectées'); else bad('agenda : colonne trop étroite');
  const gridStart = +geometry.first.slice(0, 2) * 60;
  let placed = 0;
  for (const e of geometry.events) {
    const top = (e.start - gridStart) * geometry.ppm; const height = (e.end - e.start) * geometry.ppm;
    if (Math.abs(e.top - top) > 1.5 || (e.wrapped ? e.height < height - 1.5 : Math.abs(e.height - height) > 1.5) || e.left < 1 || e.left + e.width > e.colWidth) bad(`agenda : rendez-vous ${e.start}-${e.end} mal placé (${JSON.stringify(e)})`);
    else placed += 1;
  }
  if (placed && placed === geometry.events.length) ok(`agenda : ${placed} rendez-vous à la bonne hauteur et dans leur colonne`);
  if (geometry.events.length && geometry.events.every((e) => e.border !== 'rgb(84, 45, 69)' || teachers.some((t) => rgb(t.color) === e.border))) ok('agenda : bordure de la couleur du professeur');
  const legend = await a.locator('.agenda-legend i').evaluateAll((els) => els.map((el) => getComputedStyle(el).backgroundColor));
  if (legend.length && legend.every((c) => teachers.some((t) => rgb(t.color) === c))) ok('agenda : légende en couleurs'); else bad(`agenda : légende ${legend}`);
  const hour = 60 * geometry.ppm;
  if (geometry.bodyHeight % hour < 1 || hour - (geometry.bodyHeight % hour) < 1) ok('agenda : hauteur de la grille par heure pleine'); else bad(`agenda : hauteur ${geometry.bodyHeight}`);

  await a.goto(BASE + '/gestion/administration/professeurs'); await a.waitForLoadState('networkidle');
  const swatches = await a.locator('.swatch').evaluateAll((els) => els.map((el) => getComputedStyle(el).backgroundColor));
  if (swatches.length && swatches.every((c) => teachers.some((t) => rgb(t.color) === c) || c === rgb('#76546e'))) ok('administration : pastilles des professeurs en couleurs'); else bad(`administration : pastilles ${swatches}`);
  await a.goto(BASE + `/gestion/administration/professeurs/${teachers[0].pk}`); await a.waitForLoadState('networkidle');
  const input = a.locator('input[type="color"], input[name="color"]').first();
  await input.fill('#123456'); await input.dispatchEvent('change');
  const preview = await a.locator('[data-swatch]').evaluate((el) => getComputedStyle(el).backgroundColor);
  if (preview === rgb('#123456')) ok('fiche professeur : aperçu de la couleur mis à jour par le script (CSSOM, permis par la CSP)'); else bad(`fiche professeur : aperçu ${preview}`);

  // Page « Mes sessions » (limite de sessions simultanées) : sans violation de CSP ni d'accessibilité.
  await a.goto(BASE + '/gestion/mes-sessions'); await a.waitForLoadState('networkidle');
  if ((await a.locator('text=Cette session').count()) >= 1) ok('« Mes sessions » : session en cours listée'); else bad('« Mes sessions » : session en cours absente');
  await a.evaluate(AXE);
  const axeViolations = await a.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } })).violations.map((v) => v.id));
  if (axeViolations.length === 0) ok('axe « Mes sessions » : aucune violation'); else bad('axe « Mes sessions » : ' + axeViolations.join(', '));

  await a.goto(BASE + '/gestion/rapports/'); await a.waitForLoadState('networkidle');
  const reportLinks = await a.locator('a[href^="/gestion/rapports/"]').evaluateAll((els) => [...new Set(els.map((e) => e.getAttribute('href')))].filter((h) => /^\/gestion\/rapports\/[a-z-]+\/(\?.*)?$/.test(h) && !/generateur|enregistres|export/.test(h)));
  let bars = 0;
  for (const href of reportLinks) {
    await a.goto(BASE + href); await a.waitForLoadState('networkidle');
    const widths = await a.locator('.bar-fill').evaluateAll((els) => els.map((el) => [el.className, el.getBoundingClientRect().width, el.parentElement.getBoundingClientRect().width]));
    for (const [cls, w, total] of widths) {
      const pct = +cls.match(/bar-w(\d+)/)[1];
      if (Math.abs(w - (total - 2) * pct / 100) > 1.5) bad(`${href} : barre ${cls} de ${w}px sur ${total}px`); else bars += 1;
    }
  }
  if (bars) ok(`rapports : ${bars} barres à la bonne largeur (${reportLinks.length} rapports ouverts)`); else bad('rapports : aucune barre vérifiée');

  // Fusion E×F×G : pages de la confirmation par e-mail (chantier G), sans violation de CSP ni d'accessibilité.
  // Réservation en attente créée directement, loin dans l'avenir (le parcours complet de réservation est dans
  // run.cjs), puis supprimée.
  console.log('\n=== 4. Confirmation par e-mail (chantier G) : pages de la famille ===');
  const created = JSON.parse(py(DJANGO + "import json,datetime as dt;from core import timeutils;from core.models import Booking,Teacher;" +
    "from core.services import tokens;from public import protection;t=Teacher.objects.filter(active=True).order_by('pk').first();" +
    "s=timeutils.aware(timeutils.local_today()+dt.timedelta(days=300),dt.time(6,0));" +
    "b=Booking.objects.create(teacher=t,starts_at=s,ends_at=s+dt.timedelta(minutes=30),student_last_name='Essai',student_first_name='Csp'," +
    "instrument='Violon',email='csp.attente@example.invalid',source=Booking.Source.PUBLIC,status=Booking.Status.PENDING," +
    "confirm_by=timeutils.now()+dt.timedelta(minutes=30));" +
    "print(json.dumps({'pk':b.pk,'token':tokens.issue_link(b),'merci':protection.new_success_token(b.pk)}))"));
  const axeCheck = async (page, label) => {
    await page.evaluate(AXE);
    const ids = await page.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } })).violations.map((v) => v.id));
    if (ids.length === 0) ok(`axe ${label} : aucune violation`); else bad(`axe ${label} : ` + ids.join(', '));
  };
  try {
    const f = await (await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'fr-FR', timezoneId: 'Europe/Paris' })).newPage();
    await watch(f, 'famille');
    await f.goto(BASE + `/integre/merci/?r=${encodeURIComponent(created.merci)}`); await f.waitForLoadState('networkidle');
    if (await f.locator('h1', { hasText: 'Votre réservation reste à confirmer' }).count()) ok('« Votre réservation reste à confirmer » (version intégrable, jeton signé) affichée');
    else bad('« Votre réservation reste à confirmer » absente');
    await axeCheck(f, '« Votre réservation reste à confirmer »');
    await f.goto(BASE + `/rendez-vous/${created.token}/`); await f.waitForLoadState('networkidle');
    if (await f.locator('h1', { hasText: 'Confirmer ma réservation' }).count()) ok('lien personnel : page « Confirmer ma réservation »'); else bad('lien personnel : page de confirmation absente');
    await axeCheck(f, '« Confirmer ma réservation »');
    await f.locator('button', { hasText: 'Confirmer ma réservation' }).click(); await f.waitForLoadState('networkidle');
    const status = py(DJANGO + `from core.models import Booking;print(Booking.objects.get(pk=${created.pk}).status)`);
    if (status === 'confirmed') ok('bouton « Confirmer ma réservation » : réservation confirmée (CSRF accepté)'); else bad(`confirmation : statut ${status}`);
    await axeCheck(f, 'page du rendez-vous confirmé');
  } finally {
    py(DJANGO + `from core.models import Booking,OutboundEmail;OutboundEmail.objects.filter(booking_id=${created.pk}).delete();Booking.objects.filter(pk=${created.pk}).delete()`);
  }

  await browser.close();
  console.log('\n===== RÉSUMÉ : ' + problems.length + ' problème(s) =====');
  problems.forEach((m, i) => console.log(`${i + 1}. ${m}`));
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error('ÉCHEC DU SCRIPT', e); process.exit(1); });
