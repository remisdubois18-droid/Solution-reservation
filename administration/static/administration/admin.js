/* Rendevo — confort de saisie des pages d'administration.
 *
 * Les pages fonctionnent entièrement sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (un lecteur d'écran le lit aussitôt) ;
 * - masquer, dans le formulaire d'un compte, les champs qui ne concernent pas le rôle choisi
 *   (le serveur ignore de toute façon ces champs : cela ne sert qu'à simplifier l'écran) ;
 * - adapter au rôle le libellé de la case « tous les professeurs » et les droits de départ d'un nouveau compte ;
 * - afficher la couleur choisie pour un professeur et son contraste avec le texte blanc ;
 * - proposer le bouton « Copier le code » de la page d'intégration ;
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
  var roleSelect = document.getElementById('id_role');
  var roleGroups = document.querySelectorAll('[data-visible-for]');
  if (roleSelect && roleGroups.length) {
    var updateRoleGroups = function () {
      Array.prototype.forEach.call(roleGroups, function (group) {
        var roles = group.getAttribute('data-visible-for').split(' ');
        group.classList.toggle('hidden', roles.indexOf(roleSelect.value) === -1);
      });
    };
    roleSelect.addEventListener('change', updateRoleGroups);
    updateRoleGroups();
  }

  // --- Agendas accessibles d'un compte ---------------------------------------------------
  // Le libellé de la case « tous les professeurs » dit ce qu'elle accorde au rôle choisi ; la liste
  // « Professeurs concernés » disparaît quand la case est cochée (elle est alors ignorée) ; le professeur
  // associé n'est pas proposé dans les listes (son agenda est toujours le sien). Le serveur reste seul juge.
  var allTeachers = document.getElementById('id_all_teachers');
  var teacherSelect = document.getElementById('id_teacher');
  if (allTeachers) {
    var allLabel = document.querySelector('label[for="id_all_teachers"] span');
    var updateAllLabel = function () {
      if (!allLabel) return;
      var role = roleSelect ? roleSelect.value : '';
      allLabel.textContent = allTeachers.getAttribute('data-label-' + role) ||
        allTeachers.getAttribute('data-label-default') || allLabel.textContent;
    };
    var dependents = document.querySelectorAll('[data-hidden-when-checked="id_all_teachers"]');
    var updateDependents = function () {
      Array.prototype.forEach.call(dependents, function (block) {
        block.classList.toggle('hidden', allTeachers.checked);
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
    allTeachers.addEventListener('change', updateDependents);
    if (roleSelect) roleSelect.addEventListener('change', updateAllLabel);
    if (teacherSelect) teacherSelect.addEventListener('change', hideOwnTeacher);
    updateAllLabel();
    updateDependents();
    hideOwnTeacher();
  }

  // --- Droits de départ d'un nouveau compte selon le rôle --------------------------------
  // Mêmes valeurs que « Ajouter un professeur » : un professeur voit son agenda seulement et les coordonnées
  // des familles de ses rendez-vous ; les autres rôles partent de « tous les professeurs » et d'aucune
  // coordonnée. Seulement à la création, et tant que l'administrateur n'a pas touché à ces réglages lui-même.
  var newAccountForm = document.querySelector('form[data-new-account]');
  if (newAccountForm && roleSelect && allTeachers) {
    var touched = false;
    var markTouched = function (event) {
      if (event.isTrusted) touched = true;
    };
    allTeachers.addEventListener('change', markTouched);
    Array.prototype.forEach.call(newAccountForm.querySelectorAll('input[name="contacts_scope"]'), function (radio) {
      radio.addEventListener('change', markTouched);
    });
    var applyDefaults = function () {
      if (touched || roleSelect.value === 'admin') return;
      var professor = roleSelect.value === 'professor';
      allTeachers.checked = !professor;
      var scope = newAccountForm.querySelector(
        'input[name="contacts_scope"][value="' + (professor ? 'own' : 'none') + '"]'
      );
      if (scope) scope.checked = true;
      allTeachers.dispatchEvent(new Event('change'));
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
