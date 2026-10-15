/* PRJ-RESCO — détail d'un rendez-vous dans une boîte de dialogue, sans quitter l'agenda.
 *
 * Amélioration progressive : sans ce script (ou si le navigateur ne connaît pas <dialog>),
 * le lien d'un rendez-vous ouvre simplement la page de détail complète.
 *
 * Avec le script, un clic sur un rendez-vous (lien marqué data-booking-link) charge le contenu du
 * détail (adresse + ?fragment=1) puis l'affiche dans l'élément <dialog> natif :
 *   - le focus reste piégé dans la boîte (comportement natif de showModal) ;
 *   - la touche Échap la ferme (natif) ;
 *   - à la fermeture, le focus revient sur le rendez-vous qui l'avait ouverte.
 * Aucune donnée n'est construite ici : le contenu vient du serveur, qui a déjà vérifié les droits
 * de l'agent et échappé les textes.
 */
(function () {
  'use strict';

  var dialog = document.getElementById('app-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') {
    return;
  }
  var opener = null;

  function openBooking(link) {
    var url = new URL(link.href, window.location.href);
    url.searchParams.set('fragment', '1');
    opener = link;
    fetch(url.toString(), { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (response) {
        // Session expirée (redirection vers la connexion) ou erreur : on laisse la page complète s'en charger.
        if (!response.ok || response.redirected) {
          throw new Error('indisponible');
        }
        return response.text();
      })
      .then(function (html) {
        dialog.innerHTML = html;
        if (!dialog.open) {
          dialog.showModal();
        }
      })
      .catch(function () {
        window.location.href = link.href;
      });
  }

  // Clic sur un rendez-vous : on garde le comportement normal (nouvel onglet, etc.) avec une touche modificatrice.
  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    var link = event.target.closest('a[data-booking-link]');
    if (link) {
      event.preventDefault();
      openBooking(link);
    }
  });

  // Fermeture : boutons « Fermer » du contenu, ou clic sur le fond assombri.
  dialog.addEventListener('click', function (event) {
    if (event.target === dialog || event.target.closest('[data-action="close-dialog"]')) {
      dialog.close();
    }
  });

  // Quelle que soit la façon de fermer (bouton, Échap), on vide la boîte et on rend le focus.
  dialog.addEventListener('close', function () {
    dialog.innerHTML = '';
    if (opener && document.body.contains(opener)) {
      opener.focus();
    }
    opener = null;
  });
})();
