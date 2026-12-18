"""Page « E-mails » (EF-16) : consultation, renvoi d'un échec, annulation d'un message en attente.

Version 0.7.0-rc2 : la page s'ouvre sur « À traiter » (en échec, en attente depuis plus de 15 minutes) ; « Tous »
(?state=tous) montre tous les e-mails. États : « En attente », « Envoyé », « En échec », « Annulé »."""

import datetime as dt

from administration.tests.admin_helpers import (
    AdminTestCase,
    login,
    make_mail,
    messages_of,
    url,
)
from core import timeutils
from core.models import OutboundEmail, SecurityEvent, StaffUser

Status = OutboundEmail.Status


class MailListTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.pending = make_mail(Status.PENDING, subject="En attente")
        self.sent = make_mail(Status.SENT, subject="Envoyé", sent_at=timeutils.now())
        self.failed = make_mail(
            Status.FAILED, subject="En échec", last_error="535 authentification refusée", attempts=5
        )
        self.cancelled = make_mail(Status.CANCELLED, subject="Annulé")

    def subjects(self, **params):
        response = self.client.get(url("mail"), params)
        return {row["mail"].subject for row in response.context["rows"]}

    def test_tous_les_messages(self):
        self.assertEqual(self.subjects(state="tous"), {"En attente", "Envoyé", "En échec", "Annulé"})

    def test_la_page_s_ouvre_sur_a_traiter(self):
        # En échec, et en attente depuis plus de 15 minutes ; un e-mail en attente depuis peu n'est pas à traiter.
        late = make_mail(Status.PENDING, subject="En retard")
        OutboundEmail.objects.filter(pk=late.pk).update(next_attempt_at=timeutils.now() - dt.timedelta(minutes=16))
        self.assertEqual(self.subjects(), {"En échec", "En retard"})
        response = self.client.get(url("mail"))
        filters = response.content.decode()
        filters = filters[filters.index('<nav class="admin-tabs sub-tabs"') :]
        filters = filters[: filters.index("</nav>")]
        self.assertRegex(filters, r'<a href="/gestion/administration/courriels" aria-current="page">À traiter ')
        self.assertEqual(response.context["tabs"][0]["count"], 2)

    def test_rien_a_traiter(self):
        OutboundEmail.objects.filter(status=Status.FAILED).delete()
        response = self.client.get(url("mail"))
        self.assertContains(response, "Rien à traiter")
        self.assertContains(response, f'href="{url("mail")}?state=tous"')

    def test_noms_des_etats(self):
        # Un seul nom par état, sur les badges comme dans les filtres (« À envoyer », « Échec définitif » disparaissent).
        html = self.client.get(url("mail"), {"state": "tous"}).content.decode()
        for label in ("En attente", "Envoyé", "En échec", "Annulé"):
            self.assertIn(f'">{label}</span>', html)
        for old in ("À envoyer", "Échec définitif", "Échecs", "File des e-mails"):
            self.assertNotIn(old, html)
        self.assertIn("<title>E-mails · Administration · ", html)

    def test_filtre_par_etat(self):
        self.assertEqual(self.subjects(state="pending"), {"En attente"})
        self.assertEqual(self.subjects(state="sent"), {"Envoyé"})
        self.assertEqual(self.subjects(state="failed"), {"En échec"})
        self.assertEqual(self.subjects(state="cancelled"), {"Annulé"})

    def test_filtre_invalide_ignore(self):
        # Filtre inconnu : la vue par défaut, « À traiter ».
        self.assertEqual(self.subjects(state="nimporte quoi"), {"En échec"})

    def test_compteurs_par_etat_et_onglet_courant(self):
        response = self.client.get(url("mail"), {"state": "failed"})
        tabs = {tab["value"]: tab["count"] for tab in response.context["tabs"]}
        self.assertEqual(tabs, {"": 1, "pending": 1, "sent": 1, "failed": 1, "cancelled": 1, "tous": 4})
        self.assertContains(response, 'aria-current="page"')

    def test_le_dernier_message_d_erreur_est_affiche(self):
        self.assertContains(self.client.get(url("mail")), "535 authentification refusée")

    def test_actions_proposees_selon_l_etat(self):
        html = self.client.get(url("mail"), {"state": "tous"}).content.decode()
        self.assertIn(url("mail_retry", pk=self.failed.pk), html)
        self.assertIn(url("mail_cancel", pk=self.pending.pk), html)
        self.assertNotIn(url("mail_retry", pk=self.sent.pk), html)
        self.assertNotIn(url("mail_cancel", pk=self.sent.pk), html)

    def test_pagination(self):
        for _ in range(55):
            make_mail(Status.SENT, kind="teacher_event", to="prof@example.invalid")
        self.assertEqual(len(self.client.get(url("mail"), {"state": "tous"}).context["rows"]), 50)
        self.assertContains(self.client.get(url("mail"), {"state": "sent", "page": 2}), "Page précédente")

    def test_le_contenu_des_messages_n_est_jamais_affiche(self):
        for page in (url("mail"), url("mail_detail", pk=self.pending.pk)):
            self.assertNotContains(self.client.get(page), "jeton-secret")

    def test_aucun_message(self):
        OutboundEmail.objects.all().delete()
        self.assertContains(self.client.get(url("mail"), {"state": "tous"}), "Aucun e-mail à afficher")

    def test_html_echappe(self):
        make_mail(Status.FAILED, subject="<script>alert(1)</script>", last_error="<img src=x onerror=alert(2)>")
        html = self.client.get(url("mail")).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x", html)


class MailDetailTests(AdminTestCase):
    def test_detail_d_un_echec(self):
        mail = make_mail(Status.FAILED, last_error="421 service indisponible", attempts=3)
        response = self.client.get(url("mail_detail", pk=mail.pk))
        self.assertContains(response, "Confirmation à la famille")
        self.assertContains(response, "421 service indisponible")
        self.assertContains(response, "Rendez-vous confirmé")
        self.assertContains(response, url("mail_retry", pk=mail.pk))
        self.assertContains(response, url("mail_cancel", pk=mail.pk))

    def test_detail_d_un_message_en_attente(self):
        mail = make_mail(Status.PENDING)
        response = self.client.get(url("mail_detail", pk=mail.pk))
        self.assertContains(response, url("mail_cancel", pk=mail.pk))
        self.assertContains(response, url("mail_retry", pk=mail.pk))

    def test_detail_d_un_message_envoye_sans_action(self):
        mail = make_mail(Status.SENT, sent_at=timeutils.now())
        response = self.client.get(url("mail_detail", pk=mail.pk))
        self.assertNotContains(response, url("mail_retry", pk=mail.pk))
        self.assertNotContains(response, url("mail_cancel", pk=mail.pk))

    def test_le_texte_du_message_et_ses_liens_ne_sont_pas_montres(self):
        mail = make_mail(Status.PENDING)
        self.assertNotContains(self.client.get(url("mail_detail", pk=mail.pk)), "jeton-secret")


class MailActionTests(AdminTestCase):
    def test_renvoyer_un_echec_le_remet_en_attente(self):
        mail = make_mail(Status.FAILED, last_error="erreur", attempts=5)
        before = timeutils.now()
        response = self.client.post(url("mail_retry", pk=mail.pk))
        self.assertRedirects(response, url("mail_detail", pk=mail.pk))
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.PENDING)
        self.assertEqual(mail.attempts, 0)
        self.assertGreaterEqual(mail.next_attempt_at, before)
        self.assertLessEqual(mail.next_attempt_at, timeutils.now() + dt.timedelta(seconds=1))
        event = SecurityEvent.objects.get(kind="admin_mail_requeued")
        self.assertEqual((event.user, event.detail["mail"]), (self.admin, mail.pk))

    def test_renvoyer_un_message_parti_ou_annule_est_refuse(self):
        for status in (Status.SENT, Status.CANCELLED):
            with self.subTest(status=status):
                mail = make_mail(status)
                response = self.client.post(url("mail_retry", pk=mail.pk))
                mail.refresh_from_db()
                self.assertEqual(mail.status, status)
                self.assertTrue(
                    any(
                        "Seul un message «\u00a0En attente\u00a0» ou «\u00a0En échec\u00a0» peut être renvoyé" in text
                        for text in messages_of(response)
                    )
                )
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_mail_requeued").exists())

    def test_renvoyer_un_message_en_attente_d_un_nouvel_essai_l_envoie_tout_de_suite(self):
        later = timeutils.now() + dt.timedelta(hours=8)
        mail = make_mail(Status.PENDING, attempts=6, next_attempt_at=later)
        self.client.post(url("mail_retry", pk=mail.pk))
        mail.refresh_from_db()
        self.assertEqual((mail.status, mail.attempts), (Status.PENDING, 0))
        self.assertLessEqual(mail.next_attempt_at, timeutils.now())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_mail_requeued").exists())

    def test_message_deja_du_ou_en_cours_d_envoi_n_est_pas_remis_a_zero(self):
        # Dû maintenant, ou réservé par l'envoi en cours (_claim_batch : prochain essai dans CLAIM_DELAY) : le
        # remettre à zéro pourrait le faire partir deux fois.
        for next_attempt in (timeutils.now(), timeutils.now() + dt.timedelta(minutes=9)):
            with self.subTest(next_attempt=next_attempt):
                mail = make_mail(Status.PENDING, attempts=1, next_attempt_at=next_attempt)
                response = self.client.post(url("mail_retry", pk=mail.pk))
                mail.refresh_from_db()
                self.assertEqual((mail.attempts, mail.next_attempt_at), (1, next_attempt))
                self.assertTrue(any("part déjà" in text for text in messages_of(response)))
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_mail_requeued").exists())

    def test_annuler_un_message_en_attente(self):
        mail = make_mail(Status.PENDING)
        response = self.client.post(url("mail_cancel", pk=mail.pk))
        self.assertRedirects(response, url("mail_detail", pk=mail.pk))
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.CANCELLED)
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_mail_cancelled").exists())

    def test_annuler_un_message_en_echec(self):
        mail = make_mail(Status.FAILED)
        self.client.post(url("mail_cancel", pk=mail.pk))
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.CANCELLED)

    def test_annuler_un_message_deja_parti_est_refuse(self):
        for status in (Status.SENT, Status.CANCELLED):
            with self.subTest(status=status):
                mail = make_mail(status)
                response = self.client.post(url("mail_cancel", pk=mail.pk))
                mail.refresh_from_db()
                self.assertEqual(mail.status, status)
                self.assertTrue(
                    any(
                        "Seul un message «\u00a0En attente\u00a0» ou «\u00a0En échec\u00a0» peut être annulé" in text
                        for text in messages_of(response)
                    )
                )

    def test_retour_a_la_liste_filtree(self):
        mail = make_mail(Status.FAILED)
        target = url("mail") + "?state=failed&page=2"
        response = self.client.post(url("mail_retry", pk=mail.pk), {"next": target})
        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_redirection_externe_refusee(self):
        mail = make_mail(Status.FAILED)
        response = self.client.post(url("mail_retry", pk=mail.pk), {"next": "https://evil.example/"})
        self.assertRedirects(response, url("mail_detail", pk=mail.pk))

    def test_message_inconnu(self):
        self.assertEqual(self.client.post(url("mail_retry", pk=999999)).status_code, 404)
        self.assertEqual(self.client.post(url("mail_cancel", pk=999999)).status_code, 404)


class MailPrivacyTests(AdminTestCase):
    """L'adresse d'une famille est une coordonnée : elle suit l'habilitation de l'administrateur connecté."""

    def setUp(self):
        super().setUp()
        self.family = make_mail(
            Status.FAILED,
            kind="family_confirmation",
            to="lea.martin@example.fr",
            last_error="550 <Lea.Martin@example.fr>: adresse inconnue",
        )
        self.staff = make_mail(Status.FAILED, kind="staff_invitation", to="nouvel.agent@example.invalid")
        self.teacher = make_mail(Status.PENDING, kind="teacher_event", to="prof@example.invalid")

    def set_scope(self, scope):
        StaffUser.objects.filter(pk=self.admin.pk).update(contacts_scope=scope)

    def test_administrateur_avec_toutes_les_coordonnees(self):
        self.set_scope("all")
        for page in (url("mail"), url("mail_detail", pk=self.family.pk)):
            html = self.client.get(page).content.decode()
            self.assertIn("lea.martin@example.fr", html)
            self.assertIn("550 &lt;Lea.Martin@example.fr&gt;", html)

    def test_sans_habilitation_l_adresse_de_la_famille_est_masquee_partout(self):
        for scope in ("none", "own"):
            self.set_scope(scope)
            for page in (url("mail"), url("mail_detail", pk=self.family.pk)):
                with self.subTest(scope=scope, page=page):
                    html = self.client.get(page).content.decode()
                    self.assertNotIn("lea.martin@example.fr", html.lower())
                    self.assertIn("Adresse masquée", html)
                    self.assertIn("[adresse masquée]", html)

    def test_le_masquage_ne_cache_pas_les_adresses_des_agents(self):
        self.set_scope("none")
        html = self.client.get(url("mail"), {"state": "tous"}).content.decode()
        self.assertIn("nouvel.agent@example.invalid", html)
        self.assertIn("prof@example.invalid", html)

    def test_l_adresse_masquee_n_est_pas_dans_le_contexte_du_gabarit(self):
        self.set_scope("none")
        response = self.client.get(url("mail"))
        recipients = {row["mail"].pk: row["recipient"] for row in response.context["rows"]}
        self.assertIsNone(recipients[self.family.pk])
        self.assertEqual(recipients[self.staff.pk], "nouvel.agent@example.invalid")
        errors = {row["mail"].pk: row["error"] for row in response.context["rows"]}
        self.assertNotIn("example.fr", errors[self.family.pk].lower())


class UnknownMailKindTests(AdminTestCase):
    def test_un_type_inconnu_est_masque_par_prudence(self):
        make_mail(Status.PENDING, kind="nouveau_type", to="inconnu@example.fr")
        StaffUser.objects.filter(pk=self.admin.pk).update(contacts_scope="none")
        html = self.client.get(url("mail"), {"state": "tous"}).content.decode()
        self.assertNotIn("inconnu@example.fr", html)
        StaffUser.objects.filter(pk=self.admin.pk).update(contacts_scope="all")
        self.assertIn("inconnu@example.fr", self.client.get(url("mail"), {"state": "tous"}).content.decode())


class MailRetryAllTests(AdminTestCase):
    def test_tout_renvoyer_apres_confirmation(self):
        later = timeutils.now() + dt.timedelta(hours=4)
        failed = make_mail(Status.FAILED, attempts=8)
        waiting = make_mail(Status.PENDING, attempts=4, next_attempt_at=later)
        due = make_mail(Status.PENDING, attempts=1, next_attempt_at=timeutils.now() - dt.timedelta(minutes=1))
        sent = make_mail(Status.SENT, sent_at=timeutils.now())
        cancelled = make_mail(Status.CANCELLED)
        page_html = self.client.get(url("mail")).content.decode()
        self.assertIn(url("mail_retry_all"), page_html)
        self.assertIn("2 e-mails en échec ou en attente", page_html)
        response = self.client.get(url("mail_retry_all"))
        self.assertContains(response, "Renvoyer les e-mails en attente et en échec (2)")
        failed.refresh_from_db()
        self.assertEqual(failed.status, Status.FAILED)  # rien ne change avant la confirmation
        response = self.client.post(url("mail_retry_all"))
        self.assertRedirects(response, url("mail"), fetch_redirect_response=False)
        for mail, status, attempts in (
            (failed, Status.PENDING, 0),
            (waiting, Status.PENDING, 0),
            (due, Status.PENDING, 1),
            (sent, Status.SENT, None),
            (cancelled, Status.CANCELLED, None),
        ):
            mail.refresh_from_db()
            self.assertEqual(mail.status, status)
            if attempts is not None:
                self.assertEqual(mail.attempts, attempts)
        self.assertEqual(SecurityEvent.objects.get(kind="admin_mail_requeued_all").detail, {"count": 2})
        self.assertIn("E-mails renvoyés", " ".join(messages_of(self.client.get(url("mail")))))

    def test_bouton_absent_sans_message_a_renvoyer(self):
        make_mail(Status.SENT, sent_at=timeutils.now())
        self.assertNotContains(self.client.get(url("mail")), url("mail_retry_all"))

    def test_reserve_aux_administrateurs(self):
        mail = make_mail(Status.FAILED)
        login(self.client, self.make_agent(role="reader"))  # version 1.4.0 : le gestionnaire a les e-mails
        self.client.post(url("mail_retry_all"))
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.FAILED)
