"""Page « Mon rendez-vous » : /rendez-vous/ (EF-06, EF-07)."""

import datetime as dt

from django.urls import reverse

from core import timeutils
from core.models import Booking, SecurityEvent
from core.services import tokens
from core.tests.factories import make_booking, make_teacher, next_weekday
from personal.tests.helpers import PersonalTestCase
from personal.views import SESSION_KEY


class HomeAccessTests(PersonalTestCase):
    def test_acces_direct_sans_session(self):
        response = self.client.get(reverse("personal:home"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Ouvrez votre lien personnel", status_code=403)
        self.assertContains(response, "Rouvrez le lien de votre e-mail", status_code=403)
        html = response.content.decode()
        for secret in ("Martin", "Léa", "Violon", self.booking.reference):
            self.assertNotIn(secret, html)

    def test_acces_avec_une_session_inventee(self):
        session = self.client.session
        session[SESSION_KEY] = 999999
        session.save()
        response = self.client.get(reverse("personal:home"))
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Ce lien n'est plus utilisable", status_code=404)

    def test_revocation_en_cours_de_session(self):
        """Si un agent révoque le lien, l'accès s'arrête à la requête suivante."""
        self.login_as_family()
        self.assertEqual(self.client.get(reverse("personal:home")).status_code, 200)

        tokens.revoke_links(self.booking)

        response = self.client.get(reverse("personal:home"))
        self.assertEqual(response.status_code, 404)
        self.assertNotContains(response, "Léa", status_code=404)
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertTrue(SecurityEvent.objects.filter(kind="personal_session_refused").exists())
        # Les autres pages sont fermées elles aussi (session vide : demande d'ouvrir le lien).
        for name in ("move", "move_confirm", "cancel", "cancelled"):
            self.assertEqual(self.client.get(reverse(f"personal:{name}")).status_code, 403, name)

    def test_revocation_arrete_aussi_les_actions(self):
        self.login_as_family()
        tokens.revoke_links(self.booking)
        response = self.client.post(reverse("personal:cancel"), {"motif": "empechement", "version": 1, "reference": self.booking.reference})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.booking_now().status, Booking.Status.CONFIRMED)

    def test_nouveau_lien_apres_revocation_remet_l_acces(self):
        self.login_as_family()
        new_token = tokens.issue_link(self.booking)
        # L'ancienne session ne marche plus, le nouveau lien oui.
        self.assertEqual(self.client.get(reverse("personal:home")).status_code, 404)
        self.assertEqual(self.open_link(token=new_token).status_code, 200)

    def test_methode_post_refusee(self):
        self.login_as_family()
        self.assertEqual(self.client.post(reverse("personal:home")).status_code, 405)


class HomeContentTests(PersonalTestCase):
    def setUp(self):
        super().setUp()
        self.login_as_family()

    def test_affiche_les_informations_du_rendez_vous(self):
        response = self.client.get(reverse("personal:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "<h1>Mon rendez-vous</h1>", html=True)
        for expected in (
            "Léa Martin",
            "Alice Martin",
            "14:00 – 14:30",
            "30&nbsp;minutes",
            "Violon",
            self.booking.reference,
            "Confirmé",
            timeutils.format_day(timeutils.to_local(self.start).date()).capitalize(),
        ):
            self.assertContains(response, expected)

    def test_la_classe_n_est_plus_affichee(self):
        # Le rendez-vous de test garde une ancienne classe (« Cycle 1 ») : elle n'apparaît plus à la famille.
        self.assertEqual(Booking.objects.get(pk=self.booking.pk).class_name, "Cycle 1")
        response = self.client.get(reverse("personal:home"))
        self.assertNotContains(response, "Cycle 1")
        self.assertNotContains(response, "Classe")
        self.assertNotContains(response, "Non précisée")

    def test_email_masque_et_telephone_absent(self):
        response = self.client.get(reverse("personal:home"))
        html = response.content.decode()
        self.assertIn("l***@ex***.fr", html)
        self.assertNotIn("lea.martin", html)
        self.assertNotIn("example.fr", html)
        self.assertNotIn("0612345678", html)
        self.assertNotIn("06 12", html)

    def test_le_gabarit_ne_recoit_pas_les_coordonnees(self):
        response = self.client.get(reverse("personal:home"))
        for key in ("booking", "link"):
            self.assertNotIn(key, response.context)
        self.assertNotIn("email", response.context["summary"])
        self.assertNotIn("phone", response.context["summary"])

    def test_actions_proposees_quand_la_modification_est_possible(self):
        response = self.client.get(reverse("personal:home"))
        ref = self.booking.reference
        self.assertContains(response, f'href="{reverse("personal:move")}?ref={ref}"')
        self.assertContains(response, f'href="{reverse("personal:cancel")}?ref={ref}"')
        self.assertContains(response, "Déplacer")
        self.assertContains(response, "Annuler le rendez-vous")
        self.assertContains(response, "jusqu'à son début")
        # Aucun formulaire : aucune action possible depuis cette page en GET.
        self.assertNotContains(response, "<form")

    def test_delai_limite_affiche(self):
        self.settings_with(family_cutoff_hours=24)
        response = self.client.get(reverse("personal:home"))
        deadline = timeutils.to_local(self.start - dt.timedelta(hours=24))
        self.assertContains(response, f"jusqu'au {timeutils.format_day(deadline.date())} à {deadline:%H:%M}")

    def test_delai_depasse_explique_et_donne_les_coordonnees(self):
        self.settings_with(
            family_cutoff_hours=48, contact_email="contact@conservatoire.example", contact_phone="04 70 00 00 00"
        )
        soon = make_booking(
            self.teacher,
            timeutils.now() + dt.timedelta(hours=5),
            email="proche@example.fr",
            student_first_name="Hugo",
            student_last_name="Proche",
        )
        client = self.client_class()
        client.get(reverse("personal:open", kwargs={"token": tokens.issue_link(soon)}))
        response = client.get(reverse("personal:home"))
        self.assertContains(response, "Hugo Proche")
        self.assertContains(response, "délai pour déplacer ou annuler ce rendez-vous en ligne est dépassé")
        self.assertContains(response, "48\u00a0heures")
        self.assertContains(response, "contact@conservatoire.example")
        self.assertContains(response, 'href="tel:0470000000"')
        self.assertNotContains(response, reverse("personal:move"))
        self.assertNotContains(response, reverse("personal:cancel"))
        self.assertContains(response, "Consulter les disponibilités")

    def test_deja_annule(self):
        Booking.objects.filter(pk=self.booking.pk).update(status=Booking.Status.CANCELLED)
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Ce rendez-vous est annulé. Son créneau a été libéré.")
        self.assertContains(response, 'class="status-badge cancelled"')
        self.assertContains(response, "Reprendre un rendez-vous")
        self.assertNotContains(response, reverse("personal:cancel"))
        self.assertNotContains(response, reverse("personal:move"))

    def test_rendez_vous_passe(self):
        past = make_booking(
            self.teacher,
            timeutils.now() - dt.timedelta(hours=3),
            email="passe@example.fr",
            student_first_name="Eva",
            student_last_name="Passe",
        )
        client = self.client_class()
        client.get(reverse("personal:open", kwargs={"token": tokens.issue_link(past)}))
        response = client.get(reverse("personal:home"))
        self.assertContains(response, "Ce rendez-vous est passé")
        self.assertContains(response, ">Passé<")
        self.assertNotContains(response, "À renseigner")
        self.assertNotContains(response, reverse("personal:cancel"))

    def test_rendez_vous_honore(self):
        Booking.objects.filter(pk=self.booking.pk).update(
            status=Booking.Status.ATTENDED, starts_at=timeutils.now() - dt.timedelta(days=1, hours=1),
            ends_at=timeutils.now() - dt.timedelta(days=1, minutes=30),
        )
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "Venu")
        self.assertContains(response, "Ce rendez-vous est passé")

    def test_professeur_desactive_ne_permet_plus_de_deplacer(self):
        self.teacher.active = False
        self.teacher.save()
        response = self.client.get(reverse("personal:home"))
        self.assertContains(response, "ne propose plus de rendez-vous en ligne")
        self.assertNotContains(response, f'href="{reverse("personal:move")}')
        self.assertContains(response, f'href="{reverse("personal:cancel")}?ref={self.booking.reference}"')
        redirect = self.client.get(reverse("personal:move"))
        self.assertRedirects(redirect, reverse("personal:home"))

    def test_aucun_autre_rendez_vous_n_est_visible(self):
        """EF-07 : la page n'expose que le rendez-vous du lien (pas ceux des autres élèves)."""
        other_teacher = make_teacher("Hugo Bernard")
        make_booking(
            other_teacher,
            next_weekday(1, hour=14),
            student_first_name="Zoé",
            student_last_name="Secrète",
            email="secret@example.fr",
            phone="0699999999",
            instrument="Harpe",
        )
        make_booking(
            self.teacher,
            next_weekday(1, hour=15),
            student_first_name="Noah",
            student_last_name="Voisin",
            email="voisin@example.fr",
            phone="0688888888",
        )
        html = self.client.get(reverse("personal:home")).content.decode()
        for secret in ("Secrète", "Zoé", "Harpe", "secret@", "0699999999", "Voisin", "Noah", "voisin@", "Hugo Bernard"):
            self.assertNotIn(secret, html)

    def test_en_tete_de_securite_et_titre_unique(self):
        response = self.client.get(reverse("personal:home"))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(response.content.decode().count("<h1"), 1)
