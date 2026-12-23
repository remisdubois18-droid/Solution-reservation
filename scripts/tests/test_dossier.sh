#!/usr/bin/env bash
# =============================================================================
# Test du dossier d'exploitation (docs/exploitation/dossier-exploitation.md), remis en Word (modifiable) dans le kit.
#
# Garanties vérifiées :
#   1. versions cohérentes : version du document (en-tête « version-document ») = première ligne du tableau des
#      versions ; section 1 et sommaire à la version du fichier VERSION ; seules valeurs à remplacer : @VERSION@ et
#      @DOCVERSION@ ;
#   2. chaque ligne du sommaire mène à un titre du dossier ;
#   3. les messages cités (ce que la personne doit voir à l'écran) existent mot pour mot dans les scripts et les
#      écrans de Rendevo : un message changé dans un script sans le dossier fait échouer ce test ;
#   4. les commandes resco-… citées sont des raccourcis posés par l'installation (scripts/lib/release.sh) ;
#   5. un seul kit, tout au même endroit : le nom du kit et du script de mise à jour sont ceux de la construction, le
#      document Word et chaque fichier de l'annexe 1 y sont mis (le document sauf avec --sans-dossier, en intégration
#      continue), la fiche des valeurs propres à Montluçon comprise,
#      et le dossier ne fait rien déposer hors de /root ;
#   6. si les outils sont là (pandoc, python-docx) : le document Word est fabriqué, au format A4, nommé selon la
#      charte, avec l'en-tête et le pied de page de la charte et la fiche des valeurs propres à Montluçon.
#      Sinon ce contrôle est sauté (l'intégration continue n'a pas ces outils).
#
# Prérequis : bash, coreutils, grep. Usage :  scripts/tests/test_dossier.sh
# =============================================================================
# Style des tests du dépôt (« A && ok || fail ») ; textes cherchés tels quels (« $… » et accents graves) :
# shellcheck disable=SC2015,SC2016
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FAILURES=0
ok()   { echo "  ✓ $*"; }
fail() { echo "  ✗ $*"; FAILURES=$((FAILURES + 1)); }

D="$REPO/docs/exploitation/dossier-exploitation.md"
VERSION="$(tr -d '[:space:]' <"$REPO/VERSION")"

echo "== 1. Versions"
VDOC="$(sed -n 's/^version-document:[[:space:]]*"\{0,1\}\([0-9][0-9.]*\)"\{0,1\}[[:space:]]*$/\1/p' "$D" | head -n 1)"
[[ "$VDOC" =~ ^[0-9]+\.[0-9]+$ ]] && ok "version du document : $VDOC" || fail "version-document absente ou mal écrite ($VDOC)"
PREMIERE="$(awk '/^::: \{\.tableau \.historique\}/ { t = 1; n = 0; next } t && /^\|/ { n++; if (n == 3) { print; exit } }' "$D")"
[[ "$PREMIERE" == "| $VDOC "* ]] && ok "tableau des versions : première ligne en $VDOC" ||
    fail "première ligne du tableau des versions ≠ $VDOC : $PREMIERE"
grep -qxF "## 1. Ce qui change dans la version $VERSION {#change}" "$D" && ok "section 1 à la version $VERSION" ||
    fail "titre de la section 1 : pas « Ce qui change dans la version $VERSION »"
grep -qF -- "- [1. Ce qui change dans la version $VERSION](#change)" "$D" && ok "sommaire à la version $VERSION" ||
    fail "sommaire : pas « Ce qui change dans la version $VERSION »"
AUTRES="$(grep -o '@[A-Z]*@' "$D" | sort -u | grep -vxE '@(VERSION|DOCVERSION)@' | tr '\n' ' ')"
[[ -z "$AUTRES" ]] && ok "valeurs à remplacer : @VERSION@ et @DOCVERSION@ seulement" || fail "valeurs inconnues : $AUTRES"

echo "== 2. Sommaire"
LIENS="$(awk '/^::: sommaire/ { s = 1; next } s && /^:::/ { exit } s' "$D" | grep -o '](#[a-z0-9-]*)' | sed 's/^](#//; s/)$//')"
[[ "$(wc -w <<<"$LIENS")" -ge 10 ]] && ok "$(wc -w <<<"$LIENS") lignes au sommaire" || fail "sommaire trop court : $LIENS"
for id in $LIENS; do
    grep -qE "^## .*\{#$id( [^}]*)?\}$" "$D" || fail "sommaire : aucun titre {#$id}"
done

echo "== 3. Messages cités"
# Messages affichés par les scripts ou les écrans, cités tels quels dans le dossier.
MESSAGES=(
    "Rendevo : mise à jour de l'APPLICATION seulement, vers la version"
    "Rendevo : mise à jour du SYSTÈME seulement (logiciels de Debian), sans question."
    "(empreinte conforme)."
    "Version en service :"
    "Kit trouvé, mais pas celui attendu"
    "✓ déjà à jour"
    "✗ kit refusé : même numéro que la version en service"
    "Mise à jour de l'application terminée."
    "Mise à jour du système terminée."
    "INTERVENTION nécessaire"
    "sources de mises à jour injoignables"
    "Debian occupé par une mise à jour automatique"
    "Redémarrage du serveur maintenant (option --redemarrer)."
    "Journal de cette mise à jour :"
    "Redémarrage : pas nécessaire."
    "Debian seulement (logiciels du serveur)"
    "Redémarrer le serveur maintenant ? Le site sera coupé environ une minute."
    "Confirmer le retour à la version"
    "Kit vérifié :"
    "Deux fichiers chiffrés sont prêts dans"
    "Ce script doit être lancé en root"
    "DÉSINSTALLATION COMPLÈTE DE RENDEVO"
    "(autre chose = annuler) :"
    "Annulé : rien n'a été supprimé."
    "Rien à désinstaller"
    "Il reste :"
    "Rendevo est désinstallé : plus aucune donnée de l'application sur ce serveur, sauf ses sauvegardes"
    "Pour réinstaller (les réglages gardés seront proposés, seuls les mots de passe sont à retaper) :"
    "Réglages gardés à la désinstallation ("
    ") : ils sont proposés entre crochets"
    "Nom de domaine public du site"
    "Adresse IP du frontal de la DSI"
    "Réseau d'administration SSH de la DSI"
    "Installer le pare-feu"
    "Serveur(s) de temps de la DSI"
    "Mises à jour de sécurité automatiques ? oui/non"
    "Réseau de la supervision autorisé à lire /sante"
    "Certificat HTTPS : dsi, letsencrypt ou temporaire"
    "Relais d'envoi des e-mails (SMTP) de la DSI"
    "Port du relais (587 ou 465)"
    "Identifiant sur le relais"
    "Mot de passe sur le relais (ne s'affiche pas)"
    "Expéditeur des e-mails"
    "Votre adresse, pour recevoir un e-mail d'essai"
    "Régler maintenant la connexion des agents par l'annuaire ? oui/non"
    "Adresse du contrôleur, par son nom"
    "Adresse IPv4 fixe de ce contrôleur"
    "Chemin du fichier de l'autorité de certification"
    "Compte de service en lecture seule"
    "Mot de passe du compte de service (ne s'affiche pas)"
    "Unité d'organisation des agents"
    "Groupe d'admission (recommandé)"
    "Filtre de recherche des agents"
    "Attribut qui porte l'adresse e-mail des agents"
    "Seuil de verrouillage des comptes dans l'annuaire"
    "Minutes avant que l'annuaire remette à zéro son compteur d'échecs"
    "Adresse e-mail du premier administrateur"
    "Nom complet de l'administrateur"
    "Lancer l'installation avec ces réponses ?"
    "renseigné, non affiché"
    "qui n'est pas dans RESEAU_ADMIN"
    "Vérifiez MAINTENANT, depuis une SECONDE fenêtre, que vous pouvez toujours ouvrir une connexion SSH."
    "La nouvelle connexion SSH fonctionne-t-elle ? Sans réponse dans 3 minutes, le pare-feu est retiré. [o/N]"
    "Pare-feu actif : SSH depuis"
    "Mot de passe refusé"
    "Mot de passe (confirmation) :"
    "Installation terminée :"
    "Vérifications réussies :"
    "Échecs :"
    "Application en service (resco.service)"
    "Certificat temporaire de 30 jours en place (choisi aux questions)"
    "qui n'est pas ce serveur"
    "Téléphone du conservatoire, affiché aux familles"
    "E-mail de contact du conservatoire, affiché aux familles"
    "Coordonnées du conservatoire pour les familles"
    "Relais d'envoi des e-mails : aucun (choisi aux questions)"
    "Administrateur créé : AUCUN"
    "Contrôle de santé /sante"
    "Connexion par l'annuaire : contrôleur, certificat, compte de service et recherche d'essai (ldap_check)"
    "Informations à donner à la personne qui gère le relais"
    "Appliquer ces réglages d'ouverture vers l'extérieur ?"
    "Nom actuel du site :"
    ", remplacé par :"
    "Ouverture vers l'extérieur réglée"
    "7/8 Premier administrateur"
    "Préparer le système avec ces réponses ?"
    "Système prêt pour Rendevo."
    "Adresse du relais attendue par ce serveur (--frontal) :"
    "Phrase de passe des CLÉS, fichier rendevo-cles (12 caractères au moins, rien ne s'affiche) :"
    "Phrase de passe de la SAUVEGARDE, fichier rendevo-sauvegarde (12 caractères au moins, rien ne s'affiche) :"
    "La même phrase, une seconde fois :"
    "Deux fichiers chiffrés sont prêts dans"
    "Fichiers retirés du serveur"
    "Copie hors du serveur notée le"
    "échec(s),"
    "Activer la double authentification"
    "Activer et me connecter"
    "Imprimer les codes"
    "J'ai noté mes codes, continuer"
    "Code à 6 chiffres"
    "Export complet des données"
    "Demandes des familles"
    "Relier à l'annuaire"
    "Annuaire de la collectivité"
    "M'envoyer le lien d'activation"
    "Enregistrer votre téléphone"
    "Rendevo, version"
    "Modifier les textes du site"
)
SOURCES=("$REPO/deploy" "$REPO/scripts/lib" "$REPO/scripts/mise_a_jour.sh" "$REPO/scripts/mise_a_jour_automatique.sh"
    "$REPO/scripts/copie_hors_serveur.sh" "$REPO/scripts/infos_relais.sh" "$REPO/accounts" "$REPO/administration"
    "$REPO/core" "$REPO/staff" "$REPO/reports")
# Le texte du dossier et des sources, sans espaces insécables ni retours à la ligne dans les phrases : un message
# coupé en fin de ligne dans le dossier, ou écrit avec   dans le code, est quand même reconnu.
aplatir() { sed -e 's/\xc2\xa0/ /g' -e 's/\\u00a0/ /g' -e "s/&#39;/'/g" -e 's/&nbsp;/ /g' | tr -s ' \n' '  '; }
aplatir <"$D" >"$WORK/dossier.txt"
grep -rhI --exclude-dir=tests --exclude-dir=migrations -e '' "${SOURCES[@]}" 2>/dev/null | aplatir >"$WORK/sources.txt"
MANQUE=0
for m in "${MESSAGES[@]}"; do
    if ! grep -qF -- "$m" "$WORK/dossier.txt"; then
        fail "message absent du dossier : « $m »"; MANQUE=$((MANQUE + 1))
    elif ! grep -qF -- "$m" "$WORK/sources.txt"; then
        fail "message cité par le dossier mais absent des scripts et écrans : « $m »"; MANQUE=$((MANQUE + 1))
    fi
done
[[ "$MANQUE" -eq 0 ]] && ok "${#MESSAGES[@]} messages cités, tous présents dans les scripts ou les écrans"

echo "== 4. Commandes resco-…"
RACCOURCIS="$(sed -n 's/^[[:space:]]*"\(resco-[a-z-]*\) [a-z_]*\.sh"$/\1/p' "$REPO/scripts/lib/release.sh" | sort -u)"
[[ -n "$RACCOURCIS" ]] || fail "liste des raccourcis introuvable dans scripts/lib/release.sh"
CITEES="$( { grep -oE '`resco-[a-z][a-z-]*[ `]' "$D" | sed 's/^`//; s/[ `]$//'
             grep -oE '^resco-[a-z][a-z-]*( |$)' "$D" | sed 's/ $//'; } | sort -u)"
for c in $CITEES; do
    grep -qxF "$c" <<<"$RACCOURCIS" || fail "commande citée inconnue : $c (raccourcis : $(tr '\n' ' ' <<<"$RACCOURCIS"))"
done
[[ -n "$CITEES" ]] && ok "commandes citées : $(tr '\n' ' ' <<<"$CITEES")" || fail "aucune commande resco-… trouvée"
grep -qF "systemctl enable --now resco-ldap-check.timer" "$D" && [[ -f "$REPO/deploy/systemd/resco-ldap-check.timer" ]] &&
    ok "minuterie resco-ldap-check.timer livrée" || fail "resco-ldap-check.timer : cité mais absent de deploy/systemd/"

echo "== 5. Un seul kit, tout dans /root"
B="$REPO/scripts/build_release.sh"
grep -qF -- '--sans-dossier | ' "$B" && grep -qF 'PROCEDURE_WORD="docs/exploitation/PRJ-RESCO-Procedure-Exploitation-v1.0.docx"' "$B" &&
    [[ -f "$REPO/docs/exploitation/PRJ-RESCO-Procedure-Exploitation-v1.0.docx" ]] &&
    ok "build_release.sh : procédure validée (PRJ-RESCO) mise dans le kit, --sans-dossier possible" ||
    fail "build_release.sh : procédure d'exploitation validée absente du kit"
[[ "$(grep -cF 'cp "$DOSSIER" "$KIT_DOC/"' "$B")" -eq 1 ]] && ok "document Word copié dans la partie documentation/ du kit" ||
    fail "document Word pas copié dans le kit"
grep -qxF 'KIT_SERVEUR="$KIT_DIR/serveur"' "$B" && grep -qxF 'KIT_DOC="$KIT_DIR/documentation"' "$B" &&
    grep -qF '**`serveur/`**' "$D" && grep -qF '**`documentation/`**' "$D" &&
    ok "kit rangé en deux parties, serveur/ et documentation/, comme l'annexe 1" || fail "parties du kit : build_release.sh et l'annexe 1 diffèrent"
grep -qxF 'KIT="kit-RESCO-$VERSION.zip"' "$B" && grep -qF 'kit-RESCO-@VERSION@.zip' "$D" &&
    ! grep -qE 'Rendevo-kit-installation|Rendevo-mise-a-jour-[0-9@]' "$D" &&
    ok "nom du kit : kit-RESCO-<version>.zip, le même partout" || fail "nom du kit différent entre build_release.sh et le dossier"
grep -qxF 'APP_SCRIPT="Rendevo-mise-a-jour-application-$VERSION.sh"' "$B" &&
    grep -qxF 'SYS_SCRIPT="Rendevo-mise-a-jour-systeme-$VERSION.sh"' "$B" &&
    grep -qF 'install -m 0755 "$WORK/$APP_SCRIPT" "$KIT_SERVEUR/$APP_SCRIPT"' "$B" &&
    grep -qF 'install -m 0755 "$WORK/$SYS_SCRIPT" "$KIT_SERVEUR/$SYS_SCRIPT"' "$B" &&
    grep -qF 'bash Rendevo-mise-a-jour-application-@VERSION@.sh' "$D" &&
    grep -qF 'bash Rendevo-mise-a-jour-systeme-@VERSION@.sh' "$D" && ! grep -qF 'mise-a-jour-automatique' "$D" &&
    ok "deux scripts de mise à jour (application, système) rangés dans le kit, sous les noms cités" ||
    fail "scripts de mise à jour : pas dans le kit, ou autres noms"
ABSENTS=""
for f in GUIDE-MISE-A-JOUR-SIMPLE.md GUIDE-TOUT-EFFACER-ET-REINSTALLER.md GUIDE-INSTALLATION-SIMPLE.md GUIDE-ADMINISTRATEUR.md \
    PROCEDURE-INSTALLATION.md reponses-modele.conf domaines-email-temporaires.txt rendevo-fiche-infos.sh SHA256SUMS; do
    grep -qF "| \`$f\`" "$D" || ABSENTS+=" $f (annexe 1)"
    grep -qF "$f" "$B" || ABSENTS+=" $f (build_release.sh)"
done
grep -qF '`LISEZMOI.txt`' "$D" && grep -qF 'LISEZMOI.txt' "$B" || ABSENTS+=" LISEZMOI.txt"
[[ -z "$ABSENTS" ]] && ok "fichiers de l'annexe 1 mis dans le kit par la construction" || fail "annexe 1 et kit différents :$ABSENTS"
grep -qF 'python3 -m zipfile -e kit-RESCO-@VERSION@.zip /root && cd /root/kit-RESCO-@VERSION@' "$D" &&
    grep -qF 'folder = os.path.basename(destination)[: -len(".zip")] + "/"' "$B" &&
    ok "kit décompressé dans /root/kit-RESCO-<version> : un seul dossier" || fail "décompression du kit : commande ou dossier racine du .zip changés"
HORS_ROOT="$(grep -nE '/home|WinSCP' "$D" || true)"
[[ -z "$HORS_ROOT" ]] && ok "rien à déposer hors de /root (ni /home, ni WinSCP)" || fail "dépôt hors de /root : $HORS_ROOT"
# Le kit se vérifie tout seul : « sha256sum -c SHA256SUMS » aux étapes A4, B5 et C5, juste après la décompression,
# et plus aucune empreinte à recevoir à part (ni dans le dossier, ni dans les guides, ni dans le LISEZMOI du kit).
VERIF_OK=1
for etape in A4 B5 C5; do
    awk -v e="$etape" 'index($0, "### [" e "]{.num} Vérifier le kit") { t = 1 } t && /^sha256sum -c SHA256SUMS$/ { f = 1; exit }
        t && /^### \[/ && !index($0, "[" e "]") { exit } END { exit !f }' "$D" || VERIF_OK=0
done
A_PART="$(grep -nE 'reçue[s]? à part|reçue[s]? \*\*à part|fold -w4' "$D" "$REPO/docs/exploitation/guide-"*.md \
    "$REPO/docs/exploitation/repartir-de-zero.md" "$REPO/docs/exploitation/installation-pas-a-pas.md" || true)"
[[ "$VERIF_OK" == "1" && -z "$A_PART" ]] && grep -qF '         sha256sum -c SHA256SUMS' "$B" &&
    ok "kit vérifié par sha256sum -c SHA256SUMS (A4, B5, C5, LISEZMOI), plus d'empreinte reçue à part" ||
    fail "vérification du kit : étapes $VERIF_OK, empreinte à part : $A_PART"
grep -qF 'run: scripts/build_release.sh --sans-dossier' "$REPO/.github/workflows/ci.yml" &&
    ok "intégration continue : --sans-dossier" || fail "intégration continue : construction sans --sans-dossier"

echo "== 6. Document Word"
if "$REPO/scripts/fabriquer_dossier_word.sh" --verifier 2>/dev/null; then
    DOCX="$("$REPO/scripts/fabriquer_dossier_word.sh" --sortie "$WORK/word" 2>"$WORK/fabrication.log" | tail -n 1)"
    if [[ "$DOCX" == "$WORK/word/DSI_Dossier-Exploitation-Rendevo_v$VDOC.docx" && -f "$DOCX" ]]; then
        ok "document Word fabriqué : $(basename "$DOCX")"
        if [[ -n "${RESCO_PYTHON:-}" ]]; then PY="$RESCO_PYTHON"
        elif [[ -x "$REPO/.venv/bin/python" ]]; then PY="$REPO/.venv/bin/python"
        else PY=python3; fi
        CONTROLE="$("$PY" -I - "$DOCX" "$VERSION" "$VDOC" <<'PYEOF'
import sys

import docx

chemin, version, version_doc = sys.argv[1:]
d = docx.Document(chemin)
s = d.sections[0]
print("A4" if (round(s.page_width.cm, 1), round(s.page_height.cm, 1)) == (21.0, 29.7) else "pas A4")
entete = " ".join(c.text for t in s.header.tables for r in t.rows for c in r.cells)
pied = " ".join(c.text for t in s.footer.tables for r in t.rows for c in r.cells)
print("entete" if f"Version {version_doc}" in entete and "Mairie de Montluçon" in entete else "entete absent")
print("pied" if "Usage interne" in pied and f"Rendevo {version}" in pied else "pied absent")
texte = "\n".join(p.text for p in d.paragraphs)
print("valeur" if "@VERSION@" in texte or "@DOCVERSION@" in texte else "propre")
print("fiche" if "Fiche des valeurs propres à Montluçon" in texte else "sans fiche")
PYEOF
)"
        grep -qx "A4" <<<"$CONTROLE" && ok "format A4" || fail "format : $CONTROLE"
        grep -qx "entete" <<<"$CONTROLE" && grep -qx "pied" <<<"$CONTROLE" &&
            ok "en-tête (Version $VDOC) et pied de page (Usage interne, Rendevo $VERSION)" ||
            fail "en-tête ou pied de page absent : $CONTROLE"
        grep -qx "propre" <<<"$CONTROLE" && ok "aucune valeur à remplacer dans le document" ||
            fail "valeur non remplacée dans le document"
        grep -qx "fiche" <<<"$CONTROLE" && ok "fiche des valeurs propres à Montluçon présente" ||
            fail "fiche des valeurs propres à Montluçon absente"
    else
        fail "document Word non fabriqué : $(tail -n 5 "$WORK/fabrication.log")"
    fi
else
    echo "  - sauté : outils absents (pandoc, python-docx)"
fi

echo
if [[ "$FAILURES" -eq 0 ]]; then
    echo "TOUS LES CONTRÔLES PASSENT"
else
    echo "$FAILURES CONTRÔLE(S) EN ÉCHEC"
    exit 1
fi
