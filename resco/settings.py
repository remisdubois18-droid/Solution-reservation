"""Configuration de Rendevo.

Toute la configuration propre à un serveur passe par des variables
d'environnement (fichier /etc/resco/resco.env en production, chargé par
systemd). Voir docs/exploitation/configuration.md.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# Une ligne présente mais vide dans resco.env (« RESCO_SMTP_PORT= ») vaut la valeur par défaut, comme une ligne
# absente : le modèle du fichier montre ainsi chaque réglage sans l'imposer (fichier lisible, sans commentaires).
def env(name, default=None):
    value = os.environ.get(name, "")
    return value if value.strip() else default


def env_bool(name, default=False):
    value = env(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "oui", "on"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


# production, recette, dev ou test. Une faute de frappe (« prod ») ferait tourner le service
# comme un poste de développement (clé codée en dur, cookies non sécurisés) : on refuse.
# Absent = production : on échoue du côté sûr (clé secrète obligatoire, cookies sécurisés) plutôt que de
# démarrer en mode développement par oubli. En développement : RESCO_ENV=dev.
RESCO_ENV = env("RESCO_ENV", "production")
if RESCO_ENV not in {"production", "recette", "dev", "test"}:
    raise ImproperlyConfigured(f"RESCO_ENV doit valoir production, recette, dev ou test (reçu : {RESCO_ENV!r}).")
IS_PRODUCTION_LIKE = RESCO_ENV in {"production", "recette"}

DEBUG = env_bool("RESCO_DEBUG", RESCO_ENV == "dev")
# Sur un serveur, le mode de débogage afficherait aux visiteurs le détail des erreurs (réglages, requêtes SQL,
# données des familles) : on refuse de démarrer, comme pour une clé secrète absente.
if DEBUG and IS_PRODUCTION_LIKE:
    raise ImproperlyConfigured(
        "RESCO_DEBUG ne doit jamais valoir vrai en production ni en recette : retirez-le du fichier "
        "d'environnement (ou mettez RESCO_DEBUG=false). En développement, définissez RESCO_ENV=dev."
    )

SECRET_KEY = env("RESCO_SECRET_KEY")
if not SECRET_KEY:
    if IS_PRODUCTION_LIKE:
        raise ImproperlyConfigured(
            "RESCO_SECRET_KEY est obligatoire en production et en recette "
            "(en développement, définissez RESCO_ENV=dev)."
        )
    SECRET_KEY = "dev-seulement-cle-non-secrete-a-ne-jamais-utiliser-en-production"
# Anciennes clés encore acceptées pour VÉRIFIER (jamais pour signer) sessions, liens de réinitialisation et jetons
# signés, le temps d'un changement de clé par prudence (docs/exploitation/configuration.md, RESCO_SECRET_KEY_FALLBACKS).
# Vide par défaut. Après une FUITE, ne jamais y mettre la clé qui a fuité : elle resterait utilisable par un tiers.
SECRET_KEY_FALLBACKS = env_list("RESCO_SECRET_KEY_FALLBACKS", "")

ALLOWED_HOSTS = env_list("RESCO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver")

# Adresse publique du site, utilisée dans les e-mails (sans barre finale).
RESCO_SITE_URL = env("RESCO_SITE_URL", "http://localhost:8000").rstrip("/")

# Page « À propos » : numéro de version (fichier VERSION livré avec le code) et mention de titularité.
# Les noms ne sont jamais devinés : vides par défaut, la page reste correcte sans eux.
try:
    RESCO_VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() or "inconnue"
except OSError:
    RESCO_VERSION = "inconnue"
RESCO_AUTHOR_NAME = env("RESCO_AUTHOR_NAME", "").strip()  # titulaire des droits sur le code original
RESCO_LICENSEE_NAME = env("RESCO_LICENSEE_NAME", "").strip()  # collectivité bénéficiaire de la licence

# Durées fixées par l'installation (même fichier d'environnement que les scripts d'exploitation), reprises telles
# quelles par la page « Confidentialité » et l'extrait des données d'une personne : chaînes brutes, converties et
# contrôlées par core/retention.py (valeur absente ou illisible : durée par défaut de l'installation).
RESCO_BACKUP_KEEP_DAILY = env("RESCO_BACKUP_KEEP_DAILY", "")
RESCO_BACKUP_MAX_AGE_DAYS = env("RESCO_BACKUP_MAX_AGE_DAYS", "")
RESCO_BACKUP_MAX_AGE_OTHER_DAYS = env("RESCO_BACKUP_MAX_AGE_OTHER_DAYS", "")
RESCO_JOURNALD_MAX_RETENTION = env("RESCO_JOURNALD_MAX_RETENTION", "")

# Adresses IP des frontaux/reverse proxies dont on accepte l'en-tête
# X-Forwarded-For pour connaître l'adresse réelle du visiteur.
# Difficulté de l'anti-robot (nombre maximal d'essais demandés au navigateur), voir core/antirobot.py.
RESCO_ANTIROBOT_MAX = int(env("RESCO_ANTIROBOT_MAX", "5000" if RESCO_ENV == "test" else "250000"))

RESCO_TRUSTED_PROXIES = env_list("RESCO_TRUSTED_PROXIES", "127.0.0.1,::1")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "core",
    "accounts",
    "public",
    "personal",
    "staff",
    "administration",
    "notifications",
    "reports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.ClientIpMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "core.middleware.SecurityHeadersMiddleware",
    "core.middleware.StaffIdleTimeoutMiddleware",
    "core.middleware.StaffAreaMiddleware",
    "accounts.middleware.AccountSecurityMiddleware",
    # Aperçu « Voir comme » (core/preview.py) : après tous les contrôles de connexion, qui voient l'administrateur.
    "core.preview.PreviewMiddleware",
    # Profil sans agenda (DPO, version 1.4.2) : ni agenda ni réservations ; après l'aperçu, qui change la personne vue.
    "core.middleware.AgendaAccessMiddleware",
    # En dernier : une adresse « formulaire seulement » ouverte directement reçoit une vraie page, pas une page vide.
    "core.middleware.MethodNotAllowedPageMiddleware",
]

ROOT_URLCONF = "resco.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.site",
                "accounts.context_processors.pending_recovery_codes",
            ],
            "builtins": ["django.templatetags.static", "core.templatetags.resco"],
        },
    },
    {
        # Moteur des e-mails en texte brut : pas d'échappement HTML.
        "NAME": "text",
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "autoescape": False,
            "builtins": ["core.templatetags.resco"],
        },
    },
]

WSGI_APPLICATION = "resco.wsgi.application"
# `manage.py test` : lanceur de Django, avec une liste d'instruments vide au départ (voir resco/test_runner.py).
TEST_RUNNER = "resco.test_runner.RescoTestRunner"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("RESCO_DB_NAME", "resco"),
        "USER": env("RESCO_DB_USER", "postgres" if not IS_PRODUCTION_LIKE else "resco"),
        "PASSWORD": env("RESCO_DB_PASSWORD", ""),
        "HOST": env("RESCO_DB_HOST", "localhost" if not IS_PRODUCTION_LIKE else ""),
        "PORT": env("RESCO_DB_PORT", "5433" if not IS_PRODUCTION_LIKE else "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "ATOMIC_REQUESTS": False,
        # Compilation à la volée (JIT) de PostgreSQL coupée pour les connexions de l'application : sur les rapports,
        # elle coûtait plus (0,5 s par requête) que le calcul lui-même, et aucune requête de l'application n'en
        # profite (constat qualite-code-performance#4). Réglage de session : rien à changer sur le serveur.
        "OPTIONS": {"options": "-c jit=off"},
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "core.StaffUser"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "staff:home"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# Recommandation CNIL 2022 : au moins 12 caractères avec plusieurs types,
# ici renforcée par la double authentification obligatoire.
AUTH_PASSWORD_VALIDATORS = [
    {
        # Le modèle de compte n'a pas de « username » : on compare au nom complet et à l'adresse e-mail.
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "accounts.validators.CharacterClassesValidator"},
    # Listes française et de mots de passe divulgués (hors ligne), mots du site, suites de clavier, nom et adresse de
    # l'agent contenus dans le mot de passe (constat d'audit AUT-02, accounts/validators.py).
    {"NAME": "accounts.validators.WeakPasswordValidator"},
]
# Mots interdits en plus dans les mots de passe des agents (accounts/validators.py) : noms propres au site que les
# réglages ne contiennent pas (quartier, salle, sigle…), séparés par des virgules. Vide par défaut.
RESCO_PASSWORD_FORBIDDEN_WORDS = env_list("RESCO_PASSWORD_FORBIDDEN_WORDS", "")
# Adresse e-mail d'un compte d'agent changée par un tiers (constat d'audit DRO-02, accounts/services.py) :
# - RESCO_EMAIL_CHANGE_ALERT_HOURS : pendant ce nombre d'heures après le changement, tout lien de mot de passe,
#   d'invitation ou d'activation du téléphone envoyé à ce compte, et toute réinitialisation de sa double
#   authentification, sont signalés aux administrateurs (journal et e-mail). 0 : pas d'alerte ;
# - RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS : pendant ce nombre d'heures, ces envois sont refusés à tout autre qu'un
#   administrateur (et « Mot de passe oublié » n'envoie rien). 0 (par défaut) : pas de blocage, fonctionnement inchangé.
RESCO_EMAIL_CHANGE_ALERT_HOURS = int(env("RESCO_EMAIL_CHANGE_ALERT_HOURS", "24"))
RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS = int(env("RESCO_LINKS_BLOCK_AFTER_EMAIL_CHANGE_HOURS", "0"))

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
# En production, collectstatic (scripts/lib/release.sh) écrit dans <version>/static et nginx sert ce dossier.
# Le MÊME dossier doit servir de STATIC_ROOT à l'exécution : ManifestStaticFilesStorage y lit son manifeste,
# sans quoi toutes les pages répondent 500. En développement : var/static.
STATIC_ROOT = Path(env("RESCO_STATIC_ROOT", str(BASE_DIR / ("static" if IS_PRODUCTION_LIKE else "var/static"))))
if IS_PRODUCTION_LIKE:
    # Noms de fichiers empreints : le navigateur peut garder les fichiers un an sans risque de CSS périmé.
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
    }

# Clé servant à fabriquer les liens personnels des familles. Par défaut, SECRET_KEY ; une clé
# dédiée permet de changer SECRET_KEY (rotation) sans invalider les liens déjà envoyés.
RESCO_LINK_KEY = env("RESCO_LINK_KEY", "")

# Clé qui chiffre les secrets de double authentification (TOTP) et hache les codes de secours
# (core/totp_key.py), y compris le secret en cours d'activation gardé en session (core/session_serializer.py).
# Hors de la base : une copie de la base ou une sauvegarde faite après la migration core 0004 ne suffit plus à
# fabriquer les codes des agents (les sauvegardes antérieures, elles, contiennent les secrets en clair :
# docs/securite/mesures.md, limite 2). Obligatoire en production et en recette (contrôle « check --deploy »,
# générée par deploy/install.sh et deploy/upgrade.sh) ; en développement et en test, dérivée de SECRET_KEY
# si elle est vide. RESCO_TOTP_OLD_KEYS : anciennes clés, séparées par des virgules, gardées le temps
# d'une rotation (commande totp_key --rechiffrer).
RESCO_TOTP_KEY = env("RESCO_TOTP_KEY", "")
RESCO_TOTP_OLD_KEYS = env_list("RESCO_TOTP_OLD_KEYS", "")

# Alerte « échecs de connexion inhabituels » de l'onglet « À traiter » (core/login_alerts.py, constat EXP-10) : nombre
# d'échecs de connexion (mot de passe, code de double authentification, tous comptes confondus) sur 24 heures qui ouvre
# l'alerte. 0 : pas d'alerte. À ajuster avec la DSI selon le nombre d'agents (docs/exploitation/configuration.md).
try:
    RESCO_LOGIN_ALERT_FAILURES = max(int(env("RESCO_LOGIN_ALERT_FAILURES", "20")), 0)
except ValueError as error:
    raise ImproperlyConfigured("RESCO_LOGIN_ALERT_FAILURES doit être un nombre entier (exemple : 20).") from error

# --- Sessions et cookies -------------------------------------------------
SESSION_COOKIE_NAME = "resco_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 8 * 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
# Format des sessions (en base) : JSON de Django, avec le secret TOTP en cours d'activation chiffré par RESCO_TOTP_KEY
# (core/session_serializer.py).
SESSION_SERIALIZER = "core.session_serializer.SessionSerializer"
# Moteur : sessions en base (celui de Django), qui reporte la nouvelle clé d'une session renouvelée sur la trace des
# sessions d'agents ouvertes (core/session_store.py, limite de sessions simultanées : accounts/sessions.py).
SESSION_ENGINE = "core.session_store"
CSRF_COOKIE_NAME = "resco_csrf"
# Cookie de protection des formulaires effacé à la fermeture du navigateur (Django le garde un an par défaut) : il n'a
# pas à durer plus que la visite. Un formulaire rouvert après un redémarrage du navigateur est refusé avec la page
# « Formulaire expiré », qui dit de recharger la page (audit rgpd-donnees#10).
CSRF_COOKIE_AGE = None
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "core.views.csrf_failure"

if IS_PRODUCTION_LIKE:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Préfixe « __Host- » (constat d'audit AUT-11, ASVS 3.4.4) : le navigateur n'accepte ces cookies que posés par ce
    # site même, en HTTPS, sur le chemin « / » et sans attribut Domain. Un autre sous-domaine de la collectivité ne peut
    # donc pas imposer une session ou un jeton de formulaire du même nom (HSTS ne couvre pas les sous-domaines). Les
    # conditions sont remplies : Secure ci-dessus, chemin « / » et aucun domaine (réglages par défaut de Django). En
    # développement et en test (HTTP), les noms restent sans préfixe, que le navigateur refuserait sans HTTPS.
    SESSION_COOKIE_NAME = "__Host-resco_session"
    CSRF_COOKIE_NAME = "__Host-resco_csrf"
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("RESCO_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(env("RESCO_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    CSRF_TRUSTED_ORIGINS = [RESCO_SITE_URL]

SECURE_CONTENT_TYPE_NOSNIFF = True
# « same-origin » et non « no-referrer » : avec « no-referrer », Chrome et Firefox envoient
# « Origin: null » pour les formulaires POST, et Django rejette alors tous les formulaires
# (protection CSRF). Aucun en-tête Referer n'est envoyé vers un autre site dans les deux cas.
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Messagerie ----------------------------------------------------------
DEFAULT_FROM_EMAIL = env("RESCO_MAIL_FROM", "Conservatoire <noreply@localhost>")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_HOST = env("RESCO_SMTP_HOST", "localhost")
EMAIL_PORT = int(env("RESCO_SMTP_PORT", "587"))
EMAIL_HOST_USER = env("RESCO_SMTP_USER", "")
EMAIL_HOST_PASSWORD = env("RESCO_SMTP_PASSWORD", "")
EMAIL_USE_TLS = env_bool("RESCO_SMTP_STARTTLS", EMAIL_PORT == 587)
EMAIL_USE_SSL = env_bool("RESCO_SMTP_SSL", EMAIL_PORT == 465)
# Délai d'attente de chaque commande SMTP (MET-04) : 20 s ne suffisaient pas à un relais lent, qui gardait le message
# (et le remettait) pendant que l'application notait un échec puis le renvoyait. Un délai dépassé arrête aussi l'envoi
# pour l'exécution en cours (notifications/services.py, _send_batch).
EMAIL_TIMEOUT = 60

# --- Alertes par e-mail (audit EXP-02 et EXP-04) -------------------------------------------------------------------
# Adresses qui reçoivent les alertes EN PLUS des administrateurs actifs, séparées par des virgules (vide par défaut :
# administrateurs actifs seulement). Aucune adresse n'est fixée par l'application : à donner par la DSI et le RSSI.
# - RESCO_SECURITY_ALERT_EMAILS : événements de sécurité graves (core/security_alerts.py), mis en file d'e-mails ;
# - RESCO_OPS_ALERT_EMAILS : tâche planifiée en échec (sauvegarde, envoi des e-mails, purge), envoyé directement par
#   le relais SMTP ci-dessus, sans passer par la file (manage.py unit_failure_alert, unité resco-alerte@.service).
RESCO_SECURITY_ALERT_EMAILS = env_list("RESCO_SECURITY_ALERT_EMAILS")
RESCO_OPS_ALERT_EMAILS = env_list("RESCO_OPS_ALERT_EMAILS")


def _env_count(name, default):
    """Nombre entier positif ou nul lu dans resco.env ; une valeur illisible vaut la valeur par défaut (le site
    démarre toujours)."""
    try:
        return max(0, int(env(name, str(default))))
    except ValueError:
        return default


# Plafond d'alertes de sécurité envoyées par heure (les suivantes restent comptées dans /sante et au journal).
RESCO_SECURITY_ALERT_MAX_PER_HOUR = _env_count("RESCO_SECURITY_ALERT_MAX_PER_HOUR", 20)

if RESCO_ENV == "dev" and not env("RESCO_SMTP_HOST"):
    # En développement, les e-mails sont écrits dans var/mail au lieu d'être envoyés.
    EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
    EMAIL_FILE_PATH = BASE_DIR / "var" / "mail"
else:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

# --- Annuaire LDAP (facultatif) ------------------------------------------
# Connexion des agents avec le mot de passe de l'annuaire de la collectivité (Active Directory ou OpenLDAP).
# RESCO_LDAP_URI vide (cas par défaut) = fonction ABSENTE : pages de connexion par l'annuaire en 404, aucun lien,
# rien dans /sante (seul « Repasser en local » reste possible dans l'administration pour un compte encore relié).
# Les valeurs sont lues TELLES QUELLES (chaîne vide si la variable est absente) : aucune conversion ni
# validation ici, pour qu'une faute de frappe dans cette option ne puisse jamais empêcher le site de démarrer.
# C'est accounts/directory.py qui convertit, borne et signale les valeurs fautives (la fonction reste alors
# fermée). Description : docs/cadrage/05-connexion-annuaire.md, section 5.
RESCO_LDAP_URI = env("RESCO_LDAP_URI", "")
RESCO_LDAP_CA_FILE = env("RESCO_LDAP_CA_FILE", "")
# « non » : liaison sans chiffrement (ldap://, sans StartTLS), seulement par décision écrite de la DSI ; les mots de
# passe des agents circulent alors en clair sur le réseau. Vide ou « oui » : chiffrement vérifié obligatoire.
RESCO_LDAP_TLS = env("RESCO_LDAP_TLS", "")
RESCO_LDAP_BIND_DN = env("RESCO_LDAP_BIND_DN", "")
# Le nom contient « PASS » : Django masque cette valeur dans ses rapports d'erreur.
RESCO_LDAP_BIND_PASSWORD = env("RESCO_LDAP_BIND_PASSWORD", "")
RESCO_LDAP_BASE_DN = env("RESCO_LDAP_BASE_DN", "")
RESCO_LDAP_USER_FILTER = env("RESCO_LDAP_USER_FILTER", "")
RESCO_LDAP_LOGIN_ATTRIBUTE = env("RESCO_LDAP_LOGIN_ATTRIBUTE", "")
# Seuil et fenêtre de verrouillage de l'annuaire, fournis par la DSI (restent des chaînes ici).
RESCO_LDAP_AD_LOCKOUT_THRESHOLD = env("RESCO_LDAP_AD_LOCKOUT_THRESHOLD", "")
RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES = env("RESCO_LDAP_AD_LOCKOUT_WINDOW_MINUTES", "")

# --- Fournisseur d'identité OpenID Connect (facultatif) --------------------
# Connexion des agents avec leur compte Microsoft de la collectivité (Microsoft Entra ID).
# RESCO_OIDC_ISSUER vide (cas par défaut) = fonction ABSENTE : pages en 404, aucun lien ni texte, rien dans /sante.
# Valeurs lues TELLES QUELLES, comme pour l'annuaire : accounts/oidc.py les contrôle (une valeur fautive ferme la
# fonction, elle n'empêche jamais le site de démarrer). Description : docs/cadrage/06-connexion-oidc.md, section 2.
RESCO_OIDC_ISSUER = env("RESCO_OIDC_ISSUER", "")
RESCO_OIDC_CLIENT_ID = env("RESCO_OIDC_CLIENT_ID", "")
# Le nom contient « SECRET » : Django masque cette valeur dans ses rapports d'erreur.
RESCO_OIDC_CLIENT_SECRET = env("RESCO_OIDC_CLIENT_SECRET", "")
RESCO_OIDC_TENANT_ID = env("RESCO_OIDC_TENANT_ID", "")
RESCO_OIDC_TRUST_MFA = env("RESCO_OIDC_TRUST_MFA", "")
RESCO_OIDC_CA_FILE = env("RESCO_OIDC_CA_FILE", "")
RESCO_OIDC_PROXY = env("RESCO_OIDC_PROXY", "")
RESCO_OIDC_SECRET_EXPIRES = env("RESCO_OIDC_SECRET_EXPIRES", "")

# --- Journalisation (vers journald en production) ------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    # Les jetons (liens personnels, invitations, réinitialisations, activations de l'annuaire) ne doivent jamais
    # apparaître dans les journaux.
    "filters": {
        "mask_tokens": {"()": "core.logging.MaskTokensFilter"},
        # Nom de site inconnu (robots qui visitent l'adresse IP) : une ligne d'avertissement, sans trace.
        "single_line": {"()": "core.logging.SingleLineWarningFilter"},
    },
    "formatters": {"simple": {"format": "%(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple", "filters": ["mask_tokens"]}},
    "root": {"handlers": ["console"], "level": env("RESCO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.security.DisallowedHost": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
            "filters": ["single_line"],
        },
    },
}

if RESCO_ENV == "test":
    # Tests : la console n'affiche que les messages ERROR (racine, django.security, django.request…), pour que les
    # échecs ressortent du résultat. Le seuil est posé sur le gestionnaire et non sur les journaux : les tests qui
    # captent un message (assertLogs ou gestionnaire ajouté) le reçoivent toujours.
    LOGGING["handlers"]["console"]["level"] = "ERROR"
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
