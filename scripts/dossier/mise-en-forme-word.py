"""Dossier d'exploitation de Rendevo : mise en forme Word selon la charte documentaire de la DSI.

Utilisation (par scripts/fabriquer_dossier_word.sh, après pandoc et filtre-word.lua) :
    python mise-en-forme-word.py DOCUMENT.docx VERSION_APPLICATION VERSION_DOCUMENT

A4, Calibri, palette de la charte (bleu foncé 1F4E79, bleu clair DDEBF7, jaune FFF2CC, vert E2F0D9, gris 777777,
orange F4B183), en-tête et pied de page en trois zones sur chaque page, bandeau bleu foncé des tableaux, champs à
compléter en gris italique, table des matières mise à jour à l'ouverture. Outil : python-docx (poste qui construit).
"""

import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BLEU = "1F4E79"
BLEU_CLAIR = "DDEBF7"
GRIS = "777777"
POLICE = "Calibri"
MONO = "Consolas"
ENCADRES = {
    "Encadré bleu": (BLEU_CLAIR, BLEU),
    "Encadré vert": ("E2F0D9", "70AD47"),
    "Encadré jaune": ("FFF2CC", "BF9000"),
    "Encadré rouge": ("FBE5E5", "C00000"),
}


def couleur(hexa):
    return RGBColor.from_string(hexa)


def police(rpr_parent, nom):
    """Police sur toutes les écritures (latin, est-asiatique, complexe), comme Word l'attend."""
    rpr = rpr_parent.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attribut in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attribut), nom)
    for attribut in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        fonts.attrib.pop(qn(attribut), None)


def trame(element_pr, fond):
    shd = element_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        element_pr.append(shd)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fond)


def bordure_gauche(ppr, teinte, epaisseur=18):
    bdr = ppr.find(qn("w:pBdr"))
    if bdr is None:
        bdr = OxmlElement("w:pBdr")
        ppr.append(bdr)
    gauche = OxmlElement("w:left")
    for nom, valeur in (("w:val", "single"), ("w:sz", str(epaisseur)), ("w:space", "6"), ("w:color", teinte)):
        gauche.set(qn(nom), valeur)
    bdr.append(gauche)


def style(document, nom):
    """Le style de ce nom (tel que python-docx l'affiche), ou None."""
    for s in document.styles:
        if s.name == nom:
            return s
    return None


def regler_styles(document):
    for nom in ("Normal", "Body Text", "First Paragraph", "Compact", "Table", "Footnote Text"):
        s = style(document, nom)
        if s is None:
            continue
        s.font.name = POLICE
        s.font.size = Pt(10.5)
        police(s.element, POLICE)
        s.paragraph_format.space_after = Pt(5)
        s.paragraph_format.space_before = Pt(0)
    compact = style(document, "Compact")
    if compact is not None:
        compact.paragraph_format.space_after = Pt(1)
    for nom, taille, avant in (("Heading 2", 14, 12), ("Heading 3", 11.5, 10)):
        s = style(document, nom)
        if s is None:
            continue
        s.font.name = POLICE
        police(s.element, POLICE)
        s.font.size = Pt(taille)
        s.font.bold = True
        s.font.italic = False
        s.font.color.rgb = couleur(BLEU)
        s.paragraph_format.space_before = Pt(avant)
        s.paragraph_format.space_after = Pt(5)
        s.paragraph_format.keep_with_next = True
    titre = style(document, "Titre principal")
    if titre is not None:
        titre.font.size = Pt(24)
        titre.font.bold = True
        titre.font.color.rgb = couleur(BLEU)
        titre.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        titre.paragraph_format.space_after = Pt(0)
    sous_titre = style(document, "Sous-titre")
    if sous_titre is not None:
        sous_titre.font.size = Pt(14)
        sous_titre.font.bold = True
        sous_titre.font.color.rgb = couleur(BLEU)
        sous_titre.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        sous_titre.paragraph_format.space_before = Pt(10)
        sous_titre.paragraph_format.space_after = Pt(14)
    for nom, (fond, trait) in ENCADRES.items():
        s = style(document, nom)
        if s is None:
            continue
        ppr = s.element.get_or_add_pPr()
        trame(ppr, fond)
        bordure_gauche(ppr, trait)
        s.paragraph_format.left_indent = Cm(0.2)
        s.paragraph_format.right_indent = Cm(0.2)
        s.paragraph_format.space_after = Pt(0)
    qui = style(document, "Qui fait quoi")
    if qui is not None:
        trame(qui.element.get_or_add_pPr(), BLEU)
        qui.font.bold = True
        qui.font.color.rgb = couleur("FFFFFF")
        qui.paragraph_format.space_after = Pt(8)
    for nom, fond in (("Commande", "F2F2F2"), ("Résultat à l'écran", "FAFAFA")):
        s = style(document, nom)
        if s is None:
            continue
        ppr = s.element.get_or_add_pPr()
        trame(ppr, fond)
        bordure_gauche(ppr, BLEU if nom == "Commande" else "A6A6A6", 12)
        s.paragraph_format.left_indent = Cm(0.2)
        s.paragraph_format.space_after = Pt(6)
    verbatim = style(document, "Verbatim Char")
    if verbatim is not None:
        verbatim.font.name = MONO
        police(verbatim.element, MONO)
        verbatim.font.size = Pt(9.5)
    vide = style(document, "À compléter")
    if vide is not None:
        vide.font.italic = True
        vide.font.color.rgb = couleur(GRIS)
    for nom, fond, texte in (
        ("Pastille orange", "F4B183", None),
        ("Pastille verte", "70AD47", "FFFFFF"),
        ("Pastille rouge", "C00000", "FFFFFF"),
    ):
        pastille = style(document, nom)
        if pastille is not None:
            pastille.font.bold = True
            if texte:
                pastille.font.color.rgb = couleur(texte)
            trame(pastille.element.get_or_add_rPr(), fond)
    rouge = style(document, "Texte rouge")
    if rouge is not None:
        rouge.font.bold = True
        rouge.font.color.rgb = couleur("C00000")
    numero = style(document, "Numéro d'étape")
    if numero is not None:
        numero.font.bold = True
        numero.font.color.rgb = couleur("FFFFFF")
        trame(numero.element.get_or_add_rPr(), BLEU)
    titre_encadre = style(document, "Titre d'encadré")
    if titre_encadre is not None:
        titre_encadre.font.bold = True
        titre_encadre.font.color.rgb = couleur(BLEU)


def sauts_de_page(document):
    """Chaque grande partie commence une page, à partir de la section 2 (comme le dossier du conservatoire)."""
    for paragraphe in document.paragraphs:
        if paragraphe.style.name != "Heading 2":
            continue
        texte = paragraphe.text.strip()
        numero = texte.split(".", 1)[0]
        if texte.startswith(("Sommaire", "Annexe")) or (numero.isdigit() and int(numero) >= 2):
            paragraphe.paragraph_format.page_break_before = True


def bordures_tableau(table):
    tblpr = table._tbl.tblPr
    bordures = OxmlElement("w:tblBorders")
    for cote in ("top", "left", "bottom", "right", "insideH", "insideV"):
        trait = OxmlElement(f"w:{cote}")
        for nom, valeur in (("w:val", "single"), ("w:sz", "4"), ("w:space", "0"), ("w:color", "A6A6A6")):
            trait.set(qn(nom), valeur)
        bordures.append(trait)
    ancien = tblpr.find(qn("w:tblBorders"))
    if ancien is not None:
        tblpr.remove(ancien)
    tblpr.append(bordures)
    largeur = tblpr.find(qn("w:tblW"))
    if largeur is None:
        largeur = OxmlElement("w:tblW")
        tblpr.append(largeur)
    largeur.set(qn("w:type"), "pct")
    largeur.set(qn("w:w"), "5000")


def largeurs_colonnes(table, largeur):
    """Largeur de chaque colonne selon la longueur de son texte (une colonne courte reste lisible)."""
    colonnes = len(table.columns)
    poids = []
    for c in range(colonnes):
        textes = [ligne.cells[c].text for ligne in table.rows]
        longueur = max(len(max(t.split(), key=len, default="")) for t in textes)  # mot le plus long
        moyenne = sum(len(t) for t in textes) / len(textes)
        poids.append(max(longueur * 1.6, min(moyenne, 70), 8))
    total = sum(poids)
    largeurs = [int(largeur * p / total) for p in poids]
    grille = table._tbl.tblGrid
    for colonne, valeur in zip(grille.findall(qn("w:gridCol")), largeurs, strict=False):
        colonne.set(qn("w:w"), str(int(valeur / 635)))  # EMU → vingtièmes de point
    for ligne in table.rows:
        for cellule, valeur in zip(ligne.cells, largeurs, strict=False):
            cellule.width = valeur


def espace_apres(table):
    """Petit paragraphe vide après le tableau : il ne colle pas au bloc suivant."""
    paragraphe = OxmlElement("w:p")
    ppr = OxmlElement("w:pPr")
    espacement = OxmlElement("w:spacing")
    espacement.set(qn("w:after"), "0")
    espacement.set(qn("w:line"), "160")
    espacement.set(qn("w:lineRule"), "exact")
    ppr.append(espacement)
    paragraphe.append(ppr)
    table._tbl.addnext(paragraphe)


def regler_tableaux(document, largeur):
    for table in document.tables:
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        bordures_tableau(table)
        largeurs_colonnes(table, largeur)
        espace_apres(table)
        synthese = table.rows[0].cells[0].text.strip() == "Synthèse"
        for numero, ligne in enumerate(table.rows):
            for colonne, cellule in enumerate(ligne.cells):
                for paragraphe in cellule.paragraphs:
                    paragraphe.paragraph_format.space_after = Pt(1)
                    for morceau in paragraphe.runs:
                        morceau.font.size = Pt(9.5)
                        if numero == 0:
                            morceau.font.bold = True
                            morceau.font.color.rgb = couleur("FFFFFF")
                        elif synthese and colonne == 0:
                            morceau.font.bold = True
                if numero == 0:
                    trame(cellule._tc.get_or_add_tcPr(), BLEU)
                elif synthese and colonne == 0:
                    trame(cellule._tc.get_or_add_tcPr(), BLEU_CLAIR)
            if numero == 0:
                # Bandeau répété en haut de chaque page.
                trpr = ligne._tr.get_or_add_trPr()
                entete = OxmlElement("w:tblHeader")
                entete.set(qn("w:val"), "true")
                trpr.append(entete)


def champ(paragraphe, instruction):
    for type_, texte in (("begin", None), (None, instruction), ("separate", None), (None, "1"), ("end", None)):
        morceau = paragraphe.add_run()
        if type_:
            fld = OxmlElement("w:fldChar")
            fld.set(qn("w:fldCharType"), type_)
            morceau._r.append(fld)
        elif texte == instruction:
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = f" {instruction} "
            morceau._r.append(instr)
        else:
            morceau.text = texte
    return paragraphe


def zones(conteneur, largeur, textes, taille, teinte, bordure):
    """Tableau à trois zones (gauche, centre, droite) : liste de (lignes, gras) par zone ; renvoie le tableau."""
    table = conteneur.add_table(rows=1, cols=3, width=largeur)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    alignements = (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT)
    parts = (0.25, 0.5, 0.25) if not bordure else (1 / 3, 1 / 3, 1 / 3)
    for cellule, (lignes, gras), alignement, part in zip(table.rows[0].cells, textes, alignements, parts, strict=True):
        cellule.width = int(largeur * part)
        paragraphe = cellule.paragraphs[0]
        paragraphe.alignment = alignement
        paragraphe.paragraph_format.space_after = Pt(0)
        for rang, (ligne, en_gras) in enumerate(zip(lignes, gras, strict=True)):
            if rang:
                paragraphe.add_run().add_break()
            if ligne == "@PAGE@":
                morceau = paragraphe.add_run("Page ")
                champ(paragraphe, "PAGE")
                for m in paragraphe.runs:
                    m.font.size = Pt(taille)
                    m.font.color.rgb = couleur(teinte)
                continue
            morceau = paragraphe.add_run(ligne)
            morceau.font.bold = en_gras
            morceau.font.size = Pt(taille)
            morceau.font.color.rgb = couleur(teinte)
    table.autofit = False
    for colonne, part in zip(table._tbl.tblGrid.findall(qn("w:gridCol")), parts, strict=True):
        colonne.set(qn("w:w"), str(int(largeur * part / 635)))
    if bordure:
        bordures_tableau(table)
    return table


def en_tete_et_pied(document, version_appli, version_doc):
    for section in document.sections:
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(1.8)
        section.top_margin, section.bottom_margin = Cm(2.6), Cm(1.9)
        section.header_distance, section.footer_distance = Cm(0.8), Cm(0.8)
        largeur = section.page_width - section.left_margin - section.right_margin
        entete = section.header
        entete.is_linked_to_previous = False
        for p in entete.paragraphs:
            p.text = ""
        zones(entete, largeur, [
            (["Mairie de Montluçon", "DSI"], [True, True]),
            (["Projets IT", "08_DEPLOIEMENT_MEP"], [True, False]),
            (["Dossier d'exploitation", f"Version {version_doc}"], [True, False]),
        ], 8.5, BLEU, bordure=True)
        pied = section.footer
        pied.is_linked_to_previous = False
        for p in pied.paragraphs:
            p.text = ""
        zones(pied, largeur, [
            (["Usage interne"], [False]),
            ([f"Dossier d'exploitation — Rendevo {version_appli}"], [False]),
            (["@PAGE@"], [False]),
        ], 8, "595959", bordure=False)


def mise_a_jour_a_l_ouverture(document):
    """Word met à jour la table des matières (et les numéros de page) à l'ouverture."""
    reglages = document.settings.element
    champ_maj = reglages.find(qn("w:updateFields"))
    if champ_maj is None:
        champ_maj = OxmlElement("w:updateFields")
        reglages.append(champ_maj)
    champ_maj.set(qn("w:val"), "true")


def proprietes(document, version_appli, version_doc):
    noyau = document.core_properties
    noyau.title = f"Dossier d'exploitation — Rendevo {version_appli}"
    noyau.subject = "Mettre à jour, réinstaller, installer, relais de la DSI, annuaire"
    noyau.author = "DSI Mairie de Montluçon"
    noyau.version = version_doc
    noyau.language = "fr-FR"


def main():
    if len(sys.argv) != 4:
        sys.stderr.write(
            "Utilisation : python mise-en-forme-word.py DOCUMENT.docx VERSION_APPLICATION VERSION_DOCUMENT\n")
        return 2
    chemin, version_appli, version_doc = sys.argv[1:]
    document = Document(chemin)
    regler_styles(document)
    sauts_de_page(document)
    en_tete_et_pied(document, version_appli, version_doc)
    section = document.sections[0]
    regler_tableaux(document, section.page_width - section.left_margin - section.right_margin)
    mise_a_jour_a_l_ouverture(document)
    proprietes(document, version_appli, version_doc)
    document.save(chemin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
