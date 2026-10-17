/* PRJ-RESCO — confort de saisie des pages d'administration.
 *
 * Les pages fonctionnent entièrement sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (un lecteur d'écran le lit aussitôt) ;
 * - masquer, dans le formulaire d'un compte, les champs qui ne concernent pas le rôle choisi
 *   (le serveur ignore de toute façon ces champs : cela ne sert qu'à simplifier l'écran) ;
 * - afficher la couleur choisie pour un professeur et son contraste avec le texte blanc ;
 * - proposer le bouton « Copier le code » de la page d'intégration.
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
})();
