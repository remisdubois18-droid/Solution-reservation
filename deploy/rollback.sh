#!/usr/bin/env bash
# =============================================================================
# Rendevo — retour manuel à une version précédente.
#
# À lancer en root sur le serveur :
#     /opt/resco/current/deploy/rollback.sh            # revient à la version « previous »
#     /opt/resco/current/deploy/rollback.sh 0.3.0      # revient à une version précise
#     /opt/resco/current/deploy/rollback.sh --liste    # liste les versions installées
#
# (upgrade.sh fait ce retour tout seul si la mise à jour échoue ; ce script sert quand un problème
# apparaît APRÈS une mise à jour réussie, par exemple un défaut constaté en utilisation.)
#
# Déroulement : sauvegarde de la base, annulation des migrations que la version cible ne connaît
# pas, bascule atomique du lien /opt/resco/current, redémarrage, contrôle de /sante.
#
# ATTENTION — MIGRATIONS : annuler une migration peut SUPPRIMER des données (une colonne ajoutée
# par la nouvelle version, par exemple, est supprimée avec son contenu). La sauvegarde faite au
# début permet de les retrouver. Exemple : le retour de la 0.7.0-rc2 vers la 0.7.0-rc1 annule
# core 0028, puis 0027, puis 0026 et perd la durée propre des horaires habituels et des créneaux
# ponctuels ou prioritaires (ils reprennent la durée habituelle du professeur ; les rendez-vous
# gardent leurs heures) ; la hauteur « Normale, sans agrandissement » de l'agenda redevient
# « Normale ». Notez ces durées avant, avec un export complet (guide de mise à jour, « Version
# 0.7.0-rc2 »). Les réglages perdus sont listés avant la confirmation (depuis la 1.5.1).
# Si une migration n'est pas réversible, ou si les DONNÉES de la base
# empêchent de la défaire (un compte en mode « Compte Microsoft » pour la migration core 0005, un
# secret de double authentification illisible pour core 0004 : vérifié par un essai à blanc qui ne
# modifie rien), le script s'arrête AVANT de modifier quoi que ce soit, le site restant en service ;
# vous pouvez alors :
#   - garder la version actuelle et demander un correctif au développeur ; ou
#   - restaurer une sauvegarde antérieure à la mise à jour : resco-restore --remplacer <fichier> ;
#   - ou, à vos risques, forcer le retour avec --ignorer-migrations (l'ancien code tournera sur une
#     base plus récente : possible si les changements étaient de simples ajouts, sinon des pages
#     peuvent échouer).
#
# Options :
#   --liste                 affiche les versions installées
#   --ignorer-migrations    ne pas annuler les migrations (voir ci-dessus)
#   --oui                   répond « oui » aux questions
#   --aide                  affiche cette aide
#
# REVENIR À UNE VERSION PLUS RÉCENTE : ce script n'applique jamais de migration. Si la version demandée en a que
# la base n'a pas encore (cas après un retour arrière qui les a annulées), il refuse sans rien modifier et donne la
# bonne commande : relancer ./deploy/upgrade.sh depuis l'archive décompressée de cette version (sauvegarde, migrations
# et retour automatique en cas d'échec). Sans migration en attente, le retour vers elle se fait ici comme un autre.
# (--ignorer-migrations force la bascule malgré tout : des pages de cette version échoueront.)
#
# Codes de sortie : 0 réussi ; 1 refusé ou échec sans changement ; 2 intervention nécessaire.
# =============================================================================
# Exigence couverte (référence interne, non affichée par --aide) : ENF-08.
set -Eeuo pipefail
umask 022

DEPLOY_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$DEPLOY_DIR/../scripts/lib/common.sh"
# shellcheck source=scripts/lib/release.sh
. "$DEPLOY_DIR/../scripts/lib/release.sh"

# dossier_du_kit VERSION : là où l'archive de cette version est rangée dans son kit décompressé. Depuis la 0.7.0-rc12,
# dans la partie serveur/ du kit ; avant, à la racine du kit.
dossier_du_kit() {
    if [[ -d "/root/kit-RESCO-$1/serveur" || ! -d "/root/kit-RESCO-$1" ]]; then
        printf '/root/kit-RESCO-%s/serveur' "$1"
    else
        printf '/root/kit-RESCO-%s' "$1"
    fi
}

# annoncer_pertes : réglages en service que l'annulation des migrations efface ou rend sans effet (commande
# pertes_retour_arriere de la version en service). Si elle ne répond pas, un avertissement général.
annoncer_pertes() {
    local app name liste pertes ligne
    local -a migrations=()
    local general="Les réglages ajoutés par la version $CURRENT_VERSION seront perdus ou sans effet : notez-les avant de continuer (Administration, Réglages et Profils)."
    if [[ "$IGNORE_MIGRATIONS" == "1" ]] || ! liste="$(migrations_to_undo "$CURRENT" "$LEAVES_TARGET")"; then
        log_warn "$general"
        return 0
    fi
    while read -r app name; do
        if [[ -n "$app" ]]; then migrations+=("$app.$name"); fi
    done <<<"$liste"
    [[ ${#migrations[@]} -gt 0 ]] || return 0
    if ! pertes="$(manage_in "$CURRENT" pertes_retour_arriere "${migrations[@]}" </dev/null 2>/dev/null)"; then
        log_warn "$general"
        return 0
    fi
    if [[ -z "$pertes" ]]; then
        log_info "Aucun des réglages que ce retour efface n'est utilisé."
        return 0
    fi
    log_warn "Ce retour fait perdre des réglages ou des protections de la version $CURRENT_VERSION. Notez-les, ils seront à refaire :"
    while IFS= read -r ligne; do log_warn "  - $ligne"; done <<<"$pertes"
}

usage() {
    sed -n '3,/^# =====/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' | head -n -1
}

list_releases() {
    local cur prev dir name mark
    cur="$(current_release)"
    prev="$(previous_release)"
    for dir in "$RESCO_PREFIX"/releases/*/; do
        dir="${dir%/}"
        [[ -d "$dir" && ! -e "$dir/.installation-en-cours" ]] || continue
        name="$(basename "$dir")"
        mark=""
        if [[ "$dir" == "$cur" ]]; then mark="  <- en service"; fi
        if [[ "$dir" == "$prev" ]]; then mark="  <- précédente"; fi
        printf '%s%s\n' "$name" "$mark"
    done
}

IGNORE_MIGRATIONS=0
TARGET_VERSION=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --liste)
            list_releases
            exit 0
            ;;
        --ignorer-migrations)
            IGNORE_MIGRATIONS=1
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
        -*) die "Option inconnue : $1 (voir --aide)." ;;
        *)
            TARGET_VERSION="$1"
            shift
            ;;
    esac
done

require_root
require_command curl runuser systemctl
CURRENT="$(current_release)"
[[ -n "$CURRENT" ]] || die "Aucune version en service."
if [[ -n "$TARGET_VERSION" ]]; then
    validate_version "$TARGET_VERSION"
    TARGET="$RESCO_PREFIX/releases/$TARGET_VERSION"
else
    TARGET="$(previous_release)"
    [[ -n "$TARGET" ]] || die "Aucune version précédente connue. Versions installées :"$'\n'"$(list_releases)"
fi
[[ -d "$TARGET" && ! -e "$TARGET/.installation-en-cours" ]] ||
    die "La version demandée n'est pas installée ($TARGET). Versions installées :"$'\n'"$(list_releases)"
[[ "$TARGET" != "$CURRENT" ]] || die "Cette version est déjà en service."
CURRENT_VERSION="$(release_version "$CURRENT")"
TARGET_VERSION="$(release_version "$TARGET")"

load_env_file "$RESCO_ENV_FILE"
export_pg_environment

# --- 0. Version demandée plus récente que la base ----------------------------------------------------------------
# Ce script n'applique pas de migration : mettre en service une version dont la base n'a pas les migrations (retour
# vers la version que l'on vient de quitter, après un retour arrière qui les a annulées) laissait le site en erreur.
# Refus AVANT toute question et toute modification ; upgrade.sh, depuis l'archive de cette version, fait le travail
# (sauvegarde, migrations, retour automatique en cas d'échec). --ignorer-migrations force quand même (à vos risques).
PENDING_TARGET="$(pending_migrations "$TARGET")" ||
    die "Impossible de lire l'état de la base avec la version $TARGET_VERSION (message ci-dessus) : rien n'a été modifié."
if [[ -n "$PENDING_TARGET" ]]; then
    if [[ "$IGNORE_MIGRATIONS" == "1" ]]; then
        log_warn "La version $TARGET_VERSION a $(wc -l <<<"$PENDING_TARGET") migration(s) que la base n'a pas : --ignorer-migrations les laisse non appliquées, des pages de cette version échoueront."
    else
        log_error "Retour REFUSÉ : rien n'a été modifié et le site continue de fonctionner."
        log_error "La version $TARGET_VERSION a besoin de $(wc -l <<<"$PENDING_TARGET") migration(s) que la base n'a pas encore : ce script ne les applique pas."
        log_error "Pour passer à la version $TARGET_VERSION, relancez sa mise à jour, depuis le dossier de son archive décompressée"
        log_error "(dossier resco-$TARGET_VERSION, à côté de resco-$TARGET_VERSION.tar.gz, dans le kit décompressé dans /root) :"
        log_error "    cd $(dossier_du_kit "$TARGET_VERSION")/resco-$TARGET_VERSION && ./deploy/upgrade.sh"
        log_error "Dossier effacé :  cd $(dossier_du_kit "$TARGET_VERSION") && tar xzf resco-$TARGET_VERSION.tar.gz && cd resco-$TARGET_VERSION"
        exit 1
    fi
fi

# Version que l'on quitte restée sans ses migrations (site en erreur après un retour vers elle par l'ancien script) :
# pour y revenir plus tard, seul upgrade.sh convient (il applique les migrations) ; le message de fin le dira.
PENDING_CURRENT="$(pending_migrations "$CURRENT" 2>/dev/null)" || PENDING_CURRENT=""

step "Retour de la version $CURRENT_VERSION vers la version $TARGET_VERSION"

# --- 1. Migrations à annuler, et ce qu'elles font perdre (dit AVANT la confirmation) -------------------
LEAVES_TARGET="$(mktemp)"
chmod 0644 "$LEAVES_TARGET"
trap 'rm -f "$LEAVES_TARGET"' EXIT
migration_leaves "$TARGET" >"$LEAVES_TARGET"
if [[ "$(migration_leaves "$CURRENT")" == "$(cat "$LEAVES_TARGET")" ]]; then
    NEED_REVERSE=0
    log_info "Les deux versions utilisent le même schéma de base : aucune migration à annuler."
else
    NEED_REVERSE=1
    log_warn "La version $CURRENT_VERSION a appliqué des migrations que la version $TARGET_VERSION ne connaît pas."
    annoncer_pertes
fi
ask_yes_no "Confirmer le retour à la version $TARGET_VERSION ?" n || die "Opération annulée : rien n'a été modifié."

# --- 1 bis. Les migrations à défaire sont-elles toutes réversibles ? (vérification sans rien modifier) ---
if [[ "$NEED_REVERSE" == "1" && "$IGNORE_MIGRATIONS" != "1" ]]; then
    if ! check_reversible "$CURRENT" "$LEAVES_TARGET"; then
        log_error "Retour en arrière REFUSÉ : rien n'a été modifié et le site continue de fonctionner."
        log_error "Choisissez : garder la version $CURRENT_VERSION et demander un correctif au développeur ;"
        log_error "ou restaurer une sauvegarde d'avant la mise à jour :  resco-restore --remplacer <fichier> ;"
        log_error "ou forcer avec --ignorer-migrations (l'ancien code tournera sur une base plus récente : risqué)."
        exit 2
    fi
fi

# --- 2. Sauvegarde (toujours) --------------------------------------------------------------
step "Sauvegarde préalable"
BACKUP_FILE="$(run_as_resco "$CURRENT/scripts/backup.sh" --type avant-maj | tail -n 1)" ||
    die "La sauvegarde a échoué : retour abandonné, rien n'a été modifié."
log_info "Sauvegarde : $BACKUP_FILE"

# --- 3. Arrêt, annulation des migrations, bascule -----------------------------------------------
step "Arrêt du site"
stop_background_jobs
systemctl stop resco.service

if [[ "$NEED_REVERSE" == "1" && "$IGNORE_MIGRATIONS" != "1" ]]; then
    # Nouvel essai à blanc, site arrêté : les données ont pu changer pendant la sauvegarde (un administrateur qui
    # relie un compte à Microsoft, par exemple). En cas de refus, le site est remis en service sans rien avoir modifié.
    step "Essai à blanc du retour arrière, site arrêté"
    if ! try_rollback_data "$CURRENT" "$LEAVES_TARGET"; then
        systemctl start resco.service
        start_background_jobs
        log_error "Retour en arrière REFUSÉ : rien n'a été modifié, la version $CURRENT_VERSION est de nouveau en service."
        log_error "Les données de la base ont changé pendant la sauvegarde ; voir le message ci-dessus et l'aide (--aide)."
        exit 2
    fi
    step "Annulation des migrations"
    if ! reverse_migrations "$CURRENT" "$LEAVES_TARGET"; then
        log_error "L'annulation des migrations a échoué en cours de route (le lien « current » est inchangé)."
        log_error "Le site est arrêté. Vérifiez l'état avec : resco-manage showmigrations. Pour remettre la version $CURRENT_VERSION en service :"
        log_error "    systemctl start resco.service resco-scheduler.timer resco-purge.timer resco-backup.timer"
        log_error "ou restaurer une sauvegarde d'avant la mise à jour :  resco-restore --remplacer <fichier>"
        log_error "(sauvegarde faite à l'instant : $BACKUP_FILE)"
        exit 2
    fi
fi

step "Bascule"
switch_link previous "$CURRENT"
switch_link current "$TARGET"
install_units "$TARGET"
systemctl start resco.service
start_background_jobs

step "Contrôle de santé"
if wait_health 30 2; then
    # Raccourcis /usr/local/sbin (scripts/lib/release.sh) : ceux que la version remise en service fournit.
    install_shortcuts "$TARGET" || true
    log_info "Retour terminé : la version $TARGET_VERSION est en service."
    if [[ ( "$NEED_REVERSE" == "1" && "$IGNORE_MIGRATIONS" != "1" ) || -n "$PENDING_CURRENT" ]]; then
        # Les migrations de la version quittée viennent d'être annulées, ou la base ne les a jamais eues : rollback.sh
        # ne sait pas les appliquer (il refuserait, voir l'étape 0) ; c'est le travail de upgrade.sh, depuis l'archive
        # de cette version.
        log_info "Pour revenir à la version $CURRENT_VERSION : relancez sa mise à jour depuis le dossier de son archive décompressée"
        log_info "(dossier resco-$CURRENT_VERSION, dans le kit décompressé dans /root) :"
        log_info "    cd $(dossier_du_kit "$CURRENT_VERSION")/resco-$CURRENT_VERSION && ./deploy/upgrade.sh"
    else
        log_info "Pour revenir à la version $CURRENT_VERSION : $TARGET/deploy/rollback.sh $CURRENT_VERSION"
    fi
else
    log_error "La version $TARGET_VERSION ne répond pas à /sante. Consultez : journalctl -u resco.service -n 100"
    log_error "Sauvegarde disponible : $BACKUP_FILE"
    exit 2
fi
