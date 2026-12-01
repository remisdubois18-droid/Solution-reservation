"""État d'un professeur écrit sans accord (choix du propriétaire du 1er décembre 2026).

Le genre d'un professeur n'est pas connu : « Proposé aux familles » / « Retiré de la réservation » accordaient au
masculin l'état d'Inès Lambert. Les pastilles disent maintenant « Réservation ouverte » / « Hors réservation », les
listes de professeurs « (hors réservation) », et les aides « Les familles ne peuvent plus réserver avec ce
professeur ; ses rendez-vous restent. ». Les boutons « Retirer de la réservation » / « Remettre dans la réservation »
ne changent pas.

Vérifié ici, page par page (administration, espace agents, statistiques), avec une professeure : liste et ordre des
professeurs, fiche, « Que voulez-vous faire ? », Disponibilités, fenêtre de l'agenda, refus de suppression, liste des
professeurs d'un compte, journal de sécurité et libellé du champ du modèle.
"""

import html
import re

from django.urls import reverse

from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core.models import StaffUser, Teacher
from core.tests.factories import make_booking, make_user, next_weekday

NBSP = "\u00a0"
# Tournures accordées au masculin (ancien état, pronom, participe) qui ne doivent plus apparaître.
GENDERED = (
    "Proposé aux familles",
    "etiré de la réservation",
    "Il n'est plus",
    "il ne sera plus proposé",
    "ne peut pas être supprimé",
    "le remettre dans la réservation",
    "le voient",
    "plus aucun professeur n'est proposé",
)


def visible(response):
    """Texte de la page sans balises ni commentaires de gabarit (ceux-ci ne partent pas dans la page)."""
    page = html.unescape(response.content.decode())
    page = re.sub(r"<script.*?</script>", " ", page, flags=re.S)
    return re.sub(r"[ \t\r\n]+", " ", re.sub(r"<[^>]+>", " ", page))  # espaces insécables gardés


class EtatSansAccordTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.teacher.display_name = "Inès Lambert"
        self.teacher.save()

    def assertNeutral(self, text):
        for word in GENDERED:
            self.assertNotIn(word, text)

    def retire(self):
        Teacher.objects.filter(pk=self.teacher.pk).update(active=False)

    def test_pastilles_de_la_liste_de_l_ordre_et_de_la_fiche(self):
        page = self.client.get(url("teachers")).content.decode()
        self.assertIn('<span class="status-badge active">Réservation ouverte</span>', page)
        self.retire()
        for name in ("teachers", "teacher_order"):
            with self.subTest(page=name):
                response = self.client.get(url(name))
                self.assertContains(response, '<span class="status-badge inactive">Hors réservation</span>')
                self.assertNeutral(visible(response))
        response = self.client.get(url("teacher_edit", pk=self.teacher.pk))
        self.assertContains(response, '<span class="status-badge inactive">Hors réservation</span>')
        # Les boutons gardent leur nom.
        self.assertContains(response, "Remettre dans la réservation</button>")
        self.assertNeutral(visible(response))

    def test_que_voulez_vous_faire(self):
        response = self.client.get(url("tasks"))
        page = visible(response)
        self.assertIn("Retirer un professeur de la réservation", page)
        self.assertIn(f"Les familles ne peuvent plus réserver avec ce professeur{NBSP}; ses rendez-vous restent.", page)
        self.assertNeutral(page)

    def test_disponibilites_d_une_professeure_hors_reservation(self):
        self.retire()
        response = self.client.get(reverse("administration:availability"), {"prof": self.teacher.pk})
        page = visible(response)
        self.assertIn(f"Inès Lambert est hors réservation pour le moment{NBSP}: les familles ne voient pas ses", page)
        self.assertIn("Inès Lambert (hors réservation)", page)  # liste des professeurs en haut de la page
        self.assertNeutral(page)

    def test_fenetre_de_l_agenda_d_une_professeure_hors_reservation(self):
        self.retire()
        day = next_weekday(1).date()
        response = self.client.get(reverse("staff:agenda_actions"), {"prof": self.teacher.pk, "jour": day.isoformat()})
        self.assertEqual(response.status_code, 200)
        page = visible(response)
        self.assertIn(
            f"Inès Lambert est hors réservation pour l'instant{NBSP}: aucun rendez-vous ne peut être ajouté dans son "
            f"agenda. Un administrateur peut choisir «{NBSP}Remettre dans la réservation{NBSP}» sur la page "
            "Professeurs.",
            page,
        )
        self.assertNeutral(page)

    def test_refus_de_suppression_sans_accord(self):
        make_booking(self.teacher, next_weekday(2))
        response = self.client.post(url("teacher_delete", pk=self.teacher.pk))
        message = " ".join(messages_of(response))
        self.assertIn(f"Inès Lambert a des rendez-vous (passés, à venir ou annulés){NBSP}: la suppression est", message)
        self.assertIn("les familles ne pourront plus réserver avec ce professeur", message)
        self.assertNeutral(message)
        # Compte associé qui a déjà servi : même règle.
        other = self.other_teacher
        make_user(role=StaffUser.Role.MANAGER, teacher=other)
        response = self.client.post(url("teacher_delete", pk=other.pk))
        message = " ".join(messages_of(response))
        self.assertIn(f"Vous ne pouvez pas supprimer Bruno Petit{NBSP}: un compte associé", message)
        self.assertIn("Pour que les familles ne puissent plus réserver avec ce professeur, choisissez", message)
        self.assertNeutral(message)

    def test_confirmation_de_suppression(self):
        page = visible(self.client.get(url("teacher_delete", pk=self.other_teacher.pk)))
        self.assertIn(
            "Si les familles doivent seulement ne plus pouvoir réserver avec ce professeur, choisissez plutôt", page
        )
        self.assertNotIn("ne plus le proposer", page)

    def test_liste_des_professeurs_d_un_compte(self):
        self.retire()
        page = visible(self.client.get(url("user_edit", pk=self.agent.pk)))
        self.assertIn("Inès Lambert (hors réservation)", page)
        self.assertNeutral(page)

    def test_journal_de_securite(self):
        self.client.post(url("teacher_toggle", pk=self.teacher.pk), {"active": "0"})
        page = visible(self.client.get(url("security")))
        self.assertIn(f"Réservation ouverte{NBSP}: non", page)
        self.assertNotIn("Proposé aux familles", page)

    def test_libelle_du_champ(self):
        self.assertEqual(Teacher._meta.get_field("active").verbose_name, "réservation ouverte")
