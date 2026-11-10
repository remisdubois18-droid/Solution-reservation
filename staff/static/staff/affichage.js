/* Rendevo — page « Personnaliser mon agenda ».
 *
 * Amélioration progressive : choisir une couleur pour une sorte de case (créneau libre, créneau personnel…) coche
 * aussi sa case « Utiliser ma couleur », pour que la couleur choisie soit bien gardée à l'enregistrement. De même,
 * changer la couleur d'un statut choisit « Une couleur par statut du rendez-vous » : sans ce choix, les couleurs des
 * statuts ne se verraient pas dans l'agenda. Chaque changement fait ainsi est annoncé aux lecteurs d'écran (zone
 * « annonce-affichage »), et les phrases d'aide qui le disent (data-script-only) ne sont montrées que par ce script.
 * Sans lui, la page fonctionne de la même façon : il suffit de cocher soi-même, et un message le rappelle après
 * l'enregistrement si une couleur choisie n'est pas utilisée.
 */
(function () {
  'use strict';
  var live = document.getElementById('annonce-affichage');

  function announce(text) {
    if (!live) return;
    // Vidée puis remplie : la même phrase, dite une seconde fois, est de nouveau annoncée.
    live.textContent = '';
    window.setTimeout(function () { live.textContent = text; }, 50);
  }

  function onColorChange(input, action) {
    input.addEventListener('input', action);
    input.addEventListener('change', action);
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-script-only]'), function (element) {
    element.hidden = false;
  });

  var groups = document.querySelectorAll('.display-kind');
  Array.prototype.forEach.call(groups, function (group) {
    var color = group.querySelector('input[type="color"], input[name^="color_"]');
    var own = group.querySelector('input[type="checkbox"][name^="own_"], input[type="checkbox"][name^="cat_own_"]');
    var legend = group.querySelector('legend');
    if (!color || !own) return;
    onColorChange(color, function () {
      if (own.checked) return;
      own.checked = true;
      var name = legend ? legend.textContent.trim() : '';
      announce('«\u00a0Utiliser ma couleur\u00a0» est maintenant cochée' + (name ? ' pour «\u00a0' + name + '\u00a0»' : '') + '.');
    });
  });

  var byStatus = document.querySelector('input[type="radio"][name="booking_colors"][value="status"]');
  var statusColors = document.querySelectorAll('.status-colors input[name^="color_"]');
  if (byStatus) {
    Array.prototype.forEach.call(statusColors, function (color) {
      onColorChange(color, function () {
        if (byStatus.checked) return;
        byStatus.checked = true;
        announce('«\u00a0Une couleur par statut du rendez-vous\u00a0» est maintenant choisie.');
      });
    });
  }
})();
