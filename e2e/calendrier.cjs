// Bande des jours (réservation en ligne, version intégrable, lien personnel) : couleurs RÉELLEMENT rendues dans
// Chromium, pour chaque état d'un jour, à la souris, au clavier et au toucher.
//
// Constat corrigé (audit du 27 novembre 2026) : le pointeur posé sur le jour choisi passait son fond à #fbf9fb, le
// numéro et le nombre de créneaux restant blancs (1,05:1). Ce scénario mesure, avec getComputedStyle et le fond
// effectivement peint sous chaque texte (fonds des parents composés), les états normal, survolé, choisi, choisi et
// survolé, focus clavier (Tab), focus et survol, « après un appui au doigt » (survol collant des tablettes) et sans
// créneau, à 1280 × 900 (souris), 390 × 844 (téléphone tactile), 800 × 1280 et 1280 × 800 (tablette 10 pouces
// tactile). Il échoue si :
// - un texte du jour (nom, numéro, nombre de créneaux libres, étoile et nombre « Déjà réservé ») est sous 4,5:1 ;
// - la bordure d'un jour proposé (lien) est sous 3:1 sur le fond autour, ou le contour de focus sous 3:1 / 2 px ;
// - le jour choisi n'a pas de repère autre que la couleur (barre sous ses chiffres) ;
// - la page défile de côté.
//
// Utilisation :
//   node e2e/calendrier.cjs <dossier>   pages déjà rendues par Django (public/tests/test_calendrier_couleurs_js.py) :
//                                       fichiers *.html du dossier, feuilles de style lues dans le dépôt ;
//   E2E_BASE=http://127.0.0.1:8801 CAL_PAGES='/professeur/4/?semaine=…&jour=…,/integre/professeur/4/?…' \
//     node e2e/calendrier.cjs           contre un serveur de démonstration.
// Sortie 0 si tout va bien ; le détail des mesures est écrit sur la sortie (et dans CAL_REPORT, fichier JSON, si
// la variable est donnée). E2E_CHROMIUM : navigateur déjà installé.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const REPO = path.resolve(__dirname, '..');
const ORIGIN = 'http://resco.test';
const MODULES = ['core', 'public', 'personal', 'staff', 'accounts', 'administration', 'reports', 'notifications'];
const problems = [];
const report = {};
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const ok = (message) => console.log('  ok  ' + message);

const VIEWPORTS = [
  { name: 'ordinateur 1280×900 (souris)', viewport: { width: 1280, height: 900 } },
  { name: 'téléphone 390×844 (toucher)', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
  { name: 'tablette portrait 800×1280 (toucher)', viewport: { width: 800, height: 1280 }, hasTouch: true },
  { name: 'tablette paysage 1280×800 (toucher)', viewport: { width: 1280, height: 800 }, hasTouch: true },
];

function staticFile(pathname) {
  // /static/<application>/<fichier> : <module>/static/<application>/<fichier> dans le dépôt.
  const rest = pathname.replace(/^\/static\//, '');
  if (rest.includes('..')) return null;
  for (const module of MODULES) {
    const file = path.join(REPO, module, 'static', rest);
    if (fs.existsSync(file)) return file;
  }
  return null;
}

function pagesToVisit() {
  const dir = process.argv[2];
  if (dir) {
    return fs.readdirSync(dir).filter((name) => name.endsWith('.html')).sort().map((name) => ({
      label: name.replace(/\.html$/, ''), url: `${ORIGIN}/${name}`, body: fs.readFileSync(path.join(dir, name), 'utf8'),
    }));
  }
  const base = process.env.E2E_BASE || 'http://127.0.0.1:8801';
  return (process.env.CAL_PAGES || '').split(',').filter(Boolean).map((page) => ({ label: page, url: base + page }));
}

// Mesures dans la page : couleurs calculées, fond effectivement peint (fonds des parents composés), contrastes.
function measureInPage(selector) {
  const parse = (value) => {
    const m = value && value.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const over = (top, under) => ({
    r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a),
    b: top.b * top.a + under.b * (1 - top.a), a: 1,
  });
  const backgroundUnder = (element) => {
    const layers = [];
    for (let node = element; node; node = node.parentElement) {
      const color = parse(getComputedStyle(node).backgroundColor);
      if (color && color.a > 0) { layers.push(color); if (color.a >= 1) break; }
    }
    return layers.reverse().reduce((under, top) => over(top, under), { r: 255, g: 255, b: 255, a: 1 });
  };
  const luminance = (c) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const ratio = (a, b) => {
    const [x, y] = [luminance(a), luminance(b)].sort((m, n) => n - m);
    return Math.round(((x + 0.05) / (y + 0.05)) * 100) / 100;
  };
  const hex = (c) => '#' + [c.r, c.g, c.b].map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
  const element = document.querySelector(selector);
  if (!element) return null;
  const style = getComputedStyle(element);
  const background = backgroundUnder(element);
  const around = backgroundUnder(element.parentElement);
  const texts = {};
  for (const [name, part] of [['jour', '.day-name'], ['numero', '.day-number'], ['libres', '.day-count'],
    ['deja_reserve', '.day-reserved']]) {
    const node = element.querySelector(part);
    if (!node) continue;
    const color = over(parse(getComputedStyle(node).color), backgroundUnder(node));
    texts[name] = { couleur: hex(color), fond: hex(backgroundUnder(node)), contraste: ratio(color, backgroundUnder(node)),
      opacite: getComputedStyle(node).opacity };
  }
  const border = parse(style.borderTopColor);
  const outline = style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0
    ? { couleur: hex(parse(style.outlineColor)), largeur: style.outlineWidth,
      contraste: ratio(over(parse(style.outlineColor), around), around) }
    : null;
  const after = getComputedStyle(element, '::after');
  return {
    fond: hex(background), autour: hex(around), fond_contre_autour: ratio(background, around),
    bordure: { couleur: hex(over(border, around)), style: style.borderTopStyle, largeur: style.borderTopWidth,
      contraste: ratio(over(border, around), around) },
    contour_focus: outline,
    barre_jour_choisi: after.content !== 'none' && after.display !== 'none' && parseFloat(after.borderTopWidth) > 0,
    focus_visible: element.matches(':focus-visible'),
    textes: texts,
  };
}

function check(where, state, m, { link = true, selected = false, focus = false } = {}) {
  if (!m) { bad(`${where} — ${state} : jour introuvable`); return; }
  for (const [name, t] of Object.entries(m.textes)) {
    if (t.contraste < 4.5) bad(`${where} — ${state} : texte « ${name} » ${t.couleur} sur ${t.fond} = ${t.contraste}:1 (< 4,5)`);
  }
  if (link && !selected && m.bordure.contraste < 3) {
    bad(`${where} — ${state} : bordure ${m.bordure.couleur} = ${m.bordure.contraste}:1 sur ${m.autour} (< 3)`);
  }
  if (selected && m.fond_contre_autour < 3) bad(`${where} — ${state} : fond du jour choisi ${m.fond_contre_autour}:1 (< 3)`);
  if (selected && !m.barre_jour_choisi) bad(`${where} — ${state} : le jour choisi n'a pas de barre (couleur seule)`);
  if (focus) {
    if (!m.contour_focus) bad(`${where} — ${state} : aucun contour de focus`);
    else if (m.contour_focus.contraste < 3 || parseFloat(m.contour_focus.largeur) < 2) {
      bad(`${where} — ${state} : contour de focus ${m.contour_focus.couleur} ${m.contour_focus.largeur} = ${m.contour_focus.contraste}:1`);
    }
    if (!m.focus_visible) bad(`${where} — ${state} : le focus clavier n'est pas « visible » (:focus-visible)`);
  }
}

async function focusByKeyboard(page, selector) {
  await page.evaluate(() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); });
  await page.mouse.move(0, 0);
  for (let i = 0; i < 80; i++) {
    await page.keyboard.press('Tab');
    if (await page.evaluate((s) => document.activeElement === document.querySelector(s), selector)) return i + 1;
  }
  return 0;
}

(async () => {
  const pages = pagesToVisit();
  if (!pages.length) { console.log('Aucune page à vérifier (dossier ou CAL_PAGES).'); process.exit(2); }
  const options = process.env.E2E_CHROMIUM ? { executablePath: process.env.E2E_CHROMIUM } : {};
  const browser = await chromium.launch(options);
  try {
    for (const target of pages) {
      for (const device of VIEWPORTS) {
        const where = `${target.label} · ${device.name}`;
        console.log(where);
        const context = await browser.newContext({ ...device, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
        const page = await context.newPage();
        page.on('pageerror', (error) => bad(`${where} : erreur JavaScript ${error.message}`));
        if (target.body) {
          await page.route(ORIGIN + '/**', async (route) => {
            const url = new URL(route.request().url());
            if (url.pathname.startsWith('/static/')) {
              const file = staticFile(url.pathname);
              if (!file) return route.fulfill({ status: 404, body: '' });
              const type = file.endsWith('.css') ? 'text/css' : file.endsWith('.js') ? 'application/javascript' : 'image/svg+xml';
              return route.fulfill({ status: 200, contentType: type, body: fs.readFileSync(file) });
            }
            if (url.pathname.endsWith('.css')) return route.fulfill({ status: 200, contentType: 'text/css', body: '' });
            // Toute autre adresse (un jour de la bande, un horaire) : la même page, pour rester sur place.
            return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: target.body });
          });
        }
        await page.goto(target.url);
        await page.waitForLoadState('networkidle');
        const selected = '.week-strip .day-button.selected';
        const normal = '.week-strip a.day-button:not(.selected)';
        const disabled = '.week-strip .day-button.is-disabled';
        const result = {};
        result.normal = await page.evaluate(measureInPage, normal);
        check(where, 'normal', result.normal);
        result.choisi = await page.evaluate(measureInPage, selected);
        check(where, 'choisi', result.choisi, { selected: true });
        result.sans_creneau = await page.evaluate(measureInPage, disabled);
        if (result.sans_creneau) check(where, 'sans créneau', result.sans_creneau, { link: false });
        await page.hover(normal);
        result.survole = await page.evaluate(measureInPage, normal);
        check(where, 'survolé', result.survole);
        await page.hover(selected);
        result.choisi_survole = await page.evaluate(measureInPage, selected);
        check(where, 'choisi et survolé', result.choisi_survole, { selected: true });
        if (result.sans_creneau) {
          await page.hover(disabled);
          result.sans_creneau_survole = await page.evaluate(measureInPage, disabled);
          check(where, 'sans créneau survolé', result.sans_creneau_survole, { link: false });
          if (result.sans_creneau_survole.fond !== result.sans_creneau.fond) {
            bad(`${where} — un jour sans créneau change d'aspect au survol (il n'est pas cliquable)`);
          }
        }
        if (!device.hasTouch) {
          const tabs = await focusByKeyboard(page, selected);
          if (!tabs) bad(`${where} : le jour choisi n'est pas atteint au clavier`);
          result.focus_choisi = await page.evaluate(measureInPage, selected);
          check(where, `focus clavier (${tabs} tabulations)`, result.focus_choisi, { selected: true, focus: true });
          await page.hover(selected);
          result.focus_choisi_survole = await page.evaluate(measureInPage, selected);
          check(where, 'focus clavier et survol', result.focus_choisi_survole, { selected: true, focus: true });
          await focusByKeyboard(page, normal);
          result.focus_normal = await page.evaluate(measureInPage, normal);
          check(where, 'focus clavier, jour non choisi', result.focus_normal, { focus: true });
        } else {
          // Appui au doigt sur le jour choisi : la page se recharge, le doigt « reste » sur le jour (survol collant).
          const box = await page.locator(selected).boundingBox();
          // Attendre la NOUVELLE page (sinon la mesure pourrait se faire pendant le chargement).
          await Promise.all([page.waitForNavigation({ waitUntil: 'load' }), page.tap(selected)]);
          await page.waitForLoadState('networkidle');
          await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
          result.apres_appui = await page.evaluate(measureInPage, selected);
          check(where, 'après un appui au doigt', result.apres_appui, { selected: true });
        }
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        if (overflow > 0) bad(`${where} : la page défile de côté (${overflow} px)`);
        report[where] = result;
        const c = result.choisi_survole;
        if (c) ok(`choisi et survolé : fond ${c.fond}, numéro ${c.textes.numero.contraste}:1, nombre ${c.textes.libres.contraste}:1`);
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
  if (process.env.CAL_REPORT) fs.writeFileSync(process.env.CAL_REPORT, JSON.stringify(report, null, 1));
  console.log(problems.length ? `\n${problems.length} problème(s).` : '\nAucun problème.');
  process.exit(problems.length ? 1 : 0);
})().catch((error) => {
  console.log(String(error && error.stack || error));
  process.exit(error && /Executable doesn't exist/.test(String(error)) ? 2 : 1);
});
