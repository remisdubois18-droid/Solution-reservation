"""Profils de droits (version 1.2.0).

Aller : crée la table des profils et donne un profil à chaque compte, qui garde EXACTEMENT ses droits. Les quatre
profils de départ reprennent les quatre rôles (Administrateur, Gestionnaire, Professeur, Lecteur), avec le droit aux
coordonnées le plus fréquent parmi les comptes de ce rôle. Un compte dont le droit aux coordonnées diffère reçoit une
variante, par exemple « Gestionnaire (toutes les coordonnées) ». Les colonnes rôle et coordonnées des comptes restent
remplies (déduites du profil) : une version précédente du code, relancée sur cette base, retrouve les mêmes droits.

Retour : la table des profils et la colonne « profil » des comptes sont supprimées ; rôle et coordonnées restent.
Le retour est REFUSÉ (sans rien modifier) tant qu'un compte a un profil dont les réglages ne sont pas exactement
ceux d'un des quatre rôles : la version précédente lui donnerait les droits de son rôle, parfois plus larges (par
exemple un profil « Accueil » qui ne modifie pas les disponibilités redeviendrait « Gestionnaire »). Donnez d'abord
à ces comptes l'un des quatre profils de départ.
"""

from collections import Counter

import django.db.models.deletion
from django.db import migrations, models


# Copie figée de core.models.DEFAULT_PROFILES (une migration ne dépend pas du code qui évolue).
DEFAULTS = {
    "admin": ("Administrateur", "Tous les droits, y compris l'administration du site.", 10,
              dict(is_admin=True, bookings="write", availability="write", reports="write", bulk_cancel=True,
                   agendas="seen")),
    "manager": ("Gestionnaire", "Gère les rendez-vous et les disponibilités des agendas qu'il voit.", 20,
                dict(is_admin=False, bookings="write", availability="write", reports="write", bulk_cancel=True,
                     agendas="seen")),
    "professor": ("Professeur", "Gère son agenda ; consulte ceux de ses collègues choisis dans son compte.", 30,
                  dict(is_admin=False, bookings="write", availability="write", reports="read", bulk_cancel=False,
                       agendas="own")),
    "reader": ("Lecteur", "Consulte les agendas et peut réserver un créneau libre.", 40,
               dict(is_admin=False, bookings="read", availability="read", reports="read", bulk_cancel=False,
                    agendas="seen")),
}
SCOPE_LABELS = {"none": "aucune coordonnée", "own": "coordonnées de ses rendez-vous", "all": "toutes les coordonnées"}
# Coordonnées du profil de départ quand aucun compte n'a ce rôle : celles que proposaient createadmin (administrateur)
# et « Ajouter un professeur » (professeur).
FIRST_SCOPE = {"admin": "all", "manager": "none", "professor": "own", "reader": "none"}


def refuse_custom_profiles(apps, schema_editor):
    """Retour arrière : refusé si un compte perdrait les limites de son profil (voir la docstring du module)."""
    StaffUser = apps.get_model("core", "StaffUser")
    rights = tuple(DEFAULTS["admin"][3])
    names = []
    for account in StaffUser.objects.select_related("profile").exclude(profile=None).order_by("full_name"):
        expected = DEFAULTS.get(account.role, DEFAULTS["reader"])[3]
        if any(getattr(account.profile, right) != expected[right] for right in rights):
            names.append(f"{account.full_name} (profil « {account.profile.name} »)")
    if names:
        raise RuntimeError(
            "Retour à la version précédente refusé : ces comptes ont un profil qui ne correspond à aucun des quatre "
            "rôles de la version précédente, qui leur donnerait des droits différents : "
            + ", ".join(names[:20])
            + (" …" if len(names) > 20 else "")
            + ". Donnez-leur d'abord l'un des quatre profils de départ (Administration → Comptes → fiche du compte), "
            "puis relancez le retour arrière. Rien n'a été modifié."
        )


def give_profiles(apps, schema_editor):
    Profile = apps.get_model("core", "Profile")
    StaffUser = apps.get_model("core", "StaffUser")
    pairs = Counter(StaffUser.objects.values_list("role", "contacts_scope"))
    for role, (name, description, order, rights) in DEFAULTS.items():
        scopes = [scope for (r, scope), _n in sorted(pairs.items(), key=lambda item: -item[1]) if r == role]
        main = scopes[0] if scopes else FIRST_SCOPE[role]
        profiles = {main: Profile.objects.create(code=role, name=name, description=description, order=order,
                                                 contacts_scope=main, **rights)}
        for scope in scopes[1:]:
            profiles[scope] = Profile.objects.create(
                code=f"{role}-{scope}", name=f"{name} ({SCOPE_LABELS[scope]})", description=description,
                order=order + 1, contacts_scope=scope, **rights,
            )
        for scope, profile in profiles.items():
            StaffUser.objects.filter(role=role, contacts_scope=scope).update(profile=profile)
    # Rôle inconnu (ne devrait pas exister) : droits du profil Lecteur.
    leftover = StaffUser.objects.filter(profile__isnull=True)
    if leftover.exists():
        reader = Profile.objects.get(code="reader")
        leftover.update(profile=reader, role="reader", contacts_scope=reader.contacts_scope)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0035_administrateur_annuaire"),
    ]

    operations = [
        migrations.CreateModel(
            name="Profile",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "code",
                    models.SlugField(max_length=40, unique=True, verbose_name="code"),
                ),
                (
                    "name",
                    models.CharField(
                        max_length=60, unique=True, verbose_name="nom du profil"
                    ),
                ),
                (
                    "description",
                    models.CharField(
                        blank=True, default="", max_length=250, verbose_name="pour qui"
                    ),
                ),
                (
                    "order",
                    models.PositiveSmallIntegerField(default=100, verbose_name="ordre"),
                ),
                (
                    "is_admin",
                    models.BooleanField(
                        default=False, verbose_name="administration du site"
                    ),
                ),
                (
                    "bookings",
                    models.CharField(
                        choices=[
                            ("none", "Aucun accès"),
                            ("read", "Lecture"),
                            ("write", "Modification"),
                        ],
                        default="read",
                        max_length=8,
                        verbose_name="rendez-vous des familles",
                    ),
                ),
                (
                    "availability",
                    models.CharField(
                        choices=[
                            ("none", "Aucun accès"),
                            ("read", "Lecture"),
                            ("write", "Modification"),
                        ],
                        default="read",
                        max_length=8,
                        verbose_name="disponibilités et créneaux personnels",
                    ),
                ),
                (
                    "contacts_scope",
                    models.CharField(
                        choices=[
                            ("none", "Aucune coordonnée"),
                            ("own", "Coordonnées de ses rendez-vous"),
                            ("all", "Toutes les coordonnées"),
                        ],
                        default="none",
                        max_length=8,
                        verbose_name="coordonnées des familles",
                    ),
                ),
                (
                    "reports",
                    models.CharField(
                        choices=[
                            ("none", "Aucun accès"),
                            ("read", "Lecture"),
                            ("write", "Modification"),
                        ],
                        default="read",
                        max_length=8,
                        verbose_name="statistiques",
                    ),
                ),
                (
                    "bulk_cancel",
                    models.BooleanField(
                        default=False,
                        verbose_name="annuler plusieurs rendez-vous en une fois",
                    ),
                ),
                (
                    "agendas",
                    models.CharField(
                        choices=[
                            ("seen", "Tous les agendas qu'il voit"),
                            ("own", "Son agenda et ceux qu'il gère en plus"),
                        ],
                        default="seen",
                        max_length=8,
                        verbose_name="agendas qu'il modifie",
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "profil",
                "ordering": ["order", "name"],
            },
        ),
        migrations.AddField(
            model_name="staffuser",
            name="profile",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="accounts",
                to="core.profile",
                verbose_name="profil",
            ),
        ),
        migrations.RunPython(give_profiles, refuse_custom_profiles),
    ]
