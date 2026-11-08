/* Rendevo — confort de navigation de l'espace agents.
 * Les pages fonctionnent sans ce script ; il aide seulement les personnes qui naviguent
 * au clavier ou avec un lecteur d'écran.
 */
(function () {
  'use strict';

  // S'il y a un résumé d'erreurs, on y place le focus pour que l'erreur soit lue et visible aussitôt.
  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  // Saisie ou déplacement d'un rendez-vous : sous la question d'un créneau prioritaire, la phrase du créneau coché
  // (ce que la réponse « Non » implique, avec la date limite). Sans script, la page donne celles de tous les créneaux.
  var note = document.querySelector('[data-priority-note-target]');
  if (note) {
    document.addEventListener('change', function (event) {
      var input = event.target;
      if (input && input.name === 'creneau' && input.hasAttribute('data-priority-note')) {
        note.textContent = input.getAttribute('data-priority-note');
      }
    });
  }
})();
