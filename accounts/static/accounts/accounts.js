/* Rendevo — confort de saisie des pages de connexion.
 * Les pages fonctionnent sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (il est lu aussitôt par un lecteur d'écran) ;
 * - proposer d'afficher le mot de passe en cours de saisie (utile sur téléphone) ;
 * - copier la clé de la double authentification, imprimer les codes de secours.
 */
(function () {
  'use strict';

  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  // Activation de la double authentification : copier la clé secrète sans espaces (à coller dans l'application).
  var copyRow = document.querySelector('[data-copy-secret]');
  if (copyRow && navigator.clipboard && window.isSecureContext) {
    copyRow.hidden = false;
    var copyButton = copyRow.querySelector('[data-action="copy-secret"]');
    var copyStatus = copyRow.querySelector('.copy-status');
    copyButton.addEventListener('click', function () {
      navigator.clipboard.writeText(copyRow.getAttribute('data-copy-secret')).then(function () {
        copyStatus.textContent = 'Clé copiée. Collez-la dans votre application d\'authentification.';
      }, function () {
        copyStatus.textContent = 'La copie n\'a pas fonctionné : recopiez la clé affichée ci-dessus.';
      });
    });
  }

  // Codes de secours : bouton « Imprimer les codes » (la feuille d'impression n'imprime que les codes).
  var printButton = document.querySelector('[data-action="print-codes"]');
  if (printButton) {
    printButton.hidden = false;
    printButton.addEventListener('click', function () {
      window.print();
    });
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
