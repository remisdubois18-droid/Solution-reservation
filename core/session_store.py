"""Moteur de sessions de l'application : celui de Django (sessions en base), qui garde la trace des sessions d'agents.

Les sessions d'agents ouvertes (core.models.StaffSession, accounts/sessions.py) sont repérées par la clé de leur
session Django. Or cette clé change en cours de route (« cycle_key ») : après un changement de mot de passe, à
l'ouverture d'un lien personnel de famille dans le même navigateur… Sans suivi, la session renouvelée ne serait plus
comptée dans la limite de sessions simultanées ni montrée sur la page « Mes sessions ». Ce moteur reporte donc la
nouvelle clé sur la ligne correspondante, à chaque renouvellement (une requête UPDATE, rare).
Réglage : SESSION_ENGINE dans resco/settings.py.
"""

from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore


class SessionStore(DatabaseSessionStore):
    def cycle_key(self):
        old_key = self.session_key
        super().cycle_key()
        if old_key and old_key != self.session_key:
            from core.models import StaffSession  # import tardif : le moteur est chargé avant les modèles

            StaffSession.objects.filter(session_key=old_key).update(session_key=self.session_key)
