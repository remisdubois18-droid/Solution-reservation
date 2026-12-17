"""Journal de sécurité : 200 derniers événements, filtre par type, utilisateur et adresse IP."""

import datetime as dt

from administration.tests.admin_helpers import AdminTestCase, url
from administration.views_admin import SECURITY_LOG_SIZE, detail_lines, format_value
from core import security, timeutils
from core.models import SecurityEvent
from core.tests.factories import with_profile


def make_event(kind="login_success", minutes_ago=0, **extra):
    return SecurityEvent.objects.create(kind=kind, at=timeutils.now() - dt.timedelta(minutes=minutes_ago), **extra)


class SecurityLogTests(AdminTestCase):
    def rows(self, **params):
        return self.client.get(url("security"), params).context["rows"]

    def test_les_evenements_sont_du_plus_recent_au_plus_ancien(self):
        old = make_event("login_failed", minutes_ago=30)
        recent = make_event("login_success", minutes_ago=1)
        middle = make_event("logout", minutes_ago=10)
        ids = [row["event"].pk for row in self.rows()]
        self.assertEqual(ids, [recent.pk, middle.pk, old.pk])

    def test_au_plus_200_evenements(self):
        SecurityEvent.objects.bulk_create(
            [SecurityEvent(kind="login_success", at=timeutils.now() - dt.timedelta(seconds=n)) for n in range(230)]
        )
        self.assertEqual(len(self.rows()), SECURITY_LOG_SIZE)
        self.assertEqual(SECURITY_LOG_SIZE, 200)

    def test_les_200_derniers_sont_les_plus_recents(self):
        SecurityEvent.objects.bulk_create(
            [
                SecurityEvent(kind="login_failed", at=timeutils.now() - dt.timedelta(days=5, seconds=n))
                for n in range(205)
            ]
        )
        newest = make_event("login_success")
        shown = self.rows()
        self.assertEqual(shown[0]["event"].pk, newest.pk)
        self.assertEqual(len(shown), 200)

    def test_filtre_par_type(self):
        make_event("login_failed")
        make_event("login_success")
        make_event("login_failed")
        kinds = {row["event"].kind for row in self.rows(kind="login_failed")}
        self.assertEqual(kinds, {"login_failed"})
        self.assertEqual(len(self.rows(kind="login_failed")), 2)

    def test_filtre_invalide_ignore(self):
        make_event("login_failed")
        make_event("logout")
        self.assertEqual(len(self.rows(kind="n'importe quoi' OR 1=1")), 2)

    def test_les_types_proposes_sont_ceux_du_journal_avec_leur_libelle(self):
        make_event("login_failed")
        make_event("type_inconnu_du_futur")
        response = self.client.get(url("security"))
        choices = dict(response.context["filter_form"].fields["kind"].choices)
        self.assertEqual(choices["login_failed"], "Échec de connexion")
        self.assertEqual(choices["type_inconnu_du_futur"], "type_inconnu_du_futur")
        self.assertNotIn("logout", choices)

    def test_utilisateur_et_adresse_ip_affiches(self):
        make_event("login_failed", user=self.agent, ip="203.0.113.7")
        make_event("rate_limited", ip="2001:db8::1")
        html = self.client.get(url("security")).content.decode()
        self.assertIn(self.agent.full_name, html)
        self.assertIn(self.agent.email, html)
        self.assertIn("203.0.113.7", html)
        self.assertIn("2001:db8::1", html)
        self.assertIn("Échec de connexion", html)

    def test_l_auteur_d_une_action_est_nomme(self):
        security.log_event("account_unlocked", None, user=self.agent, by=self.admin.pk)
        html = self.client.get(url("security")).content.decode()
        self.assertIn(f"Par\u00a0: {self.admin.full_name}", html)

    def test_auteur_supprime_ou_inconnu(self):
        security.log_event("account_unlocked", None, user=self.agent, by=987654)
        self.assertContains(self.client.get(url("security")), "agent n°987654")

    def test_un_changement_de_droits_apparait_en_ancien_vers_nouveau(self):
        self.client.post(
            url("user_edit", pk=self.agent.pk),
            with_profile(
                {
                    "email": self.agent.email,
                    "full_name": self.agent.full_name,
                    "role": "manager",
                    "contacts_scope": "none",
                    "all_teachers": "on",
                }
            ),
        )
        html = self.client.get(url("security")).content.decode()
        self.assertIn("Droits d&#x27;un compte modifiés", html)
        self.assertIn("Rôle\u00a0: Lecteur → Gestionnaire", html)

    def test_contenu_html_echappe(self):
        make_event("<script>alert(1)</script>", detail={"note": "<img src=x onerror=alert(2)>", "liste": ["<b>x</b>"]})
        html = self.client.get(url("security")).content.decode()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x", html)
        self.assertNotIn("<b>x</b>", html)
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", html)

    def test_nom_d_agent_html_echappe(self):
        self.agent.full_name = "<b>Pirate</b>"
        self.agent.save()
        make_event("login_failed", user=self.agent)
        self.assertNotContains(self.client.get(url("security")), "<b>Pirate</b>")

    def test_journal_vide(self):
        SecurityEvent.objects.all().delete()
        self.assertContains(self.client.get(url("security")), "Aucun événement")

    def test_consulter_le_journal_ne_le_modifie_pas(self):
        make_event("login_success")
        count = SecurityEvent.objects.count()
        self.client.get(url("security"))
        self.assertEqual(SecurityEvent.objects.count(), count)

    def test_un_detail_inattendu_ne_provoque_pas_d_erreur(self):
        make_event("autre", detail=["a", {"b": 1}])
        make_event("autre", detail={"by": [1, 2], "changes": {"role": "x", "color": {"old": None}}})
        self.assertEqual(self.client.get(url("security")).status_code, 200)


class DetailFormattingTests(AdminTestCase):
    def test_format_des_valeurs(self):
        self.assertEqual(format_value(None), "aucun")
        self.assertEqual(format_value(""), "aucun")
        self.assertEqual(format_value([]), "aucun")
        self.assertEqual(format_value(True), "oui")
        self.assertEqual(format_value(False), "non")
        self.assertEqual(format_value(["a", "b"]), "a, b")
        self.assertEqual(format_value(12), "12")
        self.assertEqual(len(format_value("x" * 1000)), 200)

    def test_lignes_de_detail(self):
        lines = detail_lines(
            {"by": 3, "changes": {"role": {"old": "Lecteur", "new": "Gestionnaire"}}, "mail": 8}, {3: "Alice"}
        )
        self.assertEqual(lines[0], "Par : Alice")
        self.assertEqual(lines[1], "Rôle : Lecteur → Gestionnaire")
        self.assertEqual(lines[2], "E-mail n° : 8")
