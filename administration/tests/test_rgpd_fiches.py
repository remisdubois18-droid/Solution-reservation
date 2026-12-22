"""Fiches des inscrits (page « Demandes des familles ») : liste, fiche d'une famille, export et anonymisation
depuis la fiche (administration/families.py, administration/views_rgpd.family_*).

Une famille = une adresse e-mail de réservation. La fiche montre exactement ce que l'export et l'anonymisation
traitent ; elle garde les mêmes protections que la recherche : administrateur avec toutes les coordonnées, double
authentification récente, numéro de dossier, empreinte revérifiée, reçu, journal des consultations.
"""

import datetime as dt
import json

from django.test import Client
from django.urls import reverse

from administration import families
from administration.tests.admin_helpers import inspect, login, messages_of
from administration.tests.test_rgpd_interface import EMAIL, RgpdTestCase, url
from core import timeutils
from core.models import BlockedEmail, Booking, DataAccessLog, OutboundEmail, PrivacyRequest, SecurityEvent, StaffUser
from core.tests.factories import make_booking, make_user, next_weekday
from notifications import services

Role = StaffUser.Role
SIBLING = "Secretfrere"


class FicheTestCase(RgpdTestCase):
    """Famille de RgpdTestCase (un rendez-vous passé, un à venir) ; `self.other` est une autre famille."""

    def setUp(self):
        super().setUp()
        self.sibling = make_booking(
            self.teacher,
            timeutils.now() - dt.timedelta(days=40),
            student_last_name="Secretnom",
            student_first_name=SIBLING,
            instrument="Piano",
            email=EMAIL,
            phone="0699887766",
            status=Booking.Status.ABSENT,
        )

    def card(self, booking=None):
        return self.client.get(url("rgpd_family", pk=(booking or self.past).pk))

    def export(self, output="page", booking=None, **fields):
        data = {"request_number": "DPO-2026-020", "output": output, **fields}
        return self.client.post(url("rgpd_family_export", pk=(booking or self.past).pk), data)

    def erase_page(self, booking=None):
        return self.client.get(url("rgpd_family_erase", pk=(booking or self.past).pk))

    def erase(self, booking=None, fingerprint=None, **fields):
        target = booking or self.past
        if fingerprint is None:
            fingerprint = self.erase_page(target).context["fingerprint"]
        data = {"request_number": "DPO-2026-021", "confirm": "on", "upcoming": "silent", **fields}
        data = {key: value for key, value in data.items() if value is not None}
        return self.client.post(url("rgpd_family_erase", pk=target.pk), {**data, "fingerprint": fingerprint})

    def family_bookings(self):
        return [self.sibling, self.past, self.future]


class DroitsFicheTests(FicheTestCase):
    def test_reserve_aux_administrateurs_ayant_toutes_les_coordonnees(self):
        for role, contacts in ((Role.ADMIN, "own"), (Role.ADMIN, "none"), (Role.MANAGER, "all"), (Role.READER, "all")):
            client = login(Client(), make_user(role, contacts=contacts))
            for name in ("rgpd_family", "rgpd_family_export", "rgpd_family_erase"):
                with self.subTest(role=role, contacts=contacts, page=name):
                    response = client.get(url(name, pk=self.past.pk))
                    self.assertEqual(response.status_code, 403)
                    self.assertNotContains(response, "Secretnom", status_code=403)
            response = client.post(url("rgpd_family_erase", pk=self.past.pk), {"confirm": "on"})
            self.assertEqual(response.status_code, 403)
            self.assertEqual(client.post(url("rgpd_family_export", pk=self.past.pk)).status_code, 403)
        self.assertFalse(self.anonymized(self.past))
        self.assertFalse(PrivacyRequest.objects.exists())
        self.assertFalse(DataAccessLog.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="admin_access_denied").exists())

    def test_sans_connexion_et_sans_jeton_csrf(self):
        self.assertNotEqual(Client().get(url("rgpd_family", pk=self.past.pk)).status_code, 200)
        client = login(Client(enforce_csrf_checks=True), self.admin)
        self.assertEqual(client.post(url("rgpd_family_erase", pk=self.past.pk), {"confirm": "on"}).status_code, 403)
        self.assertFalse(self.anonymized(self.past))

    def test_la_fiche_se_consulte_seulement(self):
        self.assertEqual(self.client.post(url("rgpd_family", pk=self.past.pk)).status_code, 405)


class ListeDesInscritsTests(FicheTestCase):
    def test_une_ligne_par_famille_avec_les_freres_et_soeurs(self):
        rows = families.family_rows()
        self.assertEqual(len(rows), 2)
        family = next(row for row in rows if row.total == 3)
        self.assertEqual(family.pk, self.future.pk)  # le rendez-vous le plus récent désigne la fiche
        self.assertEqual(family.students, [("Secretprenom", "Secretnom"), (SIBLING, "Secretnom")])
        self.assertEqual((family.upcoming, family.next_start), (1, self.future.starts_at))
        self.assertEqual(family.last_start, self.past.starts_at)

    def test_meme_eleve_ecrit_autrement_compte_une_fois(self):
        make_booking(self.teacher, next_weekday(1, hour=15), student_last_name="SECRETNOM",
                     student_first_name="secretprénom", email=EMAIL)
        family = next(row for row in families.family_rows() if row.total == 4)
        self.assertEqual(len(family.students), 2)

    def test_rangee_par_nom_et_sans_les_rendez_vous_anonymises(self):
        make_booking(self.teacher, next_weekday(2), student_last_name="Abel", student_first_name="Zoé",
                     email="abel@example.invalid")
        Booking.objects.filter(pk=self.other.pk).update(anonymized_at=timeutils.now())
        names = [row.names for row in families.family_rows()]
        self.assertEqual(names, ["Abel Zoé", f"Secretnom Secretprenom, Secretnom {SIBLING}"])

    def test_la_page_liste_les_fiches_sans_coordonnees(self):
        response = self.client.get(url("rgpd"))
        self.assertContains(response, reverse("administration:rgpd_family", args=[self.future.pk]))
        self.assertContains(response, f"Secretnom Secretprenom, Secretnom {SIBLING}")
        self.assertContains(response, 'data-search="secretprenom secretnom secretprenom')
        for secret in (EMAIL, "0611223344", "0699887766"):
            self.assertNotContains(response, secret)
        self.assertFalse(DataAccessLog.objects.exists())

    def test_recherche_sans_accents(self):
        make_booking(self.teacher, next_weekday(2), student_last_name="Hélène", student_first_name="Anaïs",
                     email="helene@example.invalid")
        row = next(row for row in families.family_rows() if row.names == "Hélène Anaïs")
        self.assertIn("anais helene anais", row.search_text)

    def test_liste_vide(self):
        Booking.objects.update(anonymized_at=timeutils.now())
        response = self.client.get(url("rgpd"))
        self.assertContains(response, "Aucune fiche")


class FicheTests(FicheTestCase):
    def test_contenu_de_la_fiche(self):
        response = self.card()
        self.assertEqual(response.status_code, 200)
        family = response.context["family"]
        self.assertEqual(family.references, [b.reference for b in self.family_bookings()])
        self.assertEqual(family.upcoming, [self.future])
        self.assertEqual(family.history, [self.past, self.sibling])
        self.assertEqual([s.name for s in family.students], ["Secretprenom Secretnom", f"{SIBLING} Secretnom"])
        self.assertEqual(family.phones, ["0611223344", "0699887766"])
        page = response.content.decode()
        self.assertIn("<h1>Fiche de Secretprenom Secretnom et Secretfrere Secretnom</h1>", page)
        for text in (EMAIL, "0611223344", "0699887766", "Piano", "Exporter ses données", "Anonymiser la fiche"):
            self.assertIn(text, page)
        self.assertNotIn(self.other.reference, page)  # l'autre famille n'y figure pas
        self.assertIn(reverse("staff:booking_detail", args=[self.future.pk]), page)

    def test_n_importe_quel_rendez_vous_ouvre_la_meme_fiche(self):
        references = self.card(self.sibling).context["family"].references
        self.assertEqual(references, self.card(self.future).context["family"].references)

    def test_consultation_inscrite_au_journal(self):
        self.card()
        entry = DataAccessLog.objects.get()
        self.assertEqual(entry.kind, DataAccessLog.Kind.FAMILY)
        self.assertEqual(entry.user, self.admin)
        self.assertEqual(sorted(entry.references), sorted(b.reference for b in self.family_bookings()))
        self.assertNotIn(EMAIL, json.dumps(entry.references))

    def test_date_de_l_anonymisation_automatique(self):
        family = self.card().context["family"]
        self.assertEqual(family.erased_by, services.anonymization_day(self.future, family.retention_months))
        self.assertContains(self.card(), f"anonymisé (nom et coordonnées effacés) {family.retention_months}&nbsp;mois après sa date")

    def test_la_date_annoncee_est_celle_de_la_purge(self):
        months = 12
        day = services.anonymization_day(self.past, months)
        services.purge_old_data(now=timeutils.aware(day - dt.timedelta(days=1), services.PURGE_TIME))
        self.assertFalse(self.anonymized(self.past))
        services.purge_old_data(now=timeutils.aware(day, services.PURGE_TIME) + dt.timedelta(minutes=1))
        self.assertTrue(self.anonymized(self.past))

    def test_fiche_disparue(self):
        Booking.objects.filter(email=EMAIL).update(anonymized_at=timeutils.now())
        for name in ("rgpd_family", "rgpd_family_export", "rgpd_family_erase"):
            response = self.client.get(url(name, pk=self.past.pk))
            self.assertRedirects(response, url("rgpd"), fetch_redirect_response=False)
        response = self.client.get(url("rgpd_family", pk=999999))
        self.assertRedirects(response, url("rgpd"), fetch_redirect_response=False)
        self.assertIn("Cette fiche n'existe plus", " ".join(messages_of(response)))

    def test_adresse_bloquee_signalee(self):
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL, reason="Abus")
        self.assertContains(self.card(), "Adresse bloquée")

    def test_qualite_html(self):
        for response in (self.card(), self.erase_page(), self.client.get(url("rgpd_family_export", pk=self.past.pk)),
                         self.client.get(url("rgpd"))):
            page = inspect(response)
            self.assertEqual(page.h1, 1)
            self.assertFalse({i for i in page.ids if page.ids.count(i) > 1})
            self.assertEqual(page.inline_scripts, 0)
            self.assertEqual(page.style_tags, 0)
            for field_id, kind, aria_label in page.fields:
                self.assertTrue(field_id in page.label_for or aria_label, (field_id, kind))
            self.assertEqual(page.captions, page.tables)


class ExportDepuisLaFicheTests(FicheTestCase):
    def test_la_page_d_export_ne_montre_pas_les_coordonnees(self):
        response = self.client.get(url("rgpd_family_export", pk=self.past.pk))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, EMAIL)
        self.assertFalse(DataAccessLog.objects.exists())
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_extrait_lisible_de_toute_la_famille(self):
        response = self.export()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, SIBLING)
        self.assertContains(response, "Retour à la fiche")
        receipt = PrivacyRequest.objects.get()
        self.assertEqual((receipt.kind, receipt.search_by), (PrivacyRequest.Kind.ACCESS, "email"))
        self.assertEqual(sorted(receipt.references), sorted(b.reference for b in self.family_bookings()))
        self.assertEqual(receipt.request_number, "DPO-2026-020")
        self.assertTrue(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.ACCESS_EXTRACT).exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="privacy_access_extract").exists())

    def test_extrait_json(self):
        response = self.export(output="json")
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        data = json.loads(b"".join(response))
        self.assertEqual(len(data["rendez_vous"]), 3)
        self.assertNotIn(self.other.reference, json.dumps(data))

    def test_numero_de_dossier_obligatoire(self):
        response = self.export(request_number="Jean Dupont")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_code_exige_si_preuve_ancienne(self):
        self.prove(minutes_ago=10)
        response = self.export()
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PrivacyRequest.objects.exists())
        self.assertEqual(self.export(code=self.current_code()).status_code, 200)
        self.assertEqual(PrivacyRequest.objects.count(), 1)


class AnonymisationDepuisLaFicheTests(FicheTestCase):
    def test_la_page_dit_ce_qui_va_se_passer_sans_rien_modifier(self):
        response = self.erase_page()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Les 3 rendez-vous de cette fiche seront <strong>anonymisés</strong>")
        self.assertContains(response, "Le rendez-vous à venir sera d'abord <strong>annulé</strong>")
        self.assertContains(response, "Rendez-vous à venir")  # choix : prévenir ou non la famille
        self.assertNotContains(response, "Débloquer aussi cette adresse")  # adresse non bloquée
        self.assertFalse(self.anonymized(self.past))
        self.assertNotContains(response, EMAIL)

    def test_anonymisation_de_toute_la_famille(self):
        response = self.erase()
        receipt = PrivacyRequest.objects.get()
        self.assertRedirects(response, url("rgpd_receipt", pk=receipt.pk), fetch_redirect_response=False)
        for booking in self.family_bookings():
            self.assertTrue(self.anonymized(booking), booking.reference)
        self.future.refresh_from_db()
        self.assertEqual(self.future.status, Booking.Status.CANCELLED)
        self.assertFalse(self.anonymized(self.other))
        self.assertEqual((receipt.kind, receipt.search_by), (PrivacyRequest.Kind.ERASURE, "email"))
        self.assertEqual(receipt.counts["bookings"], 3)
        self.assertTrue(DataAccessLog.objects.filter(kind=DataAccessLog.Kind.ERASURE).exists())
        self.assertFalse(OutboundEmail.objects.filter(kind=services.ERASURE_NOTICE_KIND).exists())
        # Ensuite, la fiche n'existe plus et la liste ne la montre plus.
        self.assertRedirects(self.card(), url("rgpd"), fetch_redirect_response=False)
        self.assertEqual(len(families.family_rows()), 1)

    def test_famille_prevenue_si_demande(self):
        self.erase(upcoming="notify")
        notice = OutboundEmail.objects.get(kind=services.ERASURE_NOTICE_KIND)
        self.assertEqual(notice.to_address, EMAIL)
        self.assertNotIn("Secretprenom", notice.body_text)

    def test_case_et_choix_obligatoires(self):
        self.assertEqual(self.erase(confirm=None).status_code, 400)
        self.assertEqual(self.erase(upcoming=None).status_code, 400)
        self.assertFalse(self.anonymized(self.past))
        self.assertFalse(PrivacyRequest.objects.exists())

    def test_situation_changee_depuis_l_affichage(self):
        fingerprint = self.erase_page().context["fingerprint"]
        make_booking(self.teacher, next_weekday(1, hour=16), email=EMAIL)  # réservation faite entre-temps
        response = self.erase(fingerprint=fingerprint)
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "La situation a changé", status_code=409)
        self.assertFalse(self.anonymized(self.past))
        self.assertNotEqual(response.context["fingerprint"], fingerprint)  # le nouvel aperçu peut être confirmé
        self.assertEqual(self.erase(fingerprint=response.context["fingerprint"]).status_code, 302)
        self.assertTrue(self.anonymized(self.past))

    def test_course_avec_l_effacement(self):
        def refuse(**kwargs):
            raise services.ErasureError("course")

        original = services.erase_personal_data
        services.erase_personal_data = refuse
        try:
            response = self.erase()
        finally:
            services.erase_personal_data = original
        self.assertEqual(response.status_code, 409)
        self.assertFalse(PrivacyRequest.objects.exists())
        self.assertTrue(SecurityEvent.objects.filter(kind="privacy_erasure_conflict").exists())

    def test_liste_de_blocage(self):
        BlockedEmail.objects.create(kind=BlockedEmail.Kind.ADDRESS, value=EMAIL, reason="Abus")
        self.assertContains(self.erase_page(), "Débloquer aussi cette adresse")
        self.erase(remove_blocklist="on")
        self.assertFalse(BlockedEmail.objects.filter(value=EMAIL).exists())

    def test_code_exige_si_preuve_ancienne(self):
        self.prove(minutes_ago=10)
        self.assertEqual(self.erase().status_code, 400)
        self.assertFalse(self.anonymized(self.past))
        self.assertEqual(self.erase(code=self.current_code()).status_code, 302)
        self.assertTrue(self.anonymized(self.past))


class LienDepuisLeRendezVousTests(FicheTestCase):
    def detail(self, client, booking):
        return client.get(reverse("staff:booking_detail", args=[booking.pk]))

    def test_lien_vers_la_fiche_pour_qui_peut_l_ouvrir(self):
        link = reverse("administration:rgpd_family", args=[self.past.pk])
        self.assertContains(self.detail(self.client, self.past), link)
        for role, contacts in ((Role.ADMIN, "own"), (Role.ADMIN, "none"), (Role.MANAGER, "all")):
            client = login(Client(), make_user(role, contacts=contacts))
            self.assertNotContains(self.detail(client, self.past), link)

    def test_pas_de_lien_pour_un_rendez_vous_anonymise(self):
        Booking.objects.filter(pk=self.past.pk).update(anonymized_at=timeutils.now())
        self.assertNotContains(self.detail(self.client, self.past), "Fiche de la famille")
