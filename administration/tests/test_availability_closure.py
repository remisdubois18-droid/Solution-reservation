"""Fermetures et absence d'un professeur (EF-15) : aperçu, confirmation, annulation groupée, fuseau horaire."""

import datetime as dt
from unittest import mock

from administration.tests.test_availability_helpers import (
    AvailabilityTestCase,
    Kind,
    flash_text,
    future_day,
    inspect,
    main_url,
    make_booking,
    make_teacher,
    messages_with_level,
    next_dst_sunday,
    page_text,
    paris,
    url,
)
from core import timeutils
from core.models import AvailabilityException, Booking, BookingEvent, OutboundEmail
from core.services import availability
from core.services.booking import BookingError, cancel_booking

UTC = dt.timezone.utc


def closure_data(day=None, **overrides):
    """Données du formulaire : par défaut, une journée entière (le mardi des rendez-vous du test)."""
    data = {
        "all_day": "on",
        "start_date": (day or future_day(1)).isoformat(),
        "start_time": "",
        "end_date": "",
        "end_time": "",
        "reason": "",
    }
    data.update(overrides)
    return data


class ClosureTestCase(AvailabilityTestCase):
    def setUp(self):
        super().setUp()
        self.tuesday = future_day(1)
        self.url = url("closure_add", self.teacher.pk)
        self.b1 = make_booking(
            self.teacher, paris(self.tuesday, 14, 0), student_first_name="Léa", student_last_name="Martin",
            email="famille1@example.invalid", phone="0611111111",
        )
        self.b2 = make_booking(
            self.teacher, paris(self.tuesday, 14, 30), student_first_name="Hugo", student_last_name="Durand",
            email="famille2@example.invalid", phone="0622222222",
        )

    def preview(self, data=None, **extra):
        data = dict(closure_data() if data is None else data)
        data.update(extra)
        return self.client.post(self.url, data)

    def confirm(self, choice, data=None, affected=None, **extra):
        data = dict(closure_data() if data is None else data)
        data["choice"] = choice
        data["affected"] = affected if affected is not None else f"{self.b1.pk},{self.b2.pk}"
        data.update(extra)
        return self.client.post(self.url, data)

    def closures(self):
        return AvailabilityException.objects.filter(teacher=self.teacher, kind=Kind.CLOSED)


class ClosurePreviewTests(ClosureTestCase):
    def test_cadre_du_tableau_atteignable_au_clavier(self):
        """Audit ACC-05 : le cadre qui défile autour du tableau des rendez-vous concernés n'avait pas tabindex=0."""
        content = self.preview().content.decode()
        self.assertIn(
            '<div class="table-scroll" tabindex="0" role="region" aria-label="Tableau des rendez-vous concernés">',
            content,
        )

    def test_le_formulaire_s_affiche(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        page = inspect(response)
        self.assertEqual(page.h1, 1)
        for field_id, _kind in page.fields:
            self.assertIn(field_id, page.label_for)
        self.assertEqual(page.forms[-1], {"method": "post", "csrf": True})

    def test_l_apercu_liste_les_rendez_vous_concernes(self):
        response = self.preview()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
        text = page_text(response)
        self.assertIn("2 rendez-vous confirmés à venir tombent pendant cette fermeture", text)
        self.assertIn("Léa Martin", text)
        self.assertIn("Hugo Durand", text)
        self.assertIn("14:00 – 14:30", text)
        self.assertIn("14:30 – 15:00", text)
        self.assertIn(timeutils.format_day(self.tuesday), text.lower())
        self.assertEqual(response.context["count"], 2)

    def test_l_apercu_propose_deux_choix_explicites(self):
        text = page_text(self.preview())
        self.assertIn("Fermer sans toucher aux rendez-vous existants", text)
        self.assertIn("Fermer ET annuler ces 2 rendez-vous en prévenant les familles par e-mail", text)

    def test_l_apercu_a_un_seul_titre_et_un_tableau_legende(self):
        page = inspect(self.preview())
        self.assertEqual(page.h1, 1)
        self.assertEqual((page.tables, page.captions), (1, 1))
        self.assertEqual(page.forms[-1], {"method": "post", "csrf": True})

    def test_l_apercu_n_enregistre_rien(self):
        emails = OutboundEmail.objects.count()
        self.preview()
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)
        self.assertEqual(OutboundEmail.objects.count(), emails)
        self.assertEqual(self.events("availability_closure_created").count(), 0)

    def test_l_apercu_sans_choix_valide_n_enregistre_rien(self):
        for choice in ("", "preview", "cancelall", "KEEP", "1"):
            with self.subTest(choice=choice):
                response = self.client.post(self.url, {**closure_data(), "choice": choice})
                self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
                self.assertEqual(self.closures().count(), 0)

    def test_aucune_coordonnee_dans_l_apercu(self):
        response = self.preview()
        for secret in ("famille1@example.invalid", "famille2@example.invalid", "0611111111", "0622222222"):
            self.assertNotIn(secret, response.content.decode())
        # Les gabarits ne reçoivent que des textes : jamais l'objet rendez-vous.
        for row in response.context["rows"]:
            self.assertEqual(set(row), {"student", "day", "time"})

    def test_ne_compte_ni_les_annules_ni_les_autres_professeurs_ni_les_autres_jours(self):
        make_booking(self.teacher, paris(self.tuesday, 15, 0), status=Booking.Status.CANCELLED)
        make_booking(self.other, paris(self.tuesday, 14, 0))
        make_booking(self.teacher, paris(self.tuesday + dt.timedelta(days=7), 14, 0))
        response = self.preview()
        self.assertEqual(response.context["count"], 2)

    def test_ne_compte_pas_les_rendez_vous_deja_commences(self):
        now = timeutils.now()
        make_booking(self.teacher, now - dt.timedelta(hours=2), student_last_name="Passé")
        today = timeutils.local_today(now)
        response = self.preview(closure_data(today))
        self.assertEqual(response.context["count"], 0)
        self.assertNotIn("Passé", page_text(response))

    def test_apercu_sans_rendez_vous(self):
        response = self.preview(closure_data(self.tuesday + dt.timedelta(days=3)))
        text = page_text(response)
        self.assertIn("Aucun rendez-vous confirmé à venir ne tombe pendant cette période", text)
        self.assertIn("Enregistrer la fermeture", text)
        self.assertNotIn("Fermer ET annuler", text)

    def test_apercu_avec_un_seul_rendez_vous(self):
        self.b2.status = Booking.Status.CANCELLED
        self.b2.save()
        text = page_text(self.preview())
        self.assertIn("Fermer ET annuler ce rendez-vous en prévenant la famille par e-mail", text)
        self.assertIn("1 rendez-vous confirmé à venir tombe pendant cette fermeture", text)

    def test_apercu_pour_quelques_heures(self):
        data = closure_data(all_day="", start_time="14:15", end_time="14:45")
        response = self.preview(data)
        self.assertEqual(response.context["count"], 2)  # les deux rendez-vous chevauchent 14:15-14:45
        self.assertIn("de 14:15 à 14:45", page_text(response))

    def test_rendez_vous_qui_se_touche_seulement_n_est_pas_concerne(self):
        data = closure_data(all_day="", start_time="15:00", end_time="16:00")  # b2 finit à 15:00
        self.assertEqual(self.preview(data).context["count"], 0)

    def test_valeurs_renvoyees_dans_des_champs_caches(self):
        page = inspect(self.preview(closure_data(reason="Concert")))
        hidden = dict(page.hidden)
        self.assertEqual(hidden["start_date"], self.tuesday.isoformat())
        self.assertEqual(hidden["end_date"], self.tuesday.isoformat())
        self.assertEqual(hidden["all_day"], "on")
        self.assertEqual(hidden["reason"], "Concert")
        self.assertEqual(hidden["affected"], f"{self.b1.pk},{self.b2.pk}")
        self.assertIn("csrfmiddlewaretoken", hidden)

    def test_modifier_revient_au_formulaire_prerempli(self):
        response = self.client.post(self.url, {**closure_data(reason="Concert"), "choice": "edit"})
        self.assertTemplateUsed(response, "administration/availability_closure_form.html")
        self.assertEqual(response.context["form"]["reason"].value(), "Concert")
        self.assertEqual(self.closures().count(), 0)


class ClosureValidationTests(ClosureTestCase):
    def assertRejected(self, data, field, text=""):
        response = self.preview(data)
        self.assertTemplateUsed(response, "administration/availability_closure_form.html")
        form = response.context["form"]
        self.assertIn(field, form.errors)
        self.assertIn(text, " ".join(form.errors[field]))
        self.assertEqual(self.closures().count(), 0)
        return response

    def test_date_de_debut_obligatoire(self):
        self.assertRejected(closure_data(start_date=""), "start_date", "Indiquez")

    def test_date_invalide(self):
        self.assertRejected(closure_data(start_date="2026-02-31"), "start_date", "pas valide")
        self.assertRejected(closure_data(end_date="hier"), "end_date", "pas valide")

    def test_fin_avant_debut_en_journees_entieres(self):
        data = closure_data(end_date=(self.tuesday - dt.timedelta(days=1)).isoformat())
        self.assertRejected(data, "end_date", "même jour ou après")

    def test_fin_avant_debut_en_heures(self):
        data = closure_data(all_day="", start_time="16:00", end_time="15:00")
        self.assertRejected(data, "end_time", "après son début")

    def test_fin_egale_au_debut_en_heures(self):
        data = closure_data(all_day="", start_time="16:00", end_time="16:00")
        self.assertRejected(data, "end_time", "après son début")

    def test_fin_avant_debut_sur_plusieurs_jours(self):
        data = closure_data(
            all_day="", start_time="16:00", end_time="09:00", end_date=(self.tuesday + dt.timedelta(days=1)).isoformat()
        )
        self.assertEqual(self.preview(data).status_code, 200)  # 16:00 mardi → 09:00 mercredi : valable
        data["end_date"] = self.tuesday.isoformat()
        self.assertRejected(data, "end_time", "après son début")

    def test_heures_obligatoires_sans_journee_entiere(self):
        response = self.preview(closure_data(all_day="", start_time="", end_time=""))
        form = response.context["form"]
        self.assertIn("start_time", form.errors)
        self.assertIn("end_time", form.errors)
        self.assertIn("Journée entière", " ".join(form.errors["start_time"]))

    def test_heures_ignorees_quand_la_journee_entiere_est_cochee(self):
        # Même mal écrites, les heures n'empêchent pas une fermeture « journée entière ».
        for start, end in (("25:99", "n'importe quoi"), ("10:00", "09:00"), ("", "")):
            with self.subTest(start=start, end=end):
                response = self.preview(closure_data(start_time=start, end_time=end))
                self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
                hidden = dict(inspect(response).hidden)
                self.assertEqual((hidden["start_time"], hidden["end_time"]), ("", ""))

    def test_periode_deja_terminee(self):
        yesterday = timeutils.local_today() - dt.timedelta(days=1)
        self.assertRejected(closure_data(yesterday), "start_date", "déjà terminée")

    def test_periode_en_cours_acceptee(self):
        response = self.preview(closure_data(timeutils.local_today()))
        self.assertTemplateUsed(response, "administration/availability_closure_preview.html")

    def test_date_trop_eloignee(self):
        self.assertRejected(closure_data(dt.date(2099, 1, 1)), "start_date", "trop éloignée")
        self.assertRejected(closure_data(end_date="2099-01-01"), "end_date", "trop éloignée")

    def test_motif_trop_long(self):
        response = self.assertRejected(closure_data(reason="x" * 201), "reason", "200 caractères")
        self.assertContains(response, 'id="error-summary"')

    def test_motif_sur_une_seule_ligne(self):
        response = self.preview(closure_data(reason="  Concert \n\n  de   fin d'année  "))
        self.assertEqual(response.context["reason"], "Concert de fin d'année")

    def test_erreurs_accessibles(self):
        response = self.preview(closure_data(all_day="", start_time="16:00", end_time="15:00"))
        page = inspect(response)
        self.assertIn("erreur-end_time", " ".join(page.aria_describedby))
        self.assertIn("erreur-end_time", page.ids)
        self.assertContains(response, "data-focus-on-load")
        self.assertEqual(len(page.ids), len(set(page.ids)))

    def test_une_confirmation_avec_des_valeurs_invalides_n_enregistre_rien(self):
        for choice in ("keep", "cancel"):
            with self.subTest(choice=choice):
                response = self.confirm(choice, closure_data(start_date="n'importe quoi"))
                self.assertTemplateUsed(response, "administration/availability_closure_form.html")
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)


class ClosureConfirmTests(ClosureTestCase):
    def test_fermer_sans_toucher_aux_rendez_vous(self):
        emails = OutboundEmail.objects.count()
        response = self.confirm("keep", closure_data(reason="Concert"))
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        closure = self.closures().get()
        self.assertEqual(closure.reason, "Concert")
        self.assertEqual(closure.created_by, self.admin)
        wednesday = self.tuesday + dt.timedelta(days=1)
        self.assertEqual((closure.starts_at, closure.ends_at), (paris(self.tuesday, 0), paris(wednesday, 0)))
        for booking in (self.b1, self.b2):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(OutboundEmail.objects.count(), emails)
        text = flash_text(response)
        self.assertIn("La fermeture est enregistrée", text)
        self.assertIn("Aucun rendez-vous n'a été annulé", text)
        self.assertIn("2 rendez-vous existants restent en place", text)

    def test_fermer_et_annuler_les_rendez_vous(self):
        response = self.confirm("cancel", closure_data(reason="Concert"))
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertEqual(self.closures().count(), 1)
        for booking in (self.b1, self.b2):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
            self.assertEqual(booking.cancellation_reason, "Concert")
            self.assertIsNotNone(booking.cancelled_at)
            event = booking.events.filter(action=BookingEvent.Action.CANCELLED).get()
            self.assertEqual(event.actor, self.admin)
            self.assertEqual(event.actor_type, BookingEvent.ActorType.STAFF)
        text = flash_text(response)
        self.assertIn("La fermeture est enregistrée", text)
        self.assertIn("2 rendez-vous annulés", text)
        self.assertIn("chaque famille concernée reçoit un e-mail", text)

    def test_les_familles_sont_prevenues_par_e_mail(self):
        self.confirm("cancel", closure_data(reason="Concert"))
        mails = OutboundEmail.objects.filter(kind="family_cancelled")
        addresses = sorted(mails.values_list("to_address", flat=True))
        self.assertEqual(addresses, ["famille1@example.invalid", "famille2@example.invalid"])
        for mail in mails:
            self.assertEqual(mail.status, OutboundEmail.Status.PENDING)  # en file, partira avec le prochain envoi
            self.assertIn("Concert", mail.body_text)
            self.assertIn("annulé", mail.body_text)

    def test_motif_par_defaut_dans_l_e_mail(self):
        self.confirm("cancel", closure_data())
        mail = OutboundEmail.objects.filter(kind="family_cancelled").first()
        self.assertIn("Absence du professeur", mail.body_text)

    def test_les_creneaux_disparaissent(self):
        slots = availability.free_slots(self.teacher, self.tuesday)
        self.assertEqual(len(slots), 4)  # 14:00 et 14:30 sont pris
        self.confirm("keep")
        self.assertEqual(availability.free_slots(self.teacher, self.tuesday), [])

    def test_les_creneaux_annules_ne_reviennent_pas_pendant_la_fermeture(self):
        self.confirm("cancel")
        self.assertEqual(availability.free_slots(self.teacher, self.tuesday), [])

    def test_la_fermeture_est_journalisee(self):
        self.confirm("cancel", closure_data(reason="Concert très secret"))
        event = self.events("availability_closure_created").get()
        self.assertEqual(event.user, self.admin)
        self.assertEqual(event.detail["teacher"], self.teacher.pk)
        self.assertEqual(event.detail["cancelled"], 2)
        self.assertTrue(event.detail["cancel_bookings"])
        self.assertNotIn("secret", str(event.detail))  # le motif libre n'est pas recopié dans le journal

    def test_fermeture_sans_rendez_vous_concerne(self):
        day = self.tuesday + dt.timedelta(days=3)
        response = self.confirm("cancel", closure_data(day), affected="")
        self.assertEqual(self.closures().count(), 1)
        self.assertIn("Aucun rendez-vous n'était concerné", flash_text(response))

    def test_la_fermeture_d_un_professeur_ne_touche_pas_les_autres(self):
        other_booking = make_booking(self.other, paris(self.tuesday, 14, 0))
        self.confirm("cancel")
        other_booking.refresh_from_db()
        self.assertEqual(other_booking.status, Booking.Status.CONFIRMED)
        self.assertEqual(AvailabilityException.objects.filter(teacher=self.other).count(), 0)

    def test_un_rendez_vous_deja_commence_n_est_pas_annule(self):
        now = timeutils.now()
        started = make_booking(self.teacher, now - dt.timedelta(minutes=10), student_last_name="Enretard")
        today = timeutils.local_today(now)
        self.confirm("cancel", closure_data(today), affected="")
        started.refresh_from_db()
        self.assertEqual(started.status, Booking.Status.CONFIRMED)

    def test_plusieurs_jours(self):
        end = self.tuesday + dt.timedelta(days=2)
        wednesday_booking = make_booking(self.teacher, paris(self.tuesday + dt.timedelta(days=1), 10, 0))
        thursday_booking = make_booking(self.teacher, paris(end, 11, 0))
        friday_booking = make_booking(self.teacher, paris(end + dt.timedelta(days=1), 11, 0))
        data = closure_data(end_date=end.isoformat())
        affected = ",".join(str(b.pk) for b in (self.b1, self.b2, wednesday_booking, thursday_booking))
        self.confirm("cancel", data, affected=affected)
        for booking in (self.b1, self.b2, wednesday_booking, thursday_booking):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
        friday_booking.refresh_from_db()
        # La date de fin est incluse, pas le lendemain.
        self.assertEqual(friday_booking.status, Booking.Status.CONFIRMED)
        closure = self.closures().get()
        self.assertEqual(closure.ends_at, paris(end + dt.timedelta(days=1), 0))

    def test_quelques_heures_seulement(self):
        data = closure_data(all_day="", start_time="15:00", end_time="16:00")
        self.confirm("keep", data, affected="")
        slots = availability.free_slots(self.teacher, self.tuesday)
        # 14:00 et 14:30 sont pris, 15:00 et 15:30 fermés : il reste 16:00 et 16:30.
        self.assertEqual([s.start_label for s in slots], ["16:00", "16:30"])

    def test_fermeture_sur_plusieurs_jours_avec_heures(self):
        data = closure_data(
            all_day="", start_time="16:00", end_date=(self.tuesday + dt.timedelta(days=1)).isoformat(), end_time="09:00"
        )
        self.confirm("keep", data, affected="")
        closure = self.closures().get()
        self.assertEqual(closure.starts_at, paris(self.tuesday, 16, 0))
        self.assertEqual(closure.ends_at, paris(self.tuesday + dt.timedelta(days=1), 9, 0))

    def test_double_envoi_de_la_confirmation(self):
        # Un second envoi (double clic) ne doit pas annuler ni prévenir deux fois : les rendez-vous sont déjà
        # annulés, la liste montrée ne correspond plus, on revient donc à l'aperçu sans rien enregistrer.
        self.confirm("cancel")
        response = self.confirm("cancel")
        self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
        self.assertEqual(self.closures().count(), 1)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 2)


class ClosureChangedListTests(ClosureTestCase):
    """Entre l'aperçu et la confirmation, la liste des rendez-vous peut changer : on ne fait rien d'imprévu."""

    def test_un_nouveau_rendez_vous_apparait_entre_l_apercu_et_la_confirmation(self):
        shown = f"{self.b1.pk},{self.b2.pk}"
        late = make_booking(self.teacher, paris(self.tuesday, 15, 0), student_last_name="Retardataire")
        emails = OutboundEmail.objects.count()
        response = self.confirm("cancel", affected=shown)
        self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
        self.assertTrue(response.context["changed"])
        self.assertIn("La liste des rendez-vous concernés a changé", page_text(response))
        self.assertIn("Retardataire", page_text(response))
        # Rien n'a été fait.
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)
        self.assertEqual(OutboundEmail.objects.count(), emails)
        # L'agent confirme la liste à jour : tout est annulé, y compris le nouveau.
        fresh = response.context["affected_ids"]
        response = self.confirm("cancel", affected=fresh)
        self.assertEqual(self.closures().count(), 1)
        late.refresh_from_db()
        self.assertEqual(late.status, Booking.Status.CANCELLED)

    def test_un_rendez_vous_disparait_entre_l_apercu_et_la_confirmation(self):
        actor = mock.Mock(type="staff", user=None, label="x")
        cancel_booking(booking_id=self.b2.pk, expected_version=None, actor=actor)
        response = self.confirm("cancel")
        self.assertTrue(response.context["changed"])
        self.assertEqual(self.closures().count(), 0)

    def test_fermer_sans_annuler_n_exige_pas_la_meme_liste(self):
        make_booking(self.teacher, paris(self.tuesday, 15, 0))
        response = self.confirm("keep")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.closures().count(), 1)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_liste_falsifiee(self):
        for forged in ("", "abc", "1,2,3", f"{self.b1.pk}", "-1", ",,", f"{self.b1.pk},{self.b2.pk},999999"):
            with self.subTest(forged=forged):
                response = self.confirm("cancel", affected=forged)
                self.assertTemplateUsed(response, "administration/availability_closure_preview.html")
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_liste_dans_un_autre_ordre_acceptee(self):
        self.confirm("cancel", affected=f"{self.b2.pk}, {self.b1.pk}")
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 2)


class ClosureAtomicTests(ClosureTestCase):
    def test_une_erreur_en_cours_d_annulation_annule_tout(self):
        real_cancel = cancel_booking
        calls = []

        def fail_on_second(**kwargs):
            calls.append(kwargs["booking_id"])
            if len(calls) == 2:
                raise BookingError("Panne simulée.")
            return real_cancel(**kwargs)

        with mock.patch("core.services.booking.cancel_booking", side_effect=fail_on_second):
            response = self.confirm("cancel")
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 0)
        self.assertEqual(self.events("availability_closure_created").count(), 0)
        errors = messages_with_level(response, "error")
        self.assertEqual(len(errors), 1)
        self.assertIn("rien n'a été modifié", errors[0])
        self.assertIn("Panne simulée", errors[0])


class ClosureTimezoneTests(AvailabilityTestCase):
    """Changement d'heure : le dernier dimanche de mars (23 h) et d'octobre (25 h)."""

    def setUp(self):
        super().setUp()
        self.teacher = make_teacher("Dimanche", duration=30, windows=((6, "10:00", "12:00"),))

    def close(self, day, **overrides):
        data = closure_data(day, **overrides)
        return self.client.post(url("closure_add", self.teacher.pk), {**data, "choice": "keep", "affected": ""})

    def free(self, day):
        return availability.free_slots_by_day(self.teacher, day, day, enforce_horizon=False)[day]

    def test_journee_entiere_le_dernier_dimanche_de_mars(self):
        sunday = next_dst_sunday(3)
        self.assertEqual(len(self.free(sunday)), 4)
        self.close(sunday)
        closure = AvailabilityException.objects.get(teacher=self.teacher)
        self.assertEqual(closure.starts_at, dt.datetime.combine(sunday - dt.timedelta(days=1), dt.time(23, 0), UTC))
        self.assertEqual(closure.ends_at, dt.datetime.combine(sunday, dt.time(22, 0), UTC))  # minuit d'été = 22 h UTC
        self.assertEqual(closure.ends_at - closure.starts_at, dt.timedelta(hours=23))
        self.assertEqual(self.free(sunday), [])

    def test_journee_entiere_le_dernier_dimanche_d_octobre(self):
        sunday = next_dst_sunday(10)
        self.assertEqual(len(self.free(sunday)), 4)
        self.close(sunday)
        closure = AvailabilityException.objects.get(teacher=self.teacher)
        self.assertEqual(closure.starts_at, dt.datetime.combine(sunday - dt.timedelta(days=1), dt.time(22, 0), UTC))
        self.assertEqual(closure.ends_at, dt.datetime.combine(sunday, dt.time(23, 0), UTC))
        self.assertEqual(closure.ends_at - closure.starts_at, dt.timedelta(hours=25))
        self.assertEqual(self.free(sunday), [])

    def test_la_fermeture_du_dimanche_laisse_les_jours_voisins_intacts(self):
        for month in (3, 10):
            with self.subTest(month=month):
                AvailabilityException.objects.all().delete()
                sunday = next_dst_sunday(month)
                saturday_slot = WeeklyStub.add(self.teacher, 5, "23:00", "23:59")
                monday_slot = WeeklyStub.add(self.teacher, 0, "00:00", "01:00")
                self.close(sunday)
                saturday = sunday - dt.timedelta(days=1)
                monday = sunday + dt.timedelta(days=1)
                self.assertEqual([s.start_label for s in self.free(saturday)], ["23:00"])
                self.assertEqual([s.start_label for s in self.free(monday)], ["00:00", "00:30"])
                saturday_slot.delete()
                monday_slot.delete()

    def test_heures_locales_le_jour_du_changement_d_heure(self):
        for month in (3, 10):
            with self.subTest(month=month):
                AvailabilityException.objects.all().delete()
                sunday = next_dst_sunday(month)
                self.close(sunday, all_day="", start_time="09:00", end_time="10:30")
                closure = AvailabilityException.objects.get(teacher=self.teacher)
                # Le jour du changement, à 9 h (après 3 h) : mars = heure d'été (UTC+2), octobre = hiver (UTC+1).
                utc_offset = 2 if month == 3 else 1
                expected = dt.datetime.combine(sunday, dt.time(9 - utc_offset, 0), UTC)
                self.assertEqual(closure.starts_at, expected)
                self.assertEqual(closure.ends_at - closure.starts_at, dt.timedelta(minutes=90))
                self.assertEqual([s.start_label for s in self.free(sunday)], ["10:30", "11:00", "11:30"])

    def test_fermeture_a_cheval_sur_le_changement_d_heure(self):
        sunday = next_dst_sunday(3)
        saturday = sunday - dt.timedelta(days=1)
        # Du samedi 20 h au dimanche 11 h : 14 h réelles (et non 15 h), car il manque une heure dans la nuit.
        data = closure_data(
            saturday, all_day="", start_time="20:00", end_date=sunday.isoformat(), end_time="11:00"
        )
        self.client.post(url("closure_add", self.teacher.pk), {**data, "choice": "keep", "affected": ""})
        closure = AvailabilityException.objects.get(teacher=self.teacher)
        self.assertEqual(closure.ends_at - closure.starts_at, dt.timedelta(hours=14))
        self.assertEqual([s.start_label for s in self.free(sunday)], ["11:00", "11:30"])

    def test_annulation_des_rendez_vous_le_jour_du_changement_d_heure(self):
        sunday = next_dst_sunday(10)
        inside = make_booking(self.teacher, paris(sunday, 10, 0))
        before = make_booking(self.teacher, paris(sunday - dt.timedelta(days=1), 23, 30))
        after = make_booking(self.teacher, paris(sunday + dt.timedelta(days=1), 0, 0))
        response = self.client.post(url("closure_add", self.teacher.pk), closure_data(sunday))
        self.assertEqual(response.context["count"], 1)
        self.client.post(
            url("closure_add", self.teacher.pk),
            {**closure_data(sunday), "choice": "cancel", "affected": str(inside.pk)},
        )
        for booking, status in ((inside, "cancelled"), (before, "confirmed"), (after, "confirmed")):
            booking.refresh_from_db()
            self.assertEqual(booking.status, status)

    def test_description_de_la_periode_en_heure_de_paris(self):
        sunday = next_dst_sunday(3)
        response = self.client.post(url("closure_add", self.teacher.pk), closure_data(sunday))
        self.assertIn(timeutils.format_day(sunday), page_text(response).lower())
        self.assertIn("journée entière", page_text(response))


class WeeklyStub:
    """Ajoute une plage hebdomadaire pour un test (court et lisible)."""

    @staticmethod
    def add(teacher, weekday, start, end):
        from core.models import WeeklyAvailability

        return WeeklyAvailability.objects.create(
            teacher=teacher,
            weekday=weekday,
            start_time=dt.time.fromisoformat(start),
            end_time=dt.time.fromisoformat(end),
        )


class ClosureRightsTests(ClosureTestCase):
    def test_un_collegue_non_habilite_ne_peut_ni_previsualiser_ni_confirmer(self):
        client = self.client_for(self.professor(self.other))
        emails = OutboundEmail.objects.count()
        self.assertEqual(client.post(self.url, closure_data()).status_code, 403)
        confirmation = {**closure_data(), "choice": "cancel", "affected": "1"}
        self.assertEqual(client.post(self.url, confirmation).status_code, 403)
        self.assertEqual(self.closures().count(), 0)
        self.assertEqual(OutboundEmail.objects.count(), emails)
        self.assertEqual(Booking.objects.filter(status=Booking.Status.CANCELLED).count(), 0)

    def test_un_professeur_ferme_son_propre_planning(self):
        agent = self.professor(self.teacher)
        client = self.client_for(agent)
        confirmation = {**closure_data(), "choice": "cancel", "affected": f"{self.b1.pk},{self.b2.pk}"}
        response = client.post(self.url, confirmation)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.closures().get().created_by, agent)
        # Le professeur est l'auteur : il n'est pas prévenu de ses propres annulations.
        self.assertEqual(OutboundEmail.objects.filter(kind="teacher_event").count(), 0)
        self.assertEqual(OutboundEmail.objects.filter(kind="family_cancelled").count(), 2)

    def test_un_administrateur_prevenu_le_professeur(self):
        self.confirm("cancel")
        self.assertEqual(OutboundEmail.objects.filter(kind="teacher_event").count(), 2)

    def test_limitation_du_debit(self):
        with mock.patch("administration.views_availability.RATE_LIMIT", 2):
            self.assertEqual(self.preview().status_code, 200)
            self.assertEqual(self.preview().status_code, 200)
            response = self.preview()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response["Retry-After"], "600")
        self.assertEqual(self.events("availability_rate_limited").count(), 1)
        self.assertEqual(self.closures().count(), 0)


class ClosureDeleteTests(ClosureTestCase):
    def setUp(self):
        super().setUp()
        self.confirm("cancel", closure_data(reason="Concert"))
        self.closure = self.closures().get()
        self.delete_url = url("closure_delete", self.closure.pk)

    def test_la_confirmation_explique_que_les_annulations_ne_sont_pas_annulees(self):
        response = self.client.get(self.delete_url)
        self.assertEqual(response.status_code, 200)
        text = page_text(response)
        self.assertIn("ne rétablit PAS les rendez-vous", text)
        self.assertIn("les familles ne sont pas prévenues", text)
        self.assertTrue(AvailabilityException.objects.filter(pk=self.closure.pk).exists())

    def test_suppression(self):
        emails = OutboundEmail.objects.count()
        response = self.client.post(self.delete_url)
        self.assertRedirects(response, main_url(self.teacher), fetch_redirect_response=False)
        self.assertFalse(AvailabilityException.objects.filter(pk=self.closure.pk).exists())
        self.assertIn("Période rouverte", flash_text(response))
        self.assertIn("ne sont pas rétablis", flash_text(response))
        self.assertEqual(self.events("availability_closure_deleted").get().detail["closure"], self.closure.pk)
        self.assertEqual(OutboundEmail.objects.count(), emails)  # aucun e-mail n'est envoyé

    def test_les_rendez_vous_annules_ne_ressuscitent_pas_mais_les_creneaux_reviennent(self):
        self.client.post(self.delete_url)
        for booking in (self.b1, self.b2):
            booking.refresh_from_db()
            self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertEqual(len(availability.free_slots(self.teacher, self.tuesday)), 6)
