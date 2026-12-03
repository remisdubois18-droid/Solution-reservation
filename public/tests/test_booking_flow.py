"""Parcours complet de réservation (EF-01 à EF-05) : page autonome et version intégrable.

Les tests sont écrits une seule fois (classe FlowChecks) puis exécutés deux fois :
sous « / » (page autonome) et sous « /integre/ » (version intégrable).
"""

import datetime as dt
from unittest import mock

from django.test import Client

from core import antirobot, timeutils
from core.models import (
    AvailabilityException,
    Booking,
    BookingEvent,
    Instrument,
    OutboundEmail,
    SecurityEvent,
    SiteSettings,
)
from core.services.booking import Actor, BookingError, SlotUnavailable, cancel_booking
from core.tests.factories import make_booking, make_teacher
from public import protection

from .helpers import (
    PublicTestCase,
    alternative_starts,
    booking_post,
    field_values,
    hidden_fields,
    parse,
    plain,
    student_data,
    valid_proof,
)

TITLE_SLOT_TAKEN = "Ce créneau n'est plus disponible"
TITLE_VERIFICATION = "Votre réservation n'est pas encore enregistrée"


class FlowChecks:
    """Tests du parcours ; mélangés à PublicTestCase par les deux classes concrètes plus bas."""

    # --- Parcours nominal ---------------------------------------------------------------------

    def test_parcours_complet_en_suivant_les_liens(self):
        """Accueil → disponibilités → créneau → formulaire → envoi → page de confirmation."""
        make_teacher("Bruno Durand", windows=((1, "09:00", "10:00"),))
        home = self.client.get(self.url("/"))
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, "Alice Martin")

        week = self.client.get(
            self.url(f"/professeur/{self.teacher.pk}/"),
            {"semaine": timeutils.monday_of(self.tuesday.date()).isoformat(), "jour": self.tuesday.date().isoformat()},
        )
        self.assertEqual(week.status_code, 200)
        link = [href for href, _ in parse(week).links if "/reserver/?debut=" in href][0]
        self.assertTrue(link.startswith(self.url("/professeur/")))

        form = self.client.get(link)
        self.assertEqual(form.status_code, 200)
        # Le clic sur un créneau n'enregistre RIEN.
        self.assertEqual(Booking.objects.count(), 0)
        self.assertContains(form, "Confirmer la réservation")
        self.assertContains(form, "Récapitulatif")

        response = self.client.post(
            self.url(f"/professeur/{self.teacher.pk}/reserver/"),
            {**hidden_fields(form), **student_data(), "antirobot": valid_proof(), "site_web": ""},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)
        done = self.client.get(response["Location"])
        self.assertEqual(done.status_code, 200)
        self.assertContains(done, "Votre réservation est enregistrée")

    def test_enregistrement_complet(self):
        response = self.post_booking(
            phone="04 70 00 00 00", instrument="Piano", student_last_name="  Dupont  "
        )
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get()
        self.assertEqual(booking.teacher, self.teacher)
        self.assertEqual(booking.starts_at, self.slot())
        self.assertEqual(booking.ends_at - booking.starts_at, dt.timedelta(minutes=30))
        self.assertEqual(booking.student_last_name, "Dupont")
        self.assertEqual(booking.email, "famille.dupont@example.invalid")
        self.assertEqual(booking.phone, "04 70 00 00 00")
        self.assertEqual(booking.source, Booking.Source.PUBLIC)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertTrue(booking.idempotency_key.startswith(protection.IDEMPOTENCY_PREFIX))
        # Historique, e-mail de confirmation et journal de sécurité (sans donnée personnelle).
        self.assertTrue(BookingEvent.objects.filter(booking=booking, action=BookingEvent.Action.CREATED).exists())
        mail = OutboundEmail.objects.get(kind="family_confirmation")
        self.assertEqual(mail.to_address, "famille.dupont@example.invalid")
        event = SecurityEvent.objects.get(kind="public_booking_created")
        self.assertEqual(event.detail, {"booking": booking.pk, "teacher": self.teacher.pk})

    def test_la_page_de_confirmation_affiche_le_recapitulatif(self):
        response = self.post_booking(instrument="Piano")
        booking = Booking.objects.get()
        page = self.client.get(response["Location"])
        text = parse(page).text
        for expected in (
            booking.reference,
            "Camille Dupont",
            "Alice Martin",
            "Mardi",
            "14:00 – 14:30",
            "30 min",
            "Piano",
            # E-mail encore dans la file d'envoi : annoncé à venir, jamais « envoyé ».
            "Vous allez recevoir un e-mail de confirmation avec votre lien personnel à l'adresse "
            "famille.dupont@example.invalid",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("Classe", text)  # la classe n'est plus demandée
        self.assertIn("no-store", page["Cache-Control"])

    # --- Double soumission ---------------------------------------------------------------------

    def test_double_soumission_ne_cree_qu_une_reservation(self):
        token = protection.new_form_token()
        first = self.post_booking(jeton=token)
        second = self.post_booking(jeton=token)  # même jeton, nouvelle preuve anti-robot : double clic
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_confirmation").count(), 1)
        # Les deux envois mènent à la confirmation de la MÊME réservation.
        for location in (first["Location"], second["Location"]):
            self.assertContains(self.client.get(location), Booking.objects.get().reference)

    def test_renvoi_avec_la_meme_preuve_anti_robot(self):
        """Actualiser la page après l'envoi renvoie la même preuve : ce n'est pas un échec, c'est un doublon."""
        data = booking_post(self.slot())
        first = self.client.post(self.url(f"/professeur/{self.teacher.pk}/reserver/"), data)
        second = self.client.post(self.url(f"/professeur/{self.teacher.pk}/reserver/"), data)
        self.assertEqual((first.status_code, second.status_code), (302, 302))
        self.assertEqual(Booking.objects.count(), 1)

    def test_renvoi_apres_annulation_n_en_recree_pas_en_silence(self):
        token = protection.new_form_token()
        self.post_booking(jeton=token)
        booking = Booking.objects.get()
        cancel_booking(booking_id=booking.pk, expected_version=None, actor=Actor.family())
        response = self.post_booking(jeton=token)
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, "Cette demande a déjà été traitée")
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CONFIRMED).count(), 0)

    # --- Créneau pris entre-temps -------------------------------------------------------------

    def test_conflit_conserve_les_saisies_et_propose_d_autres_creneaux(self):
        make_booking(
            self.teacher,
            self.slot(),
            student_first_name="Zoé",
            student_last_name="Zéphyr",
            email="zoe.zephyr@example.invalid",
            phone="0699887766",
        )
        response = self.post_booking(
            student_first_name="Camille", student_last_name="Dupont", phone="04 70 11 22 33", instrument="Piano"
        )
        self.assertEqual(response.status_code, 200)
        self.assertShows(response, TITLE_SLOT_TAKEN)
        # Rien n'a été créé en plus de la réservation existante.
        self.assertEqual(Booking.objects.count(), 1)
        # Les saisies sont conservées.
        values = field_values(response)
        self.assertEqual(values["student_last_name"], "Dupont")
        self.assertEqual(values["student_first_name"], "Camille")
        self.assertEqual(values["email"], "Famille.Dupont@Example.invalid")
        self.assertEqual(values["phone"], "04 70 11 22 33")
        self.assertEqual(values["instrument"], "Piano")
        # D'autres créneaux libres sont proposés, jamais celui qui est pris.
        proposed = alternative_starts(response)
        self.assertTrue(proposed)
        self.assertNotIn(self.slot().isoformat(), proposed)
        self.assertIn(self.slot(14, 30).isoformat(), proposed)
        self.assertNotContains(response, "Confirmer la réservation")
        # Aucune donnée de l'autre famille.
        for secret in ("Zoé", "Zéphyr", "zephyr", "0699887766"):
            self.assertNotContains(response, secret)

    def test_conflit_puis_choix_d_un_autre_creneau_puis_confirmation(self):
        make_booking(self.teacher, self.slot())
        conflict = self.post_booking(student_first_name="Camille")
        other = self.slot(14, 30)
        step = self.client.post(
            self.url(f"/professeur/{self.teacher.pk}/reserver/"),
            {
                **hidden_fields(conflict),
                **student_data(student_first_name="Camille"),
                "autre_creneau": other.isoformat(),
                "choisir_creneau": "1",
            },
        )
        # Le formulaire revient avec le nouveau créneau et les saisies, sans rien enregistrer.
        self.assertEqual(step.status_code, 200)
        self.assertEqual(Booking.objects.count(), 1)
        self.assertContains(step, "Confirmer la réservation")
        self.assertContains(step, "14:30 – 15:00")
        self.assertEqual(field_values(step)["student_first_name"], "Camille")
        final = self.client.post(
            self.url(f"/professeur/{self.teacher.pk}/reserver/"),
            {**hidden_fields(step), **student_data(), "antirobot": valid_proof(), "site_web": ""},
        )
        self.assertEqual(final.status_code, 302)
        self.assertEqual(Booking.objects.get(student_first_name="Camille").starts_at, other)

    def test_choix_d_un_autre_creneau_sans_selection(self):
        make_booking(self.teacher, self.slot())
        conflict = self.post_booking()
        step = self.client.post(
            self.url(f"/professeur/{self.teacher.pk}/reserver/"),
            {**hidden_fields(conflict), **student_data(), "choisir_creneau": "1"},
        )
        self.assertEqual(step.status_code, 200)
        self.assertContains(step, "Aucun créneau choisi")
        self.assertEqual(Booking.objects.count(), 1)

    def test_conflit_sans_aucun_autre_creneau(self):
        """Dernier créneau du professeur pris : message clair et coordonnées du conservatoire."""
        SiteSettings.objects.filter(pk=1).update(contact_email="contact@conservatoire.example", booking_horizon_days=30)
        teacher = make_teacher("Claire Petit", windows=())
        starts = self.slot()
        AvailabilityException.objects.create(
            teacher=teacher,
            kind=AvailabilityException.Kind.OPEN,
            starts_at=starts,
            ends_at=starts + dt.timedelta(minutes=30),
        )
        make_booking(teacher, starts)
        response = self.post_booking(starts, teacher_id=teacher.pk)
        self.assertShows(response, TITLE_SLOT_TAKEN)
        self.assertShows(response, "Aucun autre créneau n'est libre prochainement")
        # Rien à envoyer : pas de champs de saisie ni de bouton de confirmation.
        self.assertNotContains(response, 'name="student_last_name"')
        self.assertNotContains(response, "Confirmer la réservation")
        self.assertContains(response, "contact@conservatoire.example")

    def test_creneau_pris_a_l_instant_par_quelqu_un_d_autre(self):
        """Le service de réservation refuse au dernier moment : message de conflit, saisies conservées."""
        with mock.patch("public.views.create_booking", side_effect=SlotUnavailable()):
            response = self.post_booking()
        self.assertShows(response, TITLE_SLOT_TAKEN)
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")
        self.assertEqual(Booking.objects.count(), 0)

    def test_perdre_la_course_contre_son_propre_double_clic_est_un_succes(self):
        """Deux envois simultanés du même formulaire : celui qui perd la course retrouve l'autre réservation."""
        token = protection.new_form_token()
        self.post_booking(jeton=token)
        booking = Booking.objects.get()
        # Au premier passage, la recherche « déjà enregistré ? » ne voit rien ; l'autre envoi apparaît ensuite.
        with mock.patch("public.views._booking_by_key", side_effect=[None, booking]), mock.patch(
            "public.views.create_booking", side_effect=SlotUnavailable()
        ):
            response = self.post_booking(jeton=token)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 1)

    def test_limite_de_rendez_vous_par_adresse(self):
        SiteSettings.objects.filter(pk=1).update(max_active_bookings_per_email=1)
        make_booking(self.teacher, self.slot(15, 0), email="famille.dupont@example.invalid")
        response = self.post_booking(self.slot(16, 0))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Réservation impossible en ligne pour le moment")
        self.assertEqual(Booking.objects.count(), 1)
        # Le message ne révèle rien sur l'adresse e-mail saisie.
        self.assertNotContains(response, "adresse e-mail ne peut pas")
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")

    def test_erreur_inattendue_du_service_de_reservation(self):
        with mock.patch("public.views.create_booking", side_effect=BookingError("détail technique secret")):
            response = self.post_booking()
        self.assertShows(response, "La réservation n'a pas pu être enregistrée")
        self.assertNotContains(response, "détail technique secret")

    # --- Champ piège (honeypot) ----------------------------------------------------------------

    def test_champ_piege_rempli(self):
        response = self.post_booking(site_web="http://spam.example")
        self.assertEqual(response.status_code, 400)
        self.assertShows(response, TITLE_VERIFICATION, status_code=400)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertTrue(SecurityEvent.objects.filter(kind="public_honeypot").exists())

    def test_champ_piege_vide_est_accepte(self):
        self.assertEqual(self.post_booking(site_web="").status_code, 302)

    # --- Preuve anti-robot ---------------------------------------------------------------------

    def test_antirobot_manquant(self):
        response = self.post_booking(antirobot="")
        self.assertEqual(response.status_code, 400)
        self.assertShows(response, TITLE_VERIFICATION, status_code=400)
        self.assertEqual(Booking.objects.count(), 0)
        # Les saisies sont conservées et une nouvelle preuve est demandée au navigateur.
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")
        self.assertContains(response, "data-antirobot=", status_code=400)
        self.assertTrue(SecurityEvent.objects.filter(kind="public_antirobot_failed").exists())

    def test_antirobot_champ_absent(self):
        data = booking_post(self.slot())
        del data["antirobot"]
        response = self.client.post(self.url(f"/professeur/{self.teacher.pk}/reserver/"), data)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Booking.objects.count(), 0)

    def test_antirobot_invalide(self):
        for proof in ("n'importe quoi", "e30=", "A" * 3000):
            with self.subTest(proof=proof[:20]):
                response = self.post_booking(antirobot=proof)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Booking.objects.count(), 0)

    def test_antirobot_falsifie(self):
        """Une preuve dont le nombre trouvé est modifié, ou signée avec une autre clé, est refusée."""
        import base64
        import json

        payload = json.loads(base64.b64decode(valid_proof()))
        payload["number"] += 1
        forged = base64.b64encode(json.dumps(payload).encode()).decode()
        self.assertEqual(self.post_booking(antirobot=forged).status_code, 400)
        payload2 = json.loads(base64.b64decode(valid_proof()))
        payload2["signature"] = "0" * 64
        forged2 = base64.b64encode(json.dumps(payload2).encode()).decode()
        self.assertEqual(self.post_booking(antirobot=forged2).status_code, 400)
        self.assertEqual(Booking.objects.count(), 0)

    def test_antirobot_rejoue(self):
        proof = valid_proof()
        self.assertEqual(self.post_booking(antirobot=proof).status_code, 302)
        # Autre formulaire (autre jeton), autre créneau, même preuve : refusée.
        replay = self.post_booking(self.slot(15, 0), antirobot=proof)
        self.assertEqual(replay.status_code, 400)
        self.assertShows(replay, TITLE_VERIFICATION, status_code=400)
        self.assertEqual(Booking.objects.count(), 1)

    def test_antirobot_perime(self):
        proof = valid_proof()
        with mock.patch.object(antirobot.time, "time", return_value=antirobot.time.time() + 3600):
            response = self.post_booking(antirobot=proof)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Booking.objects.count(), 0)
        # Le message dit quoi faire, sans jargon (audit ux-familles#6) ; le second envoi réussit.
        self.assertShows(response, "appuyez de nouveau sur", status_code=400)
        self.assertNotContains(response, "vérification de sécurité", status_code=400)
        self.assertNotContains(response, "JavaScript est activé", status_code=400)
        self.assertEqual(field_values(response)["student_last_name"], "Dupont")

    def test_antirobot_consomme_meme_quand_le_formulaire_est_invalide(self):
        proof = valid_proof()
        self.post_booking(antirobot=proof, email="pas-un-email")
        self.assertEqual(self.post_booking(antirobot=proof).status_code, 400)

    # --- Limitation de débit -------------------------------------------------------------------

    def test_limitation_des_reservations_par_adresse_ip(self):
        with mock.patch.object(protection, "BOOKING_LIMIT", 2):
            for hour in (14, 15):
                self.assertEqual(self.post_booking(self.slot(hour)).status_code, 302)
            blocked = self.post_booking(self.slot(16))
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked["Retry-After"], str(protection.BOOKING_WINDOW))
            self.assertShows(blocked, "Trop de tentatives", status_code=429)
            # Les saisies sont conservées.
            self.assertEqual(field_values(blocked)["student_last_name"], "Dupont")
            self.assertEqual(Booking.objects.count(), 2)
            # Une autre adresse IP n'est pas touchée.
            other = Client(REMOTE_ADDR="203.0.113.25")
            self.assertEqual(self.post_booking(self.slot(16), client=other).status_code, 302)

    def test_limitation_des_consultations_par_adresse_ip(self):
        url = self.url(f"/professeur/{self.teacher.pk}/")
        with mock.patch.object(protection, "CONSULT_LIMIT", 3):
            for _ in range(3):
                self.assertEqual(self.client.get(url).status_code, 200)
            blocked = self.client.get(url)
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked["Retry-After"], str(protection.CONSULT_WINDOW))
            self.assertContains(blocked, "Trop de demandes", status_code=429)
            # Le formulaire partage le même compteur.
            self.assertEqual(self.client.get(self.booking_url(self.slot())).status_code, 429)
            self.assertEqual(Client(REMOTE_ADDR="203.0.113.26").get(url).status_code, 200)

    def test_journal_de_securite_limite_en_cas_d_attaque(self):
        for _ in range(8):
            self.post_booking(antirobot="")
        self.assertEqual(SecurityEvent.objects.filter(kind="public_antirobot_failed").count(), protection.LOG_LIMIT)

    # --- Jeton du formulaire -------------------------------------------------------------------

    def test_jeton_absent_falsifie_ou_d_un_autre_usage(self):
        for token in ("", "n'importe-quoi", "a" * 500, protection.new_success_token(1)):
            with self.subTest(token=token[:12]):
                response = self.post_booking(jeton=token)
                self.assertEqual(response.status_code, 200)
                self.assertShows(response, "Le formulaire est resté ouvert trop longtemps")
                self.assertEqual(field_values(response)["student_last_name"], "Dupont")
        self.assertEqual(Booking.objects.count(), 0)

    def test_jeton_perime(self):
        token = protection.new_form_token()
        later = mock.patch("django.core.signing.time.time", return_value=timeutils.now().timestamp() + 4 * 3600)
        with later:
            response = self.post_booking(jeton=token)
        self.assertShows(response, "Le formulaire est resté ouvert trop longtemps")
        self.assertEqual(Booking.objects.count(), 0)

    # --- Validation des champs -----------------------------------------------------------------

    def assertRejected(self, response, field, booking_count=0):
        self.assertEqual(response.status_code, 200, field)
        self.assertEqual(Booking.objects.count(), booking_count, field)
        page = parse(response)
        self.assertIn(f"erreur-{field}", page.attrs_by_id, field)
        self.assertEqual(page.attrs_by_id[f"id_{field}"][1].get("aria-invalid"), "true", field)
        self.assertIn(f"erreur-{field}", page.attrs_by_id[f"id_{field}"][1]["aria-describedby"], field)
        self.assertContains(response, "Le formulaire contient")

    def test_champs_obligatoires(self):
        for field in ("student_last_name", "student_first_name", "email", "instrument"):
            with self.subTest(field=field):
                self.assertRejected(self.post_booking(**{field: ""}), field)
                self.assertRejected(self.post_booking(**{field: "   "}), field)

    def test_resume_des_erreurs_en_tete_de_formulaire(self):
        response = self.post_booking(student_last_name="", email="oups")
        page = parse(response)
        self.assertContains(response, "Le formulaire contient 2 erreurs")
        summary_links = [href for href, attrs in page.links if href.startswith("#id_")]
        self.assertEqual(sorted(summary_links), ["#id_email", "#id_student_last_name"])
        for href in summary_links:
            self.assertIn(href[1:], page.attrs_by_id)
        self.assertIn("data-focus-on-load", response.content.decode())
        self.assertIn("Erreur", plain(response.content.decode().split("<title>")[1].split("</title>")[0]))

    def test_adresses_email_invalides(self):
        invalid = (
            "pas-un-email", "a@b", "a@localhost", "=cmd@exemple.fr", "a b@exemple.fr", "a@exemple..fr", "@exemple.fr",
        )
        for bad in invalid:
            with self.subTest(email=bad):
                self.assertRejected(self.post_booking(email=bad), "email")

    def test_adresse_email_normalisee(self):
        self.post_booking(email="  Famille@EXEMPLE.fr ")
        self.assertEqual(Booking.objects.get().email, "famille@exemple.fr")

    def test_caracteres_de_controle_refuses(self):
        for field in ("student_last_name", "student_first_name", "instrument"):
            for bad in ("Du\npont", "Du\tpont", "Du\x00pont", "Du​pont", "Du pont", "Du\x1bpont"):
                with self.subTest(field=field, value=repr(bad)):
                    self.assertRejected(self.post_booking(**{field: bad}), field)

    def test_debut_en_formule_de_tableur_refuse(self):
        for field in ("student_last_name", "student_first_name"):
            for bad in ("=1+1", "+33", "-cmd", "@SUM(A1)"):
                with self.subTest(field=field, value=bad):
                    self.assertRejected(self.post_booking(**{field: bad}), field)

    def test_longueurs_maximales(self):
        self.assertRejected(self.post_booking(student_last_name="D" * 121), "student_last_name")
        self.assertRejected(self.post_booking(student_first_name="C" * 121), "student_first_name")
        self.assertRejected(self.post_booking(instrument="P" * 81), "instrument")
        self.assertRejected(self.post_booking(phone="0" * 41), "phone")
        self.assertRejected(self.post_booking(email="a" * 250 + "@exemple.fr"), "email")
        # Les longueurs exactes sont acceptées.
        self.assertEqual(self.post_booking(student_last_name="D" * 120, instrument="P" * 80).status_code, 302)

    def test_espaces_superflus_retires(self):
        self.post_booking(
            student_last_name="  de   la   Fontaine ", student_first_name=" Jean  Paul ", instrument=" Piano  ",
            phone="  04   70 00 00 00 ",
        )
        booking = Booking.objects.get()
        self.assertEqual(booking.student_last_name, "de la Fontaine")
        self.assertEqual(booking.student_first_name, "Jean Paul")
        self.assertEqual(booking.instrument, "Piano")
        self.assertEqual(booking.phone, "04 70 00 00 00")

    def test_telephone(self):
        for good in ("", "0470000000", "04 70 00 00 00", "+33 4 70 00 00 00", "(04) 70.00.00.00", "04-70-00-00-00"):
            with self.subTest(phone=good):
                Booking.objects.all().delete()
                self.assertEqual(self.post_booking(phone=good).status_code, 302)
        Booking.objects.all().delete()
        for bad in ("abc", "12345", "0470 00 00 00 x", "=0470000000", "04\x1b70000000", "0" * 16, "<script>"):
            with self.subTest(phone=bad):
                self.assertRejected(self.post_booking(phone=bad), "phone")

    def test_telephone_colle_avec_un_retour_a_la_ligne_est_normalise(self):
        self.post_booking(phone="0470\n000000")
        self.assertEqual(Booking.objects.get().phone, "0470 000000")

    def test_champs_facultatifs_vides(self):
        self.post_booking(phone="")
        booking = Booking.objects.get()
        self.assertEqual((booking.class_name, booking.phone), ("", ""))

    def test_une_classe_envoyee_est_ignoree(self):
        # Ancienne page restée ouverte, ou envoi forgé : la classe n'est plus demandée ni enregistrée.
        response = self.post_booking(class_name="Cycle 1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.get().class_name, "")
        event = BookingEvent.objects.get(action=BookingEvent.Action.CREATED)
        self.assertNotIn("class_name", event.changes)

    def test_le_formulaire_ne_demande_plus_la_classe(self):
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        self.assertNotIn('name="class_name"', html)
        self.assertNotIn("Classe", html)
        self.assertNotIn("la classe", html)

    def test_balises_html_enregistrees_telles_quelles_et_echappees_a_l_affichage(self):
        """Pas de nettoyage destructif : le texte est stocké tel quel et Django l'échappe partout.

        Le nom de l'élève n'accepte que des lettres et les signes d'un nom (audit securite-applicative#4) : les
        balises sont essayées dans l'instrument, saisi librement (sans liste de l'administrateur).
        """
        response = self.post_booking(student_last_name="O'Brien", instrument="Piano & <i>voix</i>")
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response["Location"])
        self.assertContains(page, "O&#x27;Brien")
        self.assertContains(page, "Piano &amp; &lt;i&gt;voix&lt;/i&gt;")
        self.assertNotContains(page, "<i>voix</i>")

    # --- Liste des instruments ----------------------------------------------------------------

    def test_liste_deroulante_quand_la_liste_existe(self):
        self.use_lists()
        Instrument.objects.create(name="Harpe (désactivé)", active=False)
        Instrument.objects.create(name="Ocarina (retiré)", active=False, retired=True)
        response = self.client.get(self.booking_url(self.slot()))
        html = response.content.decode()
        self.assertIn('<select name="instrument"', html)
        self.assertIn(">Violon</option>", html)
        self.assertNotIn("Harpe", html)
        self.assertNotIn("Ocarina", html)
        self.assertIn("Choisir un instrument", html)
        self.assertNotIn('name="class_name"', html)

    def test_valeur_hors_liste_refusee(self):
        self.use_lists()
        self.assertRejected(self.post_booking(instrument="Tuba"), "instrument")
        self.assertRejected(self.post_booking(instrument="piano"), "instrument")  # la valeur exacte de la liste
        self.assertRejected(self.post_booking(instrument=""), "instrument")
        self.assertEqual(self.post_booking(instrument="Violon").status_code, 302)
        self.assertEqual(Booking.objects.get().instrument, "Violon")

    def test_saisie_libre_quand_tous_les_instruments_sont_desactives(self):
        # Aucun cul-de-sac : sans instrument proposé, la famille écrit l'instrument.
        self.use_lists()
        Instrument.objects.update(active=False)
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        self.assertIn('<input type="text" name="instrument"', html)
        self.assertEqual(self.post_booking(instrument="Ocarina").status_code, 302)

    def test_saisie_libre_sans_liste(self):
        html = self.client.get(self.booking_url(self.slot())).content.decode()
        self.assertIn('<input type="text" name="instrument"', html)
        self.assertNotIn("<select", html)

    # --- Créneaux invalides --------------------------------------------------------------------

    def test_professeur_inactif(self):
        self.teacher.active = False
        self.teacher.save()
        self.assertEqual(self.client.get(self.url(f"/professeur/{self.teacher.pk}/")).status_code, 404)
        self.assertEqual(self.client.get(self.booking_url(self.slot())).status_code, 404)
        self.assertEqual(self.post_booking().status_code, 404)
        self.assertEqual(Booking.objects.count(), 0)

    def test_professeur_inconnu(self):
        self.assertEqual(self.client.get(self.url("/professeur/99999/")).status_code, 404)
        self.assertEqual(self.post_booking(teacher_id=99999).status_code, 404)

    def test_professeur_desactive_entre_l_affichage_et_l_envoi(self):
        form = self.client.get(self.booking_url(self.slot()))
        self.teacher.active = False
        self.teacher.save()
        response = self.client.post(
            self.url(f"/professeur/{self.teacher.pk}/reserver/"),
            {**hidden_fields(form), **student_data(), "antirobot": valid_proof()},
        )
        self.assertEqual(response.status_code, 404)

    def test_creneau_passe(self):
        past = timeutils.now() - dt.timedelta(hours=2)
        past = past.replace(minute=0, second=0, microsecond=0)
        get = self.client.get(self.booking_url(past))
        self.assertShows(get, TITLE_SLOT_TAKEN)
        self.assertNotContains(get, "Confirmer la réservation")
        response = self.post_booking(past)
        self.assertShows(response, TITLE_SLOT_TAKEN)
        self.assertEqual(Booking.objects.count(), 0)

    def test_creneau_hors_horizon(self):
        SiteSettings.objects.filter(pk=1).update(booking_horizon_days=14)
        far = self.slot(day=self.tuesday + dt.timedelta(weeks=40))
        availability_url = self.url(f"/professeur/{self.teacher.pk}/")
        get = self.client.get(self.booking_url(far))
        self.assertRedirects(get, availability_url, fetch_redirect_response=False)
        post = self.post_booking(far)
        self.assertRedirects(post, availability_url, fetch_redirect_response=False)
        self.assertEqual(Booking.objects.count(), 0)

    def test_creneau_juste_apres_l_horizon_n_est_pas_reservable(self):
        teacher = make_teacher("Daniel Roux", windows=tuple((day, "09:00", "10:00") for day in range(7)))
        SiteSettings.objects.filter(pk=1).update(booking_horizon_days=10)
        day = timeutils.local_today() + dt.timedelta(days=11)
        starts = timeutils.aware(day, dt.time(9, 0))
        response = self.post_booking(starts, teacher_id=teacher.pk)
        self.assertShows(response, TITLE_SLOT_TAKEN)
        self.assertEqual(Booking.objects.count(), 0)

    def test_debut_mal_forme(self):
        availability_url = self.url(f"/professeur/{self.teacher.pk}/")
        for bad in ("", "bidon", "2026-13-45T10:00:00+01:00", "2026-10-27T14:00:00", "0001-01-01T00:00:00+00:00",
                    "9999-12-31T23:59:59+00:00", "x" * 100):
            with self.subTest(debut=bad[:25]):
                response = self.client.get(self.url(f"/professeur/{self.teacher.pk}/reserver/"), {"debut": bad})
                self.assertRedirects(response, availability_url, fetch_redirect_response=False)

    def test_debut_non_aligne_sur_un_creneau(self):
        response = self.client.get(self.booking_url(self.slot(14, 10)))
        self.assertShows(response, TITLE_SLOT_TAKEN)

    def test_pas_de_reservation_sans_debut(self):
        data = booking_post(self.slot())
        del data["debut"]
        response = self.client.post(self.url(f"/professeur/{self.teacher.pk}/reserver/"), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Booking.objects.count(), 0)

    def test_methode_non_autorisee(self):
        url = self.url(f"/professeur/{self.teacher.pk}/reserver/")
        self.assertEqual(self.client.put(url).status_code, 405)
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(self.client.post(self.url("/")).status_code, 405)
        self.assertEqual(self.client.post(self.url(f"/professeur/{self.teacher.pk}/")).status_code, 405)
        self.assertEqual(self.client.post(self.url("/merci/")).status_code, 405)


class StandaloneFlowTests(FlowChecks, PublicTestCase):
    """Page autonome : la confirmation est retrouvée par la session."""

    base = ""

    def test_la_redirection_mene_a_la_page_de_confirmation(self):
        response = self.post_booking()
        self.assertEqual(response["Location"], "/merci/")


class EmbedFlowTests(FlowChecks, PublicTestCase):
    """Version intégrable : mêmes règles, sous /integre/, sans cookie."""

    base = "/integre"

    def test_la_redirection_reste_dans_l_espace_integre(self):
        response = self.post_booking()
        self.assertTrue(response["Location"].startswith("/integre/merci/?r="), response["Location"])
