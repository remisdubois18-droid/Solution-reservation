"""Moteur de sessions de l'application : celui de Django (sessions en base), qui garde la trace des sessions d'agents.

Les sessions d'agents ouvertes (core.models.StaffSession, accounts/sessions.py) sont repérées par la clé de leur
session Django. Or cette clé change en cours de route (« cycle_key ») : après un changement de mot de passe, à
l'ouverture d'un lien personnel de famille dans le même navigateur… Sans suivi, la session renouvelée ne serait plus
comptée dans la limite de sessions simultanées ni montrée sur la page « Mes sessions ». Ce moteur reporte donc la
nouvelle clé sur la ligne correspondante, à chaque renouvellement (une requête UPDATE, rare).
Réglage : SESSION_ENGINE dans resco/settings.py.
"""

from django.contrib.sessions.backends.db import SessionStore as DatabaseSessionStore
from django.db import transaction


class SessionStore(DatabaseSessionStore):
    def cycle_key(self):
        """Même déroulé que celui de Django (nouvelle clé, mêmes données, ancienne session supprimée), avec le report
        de la clé sur la trace AVANT la suppression de l'ancienne session, le tout dans une transaction : aucune autre
        requête ne voit la trace pointer vers une session disparue (elle l'effacerait comme terminée)."""
        from core.models import StaffSession  # import tardif : le moteur est chargé avant les modèles

        data = self._session
        old_key = self.session_key
        with transaction.atomic():
            self.create()
            self._session_cache = data
            if old_key:
                StaffSession.objects.filter(session_key=old_key).update(session_key=self.session_key)
                self.delete(old_key)
