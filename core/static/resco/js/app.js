/* PRJ-RESCO — comportements communs, sans dépendance.
 * Les pages fonctionnent sans JavaScript ; ce fichier ne fait qu'améliorer
 * le confort (confirmations, fermeture des messages, hauteur en iframe).
 */
(function () {
  'use strict';

  // Fermer un message d'information.
  document.addEventListener('click', function (event) {
    var button = event.target.closest('[data-action="dismiss-notice"]');
    if (button) {
      var toast = button.closest('.toast');
      if (toast) toast.remove();
    }
  });

  // Demander confirmation avant une action sensible : <form data-confirm="Texte">.
  document.addEventListener('submit', function (event) {
    if (event.defaultPrevented) return;
    var form = event.target;
    var message = form.getAttribute('data-confirm');
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    // Évite le double envoi d'un formulaire.
    if (form.dataset.submitted === '1') {
      event.preventDefault();
      return;
    }
    form.dataset.submitted = '1';
    window.setTimeout(function () { form.dataset.submitted = ''; }, 8000);
  });

  // Version intégrée (iframe) : indiquer la hauteur de la page au site hôte.
  if (document.body.classList.contains('embedded') && window.parent !== window) {
    var lastHeight = 0;
    var report = function () {
      var height = document.documentElement.scrollHeight;
      if (height !== lastHeight) {
        lastHeight = height;
        window.parent.postMessage({ type: 'resco:height', height: height }, '*');
      }
    };
    window.addEventListener('load', report);
    window.addEventListener('resize', report);
    if (window.ResizeObserver) new ResizeObserver(report).observe(document.body);
  }
})();
