// Dossier d'exploitation de Rendevo : impression en PDF (A4), avec l'en-tête et le pied de page de la charte
// documentaire de la DSI, et les numéros de page du sommaire.
//
// Utilisation (par scripts/fabriquer_dossier_pdf.sh) :
//     node imprimer.js PAGE.html SORTIE.pdf VERSION_APPLICATION VERSION_DOCUMENT
//
// Numéros du sommaire : une première impression porte, dans chaque titre de partie, un repère invisible ; pdftotext
// dit sur quelle page il tombe. Les numéros sont alors écrits dans le sommaire (leur place était déjà réservée : la
// mise en page ne bouge pas), on vérifie, puis l'impression définitive se fait sans les repères.
'use strict';

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { chromium } = require('playwright');

const [, , pageHtml, sortie, versionAppli, versionDoc] = process.argv;
if (!pageHtml || !sortie || !versionAppli || !versionDoc) {
    console.error('Utilisation : node imprimer.js PAGE.html SORTIE.pdf VERSION_APPLICATION VERSION_DOCUMENT');
    process.exit(2);
}

const echapper = (texte) => texte.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const POLICE = "font-family: Calibri, Carlito, 'Liberation Sans', Arial, sans-serif;";
const BLEU = '#1F4E79';
const CASE = `padding: 1px 6px; vertical-align: middle; border: 0.75pt solid ${BLEU};`;

const enTete = `
<div style="${POLICE} width: 100%; box-sizing: border-box; padding: 0 16mm; font-size: 8.5pt; color: ${BLEU};
            -webkit-print-color-adjust: exact;">
  <table style="width: 100%; border-collapse: collapse; line-height: 1.25;">
    <tr>
      <td style="${CASE} width: 33%; font-weight: bold;">Mairie de Montluçon<br>DSI</td>
      <td style="${CASE} width: 34%; text-align: center;"><b>Projets IT</b><br>08_DEPLOIEMENT_MEP</td>
      <td style="${CASE} width: 33%; text-align: right;"><b>Dossier d'exploitation</b><br>Version ${echapper(versionDoc)}</td>
    </tr>
  </table>
</div>`;

const piedDePage = `
<div style="${POLICE} width: 100%; box-sizing: border-box; padding: 0 16mm; font-size: 8pt; color: #595959;
            -webkit-print-color-adjust: exact;">
  <div style="border-top: 0.75pt solid #A6A6A6; padding-top: 3px; display: flex; justify-content: space-between;">
    <span style="width: 25%;">Usage interne</span>
    <span style="width: 50%; text-align: center;">Dossier d'exploitation — Rendevo ${echapper(versionAppli)}</span>
    <span style="width: 25%; text-align: right;">Page <span class="pageNumber"></span></span>
  </div>
</div>`;

const OPTIONS_PDF = {
    format: 'A4',
    printBackground: true,
    displayHeaderFooter: true,
    headerTemplate: enTete,
    footerTemplate: piedDePage,
    margin: { top: '27mm', bottom: '18mm', left: '16mm', right: '16mm' },
};

// Pages de texte du PDF (pdftotext -layout ; une page par saut de page « \f »).
function pagesDuPdf(fichier) {
    const texte = execFileSync('pdftotext', ['-layout', '-enc', 'UTF-8', fichier, '-'], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
    return texte.split('\f');
}

function numerosDesParties(fichier, ids) {
    const pages = pagesDuPdf(fichier);
    const numeros = {};
    for (const id of ids) {
        const repere = `§REPERE§${id}§`;
        const index = pages.findIndex((page) => page.includes(repere));
        if (index < 0) throw new Error(`Repère introuvable dans le PDF : ${id}`);
        numeros[id] = index + 1;
    }
    return numeros;
}

(async () => {
    const navigateur = await chromium.launch();
    try {
        const page = await navigateur.newPage();
        await page.goto('file://' + path.resolve(pageHtml), { waitUntil: 'load' });
        await page.evaluate(() => document.fonts.ready);

        // Sommaire : points de conduite et place réservée au numéro ; repère invisible dans chaque titre visé.
        const ids = await page.evaluate(() => {
            const visees = [];
            for (const lien of document.querySelectorAll('.sommaire li > a[href^="#"]')) {
                const id = decodeURIComponent(lien.getAttribute('href').slice(1));
                const titre = document.getElementById(id);
                if (!titre) throw new Error(`Titre introuvable pour le sommaire : #${id}`);
                const li = lien.parentElement;
                li.insertAdjacentHTML('beforeend', '<span class="points"></span><span class="page">00</span>');
                const repere = document.createElement('span');
                repere.className = 'repere';
                repere.textContent = `§REPERE§${id}§`;
                titre.appendChild(repere);
                visees.push(id);
            }
            return visees;
        });
        if (ids.length === 0) throw new Error('Sommaire vide : aucun lien « .sommaire li > a ».');

        const dossierTemp = fs.mkdtempSync(path.join(os.tmpdir(), 'dossier-'));
        const essai = path.join(dossierTemp, 'essai.pdf');
        try {
            let numeros = null;
            for (let tour = 1; tour <= 3; tour += 1) {
                await page.pdf({ ...OPTIONS_PDF, path: essai });
                const lus = numerosDesParties(essai, ids);
                if (numeros && ids.every((id) => numeros[id] === lus[id])) break;
                if (tour === 3) throw new Error('Les numéros du sommaire ne se stabilisent pas.');
                numeros = lus;
                await page.evaluate((valeurs) => {
                    for (const lien of document.querySelectorAll('.sommaire li > a[href^="#"]')) {
                        const id = decodeURIComponent(lien.getAttribute('href').slice(1));
                        lien.parentElement.querySelector('.page').textContent = String(valeurs[id]);
                    }
                }, numeros);
            }

            // Impression définitive, sans les repères (placés hors du flux : la mise en page ne change pas).
            await page.evaluate(() => document.querySelectorAll('.repere').forEach((repere) => repere.remove()));
            await page.pdf({ ...OPTIONS_PDF, path: sortie });
            const pages = pagesDuPdf(sortie);
            if (pages.some((texte) => texte.includes('§REPERE§'))) throw new Error('Repère resté dans le PDF.');
            const resume = ids.map((id) => `${id}=${numeros[id]}`).join(' ');
            console.log(`PDF : ${sortie} (${pages.filter((texte) => texte.trim() !== '').length} pages ; sommaire : ${resume})`);
        } finally {
            fs.rmSync(dossierTemp, { recursive: true, force: true });
        }
    } finally {
        await navigateur.close();
    }
})().catch((erreur) => {
    console.error(`ERREUR : ${erreur.message}`);
    process.exit(1);
});
