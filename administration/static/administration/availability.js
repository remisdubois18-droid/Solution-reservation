/* PRJ-RESCO — confort de saisie de la gestion des disponibilités.
 *
 * Les pages fonctionnent entièrement sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (un lecteur d'écran le lit aussitôt) ;
 * - dans le formulaire d'une fermeture, masquer les heures quand « Journée entière » est cochée
 *   (le serveur ignore de toute façon ces heures dans ce cas) ;
 * - après le choix d'un jour dans le calendrier, amener les créneaux de ce jour à l'écran.
 */
(function () {
  'use strict';

  // --- Résumé des erreurs ------------------------------------------------------------
  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  // --- Fermeture : « Journée entière » ---------------------------------------------------
  var form = document.querySelector('[data-closure-form]');
  var allDay = document.getElementById('id_all_day');
  if (form && allDay) {
    var timeFields = ['id_start_time', 'id_end_time'].map(function (id) {
      var input = document.getElementById(id);
      return input ? input.closest('.field') : null;
    }).filter(Boolean);

    var updateTimes = function () {
      timeFields.forEach(function (field) {
        field.classList.toggle('hidden', allDay.checked);
      });
    };
    allDay.addEventListener('change', updateTimes);
    updateTimes();
  }

  // --- Calendrier : voir les créneaux du jour choisi --------------------------------------
  var daySlots = document.getElementById('creneaux-du-jour');
  if (daySlots && /[?&]jour=/.test(window.location.search)) {
    daySlots.focus({ preventScroll: false });
  }
})();
