/* Rendevo — confort de lecture des pages du lien personnel.
 * Les pages fonctionnent sans ce script ; il ne fait qu'aider les personnes
 * qui naviguent au clavier ou avec un lecteur d'écran, et reprendre la saisie
 * de l'élève quand la famille choisit un autre créneau après une réservation
 * non confirmée à temps (même mémoire que le formulaire de réservation, dans
 * l'onglet seulement, 30 minutes au plus).
 */
(function () {
  'use strict';

  // S'il y a un résumé d'erreurs, on y place le focus pour que l'erreur soit lue et visible aussitôt.
  var target = document.querySelector('[data-focus-on-load]');
  if (target) {
    target.focus();
  }

  var PREFILL = {
    email: 'data-prefill-email', phone: 'data-prefill-phone', student_last_name: 'data-prefill-last-name',
    student_first_name: 'data-prefill-first-name', instrument: 'data-prefill-instrument', class_name: 'data-prefill-class'
  };
  document.querySelectorAll('a[data-prefill-email]').forEach(function (link) {
    link.addEventListener('click', function () {
      var fields = {};
      Object.keys(PREFILL).forEach(function (name) {
        if (link.hasAttribute(PREFILL[name])) fields[name] = link.getAttribute(PREFILL[name]);
      });
      try {
        window.sessionStorage.setItem('rendevo-saisie', JSON.stringify({ at: Date.now(), fields: fields }));
      } catch (error) { /* stockage refusé : le formulaire marche comme avant */ }
    });
  });
  // Bande des jours qui défile de côté (très petits écrans) : le jour choisi est amené à l'écran, sans faire défiler
  // la page.
  var strip = document.querySelector('.week-strip');
  var chosen = strip && strip.querySelector('.selected');
  if (chosen && strip.scrollWidth > strip.clientWidth) {
    strip.scrollLeft = chosen.offsetLeft - strip.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2;
  }
})();
