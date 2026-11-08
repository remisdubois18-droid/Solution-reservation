/* Rendevo — page « Personnaliser mon agenda ».
 *
 * Amélioration progressive : choisir une couleur pour une sorte de case (créneau libre, créneau personnel…) coche
 * aussi sa case « Utiliser ma couleur », pour que la couleur choisie soit bien gardée à l'enregistrement. Sans ce
 * script, la page fonctionne de la même façon : il suffit de cocher la case soi-même.
 */
(function () {
  'use strict';
  var groups = document.querySelectorAll('.display-kind');
  Array.prototype.forEach.call(groups, function (group) {
    var color = group.querySelector('input[type="color"], input[name^="color_"]');
    var own = group.querySelector('input[type="checkbox"][name^="own_"]');
    if (!color || !own) return;
    color.addEventListener('input', function () { own.checked = true; });
    color.addEventListener('change', function () { own.checked = true; });
  });
})();
