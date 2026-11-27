"""Ligne de lancement de gunicorn (deploy/systemd/resco.service), lue par le gunicorn réellement épinglé.

Une option renommée ou retirée par une nouvelle version de gunicorn empêcherait le service de démarrer après la mise à
jour : chaque option est donc analysée ici par l'analyseur de gunicorn lui-même, puis comparée à ce qu'attendent nginx
(adresse d'écoute, délai de lecture) et systemd (délai d'arrêt).
"""

import re
import shlex
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase
from gunicorn.config import Config

REPO = Path(settings.BASE_DIR)


def unit_lines(name):
    text = (REPO / "deploy" / "systemd" / name).read_text(encoding="utf-8")
    return text.replace("\\\n", " ").splitlines()


def unit_value(name, key):
    values = [line.split("=", 1)[1] for line in unit_lines(name) if line.startswith(f"{key}=")]
    if len(values) != 1:
        raise AssertionError(f"{key} doit apparaître une fois dans {name} : {values}")
    return values[0]


class GunicornServiceLineTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        words = shlex.split(unit_value("resco.service", "ExecStart"))
        cls.program, arguments = words[0], words[1:]
        cfg = Config()
        try:
            args = cfg.parser().parse_args(arguments)
        except SystemExit as error:  # option inconnue de cette version de gunicorn
            raise AssertionError(f"gunicorn refuse la ligne ExecStart de resco.service : {arguments}") from error
        for key, value in vars(args).items():
            if value is not None and key != "args":
                cfg.set(key.lower(), value)
        cls.cfg, cls.application = cfg, args.args

    def test_programme_et_application(self):
        self.assertEqual(self.program, "/opt/resco/current/venv/bin/gunicorn")
        self.assertEqual(self.application, ["resco.wsgi:application"])

    def test_reglages_du_service(self):
        cfg = self.cfg
        self.assertEqual(cfg.worker_class_str, "sync")
        self.assertEqual((cfg.workers, cfg.timeout, cfg.graceful_timeout), (3, 30, 30))
        self.assertEqual((cfg.max_requests, cfg.max_requests_jitter), (1000, 100))
        self.assertEqual(
            (cfg.limit_request_line, cfg.limit_request_fields, cfg.limit_request_field_size), (4094, 50, 8190)
        )
        self.assertEqual((cfg.errorlog, cfg.loglevel, cfg.capture_output), ("-", "info", True))
        # Pas de journal d'accès : il contiendrait les liens personnels (jetons) ; nginx les journalise masqués.
        self.assertIsNone(cfg.accesslog)
        # Pas d'interface de pilotage : le service ne peut rien écrire sur le disque.
        self.assertTrue(cfg.control_socket_disable)

    def test_accord_avec_nginx(self):
        http = (REPO / "deploy" / "nginx" / "resco-http.inc").read_text(encoding="utf-8")
        locations = (REPO / "deploy" / "nginx" / "resco-locations.inc").read_text(encoding="utf-8")
        upstream = re.search(r"upstream resco_app \{\s*server ([^;]+);", http)
        self.assertEqual(self.cfg.bind, [upstream.group(1)])
        # nginx doit attendre un peu plus longtemps que gunicorn avant d'abandonner la requête.
        read_timeout = int(re.search(r"^proxy_read_timeout (\d+)s;", locations, re.M).group(1))
        self.assertGreater(read_timeout, self.cfg.timeout)
        # nginx est sur la même machine : gunicorn le croit pour X-Forwarded-Proto (comme l'application).
        self.assertIn("127.0.0.1", self.cfg.forwarded_allow_ips)
        self.assertEqual(self.cfg.secure_scheme_headers.get("X-FORWARDED-PROTO"), "https")

    def test_accord_avec_systemd(self):
        self.assertEqual(unit_value("resco.service", "Type"), "notify")
        self.assertEqual(unit_value("resco.service", "ExecReload"), "/bin/kill -s HUP $MAINPID")
        # L'arrêt laisse aux processus le temps de finir leur requête avant que systemd ne les tue.
        stop_seconds = int(unit_value("resco.service", "TimeoutStopSec"))
        self.assertGreater(stop_seconds, self.cfg.graceful_timeout)
