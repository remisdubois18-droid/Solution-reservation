/* Rendevo — script à coller sur le site qui intègre la réservation (WordPress, Drupal, Joomla,
 * site statique…). Facultatif : il ajuste la hauteur de l'iframe à son contenu pour éviter
 * une barre de défilement double.
 *
 * Bloc à coller dans la page du site hôte (remplacez l'adresse par celle du service) :
 *
 *   <iframe src="https://reservation.exemple.fr/integre/" data-resco-embed
 *           title="Réserver un rendez-vous d'accompagnement musical"
 *           width="100%" height="700" style="border:0"></iframe>
 *   <script src="https://reservation.exemple.fr/static/public/embed-host.js" defer></script>
 *
 * N'oubliez pas d'ajouter l'adresse du site hôte (par exemple https://www.exemple.fr) dans
 * les « sites autorisés à intégrer la réservation » du service : sinon le navigateur
 * refusera d'afficher l'iframe.
 *
 * Il ramène aussi le haut de l'iframe à l'écran quand la famille passe d'une page à l'autre (choix d'un créneau,
 * réservation enregistrée) : sans lui, la page du site hôte restait à sa position, sur le bas de l'iframe.
 *
 * Sécurité : un message n'est pris en compte que s'il vient de la fenêtre de l'une de nos
 * iframes ET de l'origine (protocole + domaine + port) du service indiqué dans son « src ».
 * Les messages ne peuvent changer que deux choses : la hauteur de l'iframe, bornée ci-dessous, et la position de
 * défilement de la page, seulement pour montrer une partie de l'iframe.
 */
(function () {
  'use strict';

  var MIN_HEIGHT = 200;     // pixels
  var MAX_HEIGHT = 20000;   // pixels

  function serviceOrigin(frame) {
    try {
      return new URL(frame.getAttribute('src'), window.location.href).origin;
    } catch (error) {
      return null;
    }
  }

  var MARGIN = 16;           // pixels laissés au-dessus du haut de l'iframe

  // Nouvelle page dans l'iframe : on montre son haut (ou l'ancre visée) s'il est hors de l'écran.
  function showTop(frame, offset) {
    var rect = frame.getBoundingClientRect();
    var target = rect.top + Math.min(Math.max(offset, 0), rect.height);
    if (target >= 0 && target <= window.innerHeight - 80) return;  // déjà visible : on ne bouge rien
    window.scrollTo(0, Math.max(0, window.pageYOffset + target - MARGIN));
  }

  window.addEventListener('message', function (event) {
    var data = event.data;
    if (!data || typeof data !== 'object') return;
    if (data.type !== 'resco:height' && data.type !== 'resco:page') return;

    var frames = document.querySelectorAll('iframe[data-resco-embed]');
    for (var i = 0; i < frames.length; i++) {
      var frame = frames[i];
      // Les deux contrôles : bonne fenêtre émettrice, et origine attendue.
      if (event.source !== frame.contentWindow) continue;
      if (event.origin !== serviceOrigin(frame)) continue;
      if (data.type === 'resco:page') {
        var offset = Number(data.top);
        showTop(frame, isFinite(offset) ? offset : 0);
        continue;
      }
      var height = Number(data.height);
      if (!isFinite(height)) continue;
      frame.style.height = Math.min(Math.max(Math.ceil(height), MIN_HEIGHT), MAX_HEIGHT) + 'px';
    }
  });
})();
