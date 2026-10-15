"""Notifications : envoi des e-mails, rappels, récapitulatifs et conservation des données (RGPD).

Ce module n'a aucune page web. Il fournit des commandes de gestion, lancées par des minuteurs systemd :

    python manage.py run_scheduled            toutes les minutes (avec -v 0) : envoi de la file, rappels, récapitulatifs
    python manage.py purge_data               chaque nuit : anonymisation et purge selon les durées de conservation
    python manage.py neutralize_mail_queue    à la main, après une restauration de sauvegarde

Les commandes de détail (send_emails, schedule_reminders, send_digests) existent aussi séparément, pour les essais
(option --dry-run). Toute la logique est dans services.py ; les commandes ne font que l'appeler.
"""
