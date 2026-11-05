"""Couleur d'un professeur : couleur revérifiée et couleur de texte lisible (contraste WCAG).

Ces vérifications passaient par le filtre de gabarit « teacher_style », que plus aucune page n'utilisait (code mort,
constat qualite-code-performance#11). Elles portent désormais sur la fonction qui produit vraiment la feuille
/couleurs-professeurs.css (core.teacher_colors.color_variables).
"""

from django.test import SimpleTestCase

from core import teacher_colors


class ColorVariablesTests(SimpleTestCase):
    def test_texte_blanc_sur_fond_fonce_texte_sombre_sur_fond_clair(self):
        self.assertEqual(teacher_colors.color_variables("#2c6e49"), "--teacher-color:#2c6e49;--teacher-ink:#ffffff")
        self.assertEqual(teacher_colors.color_variables("#ffe9a8"), "--teacher-color:#ffe9a8;--teacher-ink:#28262a")

    def test_couleur_invalide_remplacee_par_la_couleur_par_defaut(self):
        for bad in ("", None, "rouge", "#12345", "#1234567", "red;background:url(x)", '#fff"onload="x', "#ggg000"):
            style = teacher_colors.color_variables(bad)
            self.assertTrue(style.startswith("--teacher-color:#76546e;"), (bad, style))

    def test_le_texte_choisi_est_le_plus_lisible_des_deux(self):
        dark, white = (0x28, 0x26, 0x2A), (255, 255, 255)
        for color in ("#000000", "#ffffff", "#76546e", "#2c6e49", "#ffe9a8", "#808080", "#ff0000", "#0000ff"):
            ink = teacher_colors.color_variables(color).rsplit(":", 1)[1]
            rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
            chosen, other = (white, dark) if ink == "#ffffff" else (dark, white)
            self.assertGreaterEqual(teacher_colors._contrast(rgb, chosen), teacher_colors._contrast(rgb, other), color)
