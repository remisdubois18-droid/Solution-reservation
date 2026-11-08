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
  // Nom de la boîte lu par les lecteurs d'écran : celui du lien ouvert (data-dialog-label : créneau personnel), sinon
  // celui écrit dans la page (« Détail du rendez-vous »).
  var defaultLabel = dialog.getAttribute('aria-label') || '';

  function openBooking(link) {
    var url = new URL(link.href, window.location.href);
    url.searchParams.set('fragment', '1');
    opener = link;
    dialog.setAttribute('aria-label', link.getAttribute('data-dialog-label') || defaultLabel);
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

/* Grille de la semaine : ouverture sur le premier rendez-vous (ou créneau personnel), et ce qui reste caché plus bas
 * signalé.
 *
 * La grille défile dans son propre cadre (72 % de la hauteur de l'écran) et commence à la première heure
 * d'ouverture : seule la matinée était visible, et les rendez-vous de l'après-midi, fréquents après l'école,
 * passaient inaperçus. Au chargement, le cadre défile jusqu'au premier rendez-vous ou créneau personnel de la semaine
 * (s'il n'est pas déjà visible). Ceux qui restent plus bas sont signalés là où l'œil les voit dès le chargement, sans
 * faire défiler la page : un bouton à côté du nombre de rendez-vous affichés (« 1 rendez-vous et 1 créneau personnel
 * plus bas dans la grille ↓ »), et, dans l'en-tête de chaque jour concerné, « 2 plus bas ↓ » (l'en-tête reste
 * visible pendant le défilement ; le lecteur d'écran entend aussi ce qui est caché). Chacun mène au premier élément
 * caché et lui donne le focus. Sans ce script, la grille reste telle quelle (et la vue « Liste » montre tout) ; sur
 * téléphone et en vue « Liste », rien n'est ajouté.
 */
(function () {
  'use strict';

  var box = document.querySelector('.agenda-scroll');
  if (!box) return;
  var head = box.querySelector('.agenda-grid-head');
  // Rendez-vous et créneaux personnels ; les créneaux prioritaires libres (.agenda-free-slot) ne sont pas signalés.
  var SIGNALED = '.agenda-event:not(.agenda-free-slot)';
  var events = Array.prototype.slice.call(box.querySelectorAll(SIGNALED));
  if (!events.length) return;

  function isPersonal(element) {
    return element.classList.contains('agenda-personal');
  }
  // « 1 rendez-vous », « 2 rendez-vous et 1 créneau personnel », « 3 créneaux personnels ».
  function describe(list) {
    var personal = list.filter(isPersonal).length;
    var bookings = list.length - personal;
    var parts = [];
    if (bookings) parts.push(bookings + ' rendez-vous');
    if (personal) parts.push(personal === 1 ? '1 créneau personnel' : personal + ' créneaux personnels');
    return parts.join(' et ');
  }
  function topOf(element) {
    // Position dans le contenu du cadre, quelle que soit la position de défilement actuelle.
    return element.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
  }
  function headHeight() {
    return head ? head.offsetHeight : 0;
  }
  function gridShown() {
    // Grille masquée (vue « Liste », téléphone) : rien à signaler.
    return box.offsetParent !== null && box.clientHeight > 0;
  }
  function below(list) {
    var limit = box.scrollTop + box.clientHeight;
    return list.filter(function (event) { return topOf(event) + 12 > limit; });
  }
  function hiddenText(text) {
    var span = document.createElement('span');
    span.className = 'sr-only';
    span.textContent = text;
    return span;
  }
  function reveal(hidden) {
    if (!hidden.length) return;
    hidden.sort(function (a, b) { return topOf(a) - topOf(b); });
    box.scrollTop = Math.max(0, topOf(hidden[0]) - headHeight() - 16);
    hidden[0].focus();
  }

  // 1. Ouverture sur le premier rendez-vous ou créneau personnel de la semaine, s'il est sous la partie visible.
  if (gridShown()) {
    var first = Math.min.apply(null, events.map(topOf));
    if (box.scrollHeight > box.clientHeight + 1 && first > box.clientHeight - 40) {
      box.scrollTop = Math.max(0, first - headHeight() - 16);
    }
  }

  // 2. Bouton « N rendez-vous plus bas » à côté du nombre de rendez-vous affichés (au-dessus de la grille).
  var more = document.createElement('button');
  more.type = 'button';
  more.className = 'button secondary small-button agenda-more-below';
  more.hidden = true;
  var counter = document.querySelector('.agenda-caption > span');
  if (counter) {
    counter.appendChild(document.createTextNode(' '));
    counter.appendChild(more);
  } else {
    box.parentNode.insertBefore(more, box);
  }
  more.addEventListener('click', function () { reveal(below(events)); });

  // 3. Dans l'en-tête de chaque jour : « N plus bas ↓ » pour ce qui reste caché ce jour-là.
  var headings = head ? Array.prototype.slice.call(head.querySelectorAll('.agenda-day-heading')) : [];
  var columns = Array.prototype.slice.call(box.querySelectorAll('.agenda-day-column'));
  var days = [];
  columns.forEach(function (column, index) {
    var heading = headings[index];
    var own = Array.prototype.slice.call(column.querySelectorAll(SIGNALED));
    if (!heading || !own.length) return;
    var marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'agenda-day-more';
    marker.hidden = true;
    var label = column.getAttribute('aria-label') || '';
    var day = label.split(',')[0];
    heading.appendChild(marker);
    marker.addEventListener('click', function () { reveal(below(own)); });
    days.push({ marker: marker, events: own, day: day, text: '' });
  });

  var reserved = false;
  function update() {
    var shown = gridShown();
    var hidden = shown ? below(events) : [];
    more.hidden = hidden.length === 0;
    if (hidden.length) {
      more.textContent = describe(hidden) + ' plus bas dans la grille ↓';
    }
    var lists = days.map(function (entry) { return shown ? below(entry.events) : []; });
    // Une fois une ligne de repères affichée, sa place reste réservée (repère seulement rendu invisible quand il n'y a
    // plus rien de caché ce jour-là) : l'en-tête ne change pas de hauteur pendant le défilement.
    if (lists.some(function (list) { return list.length > 0; })) reserved = true;
    days.forEach(function (entry, index) {
      var list = lists[index];
      var text = list.length ? describe(list) : '';
      entry.marker.hidden = !shown || !reserved;
      entry.marker.classList.toggle('is-empty', list.length === 0);
      if (text && text !== entry.text) {
        // Texte visible « 2 plus bas ↓ » ; le lecteur d'écran entend aussi le jour et ce qui est caché (le nom du
        // bouton commence par le jour et contient le texte visible).
        entry.marker.textContent = '';
        if (entry.day) entry.marker.appendChild(hiddenText(entry.day + ' : '));
        entry.marker.appendChild(document.createTextNode(list.length + ' plus bas'));
        entry.marker.appendChild(hiddenText(' dans la grille (' + text + ')'));
        var arrow = document.createElement('span');
        arrow.setAttribute('aria-hidden', 'true');
        arrow.textContent = ' ↓';
        entry.marker.appendChild(arrow);
      }
      entry.text = text;
    });
  }
  var pending = false;
  function later() {
    if (pending) return;
    pending = true;
    window.requestAnimationFrame(function () {
      pending = false;
      update();
    });
  }
  box.addEventListener('scroll', later);
  window.addEventListener('resize', later);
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
