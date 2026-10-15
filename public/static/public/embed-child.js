/* Version intégrable (/integre/) : indique au site hôte la hauteur réelle du contenu.
 *
 * Pourquoi ce fichier en plus de resco/js/app.js ? app.js mesure document.documentElement.scrollHeight,
 * qui n'est jamais inférieur à la hauteur de l'iframe : l'iframe pouvait grandir mais jamais rétrécir
 * (par exemple en passant d'une longue page à la page de confirmation). Ici on mesure le corps de la
 * page lui-même, que public.css libère de toute hauteur minimale (body.embedded).
 * Le message ne contient qu'un nombre ; le site hôte le contrôle (voir embed-host.js).
 */
(function () {
  'use strict';

  if (window.parent === window) return;

  var lastHeight = 0;

  function report() {
    var height = Math.ceil(document.body.getBoundingClientRect().height);
    if (height === lastHeight) return;
    lastHeight = height;
    window.parent.postMessage({ type: 'resco:height', height: height }, '*');
  }

  window.addEventListener('load', report);
  if (window.ResizeObserver) {
    new ResizeObserver(report).observe(document.body);
  }
})();
