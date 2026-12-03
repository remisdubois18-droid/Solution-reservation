"""File des e-mails : « Annuler l'envoi » passe par une page de confirmation (audit ux-agents#4, ui-accessibilite#7).

Avant : dans la liste, le bouton « Annuler », juste sous « Renvoyer », annulait le message d'un seul clic, sans
confirmation ; un message annulé ne peut plus être renvoyé. L'annulation elle-même (POST) ne change pas.
"""

import html
from urllib.parse import quote

from administration.tests.admin_helpers import AdminTestCase, make_mail, messages_of, url
from core.models import OutboundEmail, SecurityEvent

Status = OutboundEmail.Status


def text(response):
    return html.unescape(response.content.decode())


class CancelConfirmationTests(AdminTestCase):
    def test_la_liste_n_annule_plus_d_un_seul_clic(self):
        mail = make_mail(Status.FAILED)
        page = text(self.client.get(url("mail"), {"state": "failed"}))
        cancel = url("mail_cancel", pk=mail.pk)
        self.assertNotIn(f'action="{cancel}"', page)  # plus de formulaire qui annule directement
        self.assertIn(f'href="{cancel}?suite=', page)
        self.assertIn("Annuler l'envoi…", page)
        self.assertNotIn(">Annuler<span", page)  # libellé ambigu de l'ancienne liste

    def test_la_fiche_mene_aussi_a_la_confirmation(self):
        mail = make_mail(Status.PENDING)
        page = text(self.client.get(url("mail_detail", pk=mail.pk)))
        self.assertNotIn(f'action="{url("mail_cancel", pk=mail.pk)}"', page)
        self.assertIn(f'href="{url("mail_cancel", pk=mail.pk)}"', page)

    def test_la_confirmation_ne_change_rien(self):
        mail = make_mail(Status.FAILED)
        suite = url("mail") + "?state=failed"
        response = self.client.get(url("mail_cancel", pk=mail.pk), {"suite": suite})
        self.assertEqual(response.status_code, 200)
        page = text(response)
        self.assertIn("Annuler l'envoi de ce message", page)
        self.assertIn("Cette action est définitive", page)
        self.assertIn("Garder le message", page)
        self.assertIn(f'<input type="hidden" name="next" value="{suite}">', page)
        self.assertIn('csrfmiddlewaretoken', page)
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.FAILED)
        self.assertFalse(SecurityEvent.objects.filter(kind="admin_mail_cancelled").exists())

    def test_confirmer_annule_et_revient_a_la_liste(self):
        mail = make_mail(Status.FAILED)
        suite = url("mail") + "?state=failed"
        response = self.client.post(url("mail_cancel", pk=mail.pk), {"next": suite})
        self.assertRedirects(response, suite, fetch_redirect_response=False)
        mail.refresh_from_db()
        self.assertEqual(mail.status, Status.CANCELLED)
        self.assertIn("L'envoi est annulé\u00a0: le message passe à l'état «\u00a0Annulé\u00a0».", messages_of(response))

    def test_adresse_de_retour_etrangere_ignoree(self):
        mail = make_mail(Status.PENDING)
        page = text(self.client.get(url("mail_cancel", pk=mail.pk), {"suite": "https://pirate.example/"}))
        self.assertNotIn("pirate.example", page)
        self.assertIn(f'value="{url("mail_detail", pk=mail.pk)}"', page)

    def test_message_deja_parti(self):
        mail = make_mail(Status.SENT)
        response = self.client.get(url("mail_cancel", pk=mail.pk))
        self.assertRedirects(response, url("mail_detail", pk=mail.pk), fetch_redirect_response=False)
        self.assertIn(
            "Ce message n'est plus «\u00a0En attente\u00a0»\u00a0: il ne peut plus être annulé.", messages_of(response)
        )

    def test_conseil_pour_une_famille_et_pour_un_agent(self):
        import datetime as dt

        from core import timeutils
        from core.models import Teacher
        from core.tests.factories import make_booking

        booking = make_booking(Teacher.objects.first(), timeutils.now() + dt.timedelta(days=3))
        family = make_mail(Status.FAILED, booking=booking)
        page = text(self.client.get(url("mail_cancel", pk=family.pk)))
        self.assertIn("« Envoyer un nouveau lien »", page)
        invitation = make_mail(Status.FAILED, kind="staff_invitation", to="agent@example.fr")
        page = text(self.client.get(url("mail_cancel", pk=invitation.pk)))
        self.assertIn("renvoyez-le depuis «\u00a0Que faire pour ce compte\u00a0?\u00a0»", page)

    def test_lien_de_la_liste_encode(self):
        make_mail(Status.FAILED)
        response = self.client.get(url("mail"), {"state": "failed", "page": "1"})
        self.assertContains(response, f"?suite={quote(url('mail') + '?state=failed&page=1', safe='/')}")
