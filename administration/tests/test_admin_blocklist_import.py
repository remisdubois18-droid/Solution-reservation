"""Import de domaines dans la liste de blocage : imports distincts, domaines sensibles mis de côté.

- bugs-fonctionnels#10 : un import n'était reconnu que par son motif, à la minute près. Deux fichiers importés dans la
  même minute avec le même motif formaient un seul import, et « Retirer cet import » retirait les deux.
- ux-agents#14 : l'import bloquait aussitôt tous les domaines du fichier, sans alerte : un fichier mal choisi (avec le
  domaine de la ville, par exemple) empêchait des familles de réserver. Les domaines qui semblent utilisés par de
  vraies personnes sont maintenant mis de côté ; l'administrateur coche ceux qu'il veut vraiment bloquer.
"""

import datetime as dt
import html
import re
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from administration import views_blocklist
from administration.tests.admin_helpers import AdminTestCase, messages_of, url
from core.models import BlockedEmail, Booking, BulkCancellation, SiteSettings
from core.services.booking import Actor, cancel_many
from core.tests.factories import make_booking, make_user, next_weekday

Kind = BlockedEmail.Kind
NBSP = chr(0xA0)


def text(response):
    """Texte de la page, espaces insécables remplacées par des espaces ordinaires."""
    return html.unescape(response.content.decode()).replace(NBSP, " ")


class ImportTestCase(AdminTestCase):
    def upload(self, content, reason="e-mails temporaires"):
        data = {
            "import-file": SimpleUploadedFile("domaines.txt", content.encode("utf-8"), content_type="text/plain"),
            "import-reason": reason,
        }
        return self.client.post(url("blocklist_import"), data)

    def blocked(self):
        return sorted(BlockedEmail.objects.values_list("value", flat=True))

    def batches(self):
        return [(batch["reason"], batch["count"]) for batch in views_blocklist.import_batches()]


class SameMinuteImportsTests(ImportTestCase):
    def setUp(self):
        super().setUp()
        moment = timezone.make_aware(dt.datetime(2026, 11, 3, 9, 44, 5))
        patcher = mock.patch("django.utils.timezone.now", return_value=moment)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_deux_imports_de_la_meme_minute_restent_distincts(self):
        self.upload("a.example\nb.example\n")
        self.upload("c.example\n")
        self.assertEqual(
            self.batches(),
            [
                ("Import du 03/11/2026 à 09h44 : e-mails temporaires", 2),
                ("Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires", 1),
            ],
        )
        # « Retirer cet import » sur le second ne retire que son domaine.
        page = self.client.get(url("blocklist")).content.decode()
        links = re.findall(r'href="([^"]+/import/[^"]+/retirer)"', page)
        self.assertEqual(len(links), 2)
        second = views_blocklist.choice_key("import", "Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires")
        response = self.client.get(url("blocklist_import_delete", key=second))
        # Espaces insécables autour du motif et devant « ? » (le motif lui-même est gardé tel qu'il a été saisi).
        self.assertIn(f"«{NBSP}Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires{NBSP}»{NBSP}?",
                      html.unescape(response.content.decode()))
        confirm = text(response)
        self.assertIn("Débloquer l'entrée de l'import « Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires » ?", confirm)
        response = self.client.post(url("blocklist_import_delete", key=second))
        self.assertIn(f"Domaines débloqués{NBSP}: 1.", messages_of(response))
        self.assertEqual(self.blocked(), ["a.example", "b.example"])

    def test_un_troisieme_import_et_des_motifs_differents(self):
        self.upload("a.example\n")
        self.upload("b.example\n", reason="robots")  # autre motif : pas de numéro
        self.upload("c.example\n")
        self.upload("d.example\n")
        self.assertEqual(
            sorted(reason for reason, _ in self.batches()),
            [
                "Import du 03/11/2026 à 09h44 : e-mails temporaires",
                "Import du 03/11/2026 à 09h44 : robots",
                "Import du 03/11/2026 à 09h44, n°2 : e-mails temporaires",
                "Import du 03/11/2026 à 09h44, n°3 : e-mails temporaires",
            ],
        )

    def test_sans_motif(self):
        self.upload("a.example\n", reason="")
        self.upload("b.example\n", reason="")
        self.assertEqual(
            sorted(reason for reason, _ in self.batches()),
            ["Import du 03/11/2026 à 09h44", "Import du 03/11/2026 à 09h44, n°2"],
        )


class SensitiveDomainsTests(ImportTestCase):
    def test_domaine_d_une_famille_mis_de_cote_puis_bloque_apres_verification(self):
        teacher = self.teacher
        for hour in (9, 10, 11):
            make_booking(teacher, next_weekday(1, hour=hour), email="parent.dupont@montlucon.fr")
        response = self.upload("yopmail.com\nmontlucon.fr\nmailinator.com\n")
        self.assertEqual(self.blocked(), ["mailinator.com", "yopmail.com"])  # montlucon.fr n'est pas bloqué
        message = " ".join(messages_of(response))
        self.assertIn(f"Domaines bloqués{NBSP}: 2.", message)
        self.assertIn("Mis de côté, pas encore bloqués", message)
        page = text(self.client.get(url("blocklist")))
        self.assertIn("À vérifier : 1 domaine du fichier mis de côté", page)
        self.assertIn("montlucon.fr : 3 rendez-vous enregistrés avec ce domaine", page)
        self.assertNotIn("parent.dupont", page)  # jamais l'adresse elle-même
        self.assertEqual(self.events("admin_blocklist_imported").get().detail["sensitive"], 1)

        response = self.client.post(
            url("blocklist_import_held"), {"action": "bloquer", "mis-de-cote-domains": ["montlucon.fr"]}
        )
        self.assertRedirects(response, url("blocklist"), fetch_redirect_response=False)
        self.assertEqual(self.blocked(), ["mailinator.com", "montlucon.fr", "yopmail.com"])
        # Le domaine rejoint son import : « Retirer cet import » le retire avec les autres.
        self.assertEqual(len(self.batches()), 1)
        self.assertEqual(self.batches()[0][1], 3)
        self.assertEqual(self.events("admin_blocklist_held_added").get().detail, {"added": 1, "source": "import", "left": 0})
        page = text(self.client.get(url("blocklist")))
        self.assertNotIn("À vérifier", page)

    def test_ne_pas_les_bloquer(self):
        make_booking(self.teacher, next_weekday(1), email="x@famille-martin.fr")
        self.upload("famille-martin.fr\nspam.example\n")
        response = self.client.post(url("blocklist_import_held"), {"action": "ignorer"})
        self.assertIn("Le domaine mis de côté n'est pas bloqué.", messages_of(response))
        self.assertEqual(self.blocked(), ["spam.example"])
        self.assertNotIn("À vérifier", text(self.client.get(url("blocklist"))))

    def test_rien_de_coche(self):
        make_booking(self.teacher, next_weekday(1), email="x@famille-martin.fr")
        self.upload("famille-martin.fr\n")
        response = self.client.post(url("blocklist_import_held"), {"action": "bloquer"})
        self.assertEqual(response.status_code, 200)
        page = text(response)
        self.assertIn("<title>Erreur : Adresses bloquées", page)
        self.assertIn("Cochez au moins un domaine à bloquer, ou choisissez « Ne pas les bloquer ».", page)
        self.assertIn('id="error-summary"', page)
        self.assertEqual(self.blocked(), [])
        self.assertIn("À vérifier", text(self.client.get(url("blocklist"))))  # la décision reste à prendre

    def test_un_domaine_parent_et_les_rendez_vous_anonymises(self):
        make_booking(self.teacher, next_weekday(1), email="x@mail.ville-exemple.fr")
        make_booking(self.teacher, next_weekday(2), email="y@ancien.example", anonymized_at=timezone.now())
        self.upload("ville-exemple.fr\nancien.example\n")
        # ville-exemple.fr bloquerait mail.ville-exemple.fr ; un rendez-vous anonymisé ne compte plus.
        self.assertEqual(self.blocked(), ["ancien.example"])
        self.assertIn("ville-exemple.fr : 1 rendez-vous enregistré avec ce domaine", text(self.client.get(url("blocklist"))))

    def test_domaines_de_la_collectivite_et_administrations(self):
        agent = make_user(role="manager")
        agent.email = "secretariat@conservatoire-montlucon.fr"
        agent.save(update_fields=["email"])
        site = SiteSettings.load()
        site.notification_domains = "ville.example"
        site.save()
        self.upload("conservatoire-montlucon.fr\nville.example\ninterieur.gouv.fr\nac-clermont.fr\nspam.example\n")
        self.assertEqual(self.blocked(), ["spam.example"])
        page = text(self.client.get(url("blocklist")))
        self.assertIn("À vérifier : 4 domaines du fichier mis de côté", page)
        self.assertIn(
            "conservatoire-montlucon.fr : adresses de la collectivité (agents, professeurs ou site de réservation)",
            page,
        )
        self.assertIn("interieur.gouv.fr : administration publique ou académie", page)
        self.assertIn("ac-clermont.fr : administration publique ou académie", page)
        response = self.client.post(
            url("blocklist_import_held"), {"action": "bloquer", "mis-de-cote-domains": ["ac-clermont.fr"]}
        )
        self.assertIn(
            "Domaines bloqués après vérification : 1. Non bloqués : 3. Ils font partie de l'import "
            f"«{NBSP}{self.batches()[0][0]}{NBSP}».",
            messages_of(response),
        )
        self.assertEqual(self.blocked(), ["ac-clermont.fr", "spam.example"])

    def test_une_liste_ordinaire_n_est_pas_retenue(self):
        # La liste publique des e-mails temporaires : aucun domaine n'est mis de côté, l'import est immédiat.
        make_booking(self.teacher, next_weekday(1), email="famille@exemple-famille.fr")
        response = self.upload("yopmail.com\nyopmail.fr\njetable.org\n")
        self.assertEqual(self.blocked(), ["jetable.org", "yopmail.com", "yopmail.fr"])
        self.assertNotIn("Mis de côté", " ".join(messages_of(response)))
        self.assertNotIn("À vérifier", text(self.client.get(url("blocklist"))))

    def test_retirer_l_import_efface_la_decision_en_attente(self):
        make_booking(self.teacher, next_weekday(1), email="x@famille-martin.fr")
        self.upload("famille-martin.fr\nspam.example\n")
        key = views_blocklist.import_batches()[0]["key"]
        self.client.post(url("blocklist_import_delete", key=key))
        self.assertNotIn("À vérifier", text(self.client.get(url("blocklist"))))
        response = self.client.post(url("blocklist_import_held"), {"action": "bloquer"})
        self.assertIn("Aucun domaine n'attend votre décision.", messages_of(response))

    def test_un_domaine_coche_qui_n_etait_pas_propose_est_refuse(self):
        make_booking(self.teacher, next_weekday(1), email="x@famille-martin.fr")
        self.upload("famille-martin.fr\n")
        response = self.client.post(
            url("blocklist_import_held"), {"action": "bloquer", "mis-de-cote-domains": ["gmail.com"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.blocked(), [])

    def test_un_nouvel_import_sans_domaine_sensible_garde_la_decision_en_attente(self):
        make_booking(self.teacher, next_weekday(1), email="x@famille-martin.fr")
        self.upload("famille-martin.fr\n")
        self.upload("spam.example\n")
        self.assertIn("famille-martin.fr : 1 rendez-vous enregistré avec ce domaine", text(self.client.get(url("blocklist"))))

    def test_un_nouvel_import_avec_domaines_sensibles_remplace_la_decision_et_le_dit(self):
        make_booking(self.teacher, next_weekday(1, hour=9), email="x@famille-martin.fr")
        make_booking(self.teacher, next_weekday(1, hour=10), email="y@famille-durand.fr")
        self.upload("famille-martin.fr\n")
        first = self.client.session[views_blocklist.HELD_SESSION_KEY]["reason"]
        response = self.upload("famille-durand.fr\n", reason="robots")
        message = " ".join(messages_of(response))
        self.assertIn(f"Les domaines mis de côté par l'import «{NBSP}{first}{NBSP}» restent autorisés", message)
        page = text(self.client.get(url("blocklist")))
        self.assertIn("famille-durand.fr : 1 rendez-vous enregistré avec ce domaine", page)
        self.assertNotIn("famille-martin.fr :", page)
        self.assertNotEqual(self.client.session[views_blocklist.HELD_SESSION_KEY]["reason"], first)


class CancelledBookingsTests(ImportTestCase):
    """Relecture 1 : les rendez-vous annulés comptaient comme « rendez-vous de familles ». Après une attaque annulée en
    masse, les domaines d'e-mails temporaires des robots étaient mis de côté au lieu d'être bloqués, alors que c'est
    l'usage principal de l'import."""

    def test_apres_une_annulation_en_masse_frauduleuse_le_domaine_est_bloque_tout_de_suite(self):
        robots = [
            make_booking(self.teacher, next_weekday(1, hour=hour), email=f"robot{hour}@yopmail.com")
            for hour in (9, 10, 11)
        ]
        operation = BulkCancellation.objects.create(
            key="cle-test-fraude", created_by=self.admin, reason="Réservation frauduleuse", fraud=True
        )
        result = cancel_many(
            booking_ids=[booking.pk for booking in robots],
            allowed_teacher_ids=[self.teacher.pk],
            actor=Actor.staff(self.admin),
            reason="Réservation frauduleuse",
            notify_family=False,
            hide_reason=True,
            operation_id=operation.pk,
        )
        self.assertEqual(len(result.cancelled), 3)
        self.assertEqual(views_blocklist.sensitive_domains(["yopmail.com", "mailinator.com"]), {})
        response = self.upload("yopmail.com\nmailinator.com\n")
        self.assertEqual(self.blocked(), ["mailinator.com", "yopmail.com"])
        self.assertNotIn("Mis de côté", " ".join(messages_of(response)))
        self.assertNotIn("À vérifier", text(self.client.get(url("blocklist"))))

    def test_reservations_jamais_confirmees_et_annulations_ne_comptent_pas(self):
        make_booking(self.teacher, next_weekday(1, hour=9), email="a@robots.example", status=Booking.Status.PENDING)
        make_booking(self.teacher, next_weekday(1, hour=10), email="b@robots.example", status=Booking.Status.CANCELLED)
        self.assertEqual(views_blocklist.sensitive_domains(["robots.example"]), {})

    def test_rendez_vous_honores_absents_et_a_venir_comptent(self):
        make_booking(self.teacher, next_weekday(1, hour=9), email="a@famille.example", status=Booking.Status.ATTENDED)
        make_booking(self.teacher, next_weekday(1, hour=10), email="b@famille.example", status=Booking.Status.ABSENT)
        make_booking(self.teacher, next_weekday(1, hour=11), email="c@famille.example")
        make_booking(self.teacher, next_weekday(1, hour=12), email="d@famille.example", status=Booking.Status.CANCELLED)
        self.assertEqual(
            views_blocklist.sensitive_domains(["famille.example"]),
            {"famille.example": "3 rendez-vous enregistrés avec ce domaine"},
        )
