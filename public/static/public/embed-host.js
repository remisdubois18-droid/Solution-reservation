/* PRJ-RESCO — script à coller sur le site qui intègre la réservation (WordPress, Drupal, Joomla,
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
 * Sécurité : un message n'est pris en compte que s'il vient de la fenêtre de l'une de nos
 * iframes ET de l'origine (protocole + domaine + port) du service indiqué dans son « src ».
 * Le message ne peut changer qu'une chose : la hauteur de l'iframe, bornée ci-dessous.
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

  window.addEventListener('message', function (event) {
    var data = event.data;
    if (!data || typeof data !== 'object' || data.type !== 'resco:height') return;

    var height = Number(data.height);
    if (!isFinite(height)) return;
    height = Math.min(Math.max(Math.ceil(height), MIN_HEIGHT), MAX_HEIGHT);

    var frames = document.querySelectorAll('iframe[data-resco-embed]');
    for (var i = 0; i < frames.length; i++) {
      var frame = frames[i];
      // Les deux contrôles : bonne fenêtre émettrice, et origine attendue.
      if (event.source !== frame.contentWindow) continue;
      if (event.origin !== serviceOrigin(frame)) continue;
      frame.style.height = height + 'px';
    }
  });
})();
