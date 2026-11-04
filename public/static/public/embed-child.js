/* Version intégrable (/integre/) : indique au site hôte la hauteur réelle du contenu, et ramène le haut de la page
 * à l'écran après chaque changement de page.
 *
 * Pourquoi ce script en plus du script commun ? Le script commun mesure document.documentElement.scrollHeight,
 * qui n'est jamais inférieur à la hauteur de l'iframe : l'iframe pouvait grandir mais jamais rétrécir
 * (par exemple en passant d'une longue page à la page de confirmation). Ici on mesure le corps de la
 * page lui-même, que la feuille de style libère de toute hauteur minimale (body.embedded).
 *
 * Changement de page : le site hôte garde sa position de défilement quand la page change DANS l'iframe. Après le
 * choix d'un créneau ou la réservation, la famille restait en bas de l'écran, sans voir le titre ni « Vérifiez votre
 * boîte e-mail ». À chaque page qui suit une autre page du service, ce script :
 * 1. demande au site hôte (script à coller sur ce site) de ramener à l'écran le haut de l'iframe, ou l'ancre visée
 *    (#creneaux) ;
 * 2. donne le focus au titre (ou à l'ancre) : sans le script du site hôte, le navigateur fait défiler la page hôte
 *    jusqu'à lui, et un lecteur d'écran annonce la nouvelle page. Un message d'erreur qui prend déjà le focus est
 *    laissé.
 * Les messages ne contiennent que des nombres ; le script du site hôte les contrôle.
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

  // Page qui suit une autre page du service dans l'iframe (et non la première page affichée par le site hôte).
  function followsAnotherPage() {
    try {
      var previous = new URL(document.referrer);
      return previous.origin === window.location.origin && previous.pathname.indexOf('/integre/') !== -1;
    } catch (error) {
      return false;
    }
  }

  if (!followsAnotherPage()) return;

  var anchor = window.location.hash ? document.getElementById(window.location.hash.slice(1)) : null;
  var top = anchor ? Math.max(0, Math.round(anchor.getBoundingClientRect().top + window.pageYOffset)) : 0;
  window.parent.postMessage({ type: 'resco:page', top: top }, '*');

  if (document.querySelector('[data-focus-on-load]')) return;  // message d'erreur : il reçoit déjà le focus
  var target = anchor || document.querySelector('main h1');
  if (!target) return;
  if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
  target.classList.add('focus-on-arrival');
  target.focus();
})();
