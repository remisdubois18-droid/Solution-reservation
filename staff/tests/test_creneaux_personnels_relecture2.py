"""Créneaux personnels, constats de la relecture 2.

1. Un créneau à la fois prioritaire (ou « Déjà réservé ») et bloqué par un créneau personnel ne montrait que
   « Personnel » : la question « examen » s'affichait sans aucun créneau marqué « Prioritaire » ni légende.
2. (staff/tests/test_agenda_impression.py) La feuille imprimée annonçait des créneaux personnels qu'elle ne montre pas.
3. Le résumé des erreurs du formulaire avait des liens de 17 px de haut collés l'un à l'autre (cibles trop petites).
4. Un créneau supprimé pendant qu'un autre agent avait « Modifier » ou « Supprimer » ouvert menait à la page 404
   générique, et la saisie était perdue.
5. « Des rendez-vous sont déjà pris » quand il n'y en avait qu'un.
"""

import datetime as dt
import pathlib
import re

from django.contrib.staticfiles import finders
from django.urls import reverse

from core.models import AvailabilityException, Booking, PersonalSlot, SecurityEvent
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_booking
from staff.tests.test_creneaux_personnels import TITLE, PersonalStaffBase

GONE = (
    "Ce créneau personnel n'existe plus (il a peut-être été supprimé entre-temps) ou ne fait pas partie des agendas "
    "que vous pouvez consulter."
)


class PriorityAndPersonalTests(PersonalStaffBase):
    """Constat 1 : ouverture prioritaire de 15:00 à 16:00 et créneau personnel bloquant « Jury » sur les mêmes heures."""

    def setUp(self):
        super().setUp()
        AvailabilityException.objects.create(
            teacher=self.alice, kind="open", starts_at=self.at(15), ends_at=self.at(16), priority=True, replace_hours=48
        )

    def slot_button(self, page, hour):
        """Le bouton du créneau qui commence à `hour` (texte du <label> entier)."""
        iso = re.escape(self.at(hour).isoformat())
        match = re.search(r'<label class="slot-choice">\s*<input[^>]*value="%s".*?</label>' % iso, page, re.S)
        self.assertIsNotNone(match, f"créneau de {hour} h absent")
        return match.group(0)

    def create_page(self):
        self.login(self.manager)
        return self.text(
            self.client.get(reverse("staff:booking_create"), {"prof": self.alice.pk, "jour": self.day.isoformat()})
        )

    def test_les_deux_mentions_et_la_legende_prioritaire(self):
        self.personal(title="Jury")
        page = self.create_page()
        button = self.slot_button(page, 15)
        self.assertIn('<span class="slot-flag"><svg', button)
        self.assertIn("Personnel</span>", button)
        self.assertIn("Prioritaire</span>", button)
        self.assertLess(button.index("Personnel</span>"), button.index("Prioritaire</span>"))
        self.assertIn("bloqué par le créneau personnel « Jury » : confirmation demandée, créneau "
                      "prioritaire", button)
        # Le seul créneau prioritaire du jour est bloqué : sa légende reste, avec celle de « Personnel ».
        self.assertIn('<span class="priority-badge">', page)
        self.assertIn("Tous les élèves peuvent y être placés", page)
        self.assertIn('<span class="personal-badge is-blocking">', page)
        # La question posée plus bas se rapporte donc à un créneau visiblement marqué « Prioritaire ».
        self.assertIn("L'élève prépare-t-il un examen prochainement\u00a0?", page)
        # Un créneau ordinaire du même jour ne porte aucune des deux mentions.
        ordinary = self.slot_button(page, 10)
        self.assertNotIn("slot-flag", ordinary)

    def test_deplacement_aussi(self):
        self.personal(title="Jury")
        booking = self.booking(self.alice, self.at(10))
        self.login(self.prof_alice)
        page = self.text(
            self.client.get(
                reverse("staff:booking_move", args=[booking.pk]), {"prof": self.alice.pk, "jour": self.day.isoformat()}
            )
        )
        button = self.slot_button(page, 15)
        self.assertIn("Personnel</span>", button)
        self.assertIn("Prioritaire</span>", button)
        self.assertIn('<span class="priority-badge">', page)
        self.assertIn("L'élève prépare-t-il un examen prochainement\u00a0?", page)

    def test_deja_reserve_et_personnel(self):
        booking, _ = create_booking(
            teacher_id=self.alice.pk,
            starts_at=self.at(15),
            student=StudentInput("Martin", "Léa", "non@example.invalid", "Violon"),
            priority_answer="no",
        )
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.personal(title="Jury")
        page = self.create_page()
        button = self.slot_button(page, 15)
        self.assertIn("Personnel</span>", button)
        self.assertIn("Déjà réservé (« Non »)</span>", button)
        self.assertNotIn("Prioritaire</span>", button)
        self.assertIn('<span class="replaceable-badge">Déjà réservé</span>', page)

    def test_sans_creneau_personnel_rien_ne_change(self):
        page = self.create_page()
        button = self.slot_button(page, 15)
        self.assertIn("slot-button slot-priority", button)
        self.assertIn("Prioritaire</span>", button)
        self.assertNotIn("Personnel</span>", button)
        self.assertNotIn('<span class="personal-badge', page)

    def test_simple_note_ne_marque_rien(self):
        self.personal(title="Jury", blocks=False)
        button = self.slot_button(self.create_page(), 15)
        self.assertIn("slot-button slot-priority", button)
        self.assertNotIn("Personnel</span>", button)


class ErrorSummaryTargetTests(PersonalStaffBase):
    """Constat 3 : chaque lien du résumé des erreurs est une cible d'au moins 24 px, espacée de la suivante."""

    def test_regle_de_la_feuille_de_style(self):
        css = pathlib.Path(finders.find("resco/css/app.css")).read_text(encoding="utf-8")
        block = re.search(r"\n\.error-summary li a \{([^}]*)\}", css)
        self.assertIsNotNone(block, "règle des liens du résumé des erreurs absente")
        body = block.group(1).replace(" ", "")
        # En bloc depuis l'audit DES-08 (puce alignée sur la première ligne d'un message long).
        for declaration in ("display:block", "min-height:24px"):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, body)
        self.assertRegex(css, r"\n\.error-summary li \+ li \{\s*margin-top:4px;")

    def test_formulaire_sans_les_heures(self):
        self.login(self.admin)
        page = self.text(self.add(start_time="", end_time=""))
        self.assertIn('<div class="error-summary"', page)
        self.assertIn('href="#id_start_time">Heure de début : Indiquez une heure.</a>', page)
        self.assertIn('href="#id_end_time">Heure de fin : Indiquez une heure.</a>', page)


    def test_libelle_du_creneau_dans_le_resume(self):
        """Vu en revérifiant les autres formulaires : le champ du créneau n'avait pas de libellé, et le résumé disait
        « creneau : Choisissez un créneau dans la liste. » (nom technique du champ)."""
        self.login(self.manager)
        page = self.text(self.client.post(reverse("staff:booking_create"), {"prof": self.alice.pk}))
        self.assertIn('href="#id_creneau">Créneau\u00a0: Choisissez un créneau dans la liste.</a>', page)
        self.assertNotIn(">creneau", page)
        booking = self.booking(self.alice, self.at(10))
        page = self.text(
            self.client.post(
                reverse("staff:booking_move", args=[booking.pk]), {"version": booking.version, "prof": self.alice.pk}
            )
        )
        self.assertIn('href="#id_creneau">Créneau\u00a0: Choisissez un créneau dans la liste.</a>', page)


class SlotGoneTests(PersonalStaffBase):
    """Constat 4 : créneau supprimé entre l'affichage du formulaire et son envoi."""

    def setUp(self):
        super().setUp()
        self.slot = self.personal(note="Salle 12")
        self.pk = self.slot.pk  # gardé : delete() remet slot.pk à None
        self.next = f"{reverse('staff:agenda')}?semaine={self.monday.isoformat()}&prof={self.alice.pk}"

    def edit_data(self, **overrides):
        data = self.form_data(
            modifie=self.slot.updated_at.isoformat(), title="Jury d'examen", note="Salle 14\nApporter les partitions",
            end_time="16:30", next=self.next,
        )
        data.pop("prof")
        data.update(overrides)
        return data

    def assertGonePage(self, response):
        self.assertEqual(response.status_code, 404)
        page = self.text(response)
        self.assertIn("<title>Créneau personnel introuvable", page)
        self.assertIn(GONE, page)
        self.assertNotIn("Cette page n'existe pas ou n'est plus disponible", page)
        return page

    def test_modifier_apres_suppression(self):
        self.login(self.prof_alice)
        url = reverse("staff:personal_slot_edit", args=[self.pk])
        self.assertEqual(self.client.get(url, {"next": self.next}).status_code, 200)
        self.slot.delete()  # un autre agent le supprime pendant que le formulaire est ouvert
        page = self.assertGonePage(self.client.post(url, self.edit_data()))
        # La saisie n'est pas perdue : elle est redonnée, échappée, pour l'ajouter de nouveau.
        self.assertIn("Vos modifications n'ont pas été enregistrées.", page)
        self.assertIn("<dd>Jury d'examen</dd>", page)
        self.assertIn("Salle 14<br>Apporter les partitions", page)
        self.assertIn("de 15:00 à 16:30", page)
        self.assertIn("<dt>Bloquer les réservations</dt><dd>Oui</dd>", page)
        # Retour vers l'agenda d'où venait l'agent, et ajout avec la date et les heures reprises (jamais le titre ni la
        # note dans l'adresse).
        self.assertIn(f'href="{self.next}"', page)
        self.assertIn("Retour à l'agenda", page)
        add = re.search(r'href="(%s\?[^"]*)"' % re.escape(reverse("staff:personal_slot_add")), page)
        self.assertIsNotNone(add)
        link = add.group(1).replace("&amp;", "&")
        self.assertIn(f"jour={self.day.isoformat()}", link)
        self.assertIn("debut=15%3A00", link)
        self.assertIn("fin=16%3A30", link)
        self.assertNotIn("Jury", link)
        self.assertNotIn("Salle", link)
        prefilled = self.text(self.client.get(link))
        self.assertIn('value="15:00"', prefilled)
        self.assertIn('value="16:30"', prefilled)
        self.assertFalse(PersonalSlot.objects.exists())
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_personal_slot_updated").exists())

    def test_supprimer_apres_suppression(self):
        self.login(self.manager)
        url = reverse("staff:personal_slot_delete", args=[self.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.slot.delete()
        page = self.assertGonePage(self.client.post(url, {"next": self.next}))
        self.assertIn("S'il a été supprimé entre-temps, vous n'avez plus rien à faire.", page)
        self.assertIn(f'href="{self.next}"', page)
        self.assertNotIn("Vos modifications n'ont pas été enregistrées", page)
        self.assertNotIn(f'href="{reverse("staff:personal_slot_add")}?', page)
        self.assertFalse(SecurityEvent.objects.filter(kind="staff_personal_slot_deleted").exists())

    def test_detail_d_un_creneau_supprime(self):
        self.login(self.admin)
        url = reverse("staff:personal_slot_detail", args=[self.pk])
        self.slot.delete()
        page = self.assertGonePage(self.client.get(url, {"next": reverse("administration:availability")}))
        # Venu d'une autre page que l'agenda : le bouton y ramène et le dit.
        self.assertIn("Retour à la page précédente", page)
        self.assertGonePage(self.client.get(url, {"fragment": "1"}))  # la boîte de dialogue laisse la page s'afficher

    def test_meme_page_hors_perimetre_sans_reveler_le_creneau(self):
        other = self.personal(teacher=self.bruno, title="Secret")
        self.login(self.manager_alice)
        hidden = self.assertGonePage(
            self.client.post(reverse("staff:personal_slot_edit", args=[other.pk]), self.edit_data())
        )
        self.slot.delete()
        gone = self.assertGonePage(
            self.client.post(reverse("staff:personal_slot_edit", args=[self.pk]), self.edit_data())
        )
        main = re.compile(r"<main.*</main>", re.S)
        normalize = re.compile(r'name="csrfmiddlewaretoken" value="[^"]*"')
        self.assertEqual(normalize.sub("", main.search(hidden).group(0)), normalize.sub("", main.search(gone).group(0)))
        self.assertNotIn("Secret", hidden)
        self.assertNotIn("Bruno", main.search(hidden).group(0))
        other.refresh_from_db()
        self.assertEqual(other.title, "Secret")
        self.assertTrue(
            SecurityEvent.objects.filter(kind="staff_personal_slot_refused", detail__personal_slot=other.pk).exists()
        )
        delete = self.client.post(reverse("staff:personal_slot_delete", args=[other.pk]))
        self.assertGonePage(delete)
        self.assertTrue(PersonalSlot.objects.filter(pk=other.pk).exists())

    def test_lecteur_sans_bouton_d_ajout(self):
        self.login(self.reader)
        self.slot.delete()
        page = self.assertGonePage(
            self.client.post(reverse("staff:personal_slot_edit", args=[self.pk]), self.edit_data())
        )
        self.assertNotIn(f'href="{reverse("staff:personal_slot_add")}?', page)

    def test_formulaire_vide_sans_saisie_redonnee(self):
        self.login(self.admin)
        self.slot.delete()
        page = self.assertGonePage(self.client.post(reverse("staff:personal_slot_edit", args=[self.pk])))
        self.assertNotIn("Vos modifications n'ont pas été enregistrées", page)
        self.assertNotIn(f'href="{reverse("staff:personal_slot_add")}?', page)

    def test_inconnu_en_get(self):
        self.login(self.admin)
        for name in ("staff:personal_slot_detail", "staff:personal_slot_edit", "staff:personal_slot_delete"):
            with self.subTest(page=name):
                self.assertGonePage(self.client.get(reverse(name, args=[999999])))


class ConflictHeadingTests(PersonalStaffBase):
    """Constat 5 : le titre de la liste s'accorde au nombre de rendez-vous et de demandes prioritaires."""

    def heading(self, response):
        match = re.search(r'<h2 id="conflict-title">.*?</svg>\s*(.*?)</h2>', self.text(response), re.S)
        self.assertIsNotNone(match)
        return match.group(1).strip()

    def test_un_rendez_vous(self):
        self.booking(self.alice, self.at(15, 30))
        self.login(self.admin)
        response = self.add()
        self.assertEqual(self.heading(response), "Un rendez-vous est déjà pris sur ces heures")
        self.assertIn("Ce rendez-vous reste en place", self.text(response))

    def test_deux_rendez_vous(self):
        self.booking(self.alice, self.at(15))
        self.booking(self.alice, self.at(15, 30))
        self.login(self.admin)
        response = self.add()
        self.assertEqual(self.heading(response), "Des rendez-vous sont déjà pris sur ces heures")
        self.assertIn("Ces rendez-vous restent en place", self.text(response))

    def claim(self, minute=0, email="oui@example.invalid"):
        return make_booking(self.alice, self.at(15, minute), status=Booking.Status.CLAIM, email=email)

    def test_un_rendez_vous_et_une_demande(self):
        self.booking(self.alice, self.at(15, 30))
        self.claim()
        self.login(self.admin)
        self.assertEqual(
            self.heading(self.add()),
            "Un rendez-vous est déjà pris et une demande prioritaire attend sa confirmation sur ces heures",
        )

    def test_deux_rendez_vous_et_deux_demandes(self):
        self.booking(self.alice, self.at(15))
        self.booking(self.alice, self.at(15, 30))
        self.claim(0, "a@example.invalid")
        self.claim(30, "b@example.invalid")
        self.login(self.admin)
        self.assertEqual(
            self.heading(self.add()),
            "Des rendez-vous sont déjà pris et des demandes prioritaires attendent leur confirmation sur ces heures",
        )

    def test_demandes_seules(self):
        self.claim(0, "a@example.invalid")
        self.login(self.admin)
        self.assertEqual(
            self.heading(self.add()), "Une demande prioritaire attend sa confirmation sur ces heures"
        )
        self.claim(30, "b@example.invalid")
        self.assertEqual(
            self.heading(self.add()), "Des demandes prioritaires attendent leur confirmation sur ces heures"
        )

    def test_modification_qui_couvre_un_rendez_vous(self):
        slot = self.personal()
        self.booking(self.alice, self.at(16))
        self.login(self.admin)
        data = self.form_data(modifie=slot.updated_at.isoformat(), end_time="17:00")
        data.pop("prof")
        response = self.client.post(reverse("staff:personal_slot_edit", args=[slot.pk]), data)
        self.assertEqual(self.heading(response), "Un rendez-vous est déjà pris sur ces heures")
        self.assertEqual(PersonalSlot.objects.get().title, TITLE)
        self.assertEqual(PersonalSlot.objects.get().ends_at, self.at(16))
        self.assertEqual(dt.timedelta(hours=1), slot.ends_at - slot.starts_at)
