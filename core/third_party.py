"""Composants tiers livrés avec Rendevo et leurs licences (page « Composants tiers »).

Résumé lisible de THIRD-PARTY-NOTICES.md, qui reste le document de référence (textes complets
des licences, détails et réserves). Cette liste est tenue à la main : les tests
(core/tests/test_about.py) vérifient qu'elle correspond exactement aux paquets épinglés dans
requirements.txt et qu'elle reprend les versions du tableau §3 de THIRD-PARTY-NOTICES.md. Ajouter
ou mettre à jour une dépendance oblige donc à compléter ces trois fichiers ensemble.
"""

import re
from dataclasses import dataclass

_SPDX_EXPRESSION = re.compile(r"[A-Za-z0-9.+-]+(?: OR [A-Za-z0-9.+-]+)*")


@dataclass(frozen=True)
class Component:
    name: str
    version: str
    role: str
    license: str  # expression SPDX, ou description quand la licence n'a pas d'identifiant SPDX
    holder: str

    @property
    def spdx_ids(self):
        """Identifiants SPDX de la licence (pour les liens vers spdx.org), ou liste vide quand la
        licence est une description en français sans identifiant SPDX. « A OR B » : au choix."""
        if not _SPDX_EXPRESSION.fullmatch(self.license):
            return []
        return [word for word in self.license.split() if word != "OR"]


# Bibliothèques Python installées depuis wheelhouse/ (une ligne par paquet de requirements.txt).
PYTHON_PACKAGES = (
    Component("Django", "5.2.20", "cadre applicatif", "BSD-3-Clause", "Django Software Foundation et contributeurs"),
    Component(
        "asgiref", "3.12.1", "dépendance de Django", "BSD-3-Clause", "Django Software Foundation et contributeurs"
    ),
    Component("sqlparse", "0.6.1", "dépendance de Django", "BSD-3-Clause", "Andi Albrecht"),
    Component("psycopg", "3.2.13", "pilote PostgreSQL", "LGPL-3.0-only", "Daniele Varrazzo et l'équipe Psycopg"),
    Component(
        "psycopg-binary", "3.2.13", "partie compilée de psycopg", "LGPL-3.0-only",
        "Daniele Varrazzo et l'équipe Psycopg",
    ),
    Component(
        "argon2-cffi", "25.1.0", "hachage des mots de passe (Argon2id)", "MIT",
        "Hynek Schlawack et contributeurs",
    ),
    Component(
        "argon2-cffi-bindings", "26.1.0", "partie compilée d'argon2-cffi", "MIT",
        "Hynek Schlawack et contributeurs",
    ),
    Component("cffi", "2.1.1", "dépendance d'argon2-cffi-bindings", "MIT-0", "Armin Rigo, Maciej Fijalkowski"),
    Component("pycparser", "3.11", "dépendance de cffi", "BSD-3-Clause", "Eli Bendersky"),
    Component("gunicorn", "27.0.1", "serveur d'application", "MIT", "Benoît Chesneau, Paul J. Davis"),
    Component("segno", "1.6.6", "codes QR de la double authentification", "BSD-3-Clause", "Lars Heuer"),
    Component(
        "ldap3", "2.9.1", "connexion facultative des agents par l'annuaire (LDAP)", "LGPL-3.0-or-later",
        "Giovanni Cannata et contributeurs",
    ),
    Component("pyasn1", "0.6.5", "dépendance de ldap3", "BSD-2-Clause", "Ilya Etingof"),
    Component(
        "markdown-it-py", "4.4.0", "affichage des guides d'utilisation dans l'aide", "MIT",
        "ExecutableBookProject ; markdown-it : Vitaly Puzrin, Alex Kocharin",
    ),
    Component(
        "mdurl", "0.1.2", "dépendance de markdown-it-py", "MIT",
        "Vitaly Puzrin, Alex Kocharin, Taneli Hukkinen ; Joyent, Inc. et contributeurs de node.js",
    ),
)

# Composants inclus à l'intérieur des roues ci-dessus ou repris dans le code (THIRD-PARTY-NOTICES.md §3, §6, §7.3
# et §7.4 ; les éléments de la roue Django qui ne sont pas utilisés, listés au §7.4, ne sont pas repris ici).
EMBEDDED = (
    Component(
        "Code repris de la bibliothèque standard de Python", "", "dans Django", "PSF-2.0",
        "Python Software Foundation",
    ),
    Component(
        "libpq (client PostgreSQL)", "17", "dans psycopg-binary", "PostgreSQL",
        "PostgreSQL Global Development Group ; Regents of the University of California",
    ),
    Component("OpenSSL", "3.5.4", "dans psycopg-binary", "Apache-2.0", "The OpenSSL Project Authors"),
    Component(
        "OpenLDAP (libldap, liblber)", "", "dans psycopg-binary", "OLDAP-2.8",
        "The OpenLDAP Foundation et contributeurs",
    ),
    Component(
        "MIT Kerberos 5", "1.15.1", "dans psycopg-binary", "licences permissives du MIT et de contributeurs",
        "Massachusetts Institute of Technology et autres",
    ),
    Component(
        "com_err", "", "dans psycopg-binary", "licence permissive du MIT Student Information Processing Board",
        "MIT Student Information Processing Board",
    ),
    Component(
        "Cyrus SASL", "2.1.28", "dans psycopg-binary", "licence BSD de Carnegie Mellon University",
        "Carnegie Mellon University",
    ),
    Component(
        "PCRE", "8.32", "dans psycopg-binary", "BSD-3-Clause",
        "Philip Hazel, University of Cambridge ; Zoltan Herczeg ; Google",
    ),
    Component("keyutils (libkeyutils)", "1.5.8", "dans psycopg-binary", "LGPL-2.1-or-later", "Red Hat, Inc."),
    Component("libselinux", "", "dans psycopg-binary", "domaine public", "NSA, projet SELinux"),
    Component("libffi", "", "dans cffi", "MIT", "Anthony Green, Red Hat et autres"),
    Component(
        "Argon2 (implémentation de référence)", "", "dans argon2-cffi-bindings", "CC0-1.0 OR Apache-2.0",
        "D. Dinu, D. Khovratovich, J.-P. Aumasson, S. Neves",
    ),
    Component("Lucide (tracés de quelques icônes)", "", "dans le code de l'interface", "ISC", "Lucide Contributors"),
    Component("Feather (dont est issu Lucide)", "", "dans le code de l'interface", "MIT", "Cole Bemis"),
)
