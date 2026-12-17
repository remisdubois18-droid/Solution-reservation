"""Administrateur relié à l'annuaire ou à Microsoft (version 1.0.0).

Aller : la contrainte `staffuser_admin_is_local` (« un administrateur est toujours un compte local ») est retirée. Le
compte de secours est gardé par l'application : il reste toujours au moins un administrateur local actif
(accounts.services.last_local_admin, administration.forms_admin.check_admin_guard).

Retour : la contrainte est remise. Il faut d'abord repasser en compte local les administrateurs reliés à l'annuaire
ou à Microsoft (fiche du compte, « Repasser en compte local »), sinon la base refuse le retour.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0034_textes_du_site"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="staffuser",
            name="staffuser_admin_is_local",
        ),
    ]
