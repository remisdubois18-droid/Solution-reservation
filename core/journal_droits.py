"""Journal des droits changés par une migration (audit RGP-09).

La mise à jour 1.4.0 (core/migrations/0037_profils_administration.py) a donné toutes les coordonnées des familles aux
gestionnaires sans écrire au journal de sécurité quels comptes étaient touchés : impossible ensuite de dire à qui un
droit avait été donné, ni de le reprendre compte par compte. Toute FUTURE migration qui change des droits (profil d'un
compte, droits d'un profil, rôle, coordonnées, agendas) doit utiliser cet outil, qui inscrit au journal de sécurité
une ligne par compte dont les droits ont changé, avec l'avant et l'après.

Usage dans une migration (modèles historiques : `apps`, jamais les modèles du code) :

    from core.journal_droits import RightsJournal

    def forwards(apps, schema_editor):
        journal = RightsJournal(apps, "0042_nom_de_la_migration", "Gestionnaires : coordonnées limitées")
        journal.snapshot()
        ...  # les changements de droits
        journal.record()

    operations = [migrations.RunPython(forwards, backwards)]

Le retour arrière (`backwards`) s'écrit de même : ses lignes disent ce qui a été rendu. Rien n'est écrit pour un
compte dont les droits n'ont pas changé. Les lignes (type « rights_migration ») se lisent dans Administration →
Journal de sécurité, et sont purgées comme le reste du journal (SiteSettings.log_retention_months).
Test : core/tests/test_journal_droits.py.
"""

EVENT_KIND = "rights_migration"

# Champs du compte et du profil qui font ses droits (core.models.StaffUser, core.models.Profile, PROFILE_RIGHTS).
# Un champ absent du modèle historique (migration plus ancienne que lui) est simplement ignoré.
ACCOUNT_FIELDS = ("is_active", "role", "contacts_scope", "all_teachers", "teacher_id", "profile_id", "can_edit_texts")
# Relations multiples du compte : professeurs de son périmètre (agendas choisis) et agendas gérés en plus.
ACCOUNT_RELATIONS = ("perimeter", "extra_managed")
PROFILE_FIELDS = (
    "name",
    "is_admin",
    "contacts_scope",
    "bookings",
    "availability",
    "reports",
    "bulk_cancel",
    "agendas",
    "teachers_admin",
    "accounts_admin",
    "settings_admin",
    "privacy_admin",
)


def _fields(model, names):
    present = {field.attname for field in model._meta.concrete_fields} | {f.name for f in model._meta.concrete_fields}
    return [name for name in names if name in present]


class RightsJournal:
    """Photographie les droits de chaque compte, puis inscrit au journal de sécurité ceux qui ont changé."""

    def __init__(self, apps, migration, reason):
        self.StaffUser = apps.get_model("core", "StaffUser")
        self.Profile = apps.get_model("core", "Profile")
        self.SecurityEvent = apps.get_model("core", "SecurityEvent")
        self.migration = migration
        self.reason = reason
        self.before = None

    def rights(self):
        """{identifiant du compte: {droit: valeur}} pour tous les comptes, profil compris (droits effectifs)."""
        account_fields = _fields(self.StaffUser, ACCOUNT_FIELDS)
        profile_fields = _fields(self.Profile, PROFILE_FIELDS)
        profiles = {
            row["pk"]: {f"profil.{name}": row[name] for name in profile_fields}
            for row in self.Profile.objects.values("pk", *profile_fields)
        }
        relations = {}
        for name in ACCOUNT_RELATIONS:
            fields = {field.name: field for field in self.StaffUser._meta.many_to_many}
            if name not in fields:  # relation absente du modèle historique
                continue
            field = fields[name]
            through = field.remote_field.through
            source, target = field.m2m_field_name(), field.m2m_reverse_field_name()
            for owner, other in through.objects.order_by(source, target).values_list(f"{source}_id", f"{target}_id"):
                relations.setdefault(owner, {}).setdefault(name, []).append(other)
        result = {}
        for row in self.StaffUser.objects.order_by("pk").values("pk", *account_fields):
            pk = row.pop("pk")
            extra = {name: relations.get(pk, {}).get(name, []) for name in ACCOUNT_RELATIONS}
            result[pk] = {**row, **extra, **profiles.get(row.get("profile_id"), {})}
        return result

    def snapshot(self):
        self.before = self.rights()
        return self.before

    def record(self):
        """Une ligne au journal de sécurité par compte dont les droits ont changé depuis snapshot(). Renvoie leur
        nombre. Un compte créé entre-temps n'a pas d'« avant » ; un compte supprimé n'a pas d'« après »."""
        if self.before is None:
            raise RuntimeError("RightsJournal.record() sans snapshot() préalable.")
        after = self.rights()
        events = []
        for pk in sorted(set(self.before) | set(after)):
            old, new = self.before.get(pk, {}), after.get(pk, {})
            changed = sorted(key for key in set(old) | set(new) if old.get(key) != new.get(key))
            if not changed:
                continue
            events.append(
                self.SecurityEvent(
                    kind=EVENT_KIND,
                    user_id=pk if pk in after else None,
                    detail={
                        "migration": self.migration,
                        "reason": self.reason,
                        "account": pk,
                        "before": {key: old.get(key) for key in changed},
                        "after": {key: new.get(key) for key in changed},
                    },
                )
            )
        self.SecurityEvent.objects.bulk_create(events)
        return len(events)
