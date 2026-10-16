/* PRJ-RESCO — annulation en masse : confort seulement, la page fonctionne sans ce script.
 * - « Tout cocher » / « Tout décocher » et nombre de rendez-vous cochés (annoncé aux lecteurs d'écran) ;
 * - récapitulatif : « Autre motif » propose de prévenir les familles, « Réservations frauduleuses » de ne
 *   pas les prévenir, tant que la personne n'a pas fait elle-même ce choix.
 */
(function () {
  'use strict';

  var toggles = document.querySelector('[data-bulk-toggles]');
  var items = Array.prototype.slice.call(document.querySelectorAll('[data-bulk-item]'));
  var counter = document.querySelector('[data-bulk-count]');

  function updateCount() {
    if (!counter) {
      return;
    }
    var checked = items.filter(function (item) { return item.checked; }).length;
    counter.textContent = checked + ' rendez-vous coché' + (checked > 1 ? 's' : '') + ' sur ' + items.length;
  }

  if (toggles && items.length) {
    toggles.classList.remove('hidden');
    toggles.addEventListener('click', function (event) {
      var button = event.target.closest('[data-bulk-check]');
      if (!button) {
        return;
      }
      var value = button.getAttribute('data-bulk-check') === 'all';
      items.forEach(function (item) { item.checked = value; });
      updateCount();
    });
    items.forEach(function (item) { item.addEventListener('change', updateCount); });
    updateCount();
  }

  // Page réaffichée après une erreur : le choix « prévenir » vient de la personne, on n'y touche plus.
  var notifyTouched = Boolean(document.querySelector('[data-bulk-bound]'));
  var notifyChoices = Array.prototype.slice.call(document.querySelectorAll('input[name="prevenir"]'));
  notifyChoices.forEach(function (choice) {
    choice.addEventListener('change', function () { notifyTouched = true; });
  });
  Array.prototype.forEach.call(document.querySelectorAll('input[name="categorie"]'), function (choice) {
    choice.addEventListener('change', function () {
      if (notifyTouched || !choice.checked) {
        return;
      }
      var wanted = choice.value === 'autre' ? 'oui' : 'non';
      notifyChoices.forEach(function (option) { option.checked = option.value === wanted; });
    });
  });
})();
