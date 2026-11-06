// Saisie des familles gardée d'une page à l'autre (public/static/public/form.js), dans Chromium.
//
// Ne demande AUCUN serveur : les pages d'essai reprennent la structure des vraies pages (formulaire avec « jeton »,
// page « merci » marquée data-booking-done), servies par Playwright. Vérifie :
// - « Changer de créneau » puis un autre créneau : le nouveau formulaire reprend toute la saisie (audit
//   ux-familles#5), sans jamais écraser une valeur affichée par le serveur ;
// - la réservation enregistrée efface la saisie ; « Réserver pour un autre élève » ne reprend que l'e-mail et le
//   téléphone ; « Réserver de nouveau » (délai de confirmation dépassé) reprend tout ;
// - une saisie de plus de 10 minutes n'est pas reprise, et elle est effacée de l'onglet dès la page suivante, même
//   sans formulaire (ordinateur partagé) ; une saisie de 9 minutes est reprise ;
// - le bouton « Utiliser … » d'une adresse mal tapée apparaît avec le script et remplit le champ.
//
// Utilisation : node e2e/saisie.cjs (sortie 0 si tout va bien). Lancé aussi par public/tests/test_saisie_js.py
// quand Node et Playwright sont installés.
const path = require('path');
const fs = require('fs');
const { chromium } = require('playwright');

const ORIGIN = 'http://resco.test';
const SCRIPT = fs.readFileSync(path.resolve(__dirname, '../public/static/public/form.js'), 'utf8');

const problems = [];
const ok = (message) => console.log('  ok  ' + message);
const bad = (message) => { problems.push(message); console.log('  ÉCHEC  ' + message); };
const expect = (condition, message) => (condition ? ok(message) : bad(message));

function form(values = {}, extra = '') {
  const v = (name) => (values[name] ? ` value="${values[name]}"` : '');
  return `<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Formulaire</title></head><body><main>
<form method="post" action="/envoyer"><input type="hidden" name="jeton" value="j">
<label for="id_student_last_name">Nom</label><input id="id_student_last_name" name="student_last_name"${v('student_last_name')}>
<label for="id_student_first_name">Prénom</label><input id="id_student_first_name" name="student_first_name"${v('student_first_name')}>
<label for="id_email">E-mail</label><input type="email" id="id_email" name="email"${v('email')}>
<label for="id_instrument">Instrument</label><select id="id_instrument" name="instrument">
<option value="">Choisir</option><option value="Piano">Piano</option><option value="Violon alto">Violon alto</option></select>
<label for="id_phone">Téléphone</label><input type="tel" id="id_phone" name="phone"${v('phone')}>
${extra}
<a href="/disponibilites" id="changer">Changer de créneau</a></form></main>
<script src="/static/public/form.js"></script></body></html>`;
}

const PAGES = {
  '/formulaire': () => form(),
  '/formulaire-serveur': () => form({ student_last_name: 'Valeur du serveur' }),
  '/disponibilites': () => `<!doctype html><title>Créneaux</title><a href="/formulaire" id="creneau">14:30</a>
<script src="/static/public/form.js"></script>`,
  '/merci': () => `<!doctype html><title>Merci</title><section data-booking-done>
<a id="autre" href="/formulaire" data-prefill-email="parent@exemple.fr" data-prefill-phone="06 12 34 56 78">Réserver pour un autre élève</a>
<a id="denouveau" href="/formulaire" data-prefill-email="parent@exemple.fr" data-prefill-phone="" data-prefill-last-name="N'Diaye-Lefèvre"
 data-prefill-first-name="Zoë" data-prefill-instrument="Violon alto">Réserver de nouveau</a>
<a id="ancien" href="/formulaire" data-prefill-email="parent@exemple.fr" data-prefill-last-name="Martin"
 data-prefill-first-name="Léa" data-prefill-instrument="violon ALTO">Réserver de nouveau (ancien instrument)</a>
<a id="horsliste" href="/formulaire" data-prefill-email="parent@exemple.fr" data-prefill-last-name="Martin"
 data-prefill-first-name="Léa" data-prefill-instrument="Ocarina">Réserver de nouveau (hors liste)</a>
</section><script src="/static/public/form.js"></script>`,
  '/suggestion': () => form({ email: 'parent@gmial.con' },
    '<button type="button" id="utiliser" data-email-suggestion="parent@gmail.com" data-email-target="id_email" hidden>Utiliser parent@gmail.com</button>'),
};

async function open(browser) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'fr-FR' });
  const tab = await context.newPage();
  await tab.addInitScript(() => {
    const realNow = Date.now;
    window.__decalage = Number(sessionStorage.getItem('__decalage') || 0);
    Date.now = () => realNow() + window.__decalage;
  });
  tab.on('pageerror', (error) => bad('erreur JavaScript : ' + error.message));
  await tab.route(ORIGIN + '/**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/static/public/form.js') {
      return route.fulfill({ status: 200, contentType: 'application/javascript', body: SCRIPT });
    }
    const page = PAGES[url.pathname];
    if (page) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: page() });
    return route.fulfill({ status: 404, body: 'Introuvable' });
  });
  return { context, tab };
}

async function values(tab) {
  return tab.evaluate(() => ['student_last_name', 'student_first_name', 'email', 'instrument', 'phone']
    .map((name) => document.querySelector(`[name="${name}"]`).value));
}

async function fillAll(tab) {
  await tab.fill('#id_student_last_name', "N'Diaye-Lefèvre");
  await tab.fill('#id_student_first_name', 'Zoë');
  await tab.fill('#id_email', 'parent@exemple.fr');
  await tab.selectOption('#id_instrument', 'Violon alto');
  await tab.fill('#id_phone', '06 12 34 56 78');
}

const FULL = ["N'Diaye-Lefèvre", 'Zoë', 'parent@exemple.fr', 'Violon alto', '06 12 34 56 78'];

(async () => {
  const browser = await chromium.launch();
  try {
    console.log('1. « Changer de créneau » puis un autre créneau : la saisie est reprise');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/formulaire');
      await fillAll(tab);
      await tab.click('#changer');
      await tab.click('#creneau');
      await tab.waitForURL('**/formulaire');
      expect(JSON.stringify(await values(tab)) === JSON.stringify(FULL), 'les cinq champs sont remplis');
      await tab.goto(ORIGIN + '/formulaire-serveur');
      expect((await values(tab))[0] === 'Valeur du serveur', 'une valeur affichée par le serveur n\'est jamais écrasée');
      await context.close();
    }

    console.log('2. Réservation enregistrée, puis « Réserver pour un autre élève »');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/formulaire');
      await fillAll(tab);
      await tab.goto(ORIGIN + '/merci');
      await tab.click('#autre');
      await tab.waitForURL('**/formulaire');
      const got = await values(tab);
      expect(got[0] === '' && got[1] === '' && got[3] === '', 'le nom, le prénom et l\'instrument ne sont pas repris');
      expect(got[2] === 'parent@exemple.fr' && got[4] === '06 12 34 56 78', 'l\'e-mail et le téléphone sont repris');
      await context.close();
    }

    console.log('3. « Réserver de nouveau » après le délai de confirmation : toute la saisie est reprise');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/merci');
      await tab.click('#denouveau');
      await tab.waitForURL('**/formulaire');
      const got = await values(tab);
      expect(JSON.stringify(got) === JSON.stringify([...FULL.slice(0, 4), '']), 'les champs sont remplis : ' + JSON.stringify(got));
      await context.close();
    }

    console.log('3 bis. Instrument d\'un ancien rendez-vous écrit autrement, ou hors de la liste');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/merci');
      await tab.click('#ancien');
      await tab.waitForURL('**/formulaire');
      expect((await values(tab))[3] === 'Violon alto', 'la même valeur écrite autrement est choisie dans la liste');
      await tab.goto(ORIGIN + '/merci');
      await tab.click('#horsliste');
      await tab.waitForURL('**/formulaire');
      const got = await values(tab);
      expect(got[3] === '' && got[0] === 'Martin', 'une valeur absente de la liste n\'est pas choisie, le reste est repris');
      await context.close();
    }

    console.log('4. Saisie de plus de 10 minutes : rien n\'est repris, et elle est effacée de l\'onglet');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/formulaire');
      await fillAll(tab);
      await tab.evaluate(() => sessionStorage.setItem('__decalage', String(9 * 60 * 1000)));
      await tab.goto(ORIGIN + '/disponibilites');
      expect((await tab.evaluate(() => sessionStorage.getItem('rendevo-saisie'))) !== null, 'après 9 minutes, la saisie est gardée');
      await tab.goto(ORIGIN + '/formulaire');
      expect(JSON.stringify(await values(tab)) === JSON.stringify(FULL), 'après 9 minutes, la saisie est reprise');
      await tab.evaluate(() => sessionStorage.setItem('__decalage', String(20 * 60 * 1000)));
      await tab.goto(ORIGIN + '/disponibilites');
      expect((await tab.evaluate(() => sessionStorage.getItem('rendevo-saisie'))) === null, 'la page suivante, même sans formulaire, efface la saisie');
      await tab.goto(ORIGIN + '/formulaire');
      expect((await values(tab)).every((value) => value === ''), 'le formulaire est vide');
      await context.close();
    }

    console.log('5. Adresse mal tapée : bouton « Utiliser … »');
    {
      const { context, tab } = await open(browser);
      await tab.goto(ORIGIN + '/suggestion');
      expect(await tab.isVisible('#utiliser'), 'le bouton est visible avec le script');
      await tab.click('#utiliser');
      expect((await tab.inputValue('#id_email')) === 'parent@gmail.com', 'l\'adresse proposée remplit le champ');
      expect(!(await tab.isVisible('#utiliser')), 'le bouton disparaît');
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
