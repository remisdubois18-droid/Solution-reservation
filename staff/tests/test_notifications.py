"""Préférences de notification du professeur (staff:notifications, EF-17)."""

from core.models import SecurityEvent, StaffUser, Teacher
from core.tests.factories import make_user
from staff.tests.helpers import StaffTestCase


class NotificationsTests(StaffTestCase):
    def setUp(self):
        super().setUp()
        self.alice.notification_email = "alice@example.invalid"
        self.alice.notify_each_event = True
        self.alice.notify_daily_digest = False
        self.alice.digest_hour = 7
        self.alice.save()

    def page(self):
        return self.client.get(self.url("staff:notifications"))

    def save(self, **data):
        payload = {
            "notification_email": "nouvelle@example.invalid",
            "notify_each_event": "on",
            "notify_daily_digest": "on",
            "digest_hour": "8",
        }
        payload.update(data)
        # Une case décochée n'est pas envoyée par le navigateur.
        payload = {key: value for key, value in payload.items() if value is not None}
        return self.client.post(self.url("staff:notifications"), payload)

    def alice_now(self):
        return Teacher.objects.get(pk=self.alice.pk)

    # --- Professeur lié à une fiche -------------------------------------------------------------

    def test_formulaire_prerempli_avec_la_fiche(self):
        self.login(self.prof_alice)
        response = self.page()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="alice@example.invalid"')
        self.assertContains(response, "Fiche d&#x27;Alice Martin")  # élision (« de Alice » avant)
        self.assertRegex(self.html(response), r'name="notify_each_event"[^>]*\bchecked\b')
        self.assertNotRegex(self.html(response), r'name="notify_daily_digest"[^>]*\bchecked\b')
        self.assertContains(response, '<option value="7" selected>07 h</option>')

    def test_enregistrement(self):
        self.login(self.prof_alice)
        response = self.save()
        self.assertRedirects(response, self.url("staff:notifications"), fetch_redirect_response=False)
        alice = self.alice_now()
        self.assertEqual(alice.notification_email, "nouvelle@example.invalid")
        self.assertTrue(alice.notify_each_event)
        self.assertTrue(alice.notify_daily_digest)
        self.assertEqual(alice.digest_hour, 8)
        self.assertIn("préférences de notification ont été enregistrées", self.messages_of(response)[0])

    def test_decocher_tout(self):
        self.login(self.prof_alice)
        response = self.save(notify_each_event=None, notify_daily_digest=None, notification_email="")
        self.assertEqual(response.status_code, 302)
        alice = self.alice_now()
        self.assertFalse(alice.notify_each_event)
        self.assertFalse(alice.notify_daily_digest)
        self.assertEqual(alice.notification_email, "")

    def test_seulement_le_recapitulatif_quotidien(self):
        self.login(self.prof_alice)
        self.save(notify_each_event=None, digest_hour="18")
        alice = self.alice_now()
        self.assertFalse(alice.notify_each_event)
        self.assertTrue(alice.notify_daily_digest)
        self.assertEqual(alice.digest_hour, 18)

    def test_adresse_obligatoire_si_une_notification_est_demandee(self):
        self.login(self.prof_alice)
        response = self.save(notification_email="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="error-summary"')
        self.assertContains(response, "Indiquez l&#x27;adresse e-mail qui doit recevoir ces messages")
        self.assertEqual(self.alice_now().notification_email, "alice@example.invalid")

    def test_adresse_invalide(self):
        self.login(self.prof_alice)
        response = self.save(notification_email="pas-un-mail")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Saisissez une adresse e-mail valide")
        self.assertEqual(self.alice_now().notification_email, "alice@example.invalid")

    def test_heure_invalide(self):
        self.login(self.prof_alice)
        for bad in ("24", "-1", "abc", ""):
            response = self.save(digest_hour=bad)
            self.assertEqual(response.status_code, 200, bad)
        self.assertEqual(self.alice_now().digest_hour, 7)

    def test_un_professeur_ne_modifie_que_sa_propre_fiche(self):
        self.login(self.prof_bruno)
        response = self.save(teacher=self.alice.pk, pk=self.alice.pk, id=self.alice.pk)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.alice_now().notification_email, "alice@example.invalid")
        bruno = Teacher.objects.get(pk=self.bruno.pk)
        self.assertEqual(bruno.notification_email, "nouvelle@example.invalid")

    def test_enregistrement_journalise(self):
        self.login(self.prof_alice)
        self.save()
        event = SecurityEvent.objects.get(kind="staff_notifications_updated")
        self.assertEqual(event.user, self.prof_alice)
        self.assertNotIn("nouvelle@example.invalid", str(event.detail))

    def test_libelles_et_aides(self):
        self.login(self.prof_alice)
        response = self.page()
        for text in (
            "Adresse e-mail de notification",
            "Un e-mail à chaque événement",
            "Un récapitulatif quotidien",
            "Heure d&#x27;envoi du récapitulatif",
        ):
            self.assertContains(response, text)
        self.assertContains(response, "<fieldset")
        self.assertContains(response, "<legend>")

    # --- Autres rôles -------------------------------------------------------------------------

    def test_autres_roles_renvoyes_a_l_administrateur(self):
        for user in (self.admin, self.manager, self.reader, self.manager_alice):
            self.login(user)
            response = self.page()
            self.assertEqual(response.status_code, 200, user.role)
            self.assertContains(response, "Réglage fait par l&#x27;administrateur".replace("&#x27;", "'"))
            self.assertNotContains(response, '<form class="panel')
            self.assertNotContains(response, 'name="notification_email"')

    def test_autres_roles_ne_peuvent_pas_enregistrer(self):
        for user in (self.admin, self.manager, self.reader):
            self.login(user)
            response = self.save()
            self.assertEqual(response.status_code, 403, user.role)
            self.assertEqual(self.alice_now().notification_email, "alice@example.invalid")

    def test_professeur_sans_fiche_associee(self):
        orphan = make_user(StaffUser.Role.PROFESSOR, teacher=None)
        self.login(orphan)
        self.assertContains(self.page(), "Réglage fait par l&#x27;administrateur".replace("&#x27;", "'"))
        self.assertEqual(self.save().status_code, 403)
