#!/usr/bin/env bash
# =============================================================================
# Rendevo — mise à jour du serveur : logiciels de Debian, Rendevo, ou les deux. Une seule commande, avec un menu.
#
# À lancer en root (raccourci : resco-mise-a-jour) :
#     resco-mise-a-jour                 menu : choisissez « Tout », « Debian seulement » ou « Rendevo seulement »
#     resco-mise-a-jour --tout          Debian, puis Rendevo (si un nouveau kit est sur le serveur)
#     resco-mise-a-jour --debian        logiciels du serveur seulement (correctifs de Debian, PostgreSQL, nginx…)
#     resco-mise-a-jour --rendevo       Rendevo seulement, depuis le kit copié sur le serveur
#     resco-mise-a-jour --etat          ce qui est en service et ce qui attend, sans rien changer
#     resco-mise-a-jour --aide          cette aide
#
# DEBIAN : les paquets viennent des sources déjà réglées sur le serveur (/etc/apt/sources.list.d/), en général un
# miroir ou un proxy de la DSI, puisque le serveur n'accède pas à internet. Si ces sources ne répondent pas, rien
# n'est modifié et le script le dit. Avant d'installer : liste des mises à jour, question, sauvegarde de la base.
# Les fichiers de réglage modifiés à la main sont gardés (--force-confold), aucun paquet n'est retiré, et Debian ne
# change pas de version majeure. Après : Rendevo est redémarré, puis contrôlé (page /sante).
#
# RENDEVO : le kit resco-<version>.tar.gz est cherché dans /root et dans les dossiers personnels (/home/…), là où
# WinSCP l'a déposé ; s'il y en a plusieurs, le plus récent. Il est d'abord copié dans un dossier réservé à root, puis
# vérifié AVANT d'être ouvert :
#   - si la DSI a installé la clé de l'auteur (/etc/resco/signataires-autorises) et que SHA256SUMS et
#     SHA256SUMS.sig sont à côté du kit : signature vérifiée (resco-verifier-livraison) ;
#   - sinon : empreinte du kit, comparée à celle reçue à part (SMS, téléphone). Tapez-la, ou appuyez sur Entrée pour
#     la comparer à l'écran, groupe par groupe.
# Puis la mise à jour se fait avec deploy/upgrade.sh du kit : sauvegarde, migrations, contrôle de santé et retour
# automatique à l'ancienne version en cas d'échec (docs/exploitation/mise-a-jour.md).
#
# À LA FIN : un bilan, puis, si Debian le demande (nouveau noyau), la question « Redémarrer maintenant ? »
# (réponse par défaut : non ; le site est coupé environ une minute).
#
# Options :
#   --kit FICHIER         kit de Rendevo à utiliser (sinon : le plus récent trouvé)
#   --empreinte "…"       empreinte reçue à part (64 caractères, espaces admis) : comparée sans question
#   --oui                 répond « oui » aux questions ; sans signature vérifiée, --empreinte est alors exigée.
#                         Ne redémarre jamais le serveur : ajoutez --redemarrer pour cela
#   --redemarrer          redémarre le serveur à la fin si Debian le demande, sans question
#   --restauration-auto   transmise à upgrade.sh (restauration de la sauvegarde si un retour est impossible)
#   --sans-signature      transmise à upgrade.sh (kit non signé alors qu'une clé de confiance est installée)
#
# Journal de chaque lancement : /var/log/resco-mise-a-jour/ (les 30 derniers sont gardés).
#
# Codes de sortie : 0 tout ce qui était demandé est fait (ou déjà à jour) ; 1 une partie n'a pas pu se faire, sans
# dommage (rien modifié, ou ancienne version de Rendevo remise en service) ; 2 INTERVENTION nécessaire (site arrêté
# ou qui ne répond plus, installation de Debian interrompue) : voir le message et docs/exploitation/incident.md.
# =============================================================================
set -Eeuo pipefail
umask 077

# readlink -f : le script est appelé par un raccourci (/usr/local/sbin/resco-mise-a-jour).
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
# shellcheck source=scripts/lib/common.sh
. "$SCRIPT_DIR/lib/common.sh"
# shellcheck source=scripts/lib/signature.sh
. "$SCRIPT_DIR/lib/signature.sh"

usage() {
    sed -n '3,/^# =====/p' "$(readlink -f "${BASH_SOURCE[0]}")" | sed 's/^# \{0,1\}//' | head -n -1
}

# Emplacements (modifiables par variable d'environnement, surtout pour les essais).
RESCO_KIT_DIRS="${RESCO_KIT_DIRS:-/root /home}"
RESCO_MAJ_WORK="${RESCO_MAJ_WORK:-/var/lib/resco-mise-a-jour}"
RESCO_MAJ_LOG_DIR="${RESCO_MAJ_LOG_DIR:-/var/log/resco-mise-a-jour}"
RESCO_MAJ_LOGS_TO_KEEP="${RESCO_MAJ_LOGS_TO_KEEP:-30}"
RESCO_MAJ_LOCK="${RESCO_MAJ_LOCK:-/run/lock/resco-mise-a-jour.lock}"
RESCO_REBOOT_FLAG="${RESCO_REBOOT_FLAG:-/run/reboot-required}"
RESCO_BOOT_DIR="${RESCO_BOOT_DIR:-/boot}"
RESCO_RUNNING_KERNEL="${RESCO_RUNNING_KERNEL:-$(uname -r)}"

ACTION=""
KIT=""
EXPECTED=""
REBOOT_AUTO=0
UPGRADE_OPTIONS=()
set_action() {
    [[ -z "$ACTION" || "$ACTION" == "$1" ]] || die "Choisissez une seule action : --tout, --debian, --rendevo ou --etat."
    ACTION="$1"
}
while [[ $# -gt 0 ]]; do
    case "$1" in
        --tout) set_action tout; shift ;;
        --debian) set_action debian; shift ;;
        --rendevo) set_action rendevo; shift ;;
        --etat) set_action etat; shift ;;
        --kit)
            [[ -n "${2:-}" ]] || die "L'option --kit attend le chemin du fichier resco-<version>.tar.gz."
            KIT="$2"
            shift 2
            ;;
        --empreinte)
            [[ -n "${2:-}" ]] || die "L'option --empreinte attend l'empreinte reçue à part (entre guillemets)."
            EXPECTED="$2"
            shift 2
            ;;
        --oui)
            RESCO_ASSUME_YES=1
            UPGRADE_OPTIONS+=(--oui)
            shift
            ;;
        --redemarrer) REBOOT_AUTO=1; shift ;;
        --restauration-auto | --sans-signature)
            UPGRADE_OPTIONS+=("$1")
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
# Petits outils
# =============================================================================

# Empreinte SHA-256 en 16 groupes de 4 caractères, comme dans les guides (plus facile à lire au téléphone).
grouped_fingerprint() {
    sha256sum "$1" | cut -c1-64 | fold -w4 | paste -sd' '
}

# Empreinte tapée ou passée en option : minuscules, sans espaces ni tirets.
normalized_fingerprint() {
    printf '%s' "$1" | tr -d ' \t\r\n-' | tr '[:upper:]' '[:lower:]'
}

# Version d'un nom de kit (resco-0.7.0-rc2.tar.gz → 0.7.0-rc2) ; rien si le nom n'est pas celui d'un kit.
kit_version() {
    local name
    name="$(basename "$1")"
    if [[ "$name" =~ ^resco-([0-9][0-9A-Za-z.+-]*)\.tar\.gz$ && "$name" != *-source.tar.gz ]]; then
        printf '%s' "${BASH_REMATCH[1]}"
    fi
}

# Le kit le plus récent trouvé là où WinSCP dépose les fichiers (chemin seul ; rien si aucun).
find_newest_kit() {
    local dir file version best="" best_version=""
    for dir in $RESCO_KIT_DIRS; do
        [[ -d "$dir" ]] || continue
        while IFS= read -r -d '' file; do
            version="$(kit_version "$file")"
            [[ -n "$version" ]] || continue
            [[ "$version" =~ ^[0-9]+(\.[0-9]+){1,2}([A-Za-z0-9._+-]*)$ ]] || continue
            if [[ -z "$best" ]] || version_older_than "$best_version" "$version"; then
                best="$file"
                best_version="$version"
            fi
        done < <(find "$dir" -maxdepth 3 -type f -name 'resco-*.tar.gz' -print0 2>/dev/null)
    done
    printf '%s' "$best"
}

installed_version() {
    local current
    current="$(current_release)"
    if [[ -n "$current" && -r "$current/VERSION" ]]; then tr -d '[:space:]' <"$current/VERSION"; fi
}

# Vrai si Debian demande un redémarrage : fichier posé par les paquets, ou noyau installé plus récent que celui qui
# tourne (le cas d'une machine virtuelle mise à jour sans redémarrer).
reboot_needed() {
    local newest
    [[ -e "$RESCO_REBOOT_FLAG" ]] && return 0
    newest="$(find "$RESCO_BOOT_DIR" -maxdepth 1 -name 'vmlinuz-*' -printf '%f\n' 2>/dev/null |
        sed 's/^vmlinuz-//' | sort -V | tail -n 1)"
    [[ -n "$newest" && "$newest" != "$RESCO_RUNNING_KERNEL" ]]
}

# apt-get avec des réponses fixes : aucune question de Debian à l'écran, réglages adaptés à la main gardés.
apt_run() {
    LC_ALL=C DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l APT_LISTCHANGES_FRONTEND=none \
        apt-get -o DPkg::Lock::Timeout=600 -o Acquire::Retries=1 -o Acquire::http::Timeout=30 \
        -o Acquire::https::Timeout=30 "$@"
}

# Mises à jour en attente, selon la dernière liste téléchargée : une ligne « paquet version » par paquet.
pending_packages() {
    apt_run -s -o Debug::NoLocking=1 --with-new-pkgs upgrade 2>/dev/null |
        awk '$1 == "Inst" { version = $3; if (version ~ /^\[/) version = $4; gsub(/[()]/, "", version); print $2, version }'
}

# Paquets retenus (ils demanderaient d'en retirer d'autres) : à voir avec la DSI.
kept_back_packages() {
    apt_run -s -o Debug::NoLocking=1 --with-new-pkgs upgrade 2>/dev/null |
        awk '/kept back:$/ { on = 1; next } on && /^  / { for (i = 1; i <= NF; i++) print $i; next } { on = 0 }'
}

# Contrôle de santé de Rendevo (rien à contrôler s'il n'est pas installé). Les réglages de resco.env sont lus dans un
# sous-shell : ses secrets ne passent pas aux autres programmes lancés ici (apt-get et les scripts des paquets).
site_ok() {
    [[ -n "$(current_release)" ]] || return 0
    (
        if [[ -r "$RESCO_ENV_FILE" ]]; then load_env_file "$RESCO_ENV_FILE"; fi
        wait_health "${1:-30}" "${2:-2}"
    )
}

# =============================================================================
# Résultats, pour le bilan
# =============================================================================
DEBIAN_RESULT="non demandé"
DEBIAN_CODE=0
RENDEVO_RESULT="non demandé"
RENDEVO_CODE=0
SITE_RESULT=""

# =============================================================================
# Debian
# =============================================================================
update_debian() {
    local pending count kept backup current log_apt
    step "Debian : logiciels du serveur"
    if ! command -v apt-get >/dev/null 2>&1; then
        DEBIAN_RESULT="✗ impossible : ce serveur n'a pas apt-get (ce n'est pas Debian)"
        DEBIAN_CODE=1
        return 0
    fi
    # Détail d'apt-get (long, en anglais) à part, à côté du journal du lancement.
    log_apt="${LOG_FILE%.log}-apt.txt"
    log_info "Lecture de la liste des mises à jour (sources du serveur : /etc/apt/sources.list.d/)…"
    if ! apt_run update >"$log_apt" 2>&1 || grep -qE '^(Err|E):|Failed to fetch|Some index files failed' "$log_apt"; then
        sed -n '/^\(Err\|E\|W\):/p' "$log_apt" | head -n 8 >&2
        log_error "Le serveur ne joint pas ses sources de mises à jour Debian. Rien n'a été modifié."
        log_info "Sans accès à internet, la DSI doit fournir un miroir Debian ou un proxy (réglé dans /etc/apt/)."
        DEBIAN_RESULT="✗ sources de mises à jour injoignables : rien n'a été modifié (voir la DSI)"
        DEBIAN_CODE=1
        return 0
    fi
    if ! pending="$(pending_packages)"; then
        log_error "Debian n'arrive pas à calculer les mises à jour (dépendances cassées ?). Rien n'a été modifié."
        log_info "À faire par la DSI : « apt-get -s upgrade » pour voir le problème."
        DEBIAN_RESULT="✗ mises à jour impossibles à calculer : rien n'a été modifié (voir la DSI)"
        DEBIAN_CODE=1
        return 0
    fi
    kept="$(kept_back_packages | paste -sd' ' || true)"
    count="$(grep -c . <<<"$pending" || true)"
    if [[ "$count" -eq 0 ]]; then
        log_info "Debian est déjà à jour."
        DEBIAN_RESULT="✓ déjà à jour"
        if [[ -n "$kept" ]]; then
            log_warn "Paquets retenus (ils demanderaient d'en retirer d'autres), à voir avec la DSI : $kept"
            DEBIAN_RESULT="✓ à jour, sauf des paquets retenus à voir avec la DSI : $kept"
        fi
        return 0
    fi
    log_info "$count mise(s) à jour à installer :"
    head -n 15 <<<"$pending" | sed 's/^/    /' >&2
    if [[ "$count" -gt 15 ]]; then log_info "    … et $((count - 15)) autre(s)."; fi
    if ! ask_yes_no "Installer ces $count mise(s) à jour de Debian ?" o; then
        DEBIAN_RESULT="— $count mise(s) à jour disponibles, pas installées (réponse « non »)"
        return 0
    fi

    current="$(current_release)"
    if [[ -n "$current" ]]; then
        log_info "Sauvegarde de la base avant les mises à jour…"
        if ! backup="$(
            load_env_file "$RESCO_ENV_FILE"
            export_pg_environment
            run_as_resco "$current/scripts/backup.sh" --type avant-maj | tail -n 1
        )" || [[ ! -f "$backup" ]]; then
            log_error "La sauvegarde a échoué : les mises à jour de Debian ne sont pas installées, rien n'a été modifié."
            DEBIAN_RESULT="✗ sauvegarde impossible : rien n'a été modifié"
            DEBIAN_CODE=1
            return 0
        fi
        log_info "Sauvegarde : $backup"
    fi

    log_info "Installation en cours (quelques minutes ; détail dans $log_apt)…"
    if ! apt_run -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
        --with-new-pkgs upgrade >>"$log_apt" 2>&1; then
        tail -n 20 "$log_apt" >&2
        log_error "L'installation des mises à jour de Debian s'est arrêtée en cours de route."
        log_info "À faire par la DSI : lire $log_apt, puis « dpkg --configure -a » et « apt-get -f install »."
        DEBIAN_RESULT="✗ installation interrompue : INTERVENTION de la DSI nécessaire (journal : $log_apt)"
        DEBIAN_CODE=2
        return 0
    fi
    DEBIAN_RESULT="✓ $count mise(s) à jour installée(s)"
    if [[ -n "$kept" ]]; then
        log_warn "Paquets retenus (ils demanderaient d'en retirer d'autres), à voir avec la DSI : $kept"
        DEBIAN_RESULT="$DEBIAN_RESULT ; paquets retenus à voir avec la DSI : $kept"
    fi

    # Rendevo garde en mémoire les anciennes bibliothèques (Python, OpenSSL…) jusqu'à son redémarrage.
    if [[ -n "$current" ]]; then
        log_info "Redémarrage de Rendevo, pour qu'il utilise les bibliothèques à jour…"
        systemctl try-restart resco.service || true
        if ! site_ok 30 2; then
            log_error "Après les mises à jour de Debian, Rendevo ne répond plus (page /sante)."
            log_info "À faire : « systemctl status resco » et « journalctl -u resco -n 50 », puis docs/exploitation/incident.md."
            DEBIAN_RESULT="$DEBIAN_RESULT ; ✗ Rendevo ne répond plus ensuite : INTERVENTION nécessaire"
            DEBIAN_CODE=2
        fi
    fi
    return 0
}

# =============================================================================
# Rendevo
# =============================================================================

# Vérifie le kit copié dans DOSSIER : signature si possible, sinon empreinte. 0 = authentique, 1 = refusé.
check_kit() {
    local dir="$1" kit="$2" actual typed tries
    if [[ -f "$RESCO_TRUSTED_SIGNERS" && -f "$dir/SHA256SUMS" && -f "$dir/SHA256SUMS.sig" ]]; then
        log_info "Clé de l'auteur installée et kit signé : vérification de la signature."
        if "$SCRIPT_DIR/verify_release.sh" "$dir"; then
            return 0
        fi
        log_error "Signature ou empreintes non conformes : ce kit n'est PAS installé. Prévenez l'auteur par téléphone."
        return 1
    fi

    actual="$(sha256sum "$dir/$kit" | cut -c1-64)"
    if [[ -n "$EXPECTED" ]]; then
        if [[ "$(normalized_fingerprint "$EXPECTED")" == "$actual" ]]; then
            log_info "Empreinte du kit conforme à celle reçue à part."
            return 0
        fi
        log_error "L'empreinte du kit ne correspond pas à celle donnée : ce kit n'est PAS installé."
        log_info "Empreinte du kit : $(grouped_fingerprint "$dir/$kit")"
        return 1
    fi
    if [[ ! -t 0 || "${RESCO_ASSUME_YES:-0}" == "1" ]]; then
        log_error "Sans question à l'écran, donnez l'empreinte reçue à part : --empreinte \"…\". Le kit n'est pas installé."
        return 1
    fi

    printf '\nComparez l'"'"'empreinte du kit avec celle reçue à part (SMS ou téléphone).\n' >&2
    for tries in 1 2 3; do
        read -r -p "Tapez l'empreinte reçue (16 groupes de 4 caractères), ou appuyez sur Entrée pour la comparer à l'écran : " typed || typed=""
        if [[ -z "$(normalized_fingerprint "$typed")" ]]; then
            printf '\n    Empreinte du kit : %s\n\n' "$(grouped_fingerprint "$dir/$kit")" >&2
            if ask_yes_no "Les 16 groupes sont-ils identiques, un par un, à l'empreinte reçue ?" n; then
                return 0
            fi
            log_error "Empreinte différente : ce kit n'est PAS installé. Appelez la personne qui vous l'a remis."
            return 1
        fi
        if [[ "$(normalized_fingerprint "$typed")" == "$actual" ]]; then
            log_info "Empreinte conforme."
            return 0
        fi
        log_warn "Ce n'est pas la même empreinte (essai $tries sur 3). Vérifiez la saisie, groupe par groupe."
    done
    log_error "Empreinte différente : ce kit n'est PAS installé. Appelez la personne qui vous l'a remis."
    return 1
}

update_rendevo() {
    local current version kit_name dir code extra listing path
    step "Rendevo"
    current="$(installed_version)"
    if [[ -z "$current" ]]; then
        log_error "Rendevo n'est pas installé sur ce serveur : utilisez le kit d'installation et son guide."
        RENDEVO_RESULT="✗ Rendevo n'est pas installé ici"
        RENDEVO_CODE=1
        return 0
    fi
    if [[ -z "$KIT" ]]; then KIT="$(find_newest_kit)"; fi
    if [[ -z "$KIT" ]]; then
        log_info "Aucun kit de Rendevo sur le serveur (fichier resco-<version>.tar.gz dans /root ou /home/…)."
        RENDEVO_RESULT="✓ rien à faire : aucun nouveau kit (version $current en service)"
        return 0
    fi
    [[ -f "$KIT" ]] || die "Kit introuvable : $KIT"
    version="$(kit_version "$KIT")"
    [[ -n "$version" ]] || die "Ce fichier n'est pas un kit de Rendevo (nom attendu : resco-<version>.tar.gz) : $KIT"
    validate_version "$version"
    log_info "Version en service : $current. Kit trouvé : $KIT (version $version)."
    if [[ "$version" == "$current" ]]; then
        RENDEVO_RESULT="✓ déjà à jour (version $current) : vous pouvez supprimer $KIT"
        log_info "Ce kit est déjà en service : rien à faire."
        return 0
    fi
    if version_older_than "$version" "$current"; then
        RENDEVO_RESULT="— kit plus ancien que la version en service ($version < $current) : rien n'est fait"
        log_warn "Ce kit est plus ancien que la version en service : rien n'est fait (pour revenir en arrière : rollback.sh)."
        return 0
    fi
    if [[ "$(free_mb "$RESCO_MAJ_WORK")" -lt 1024 ]]; then
        log_error "Moins de 1 Go libre dans $RESCO_MAJ_WORK pour ouvrir le kit : libérez de la place. Rien n'a été modifié."
        RENDEVO_RESULT="✗ place insuffisante sur le disque : rien n'a été modifié"
        RENDEVO_CODE=1
        return 0
    fi

    # Copie dans un dossier de root, fermé aux autres : le kit ne peut plus changer entre la vérification et
    # l'ouverture (un compte comme « gestion » peut écrire dans son propre dossier).
    kit_name="$(basename "$KIT")"
    dir="$(mktemp -d "$RESCO_MAJ_WORK/rendevo-$version.XXXXXX")"
    cp -- "$KIT" "$dir/$kit_name"
    for extra in SHA256SUMS SHA256SUMS.sig; do
        if [[ -f "$(dirname "$KIT")/$extra" ]]; then cp -- "$(dirname "$KIT")/$extra" "$dir/$extra"; fi
    done
    if ! check_kit "$dir" "$kit_name"; then
        rm -rf -- "$dir"
        RENDEVO_RESULT="✗ kit refusé (empreinte ou signature) : rien n'a été modifié"
        RENDEVO_CODE=1
        return 0
    fi

    # Une seule racine, resco-<version>/, et aucun chemin qui en sorte. (Liste lue en entier d'abord : avec « grep -q »
    # dans un tube, tar arrêté en cours de route ferait échouer le tube, et le contrôle passerait sans rien voir.)
    listing="$(tar -tzf "$dir/$kit_name" 2>/dev/null)" || listing="?"
    while IFS= read -r path; do
        if [[ "$path" != "resco-$version" && "$path" != "resco-$version/"* ]] || [[ "/$path/" == */../* ]]; then
            listing="?"
            break
        fi
    done <<<"$listing"
    if [[ "$listing" == "?" ]]; then
        rm -rf -- "$dir"
        log_error "Le contenu du kit n'est pas celui attendu (dossier resco-$version) : il n'est pas installé."
        RENDEVO_RESULT="✗ kit refusé (contenu inattendu) : rien n'a été modifié"
        RENDEVO_CODE=1
        return 0
    fi
    tar -xzf "$dir/$kit_name" -C "$dir" --no-same-owner
    [[ -x "$dir/resco-$version/deploy/upgrade.sh" ]] || {
        rm -rf -- "$dir"
        RENDEVO_RESULT="✗ kit incomplet (deploy/upgrade.sh absent) : rien n'a été modifié"
        RENDEVO_CODE=1
        return 0
    }

    log_info "Mise à jour avec l'outil du kit (deploy/upgrade.sh) : il demande confirmation, fait une sauvegarde et"
    log_info "remet l'ancienne version en service si quelque chose échoue."
    code=0
    (cd "$dir/resco-$version" && ./deploy/upgrade.sh "${UPGRADE_OPTIONS[@]}") || code=$?
    case "$code" in
        0)
            RENDEVO_RESULT="✓ version $version en service (avant : $current)"
            rm -rf -- "$dir"
            ;;
        1)
            RENDEVO_RESULT="✗ échec : l'ancienne version $current a été remise en service (voir les messages ci-dessus)"
            RENDEVO_CODE=1
            rm -rf -- "$dir"
            ;;
        *)
            RENDEVO_RESULT="✗ INTERVENTION nécessaire : le site est arrêté (voir les messages ci-dessus ; kit gardé dans $dir)"
            RENDEVO_CODE=2
            ;;
    esac
    return 0
}

# =============================================================================
# État, sans rien changer
# =============================================================================
show_state() {
    local current kit count last
    step "État du serveur (rien n'est modifié)"
    current="$(installed_version)"
    log_info "Rendevo en service : ${current:-non installé}"
    kit="$(find_newest_kit)"
    if [[ -n "$kit" ]]; then
        log_info "Kit trouvé : $kit (version $(kit_version "$kit"))"
    else
        log_info "Kit trouvé : aucun (fichier resco-<version>.tar.gz dans /root ou /home/…)"
    fi
    if command -v apt-get >/dev/null 2>&1; then
        count="$(pending_packages | grep -c . || true)"
        last="$(find /var/lib/apt/lists -maxdepth 1 -name '*Packages*' -printf '%TY-%Tm-%Td %TH:%TM\n' 2>/dev/null | sort | tail -n 1)"
        log_info "Mises à jour de Debian en attente : $count (selon la liste du ${last:-jour inconnu} ; « --debian » la relit)"
    fi
    if reboot_needed; then log_info "Redémarrage demandé par Debian : oui"; else log_info "Redémarrage demandé par Debian : non"; fi
}

# =============================================================================
# Déroulement
# =============================================================================
require_root
require_command sha256sum tar find flock awk

if [[ -z "$ACTION" ]]; then
    [[ -t 0 ]] || die "Choisissez quoi mettre à jour : --tout, --debian ou --rendevo (voir --aide)."
    printf '\nRendevo : mise à jour du serveur\n\n' >&2
    MENU_VERSION="$(installed_version)"
    printf '  Rendevo en service : %s\n' "${MENU_VERSION:-non installé}" >&2
    MENU_KIT="$(find_newest_kit)"
    if [[ -n "$MENU_KIT" ]]; then
        printf '  Kit sur le serveur : %s (version %s)\n' "$MENU_KIT" "$(kit_version "$MENU_KIT")" >&2
    else
        printf '  Kit sur le serveur : aucun\n' >&2
    fi
    printf '\nQue voulez-vous mettre à jour ?\n' >&2
    printf '  1  Tout : Debian, puis Rendevo\n  2  Debian seulement (logiciels du serveur)\n' >&2
    printf '  3  Rendevo seulement\n  4  Voir l'"'"'état, sans rien changer\n  0  Quitter\n\n' >&2
    read -r -p "Votre choix : " CHOICE || CHOICE=0
    case "${CHOICE// /}" in
        1) ACTION=tout ;;
        2) ACTION=debian ;;
        3) ACTION=rendevo ;;
        4) ACTION=etat ;;
        *)
            log_info "Rien n'a été fait."
            exit 0
            ;;
    esac
fi

if [[ "$ACTION" == "etat" ]]; then
    show_state
    exit 0
fi

# Un seul lancement à la fois (deux mises à jour en même temps se gêneraient).
install -d -m 0700 "$RESCO_MAJ_WORK" "$RESCO_MAJ_LOG_DIR"
exec 9>"$RESCO_MAJ_LOCK"
flock -n 9 || die "Une autre mise à jour est déjà en cours sur ce serveur : attendez qu'elle se termine."

LOG_FILE="$RESCO_MAJ_LOG_DIR/$(date +%Y-%m-%d_%H%M%S).log"
exec > >(tee -a "$LOG_FILE") 2>&1
log_info "Journal de cette mise à jour : $LOG_FILE"
find "$RESCO_MAJ_LOG_DIR" -maxdepth 1 -name '*.log' -printf '%T@ %p\n' | sort -rn |
    tail -n +"$((RESCO_MAJ_LOGS_TO_KEEP + 1))" | cut -d' ' -f2- | xargs -r rm -f --
find "$RESCO_MAJ_LOG_DIR" -maxdepth 1 -name '*-apt.txt' -mtime +90 -delete 2>/dev/null || true

if [[ "$ACTION" == "tout" || "$ACTION" == "debian" ]]; then
    update_debian
fi
if [[ "$ACTION" == "tout" || "$ACTION" == "rendevo" ]]; then
    if [[ "$DEBIAN_CODE" -eq 2 ]]; then
        RENDEVO_RESULT="— pas lancé : Debian demande d'abord une intervention"
    else
        update_rendevo
    fi
fi

# Contrôle final du site (sauf s'il est arrêté exprès pour une intervention).
if [[ -n "$(current_release)" && "$RENDEVO_CODE" -ne 2 ]]; then
    if site_ok 10 2; then SITE_RESULT="✓ répond"; else SITE_RESULT="✗ ne répond pas : INTERVENTION nécessaire"; fi
fi

step "Bilan"
log_info "Debian  : $DEBIAN_RESULT"
log_info "Rendevo : $RENDEVO_RESULT"
if [[ -n "$SITE_RESULT" ]]; then log_info "Site    : $SITE_RESULT"; fi
EXIT=0
if [[ "$DEBIAN_CODE" -eq 1 || "$RENDEVO_CODE" -eq 1 ]]; then EXIT=1; fi
if [[ "$DEBIAN_CODE" -eq 2 || "$RENDEVO_CODE" -eq 2 || "$SITE_RESULT" == ✗* ]]; then EXIT=2; fi

if reboot_needed; then
    log_info "Redémarrage : Debian le demande (nouveau noyau ou bibliothèque système)."
    if [[ "$EXIT" -eq 2 ]]; then
        log_info "Ne redémarrez pas avant l'intervention demandée ci-dessus."
    elif [[ "$REBOOT_AUTO" == "1" ]]; then
        log_info "Redémarrage du serveur maintenant (option --redemarrer). Le site revient dans une minute environ."
        systemctl reboot
    elif [[ -t 0 && "${RESCO_ASSUME_YES:-0}" != "1" ]] &&
        ask_yes_no "Redémarrer le serveur maintenant ? Le site sera coupé environ une minute." n; then
        log_info "Redémarrage du serveur. Le site revient dans une minute environ."
        systemctl reboot
    else
        log_info "Pensez à redémarrer le serveur à un moment calme : « systemctl reboot »."
    fi
else
    log_info "Redémarrage : pas nécessaire."
fi
exit "$EXIT"
