"""Modifier un rendez-vous (staff:booking_edit) : champs, coordonnées, droits, conflits (EF-13)."""

from core.models import Booking, BookingEvent, Instrument, OutboundEmail, StaffUser
from core.services.booking import Actor, BookingError, update_booking
from core.tests.factories import make_user
from staff.tests.helpers import FAMILY_EMAIL, FAMILY_PHONE, ActionTestCase, version_of

NEW_VALUES = {
    "student_last_name": "Durand",
    "student_first_name": "Camille",
    "instrument": "Piano",
}


class EditFormTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(instrument="Violon", class_name="Cycle 1")  # ancienne valeur de classe

    def get(self, user, booking=None):
        self.login(user)
        return self.client.get(self.url("staff:booking_edit", (booking or self.b).pk))

    def test_formulaire_rempli_avec_les_valeurs_actuelles(self):
        response = self.get(self.admin)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Martin"')
        self.assertContains(response, 'value="Léa"')
        self.assertContains(response, 'value="Violon"')
        self.assertEqual(version_of(response), self.b.version)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_champs_de_coordonnees_pour_un_agent_habilite(self):
        for user in (self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla):
            response = self.get(user)
            self.assertContains(response, 'name="email"', msg_prefix=user.role)
            self.assertContains(response, 'name="phone"')
            self.assertContains(response, FAMILY_EMAIL)

    def test_pas_de_champ_de_coordonnees_sans_habilitation(self):
        manager = make_user(StaffUser.Role.MANAGER, contacts="none")
        for user in (manager,):
            response = self.get(user)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'name="email"')
            self.assertNotContains(response, 'name="phone"')
            self.assertNotContains(response, FAMILY_EMAIL)
            self.assertNotContains(response, FAMILY_PHONE)
            self.assertContains(response, "droit de voir les coordonnées des familles")

    def test_habilitation_toutes_les_coordonnees_mais_sans_droit_de_gerer(self):
        response = self.get(self.reader_contacts)
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, FAMILY_EMAIL, status_code=403)

    def test_libelles_et_champs_obligatoires(self):
        response = self.get(self.admin)
        for label in ("Nom de l&#x27;élève", "Prénom de l&#x27;élève", "Instrument", "E-mail de contact", "Téléphone"):
            self.assertContains(response, label)
        self.assertContains(response, "(obligatoire)")
        self.assertContains(response, "(facultatif)")

    def test_la_classe_n_est_plus_demandee(self):
        response = self.get(self.admin)
        self.assertNotContains(response, 'name="class_name"')
        self.assertNotContains(response, "Classe")
        self.assertNotContains(response, "Cycle 1")

    def test_instrument_hors_liste_garde_tel_quel(self):
        # Ancien rendez-vous saisi librement (« ocarina ») : il reste proposé, marqué, et déjà choisi.
        Instrument.objects.create(name="Piano", position=1)
        Instrument.objects.create(name="Violon", position=2)
        old = self.future_booking(self.alice, instrument="ocarina", hour=16)
        response = self.get(self.admin, old)
        self.assertContains(response, '<select name="instrument"')
        self.assertContains(response, '<option value="ocarina" selected>ocarina (hors liste)</option>', html=True)
        self.assertContains(response, '<option value="Piano">Piano</option>', html=True)


class EditPostTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(instrument="Violon", class_name="Cycle 1")  # ancienne valeur de classe

    def test_modification_des_informations_de_l_eleve(self):
        self.login(self.prof_alice)
        response = self.post("staff:booking_edit", self.b, email=FAMILY_EMAIL, phone=FAMILY_PHONE, **NEW_VALUES)
        self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        b = self.refresh(self.b)
        self.assertEqual((b.student_last_name, b.student_first_name, b.instrument), tuple(NEW_VALUES.values()))
        self.assertEqual(b.class_name, "Cycle 1")  # l'ancienne classe n'est ni modifiée ni effacée
        self.assertEqual(b.version, 2)
        event = b.events.get(action=BookingEvent.Action.UPDATED)
        self.assertEqual(event.actor, self.prof_alice)
        self.assertEqual(event.actor_type, BookingEvent.ActorType.STAFF)
        self.assertEqual(event.changes["student_last_name"], ["Martin", "Durand"])
        self.assertIn("Les modifications ont été enregistrées.", self.messages_of(response)[0])

    def test_retour_a_l_adresse_next_valide(self):
        self.login(self.admin)
        next_url = "/gestion/agenda?semaine=2035-03-05&prof="
        response = self.post("staff:booking_edit", self.b, email=FAMILY_EMAIL, next=next_url, **NEW_VALUES)
        self.assertRedirects(response, next_url, fetch_redirect_response=False)

    def test_correction_de_l_adresse_prevenir_la_famille(self):
        self.login(self.admin)
        values = dict(NEW_VALUES, email="Nouvelle@Example.invalid", phone="")
        response = self.post("staff:booking_edit", self.b, **values)
        b = self.refresh(self.b)
        self.assertEqual(b.email, "nouvelle@example.invalid")
        self.assertEqual(b.phone, "")
        self.assertIn("nouvelle confirmation", self.messages_of(response)[0])
        mail = OutboundEmail.objects.get(booking=b, kind="family_confirmation")
        self.assertEqual(mail.to_address, "nouvelle@example.invalid")

    def test_sans_changement_rien_n_est_enregistre(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post(
            "staff:booking_edit",
            self.b,
            student_last_name="Martin",
            student_first_name="Léa",
            instrument="Violon",
            email=FAMILY_EMAIL,
            phone=FAMILY_PHONE,
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("Aucune modification", self.messages_of(response)[0])
        self.assertUnchanged(self.b, before)

    def test_sans_habilitation_les_coordonnees_envoyees_sont_ignorees(self):
        manager = make_user(StaffUser.Role.MANAGER, contacts="none")
        self.login(manager)
        response = self.post(
            "staff:booking_edit", self.b, email="pirate@example.invalid", phone="0699999999", **NEW_VALUES
        )
        self.assertEqual(response.status_code, 302)
        b = self.refresh(self.b)
        self.assertEqual((b.email, b.phone), (FAMILY_EMAIL, FAMILY_PHONE))
        self.assertEqual(b.student_last_name, "Durand")
        self.assertFalse(OutboundEmail.objects.filter(booking=b, to_address="pirate@example.invalid").exists())

    def test_donnees_invalides_reaffichees_avec_les_erreurs(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post(
            "staff:booking_edit",
            self.b,
            student_last_name="",
            student_first_name="Camille",
            instrument="Piano",
            email="pas-un-mail",
            phone="abc",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="error-summary"')
        self.assertContains(response, "Indiquez le nom de l&#x27;élève.")
        self.assertContains(response, "Saisissez une adresse e-mail valide")
        self.assertContains(response, "numéro de téléphone valide")
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'aria-describedby="id_student_last_name_error"')
        self.assertContains(response, 'value="Camille"')  # la saisie est conservée
        self.assertUnchanged(self.b, before)

    def test_texte_commencant_par_un_signe_de_formule_refuse(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        values = dict(NEW_VALUES, student_last_name="=SOMME(A1)", email=FAMILY_EMAIL)
        response = self.post("staff:booking_edit", self.b, **values)
        self.assertEqual(response.status_code, 200)
        self.assertUnchanged(self.b, before)

    def test_champ_trop_long_refuse(self):
        self.login(self.admin)
        before = self.snapshot(self.b)
        response = self.post(
            "staff:booking_edit", self.b, **dict(NEW_VALUES, student_last_name="x" * 121, email=FAMILY_EMAIL)
        )
        self.assertEqual(response.status_code, 200)
        self.assertUnchanged(self.b, before)

    def test_rendez_vous_annule_non_modifiable(self):
        cancelled = self.future_booking(self.bruno, status=Booking.Status.CANCELLED)
        self.login(self.admin)
        before = self.snapshot(cancelled)
        response = self.client.get(self.url("staff:booking_edit", cancelled.pk))
        self.assertRedirects(response, self.detail_url(cancelled), fetch_redirect_response=False)
        response = self.post("staff:booking_edit", cancelled, email=FAMILY_EMAIL, **NEW_VALUES)
        self.assertRedirects(response, self.detail_url(cancelled), fetch_redirect_response=False)
        self.assertUnchanged(cancelled, before)


class EditConflictTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking()
        self.login(self.admin)

    def test_modification_concurrente_detectee_sans_ecrasement(self):
        page = self.client.get(self.url("staff:booking_edit", self.b.pk))
        shown_version = version_of(page)
        # Entre-temps, un collègue corrige l'instrument.
        update_booking(
            booking_id=self.b.pk,
            expected_version=shown_version,
            actor=Actor.staff(self.manager),
            changes={"instrument": "Alto"},
            allow_contacts=True,
        )
        before = self.snapshot(self.b)
        response = self.client.post(
            self.url("staff:booking_edit", self.b.pk),
            dict(NEW_VALUES, email=FAMILY_EMAIL, phone=FAMILY_PHONE, version=shown_version),
        )
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "modifié entre-temps", status_code=409)
        self.assertContains(response, 'value="Durand"', status_code=409)  # la saisie reste à l'écran
        self.assertEqual(version_of(response), shown_version)  # la version périmée n'est pas « rafraîchie »
        self.assertUnchanged(self.b, before)
        self.assertEqual(self.refresh(self.b).instrument, "Alto")

    def test_version_absente_ou_invalide(self):
        before = self.snapshot(self.b)
        for version in ("", "abc", "0", "-3"):
            response = self.client.post(
                self.url("staff:booking_edit", self.b.pk), dict(NEW_VALUES, email=FAMILY_EMAIL, version=version)
            )
            self.assertRedirects(response, self.detail_url(self.b), fetch_redirect_response=False)
        self.assertUnchanged(self.b, before)

    def test_double_envoi_du_meme_formulaire(self):
        data = dict(NEW_VALUES, email=FAMILY_EMAIL, phone=FAMILY_PHONE, version=self.b.version)
        first = self.client.post(self.url("staff:booking_edit", self.b.pk), data)
        second = self.client.post(self.url("staff:booking_edit", self.b.pk), data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(self.refresh(self.b).version, 2)


class EditRightsTests(ActionTestCase):
    def setUp(self):
        super().setUp()
        self.b = self.future_booking(self.alice)
        self.before = self.snapshot(self.b)

    def try_edit(self, user):
        self.login(user)
        get = self.client.get(self.url("staff:booking_edit", self.b.pk))
        post = self.post("staff:booking_edit", self.b, email=FAMILY_EMAIL, **NEW_VALUES)
        return get, post

    def test_sans_droit_de_gerer_403_et_rien_ne_change(self):
        for user in (self.reader, self.reader_contacts, self.reader_alice, self.prof_bruno):
            get, post = self.try_edit(user)
            self.assertRefused(get)
            self.assertRefused(post)
            self.assertContains(post, "Lecture seule", status_code=403)
            self.assertNotContains(post, FAMILY_EMAIL, status_code=403)
            self.assertUnchanged(self.b, self.before)

    def test_hors_perimetre_404_et_rien_ne_change(self):
        for user in (self.manager_alice,):
            bruno_booking = self.future_booking(self.bruno)
            before = self.snapshot(bruno_booking)
            self.login(user)
            self.assertEqual(self.client.get(self.url("staff:booking_edit", bruno_booking.pk)).status_code, 404)
            post = self.post("staff:booking_edit", bruno_booking, email=FAMILY_EMAIL, **NEW_VALUES)
            self.assertEqual(post.status_code, 404)
            self.assertUnchanged(bruno_booking, before)

    def test_agents_autorises(self):
        for number, user in enumerate((self.admin, self.manager, self.manager_alice, self.prof_alice, self.prof_carla)):
            booking = self.future_booking(self.alice, weeks_ahead=number + 2)
            self.login(user)
            response = self.post("staff:booking_edit", booking, email=FAMILY_EMAIL, **NEW_VALUES)
            self.assertEqual(response.status_code, 302, user.role)
            self.assertEqual(self.refresh(booking).student_last_name, "Durand")

    def test_professeur_ne_modifie_pas_le_rendez_vous_d_un_collegue(self):
        bruno_booking = self.future_booking(self.bruno)
        before = self.snapshot(bruno_booking)
        self.login(self.prof_alice)
        response = self.post("staff:booking_edit", bruno_booking, email=FAMILY_EMAIL, **NEW_VALUES)
        self.assertRefused(response)
        self.assertUnchanged(bruno_booking, before)

    def test_refus_journalise(self):
        from core.models import SecurityEvent

        self.login(self.reader)
        self.post("staff:booking_edit", self.b, email=FAMILY_EMAIL, **NEW_VALUES)
        event = SecurityEvent.objects.filter(kind="staff_action_refused").first()
        self.assertIsNotNone(event)
        self.assertEqual(event.user, self.reader)
        self.assertEqual(event.detail["booking"], self.b.pk)
        self.assertNotIn(FAMILY_EMAIL, str(event.detail))

    def test_modification_journalisee(self):
        from core.models import SecurityEvent

        self.login(self.admin)
        self.post("staff:booking_edit", self.b, email=FAMILY_EMAIL, **NEW_VALUES)
        event = SecurityEvent.objects.get(kind="staff_booking_updated")
        self.assertEqual(event.detail["booking"], self.b.pk)
        self.assertNotIn("Durand", str(event.detail))  # pas de donnée personnelle dans le journal


class EditInstrumentAndClassTests(ActionTestCase):
    """La classe n'est plus modifiable ; un instrument hors de la liste reste modifiable sans être changé."""

    def setUp(self):
        super().setUp()
        Instrument.objects.create(name="Piano", position=1)
        Instrument.objects.create(name="Violon", position=2)
        self.login(self.admin)

    def test_la_classe_n_est_plus_modifiable_par_le_service(self):
        b = self.future_booking(class_name="Cycle 1")
        with self.assertRaises(BookingError):
            update_booking(
                booking_id=b.pk,
                expected_version=b.version,
                actor=Actor.staff(self.admin),
                changes={"class_name": "Cycle 3"},
                allow_contacts=True,
            )
        self.assertEqual(self.refresh(b).class_name, "Cycle 1")

    def test_une_classe_envoyee_par_le_formulaire_est_ignoree(self):
        b = self.future_booking(class_name="Cycle 1")
        values = dict(NEW_VALUES, class_name="Cycle 3", email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        response = self.post("staff:booking_edit", b, **values)
        self.assertEqual(response.status_code, 302)
        b = self.refresh(b)
        self.assertEqual((b.student_last_name, b.class_name), ("Durand", "Cycle 1"))
        self.assertNotIn("class_name", b.events.get(action=BookingEvent.Action.UPDATED).changes)

    def test_corriger_le_nom_sans_changer_un_instrument_hors_liste(self):
        b = self.future_booking(instrument="ocarina")
        values = dict(NEW_VALUES, instrument="ocarina", email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        response = self.post("staff:booking_edit", b, **values)
        self.assertRedirects(response, self.detail_url(b), fetch_redirect_response=False)
        b = self.refresh(b)
        self.assertEqual((b.student_last_name, b.instrument), ("Durand", "ocarina"))
        changes = b.events.get(action=BookingEvent.Action.UPDATED).changes
        self.assertEqual(set(changes), {"student_last_name", "student_first_name"})  # l'instrument n'a pas bougé

    def test_un_instrument_hors_liste_ne_s_invente_pas(self):
        # Seule la valeur actuelle du rendez-vous est acceptée en plus de la liste : pas un autre texte libre.
        b = self.future_booking(instrument="ocarina")
        before = self.snapshot(b)
        values = dict(NEW_VALUES, instrument="Guitare", email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        response = self.post("staff:booking_edit", b, **values)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez une valeur dans la liste proposée.")
        self.assertUnchanged(b, before)

    def test_passer_d_un_instrument_hors_liste_a_un_instrument_de_la_liste(self):
        b = self.future_booking(instrument="ocarina")
        values = dict(NEW_VALUES, instrument="Violon", email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        self.post("staff:booking_edit", b, **values)
        self.assertEqual(self.refresh(b).instrument, "Violon")
        # L'ancienne valeur n'est plus proposée ensuite : elle n'est ni dans la liste ni sur le rendez-vous.
        self.assertNotContains(self.client.get(self.url("staff:booking_edit", b.pk)), "ocarina")

    def test_instrument_de_la_liste_ecrit_autrement_n_est_pas_hors_liste(self):
        # « piano » saisi librement avant la liste, « Piano » dans la liste : même instrument. Une seule option, à sa
        # place dans la liste, déjà choisie, sans la mention « (hors liste) ».
        b = self.future_booking(instrument="piano")
        response = self.client.get(self.url("staff:booking_edit", b.pk))
        self.assertNotContains(response, "hors liste")
        self.assertContains(response, '<option value="piano" selected>piano</option>', html=True)
        self.assertNotContains(response, '<option value="Piano">', html=False)
        options = response.context["form"].fields["instrument"].choices
        self.assertEqual(options, [("", "Choisir un instrument"), ("piano", "piano"), ("Violon", "Violon")])

    def test_corriger_le_nom_garde_l_instrument_ecrit_autrement_tel_quel(self):
        b = self.future_booking(instrument="piano")
        values = dict(NEW_VALUES, instrument="piano", email=FAMILY_EMAIL, phone=FAMILY_PHONE)
        response = self.post("staff:booking_edit", b, **values)
        self.assertRedirects(response, self.detail_url(b), fetch_redirect_response=False)
        b = self.refresh(b)
        self.assertEqual((b.student_last_name, b.instrument), ("Durand", "piano"))
        changes = b.events.get(action=BookingEvent.Action.UPDATED).changes
        self.assertNotIn("instrument", changes)  # l'instrument enregistré n'est pas réécrit

    def test_instrument_supprime_puis_rajoute_avec_une_autre_casse(self):
        # « Violoncelle » supprimé alors qu'il était utilisé, puis rajouté en tapant « violoncelle ».
        Instrument.objects.create(name="violoncelle", position=3)
        b = self.future_booking(instrument="Violoncelle")
        response = self.client.get(self.url("staff:booking_edit", b.pk))
        self.assertNotContains(response, "hors liste")
        self.assertContains(response, '<option value="Violoncelle" selected>Violoncelle</option>', html=True)
        self.assertEqual(response.content.decode().lower().count('value="violoncelle"'), 1)

    def test_accents_et_espaces_comptent_comme_le_meme_instrument(self):
        Instrument.objects.create(name="Flûte traversière", position=3)
        b = self.future_booking(instrument="flute  traversiere")
        response = self.client.get(self.url("staff:booking_edit", b.pk))
        self.assertNotContains(response, "hors liste")
        self.assertNotContains(response, "Flûte traversière")
        options = [value for value, _label in response.context["form"].fields["instrument"].choices]
        self.assertEqual(options, ["", "Piano", "Violon", "flute  traversiere"])

    def test_un_instrument_desactive_ecrit_autrement_reste_hors_liste(self):
        # Seules les valeurs proposées comptent : « cor » face à « Cor » désactivé est bien hors de la liste.
        Instrument.objects.create(name="Cor", position=3, active=False)
        b = self.future_booking(instrument="cor")
        response = self.client.get(self.url("staff:booking_edit", b.pk))
        self.assertContains(response, '<option value="cor" selected>cor (hors liste)</option>', html=True)
