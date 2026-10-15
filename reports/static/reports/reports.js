/* PRJ-RESCO — confort de saisie des pages de rapports.
 *
 * Les pages fonctionnent entièrement sans ce script ; il ne fait qu'aider :
 * - donner le focus au résumé des erreurs (un lecteur d'écran le lit aussitôt) ;
 * - dans le générateur, masquer les dates « précises » tant que la période choisie est une période prédéfinie
 *   (le serveur ignore de toute façon ces dates dans ce cas).
 */
(function () {
  'use strict';

  var summary = document.querySelector('[data-focus-on-load]');
  if (summary) {
    summary.focus();
  }

  var preset = document.getElementById('id_periode');
  var from = document.getElementById('id_du');
  var to = document.getElementById('id_au');
  if (preset && from && to) {
    var fields = [from.closest('.field'), to.closest('.field')];
    var update = function () {
      var custom = preset.value === 'custom';
      fields.forEach(function (field) {
        if (field) {
          field.classList.toggle('hidden', !custom);
        }
      });
    };
    preset.addEventListener('change', update);
    update();
  }
})();
