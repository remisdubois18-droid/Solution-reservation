#!/usr/bin/env bash
# shellcheck shell=bash
# =============================================================================
# Rendevo — signature numérique des archives livrées (fonctions partagées par
# scripts/build_release.sh, côté auteur, et deploy/install.sh et deploy/upgrade.sh, côté DSI,
# par l'intermédiaire de scripts/lib/release.sh). Sourcé après common.sh.
#
# Pourquoi : SHA256SUMS prouve qu'une archive n'a pas été abîmée, pas qu'elle vient de l'auteur
# (quiconque modifie l'archive peut recalculer les empreintes). La signature de SHA256SUMS avec la
# clé privée de l'auteur le prouve : seul le détenteur de cette clé peut la produire, et chacun
# peut la vérifier avec la clé publique correspondante, transmise à la DSI par un second canal.
#
# Outil : « ssh-keygen -Y sign / -Y verify » (paquet openssh-client, présent sur presque tous les
# serveurs Debian 13, aucune dépendance nouvelle). Choisi plutôt que GnuPG parce que la clé
# publique tient sur une ligne, que son empreinte (SHA256:…) est celle que les administrateurs
# comparent déjà pour SSH, et qu'il n'y a ni trousseau, ni modèle de confiance, ni date
# d'expiration implicite à gérer : la liste des clés acceptées est un simple fichier texte.
# Voir docs/exploitation/signature.md.
#
# Fichiers :
#   SHA256SUMS.sig                       signature détachée de SHA256SUMS, à côté de lui
#                                        (dans dist/ ET à la racine de l'archive d'installation) ;
#   /etc/resco/signataires-autorises     clé(s) publique(s) de confiance, au format « allowed_signers »
#                                        d'OpenSSH, installée(s) par la DSI. JAMAIS lue dans l'archive.
# =============================================================================

# Espace de noms de la signature : une signature faite pour autre chose (connexion SSH, commit git…)
# avec la même clé n'est pas acceptée comme signature de livraison, et inversement.
RESCO_SIGNATURE_NAMESPACE="resco-livraison"
# Nom (« principal ») sous lequel la DSI inscrit la clé de l'auteur dans le fichier de confiance.
RESCO_SIGNATURE_PRINCIPAL="prj-resco"
RESCO_TRUSTED_SIGNERS="${RESCO_TRUSTED_SIGNERS:-$RESCO_ETC/signataires-autorises}"
# 1 = l'opérateur a demandé explicitement d'installer une archive non signée (option --sans-signature).
RESCO_ALLOW_UNSIGNED="${RESCO_ALLOW_UNSIGNED:-0}"

# --- Côté auteur -----------------------------------------------------------------

# Contrôle, avant une longue construction, que la clé de signature est utilisable.
check_signing_key() {
    local key="$1"
    command -v ssh-keygen >/dev/null 2>&1 ||
        die "La commande ssh-keygen est introuvable (paquet openssh-client) : impossible de signer."
    [[ -f "$key" && -r "$key" ]] || die "Clé de signature introuvable ou illisible : $key"
}

# sign_file <clé> <fichier> : écrit <fichier>.sig (signature détachée), puis la contrôle.
# <clé> est la clé privée, ou la clé publique (.pub) si la clé privée est chargée dans ssh-agent.
# Si la clé est protégée par une phrase de passe, ssh-keygen la demande au terminal.
# Affiche (sur la sortie standard) l'empreinte de la clé qui a signé.
sign_file() {
    local key="$1" file="$2" output
    rm -f -- "$file.sig" "$file.sig.tmp"
    # Données sur l'entrée standard, signature sur la sortie : pas de question « écraser ? ».
    if ! ssh-keygen -q -Y sign -f "$key" -n "$RESCO_SIGNATURE_NAMESPACE" <"$file" >"$file.sig.tmp"; then
        rm -f -- "$file.sig.tmp"
        die "Échec de la signature de $file avec la clé $key (phrase de passe, clé ou agent ?)."
    fi
    mv -f -- "$file.sig.tmp" "$file.sig"
    output="$(ssh-keygen -Y check-novalidate -n "$RESCO_SIGNATURE_NAMESPACE" -s "$file.sig" <"$file" 2>&1)" ||
        die "La signature produite pour $file ne se vérifie pas : $output"
    signature_fingerprint "$output"
}

# Extrait l'empreinte « SHA256:… » d'un message de ssh-keygen (« Good … signature … key SHA256:… »).
signature_fingerprint() {
    grep -oE 'SHA256:[A-Za-z0-9+/=]+' <<<"$1" | head -n 1
}

# --- Côté DSI ----------------------------------------------------------------------

# verify_signature <fichier> <signature> <fichier_de_confiance> : vérifie la signature avec les clés
# de confiance. Affiche l'empreinte de la clé en cas de succès ; renvoie 1 (message sur la sortie
# d'erreur) sinon.
verify_signature() {
    local file="$1" sig="$2" trusted="$3" output
    if output="$(ssh-keygen -Y verify -f "$trusted" -I "$RESCO_SIGNATURE_PRINCIPAL" \
        -n "$RESCO_SIGNATURE_NAMESPACE" -s "$sig" <"$file" 2>&1)"; then
        signature_fingerprint "$output"
        return 0
    fi
    printf '%s\n' "$output" >&2
    return 1
}

# Le fichier de confiance décide de ce qui sera installé en root : il ne doit être modifiable que
# par root (ou, pour les essais, par l'utilisateur qui lance le script).
check_trusted_signers_file() {
    local trusted="$1" owner mode
    owner="$(stat -L -c '%u' -- "$trusted")"
    mode="$(stat -L -c '%a' -- "$trusted")"
    [[ "$owner" == "0" || "$owner" == "$(id -u)" ]] ||
        die "$trusted doit appartenir à root (propriétaire actuel : uid $owner)."
    (((8#$mode & 8#022) == 0)) ||
        die "$trusted ne doit être modifiable que par son propriétaire (droits actuels : $mode ; corrigez avec chmod 644)."
    # Premier champ d'une ligne (liste de noms séparés par des virgules), hors commentaires.
    grep -qE "^[[:space:]]*([^#[:space:]]*,)?$RESCO_SIGNATURE_PRINCIPAL(,[^[:space:]]*)?[[:space:]]" "$trusted" ||
        die "$trusted ne contient aucune ligne pour « $RESCO_SIGNATURE_PRINCIPAL » (voir docs/exploitation/signature.md)."
}

# Fichiers présents dans l'archive décompressée mais absents de SHA256SUMS : une archive signée ne
# doit rien contenir d'autre que ce que l'auteur a signé (un module Python ajouté serait chargé).
list_unlisted_files() {
    local src="$1"
    (
        cd "$src" || exit 1
        LC_ALL=C comm -23 \
            <(find . -mindepth 1 ! -type d -printf '%P\n' | grep -vxE 'SHA256SUMS|SHA256SUMS\.sig' | LC_ALL=C sort) \
            <(grep -E '^[0-9a-f]{64} [ *]' SHA256SUMS | cut -c67- | LC_ALL=C sort)
    )
}

# verify_archive_signature <dossier> : vérifie SHA256SUMS.sig dans l'archive décompressée.
#   - aucune clé de confiance installée : rien n'est imposé (comportement des versions précédentes),
#     on signale seulement ce qui pourrait être vérifié ;
#   - clé de confiance installée : la DSI a choisi la vérification ; une signature absente ou
#     invalide arrête le script. Seule une archive SANS signature peut être acceptée, et seulement sur
#     demande explicite (--sans-signature). Une signature invalide n'est jamais acceptée.
verify_archive_signature() {
    local src="$1" trusted="$RESCO_TRUSTED_SIGNERS" sig="$1/SHA256SUMS.sig" fingerprint unlisted
    # Un lien symbolique cassé n'est pas « aucun fichier » : il est refusé plus bas (pas de -f).
    if [[ ! -e "$trusted" && ! -L "$trusted" ]]; then
        if [[ -f "$sig" ]]; then
            log_warn "L'archive est signée, mais aucune clé de confiance n'est installée ($trusted) : signature NON vérifiée. Pour vérifier l'authenticité des archives, voir docs/exploitation/signature.md."
        else
            log_info "Archive non signée et aucune clé de confiance installée : seules les empreintes sont vérifiées ici. Son authenticité repose sur la comparaison, AVANT de la décompresser, de son empreinte avec celle reçue à part de l'auteur (SMS, téléphone)."
        fi
        return 0
    fi
    [[ -f "$trusted" ]] || die "$trusted n'est pas un fichier."
    check_trusted_signers_file "$trusted"
    if [[ ! -f "$sig" ]]; then
        if [[ "$RESCO_ALLOW_UNSIGNED" == "1" ]]; then
            log_warn "Archive NON signée, installée à votre demande (--sans-signature) malgré la clé de confiance $trusted : son authenticité n'est pas prouvée."
            return 0
        fi
        die "Archive NON signée (pas de SHA256SUMS.sig) alors qu'une clé de confiance est installée ($trusted). Vérifiez la provenance de l'archive. Si vous l'avez reçue par un canal sûr et voulez l'installer quand même, relancez avec --sans-signature."
    fi
    [[ -f "$src/SHA256SUMS" ]] || die "L'archive contient SHA256SUMS.sig mais pas SHA256SUMS : archive incomplète."
    command -v ssh-keygen >/dev/null 2>&1 ||
        die "La commande ssh-keygen est introuvable : installez le paquet openssh-client pour vérifier la signature."
    fingerprint="$(verify_signature "$src/SHA256SUMS" "$sig" "$trusted")" ||
        die "SIGNATURE INVALIDE : l'archive n'a pas été signée par une clé de confiance de $trusted, ou SHA256SUMS a été modifié. NE L'INSTALLEZ PAS : signalez-le à l'auteur et retéléchargez l'archive."
    # Aucun lien symbolique : un lien portant le nom d'un fichier listé passerait le contrôle des
    # empreintes tout en désignant un fichier hors de l'archive (l'archive n'en contient jamais).
    unlisted="$(cd "$src" && find . -mindepth 1 -type l -printf '%P\n')"
    if [[ -n "$unlisted" ]]; then
        head -n 20 <<<"$unlisted" >&2
        die "L'archive contient des liens symboliques (voir ci-dessus), ce que n'en contient jamais une archive authentique. Repartez d'une archive fraîchement décompressée."
    fi
    unlisted="$(list_unlisted_files "$src")"
    if [[ -n "$unlisted" ]]; then
        # Pas de tube vers head : avec une très longue liste, « set -o pipefail » arrêterait le script
        # (SIGPIPE) avant le message d'erreur.
        head -n 20 <<<"$unlisted" >&2
        die "L'archive contient des fichiers qui ne figurent pas dans SHA256SUMS signé (voir ci-dessus) : elle a été modifiée après sa signature. Repartez d'une archive fraîchement décompressée."
    fi
    log_info "Signature de l'archive conforme (clé de confiance ${fingerprint:-inconnue})."
}
