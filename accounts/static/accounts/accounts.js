/* PRJ-RESCO — confort de saisie des pages de connexion.
 * Les pages fonctionnent sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (il est lu aussitôt par un lecteur d'écran) ;
 * - proposer d'afficher le mot de passe en cours de saisie (utile sur téléphone).
 */
(function () {
  'use strict';

  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  var inputs = document.querySelectorAll('.field input[type="password"]');
  Array.prototype.forEach.call(inputs, function (input) {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'text-button password-toggle';
    button.setAttribute('aria-controls', input.id);
    button.textContent = 'Afficher le mot de passe';
    button.addEventListener('click', function () {
      var visible = input.type === 'text';
      input.type = visible ? 'password' : 'text';
      button.textContent = visible ? 'Afficher le mot de passe' : 'Masquer le mot de passe';
    });
    input.insertAdjacentElement('afterend', button);
    // Au moment d'envoyer, on remet le champ en mode « mot de passe » pour les gestionnaires de mots de passe.
    if (input.form) {
      input.form.addEventListener('submit', function () {
        input.type = 'password';
      });
    }
  });
})();
