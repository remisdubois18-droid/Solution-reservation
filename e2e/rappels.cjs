// Rappels de l'espace agents dans Chromium (version 0.6.2) : cloche de l'en-tête, fenêtre de rappel en bas à droite
// qui s'ouvre seule sans prendre le focus, titre de l'onglet, annonce aux lecteurs d'écran, « Rappeler dans »,
// « Ignorer » et « Ouvrir » gardés pour le compte (second poste), raccourci clavier, son au choix, téléphone (390 px),
// audit axe-core, aucune erreur JavaScript ni violation CSP. Voir e2e/README.md.
//
// Prépare elle-même deux rappels pour le compte de démonstration alice@demo.invalid : un dû tout de suite, un autre
// une minute plus tard (la fenêtre doit s'ouvrir seule, page ouverte).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8801';
const OUT = process.env.E2E_OUT || __dirname + '/shots';
const REPO = path.resolve(__dirname, '..');
const DB = process.env.E2E_DB || 'resco_e2e';
const CHROMIUM = process.env.E2E_CHROMIUM || undefined;
const AXE = fs.readFileSync(__dirname + '/node_modules/axe-core/axe.min.js', 'utf8');
fs.mkdirSync(OUT, { recursive: true });

const problems = [];
const note = (m) => console.log(m);
const bad = (m) => { problems.push(m); console.log('  ✗ ' + m); };
const ok = (m) => console.log('  ✓ ' + m);
const check = (condition, message, detail) => (condition ? ok(message) : bad(message + (detail ? ' : ' + detail : '')));

function shell(code) {
  return execSync(`cd ${REPO} && RESCO_ENV=dev RESCO_DB_NAME=${DB} .venv/bin/python manage.py shell -v 0`, {
    input: code, encoding: 'utf8',
  }).trim();
}
function totp() {
  return shell("from accounts import totp\nprint(totp.current_code('JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'))");
}

// Deux rappels pour Alice : rendez-vous dans 15 minutes (rappel « 15 minutes avant », dû tout de suite) et créneau
// personnel dans 61 minutes (rappel « 1 heure avant », dû dans une minute).
// Le rendez-vous « Léa Rappel » doit commencer dans 15 minutes pour que son rappel soit dû tout de suite. Si un autre
// rendez-vous d'Alice occupe déjà ces heures (celui que run.cjs vient de réserver, par exemple, quand les scénarios
// tournent l'un après l'autre sur la même base), il est d'abord annulé par core.services.booking, sans e-mail à la
// famille : sinon la contrainte booking_no_overlap arrêterait le scénario sur une erreur qui ne vient pas de
// l'application. Base de démonstration seulement (données fictives).
function prepare() {
  const out = shell(`
import datetime as dt
from core import timeutils
from core.models import AgendaReminder, AgendaReminderState, AgendaDisplay, Booking, PersonalSlot, StaffUser
from core.services.booking import Actor, cancel_booking
user = StaffUser.objects.get(email="alice@demo.invalid")
teacher = user.teacher
now = timeutils.now()
AgendaReminder.objects.filter(user=user).delete()
AgendaReminderState.objects.filter(user=user).delete()
AgendaDisplay.objects.filter(user=user).update(reminder_sound=False)
PersonalSlot.objects.filter(teacher=teacher, title="Réunion pédagogique").delete()
Booking.objects.filter(teacher=teacher, student_last_name="Rappel").delete()
start = now + dt.timedelta(minutes=14, seconds=30)
end = start + dt.timedelta(minutes=30)
freed = []
for other in Booking.objects.filter(teacher=teacher, starts_at__lt=end, ends_at__gt=start).exclude(
        status__in=Booking.FREEING_STATUSES):
    cancel_booking(booking_id=other.pk, expected_version=other.version, notify_family=False, now=now,
        actor=Actor.system("Préparation du scénario des rappels"), reason="Préparation du scénario des rappels")
    freed.append(str(other.pk))
print("libere:" + ",".join(freed))
booking = Booking.objects.create(teacher=teacher, starts_at=start, ends_at=end,
    student_last_name="Rappel", student_first_name="Léa", instrument="Piano", email="lea.rappel@example.invalid")
AgendaReminder.objects.create(user=user, booking=booking, minutes=15)
later = now + dt.timedelta(minutes=61)
slot = PersonalSlot.objects.create(teacher=teacher, starts_at=later, ends_at=later + dt.timedelta(hours=1),
    title="Réunion pédagogique", created_by=user)
AgendaReminder.objects.create(user=user, personal_slot=slot, minutes=60)
print(booking.pk)
`);
  const [freedLine, bookingId] = out.split('\n').map((line) => line.trim());
  const freed = freedLine.replace('libere:', '');
  if (freed) note(`Préparation : rendez-vous d'Alice annulés pour libérer l'heure du rappel (n° ${freed}).`);
  return bookingId;
}

function states() {
  return JSON.parse(shell(`
import json
from core.models import AgendaReminderState
print(json.dumps([[s.key, bool(s.done_at), bool(s.snoozed_until)] for s in AgendaReminderState.objects.filter(user__email="alice@demo.invalid")]))
`));
}

async function watch(page, label) {
  page.on('console', (msg) => {
    const t = msg.text();
    if (/^Failed to load resource/.test(t)) return; // relevé avec son adresse ci-dessous
    if (msg.type() === 'error' || /Content Security Policy|Refused to/i.test(t)) bad(`[${label}] console : ${t.slice(0, 200)}`);
  });
  page.on('response', (r) => { if (r.status() >= 400 && !/favicon/.test(r.url())) bad(`[${label}] ${r.status()} ${r.url()}`); });
  page.on('pageerror', (e) => bad(`[${label}] erreur JS : ${e.message.slice(0, 200)}`));
}

async function axeCheck(page, name) {
  await page.evaluate(AXE);
  const result = await page.evaluate(async () => {
    const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
    return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.slice(0, 3).map((n) => n.target.join(' ')) }));
  });
  if (result.length === 0) ok(`axe ${name} : aucune violation`);
  for (const v of result) bad(`axe ${name} [${v.impact}] ${v.id} — ${v.help} → ${v.nodes.join(' | ')}`);
}

async function login(browser, viewport, previousCode) {
  const ctx = await browser.newContext({ viewport, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const page = await ctx.newPage();
  await watch(page, `agent ${viewport.width}px`);
  await page.goto(BASE + '/gestion/connexion');
  await page.getByLabel(/Adresse e-mail/).fill('alice@demo.invalid');
  await page.getByLabel(/Mot de passe/).fill('Demonstration-2026!');
  await page.getByRole('button', { name: /Se connecter/ }).click();
  await page.waitForLoadState('networkidle');
  let code = totp();
  // Un code déjà utilisé est refusé : on attend le suivant.
  for (let i = 0; i < 40 && code === previousCode; i++) { await page.waitForTimeout(1000); code = totp(); }
  await page.getByLabel(/Code/).fill(code);
  await page.getByRole('button').filter({ hasText: /Valider|Vérifier|Continuer|Se connecter/ }).first().click();
  await page.waitForLoadState('networkidle');
  return { ctx, page, code };
}

(async () => {
  const browser = await chromium.launch(CHROMIUM ? { executablePath: CHROMIUM } : {});
  const bookingId = prepare();

  note('\n=== 1. Ordinateur (1280 px) : rappel dû à l\'ouverture ===');
  const first = await login(browser, { width: 1280, height: 900 });
  const a = first.page;
  // Page d'arrivée après la connexion : le rappel est annoncé une fois.
  await a.waitForSelector('#rappels-fenetre:not([hidden])', { timeout: 15000 }).catch(() => {});
  await a.waitForTimeout(400);
  const announced = await a.locator('#rappels-annonce').textContent();
  check(/Rappel : .*Léa Rappel – Piano/.test(announced), 'annonce aux lecteurs d\'écran', announced);
  // Une autre page : la fenêtre est toujours là, sans nouvelle annonce.
  await a.goto(BASE + '/gestion/reservations');
  await a.waitForSelector('#rappels-fenetre:not([hidden])', { timeout: 15000 }).catch(() => {});
  check(await a.locator('#rappels-fenetre').isVisible(), 'la fenêtre de rappel s\'ouvre seule, sur toutes les pages');
  const focusInside = await a.evaluate(() => document.getElementById('rappels-fenetre').contains(document.activeElement));
  check(!focusInside, 'la fenêtre ne prend pas le focus');
  check(/^\(1\) Rappel – /.test(await a.title()), 'titre de l\'onglet « (1) Rappel – … »', await a.title());
  check((await a.locator('#rappels-cloche').evaluate((e) => e.tagName)) === 'BUTTON', 'la cloche devient un bouton');
  check((await a.locator('.reminder-badge').innerText()) === '1', 'pastille « 1 »');
  const windowText = await a.locator('#rappels-fenetre').innerText();
  check(/1 rappel/.test(windowText) && /Léa Rappel – Piano/.test(windowText) && /Dans 1[45] minutes/.test(windowText), 'contenu de la fenêtre', windowText.replace(/\s+/g, ' '));
  await a.waitForTimeout(400);
  check(!(await a.locator('#rappels-annonce').textContent()), 'pas de seconde annonce du même rappel');
  const box = await a.locator('#rappels-fenetre').boundingBox();
  check(box && box.x + box.width > 1240 && box.y + box.height > 860, 'fenêtre en bas à droite', JSON.stringify(box));
  await a.screenshot({ path: `${OUT}/rappels-01-fenetre.png` });
  await axeCheck(a, 'page avec la fenêtre de rappel');

  note('\n=== 2. Cloche : liste du jour ===');
  await a.locator('#rappels-cloche').click();
  check(await a.locator('#rappels-liste').isVisible(), 'la cloche ouvre la liste du jour');
  check((await a.locator('#rappels-cloche').getAttribute('aria-expanded')) === 'true', 'aria-expanded="true"');
  const panelText = await a.locator('#rappels-liste').innerText();
  check(/Léa Rappel – Piano/.test(panelText) && /Réunion pédagogique/.test(panelText) && /Ouvrir/.test(panelText), 'les rappels du jour, vus ou non, avec « Ouvrir »', panelText.replace(/\s+/g, ' '));
  await a.screenshot({ path: `${OUT}/rappels-02-cloche.png` });
  await axeCheck(a, 'liste de la cloche');
  await a.keyboard.press('Escape');
  check(await a.locator('#rappels-liste').isHidden(), 'Échap referme la liste');

  note('\n=== 3. Raccourci clavier ===');
  await a.locator('h1').click();
  await a.keyboard.press('Alt+Shift+R');
  const focused = await a.evaluate(() => document.activeElement && document.activeElement.closest('#rappels-fenetre') ? document.activeElement.textContent : '');
  check(/Ouvrir/.test(focused), 'Alt + Maj + R mène au premier bouton de la fenêtre', focused);
  await a.keyboard.press('Escape');

  note('\n=== 4. Le second rappel arrive, page ouverte ===');
  await a.waitForFunction(() => document.querySelectorAll('#rappels-fenetre .reminder-item').length === 2, null, { timeout: 100000 })
    .then(() => ok('le second rappel s\'ajoute à la même fenêtre'))
    .catch(() => bad('le second rappel n\'est pas arrivé'));
  check(/^\(2\) Rappel – /.test(await a.title()), 'titre « (2) Rappel – … »', await a.title());
  check(/2 rappels/.test(await a.locator('.reminder-window-title').innerText()), 'titre « 2 rappels »');
  await a.screenshot({ path: `${OUT}/rappels-03-deux-rappels.png` });

  note('\n=== 5. Rappeler dans 5 min, puis Ignorer ===');
  const slotItem = a.locator('.reminder-item', { hasText: 'Réunion pédagogique' });
  await slotItem.getByRole('button', { name: /Rappeler dans/ }).click();
  await slotItem.getByRole('button', { name: '5 min', exact: true }).click();
  await a.waitForTimeout(800);
  check((await a.locator('#rappels-fenetre .reminder-item').count()) === 1, 'le rappel reporté quitte la fenêtre');
  check(states().some((s) => s[0].startsWith('personal-') && s[2] && !s[1]), 'report enregistré sur le serveur');
  await a.locator('.reminder-item').getByRole('button', { name: /Ignorer/ }).click();
  await a.waitForTimeout(800);
  check(await a.locator('#rappels-fenetre').isHidden(), 'plus rien à traiter : la fenêtre se ferme');
  check(!/Rappel – /.test(await a.title()), 'titre de l\'onglet rendu', await a.title());
  check(await a.locator('.reminder-badge').isHidden(), 'pastille cachée');
  check(states().some((s) => s[0].startsWith('booking-') && s[1]), 'rappel ignoré enregistré sur le serveur');

  note('\n=== 6. Second poste du même agent : rien ne revient ===');
  const second = await login(browser, { width: 1280, height: 900 }, first.code);
  const b = second.page;
  await b.goto(BASE + '/gestion/agenda'); await b.waitForTimeout(1500);
  check(await b.locator('#rappels-fenetre').isHidden(), 'ni le rappel ignoré ni le reporté ne s\'affichent sur l\'autre poste');
  await b.locator('#rappels-cloche').click();
  check(/Vu/.test(await b.locator('#rappels-liste').innerText()) && /Reporté à/.test(await b.locator('#rappels-liste').innerText()), 'la cloche de l\'autre poste les montre « Vu » et « Reporté à … »');

  note('\n=== 7. « Ouvrir » mène au rendez-vous ===');
  await b.locator('#rappels-liste .reminder-panel-item', { hasText: 'Léa Rappel' }).getByRole('button', { name: /Ouvrir/ }).click();
  await b.waitForLoadState('networkidle');
  check(b.url().includes(`/gestion/reservations/${bookingId}/`), '« Ouvrir » ouvre le détail du rendez-vous', b.url());

  note('\n=== 8. Son au choix (Personnaliser mon agenda) ===');
  await b.goto(BASE + '/gestion/agenda/personnaliser/');
  const sound = b.getByLabel(/petit son/);
  check(!(await sound.isChecked()), 'son coupé par défaut');
  check(await b.locator('#rappels-tester-son').isVisible(), 'bouton « Écouter le son » montré par le script');
  await b.locator('#rappels-tester-son').click();
  await b.waitForTimeout(500);
  await axeCheck(b, 'Personnaliser mon agenda');

  note('\n=== 9. Pages des familles : ni cloche ni fenêtre ===');
  await b.goto(BASE + '/');
  check((await b.locator('#rappels-cloche, #rappels-fenetre').count()) === 0, 'rien sur la page d\'accueil des familles');

  note('\n=== 10. Téléphone (390 px) ===');
  prepare();
  const phone = await login(browser, { width: 390, height: 844 }, second.code);
  const p = phone.page;
  await p.goto(BASE + '/gestion/agenda');
  await p.waitForSelector('#rappels-fenetre:not([hidden])', { timeout: 10000 }).catch(() => {});
  const pbox = await p.locator('#rappels-fenetre').boundingBox();
  check(pbox && Math.round(pbox.x) === 0 && Math.round(pbox.width) === 390 && Math.round(pbox.y + pbox.height) === 844, 'fenêtre en bas, sur toute la largeur', JSON.stringify(pbox));
  const scroll = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(scroll <= 0, 'pas de défilement horizontal', String(scroll));
  await p.screenshot({ path: `${OUT}/rappels-04-telephone.png` });
  await axeCheck(p, 'téléphone avec la fenêtre');
  await p.locator('#rappels-cloche').click();
  await p.screenshot({ path: `${OUT}/rappels-05-telephone-cloche.png` });
  await axeCheck(p, 'téléphone, liste de la cloche');

  note('\n=== 11. Sans script : la cloche est un lien vers « Mes rappels » ===');
  const noJs = await browser.newContext({ viewport: { width: 1280, height: 900 }, javaScriptEnabled: false, storageState: await phone.ctx.storageState() });
  const n = await noJs.newPage();
  await n.goto(BASE + '/gestion/agenda');
  check((await n.locator('#rappels-cloche').evaluate((e) => e.tagName + ' ' + e.getAttribute('href'))) === 'A /gestion/rappels/', 'lien vers /gestion/rappels/');
  await n.locator('#rappels-cloche').click(); await n.waitForLoadState('networkidle');
  check(/Mes rappels/.test(await n.locator('h1').innerText()), 'page « Mes rappels »');
  await n.getByRole('button', { name: '15 min' }).first().click(); await n.waitForLoadState('networkidle');
  check(/Rappel reporté à/.test(await n.locator('#notifications').innerText()), 'report sans script');
  await n.screenshot({ path: `${OUT}/rappels-06-sans-script.png`, fullPage: true });
  await noJs.close();
  await p.goto(BASE + '/gestion/rappels/');
  await axeCheck(p, 'page « Mes rappels » (téléphone)');

  await browser.close();
  note(`\n${problems.length ? problems.length + ' problème(s)' : 'Aucun problème'}.`);
  process.exit(problems.length ? 1 : 0);
})();
