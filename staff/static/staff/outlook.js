/* Rendevo — page « Lien avec Outlook » : bouton « Copier l'adresse ».
 * Sans ce script, l'adresse reste affichée et se copie à la main.
 */
(function () {
  'use strict';

  Array.prototype.forEach.call(document.querySelectorAll('[data-copy-target]'), function (button) {
    var source = document.getElementById(button.getAttribute('data-copy-target'));
    var status = document.querySelector('[data-copy-status]');
    if (!source) return;
    var canCopy = (navigator.clipboard && window.isSecureContext) ||
      (document.queryCommandSupported && document.queryCommandSupported('copy'));
    if (!canCopy) return;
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
          say('Adresse copiée. Collez-la dans Outlook.');
          return;
        }
      } catch (error) { /* on invite à copier à la main */ }
      say('La copie automatique a échoué : l\'adresse est sélectionnée, copiez-la avec Ctrl+C.');
    };

    button.addEventListener('click', function () {
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(source.value).then(function () {
          say('Adresse copiée. Collez-la dans Outlook.');
        }, fallback);
      } else {
        fallback();
      }
    });
  });

  // Un clic dans l'adresse la sélectionne entièrement : elle se copie d'un seul Ctrl+C.
  var address = document.getElementById('outlook-address');
  if (address) {
    address.addEventListener('focus', function () { address.select(); });
  }
})();
