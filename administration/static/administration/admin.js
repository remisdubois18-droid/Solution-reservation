/* Rendevo — confort de saisie des pages d'administration.
 *
 * Les pages fonctionnent entièrement sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (un lecteur d'écran le lit aussitôt) ;
 * - masquer, dans le formulaire d'un compte, les champs qui ne concernent pas le profil choisi
 *   (le serveur ignore de toute façon ces champs : cela ne sert qu'à simplifier l'écran) ;
 * - masquer, dans le formulaire d'un profil, les réglages sans objet pour un profil d'administration ;
 * - adapter au profil le titre du choix des agendas et les droits de départ d'un nouveau compte ;
 * - afficher la couleur choisie pour un professeur et son contraste avec le texte blanc ;
 * - proposer le bouton « Copier le code » de la page d'intégration ;
 * - refermer les menus « Autres actions » des listes par Échap ou par un clic à côté, un seul ouvert à la fois ;
 * - prévenir quand on quitte une page de réglages avec des modifications non enregistrées ;
 * - chercher un nom dans la liste des inscrits (page « Données personnelles »), sans rien envoyer au serveur.
 */
(function () {
  'use strict';

  var NBSP = ' ';

  // --- Résumé des erreurs ------------------------------------------------------------
  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  // --- Champs selon le rôle ------------------------------------------------------------
  // On choisit un profil ; chaque choix porte le rôle qui en découle (data-role).
  var roleSelect = document.getElementById('id_profile') || document.getElementById('id_role');
  var roleOf = function () {
    var option = roleSelect.options ? roleSelect.options[roleSelect.selectedIndex] : null;
    return (option && option.getAttribute('data-role')) || roleSelect.value;
  };
  var roleGroups = document.querySelectorAll('[data-visible-for]');
  if (roleSelect && roleGroups.length) {
    var optionalMarks = document.querySelectorAll('[data-optional-unless-role]');
    var updateRoleGroups = function () {
      Array.prototype.forEach.call(roleGroups, function (group) {
        var roles = group.getAttribute('data-visible-for').split(' ');
        group.classList.toggle('hidden', roles.indexOf(roleOf()) === -1);
      });
      // Audit UTI-03 : « (facultatif) » disparaît quand le profil choisi rend le champ obligatoire.
      Array.prototype.forEach.call(optionalMarks, function (mark) {
        mark.hidden = mark.getAttribute('data-optional-unless-role') === roleOf();
      });
    };
    roleSelect.addEventListener('change', updateRoleGroups);
    updateRoleGroups();
  }

  // --- Profil d'administration ----------------------------------------------------------
  // Un profil d'administration a tous les droits : ses autres réglages sont ignorés par le serveur, on les masque.
  var profileForm = document.querySelector('form[data-profile-form]');
  var adminBox = profileForm ? profileForm.querySelector('input[name="is_admin"]') : null;
  if (adminBox) {
    var updateAdminParts = function () {
      Array.prototype.forEach.call(profileForm.querySelectorAll('[data-hidden-for-admin]'), function (part) {
        part.classList.toggle('hidden', adminBox.checked);
      });
    };
    adminBox.addEventListener('change', updateAdminParts);
    updateAdminParts();
  }

  // --- Agendas d'un compte ---------------------------------------------------------------
  // « Tous les agendas » · « Ces agendas seulement » : le titre du choix dit ce qu'il accorde au rôle choisi ; la
  // liste « Agendas choisis » disparaît avec « Tous les agendas » (elle est alors ignorée) ; le professeur associé
  // n'est pas proposé dans les listes (son agenda est toujours le sien). Le serveur reste seul juge.
  var allRadios = document.querySelectorAll('input[type="radio"][name="all_teachers"]');
  var teacherSelect = document.getElementById('id_teacher');
  var allTeachers = allRadios.length ? {
    first: allRadios[0],
    isAll: function () {
      var chosen = document.querySelector('input[type="radio"][name="all_teachers"]:checked');
      return chosen !== null && chosen.value === 'on';
    },
    choose: function (all) {
      Array.prototype.forEach.call(allRadios, function (radio) {
        radio.checked = (radio.value === 'on') === all;
      });
    }
  } : null;
  if (allTeachers) {
    var allLegend = document.querySelector('#id_all_teachers > legend');
    var updateAllLabel = function () {
      if (!allLegend) return;
      var role = roleSelect ? roleOf() : '';
      allLegend.textContent = allTeachers.first.getAttribute('data-label-' + role) ||
        allTeachers.first.getAttribute('data-label-default') || allLegend.textContent;
    };
    var dependents = document.querySelectorAll('[data-hidden-when-all-agendas]');
    var updateDependents = function () {
      Array.prototype.forEach.call(dependents, function (block) {
        block.classList.toggle('hidden', allTeachers.isAll());
      });
    };
    var hideOwnTeacher = function () {
      var own = teacherSelect ? teacherSelect.value : '';
      var boxes = document.querySelectorAll('input[name="perimeter"], input[name="extra_managed"]');
      Array.prototype.forEach.call(boxes, function (box) {
        var row = box.closest('.checkbox-row');
        // Une case déjà cochée reste visible : l'administrateur doit pouvoir la décocher.
        if (row) row.classList.toggle('hidden', own !== '' && box.value === own && !box.checked);
      });
    };
    Array.prototype.forEach.call(allRadios, function (radio) {
      radio.addEventListener('change', updateDependents);
    });
    if (roleSelect) roleSelect.addEventListener('change', updateAllLabel);
    if (teacherSelect) teacherSelect.addEventListener('change', hideOwnTeacher);
    updateAllLabel();
    updateDependents();
    hideOwnTeacher();
  }

  // --- Droits de départ d'un nouveau compte selon le rôle --------------------------------
  // Mêmes valeurs que « Ajouter un professeur » : un professeur voit son agenda seulement et les coordonnées
  // des familles de ses rendez-vous ; les autres rôles partent de « Tous les agendas » et d'aucune
  // coordonnée. Seulement à la création, et tant que l'administrateur n'a pas touché à ces réglages lui-même.
  var newAccountForm = document.querySelector('form[data-new-account]');
  if (newAccountForm && roleSelect && allTeachers) {
    var touched = false;
    var markTouched = function (event) {
      if (event.isTrusted) touched = true;
    };
    Array.prototype.forEach.call(allRadios, function (radio) {
      radio.addEventListener('change', markTouched);
    });
    Array.prototype.forEach.call(newAccountForm.querySelectorAll('input[name="contacts_scope"]'), function (radio) {
      radio.addEventListener('change', markTouched);
    });
    var applyDefaults = function () {
      if (touched || roleOf() === 'admin') return;
      var professor = roleOf() === 'professor';
      allTeachers.choose(!professor);
      var scope = newAccountForm.querySelector(
        'input[name="contacts_scope"][value="' + (professor ? 'own' : 'none') + '"]'
      );
      if (scope) scope.checked = true;
      updateDependents();
    };
    roleSelect.addEventListener('change', applyDefaults);
  }

  // --- Couleur d'un professeur et contraste ---------------------------------------------
  // Même calcul que le serveur (formule WCAG) ; le serveur reste seul juge à l'enregistrement.
  function luminance(hex) {
    var channels = [1, 3, 5].map(function (start) {
      var value = parseInt(hex.slice(start, start + 2), 16) / 255;
      return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  }

  var colorBox = document.querySelector('[data-contrast-output]');
  if (colorBox) {
    var colorInput = document.getElementById(colorBox.getAttribute('data-contrast-source'));
    var swatch = colorBox.querySelector('[data-swatch]');
    var message = document.createElement('span');
    colorBox.appendChild(message);

    var showSwatch = function () {
      if (swatch && /^#[0-9a-f]{6}$/i.test(colorInput.value)) {
        swatch.style.background = colorInput.value;
      }
    };
    var showContrast = function () {
      if (!/^#[0-9a-f]{6}$/i.test(colorInput.value)) {
        message.textContent = '';
        return;
      }
      var ratio = 1.05 / (luminance(colorInput.value) + 0.05);
      var shown = ratio.toFixed(1).replace('.', ',') + NBSP + ':' + NBSP + '1';
      message.textContent = ratio >= 4.5
        ? 'Contraste avec le texte blanc : ' + shown + ' (suffisant).'
        : 'Couleur trop claire : contraste de ' + shown + ' avec le texte blanc, il faut au moins 4,5' +
          NBSP + ':' + NBSP + '1.';
    };

    if (colorInput) {
      // Propriété CSSOM (autorisée par la CSP, contrairement à un attribut style) : couleur saisie dès le chargement.
      showSwatch();
      showContrast();
      // L'annonce vocale n'est activée qu'après l'affichage initial, pour ne pas lire le message au chargement.
      message.setAttribute('aria-live', 'polite');
      colorInput.addEventListener('input', showSwatch);
      colorInput.addEventListener('change', function () {
        showSwatch();
        showContrast();
      });
    }
  }

  // --- Menus « Autres actions » des listes (élément details, qui s'ouvre sans script) -----------
  // Comme le menu « Mon compte » : Échap referme le menu ouvert et rend le focus à son bouton (si le focus était dans
  // le menu) ; un clic ou un appui à côté le referme ; en ouvrir un referme les autres. Sans script, chaque menu
  // s'ouvre et se ferme par son bouton, comme avant.
  var moreMenus = document.querySelectorAll('details.more-actions');
  if (moreMenus.length) {
    Array.prototype.forEach.call(moreMenus, function (menu) {
      menu.addEventListener('toggle', function () {
        if (!menu.open) return;
        Array.prototype.forEach.call(moreMenus, function (other) {
          if (other !== menu && other.open) other.open = false;
        });
      });
    });
    document.addEventListener('click', function (event) {
      Array.prototype.forEach.call(moreMenus, function (menu) {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
      });
    });
    document.addEventListener('keydown', function (event) {
      if (event.key !== 'Escape') return;
      Array.prototype.forEach.call(moreMenus, function (menu) {
        if (!menu.open) return;
        var focusWasInside = menu.contains(document.activeElement);
        menu.open = false;
        if (focusWasInside) menu.querySelector('summary').focus();
      });
    });
  }

  // --- Copier le code d'intégration -------------------------------------------------------
  Array.prototype.forEach.call(document.querySelectorAll('[data-copy-target]'), function (button) {
    var source = document.getElementById(button.getAttribute('data-copy-target'));
    var status = document.querySelector('[data-copy-status]');
    if (!source) return;
    var canCopy = (navigator.clipboard && window.isSecureContext) ||
      (document.queryCommandSupported && document.queryCommandSupported('copy'));
    if (!canCopy) return; // le texte reste sélectionnable à la main
    button.classList.remove('hidden');

    var say = function (text) {
      if (!status) return;
      status.textContent = text;
      window.setTimeout(function () { status.textContent = ''; }, 5000);
    };
    var fallback = function () {
      source.focus();
      source.select();
      try {
        if (document.execCommand('copy')) {
          say('Code copié dans le presse-papiers.');
          return;
        }
      } catch (error) { /* on invite à copier à la main */ }
      say('La copie automatique a échoué : le code est sélectionné, copiez-le avec Ctrl+C.');
    };

    button.addEventListener('click', function () {
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(source.value).then(function () {
          say('Code copié dans le presse-papiers.');
        }, fallback);
      } else {
        fallback();
      }
    });
  });

  // --- Quitter une page de réglages sans enregistrer ----------------------------------------
  // Formulaire [data-unsaved-guard] : la saisie est comparée à celle du chargement ([data-unsaved] : la page revient
  // avec des erreurs, rien n'est enregistré). S'il y a des modifications, les liens [data-leave-guard] (« Tous les
  // réglages », « Revenir sans enregistrer ») ouvrent une fenêtre : enregistrer, quitter sans enregistrer ou rester ; toute autre
  // sortie de la page (onglets, retour du navigateur) déclenche l'avertissement du navigateur. Sans script, les
  // liens restent de simples liens.
  var guarded = document.querySelector('form[data-unsaved-guard]');
  if (guarded) {
    var snapshot = function () {
      var parts = [];
      Array.prototype.forEach.call(guarded.elements, function (field) {
        if (!field.name || ['hidden', 'submit', 'button', 'reset'].indexOf(field.type) !== -1) return;
        if (field.type === 'checkbox' || field.type === 'radio') {
          parts.push(field.name + '=' + (field.checked ? field.value : ''));
        } else {
          parts.push(field.name + '=' + field.value);
        }
      });
      return parts.join('\n');
    };
    var initial = snapshot();
    var leaving = false;
    var isDirty = function () {
      return !leaving && (guarded.hasAttribute('data-unsaved') || snapshot() !== initial);
    };
    guarded.addEventListener('submit', function () {
      leaving = true;
    });
    window.addEventListener('beforeunload', function (event) {
      if (isDirty()) {
        event.preventDefault();
        event.returnValue = '';
      }
    });

    var dialog = null;
    var target = '';
    var makeButton = function (label, className, onClick) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = className;
      button.textContent = label;
      button.addEventListener('click', onClick);
      return button;
    };
    var buildDialog = function () {
      dialog = document.createElement('dialog');
      dialog.className = 'leave-dialog';
      dialog.setAttribute('aria-labelledby', 'quitter-titre');
      dialog.setAttribute('aria-describedby', 'quitter-texte');
      var title = document.createElement('h2');
      title.id = 'quitter-titre';
      title.textContent = 'Vos modifications ne sont pas enregistrées';
      var text = document.createElement('p');
      text.id = 'quitter-texte';
      text.textContent = 'Si vous quittez cette page maintenant, elles seront perdues.';
      var row = document.createElement('div');
      row.className = 'button-row';
      row.appendChild(makeButton('Enregistrer', 'button', function () {
        dialog.close();
        if (guarded.requestSubmit) {
          guarded.requestSubmit();
        } else {
          leaving = true;
          guarded.submit();
        }
      }));
      row.appendChild(makeButton('Quitter sans enregistrer', 'button secondary', function () {
        leaving = true;
        window.location.href = target;
      }));
      row.appendChild(makeButton('Rester sur cette page', 'button quiet', function () {
        dialog.close();
      }));
      dialog.appendChild(title);
      dialog.appendChild(text);
      dialog.appendChild(row);
      (document.querySelector('main') || document.body).appendChild(dialog);
    };
    Array.prototype.forEach.call(document.querySelectorAll('a[data-leave-guard]'), function (link) {
      link.addEventListener('click', function (event) {
        if (!isDirty()) return;
        event.preventDefault();
        target = link.href;
        if (typeof window.HTMLDialogElement !== 'function') {
          // Navigateur sans fenêtre native : la question du navigateur.
          if (window.confirm('Vos modifications ne sont pas enregistrées. Quitter cette page sans enregistrer\u00a0?')) {
            leaving = true;
            window.location.href = target;
          }
          return;
        }
        if (!dialog) buildDialog();
        // La fenêtre native rend le focus au lien à sa fermeture (Échap ou « Rester sur cette page »).
        dialog.showModal();
      });
    });
  }

  // --- Liste des inscrits : recherche d'un nom -------------------------------------------
  // Le filtre se fait dans la page (le nom tapé ne part pas au serveur, donc ni dans l'adresse ni dans les
  // journaux). Sans ce script, la liste reste entière et la recherche n'apparaît pas.
  var familySearch = document.querySelector('[data-family-search]');
  var familyInput = document.querySelector('[data-family-filter]');
  var familyList = familyInput && document.getElementById(familyInput.getAttribute('data-family-filter'));
  if (familySearch && familyInput && familyList) {
    var familyRows = familyList.querySelectorAll('li[data-search]');
    var familyCount = document.querySelector('[data-family-count]');
    var familyEmpty = document.querySelector('[data-family-empty]');
    var countText = familyCount ? familyCount.textContent : '';
    var plain = function (text) {
      // Mêmes règles que le serveur : minuscules, sans accents.
      return text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
    };
    var filterFamilies = function () {
      var words = plain(familyInput.value).split(/\s+/).filter(Boolean);
      var shown = 0;
      Array.prototype.forEach.call(familyRows, function (row) {
        var text = row.getAttribute('data-search');
        var match = words.every(function (word) { return text.indexOf(word) !== -1; });
        row.classList.toggle('hidden', !match);
        if (match) shown += 1;
      });
      if (familyEmpty) familyEmpty.classList.toggle('hidden', shown > 0);
      if (familyCount) {
        familyCount.textContent = words.length
          ? shown + NBSP + (shown > 1 ? 'fiches trouvées' : 'fiche trouvée') + ' sur ' + familyCount.getAttribute('data-total') + '.'
          : countText;
      }
    };
    familySearch.classList.remove('hidden');
    familyInput.addEventListener('input', filterFamilies);
  }
})();
