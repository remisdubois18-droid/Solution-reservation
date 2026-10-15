/* Parcours public : amélioration facultative du formulaire.
 * Les pages fonctionnent sans ce fichier. Il amène seulement le focus clavier
 * (et donc la lecture par un lecteur d'écran) sur le message d'erreur ou le
 * résumé des erreurs, pour que la famille le voie en premier.
 */
(function () {
  'use strict';

  var target = document.querySelector('[data-focus-on-load]');
  if (target) {
    target.focus();
  }
})();
