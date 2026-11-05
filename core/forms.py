"""Outils communs aux formulaires de l'espace agents : accessibilité des champs et résumé d'erreurs.

Une seule copie, partagée par l'administration (administration/forms_admin.py, forms_availability.py, forms_rgpd.py,
views_blocklist.py), les rapports (reports/forms.py) et les pages de connexion (accounts.forms.AccessibleForm). Avant,
chacun en avait la sienne et elles commençaient à diverger (constat qualite-code-performance#8) : une correction
d'accessibilité faite dans l'une ne profitait pas aux autres. Les anciens chemins d'import
(administration.forms_admin.AccessibleFormMixin, accounts.forms.AccessibleForm…) restent valables.

Le résumé d'erreurs de staff (staff.forms.ErrorSummaryMixin) reste à part : il ne relie pas les champs et traite
autrement les champs cachés (message « formulaire plus à jour ») ; le fondre ici changerait ses pages.
"""


class AccessibleFormMixin:
    """Relie chaque champ à son aide et à son erreur, et prépare le résumé d'erreurs.

    Les identifiants posés ici (`aide-<champ>`, `erreur-<champ>`) sont ceux que les gabarits de champ
    (administration/admin_field.html, reports/_field.html) donnent aux blocs d'aide et d'erreur. Pour un groupe de
    cases ou de boutons radio, c'est le <fieldset> du gabarit qui porte ce lien : le champ n'en reçoit pas.

    Erreurs générales (qui ne concernent aucun champ) : deux présentations existent, selon le gabarit du résumé.
    - `general_errors_in_list = False` (administration) : error_list() ne donne que les erreurs de champ, et le
      gabarit affiche general_errors() à part ;
    - `general_errors_in_list = True` (rapports) : error_list() les donne aussi, sous la forme ("", "", message).
    Chaque erreur apparaît ainsi une fois et une seule dans le résumé.
    """

    general_errors_in_list = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._link_fields()

    def full_clean(self):
        super().full_clean()
        self._link_fields()

    def add_error(self, field, error):
        # Les vues ajoutent parfois une erreur après la validation : il faut alors relier le champ.
        super().add_error(field, error)
        self._link_fields()

    def _link_fields(self):
        errors = self._errors or {}
        for name, field in self.fields.items():
            if field.widget.use_fieldset:
                # Cases à cocher et boutons radio : c'est le <fieldset> du gabarit qui est relié.
                continue
            html_name = self.add_prefix(name)
            described_by = []
            if field.help_text:
                described_by.append(f"aide-{html_name}")
            if name in errors:
                described_by.append(f"erreur-{html_name}")
                field.widget.attrs["aria-invalid"] = "true"
            else:
                field.widget.attrs.pop("aria-invalid", None)
            if described_by:
                field.widget.attrs["aria-describedby"] = " ".join(described_by)
            else:
                field.widget.attrs.pop("aria-describedby", None)

    def summary_target(self, bound_field):
        """Identifiant visé par le lien du résumé d'erreurs : le champ, ou le <fieldset> d'un groupe."""
        return bound_field.auto_id

    def error_list(self):
        """[(identifiant du champ, libellé, message), …] pour le résumé ; ("", "", message) = erreur générale."""
        entries = []
        for name, messages in self.errors.items():
            for message in messages:
                if name in self.fields:
                    entries.append((self.summary_target(self[name]), self.fields[name].label, message))
                elif self.general_errors_in_list:
                    entries.append(("", "", message))
        return entries

    def general_errors(self):
        """Erreurs qui ne concernent pas un champ en particulier."""
        return list(self.non_field_errors())
