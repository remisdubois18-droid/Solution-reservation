"""Créneaux prioritaires dans l'espace agents : corrections après la première relecture.

- « Modifier » : passer la réponse à « Non » prévient la famille par e-mail (date limite écrite), et le formulaire le
  dit à l'agent avant qu'il enregistre.
- Détail : une demande prioritaire en attente n'est annoncée comme pouvant « prendre la place » que d'un rendez-vous
  encore remplaçable.
- Agenda : date limite écrite en court dans la case ; texte du bandeau aligné sur la mention des cases ; libellés des
  lecteurs d'écran sans majuscule au milieu de la phrase ; « Ajouter une ouverture prioritaire » aussi en vue « Tous
  les professeurs » (choix du professeur d'abord).
- Saisie et déplacement : la phrase sous la question donne la date limite du créneau choisi ; légendes écrites
  seulement quand elles s'appliquent ; chiffre du jour sans les créneaux « Déjà réservé ».
"""

import datetime as dt
from urllib.parse import parse_qs, urlencode, urlparse

from django.urls import reverse

from core.models import Booking, OutboundEmail, SecurityEvent, SiteSettings
from core.services import priority
from core.services.booking import Actor, confirm_claim
from core.tests.factories import make_user
from staff.tests.helpers import Role
from staff.tests.test_creneaux_prioritaires import PriorityStaffBase


class RelectureBase(PriorityStaffBase):
    def text(self, response):
        """Texte de la page, espaces insécables remplacées par des espaces (lisibilité des attentes)."""
        return super().text(response).replace("\u00a0", " ")

    def messages_of(self, response):
        return [message.replace("\u00a0", " ") for message in super().messages_of(response)]


class EditAnswerTests(RelectureBase):
    def setUp(self):
        super().setUp()
        self.deadline = priority.deadline_text(self.thursday - dt.timedelta(hours=48))

    def agent_booking(self, answer=""):
        return self.book(answer, actor=Actor.staff(self.manager))

    def post_edit(self, booking, answer):
        return self.client.post(
            reverse("staff:booking_edit", args=[booking.pk]),
            {"version": booking.version, "student_last_name": "Martin", "student_first_name": "Léa",
             "instrument": "Violon", "email": booking.email, "phone": "", "priority_answer": answer},
        )

    def edit_page(self, booking):
        return self.text(self.client.get(reverse("staff:booking_edit", args=[booking.pk])))

    def test_formulaire_previent_l_agent(self):
        booking = self.agent_booking("")
        self.login(self.manager)
        page = self.edit_page(booking)
        self.assertIn(
            f"Avec « Non », un élève qui prépare un examen peut prendre la place de ce rendez-vous jusqu'au "
            f"{self.deadline}.", page
        )
        self.assertIn("Si vous passez la réponse à « Non », la famille en est prévenue par e-mail, avec cette date.", page)
        self.assertIn("Avec « Oui », il n'est jamais remplacé.", page)
        self.assertNotIn("jusqu'à la date limite de l'ouverture", page)

    def test_formulaire_d_un_rendez_vous_deja_non(self):
        booking = self.book("no")
        self.login(self.manager)
        page = self.edit_page(booking)
        self.assertIn(f"peut prendre la place de ce rendez-vous jusqu'au {self.deadline}.", page)
        self.assertNotIn("Si vous passez la réponse", page)

    def test_formulaire_quand_plus_rien_n_est_remplacable(self):
        booking = self.agent_booking("")
        self.opening.replace_hours = None
        self.opening.save()
        self.login(self.manager)
        page = self.edit_page(booking)
        self.assertIn("Quelle que soit la réponse, ce rendez-vous ne peut plus être remplacé", page)
        self.assertNotIn("Si vous passez la réponse", page)

    def test_formulaire_d_une_reservation_en_attente(self):
        settings = SiteSettings.load()
        settings.require_email_confirmation = True
        settings.save()
        booking = self.book("yes")
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.login(self.manager)
        page = self.edit_page(booking)
        self.assertIn("la famille le lira dans l'e-mail envoyé quand elle confirmera sa réservation", page)

    def test_passer_a_non_previent_la_famille(self):
        booking = self.agent_booking("")
        self.login(self.manager)
        response = self.post_edit(booking, "no")
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual(booking.priority_answer, "no")
        email = OutboundEmail.objects.get(booking=booking, kind="family_priority_deadline")
        self.assertIn(f"jusqu'au {self.deadline}", email.body_text)
        self.assertIn(
            f"La famille est prévenue par e-mail qu'un élève qui prépare un examen peut prendre sa place jusqu'au "
            f"{self.deadline}.",
            " ".join(self.messages_of(response)),
        )
        # Le journal garde le nom du champ modifié, jamais la réponse elle-même.
        event = SecurityEvent.objects.get(kind="staff_booking_updated")
        self.assertEqual(event.detail["fields"], ["priority_answer"])
        self.assertNotIn("no", str(event.detail.values()).replace("priority_answer", ""))
        # L'agenda et le détail le montrent remplaçable, avec la date.
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[booking.pk])))
        self.assertIn("un élève prioritaire peut prendre la place de ce rendez-vous jusqu'au", page)

    def test_passer_a_oui_aucun_email(self):
        booking = self.book("no")
        self.login(self.manager)
        response = self.post_edit(booking, "yes")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(OutboundEmail.objects.filter(kind="family_priority_deadline").exists())
        self.assertNotIn("La famille est prévenue", " ".join(self.messages_of(response)))

    def test_professeur_qui_ne_gere_pas_ne_peut_rien_changer(self):
        booking = self.agent_booking("")
        self.login(self.prof_bruno)
        response = self.post_edit(booking, "no")
        self.assertIn(response.status_code, (403, 404))
        booking.refresh_from_db()
        self.assertEqual(booking.priority_answer, "")
        self.assertFalse(OutboundEmail.objects.filter(kind="family_priority_deadline").exists())

    def test_lecteur_ne_peut_rien_changer(self):
        booking = self.agent_booking("")
        self.login(self.reader)
        response = self.post_edit(booking, "no")
        self.assertEqual(response.status_code, 403)
        booking.refresh_from_db()
        self.assertEqual(booking.priority_answer, "")


class DetailPendingClaimTests(RelectureBase):
    def setUp(self):
        super().setUp()
        self.old = self.book("no", email_verified=True)
        settings = SiteSettings.load()
        settings.require_email_confirmation = True
        settings.save()
        self.first = self.book("yes", email="g@example.invalid")
        self.second = self.book("yes", email="h@example.invalid")
        self.assertEqual((self.first.status, self.second.status), (Booking.Status.CLAIM, Booking.Status.CLAIM))
        self.login(self.manager)

    def detail(self, booking):
        return self.text(self.client.get(reverse("staff:booking_detail", args=[booking.pk])))

    def test_rendez_vous_non_remplacable(self):
        page = self.detail(self.old)
        self.assertIn("Demandes prioritaires en attente de confirmation", page)
        self.assertIn(self.first.reference, page)
        self.assertIn("la première confirmée prendra la place de ce rendez-vous", page)

    def test_rendez_vous_oui_jamais_remplace(self):
        confirmed, _ = confirm_claim(booking_id=self.first.pk)
        self.assertEqual(confirmed.status, Booking.Status.CONFIRMED)
        page = self.detail(confirmed)
        self.assertIn(self.second.reference, page)
        self.assertIn("elle ne peut pas prendre la place de ce rendez-vous", page)
        self.assertIn("Si la famille confirme, d'autres créneaux lui sont proposés.", page)
        self.assertNotIn("prendra la place", page)
        self.assertNotIn("qu'une fois confirmée", page)

    def test_rendez_vous_non_apres_la_date_limite(self):
        self.opening.replace_hours = 24 * 60
        self.opening.save()
        page = self.detail(self.old)
        self.assertIn("elles ne peuvent pas prendre la place de ce rendez-vous", page)
        self.assertIn("Si l'une de ces familles confirme, d'autres créneaux lui sont proposés.", page)
        self.assertNotIn("prendra la place", page)


class AgendaTextsTests(RelectureBase):
    def test_date_limite_courte_dans_la_case(self):
        self.book("no")
        self.login(self.manager)
        page = self.text(self.agenda())
        short = priority.short_deadline_text(self.thursday - dt.timedelta(hours=48))
        self.assertIn(f'<span class="event-replaceable">jusqu\'au {short}</span>', page)

    def test_bandeau_aligne_sur_la_mention_des_cases(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda())
        self.assertIn("signalés dans l'agenda par la mention « Prioritaire · libre »", page)
        self.assertNotIn("Créneau prioritaire libre", page)

    def test_libelles_des_lecteurs_d_ecran_sans_majuscule(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda())
        day = priority.timeutils.format_day(self.thursday.date(), with_year=False)
        self.assertIn(f"Modifier<span class=\"sr-only\"> les créneaux prioritaires du {day}, de 10:00 à 11:00", page)
        self.assertIn(f"Supprimer<span class=\"sr-only\"> les créneaux prioritaires du {day}, de 10:00 à 11:00", page)
        self.assertNotIn(f"du {day[0].upper()}{day[1:]}", page)

    def test_tous_les_professeurs_bouton_vers_le_choix_du_professeur(self):
        self.login(self.manager)
        page = self.text(self.agenda(prof=""))
        # « Ajouter ou modifier › Des créneaux prioritaires » (version 0.7.0-rc2).
        self.assertIn('data-menu-entry="creneaux-prioritaires"', page)
        self.assertIn("Des créneaux prioritaires", page)
        choose = reverse("administration:availability_open_add_choose")
        self.assertIn(choose + "?", page)

    def test_tous_les_professeurs_un_seul_professeur_gere(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda(prof=""))
        self.assertIn(reverse("administration:availability_open_add", args=[self.alice.pk]) + "?", page)
        self.assertNotIn(reverse("administration:availability_open_add_choose"), page)

    def test_lecteur_tous_les_professeurs_sans_bouton(self):
        self.login(self.reader)
        page = self.text(self.agenda(prof=""))
        self.assertNotIn('data-menu-entry="creneaux-prioritaires"', page)
        self.assertNotIn("Des créneaux prioritaires", page)


class SlotNotesTests(RelectureBase):
    def create_page(self, **query):
        params = {"prof": self.alice.pk, "jour": self.thursday.date().isoformat()}
        params.update(query)
        return self.text(self.client.get(f"{reverse('staff:booking_create')}?{urlencode(params)}"))

    def test_saisie_date_limite_du_creneau_choisi(self):
        self.login(self.manager)
        page = self.create_page(creneau=self.thursday.isoformat())
        deadline = priority.deadline_text(self.thursday - dt.timedelta(hours=48))
        self.assertIn(
            f"Avec la réponse « Non », un élève qui prépare un examen pourra prendre la place de ce rendez-vous "
            f"jusqu'au {deadline}", page
        )
        self.assertIn("data-priority-note-target", page)
        self.assertNotIn("jusqu'à la date limite de l'ouverture", page)

    def test_saisie_sans_creneau_choisi_regle_et_exemple(self):
        self.login(self.manager)
        page = self.create_page()
        deadline = priority.deadline_text(self.thursday - dt.timedelta(hours=48))
        self.assertIn(
            f"jusqu'à 48 heures avant son début (pour 10:00, jusqu'au {deadline})", page
        )
        # Chaque créneau porte sa propre phrase, recopiée sous la question par le script de la page.
        later = priority.deadline_text(self.thursday + dt.timedelta(minutes=30) - dt.timedelta(hours=48))
        self.assertIn(f"jusqu'au {later}", page)
        self.assertIn('data-priority-note="', page)

    def test_legendes_seulement_quand_elles_s_appliquent(self):
        self.login(self.manager)
        page = self.create_page()
        self.assertIn("Tous les élèves peuvent y être placés", page)
        self.assertNotIn("Créneau prioritaire réservé avec la réponse", page)
        self.assertNotIn("une étoile", page)

    def test_seulement_des_creneaux_deja_reserves(self):
        self.book("no")
        self.book("no", email="deux@example.invalid", starts_at=self.thursday + dt.timedelta(minutes=30))
        self.login(self.manager)
        page = self.create_page(reponse="yes")
        self.assertNotIn("Tous les élèves peuvent y être placés", page)
        self.assertIn("Créneau prioritaire réservé avec la réponse « Non »", page)
        self.assertIn("il ne peut être pris qu'avec « Oui »", page)
        # Le chiffre du jour ne compte que les créneaux libres ; l'étoile signale les « Déjà réservé ».
        self.assertIn("aucun créneau libre, et 2 créneaux prioritaires déjà réservés avec la réponse « Non »", page)
        self.assertIn("une étoile", page)

    def test_deplacement_date_limite_du_creneau(self):
        booking = self.future_booking(self.alice)
        self.login(self.manager)
        page = self.text(
            self.client.get(
                reverse("staff:booking_move", args=[booking.pk]),
                {"prof": self.alice.pk, "jour": self.thursday.date().isoformat()},
            )
        )
        self.assertIn("jusqu'à 48 heures avant son début (pour 10:00, jusqu'au", page)
        self.assertIn("data-priority-note-target", page)
        self.assertNotIn("jusqu'à la date limite de l'ouverture", page)

    def test_deplacement_creneau_choisi_et_reaffiche(self):
        booking = self.future_booking(self.alice)
        self.login(make_user(Role.MANAGER, contacts="all"))
        # Formulaire envoyé avec une réponse non valable : la page revient avec la phrase du créneau coché.
        response = self.client.post(
            reverse("staff:booking_move", args=[booking.pk]),
            {"version": booking.version, "prof": self.alice.pk, "jour": self.thursday.date().isoformat(),
             "creneau": self.thursday.isoformat(), "priority_answer": "peut-être"},
        )
        self.assertEqual(response.status_code, 200)
        deadline = priority.deadline_text(self.thursday - dt.timedelta(hours=48))
        self.assertIn(f"pourra prendre la place de ce rendez-vous jusqu'au {deadline}", self.text(response))
        booking.refresh_from_db()
        self.assertNotEqual(booking.starts_at, self.thursday)


class ChooseTeacherLinkTests(RelectureBase):
    def test_lien_garde_le_jour_et_le_retour(self):
        self.login(self.manager)
        page = self.text(self.agenda(prof=""))
        # Lien de « Ajouter ou modifier › Des créneaux prioritaires » : la page « Pour quel professeur ? », avec la
        # cible (créneaux prioritaires), le jour et le retour à l'agenda.
        entry = page.index('data-menu-entry="creneaux-prioritaires"')
        start = page.rindex(reverse("administration:availability_open_add_choose"), 0, entry)
        url = page[start:page.index('"', start)]
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["cible"], ["ajouter-creneaux-prioritaires"])
        self.assertIn("jour", query)
        self.assertTrue(query["next"][0].startswith(reverse("staff:agenda")))
