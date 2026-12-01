"""Aucune trace du travail interne dans ce que voit un visiteur, une famille ou un agent.

1. Feuilles de style et scripts servis : leurs commentaires ne décrivent pas l'organisation interne du code.
   Constat complement-securite#5 : la feuille /couleurs-professeurs.css commençait par « Couleurs des professeurs
   (core/teacher_colors.py) », et plusieurs fichiers de /static/ citaient des chemins du dépôt, une commande de
   développement (« .venv/bin/python manage.py shell -c … ») ou un nom de test. N'importe quel visiteur peut lire ces
   fichiers. Les explications pour le développeur restent dans le code Python (docstrings, commentaires). Une adresse
   publique (https://…, /couleurs-professeurs.css) et le nom d'un fichier servi (accounts.js) restent permis : ils ne
   disent rien du dépôt. Depuis la version 0.7.0, les commentaires de ces fichiers ne citent pas non plus le travail
   interne (audit, constat, numéro de version, recette).

2. Textes visibles (audit du 27 novembre 2026, point 3) : gabarits (hors {% comment %} et {# #}), pages rendues
   (pages publiques, version intégrée, lien personnel, pages d'erreur, espace agents), e-mails (objet et texte),
   abonnement d'agenda (ICS), export CSV, messages des vues et des services, valeurs d'une installation neuve
   (Paramètres créés par les migrations). Interdits : identifiants d'exigences, de décisions ou de paragraphes (EF-,
   ENF-, AR-, Dnn, §), codes d'écran (A15, I14), mots du travail interne (audit hors déclaration d'accessibilité, lot,
   registre, recette hors bandeau de l'environnement de recette, constat, chantier, ticket, arbitrage, maquette,
   « archive de livraison »), noms et chemins de fichiers du dépôt, numéros de version du logiciel (sauf la mention
   de version du pied de page de l'espace agents), commentaires HTML. Les motifs sont définis une seule fois :
   VISIBLE_FORBIDDEN et visible_traces() ci-dessous.
"""

import ast
import datetime as dt
import html as html_module
import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core import mail as djmail
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

PROJECT_DIRS = r"(?:docs|core|staff|accounts|administration|reports|personal|public|notifications|resco|deploy|scripts|e2e)"
FORBIDDEN = re.compile(
    "|".join(
        (
            rf"\b{PROJECT_DIRS}/",  # dossier du dépôt
            r"\b[\w<>*-]+(?:/[\w<>*.-]+)+\.(?:py|html|md|txt|inc|sh|cjs|css|js)\b",  # chemin de fichier
            r"\b\w+\.(?:py|html|md|inc|cjs)\b",  # nom de fichier du code (gabarit, module, document)
            rf"\b{PROJECT_DIRS}\.[a-z_]+(?:\.[A-Za-z_]|\()",  # nom Python pointé (module.fonction())
            r"manage\.py|\.venv\b|\bpython\b|shell -c",  # commande de développement
            r"\btests?/|\btest_\w+",  # tests
            # Travail interne (version 0.7.0) : audit, constats, recette, numéros de version et étapes de livraison.
            r"\baudits?\b|\bconstats?\b|\brecette\b|\bchantiers?\b|\btickets?\b|\bmaquette\b",
            r"\b[Vv]ersion\s+\d+\.\d|\b0\.\d+\.\d+\b|[ÉE]volution\s+\d",
        )
    )
)
URL = re.compile(r"https?://\S+")
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\\])//[^\n]*", re.S)


def internal_traces(name, content):
    content = URL.sub("", content)
    pattern = JS_COMMENT if name.endswith(".js") else CSS_COMMENT
    found = []
    for comment in pattern.finditer(content):
        found += [f"{name} : {match.group(0)}" for match in FORBIDDEN.finditer(comment.group(0))]
    return found


class ServedFilesTests(SimpleTestCase):
    def test_commentaires_des_fichiers_statiques(self):
        found = []
        for finder in finders.get_finders():
            for path, storage in finder.list(["*.min.*"]):
                if path.endswith((".css", ".js")):
                    with storage.open(path) as handle:
                        found += internal_traces(path, handle.read().decode("utf-8", "replace"))
        self.assertEqual(found, [])

    def test_le_controle_reconnait_les_traces(self):
        # Le contrôle lui-même : les formes relevées par l'audit sont bien détectées, une adresse publique non.
        samples = {
            "/* Couleurs des professeurs (core/teacher_colors.py). */": 1,
            '/* .venv/bin/python manage.py shell -c "from staff import agenda" */': 1,
            "/* core/tests/test_csp_sans_style.py vérifie qu'il est à jour. */": 1,
            "/* Reprise de la maquette (docs/maquette/). */": 1,
            "/* Largeur des barres (reports.tables.Cell.bar_class). */": 1,
            "/* Codes de secours (accounts/recovery_codes.html). */": 1,
            "/* Feuille /couleurs-professeurs.css, ajoutée par accounts.js. */": 0,
            "/* Évolution 0.2.0 — parcours guidé et agenda hebdomadaire. */": 1,
            "/* Une tablette garde le choix Semaine / Liste (audit du 27 novembre 2026). */": 1,
            "/* Rendez-vous (version 0.6.1) : la fenêtre s'ouvre toujours. */": 1,
            "/* Un lien se reconnaît à autre chose que sa couleur (WCAG 1.4.1). */": 0,
            '/* <script src="https://reservation.exemple.fr/static/public/embed-host.js"> */': 0,
        }
        for comment, expected in samples.items():
            self.assertEqual(bool(internal_traces("essai.css", comment)), bool(expected), comment)


class TeacherColorsStylesheetTests(TestCase):
    def test_feuille_des_couleurs_sans_commentaire_interne(self):
        from core.tests.factories import make_teacher

        make_teacher("Élodie N'Guessan", color="#355c7d")
        response = self.client.get("/couleurs-professeurs.css")
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertEqual(internal_traces("couleurs-professeurs.css", text), [])
        self.assertNotIn("teacher_colors", text)
        self.assertIn("--teacher-color:#355c7d;", text)


# ---------------------------------------------------------------------------------------------------------------------
# 2. Textes visibles : gabarits, pages rendues, e-mails, abonnement d'agenda, export, messages, installation neuve
# ---------------------------------------------------------------------------------------------------------------------

ROOT = Path(settings.BASE_DIR)
APP_DIRS = ("accounts", "administration", "core", "notifications", "personal", "public", "reports", "staff")
VISIBLE_FORBIDDEN = re.compile(
    "|".join(
        (
            r"\bE?NF-\d|\bEF-\d|\bAR-\d|\bD\d{2,}\b|§",  # exigences, décisions, paragraphes des documents du projet
            r"\b[AI]\d{2}\b",  # codes d'écran et d'invariant
            r"\blots?\b|\bregistre\b|\brecette\b|\bconstats?\b|\bchantiers?\b|\btickets?\b|\barbitrage|\bdécideur",
            r"\bmaquette\b|archive de livraison|\bnotes? de livraison",
            rf"\b{PROJECT_DIRS}/",  # dossier du dépôt
            r"\b[\w-]+\.(?:py|md|cjs|inc|sh)\b|THIRD-PARTY|\bLICENSE\b|CHANGELOG",  # fichiers du dépôt
            r"\b[Vv]ersion\s+0\.\d|\b0\.\d+\.\d+\b",  # numéro de version du logiciel
            r"<!--",  # commentaire HTML : il part chez le visiteur
        )
    )
)
# « audit » n'est permis que pour l'audit d'accessibilité (vocabulaire de la déclaration RGAA).
AUDIT = re.compile(r"\baudits?\b", re.I)
AUDIT_CONTEXT = re.compile(r"accessib|conform|RGAA", re.I)
URLS = re.compile(r"https?://\S+|(?<![\w.])/[\w./?=&%#-]*")
TEMPLATE_COMMENT = re.compile(r"{%\s*comment\s*%}.*?{%\s*endcomment\s*%}", re.S)
TEMPLATE_SHORT_COMMENT = re.compile(r"{#.*?#}")
TEMPLATE_CODE = re.compile(r"{%.*?%}|{{.*?}}", re.S)
SCRIPT_OR_STYLE = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
VISIBLE_ATTRIBUTE = re.compile(r"""\s(?:title|aria-label|placeholder|alt|data-confirm|content)\s*=\s*("[^"]*"|'[^']*')""")
TAG = re.compile(r"<[^>]+>")
# Mention de version voulue : pied de page de l'espace agents (resco/staff_base.html), vu seulement des agents.
STAFF_VERSION = re.compile(r'<span class="footer-version">.*?</span>', re.S)


def visible_traces(text):
    """Traces internes dans un texte visible (déjà débarrassé des balises), sans les adresses du site."""
    text = URLS.sub(" ", html_module.unescape(text))
    found = [match.group(0) for match in VISIBLE_FORBIDDEN.finditer(text)]
    for match in AUDIT.finditer(text):
        around = text[max(0, match.start() - 80) : match.end() + 80]
        if not AUDIT_CONTEXT.search(around):
            found.append(match.group(0))
    return found


def visible_text_of_html(html):
    """Ce qu'une personne voit ou entend d'une page : texte, attributs lus (title, aria-label…), commentaires HTML."""
    html = STAFF_VERSION.sub(" ", SCRIPT_OR_STYLE.sub(" ", html))
    attributes = " ".join(value[1:-1] for value in VISIBLE_ATTRIBUTE.findall(html))
    comments = " ".join("<!--" for _ in re.finditer(r"<!--", html))
    return " ".join((TAG.sub(" ", html), attributes, comments))


def template_visible_text(source):
    """Texte d'un gabarit tel qu'il peut s'afficher : sans ses commentaires de gabarit ni son code."""
    source = TEMPLATE_SHORT_COMMENT.sub(" ", TEMPLATE_COMMENT.sub(" ", source))
    source = TEMPLATE_CODE.sub(" ", source)
    return visible_text_of_html(source)


def app_templates():
    for name in APP_DIRS:
        for path in sorted((ROOT / name).rglob("*")):
            if "templates" in path.parts and path.suffix in (".html", ".txt"):
                yield path


class TracesDetectionTests(SimpleTestCase):
    def test_le_controle_reconnait_les_traces(self):
        samples = {
            "Exigence EF-27 respectée": 1,
            "Voir le §3.5 de la conception": 1,
            "Décision AR-124 du registre": 2,
            "Écran A15, invariant I14": 2,
            "Corrigé par le lot 3 de la recette": 2,
            "à la racine de l'archive de livraison": 1,
            "Rendevo, version 0.6.2": 1,
            "(audit du 27 novembre 2026)": 1,
            "Voir core/views.py": 2,
            "Gabarit public/_contact.html": 1,
            "<!-- commentaire -->": 1,
            "Aucun audit de conformité n'a encore été réalisé.": 0,
            "Résultats de l'audit d'accessibilité": 0,
            "RGAA, version 4.1": 0,
            "Renseignez la présence constatée.": 0,
            "Adresse : https://reservation.exemple.fr/integre/ et /static/public/embed-host.js": 0,
            "Défenseur des droits, Libre réponse 71120, 75342 Paris CEDEX 07": 0,
        }
        for text, expected in samples.items():
            with self.subTest(text=text):
                self.assertEqual(len(visible_traces(visible_text_of_html(text))), expected, visible_traces(text))


class GabaritsSansTraceTests(SimpleTestCase):
    """Tous les gabarits de l'application, e-mails compris : hors commentaires de gabarit, aucune trace interne."""

    # Le bandeau « Environnement de recette » est voulu : il n'existe qu'en recette et en développement.
    ALLOWED = {"core/templates/resco/base.html": {"recette"}}

    def test_aucun_gabarit_ne_montre_de_trace_interne(self):
        templates = list(app_templates())
        self.assertGreater(len(templates), 200)
        for path in templates:
            name = str(path.relative_to(ROOT))
            with self.subTest(gabarit=name):
                found = visible_traces(template_visible_text(path.read_text(encoding="utf-8")))
                self.assertEqual([word for word in found if word not in self.ALLOWED.get(name, set())], [])

    def test_aucun_commentaire_html_dans_les_gabarits(self):
        for path in app_templates():
            with self.subTest(gabarit=str(path.relative_to(ROOT))):
                self.assertNotIn("<!--", path.read_text(encoding="utf-8"))


class TextesDesScriptsSansTraceTests(SimpleTestCase):
    """Textes que les scripts servis écrivent dans la page (chaînes JavaScript, hors commentaires)."""

    STRING = re.compile(r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"")

    def test_chaines_des_scripts(self):
        found = []
        for finder in finders.get_finders():
            for path, storage in finder.list(["*.min.*"]):
                if path.endswith(".js"):
                    with storage.open(path) as handle:
                        code = JS_COMMENT.sub(" ", handle.read().decode("utf-8", "replace"))
                    for match in self.STRING.finditer(code):
                        if " " in match.group(0):
                            found += [f"{path} : {trace}" for trace in visible_traces(match.group(0)[1:-1])]
        self.assertEqual(found, [])


class MessagesDuCodeSansTraceTests(SimpleTestCase):
    """Chaînes des vues, formulaires et services (messages d'erreur, avertissements, libellés) : aucune trace interne.

    Les docstrings ne s'affichent jamais : elles ne sont pas lues. Les commandes d'exploitation (management/),
    les contrôles de Django (apps.py, checks.py) et les réglages s'adressent à la DSI dans un terminal : ils peuvent
    renvoyer à la documentation d'exploitation. Les diagnostics de la connexion Microsoft (accounts/oidc.py, commande
    oidc_check et contrôle resco.W104) et le message de la clé de double authentification manquante (contrôles
    resco.W102 et resco.E102) aussi.
    """

    TERMINAL_ONLY = ("apps.py", "checks.py", "settings.py")
    TERMINAL_STRINGS = {
        "accounts/oidc.py": ("docs/exploitation/connexion-oidc.md", "vérifier en recette"),
        "core/totp_key.py": ("deploy/upgrade.sh la génère",),
    }

    def strings_of(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(id(first.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                # Une valeur seule (« recette », nom d'un réglage) n'est pas une phrase affichée.
                if " " in node.value.strip():
                    yield node.lineno, node.value

    def test_chaines_affichables_sans_trace_interne(self):
        found = []
        for name in (*APP_DIRS, "resco"):
            for path in sorted((ROOT / name).rglob("*.py")):
                parts = path.relative_to(ROOT).parts
                if {"tests", "migrations", "management"} & set(parts) or path.name in self.TERMINAL_ONLY:
                    continue
                relative = "/".join(parts)
                allowed = self.TERMINAL_STRINGS.get(relative, ())
                for line, text in self.strings_of(path):
                    if any(fragment in text for fragment in allowed):
                        continue
                    found += [f"{relative}:{line} : {trace}" for trace in visible_traces(text)]
        self.assertEqual(found, [])


class InstallationNeuveSansTraceTests(TestCase):
    """Valeurs créées par les migrations (Paramètres d'une installation neuve) : aucune trace, aucun exemple fictif."""

    def test_parametres_par_defaut(self):
        from core.models import SiteSettings

        site = SiteSettings.load()
        for field in site._meta.fields:
            value = getattr(site, field.name)
            if isinstance(value, str):
                with self.subTest(champ=field.name):
                    self.assertEqual(visible_traces(value), [])
                    self.assertNotRegex(value, r"exemple|example|\[[A-ZÉ ]+\]")
        # Aucune coordonnée inventée : le conservatoire les renseigne lui-même.
        self.assertEqual((site.contact_email, site.contact_phone, site.dpo_contact), ("", "", ""))
        self.assertFalse(site.has_contact)
        self.assertEqual(site.notification_domain_list(), [])


@override_settings(RESCO_ENV="production")
class PagesRenduesSansTraceTests(TestCase):
    """Pages réellement rendues, comme en production : publiques, version intégrée, lien personnel, erreurs, agents."""

    def setUp(self):
        from core import timeutils
        from core.models import SiteSettings
        from core.services import tokens
        from core.tests.factories import make_booking, make_teacher, next_weekday

        site = SiteSettings.load()
        site.contact_email = "conservatoire@exemple.invalid"
        site.contact_phone = "04 70 00 00 00"
        site.save()
        self.teacher = make_teacher("Élodie N'Guessan", windows=((1, "14:00", "17:00"), (2, "10:00", "12:00")))
        make_teacher("Bruno Durand")
        self.start = next_weekday(1, hour=14)
        self.booking = make_booking(self.teacher, self.start, email="famille@example.invalid")
        self.token = tokens.issue_link(self.booking)
        self.monday = timeutils.local_today()

    def assert_clean(self, url, response, *, staff=False):
        html = response.content.decode()
        if not staff:
            self.assertNotIn("footer-version", html)
        self.assertEqual(visible_traces(visible_text_of_html(html)), [], url)

    def test_pages_des_familles_et_d_information(self):
        slot = self.start + dt.timedelta(minutes=30)
        urls = [
            "/",
            f"/professeur/{self.teacher.pk}/",
            f"/professeur/{self.teacher.pk}/reserver/?creneau={slot.isoformat()}",
            "/integre/",
            f"/integre/professeur/{self.teacher.pk}/",
            "/a-propos",
            "/a-propos/composants-tiers",
            "/confidentialite",
            "/accessibilite",
            "/page-inexistante",
            "/integre/page-inexistante",
            "/rendez-vous/" + "x" * 43 + "/",
            "/rendez-vous/",
            "/gestion/connexion",
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url, follow=True)
                self.assertLess(response.status_code, 500, url)
                self.assert_clean(url, response)

    def test_lien_personnel(self):
        response = self.client.get(f"/rendez-vous/{self.token}/", follow=True)
        self.assertEqual(response.status_code, 200)
        self.assert_clean("lien personnel", response)
        for name in ("personal:move", "personal:cancel"):
            with self.subTest(page=name):
                response = self.client.get(f"{reverse(name)}?ref={self.booking.reference}", follow=True)
                self.assert_clean(name, response)

    def test_pages_d_erreur(self):
        from django.test import RequestFactory

        from core import views

        request = RequestFactory().get("/")
        request.session = {}
        request.user = None
        for name, response in (
            ("400", views.bad_request(request, Exception())),
            ("403", views.permission_denied(request, Exception())),
            ("500", views.server_error(request)),
            ("csrf", views.csrf_failure(request)),
        ):
            with self.subTest(page=name):
                self.assert_clean(name, response)

    def test_espace_agents(self):
        from administration.tests.admin_helpers import login
        from core.models import StaffUser
        from core.tests.factories import make_user

        login(self.client, make_user(StaffUser.Role.ADMIN, contacts="all"))
        names = (
            "staff:agenda",
            "staff:bookings",
            "staff:my_reminders",
            "staff:outlook_help",
            "administration:home",
            "administration:settings",
            "administration:users",
            "administration:user_create",
            "administration:teachers",
            "administration:teacher_order",
            "administration:teacher_create",
            "administration:availability",
            "administration:lists",
            "administration:embed",
            "administration:mail",
            "administration:security",
            "administration:access_log",
            "administration:blocklist",
            "administration:tasks",
            "administration:data_security",
            "reports:home",
        )
        for name in names:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200, name)
                html = response.content.decode()
                self.assertIn(f"Rendevo, version&nbsp;{settings.RESCO_VERSION}", html)
                self.assert_clean(name, response, staff=True)
        # Une page par sujet des réglages (version 0.7.0-rc2), aides « En savoir plus » comprises.
        from administration.forms_admin import SETTINGS_SUBJECTS

        for subject in SETTINGS_SUBJECTS:
            if subject.key == "integration":
                continue  # page « Intégration », vérifiée ci-dessus
            name = "administration:data_settings" if subject.space == "donnees" else "administration:settings_subject"
            with self.subTest(page=subject.key):
                response = self.client.get(reverse(name, kwargs={"subject": subject.key}))
                self.assertEqual(response.status_code, 200, subject.key)
                self.assert_clean(subject.key, response, staff=True)


class TextesProduitsSansTraceTests(TestCase):
    """E-mails (objet et texte), abonnement d'agenda et export CSV."""

    def setUp(self):
        from core.tests.factories import make_teacher

        self.teacher = make_teacher(
            "Élodie N'Guessan", notify_each_event=True, windows=((1, "14:00", "17:00"), (2, "10:00", "12:00"))
        )

    def student(self, email="famille@example.invalid"):
        from core.services import booking as svc

        return svc.StudentInput(
            student_last_name="N'Diaye", student_first_name="Anaïs", email=email, instrument="Violoncelle"
        )

    def test_e_mails_aux_familles_et_aux_professeurs(self):
        from core.models import OutboundEmail, SiteSettings, StaffUser
        from core.services import booking as svc
        from core.tests.factories import make_user, next_weekday
        from notifications import services as notif

        admin = make_user(StaffUser.Role.ADMIN, contacts="all")
        start = next_weekday(1, 14)
        booking, _ = svc.create_booking(teacher_id=self.teacher.pk, starts_at=start, student=self.student())
        booking.refresh_from_db()
        svc.move_booking(
            booking_id=booking.pk,
            new_starts_at=start + dt.timedelta(hours=1),
            expected_version=booking.version,
            actor=svc.Actor.staff(admin),
        )
        svc.revoke_link(booking_id=booking.pk, actor=svc.Actor.staff(admin), send_new=True)
        booking.refresh_from_db()
        svc.cancel_booking(
            booking_id=booking.pk, expected_version=booking.version, actor=svc.Actor.staff(admin), reason="Absence"
        )
        site = SiteSettings.load()
        site.require_email_confirmation = True
        site.save()
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=start, student=self.student("autre@example.invalid"))
        site.require_email_confirmation = False
        site.save()
        reminded, _ = svc.create_booking(
            teacher_id=self.teacher.pk, starts_at=next_weekday(2, 10), student=self.student("rappel@example.invalid")
        )
        notif.queue_reminders(now=reminded.starts_at - dt.timedelta(hours=2))
        kinds = set(OutboundEmail.objects.values_list("kind", flat=True))
        self.assertLessEqual(
            {"family_confirmation", "family_moved", "family_new_link", "family_cancelled", "family_confirm_request",
             "family_reminder", "teacher_event"},
            kinds,
        )
        for email in OutboundEmail.objects.all():
            with self.subTest(sorte=email.kind, objet=email.subject):
                self.assertEqual(visible_traces(email.subject), [])
                self.assertEqual(visible_traces(email.body_text), [])
        djmail.outbox.clear()

    def test_abonnement_d_agenda_et_export_csv(self):
        from administration.tests.admin_helpers import login
        from core.models import SiteSettings, StaffUser
        from core.services import booking as svc
        from core.services import outlook
        from core.tests.factories import make_user, next_weekday

        site = SiteSettings.load()
        site.outlook_feed_enabled = True
        site.save()
        svc.create_booking(teacher_id=self.teacher.pk, starts_at=next_weekday(1, 14), student=self.student())
        feed = outlook.issue_feed(self.teacher)
        response = self.client.get(outlook.feed_url(feed).replace(settings.RESCO_SITE_URL, ""))
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertIn("BEGIN:VCALENDAR", text)
        self.assertEqual(visible_traces(text.replace("\r\n ", "")), [])
        login(self.client, make_user(StaffUser.Role.ADMIN, contacts="all"))
        from reports.standard import STANDARD_REPORTS

        response = self.client.get(reverse("reports:report_csv", kwargs={"slug": STANDARD_REPORTS[0].slug}))
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content) if response.streaming else response.content
        self.assertEqual(visible_traces(content.decode("utf-8-sig")), [])


class DemonstrationAbsenteEnProductionTests(TestCase):
    """En production : ni bandeau « Environnement de recette / de développement », ni compte de démonstration créé
    par les migrations ; le bandeau reste en recette (n'utilisez pas de données réelles)."""

    def test_bandeau_seulement_en_recette_et_en_developpement(self):
        for env, shown in (("production", False), ("recette", True), ("dev", True), ("test", False)):
            with self.subTest(env=env), override_settings(RESCO_ENV=env):
                html = self.client.get("/").content.decode()
                self.assertEqual('class="env-banner"' in html, shown)
                self.assertEqual("noindex" in html, env != "production")

    def test_aucun_compte_de_demonstration_apres_les_migrations(self):
        from core.models import Booking, StaffUser, Teacher

        self.assertFalse(StaffUser.objects.filter(email__iendswith="@demo.invalid").exists())
        self.assertFalse(Teacher.objects.exists())
        self.assertFalse(Booking.objects.exists())


class ArchiveDExecutionSansMaquetteTests(SimpleTestCase):
    """La maquette (docs/maquette/) et les outils de test restent hors de l'archive d'installation.

    La règle est le motif EXCLUDE de scripts/build_release.sh (expression régulière étendue de bash, qu'on relit ici
    telle quelle) ; la preuve sur une vraie archive se fait en la construisant (scripts/build_release.sh --output).
    """

    def exclude_pattern(self):
        script = (ROOT / "scripts" / "build_release.sh").read_text(encoding="utf-8")
        match = re.search(r"^EXCLUDE='([^']+)'$", script, re.M)
        self.assertIsNotNone(match)
        return re.compile(match.group(1))

    def test_maquette_exclue_et_application_gardee(self):
        exclude = self.exclude_pattern()
        mockup = [path.relative_to(ROOT).as_posix() for path in (ROOT / "docs" / "maquette").rglob("*") if path.is_file()]
        self.assertGreater(len(mockup), 0)
        for path in mockup:
            self.assertRegex(path, exclude)
        for path in (
            "core/templates/resco/about.html",
            "core/management/commands/seed_demo.py",
            "public/static/public/public.css",
            "docs/utilisateur/guide-famille.md",
            "THIRD-PARTY-NOTICES.md",
        ):
            with self.subTest(path=path):
                self.assertNotRegex(path, exclude)
        for path in ("core/tests/test_about.py", "e2e/faux_fournisseur_oidc.py", "scripts/banc-ldap/start.sh"):
            with self.subTest(path=path):
                self.assertRegex(path, exclude)
