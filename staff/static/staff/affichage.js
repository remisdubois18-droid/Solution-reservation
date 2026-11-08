/* Rendevo — page « Personnaliser mon agenda ».
 *
 * Amélioration progressive : choisir une couleur pour une sorte de case (créneau libre, créneau personnel…) coche
 * aussi sa case « Utiliser ma couleur », pour que la couleur choisie soit bien gardée à l'enregistrement. De même,
 * changer la couleur d'un statut choisit « Une couleur par statut du rendez-vous » : sans ce choix, les couleurs des
 * statuts ne se verraient pas dans l'agenda. Sans ce script, la page fonctionne de la même façon : il suffit de cocher
 * soi-même (et un message le rappelle après l'enregistrement).
 */
(function () {
  'use strict';
  function onColorChange(input, action) {
    input.addEventListener('input', action);
    input.addEventListener('change', action);
  }

  var groups = document.querySelectorAll('.display-kind');
  Array.prototype.forEach.call(groups, function (group) {
    var color = group.querySelector('input[type="color"], input[name^="color_"]');
    var own = group.querySelector('input[type="checkbox"][name^="own_"]');
    if (!color || !own) return;
    onColorChange(color, function () { own.checked = true; });
  });

  var byStatus = document.querySelector('input[type="radio"][name="booking_colors"][value="status"]');
  var statusColors = document.querySelectorAll('.status-colors input[name^="color_"]');
  if (byStatus) {
    Array.prototype.forEach.call(statusColors, function (color) {
      onColorChange(color, function () { byStatus.checked = true; });
    });
  }
})();
