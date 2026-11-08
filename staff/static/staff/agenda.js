/* Rendevo — détail d'un rendez-vous, d'un créneau personnel, ou « Que voulez-vous faire ? », dans une boîte de
 * dialogue, sans quitter l'agenda.
 *
 * Amélioration progressive : sans ce script (ou si le navigateur ne connaît pas <dialog>), chaque lien marqué
 * data-booking-link ouvre simplement sa page complète, et la grille se lit sans clic sur les heures (les liens
 * « Ajouter » sous le nom de chaque jour mènent à la même page).
 *
 * Avec le script :
 *   - un clic sur un lien marqué data-booking-link (rendez-vous, créneau personnel, créneau libre, heures fermées,
 *     « Ajouter ») charge le contenu de sa page (adresse + ?fragment=1) dans l'élément <dialog> natif ;
 *   - un clic sur une heure vide de la grille (agent qui peut modifier l'agenda : attribut data-actions-url) ouvre
 *     « Que voulez-vous faire ? » pour ce jour et ce quart d'heure ;
 *   - les liens de la boîte s'y ouvrent aussi, et son petit formulaire « Choisir un autre moment » (data-dialog-form)
 *     y affiche sa réponse ;
 *   - le focus reste dans la boîte (natif avec showModal), la touche Échap la ferme (natif), et à la fermeture le
 *     focus revient sur l'élément qui l'avait ouverte (pour un clic dans la grille : le lien « Ajouter » du jour
 *     cliqué, retrouvé par sa date ; à défaut, le cadre de la grille). Un clic sur une heure d'un jour passé ne fait
 *     rien : on n'y ajoute plus rien (ses rendez-vous restent cliquables).
 * Aucune donnée n'est construite ici : le contenu vient du serveur, qui a déjà vérifié les droits de l'agent et
 * échappé les textes.
 */
(function () {
  'use strict';

  var dialog = document.getElementById('app-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') {
    return;
  }
  var opener = null;
  // Nom de la boîte lu par les lecteurs d'écran : celui du lien ouvert (data-dialog-label), sinon celui écrit dans la
  // page (« Détail du rendez-vous »).
  var defaultLabel = dialog.getAttribute('aria-label') || '';

  function openFragment(address, label, from) {
    var url = new URL(address, window.location.href);
    url.searchParams.set('fragment', '1');
    if (from) {
      opener = from;
    }
    dialog.setAttribute('aria-label', label || defaultLabel);
    fetch(url.toString(), { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (response) {
        // Session expirée (redirection vers la connexion) ou erreur : on laisse la page complète s'en charger.
        if (!response.ok || response.redirected) {
          throw new Error('indisponible');
        }
        return response.text();
      })
      .then(function (html) {
        var wasOpen = dialog.open;
        dialog.innerHTML = html;
        if (!wasOpen) {
          dialog.showModal();
        }
        // Résumé d'erreurs (formulaire « Voir les actions » envoyé incomplet) : il reçoit le focus et il est lu, comme
        // au chargement d'une page. Sinon, nouveau contenu dans une boîte déjà ouverte : le focus va sur son titre.
        var summary = dialog.querySelector('[data-focus-on-load]');
        if (summary) {
          summary.focus();
        } else if (wasOpen) {
          var title = dialog.querySelector('h2[tabindex]');
          if (title) title.focus();
        }
      })
      .catch(function () {
        url.searchParams.delete('fragment');
        window.location.href = url.toString();
      });
  }

  // Clic sur un lien de l'agenda : on garde le comportement normal (nouvel onglet, etc.) avec une touche modificatrice.
  document.addEventListener('click', function (event) {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    var link = event.target.closest('a[data-booking-link]');
    if (link) {
      event.preventDefault();
      openFragment(link.href, link.getAttribute('data-dialog-label'), dialog.contains(link) ? null : link);
    }
  });

  // Clic sur une heure vide de la grille : « Que voulez-vous faire ? » pour ce jour, au quart d'heure près.
  var body = document.querySelector('.agenda-grid-body[data-actions-url]');
  if (body) {
    var frame = body.closest('.agenda-scroll');
    // Lien « Ajouter » d'un jour, retrouvé par sa date (data-day-add="AAAA-MM-JJ") : les jours passés n'en ont pas,
    // la position dans la semaine ne suffit donc pas.
    var addLinkOf = function (day) {
      var links = document.querySelectorAll('.agenda-day-heading a[data-day-add]');
      for (var index = 0; index < links.length; index += 1) {
        if (links[index].getAttribute('data-day-add') === day) return links[index];
      }
      return null;
    };
    body.addEventListener('click', function (event) {
      if (event.defaultPrevented || event.button !== 0 || event.target.closest('.agenda-event')) return;
      var column = event.target.closest('.agenda-day-column');
      if (!column) return;
      var addLink = addLinkOf(column.getAttribute('data-day'));
      if (!addLink) return; // jour passé : rien à y ajouter
      var startMinute = parseInt(body.getAttribute('data-start-minute'), 10);
      var perMinute = parseFloat(body.getAttribute('data-pixels-per-minute'));
      if (!(perMinute > 0) || isNaN(startMinute)) return;
      var offset = event.clientY - column.getBoundingClientRect().top;
      var minute = startMinute + Math.floor(offset / perMinute / 15) * 15;
      if (minute < 0 || minute >= 24 * 60) return;
      var hours = Math.floor(minute / 60);
      var minutes = minute % 60;
      var url = new URL(body.getAttribute('data-actions-url'), window.location.href);
      url.searchParams.set('jour', column.getAttribute('data-day'));
      url.searchParams.set('heure', (hours < 10 ? '0' : '') + hours + ':' + (minutes < 10 ? '0' : '') + minutes);
      openFragment(url.toString(), 'Que voulez-vous faire ?', addLink || frame);
    });
  }

  // Formulaire « Choisir un autre moment » de la boîte : sa réponse s'affiche dans la boîte.
  dialog.addEventListener('submit', function (event) {
    var form = event.target.closest('form[data-dialog-form]');
    if (!form || (form.getAttribute('method') || 'get').toLowerCase() !== 'get') return;
    event.preventDefault();
    var url = new URL(form.getAttribute('action') || window.location.href, window.location.href);
    new FormData(form).forEach(function (value, key) {
      url.searchParams.append(key, value);
    });
    openFragment(url.toString(), dialog.getAttribute('aria-label'), null);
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
  // Rendez-vous et créneaux personnels ; les créneaux libres (.agenda-free-slot) et les heures fermées
  // (.agenda-closure) ne sont pas signalés.
  var SIGNALED = '.agenda-event:not(.agenda-free-slot):not(.agenda-closure)';
  var events = Array.prototype.slice.call(box.querySelectorAll(SIGNALED));
  // Semaine sans rendez-vous ni créneau personnel : la grille s'ouvre quand même sur le premier créneau libre.
  var anchors = events.length ? events : Array.prototype.slice.call(box.querySelectorAll('.agenda-event'));
  if (!anchors.length) return;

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
    var first = Math.min.apply(null, anchors.map(topOf));
    if (box.scrollHeight > box.clientHeight + 1 && first > box.clientHeight - 40) {
      box.scrollTop = Math.max(0, first - headHeight() - 16);
    }
  }

  if (!events.length) return;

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
