/* Rendevo — détail d'un rendez-vous dans une boîte de dialogue, sans quitter l'agenda.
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

/* Grille de la semaine : ouverture sur le premier rendez-vous, et rendez-vous cachés plus bas signalés.
 *
 * La grille défile dans son propre cadre (72 % de la hauteur de l'écran) et commence à la première heure
 * d'ouverture : seule la matinée était visible, et les rendez-vous de l'après-midi, fréquents après l'école,
 * passaient inaperçus. Au chargement, le cadre défile jusqu'au premier rendez-vous de la semaine (s'il n'est pas
 * déjà visible) ; sous la grille, un bouton dit combien de rendez-vous restent plus bas et y mène. Sans ce script,
 * la grille reste telle quelle (et la vue « Liste » montre tout).
 */
(function () {
  'use strict';

  var box = document.querySelector('.agenda-scroll');
  if (!box) return;
  var head = box.querySelector('.agenda-grid-head');
  var events = Array.prototype.slice.call(box.querySelectorAll('.agenda-event'));
  if (!events.length) return;

  function topOf(element) {
    // Position dans le contenu du cadre, quelle que soit la position de défilement actuelle.
    return element.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
  }
  function headHeight() {
    return head ? head.offsetHeight : 0;
  }

  // 1. Ouverture sur le premier rendez-vous de la semaine, s'il est sous la partie visible.
  var tops = events.map(topOf);
  var first = Math.min.apply(null, tops);
  if (box.scrollHeight > box.clientHeight + 1 && first > box.clientHeight - 40) {
    box.scrollTop = Math.max(0, first - headHeight() - 16);
  }

  // 2. Bouton « N rendez-vous plus bas » sous la grille, mis à jour pendant le défilement.
  var more = document.createElement('button');
  more.type = 'button';
  more.className = 'button secondary small-button agenda-more-below';
  more.hidden = true;
  box.parentNode.insertBefore(more, box.nextSibling);

  function below() {
    var limit = box.scrollTop + box.clientHeight;
    return events.filter(function (event) { return topOf(event) + 12 > limit; });
  }
  function update() {
    var hidden = below();
    more.hidden = hidden.length === 0;
    if (hidden.length) {
      more.textContent = hidden.length === 1
        ? '1 rendez-vous plus bas dans la grille ↓'
        : hidden.length + ' rendez-vous plus bas dans la grille ↓';
    }
  }
  more.addEventListener('click', function () {
    var hidden = below();
    if (!hidden.length) return;
    var next = Math.min.apply(null, hidden.map(topOf));
    box.scrollTop = Math.max(0, next - headHeight() - 16);
    hidden.sort(function (a, b) { return topOf(a) - topOf(b); })[0].focus();
  });
  var pending = false;
  box.addEventListener('scroll', function () {
    if (pending) return;
    pending = true;
    window.requestAnimationFrame(function () {
      pending = false;
      update();
    });
  });
  window.addEventListener('resize', update);
  update();
})();

/* Bouton « Imprimer la liste » de l'agenda : la feuille d'impression (règles d'impression de la feuille de style
 * commune) présente la semaine en liste par jour, avec une case « Présent », sans coordonnées. Sans script, l'impression du navigateur
 * donne la même feuille. */
(function () {
  'use strict';
  var button = document.querySelector('[data-action="print-agenda"]');
  if (!button || typeof window.print !== 'function') return;
  button.hidden = false;
  button.addEventListener('click', function () { window.print(); });
})();
