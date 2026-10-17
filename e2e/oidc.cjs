// Test navigateur de la connexion par le compte Microsoft (OIDC), contre le FAUX fournisseur des tests.
// Référence : docs/cadrage/06-connexion-oidc.md. Ne jamais lancer contre la production.
//
// Ce que seul un vrai navigateur prouve : la directive CSP form-action laisse partir la redirection vers le
// fournisseur après le bouton (POST), le témoin de session (SameSite=Lax) revient avec le retour (GET), pas de
// violation CSP ni d'accessibilité sur les pages de connexion.
//
// Préparation (voir e2e/README.md, section « Connexion par le compte Microsoft ») :
//   ../.venv/bin/python faux_fournisseur_oidc.py 8802 &
//   serveur Django sur 127.0.0.1:8801 avec RESCO_OIDC_ISSUER=https://localhost:8802, RESCO_OIDC_CLIENT_ID,
//   RESCO_OIDC_CLIENT_SECRET (valeurs du faux fournisseur) et RESCO_OIDC_CA_FILE=accounts/tests/oidc_data/ca.pem
//   node oidc.cjs
const { chromium } = require('playwright');
const fs = require('fs');
const { execSync } = require('child_process');

const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8801';
const OUT = process.env.E2E_OUT || __dirname + '/shots';
const REPO = require('path').resolve(__dirname, '..');
const DB = process.env.E2E_DB || 'resco_e2e';
const AXE = fs.readFileSync(__dirname + '/node_modules/axe-core/axe.min.js', 'utf8');
const SECRET = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP';
fs.mkdirSync(OUT, { recursive: true });

const problems = [];
const bad = (m) => { problems.push(m); console.log('  ✗ ' + m); };
const ok = (m) => console.log('  ✓ ' + m);

function django(code) {
  const env = `RESCO_ENV=dev RESCO_DB_NAME=${DB} RESCO_SITE_URL=${BASE} RESCO_OIDC_ISSUER=${process.env.RESCO_OIDC_ISSUER || 'https://localhost:8802'}`;
  const script = `import os,django;os.environ['DJANGO_SETTINGS_MODULE']='resco.settings';django.setup();${code}`;
  return execSync(`cd ${REPO} && ${env} .venv/bin/python -c "${script.replace(/"/g, '\\"')}"`, { encoding: 'utf8' }).trim();
}

async function axeCheck(page, name) {
  await page.evaluate(AXE);
  const result = await page.evaluate(async () => {
    const r = await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'] } });
    return r.violations.map((v) => `${v.id} — ${v.help}`);
  });
  if (result.length === 0) ok(`axe ${name} : aucune violation`);
  for (const v of result) bad(`axe ${name} : ${v}`);
}

(async () => {
  // Compte Microsoft de démonstration, relié au « sub » de l'agent du faux fournisseur, double authentification activée.
  django(
    "from core.models import StaffUser;from core import timeutils;from accounts import oidc;" +
    "StaffUser.objects.filter(email='microsoft@demo.invalid').delete();" +
    "u=StaffUser.objects.create_user(email='microsoft@demo.invalid',full_name='Agent Microsoft',role='professor'," +
    "auth_source='oidc',external_id=oidc._sub_external_id(oidc.configured_issuer(),'sujet-par-paire-0001'));" +
    `u.totp_secret='${SECRET}';u.totp_confirmed_at=timeutils.now();u.save()`
  );
  const browser = await chromium.launch();
  // Le NAVIGATEUR accepte le certificat de test du faux fournisseur ; le serveur, lui, le vérifie avec l'autorité de test.
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'fr-FR', timezoneId: 'Europe/Paris' });
  const page = await ctx.newPage();
  page.on('console', (msg) => {
    if (msg.type() === 'error' || /Content Security Policy|Refused to/i.test(msg.text())) bad('console : ' + msg.text().slice(0, 200));
  });
  page.on('pageerror', (e) => bad('erreur JS : ' + e.message.slice(0, 200)));

  console.log('\n=== Connexion par le compte Microsoft (faux fournisseur) ===');
  await page.goto(BASE + '/gestion/connexion');
  const link = page.getByRole('link', { name: 'Connexion avec le compte Microsoft' });
  if (await link.count()) ok('lien sur la page de connexion locale'); else bad('lien absent de la page locale');
  await link.click(); await page.waitForLoadState('networkidle');
  await axeCheck(page, 'connexion Microsoft');
  await page.screenshot({ path: `${OUT}/30-connexion-microsoft.png`, fullPage: true });
  await page.getByRole('button', { name: /Se connecter avec Microsoft/ }).click();
  await page.waitForURL(/double-authentification/, { timeout: 10000 }).catch(() => bad('pas de retour vers la double authentification : ' + page.url()));
  if (/double-authentification/.test(page.url())) ok('aller-retour chez le fournisseur (CSP form-action, témoin de session)');
  await axeCheck(page, 'code après Microsoft');
  const code = django(`from accounts import totp;print(totp.current_code('${SECRET}'))`);
  await page.getByLabel(/Code/).fill(code);
  await page.getByRole('button').filter({ hasText: /Valider|Vérifier|Continuer|Se connecter/ }).first().click();
  await page.waitForLoadState('networkidle');
  if (/\/gestion\/(agenda)?\/?(\?|$)/.test(page.url())) ok('connecté après le code de l\'application'); else bad('connexion non aboutie : ' + page.url());
  await page.screenshot({ path: `${OUT}/31-connecte-microsoft.png`, fullPage: true });

  await browser.close();
  django("from core.models import StaffUser;StaffUser.objects.filter(email='microsoft@demo.invalid').delete()");
  console.log('\n===== RÉSUMÉ : ' + problems.length + ' problème(s) =====');
  problems.forEach((p, i) => console.log(`${i + 1}. ${p}`));
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error('ÉCHEC DU SCRIPT', e); process.exit(1); });
