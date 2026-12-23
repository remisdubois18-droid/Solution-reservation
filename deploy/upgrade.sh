#!/usr/bin/env bash
# =============================================================================
# Rendevo — mise à jour vers une nouvelle version, avec retour automatique en cas d'échec.
#
# À lancer en root, depuis le dossier de la NOUVELLE archive décompressée :
#     tar xzf resco-1.5.1.tar.gz && cd resco-1.5.1
#     ./deploy/upgrade.sh
#
# Déroulement :
#   1. contrôles (archive intacte et, si une clé de confiance est installée, signée ; espace disque, application actuelle en bonne santé) ;
#   2. SAUVEGARDE préalable de la base (backup.sh --type avant-maj) : sans elle, rien ne continue ; puis
#      clés manquantes de /etc/resco/resco.env générées (RESCO_TOTP_KEY), rappel « coffre » répété à la fin ;
#   3. installation de la nouvelle version À CÔTÉ de l'ancienne (qui continue de servir) ;
#   4. arrêt des tâches planifiées ; si des migrations sont à appliquer, arrêt bref du site
#      (nginx affiche alors la page de maintenance) puis « migrate » ;
#   5. bascule ATOMIQUE du lien /opt/resco/current vers la nouvelle version, redémarrage ;
#   6. contrôle de /sante. En cas d'échec à n'importe quelle étape : RETOUR AUTOMATIQUE (voir ci-dessous) ;
#   7. raccourcis des commandes (resco-manage, resco-copie-hors-serveur…) posés s'ils manquent ; configuration
#      nginx : les fichiers livrés que personne n'a adaptés à la main sont remplacés par ceux de la nouvelle
#      version, puis nginx est rechargé (retour aux anciens fichiers s'il les refuse).
#
# RETOUR AUTOMATIQUE
#   - Si aucune migration n'a été appliquée : on remet simplement l'ancienne version en service.
#   - Si des migrations ont été appliquées : le script les ANNULE (avec le code de la nouvelle
#     version, seule à savoir les défaire), puis remet l'ancienne version en service.
#   - MIGRATIONS NON RÉVERSIBLES : certaines migrations ne peuvent pas être défaites (suppression
#     d'une colonne ou d'une table, transformation de données sans fonction inverse). Dans ce cas
#     le retour automatique est impossible : le site est laissé ARRÊTÉ (la page de maintenance
#     s'affiche), RIEN n'est supprimé, et le script indique la marche à suivre : restaurer la
#     sauvegarde faite à l'étape 2 avec  resco-restore --remplacer <fichier>. Avec l'option
#     --restauration-auto, cette restauration est lancée automatiquement ; les données saisies
#     entre la sauvegarde et l'échec (quelques minutes au plus) sont alors perdues.
#     Les notes de chaque version (CHANGELOG.md) signalent les migrations non réversibles.
#
# Options :
#   --restauration-auto   si le retour en arrière des migrations est impossible, restaurer
#                         automatiquement la sauvegarde préalable (voir ci-dessus)
#   --sans-signature      accepte une archive NON signée alors qu'une clé de confiance est installée
#                         (/etc/resco/signataires-autorises) ; à n'utiliser qu'en connaissance de cause
#                         (voir docs/exploitation/signature.md). Sans clé de confiance, rien ne change.
#   --oui                 répond « oui » aux questions
#   --aide                affiche cette aide
#
# Codes de sortie : 0 mise à jour réussie ; 1 échec avec retour à l'ancienne version (ou rien de
# modifié) ; 2 échec avec INTERVENTION HUMAINE nécessaire (site arrêté).
# =============================================================================
set -Eeuo pipefail
umask 022

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"
# shellcheck source=scripts/lib/release.sh
. "$DEPLOY_DIR/../scripts/lib/release.sh"

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

AUTO_RESTORE=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --restauration-auto)
            AUTO_RESTORE=1
            shift
            ;;
        --sans-signature)
            RESCO_ALLOW_UNSIGNED=1
            shift
            ;;
        --oui)
            RESCO_ASSUME_YES=1
            shift
            ;;
        -h | --help | --aide)
            usage
            exit 0
            ;;
        *) die "Option inconnue : $1 (voir --aide)." ;;
    esac
done

# =============================================================================
step "1/6 Contrôles préalables"
# =============================================================================
require_root
require_command curl runuser systemctl
[[ -f "$SRC_DIR/VERSION" && -d "$SRC_DIR/wheelhouse" ]] ||
    die "Lancez ce script depuis la nouvelle archive resco-<version>.tar.gz décompressée."
verify_archive_checksums "$SRC_DIR"

OLD="$(current_release)"
[[ -n "$OLD" ]] || die "Aucune version en service : utilisez deploy/install.sh pour une première installation."
OLD_VERSION="$(release_version "$OLD")"
NEW_VERSION="$(release_version "$SRC_DIR")"
validate_version "$NEW_VERSION"
NEW="$RESCO_PREFIX/releases/$NEW_VERSION"
if [[ "$NEW_VERSION" == "$OLD_VERSION" ]]; then
    # Même numéro, mais fabriquée à partir d'un autre code (repère « commit= » de BUILD-INFO) : la version en service
    # ne peut pas être remplacée par une autre du même numéro (dossier releases/<version>). Le dire clairement.
    if [[ -r "$SRC_DIR/BUILD-INFO" && -r "$OLD/BUILD-INFO" ]] &&
        [[ "$(sed -n 's/^commit=//p' "$SRC_DIR/BUILD-INFO")" != "$(sed -n 's/^commit=//p' "$OLD/BUILD-INFO")" ]]; then
        die "Cette archive porte le même numéro que la version en service ($OLD_VERSION), mais son contenu est différent : elle ne peut pas la remplacer. Il faut une archive avec un nouveau numéro de version."
    fi
    die "La version $NEW_VERSION est déjà en service."
fi
if version_older_than "$NEW_VERSION" "$OLD_VERSION"; then
    log_warn "La version $NEW_VERSION est plus ANCIENNE que la version en service ($OLD_VERSION)."
    ask_yes_no "Continuer quand même (pour un simple retour en arrière, préférez rollback.sh) ?" n || die "Opération annulée."
fi
OLD_PREVIOUS="$(previous_release)"
load_env_file "$RESCO_ENV_FILE"
environnement_de_serveur ||
    die "RESCO_ENV=$RESCO_ENV dans $RESCO_ENV_FILE : sur un serveur, seules les valeurs production (ou ligne absente) et recette sont admises (« $RESCO_ENV » désactive les protections : mode de débogage, clé secrète, cookies sécurisés). Corrigez la ligne, puis relancez la mise à jour. Rien n'a été modifié."
export_pg_environment

[[ "$(free_mb "$RESCO_PREFIX")" -ge 1024 ]] ||
    die "Moins de 1 Go libre dans $RESCO_PREFIX : libérez de la place avant de mettre à jour."
if ! wait_health 3 1; then
    log_warn "L'application en service ne répond pas correctement à /sante avant la mise à jour."
    ask_yes_no "Continuer malgré tout ?" n || die "Opération annulée : rien n'a été modifié."
fi
log_info "Mise à jour de $OLD_VERSION vers $NEW_VERSION"
if ! ask_yes_no "Lancer la mise à jour ?" o; then
    [[ -t 0 ]] || die "Aucun terminal : ajoutez --oui pour confirmer d'avance."
    die "Opération annulée : rien n'a été modifié."
fi
# Adresse des alertes : demandée une seule fois, sur un serveur installé avant la 1.5.0. La réponse peut venir du script
# Rendevo-mise-a-jour-application (RESCO_ALERTES_REPONSE, même vide) ; elle est écrite après la sauvegarde.
ALERTES_A_ECRIRE=0
ALERTES=""
if alertes_jamais_reglees; then
    if [[ -v RESCO_ALERTES_REPONSE ]]; then
        if [[ -n "$RESCO_ALERTES_REPONSE" ]]; then
            ALERTES="$(adresses_alertes "$RESCO_ALERTES_REPONSE")" || die "Adresse des alertes invalide : « $RESCO_ALERTES_REPONSE ». Rien n'a été modifié."
        fi
        ALERTES_A_ECRIRE=1
    elif [[ -t 0 && "${RESCO_ASSUME_YES:-0}" != "1" ]]; then
        ALERTES="$(demander_alertes)" || die "Opération annulée : rien n'a été modifié."
        ALERTES_A_ECRIRE=1
    else
        log_warn "Adresse des alertes (pannes et sécurité) non réglée : seuls les administrateurs du site sont prévenus. À régler dans $RESCO_ENV_FILE : RESCO_OPS_ALERT_EMAILS et RESCO_SECURITY_ALERT_EMAILS (supervision.md, §4.2)."
    fi
fi

# =============================================================================
step "2/6 Sauvegarde préalable"
# =============================================================================
BACKUP_FILE="$(run_as_resco "$OLD/scripts/backup.sh" --type avant-maj | tail -n 1)" ||
    die "La sauvegarde préalable a échoué : la mise à jour est abandonnée, rien n'a été modifié."
[[ -f "$BACKUP_FILE" ]] || die "Sauvegarde préalable introuvable : la mise à jour est abandonnée."
log_info "Sauvegarde préalable : $BACKUP_FILE"
# Clé de la double authentification (version 0.4 et suivantes) : générée si elle manque, APRÈS la sauvegarde (un
# échec avant ne touche ainsi à rien : « rien n'a été modifié » reste vrai) et AVANT les migrations, qui chiffrent avec
# elle les secrets existants (les agents n'ont pas à réactiver leur téléphone). Sans effet sur l'ancienne version, qui
# ne la lit pas : un retour arrière reste possible (la migration sait déchiffrer). Le rappel « coffre » est répété à la
# sortie du script, réussite ou échec : à une relance, la clé existe déjà et plus rien ne le dirait.
KEY_GENERATED=0
REMINDER="RESCO_TOTP_KEY a été ajoutée à $RESCO_ENV_FILE : copiez ce fichier au coffre de la DSI (à part des sauvegardes), sinon une reconstruction du serveur obligera chaque agent à réactiver son téléphone."
if ensure_generated_key RESCO_TOTP_KEY; then
    KEY_GENERATED=1
    log_warn "Clé RESCO_TOTP_KEY générée dans $RESCO_ENV_FILE : copiez ce fichier au coffre de la DSI (à part des sauvegardes)."
    load_env_file "$RESCO_ENV_FILE"
fi
# Sans effet sur l'ancienne version, qui ne lit pas ces réglages : rien à défaire en cas de retour.
if [[ "$ALERTES_A_ECRIRE" == "1" ]]; then
    ecrire_alertes "$ALERTES"
    log_info "Alertes (pannes et sécurité) envoyées à : ${ALERTES:-administrateurs du site seulement}."
fi
LEAVES_BEFORE="$(mktemp)"
chmod 0644 "$LEAVES_BEFORE"
end_of_script() {
    rm -f "$LEAVES_BEFORE"
    if [[ "$KEY_GENERATED" == "1" ]]; then log_warn "$REMINDER"; fi
}
trap end_of_script EXIT
migration_leaves "$OLD" >"$LEAVES_BEFORE"

# =============================================================================
step "3/6 Installation de la nouvelle version à côté de l'ancienne"
# =============================================================================
# Si cette étape échoue, l'ancienne version n'a pas été touchée : on retire seulement le dossier
# incomplet. (Un dossier du même nom resté d'une tentative précédente est refait à neuf, pour être
# certain de ne pas réutiliser un code différent de celui de cette archive.)
MAIN_PID=$$
abort_install() {
    [[ "$BASHPID" == "$MAIN_PID" ]] || return 0   # sous-shell hérité de « set -E » : ne rien faire
    trap - ERR
    log_error "L'installation de la version $NEW_VERSION a échoué ; la version $OLD_VERSION n'a pas été modifiée."
    rm -rf -- "$NEW"
    exit 1
}
trap abort_install ERR
rm -rf -- "$NEW"
install_release "$SRC_DIR"
# Contrôles de production de Django (INJ-01) : une erreur (mode de débogage, clé absente…) arrête ici, avant que le
# service ne soit touché ; les avertissements sont affichés sans bloquer.
manage_in "$NEW" check --deploy
# En production, pas de compte de démonstration actif (resco.E203, identifiants peut-être publics) : refus ici, avant
# de toucher au service (l'ancienne version reste en place, sans rien modifier).
check_demo_accounts "$NEW"
trap - ERR

# --- À partir d'ici, le service est touché : toute erreur déclenche le retour automatique. ---
STAGE="préparation"
MIGRATED=0
SWITCHED=0

MAIN_PID=$$
rollback_upgrade() {
    # « set -E » fait hériter ce piège aux sous-shells (manage_in en lance un) : sans cette garde,
    # le retour arrière s'exécuterait deux fois (sous-shell puis shell principal), ce qui pourrait
    # annuler deux fois les migrations ou lancer deux restaurations. Seul le shell principal agit.
    [[ "$BASHPID" == "$MAIN_PID" ]] || return 0
    trap - ERR
    set +e
    log_error "ÉCHEC de la mise à jour (étape « $STAGE »). Retour automatique à la version $OLD_VERSION."
    systemctl stop resco.service 2>/dev/null
    local irreversible=0
    if [[ "$MIGRATED" == "1" ]]; then
        log_info "Annulation des migrations appliquées par la version $NEW_VERSION"
        # On vérifie d'abord, sans rien modifier, que TOUTES savent être défaites : pas de retour partiel.
        if ! check_reversible "$NEW" "$LEAVES_BEFORE" || ! reverse_migrations "$NEW" "$LEAVES_BEFORE"; then
            irreversible=1
        fi
    fi
    if [[ "$SWITCHED" == "1" ]]; then
        switch_link current "$OLD"
        if [[ -n "$OLD_PREVIOUS" ]]; then switch_link previous "$OLD_PREVIOUS"; else rm -f "$RESCO_PREFIX/previous"; fi
    fi
    install_units "$OLD"
    if [[ "$irreversible" == "1" ]]; then
        if [[ "$AUTO_RESTORE" == "1" ]]; then
            log_warn "Migration non réversible : restauration automatique de la sauvegarde préalable."
            if "$OLD/scripts/restore.sh" --remplacer --oui "$BACKUP_FILE"; then
                log_info "Sauvegarde restaurée : la version $OLD_VERSION est de nouveau en service."
                exit 1
            fi
        fi
        log_error "INTERVENTION NÉCESSAIRE : la base contient des migrations de la version $NEW_VERSION qui"
        log_error "ne peuvent pas être annulées. Le site est ARRÊTÉ. Aucune donnée n'a été supprimée."
        log_error "Pour revenir à l'état d'avant la mise à jour, restaurez la sauvegarde préalable :"
        log_error "    resco-restore --remplacer $BACKUP_FILE"
        log_error "Pour garder la nouvelle base et corriger la version $NEW_VERSION, contactez le développeur."
        exit 2
    fi
    systemctl start resco.service
    systemctl start "${RESCO_TIMERS[@]}"
    if wait_health 30 2; then
        log_info "Retour réussi : la version $OLD_VERSION est de nouveau en service."
    else
        log_error "La version $OLD_VERSION ne répond pas non plus. Consultez : journalctl -u resco.service -n 100"
        log_error "Sauvegarde préalable disponible : $BACKUP_FILE (resco-restore --remplacer)."
        exit 2
    fi
    log_info "Dossier de la version refusée, conservé pour analyse : $NEW"
    exit 1
}
trap rollback_upgrade ERR

# =============================================================================
step "4/6 Tâches planifiées et migrations"
# =============================================================================
STAGE="arrêt des tâches planifiées"
stop_background_jobs
PENDING=0
if ! manage_in "$NEW" migrate --check >/dev/null 2>&1; then PENDING=1; fi
if [[ "$PENDING" == "1" ]]; then
    log_info "Des migrations sont à appliquer : arrêt bref du site (page de maintenance)."
    STAGE="arrêt du site"
    systemctl stop resco.service
    STAGE="migrations"
    MIGRATED=1 # même si 'migrate' échoue à mi-chemin, des migrations ont pu être appliquées
    manage_in "$NEW" migrate --noinput
else
    log_info "Aucune migration à appliquer."
fi

# =============================================================================
step "5/6 Bascule vers la version $NEW_VERSION"
# =============================================================================
STAGE="bascule"
switch_link previous "$OLD"
switch_link current "$NEW"
SWITCHED=1
install_units "$NEW"
STAGE="redémarrage"
systemctl restart resco.service
systemctl enable "${RESCO_TIMERS[@]}" >/dev/null 2>&1
start_background_jobs

# =============================================================================
step "6/6 Contrôle de santé"
# =============================================================================
STAGE="contrôle de santé"
if ! wait_health 30 2; then
    false # déclenche le retour automatique
fi

trap - ERR
prune_releases
# Raccourcis /usr/local/sbin (scripts/lib/release.sh) : une commande apportée par cette version (resco-copie-hors-serveur
# en 0.4.0) existe aussi sur un serveur mis à jour. Fait APRÈS le contrôle de santé, comme nginx : rien à défaire.
install_shortcuts "$NEW" || log_warn "Raccourcis des commandes d'administration non posés dans $RESCO_BIN_DIR (message ci-dessus) : relancez la mise à jour, ou utilisez $RESCO_PREFIX/current/scripts/<script>.sh."
# Fichiers nginx livrés (scripts/lib/nginx.sh) : remplacés par ceux de la nouvelle version s'ils n'ont pas été adaptés à
# la main (sinon conservés, nouveau modèle à côté), puis nginx -t et rechargement, ou retour aux anciens fichiers si
# nginx les refuse. Avant, ce n'était qu'un avertissement : les protections nouvelles (journal d'erreurs sans jeton…)
# n'arrivaient pas sur les serveurs mis à jour. Fait APRÈS le contrôle de santé : un retour automatique n'a rien à défaire.
# Durée maximale du journal système (adresses IP des visiteurs) : posée aussi sur les serveurs déjà installés.
install_journald_retention || log_warn "Durée du journal système non réglée (message ci-dessus)."
# Relance de l'application après les mises à jour automatiques des paquets (SRV-12) : posée aussi sur les serveurs déjà
# installés dont les correctifs de sécurité s'installent seuls (jamais de redémarrage du serveur).
if mises_a_jour_auto_actives; then
    ecrire_relance_apres_paquets || log_warn "Relance de l'application après les mises à jour des paquets non posée ($APT_RELANCE_FILE, message ci-dessus)."
fi
step "Configuration nginx"
nginx_update_files "$NEW" mise-a-jour || log_warn "Mise à jour de la configuration nginx incomplète (message ci-dessus) : le site fonctionne avec l'ancienne."
SITE_NAME="$(awk '$1 == "server_name" { sub(/;.*/, "", $2); print $2; exit }' "$RESCO_NGINX_DIR/sites-available/resco" 2>/dev/null || true)"
if [[ -e "$RESCO_NGINX_DIR/snippets/resco-locations.inc" && -n "$SITE_NAME" ]] && ! est_adresse_ip "$SITE_NAME" &&
    grep -qE '^[[:space:]]*listen[[:space:]]+443' "$RESCO_NGINX_DIR/sites-available/resco" &&
    [[ ! -e "$RESCO_NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES" ]]; then
    # Serveur installé avant le refus des noms inconnus : fichier déposé, mais PAS activé (une supervision qui
    # interroge le serveur par son adresse IP cesserait de fonctionner) ; la marche à suivre est affichée.
    nginx_unknown_names_install "$NEW" || true
    log_info "Nouveau : refus des requêtes qui ne portent pas le nom du site (adresse IP, robots). Pour l'activer, si la"
    log_info "supervision interroge le site par son nom :  ln -s $RESCO_NGINX_DIR/sites-available/$NGINX_UNKNOWN_NAMES $RESCO_NGINX_DIR/sites-enabled/ && nginx -t && systemctl reload nginx"
fi
log_info "Mise à jour terminée : la version $NEW_VERSION est en service (précédente : $OLD_VERSION)."
# Première version qui lit RESCO_TOTP_KEY (la clé a pu être générée par une tentative précédente, en échec) : rappel,
# en plus de celui de la sortie du script si la clé vient d'être générée.
if [[ "$KEY_GENERATED" != "1" && ! -e "$OLD/core/totp_key.py" ]]; then log_warn "$REMINDER"; fi
log_info "Pour revenir en arrière : $NEW/deploy/rollback.sh"
log_info "Sauvegarde préalable conservée : $BACKUP_FILE"
