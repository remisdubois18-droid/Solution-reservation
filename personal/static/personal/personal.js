/* PRJ-RESCO — confort de lecture des pages du lien personnel.
 * Les pages fonctionnent sans ce script ; il ne fait qu'aider les personnes
 * qui naviguent au clavier ou avec un lecteur d'écran.
 */
(function () {
  'use strict';

  // S'il y a un résumé d'erreurs, on y place le focus pour que l'erreur soit lue et visible aussitôt.
  var target = document.querySelector('[data-focus-on-load]');
  if (target) {
    target.focus();
  }
})();
