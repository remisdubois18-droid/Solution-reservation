"""CHA-06 (audit du 21/12/2026) : un canal sûr et connu pour signaler une faille de sécurité.

- SECURITY.md, à la racine du dépôt et de l'archive, dit comment signaler une faille, sans adresse inventée ;
- /.well-known/security.txt (RFC 9116) est servi par nginx (deploy/nginx/resco-locations.inc) depuis un fichier du
  SITE, /etc/nginx/snippets/resco-security.txt, que l'assistant écrit d'après ses réponses (adresse de contact et date
  de validité, choisies par la collectivité) ; tant qu'il n'existe pas, 404 : rien n'est publié par défaut ;
- l'assistant contrôle les réponses (adresse e-mail ou https://, date à moins d'un an) et signale dans son bilan une
  adresse absente, bientôt ou déjà périmée.

Les fonctions shell sont lancées pour de vrai (bash), dans un dossier temporaire. Le service du fichier par un vrai
nginx est vérifié dans core/tests/test_nginx_journal_erreurs.py (VraiNginxTests), si nginx est installé.
"""

import datetime as dt
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

REPO = Path(settings.BASE_DIR)
SERVER_FILE = "/etc/nginx/snippets/resco-security.txt"
BASH = shutil.which("bash") or "/bin/bash"


def bash(code, **env):
    """Lance `code` avec les fonctions de l'assistant chargées (sourcé : son programme principal ne se lance pas)."""
    full_env = {**os.environ, "REPO": str(REPO), "RESCO_USER": "root", **env}
    return subprocess.run(  # noqa: S603 (bash du système, code fixe du test)
        [BASH, "-c", '. "$REPO/deploy/assistant.sh"; set +e; ' + code],
        capture_output=True,
        text=True,
        env=full_env,
        check=False,
    )


def day(offset):
    return (dt.date.today() + dt.timedelta(days=offset)).isoformat()


class DocumentationTests(SimpleTestCase):
    def test_security_md_sans_adresse_inventee(self):
        text = (REPO / "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("/.well-known/security.txt", text)
        self.assertIn("ticket public", text)
        # Aucune adresse e-mail : elle est choisie par la collectivité et publiée par security.txt.
        self.assertNotRegex(text, r"[\w.+-]+@[\w-]+\.[\w.-]+")

    def test_readme_renvoie_vers_security_md(self):
        section = (REPO / "README.md").read_text(encoding="utf-8").split("## Signaler une faille de sécurité")[1]
        self.assertIn("SECURITY.md", section.split("\n## ")[0])


class EmplacementNginxTests(SimpleTestCase):
    def test_security_txt_servi_depuis_le_fichier_du_site(self):
        text = (REPO / "deploy" / "nginx" / "resco-locations.inc").read_text(encoding="utf-8")
        block = re.search(r"^location = /\.well-known/security\.txt \{\n(.*?)^\}", text, re.M | re.S)
        self.assertIsNotNone(block)
        body = block.group(1)
        self.assertIn(f"alias {SERVER_FILE};", body)
        self.assertIn('default_type "text/plain; charset=utf-8";', body)
        self.assertIn("X-Content-Type-Options", body)
        # Même chemin que celui écrit par l'assistant (scripts/lib/nginx.sh).
        lib = (REPO / "scripts" / "lib" / "nginx.sh").read_text(encoding="utf-8")
        self.assertIn('RESCO_SECURITY_TXT="${RESCO_SECURITY_TXT:-$RESCO_NGINX_DIR/snippets/resco-security.txt}"', lib)

    def test_inclus_par_les_deux_modeles_de_site(self):
        for name in ("resco.conf", "resco-frontal.conf"):
            with self.subTest(name):
                text = (REPO / "deploy" / "nginx" / name).read_text(encoding="utf-8")
                self.assertIn("include /etc/nginx/snippets/resco-locations.inc;", text)


class AssistantTests(SimpleTestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = self.dir / "snippets" / "resco-security.txt"

    def run_assistant(self, code):
        # Dossier nginx de test : resco-locations.inc livré (il sert security.txt), comme sur un serveur à jour.
        (self.dir / "snippets").mkdir(exist_ok=True)
        locations = self.dir / "snippets" / "resco-locations.inc"
        if not locations.exists():
            shutil.copy(REPO / "deploy" / "nginx" / "resco-locations.inc", locations)
        return bash(code, RESCO_SECURITY_TXT=str(self.file), RESCO_NGINX_DIR=str(self.dir))

    def test_controle_des_reponses(self):
        cases = {
            "valide_expiration": {
                day(1): True,
                day(200): True,
                day(0): False,  # aujourd'hui : déjà périmée ce soir, pas de sens
                day(-3): False,
                day(400): False,  # plus d'un an (RFC 9116, §2.5.5)
                "2027-02-30": False,
                "30/06/2027": False,
                "": False,
            },
            "v_signalement": {
                "": True,  # rien de publié
                "rssi@ville.fr": True,
                "https://www.ville.fr/securite": True,
                "http://www.ville.fr/securite": False,
                "javascript:alert(1)": False,
                "rssi@ville": False,
                "https://ville.fr/a b": False,
            },
        }
        for function, values in cases.items():
            for value, expected in values.items():
                with self.subTest(function=function, value=value):
                    result = bash(f'{function} "$V"; echo "rc=$?"', V=value)
                    self.assertEqual(result.stdout.strip() == "rc=0", expected, result.stdout + result.stderr)

    def test_fichier_ecrit_conforme(self):
        date = day(180)
        result = self.run_assistant(
            f"REP[DOMAINE]=rdv.ville.fr; REP[SIGNALEMENT_CONTACT]=rssi@ville.fr; REP[SIGNALEMENT_EXPIRATION]={date}; "
            "enregistrer_signalement"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("https://rdv.ville.fr/.well-known/security.txt", result.stderr)
        text = self.file.read_text(encoding="utf-8")
        fields = [line for line in text.splitlines() if not line.startswith("#")]
        self.assertEqual(fields[0], "Contact: mailto:rssi@ville.fr")
        self.assertRegex(fields[1], rf"^Expires: {date}T23:59:59[+-]\d\d:\d\d$")
        self.assertEqual(fields[2], "Preferred-Languages: fr")
        self.assertEqual(len(fields), 3)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o644)  # lu par les processus de nginx
        # Aucun fichier temporaire oublié à côté.
        self.assertEqual(list(self.file.parent.glob("resco-security.txt*")), [self.file])

    def test_formulaire_https_garde_tel_quel(self):
        self.run_assistant(
            f"REP[SIGNALEMENT_CONTACT]=https://www.ville.fr/signaler; REP[SIGNALEMENT_EXPIRATION]={day(30)}; "
            "enregistrer_signalement"
        )
        self.assertIn("Contact: https://www.ville.fr/signaler\n", self.file.read_text(encoding="utf-8"))

    def test_sans_adresse_rien_n_est_publie_ni_change(self):
        self.run_assistant("REP[SIGNALEMENT_CONTACT]=''; enregistrer_signalement")
        self.assertFalse(self.file.exists())
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text("Contact: mailto:avant@ville.fr\n", encoding="utf-8")
        self.run_assistant("REP[SIGNALEMENT_CONTACT]=''; enregistrer_signalement")
        self.assertEqual(self.file.read_text(encoding="utf-8"), "Contact: mailto:avant@ville.fr\n")

    def test_fichier_de_reponses_adresse_sans_date_refuse(self):
        result = self.run_assistant("INTERACTIF=0; REP[SIGNALEMENT_CONTACT]=rssi@ville.fr; demander_signalement")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SIGNALEMENT_EXPIRATION", result.stderr)
        self.assertFalse(self.file.exists())

    def test_fichier_de_reponses_sans_adresse_aucune_question(self):
        result = self.run_assistant(
            'INTERACTIF=0; REP[SIGNALEMENT_CONTACT]=""; demander_signalement; echo "date:${REP[SIGNALEMENT_EXPIRATION]-non posée}"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("date:non posée", result.stdout)

    def test_modele_du_fichier_de_reponses_sans_valeur_proposee(self):
        result = bash("modele_reponses")
        self.assertIn("\nSIGNALEMENT_CONTACT=\n", result.stdout)
        self.assertIn("\nSIGNALEMENT_EXPIRATION=\n", result.stdout)

    def verification(self, content):
        if content is not None:
            self.file.parent.mkdir(exist_ok=True)
            self.file.write_text(content, encoding="utf-8")
        result = self.run_assistant(
            'verifier_signalement; echo "OK=$RESULTATS_OK KO=$RESULTATS_KO R=$RESULTATS_REMARQUES"'
        )
        return result.stdout + result.stderr

    def test_verifications_du_bilan(self):
        self.assertIn("OK=0 KO=0 R=1", self.verification(None))
        self.assertIn(
            "OK=0 KO=1 R=0", self.verification(f"Contact: mailto:a@b.fr\nExpires: {day(-1)}T23:59:59+01:00\n")
        )
        output = self.verification(f"Contact: mailto:a@b.fr\nExpires: {day(10)}T23:59:59+01:00\n")
        self.assertIn("OK=0 KO=0 R=1", output)
        self.assertIn("regler-ouverture.sh", output)
        self.assertIn(
            "OK=1 KO=0 R=0", self.verification(f"Contact: mailto:a@b.fr\nExpires: {day(200)}T23:59:59+01:00\n")
        )

    def test_bilan_fichier_ecrit_mais_pas_servi(self):
        # resco-locations.inc adapté à la main, sans l'emplacement security.txt : échec, avec la marche à suivre.
        self.run_assistant("true")
        (self.dir / "snippets" / "resco-locations.inc").write_text("# adapté à la main\n", encoding="utf-8")
        output = self.verification(f"Contact: mailto:a@b.fr\nExpires: {day(200)}T23:59:59+01:00\n")
        self.assertIn("OK=0 KO=1 R=0", output)
        self.assertIn("nginx ne sert pas", output)

    def test_aucun_retire_une_adresse_publiee(self):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text("Contact: mailto:avant@ville.fr\n", encoding="utf-8")
        # À l'écran, adresse publiée proposée entre crochets, réponse « aucun » : le fichier est retiré.
        result = self.run_assistant(
            "INTERACTIF=1; GARDES[SIGNALEMENT_CONTACT]=avant@ville.fr; "
            "demander_signalement <<<'aucun' 2>/dev/null; enregistrer_signalement"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.file.exists())
        self.assertIn("retirée", result.stderr)

    def test_entree_garde_l_adresse_publiee(self):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_text("Contact: mailto:avant@ville.fr\n", encoding="utf-8")
        result = self.run_assistant(
            f"INTERACTIF=1; GARDES[SIGNALEMENT_CONTACT]=avant@ville.fr; GARDES[SIGNALEMENT_EXPIRATION]={day(100)}; "
            "printf '\\n\\n' | { demander_signalement; enregistrer_signalement; } 2>&1"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Contact: mailto:avant@ville.fr", self.file.read_text(encoding="utf-8"))
        self.assertIn(f"Expires: {day(100)}T23:59:59", self.file.read_text(encoding="utf-8"))
