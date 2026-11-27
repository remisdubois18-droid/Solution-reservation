"""Choix du créneau compréhensible et boutons fidèles au résultat (audit du 27 novembre 2026, points 1 et 2).

Point 1 : une même journée pouvait afficher « Uniquement les créneaux disponibles », annoncer deux créneaux et
présenter trois horaires (le troisième déjà réservé, accessible à un élève prioritaire). Désormais la case du jour, la
liste des horaires et la phrase lue par les lecteurs d'écran comptent la même chose, en deux groupes quand il le faut
(« 2 créneaux libres », « 1 créneau déjà réservé, accessible aux élèves qui préparent un examen »), avec le motif réglé
par le conservatoire ; un jour sans créneau libre le dit d'abord, et propose un jour (ou une semaine) libre.

Point 2 : le bouton du formulaire annonce l'étape réelle (« Confirmer la réservation » quand la réservation est
enregistrée tout de suite, « Recevoir le lien de confirmation » quand la confirmation par e-mail est exigée) ; les pages
de résultat disent ce qui est vrai : enregistrée, à confirmer avant l'échéance, ou demande prioritaire dont la place
n'est pas encore attribuée ; un e-mail encore dans la file d'envoi n'est jamais annoncé comme envoyé.

Heure figée dans chaque test (core.timeutils.now) : le lundi de la semaine des créneaux, à 9 h.
"""

import datetime as dt
import re
from html import unescape
from unittest import mock

from core import timeutils
from core.models import AvailabilityException, Booking, OutboundEmail
from core.services import confirmation, priority
from core.services.booking import StudentInput, create_booking
from core.tests.factories import make_teacher
from public import views as public_views
from public.tests.helpers import PublicTestCase


def text_of(response):
    """Texte de la page, balises retirées, espaces réduites (ce que lit la famille, lecteurs d'écran compris)."""
    html = response.content.decode("utf-8")
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).replace(" ", " ").strip()


def text_of_fragment(html, start, end):
    """Texte d'un morceau de page, de `start` à la première occurrence de `end` qui suit."""
    begin = html.index(start)
    fragment = html[begin : html.index(end, begin)]
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", fragment))).replace(" ", " ").strip()


def day_sentences(response):
    """Phrase lue par les lecteurs d'écran pour chaque jour de la bande, dans l'ordre."""
    html = response.content.decode("utf-8")
    strip = html[html.index('class="week-strip"') : html.index("</ul>", html.index('class="week-strip"'))]
    return [unescape(text).replace(" ", " ") for text in re.findall(r'<span class="sr-only">([^<]*)</span>', strip)]


class FrozenTimeMixin:
    """Heure figée au lundi de la semaine des créneaux de test (9 h, heure de Paris)."""

    def freeze(self):
        monday = timeutils.to_local(self.tuesday).date() - dt.timedelta(days=1)
        self.now = timeutils.aware(monday, dt.time(9, 0))
        patcher = mock.patch.object(timeutils, "now", return_value=self.now)
        patcher.start()
        self.addCleanup(patcher.stop)


class DayGroupsTests(FrozenTimeMixin, PublicTestCase):
    """Mardi : 6 créneaux libres. Mercredi : ouverture prioritaire de 10 h à 11 h (2 créneaux). Jeudi : ouverture
    prioritaire de 10 h à 10 h 30 (1 créneau)."""

    def setUp(self):
        super().setUp()
        self.freeze()
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.thursday = self.tuesday + dt.timedelta(days=2)
        self.prio = self.wednesday.replace(hour=10)
        self.prio_thursday = self.thursday.replace(hour=10)
        self.openings = [
            self.open_priority(self.prio, self.prio + dt.timedelta(hours=1)),
            self.open_priority(self.prio_thursday, self.prio_thursday + dt.timedelta(minutes=30)),
        ]

    def open_priority(self, start, end, teacher=None, reason=""):
        return AvailabilityException.objects.create(
            teacher=teacher or self.teacher,
            kind="open",
            starts_at=start,
            ends_at=end,
            priority=True,
            priority_reason=reason,
            replace_hours=48,
        )

    def book_no(self, starts_at, email, teacher=None):
        booking, _ = create_booking(
            teacher_id=(teacher or self.teacher).pk,
            starts_at=starts_at,
            student=StudentInput("Martin", "Léa", email, "Violon"),
            priority_answer="no",
        )
        return booking

    def page(self, day=None, week=None, teacher=None):
        query = {"semaine": (week or self.tuesday).date().isoformat()}
        if day is not None:
            query["jour"] = day.date().isoformat()
        return self.client.get(self.url(f"/professeur/{(teacher or self.teacher).pk}/"), query)

    def slot_links(self, response):
        html = response.content.decode("utf-8")
        section = html[html.index('id="creneaux"') : html.index('class="date-jump"')]
        return {
            "free": len(re.findall(r'class="slot-button(?: slot-priority)?" href=', section)),
            "reserved": len(re.findall(r'class="slot-button slot-replaceable"', section)),
        }

    # --- Compteurs : tout libre, mixte, seulement « Déjà réservé », rien -------------------------------------------

    def test_jour_tout_libre(self):
        response = self.page(self.tuesday)
        text = text_of(response)
        self.assertIn("6 créneaux libres · 30 min", text)
        self.assertIn("Uniquement les créneaux libres", text)
        self.assertNotIn("slot-group-title", response.content.decode())
        self.assertNotIn("déjà réservé", text)
        self.assertIn(f"{timeutils.format_day(self.tuesday.date(), with_year=False)}, 6 créneaux libres", text)
        self.assertEqual(self.slot_links(response), {"free": 6, "reserved": 0})

    def test_jour_mixte_deux_groupes_coherents(self):
        self.book_no(self.prio, "non@example.invalid")
        response = self.page(self.wednesday)
        text = text_of(response)
        # Case du jour : 1 créneau libre, puis l'étoile et 1 créneau déjà réservé.
        html = response.content.decode()
        selected = html[html.index('aria-current="true"') :]
        selected = selected[: selected.index("</a>")]
        self.assertIn('<span class="count-number">1</span>', selected)
        self.assertIn('<span class="reserved-number">1</span>', selected)
        # Phrase lue, titres des groupes et horaires présentés disent la même chose.
        sentence = "1 créneau libre, 1 créneau déjà réservé, accessible aux élèves qui préparent un examen"
        self.assertIn(f"{timeutils.format_day(self.wednesday.date(), with_year=False)}, {sentence}", text)
        self.assertIn('<h4 class="slot-group-title">1 créneau libre</h4>', html)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text)
        self.assertEqual(self.slot_links(response), {"free": 1, "reserved": 1})
        # Plus de « Uniquement les créneaux… » au-dessus d'un créneau déjà réservé, ni de nombre trompeur.
        self.assertNotIn("Uniquement les créneaux", text)
        self.assertIn('<span class="duration-pill">30 min</span>', html)
        self.assertIn("Possible seulement si l'élève prépare un examen", text)
        # Légende sous la semaine, avec le même public.
        self.assertIn("après l'étoile , le nombre de créneaux déjà réservés, accessibles aux élèves qui préparent", text)

    def test_jour_sans_creneau_libre_mais_un_prioritaire_possible(self):
        self.book_no(self.prio_thursday, "non@example.invalid")
        response = self.page(self.thursday)
        html, text = response.content.decode(), text_of(response)
        sentence = "aucun créneau libre, 1 créneau déjà réservé, accessible aux élèves qui préparent un examen"
        self.assertIn(f"{timeutils.format_day(self.thursday.date(), with_year=False)}, {sentence}", text)
        # La case garde « – » pour les créneaux libres, et l'étoile avec 1.
        selected = html[html.index('aria-current="true"') :]
        selected = selected[: selected.index("</a>")]
        self.assertIn('<span class="day-count" aria-hidden="true">&ndash;</span>', selected)
        self.assertIn('<span class="reserved-number">1</span>', selected)
        # La page le dit d'abord, propose le jour libre le plus proche, puis le groupe « Déjà réservé ».
        self.assertIn('<h4 class="slot-group-title">Aucun créneau libre ce jour-là</h4>', html)
        wednesday = timeutils.format_day(self.wednesday.date(), with_year=False)
        self.assertIn(f"Voir le {wednesday} : 2 créneaux libres", text)
        self.assertIn(f"jour={self.wednesday.date().isoformat()}", html)
        self.assertEqual(self.slot_links(response), {"free": 0, "reserved": 1})
        self.assertNotIn("Uniquement les créneaux", text)

    def test_jour_par_defaut_un_jour_qui_a_des_creneaux_libres(self):
        """Sans jour choisi, la page s'ouvre sur un jour qui a des créneaux libres, pas sur un jour « Déjà réservé »."""
        # Mercredi : un créneau « Déjà réservé » seulement ; jeudi : des créneaux libres.
        teacher = make_teacher("Nina Lambert", duration=30, windows=((3, "14:00", "15:00"),))
        self.open_priority(self.prio, self.prio + dt.timedelta(minutes=30), teacher=teacher)
        self.book_no(self.prio, "non@example.invalid", teacher=teacher)
        response = self.page(teacher=teacher)
        self.assertEqual(response.context["days"][2]["replaceable"], 1)
        self.assertEqual(response.context["selected_day"], self.thursday.date())

    def test_semaine_sans_creneau_libre_garde_le_raccourci_vers_la_semaine_suivante(self):
        """Seulement des créneaux « Déjà réservé » cette semaine : raccourci vers la prochaine semaine LIBRE."""
        teacher = make_teacher("Nina Lambert", duration=30, windows=())
        self.open_priority(self.prio, self.prio + dt.timedelta(minutes=30), teacher=teacher)
        self.book_no(self.prio, "non@example.invalid", teacher=teacher)
        later = self.tuesday + dt.timedelta(days=14)
        AvailabilityException.objects.create(
            teacher=teacher, kind="open", starts_at=later.replace(hour=9), ends_at=later.replace(hour=10)
        )
        response = self.page(teacher=teacher)
        text = text_of(response)
        self.assertEqual(response.context["selected_day"], self.wednesday.date())
        self.assertIn("Aucun créneau libre cette semaine.", text)
        label = response.context["next_week"]["label"]
        monday = timeutils.monday_of(later.date()).isoformat()
        self.assertEqual(response.context["next_week"]["url"].split("semaine=")[1], monday)
        self.assertIn(f"Voir la semaine du {label}", text)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text)

    def test_semaine_sans_creneau_libre_ni_semaine_libre_apres_donne_le_contact(self):
        """Seulement des créneaux « Déjà réservé », et plus aucun créneau libre jusqu'à la fin des réservations : la
        page donne les coordonnées du conservatoire (comme une semaine sans aucun créneau) et ne redit pas « Aucun
        créneau libre » juste après l'avoir dit pour la semaine."""
        self.site.contact_phone = "04 70 00 00 00"
        self.site.contact_email = "accueil@conservatoire.invalid"
        self.site.save()
        teacher = make_teacher("Nina Lambert", duration=30, windows=())
        self.open_priority(self.prio, self.prio + dt.timedelta(minutes=30), teacher=teacher)
        self.book_no(self.prio, "non@example.invalid", teacher=teacher)
        response = self.page(teacher=teacher)
        self.assertIsNone(response.context["next_week"])
        html, text = response.content.decode(), text_of(response)
        notice = text_of_fragment(html, 'class="inline-notice week-full-notice"', "</div>\n")
        self.assertIn("Aucun créneau libre cette semaine.", notice)
        self.assertIn("Pour organiser votre rendez-vous, contactez le conservatoire : Téléphone : 04 70 00 00 00", text)
        self.assertIn('href="tel:0470000000"', html)
        self.assertIn('href="mailto:accueil@conservatoire.invalid"', html)
        self.assertEqual(text.count("Aucun créneau libre"), 1, text)
        self.assertNotIn("slot-group-empty", html)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text)
        # Sans aucune coordonnée renseignée : la phrase qui ne promet rien, jamais de lien vide.
        self.site.contact_phone = self.site.contact_email = ""
        self.site.save()
        text = text_of(self.page(teacher=teacher))
        self.assertIn("Pour organiser votre rendez-vous, adressez-vous directement au conservatoire.", text)

    def test_semaine_sans_aucun_creneau_garde_le_raccourci(self):
        """Semaine sans aucun créneau (ni libre, ni « Déjà réservé ») : raccourci vers la prochaine semaine libre."""
        teacher = make_teacher("Sans Horaire", windows=())
        later = self.tuesday + dt.timedelta(days=7 * 5)
        AvailabilityException.objects.create(
            teacher=teacher, kind="open", starts_at=later.replace(hour=9), ends_at=later.replace(hour=10)
        )
        response = self.page(week=self.tuesday + dt.timedelta(days=7 * 3), teacher=teacher)
        text = text_of(response)
        self.assertIn("Aucun créneau disponible cette semaine", text)
        monday = timeutils.monday_of(later.date())
        self.assertEqual(response.context["next_week"]["url"].split("semaine=")[1], monday.isoformat())
        label = response.context["next_week"]["label"]
        self.assertIn(f"Le prochain créneau libre avec Sans Horaire se trouve la semaine du {label}.", text)
        self.assertIn(f"Voir la semaine du {label}", text)
        self.assertNotIn("contactez le conservatoire", text)
        self.assertNotIn("adressez-vous directement au conservatoire", text)

    # --- Motif réglé par le conservatoire ---------------------------------------------------------------------------

    def test_motif_configure_repris_partout(self):
        for opening in self.openings:
            opening.priority_reason = "élèves en fin de cycle"
            opening.save()
        self.book_no(self.prio, "non@example.invalid")
        text = text_of(self.page(self.wednesday))
        self.assertIn("1 créneau déjà réservé, accessible aux élèves en fin de cycle", text)
        self.assertIn("Possible seulement si l'élève fait partie des élèves en fin de cycle", text)
        self.assertIn("accessibles aux élèves en fin de cycle.", text)  # légende de la semaine
        self.assertIn("déjà réservé, accessible aux élèves en fin de cycle", text)  # horaire, lecteurs d'écran
        self.assertNotIn("préparent un examen", text)

    def test_motifs_differents_dans_la_semaine(self):
        self.openings[1].priority_reason = "élèves en fin de cycle"
        self.openings[1].save()
        self.book_no(self.prio, "non@example.invalid")
        self.book_no(self.prio_thursday, "non2@example.invalid")
        response = self.page(self.wednesday)
        self.assertEqual(response.context["week_audience"], priority.MIXED_AUDIENCE)
        text = text_of(response)
        self.assertIn("accessibles aux élèves prioritaires.", text)
        # Chaque jour garde le motif de ses propres créneaux.
        self.assertIn("1 créneau déjà réservé, accessible aux élèves qui préparent un examen", text)
        self.assertIn("1 créneau déjà réservé, accessible aux élèves en fin de cycle", text)

    def test_phrase_lue_coherente_avec_les_horaires_de_chaque_jour(self):
        """Pour chaque jour proposé, la phrase lue compte exactement les horaires que la page présente."""
        self.book_no(self.prio, "non@example.invalid")
        self.book_no(self.prio_thursday, "non2@example.invalid")
        for day in (self.tuesday, self.wednesday, self.thursday):
            response = self.page(day)
            links = self.slot_links(response)
            index = (day.date() - timeutils.monday_of(day.date())).days
            sentence = day_sentences(response)[index]
            expected = priority.day_counts_text(
                links["free"], links["reserved"], "élèves qui préparent un examen"
            )
            self.assertTrue(sentence.endswith(expected), (sentence, expected))


class DayGroupsEmbedTests(DayGroupsTests):
    base = "/integre"


class PriorityTextTests(PublicTestCase):
    def test_libelles(self):
        self.assertEqual(priority.free_count_label(0), "aucun créneau libre")
        self.assertEqual(priority.free_count_label(2), "2 créneaux libres")
        self.assertEqual(
            priority.reserved_count_label(2, "élèves qui préparent un examen"),
            "2 créneaux déjà réservés, accessibles aux élèves qui préparent un examen",
        )
        self.assertEqual(priority.only_if(priority.DEFAULT_REASON), "si l'élève prépare un examen")
        self.assertEqual(priority.only_if("élèves en fin de cycle"), "si l'élève fait partie des élèves en fin de cycle")
        self.assertEqual(priority.only_if(priority.MIXED_AUDIENCE), "si l'élève est prioritaire")

    def test_delai(self):
        self.assertEqual(public_views.delay_label(30), "30 minutes")
        self.assertEqual(public_views.delay_label(60), "1 heure")
        self.assertEqual(public_views.delay_label(90), "1 heure et 30 minutes")
        self.assertEqual(public_views.delay_label(1440), "24 heures")
        self.assertEqual(public_views.delay_label(61), "1 heure et 1 minute")


# ---------------------------------------------------------------------------
# Point 2 : boutons et pages de résultat
# ---------------------------------------------------------------------------


class ButtonAndResultTests(FrozenTimeMixin, PublicTestCase):
    def setUp(self):
        super().setUp()
        self.freeze()

    def require_confirmation(self, minutes=30):
        self.site.require_email_confirmation = True
        self.site.confirmation_minutes = minutes
        self.site.save()

    def result_page(self, response):
        self.assertEqual(response.status_code, 302)
        return self.client.get(response["Location"])

    def test_bouton_reservation_immediate(self):
        response = self.client.get(self.booking_url(self.slot()))
        text = text_of(response)
        self.assertIn("Confirmer la réservation", text)
        self.assertNotIn("Recevoir le lien de confirmation", text)
        self.assertNotIn("Encore une étape", text)

    def test_bouton_confirmation_par_email(self):
        self.require_confirmation(minutes=60)
        response = self.client.get(self.booking_url(self.slot()))
        html, text = response.content.decode(), text_of(response)
        self.assertIn("Recevoir le lien de confirmation", text)
        self.assertNotIn("Confirmer la réservation", text)
        # AVANT l'envoi : ce qui se passera, et en combien de temps ; la note est reliée au bouton.
        self.assertIn("Vous recevrez ensuite un e-mail pour confirmer la réservation.", text)
        self.assertIn("La réservation ne sera définitive qu'une fois confirmée depuis ce lien, dans un délai de 1 heure", text)
        self.assertRegex(html, r'<button class="button" type="submit" aria-describedby="email-step-note">')
        self.assertIn('id="email-step-note"', html)

    def test_message_de_verification_cite_le_vrai_bouton(self):
        self.require_confirmation()
        response = self.post_booking(antirobot="faux")
        self.assertIn("appuyez de nouveau sur « Recevoir le lien de confirmation »", text_of(response))
        self.site.require_email_confirmation = False
        self.site.save()
        response = self.post_booking(antirobot="faux")
        self.assertIn("appuyez de nouveau sur « Confirmer la réservation »", text_of(response))

    def test_page_enregistree_annonce_l_adresse_sans_dire_envoye(self):
        response = self.post_booking()
        location = response["Location"]
        text = text_of(self.result_page(response))
        self.assertIn("Votre réservation est enregistrée", text)
        self.assertIn(
            "Vous allez recevoir un e-mail de confirmation avec votre lien personnel à l'adresse "
            "famille.dupont@example.invalid",
            text,
        )
        self.assertNotIn("a été envoyé", text)
        # Une fois parti (minuteur), la page le dit ; échec définitif : la page le dit aussi.
        email = OutboundEmail.objects.get(kind="family_confirmation")
        email.status = OutboundEmail.Status.SENT
        email.save()
        self.assertIn(
            "Un e-mail de confirmation avec votre lien personnel a été envoyé à famille.dupont@example.invalid",
            text_of(self.client.get(location)),
        )
        email.status = OutboundEmail.Status.FAILED
        email.save()
        self.assertIn(
            "L'e-mail de confirmation n'a pas pu être envoyé à famille.dupont@example.invalid",
            text_of(self.client.get(location)),
        )

    def test_page_a_confirmer_echeance_et_quoi_faire(self):
        self.require_confirmation()
        page = self.result_page(self.post_booking())
        booking = Booking.objects.get()
        self.assertEqual(booking.status, Booking.Status.PENDING)
        text = text_of(page)
        self.assertIn("Votre réservation reste à confirmer", text)
        self.assertNotIn("est enregistrée", text)
        self.assertIn("Le lien de confirmation va être envoyé à famille.dupont@example.invalid", text)
        self.assertNotIn("a été envoyé", text)
        deadline = booking.confirm_by
        self.assertIn(
            f"Confirmez avant le {timeutils.format_day(timeutils.to_local(deadline).date())} à "
            f"{timeutils.format_time(deadline)} : sans confirmation, la réservation sera annulée.",
            text,
        )
        self.assertIn("Vous n'avez rien reçu ?", text)
        self.assertIn("Renvoyer l'e-mail", text)
        self.assertIn("Corriger l'adresse e-mail", text)
        # Le courriel dit la même chose : à confirmer, avant la même échéance, avec le bouton de la page du lien.
        body = OutboundEmail.objects.get(kind="family_confirm_request").body_text
        self.assertIn("Elle n'est pas encore confirmée.", body)
        self.assertIn("cliquez sur « Confirmer ma réservation » avant le", body)
        self.assertIn(timeutils.format_time(deadline), body)

    def test_delai_annonce_plafonne_au_debut_du_rendez_vous(self):
        """Créneau de 14 h, formulaire ouvert à 13 h 40, délai réglé de 30 minutes : l'échéance réelle est le début du
        rendez-vous (core.services.confirmation.deadline_for). Le formulaire l'annonce, comme la page suivante."""
        self.require_confirmation(minutes=30)
        moment = self.slot().replace(hour=13, minute=40)
        start = f"{timeutils.format_day(self.slot().date())} à 14:00"
        with mock.patch.object(timeutils, "now", return_value=moment):
            text = text_of(self.client.get(self.booking_url(self.slot())))
            self.assertIn(
                f"La réservation ne sera définitive qu'une fois confirmée depuis ce lien, avant le {start} ; sans "
                "confirmation, elle est annulée.",
                text,
            )
            self.assertNotIn("dans un délai de 30 minutes", text)
            page = text_of(self.result_page(self.post_booking()))
        self.assertEqual(Booking.objects.get().confirm_by, self.slot())
        self.assertIn(f"Confirmez avant le {start} : sans confirmation, la réservation sera annulée.", page)
        # Le créneau commence à l'échéance : il n'est plus proposé à personne ensuite (page et e-mail).
        self.assertIn(f"Le créneau vous est réservé jusqu'au {start}.", page)
        self.assertNotIn("d'autres familles", page)
        body = OutboundEmail.objects.get(kind="family_confirm_request").body_text
        self.assertIn(f"avant le {start} :", body)
        self.assertIn("Sans confirmation dans ce délai, la réservation est annulée.\n", body)
        self.assertNotIn("d'autres familles", body)
        # Créneau qui commence après la fin du délai réglé (15 h) : le délai reste annoncé tel quel.
        with mock.patch.object(timeutils, "now", return_value=moment):
            text = text_of(self.client.get(self.booking_url(self.slot(15))))
        self.assertIn("confirmée depuis ce lien, dans un délai de 30 minutes ; sans confirmation, elle est annulée.", text)

    def test_page_a_confirmer_dit_jusqu_a_quand_le_creneau_est_reserve(self):
        """La note qui suit les étapes donne elle-même l'heure (« cette heure » ne renvoyait à rien de proche) et ne
        répète pas l'annulation déjà annoncée en tête de page."""
        self.require_confirmation()
        page = text_of(self.result_page(self.post_booking()))
        deadline = Booking.objects.get().confirm_by
        label = f"{timeutils.format_day(timeutils.to_local(deadline).date())} à {timeutils.format_time(deadline)}"
        self.assertIn(
            f"Le créneau vous est réservé jusqu'au {label} ; ensuite, il est proposé à d'autres familles.", page
        )
        self.assertNotIn("Jusqu'à cette heure", page)
        self.assertEqual(page.lower().count("sans confirmation, la réservation"), 1, page)

    def test_nouvel_envoi_annonce_a_venir(self):
        self.require_confirmation()
        self.assertEqual(public_views.EMAIL_QUEUED, "queued")
        from public.views_confirmation import RESEND_NOTICES

        self.assertEqual(RESEND_NOTICES["ok"][1], "Un nouvel e-mail va vous être envoyé. Il arrive en général en quelques minutes.")
        self.assertNotIn("envoyé.", RESEND_NOTICES["attendre"][1])
        self.assertIn("va partir", public_views.EMAIL_CORRECTION_NOTICES["corrigee"][1])


class ButtonAndResultEmbedTests(ButtonAndResultTests):
    base = "/integre"


class PriorityClaimTests(FrozenTimeMixin, PublicTestCase):
    """Créneau prioritaire déjà réservé avec « Non », confirmation par e-mail exigée : la réponse « Oui » crée une
    demande, la place n'est attribuée qu'à la confirmation si l'élève inscrit peut encore être remplacé."""

    def setUp(self):
        super().setUp()
        self.freeze()
        self.wednesday = self.tuesday + dt.timedelta(days=1)
        self.prio = self.wednesday.replace(hour=10)
        AvailabilityException.objects.create(
            teacher=self.teacher,
            kind="open",
            starts_at=self.prio,
            ends_at=self.prio + dt.timedelta(minutes=30),
            priority=True,
            replace_hours=48,
        )
        create_booking(
            teacher_id=self.teacher.pk,
            starts_at=self.prio,
            student=StudentInput("Martin", "Léa", "non@example.invalid", "Violon"),
            priority_answer="no",
        )
        self.site.require_email_confirmation = True
        self.site.save()

    def test_formulaire_dit_que_la_place_n_est_pas_encore_attribuee(self):
        text = text_of(self.client.get(self.booking_url(self.prio)))
        deadline = priority.deadline_text(self.prio - dt.timedelta(hours=48))
        self.assertIn(
            "Avec « Oui », la place ne vous est pas encore attribuée : elle le sera quand vous confirmerez depuis "
            f"l'e-mail, si l'élève déjà inscrit peut encore être remplacé (jusqu'au {deadline}).",
            text,
        )
        self.assertIn("Avec « Non », ce créneau ne peut pas être pris : choisissez-en un autre.", text)
        self.assertIn("Recevoir le lien de confirmation", text)

    def test_page_de_la_demande_ne_promet_pas_la_place(self):
        response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
        claim = Booking.objects.get(email="oui@example.invalid")
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        text = text_of(self.client.get(response["Location"]))
        self.assertIn("Votre demande reste à confirmer", text)
        self.assertIn("Ce créneau n'est pas encore à vous", text)
        self.assertIn("Il vous sera attribué au moment où vous confirmerez, si cet élève peut encore être remplacé", text)
        self.assertIn("sans confirmation, la demande sera annulée", text)
        for promise in ("est enregistrée", "vous est réservé", "Votre réservation reste à confirmer"):
            self.assertNotIn(promise, text)
        body = OutboundEmail.objects.get(kind="family_confirm_request", booking=claim).body_text
        self.assertIn("Il n'est pas encore à vous", body)
        self.assertNotIn("prendra sa place", body)

    def test_date_limite_de_remplacement_avant_l_echeance(self):
        """L'élève inscrit ne peut plus être remplacé avant l'échéance de confirmation : la page donne cette date."""
        moment = self.prio - dt.timedelta(hours=48, minutes=10)  # date limite de remplacement dans 10 minutes
        with mock.patch.object(timeutils, "now", return_value=moment):
            response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
            text = text_of(self.client.get(response["Location"]))
        until = self.prio - dt.timedelta(hours=48)
        self.assertIn(
            f"(possible jusqu'au {timeutils.format_day(timeutils.to_local(until).date())} à "
            f"{timeutils.format_time(until)})",
            text,
        )

    def test_demande_rouverte_apres_la_date_limite_de_remplacement(self):
        """Demande faite 10 minutes avant la date limite de remplacement, échéance de confirmation à 1 heure. Rouverte
        20 minutes plus tard (échéance pas encore atteinte), la page ne présente plus la place comme possible : la
        confirmer annulerait la demande (core.services.booking.confirm_claim, CLAIM_FAILED). Elle le dit et propose
        tout de suite un autre créneau ; un nouvel envoi de l'e-mail dit la même chose. Rien n'est changé à la
        demande elle-même."""
        self.site.confirmation_minutes = 60
        self.site.save()
        until = self.prio - dt.timedelta(hours=48)
        label = f"{timeutils.format_day(timeutils.to_local(until).date())} à {timeutils.format_time(until)}"
        with mock.patch.object(timeutils, "now", return_value=until - dt.timedelta(minutes=10)):
            response = self.post_booking(self.prio, priority_answer="yes", email="oui@example.invalid")
        location = response["Location"]
        claim = Booking.objects.get(email="oui@example.invalid")
        first = OutboundEmail.objects.get(kind="family_confirm_request", booking=claim).body_text
        self.assertIn(f"si cet élève peut encore être remplacé (possible jusqu'au {label})", first)
        later = until + dt.timedelta(minutes=10)
        self.assertLess(later, claim.confirm_by)
        with mock.patch.object(timeutils, "now", return_value=later):
            page = self.client.get(location)
            self.assertTrue(confirmation.resend_request(booking_id=claim.pk, now=later))
        text, html = text_of(page), page.content.decode()
        self.assertIn("Votre demande ne peut plus aboutir", text)
        lost = f"Ce créneau ne peut plus vous être attribué : l'élève déjà inscrit pouvait être remplacé jusqu'au {label}."
        self.assertIn(lost, text)
        self.assertIn("Votre demande sera annulée automatiquement : vous n'avez rien à confirmer.", text)
        for wrong in ("Il vous sera attribué", "Confirmez avant", "Vérifiez votre boîte e-mail", "Renvoyer l'e-mail"):
            self.assertNotIn(wrong, text)
        # Un autre créneau tout de suite : les disponibilités du professeur, informations de l'élève reprises.
        self.assertRegex(
            html,
            rf'<a class="button" href="[^"]*/professeur/{self.teacher.pk}/"[^>]*data-prefill-last-name="Dupont"[^>]*>'
            r"Choisir un autre créneau</a>",
        )
        claim.refresh_from_db()
        self.assertEqual(claim.status, Booking.Status.CLAIM)
        email = OutboundEmail.objects.filter(kind="family_confirm_request", booking=claim).latest("pk")
        self.assertTrue(email.subject.startswith("Créneau plus disponible : votre demande du "), email.subject)
        body = email.body_text
        self.assertIn(lost, body)
        self.assertIn("Pour choisir un autre créneau sans rien ressaisir, ouvrez ce lien", body)
        self.assertNotIn("Confirmer ma réservation", body)
        self.assertNotIn("Il vous sera attribué", body)

    def test_sans_confirmation_exigee_oui_prend_la_place_tout_de_suite(self):
        self.site.require_email_confirmation = False
        self.site.save()
        text = text_of(self.client.get(self.booking_url(self.prio)))
        self.assertIn("Avec « Oui », vous prenez cette place dès la validation", text)
        self.assertIn("Confirmer la réservation", text)


class PriorityClaimEmbedTests(PriorityClaimTests):
    base = "/integre"
