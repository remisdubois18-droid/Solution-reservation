"""Créneaux prioritaires dans l'espace agents : agenda, détail, liste, saisie, déplacement, modification.

- Les créneaux prioritaires libres se distinguent (mention « Prioritaire · libre », bordure en tirets) ; les
  rendez-vous pris sur un créneau prioritaire portent « Prioritaire · Oui/Non », et « remplaçable » avec la date
  limite pour un « Non » encore remplaçable.
- Un agent qui gère le professeur saisit un rendez-vous sur un créneau prioritaire en indiquant la réponse, et peut
  remplacer lui-même un rendez-vous « Non » par un élève prioritaire. Un lecteur ne voit aucun bouton d'action.
- Les ouvertures prioritaires de la semaine se créent, se modifient et se suppriment depuis l'agenda.
"""

import datetime as dt
import re
from html import unescape
from urllib.parse import urlencode

from django.urls import reverse

from core.models import AvailabilityException, Booking, OutboundEmail, SecurityEvent, SiteSettings
from core.services import priority
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_user, next_weekday
from staff.tests.helpers import Role, StaffTestCase


class PriorityStaffBase(StaffTestCase):
    def setUp(self):
        super().setUp()
        # Alice : ouverture prioritaire un jeudi (jour sans horaire hebdomadaire), de 10 h à 11 h.
        self.thursday = next_weekday(3, hour=10, weeks_ahead=2)
        self.opening = AvailabilityException.objects.create(
            teacher=self.alice,
            kind="open",
            starts_at=self.thursday,
            ends_at=self.thursday + dt.timedelta(hours=1),
            priority=True,
            replace_hours=48,
        )
        self.week = self.thursday.date() - dt.timedelta(days=3)

    def text(self, response):
        return unescape(response.content.decode())

    def book(self, answer, email="non@example.invalid", starts_at=None, **kwargs):
        booking, _ = create_booking(
            teacher_id=self.alice.pk,
            starts_at=starts_at or self.thursday,
            student=StudentInput("Martin", "Léa", email, "Violon"),
            priority_answer=answer,
            **kwargs,
        )
        return booking

    def agenda(self, **query):
        params = {"semaine": self.week.isoformat(), "prof": self.alice.pk}
        params.update(query)
        return self.client.get(reverse("staff:agenda"), params)


class AgendaTests(PriorityStaffBase):
    def test_creneaux_prioritaires_libres_signales(self):
        self.login(self.manager)
        page = self.text(self.agenda())
        self.assertIn("agenda-event agenda-free-slot", page)
        self.assertIn("Prioritaire · libre", page)
        self.assertIn("créneau prioritaire libre, proposé en priorité aux élèves qui préparent un examen", page)
        self.assertIn(reverse("staff:booking_create"), page)
        # Les créneaux libres ne comptent pas comme des rendez-vous.
        self.assertIn("0 rendez-vous affiché", page)
        self.assertIn("2 créneaux prioritaires libres", page)

    def test_lecteur_voit_avec_le_seul_lien_de_saisie(self):
        """Version 0.7.0-rc3 : le créneau libre mène à la saisie ; aucune autre action sur l'agenda."""
        self.login(self.reader)
        page = self.text(self.agenda())
        self.assertIn("Prioritaire · libre", page)
        self.assertIn("saisir un rendez-vous", page)
        self.assertNotIn("voir les autres actions", page)
        self.assertNotIn(reverse("staff:agenda_actions"), page)
        self.assertNotIn('data-menu-entry="creneaux-prioritaires"', page)
        self.assertNotIn("Des créneaux prioritaires", page)
        self.assertNotIn(reverse("administration:availability_open_edit", args=[self.opening.pk]), page)

    def test_rendez_vous_non_marque_remplacable(self):
        self.book("no")
        self.login(self.manager)
        page = self.text(self.agenda())
        self.assertIn("is-priority is-replaceable", page)
        # Case de la vue Semaine : « ★ Prioritaire · Non · remplaçable » (« ★ Prioritaire · » s'efface si la place
        # manque), puis la date limite en court.
        self.assertIn("<span>Non · remplaçable</span><span>", page)
        self.assertRegex(page, r"<span>Non · remplaçable</span><span><svg[^>]*>.*?</svg>Prioritaire ·</span>")
        deadline = priority.deadline_text(self.thursday - dt.timedelta(hours=48))
        # La date limite est aussi écrite dans la case de la vue Semaine, en court.
        short = priority.short_deadline_text(self.thursday - dt.timedelta(hours=48))
        # Nom lu de la case : les mots écrits dans la case, puis la date complète (revue finale de la 0.5.0).
        self.assertIn(f"remplaçable jusqu'au {short} ({deadline})", page)
        self.assertIn(f'<span class="event-replaceable">jusqu\'au {short}</span>', page)
        self.assertRegex(short, r"^\d\d/\d\d \d\d:\d\d$")

    def test_rendez_vous_oui_marque(self):
        self.book("yes")
        self.login(self.manager)
        page = self.text(self.agenda(vue="liste"))
        self.assertIn("Prioritaire · Oui", page)
        self.assertNotIn("remplaçable", page)

    def test_ouvertures_de_la_semaine_modifiables_depuis_l_agenda(self):
        self.login(self.prof_alice)
        page = self.text(self.agenda())
        # Liste des ouvertures (prioritaires ou non) et des fermetures de la semaine, au-dessus de la grille.
        self.assertIn("Créneaux ponctuels, prioritaires et fermetures de la semaine", page)
        self.assertIn("jusqu'à 48 heures avant le rendez-vous", page)
        self.assertIn(reverse("administration:availability_open_edit", args=[self.opening.pk]), page)
        self.assertIn(reverse("administration:availability_open_delete", args=[self.opening.pk]), page)
        # « Ajouter ou modifier › Des créneaux prioritaires » de la barre (version 0.7.0-rc2).
        self.assertIn('data-menu-entry="creneaux-prioritaires"', page)
        self.assertIn("Des créneaux prioritaires", page)
        self.assertIn(reverse("administration:availability_open_add", args=[self.alice.pk]), page)

    def test_professeur_sans_tous_les_professeurs_ne_voit_que_son_agenda(self):
        prof = make_user(Role.PROFESSOR, teacher=self.bruno, all_teachers=False)
        self.login(prof)
        page = self.text(self.client.get(reverse("staff:agenda"), {"semaine": self.week.isoformat()}))
        self.assertNotIn("Prioritaire · libre", page)
        self.assertNotIn("Créneaux ponctuels, prioritaires et fermetures de la semaine", page)

    def test_demande_prioritaire_hors_de_la_grille(self):
        self.book("no", email_verified=True)
        settings = SiteSettings.load()
        settings.require_email_confirmation = True
        settings.save()
        claim = self.book("yes", email="oui@example.invalid")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        self.login(self.manager)
        page = self.text(self.agenda())
        self.assertIn("1 rendez-vous affiché", page)
        self.assertNotIn("oui@example.invalid", page)


class DetailTests(PriorityStaffBase):
    def test_detail_d_un_rendez_vous_non(self):
        booking = self.book("no")
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[booking.pk])))
        self.assertIn("L'élève prépare-t-il un examen prochainement ?", page)
        self.assertIn("un élève prioritaire peut prendre la place de ce rendez-vous jusqu'au", page)
        self.assertIn("Remplacer par un élève prioritaire", page)
        query = urlencode({"prof": self.alice.pk, "jour": self.thursday.date().isoformat()})
        self.assertIn(query.split("&")[0], page)

    def test_lecteur_sans_bouton_de_remplacement(self):
        booking = self.book("no")
        self.login(self.reader)
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[booking.pk])))
        self.assertIn("Non", page)
        self.assertNotIn("Remplacer par un élève prioritaire", page)

    def test_qui_remplace_qui(self):
        old = self.book("no")
        new = self.book("yes", email="oui@example.invalid")
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[old.pk])))
        self.assertIn(f"Remplacé par le rendez-vous {new.reference}", page)
        self.assertIn(priority.REPLACED_REASON, page)
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[new.pk])))
        self.assertIn(f"Remplace le rendez-vous {old.reference}", page)
        self.assertIn(f"pris la place du rendez-vous {old.reference}", page)


class CreateTests(PriorityStaffBase):
    def create_url(self, **query):
        params = {"prof": self.alice.pk, "jour": self.thursday.date().isoformat(), "creneau": self.thursday.isoformat()}
        params.update(query)
        return f"{reverse('staff:booking_create')}?{urlencode(params)}"

    def post_create(self, **data):
        payload = {
            "prof": self.alice.pk,
            "jour": self.thursday.date().isoformat(),
            "creneau": self.thursday.isoformat(),
            "student_last_name": "Durand",
            "student_first_name": "Hugo",
            "email": "oui@example.invalid",
            "instrument": "Piano",
            "phone": "",
        }
        payload.update(data)
        return self.client.post(reverse("staff:booking_create"), payload)

    def test_saisie_pose_la_question(self):
        self.login(self.manager)
        page = self.text(self.client.get(self.create_url()))
        self.assertIn("Créneau prioritaire : L'élève prépare-t-il un examen prochainement ?", page)
        self.assertRegex(page, r'value="%s"[^>]* checked' % re.escape(self.thursday.isoformat()))

    def test_saisie_avec_la_reponse(self):
        self.login(self.manager)
        response = self.post_create(priority_answer="no")
        booking = Booking.objects.get(email="oui@example.invalid")
        self.assertRedirects(response, reverse("staff:booking_detail", args=[booking.pk]), fetch_redirect_response=False)
        self.assertEqual(booking.priority_answer, "no")

    def test_reponse_facultative_pour_un_agent(self):
        self.login(self.manager)
        self.post_create(priority_answer="")
        self.assertEqual(Booking.objects.get(email="oui@example.invalid").priority_answer, "")

    def test_agent_remplace_un_rendez_vous_non(self):
        old = self.book("no")
        self.login(self.prof_alice)
        page = self.text(self.client.get(self.create_url(reponse="yes")))
        self.assertIn("Déjà réservé", page)
        response = self.post_create(priority_answer="yes")
        self.assertEqual(response.status_code, 302)
        old.refresh_from_db()
        new = Booking.objects.get(email="oui@example.invalid")
        self.assertEqual(old.replaced_by, new)
        self.assertTrue(OutboundEmail.objects.filter(booking=old, kind="family_replaced").exists())
        event = SecurityEvent.objects.get(kind="staff_booking_created")
        self.assertEqual(event.detail["replaced"], old.pk)
        self.assertIn("Il remplace le rendez-vous", " ".join(self.messages_of(response)))

    def test_agent_non_sur_un_creneau_deja_reserve(self):
        old = self.book("no")
        self.login(self.manager)
        response = self.post_create(priority_answer="no")
        self.assertEqual(response.status_code, 200)
        self.assertIn("il ne peut être pris que pour un élève prioritaire", self.text(response))
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CONFIRMED)

    def test_lecteur_saisit_sur_un_creneau_prioritaire_libre(self):
        """Version 0.7.0-rc3 : un agenda consulté propose la saisie sur ses créneaux libres, prioritaires compris."""
        self.login(self.reader)
        response = self.post_create(priority_answer="yes")
        booking = Booking.objects.get(email="oui@example.invalid")
        self.assertRedirects(response, reverse("staff:booking_detail", args=[booking.pk]), fetch_redirect_response=False)
        self.assertEqual(booking.priority_answer, "yes")

    def test_lecteur_ne_remplace_pas_un_rendez_vous_non(self):
        """Prendre la place d'un rendez-vous « Non » reste à qui gère l'agenda : le créneau n'est pas proposé au
        lecteur, et un envoi forgé est refusé comme un créneau pris ; rien n'est retiré à l'autre famille."""
        old = self.book("no")
        self.login(self.reader)
        page = self.text(self.client.get(self.create_url(reponse="yes")))
        self.assertNotIn("Déjà réservé", page)
        response = self.post_create(priority_answer="yes")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Ce créneau n'est plus disponible", self.text(response))
        old.refresh_from_db()
        self.assertEqual(old.status, Booking.Status.CONFIRMED)
        self.assertIsNone(old.replaced_by)
        self.assertFalse(Booking.objects.filter(email="oui@example.invalid").exists())
        self.assertFalse(OutboundEmail.objects.filter(booking=old, kind="family_replaced").exists())


class MoveEditTests(PriorityStaffBase):
    def test_deplacement_vers_un_creneau_prioritaire(self):
        booking = self.booking(self.alice, next_weekday(1, hour=14, weeks_ahead=2))
        self.login(self.manager)
        page = self.text(
            self.client.get(
                reverse("staff:booking_move", args=[booking.pk]),
                {"prof": self.alice.pk, "jour": self.thursday.date().isoformat()},
            )
        )
        self.assertIn("Créneau prioritaire : réponse à la question", page)
        response = self.client.post(
            reverse("staff:booking_move", args=[booking.pk]),
            {"version": booking.version, "prof": self.alice.pk, "creneau": self.thursday.isoformat(),
             "priority_answer": "yes"},
        )
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual((booking.starts_at, booking.priority_answer), (self.thursday, "yes"))

    def test_modifier_la_reponse(self):
        booking = self.book("no")
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:booking_edit", args=[booking.pk])))
        self.assertIn("Créneau prioritaire : L'élève prépare-t-il un examen prochainement ?", page)
        response = self.client.post(
            reverse("staff:booking_edit", args=[booking.pk]),
            {"version": booking.version, "student_last_name": "Martin", "student_first_name": "Léa",
             "instrument": "Violon", "email": booking.email, "phone": "", "priority_answer": "yes"},
        )
        self.assertEqual(response.status_code, 302)
        booking.refresh_from_db()
        self.assertEqual(booking.priority_answer, "yes")
        page = self.text(self.client.get(reverse("staff:booking_detail", args=[booking.pk])))
        self.assertIn("Réponse à la question du créneau prioritaire : « Non » → « Oui »", page)

    def test_rendez_vous_ordinaire_sans_champ(self):
        booking = self.booking(self.alice, next_weekday(1, hour=14, weeks_ahead=2))
        self.login(self.manager)
        page = self.text(self.client.get(reverse("staff:booking_edit", args=[booking.pk])))
        self.assertNotIn("priority_answer", page)


class ListTests(PriorityStaffBase):
    def test_filtres_et_marques(self):
        no = self.book("no")
        yes = self.book("yes", email="oui@example.invalid", starts_at=self.thursday + dt.timedelta(minutes=30))
        ordinary = self.booking(self.alice, next_weekday(1, hour=14, weeks_ahead=2))
        self.login(self.manager)
        base = {"du": "", "au": ""}
        for value, shown, hidden in (
            ("tous", {no, yes}, {ordinary}),
            ("oui", {yes}, {no, ordinary}),
            ("non", {no}, {yes, ordinary}),
            ("remplacable", {no}, {yes, ordinary}),
        ):
            with self.subTest(filtre=value):
                page = self.text(self.client.get(reverse("staff:bookings"), {**base, "prioritaire": value}))
                for booking in shown:
                    self.assertIn(reverse("staff:booking_detail", args=[booking.pk]) + "?", page)
                for booking in hidden:
                    self.assertNotIn(reverse("staff:booking_detail", args=[booking.pk]) + "?", page)
        page = self.text(self.client.get(reverse("staff:bookings"), base))
        self.assertIn("Prioritaire · Non", page)
        self.assertIn("Remplaçable jusqu'au", page)
