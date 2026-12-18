"""Profils : l'administration élément par élément, et les cinq profils de départ (version 1.4.0).

Choix du propriétaire (18/12/2026) : cinq profils, Administrateur, Gestionnaire, Professeur, Lecteur et DPO.

Aller :
- quatre réglages s'ajoutent à chaque profil (fiches des professeurs, comptes des agents, réglages du site, données
  personnelles), chacun Aucun accès / Lecture / Modification, « Aucun accès » au départ ;
- un profil d'administration reçoit tout en Modification (il garde tous ses droits) ;
- le profil Gestionnaire reçoit les professeurs, les comptes et les réglages en Modification, et toutes les
  coordonnées des familles. Les comptes des variantes créées par la version 1.2.0 (codes « manager-… »,
  « Gestionnaire (aucune coordonnée) »…) passent sur ce profil (« passe-les directement au nouveau profil »), et les
  variantes devenues vides sont supprimées ;
- les profils qui ont exactement les droits du Lecteur voient les fiches des professeurs (Lecture) ;
- le profil DPO est créé (aucun compte ne l'a : seul un administrateur le donne).

Retour : les quatre colonnes restent en base (la version précédente ne les lit pas) ; elle redonne aux gestionnaires
leurs droits de la version 1.3.0 (sans administration) et le DPO devient un lecteur qui a toutes les coordonnées. Les variantes supprimées
ne sont pas recréées (leurs comptes restent sur le profil Gestionnaire, avec toutes les coordonnées).
"""

from django.db import migrations, models

LEVEL_CHOICES = [("none", "Aucun accès"), ("read", "Lecture"), ("write", "Modification")]
LABELS = (
    ("teachers_admin", "fiches des professeurs"),
    ("accounts_admin", "comptes des agents"),
    ("settings_admin", "réglages du site, e-mails et adresses bloquées"),
    ("privacy_admin", "données personnelles des familles et journaux"),
)
ELEMENTS = tuple(name for name, _label in LABELS)

# Copies figées (une migration ne dépend pas du code qui évolue) : droits de la version 1.3.0, et nouveaux droits.
OLD_MANAGER = dict(is_admin=False, bookings="write", availability="write", reports="write", bulk_cancel=True,
                   agendas="seen")
OLD_READER = dict(is_admin=False, bookings="read", availability="read", reports="read", bulk_cancel=False,
                  agendas="seen")
MANAGER = dict(teachers_admin="write", accounts_admin="write", settings_admin="write", privacy_admin="none")
MANAGER_NAME = "Gestionnaire"
MANAGER_DESCRIPTION = (
    "Gère tous les agendas, les professeurs, les comptes (sauf administrateurs et DPO) et les réglages du site "
    "(sauf les textes)."
)
READER_DESCRIPTION = "Consulte tout en lecture et peut réserver un créneau libre."
DPO = dict(
    description="Délégué à la protection des données : demandes des familles, anonymisation, conservation, journaux.",
    order=50, contacts_scope="all", is_admin=False, bookings="read", availability="read", reports="read",
    bulk_cancel=False, agendas="seen", teachers_admin="none", accounts_admin="none", settings_admin="none",
    privacy_admin="write",
)


def free_name(Profile, name):
    candidate, suffix = name, 2
    while Profile.objects.filter(name__iexact=candidate).exists():
        candidate, suffix = f"{name} {suffix}", suffix + 1
    return candidate


def free_code(Profile, code):
    candidate, suffix = code, 2
    while Profile.objects.filter(code=candidate).exists():
        candidate, suffix = f"{code}-{suffix}", suffix + 1
    return candidate


def five_profiles(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    StaffUser = apps.get_model("core", "StaffUser")

    Profile.objects.filter(is_admin=True).update(**dict.fromkeys(ELEMENTS, "write"))

    # Gestionnaire : le profil de départ (code « manager »), sinon sa première variante, sinon un profil créé.
    # Un profil « manager » que l'administrateur a modifié (autres droits) n'est plus le gestionnaire : il est laissé
    # tel quel, sans administration.
    # Seuls le profil de départ et ses variantes créées par la migration 0036 (codes « manager-… ») sont regroupés :
    # un profil créé à la main avec les mêmes droits (« Secrétariat »…) garde ses coordonnées, sans administration.
    old_managers = [
        profile
        for profile in Profile.objects.filter(**OLD_MANAGER).order_by("order", "pk")
        if profile.code == "manager" or profile.code.startswith("manager-")
    ]
    manager = next((profile for profile in old_managers if profile.code == "manager"), None)
    if manager is None and old_managers:
        manager = old_managers[0]
    if manager is None:
        manager = Profile.objects.create(
            code=free_code(Profile, "manager"), name=free_name(Profile, MANAGER_NAME),
            description=MANAGER_DESCRIPTION, order=20, contacts_scope="all", **OLD_MANAGER,
        )
    Profile.objects.filter(pk=manager.pk).update(contacts_scope="all", **MANAGER)
    if manager.description == "Gère les rendez-vous et les disponibilités des agendas qu'il voit.":
        Profile.objects.filter(pk=manager.pk).update(description=MANAGER_DESCRIPTION)
    for variant in old_managers:
        if variant.pk == manager.pk:
            continue
        StaffUser.objects.filter(profile=variant).update(profile=manager)
        if not StaffUser.objects.filter(profile=variant).exists():
            variant.delete()
    # Rôle et coordonnées recopiés dans les comptes (Profile.save ne tourne pas dans une migration).
    StaffUser.objects.filter(profile=manager).update(role="manager", contacts_scope="all")

    # Lecteur : les fiches des professeurs en lecture (« il voit tout en lecture »).
    readers = Profile.objects.filter(**OLD_READER, **dict.fromkeys(ELEMENTS, "none"))
    readers.update(teachers_admin="read")
    Profile.objects.filter(code="reader", description="Consulte les agendas et peut réserver un créneau libre.").update(
        description=READER_DESCRIPTION
    )

    # DPO : créé une seule fois (le code « dpo » peut déjà servir à un profil créé à la main).
    if not Profile.objects.filter(privacy_admin="write", is_admin=False).exists():
        Profile.objects.create(code=free_code(Profile, "dpo"), name=free_name(Profile, "DPO"), **DPO)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0036_profils"),
    ]

    operations = [
        # Colonnes ajoutées « si absentes » et gardées au retour : la version précédente les ignore (valeur par défaut
        # en base), et un retour refusé plus loin (migration 0036) laisse la base utilisable telle quelle.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AddField(
                    model_name="profile",
                    name=name,
                    field=models.CharField(
                        choices=LEVEL_CHOICES, db_default="none", default="none", max_length=8, verbose_name=label,
                    ),
                )
                for name, label in LABELS
            ],
            database_operations=[
                migrations.RunSQL(
                    f"ALTER TABLE core_profile ADD COLUMN IF NOT EXISTS {name} varchar(8) NOT NULL DEFAULT 'none'",
                    migrations.RunSQL.noop,
                )
                for name, _label in LABELS
            ],
        ),
        migrations.RunPython(five_profiles, migrations.RunPython.noop),
    ]
