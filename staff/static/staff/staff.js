/* PRJ-RESCO — confort de navigation de l'espace agents.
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
})();
