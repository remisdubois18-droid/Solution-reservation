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
// Téléphone : les boutons d'action de l'agenda passent sous la liste des jours, pour que le premier
// écran montre des rendez-vous et non des boutons. L'élément est déplacé (pas seulement affiché ailleurs) : l'ordre de
// lecture et de tabulation suit ce qu'on voit. Retour à leur place d'origine quand la fenêtre s'élargit.
(function () {
  'use strict';

  var actions = document.querySelector('.agenda-toolbar .agenda-actions');
  var slot = document.querySelector('[data-agenda-actions-slot]');
  if (!actions || !slot || typeof window.matchMedia !== 'function') {
    return;
  }
  var home = actions.parentNode;
  var homeNext = actions.nextSibling;
  var phone = window.matchMedia('(max-width: 640px)');
  var place = function () {
    if (phone.matches && actions.parentNode !== slot) {
      slot.appendChild(actions);
    } else if (!phone.matches && actions.parentNode !== home) {
      home.insertBefore(actions, homeNext);
    }
  };
  place();
  if (typeof phone.addEventListener === 'function') {
    phone.addEventListener('change', place);
  }
})();

(function () {
  'use strict';

  var dialog = document.getElementById('app-dialog');
  if (!dialog || typeof dialog.showModal !== 'function') {
    return;
  }
  var opener = null;
  // Champ à qui rendre le focus après le rechargement de la question (rendez-vous : professeur, date, heure changés).
  var refocus = null;
  // Numéro de la dernière demande : une réponse plus ancienne, arrivée après elle, est ignorée.
  var latest = 0;
  // Nom de la boîte lu par les lecteurs d'écran : celui du lien ouvert (data-dialog-label), sinon celui écrit dans la
  // page (« Détail du rendez-vous »).
  var defaultLabel = dialog.getAttribute('aria-label') || '';

  // `autoSubmit` (glisser-déposer, Ctrl+V) : si le serveur dit que rien n'est à confirmer (formulaire marqué
  // data-auto-submit), le formulaire est envoyé aussitôt, sans ouvrir la boîte ; sinon la boîte s'ouvre.
  function openFragment(address, label, from, autoSubmit) {
    var url = new URL(address, window.location.href);
    url.searchParams.set('fragment', '1');
    if (from) {
      opener = from;
    }
    dialog.setAttribute('aria-label', label || defaultLabel);
    latest += 1;
    var mine = latest;
    fetch(url.toString(), { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (response) {
        // Session expirée (redirection vers la connexion) ou erreur : on laisse la page complète s'en charger.
        if (!response.ok || response.redirected) {
          throw new Error('indisponible');
        }
        return response.text();
      })
      .then(function (html) {
        if (mine !== latest) return; // une demande plus récente est partie depuis
        if (autoSubmit) {
          // Lu hors de la page (DOMParser : rien n'est affiché ni exécuté), puis seul le formulaire est repris.
          var parsed = new DOMParser().parseFromString(html, 'text/html');
          var direct = parsed.querySelector('form[data-auto-submit]');
          if (direct) {
            var form = document.importNode(direct, true);
            form.hidden = true;
            document.body.appendChild(form);
            form.submit();
            return;
          }
        }
        var wasOpen = dialog.open;
        dialog.innerHTML = html;
        if (!wasOpen) {
          dialog.showModal();
        }
        // Contenu chargé : le copier-coller y ajoute « Coller ici » (fenêtre « Que voulez-vous faire ? »).
        dialog.dispatchEvent(new CustomEvent('agenda-loaded', { detail: { url: url.toString() } }));
        // Résumé d'erreurs (formulaire « Voir les actions » envoyé incomplet) : il reçoit le focus et il est lu, comme
        // au chargement d'une page. Sinon, nouveau contenu dans une boîte déjà ouverte : le focus va sur son titre.
        var summary = dialog.querySelector('[data-focus-on-load]');
        var again = refocus ? dialog.querySelector('form [name="' + refocus + '"]') : null;
        refocus = null;
        if (again) {
          again.focus();
        } else if (summary) {
          summary.focus();
        } else if (wasOpen) {
          var title = dialog.querySelector('h2[tabindex]');
          if (title) title.focus();
        }
      })
      .catch(function () {
        if (mine !== latest) return;
        url.searchParams.delete('fragment');
        window.location.href = url.toString();
      });
  }

  // Hauteur d'une minute de la grille, en pixels, telle qu'elle est DESSINÉE : variable --ag-ppm de la feuille, en rem
  // (une semaine de rendez-vous courts est agrandie au doigt seulement, classe agenda-scale-doigt ; la grille grandit
  // avec la taille du texte), sinon l'échelle écrite par le serveur (pixels à 16 px de texte).
  function pixelsPerMinute(element) {
    var root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    var raw = getComputedStyle(element).getPropertyValue('--ag-ppm').trim();
    var value = parseFloat(raw);
    if (value > 0) return /rem$/.test(raw) ? value * root : value;
    return parseFloat(element.getAttribute('data-pixels-per-minute')) * root / 16;
  }

  // Partagé avec le glisser-déposer et le copier-coller (plus bas dans ce fichier).
  window.rendevoAgenda = { open: openFragment, dialog: dialog, pixelsPerMinute: pixelsPerMinute };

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
      var perMinute = pixelsPerMinute(body);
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

  // Fenêtre « Déplacer le rendez-vous » : un changement de professeur, de date ou d'heure recharge la question et son
  // état (« Déplacer le rendez-vous de Léa au … chez … ? », créneau libre ou non). Le serveur ne déplace de toute façon
  // que ce que la question a montré. Fenêtre « Changer la durée » : de même pour l'heure de fin.
  dialog.addEventListener('change', function (event) {
    var field = event.target;
    var form = field.closest ? field.closest('form[data-refresh-question]') : null;
    if (!form || ['prof', 'jour', 'debut', 'fin'].indexOf(field.name) < 0) return;
    var url = new URL(form.getAttribute('action') || window.location.href, window.location.href);
    ['prof', 'jour', 'debut', 'fin', 'next'].forEach(function (name) {
      var input = form.querySelector('[name="' + name + '"]');
      if (input && input.value) url.searchParams.set(name, input.value);
    });
    var notify = form.querySelector('input[type="checkbox"][name="prevenir"]');
    if (notify && !notify.checked) url.searchParams.set('prevenir', '0');
    refocus = field.name;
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

/* Bouton « Imprimer la liste » de l'agenda : la feuille d'impression (règles d'impression de la feuille de style
 * commune) présente la semaine en liste par jour, avec une case « Présent », sans coordonnées. Sans script, l'impression du navigateur
 * donne la même feuille. */
(function () {
  'use strict';
  var button = document.querySelector('[data-action="print-agenda"]');
  if (!button || typeof window.print !== 'function') return;
  button.hidden = false;
  // Rangé dans la liste des autres actions : sa ligne, cachée sans script, s'affiche avec lui.
  var item = button.closest('li');
  if (item) item.hidden = false;
  button.addEventListener('click', function () { window.print(); });
})();

/* « Ajouter ou modifier » et « Plus d'actions » de la barre de l'agenda (tablette 10 pouces).
 *
 * Sans ce script, les liens de ces deux menus restent visibles dans la barre : « Ajouter ou modifier » (un rendez-vous,
 * des créneaux ponctuels ou prioritaires, une fermeture, un créneau personnel, des horaires habituels ; modifier les
 * horaires habituels, les créneaux, les fermetures, la durée, les catégories) et « Plus d'actions » (imprimer, les
 * annulations, actualiser, personnaliser). Avec lui, chacun passe sous un bouton (motif « bouton qui déplie »,
 * WAI-ARIA ; nom du bouton dans data-menu-label) : aria-expanded et aria-controls ; clic, appui, Entrée ou Espace pour
 * ouvrir ; Flèche bas ouvre et va au premier lien, Flèche haut au dernier ; Flèches haut et bas, Début et Fin passent
 * d'un lien à l'autre ; Tab sort de la liste et la referme ; Échap la referme et rend le focus au bouton ; un clic ou un
 * appui à côté la referme ; ouvrir l'un referme l'autre. Les liens restent des liens : rien n'est fait à leur place.
 * La liste reste dans l'écran : décalée de côté si elle déborderait, bornée en hauteur (elle défile alors dedans).
 * La fenêtre de rappels, en bas à droite, se replie le temps qu'une liste est ouverte (comme pour la liste de la
 * cloche) : sinon, elle en cacherait les derniers liens (data-fold-reminders et l'événement « menu-toggle », lus par
 * le script des rappels).
 */
(function () {
  'use strict';

  var MARGIN = 8; // écart minimal entre la liste et les bords de l'écran (pixels)
  var MIN_HEIGHT = 240; // hauteur en dessous de laquelle la liste n'est plus bornée : la page défile
  var menus = [];

  function setUp(holder) {
    var list = holder.querySelector('.agenda-more-list');
    if (!list || !list.id) return;
    var toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = ('button secondary small-button agenda-menu-toggle ' + (holder.getAttribute('data-toggle-class') || '')).trim();
    var icon = holder.querySelector('[data-menu-icon]');
    if (icon) {
      while (icon.firstChild) toggle.appendChild(icon.firstChild);
      icon.parentNode.removeChild(icon);
    }
    toggle.appendChild(document.createTextNode(holder.getAttribute('data-menu-label') || "Plus d'actions"));
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-controls', list.id);
    toggle.setAttribute('data-fold-reminders', '');
    holder.insertBefore(toggle, list);
    holder.classList.add('is-menu');
    list.hidden = true;

    function links() {
      return Array.prototype.filter.call(list.querySelectorAll('a, button'), function (link) {
        return !link.hidden && !(link.closest('li') || link).hidden;
      });
    }
    function isOpen() {
      return toggle.getAttribute('aria-expanded') === 'true';
    }
    function announce() {
      toggle.dispatchEvent(new CustomEvent('menu-toggle', { bubbles: true }));
    }
    // La liste sous le bouton, alignée sur son bord droit, puis ramenée dans l'écran (barre sur plusieurs lignes,
    // tablette en portrait, téléphone) ; hauteur bornée à la place qui reste sous le bouton.
    function place() {
      list.style.left = '';
      list.style.right = '';
      list.style.top = '';
      list.style.bottom = '';
      list.style.maxHeight = '';
      var width = list.offsetWidth;
      var screenWidth = document.documentElement.clientWidth;
      var box = toggle.getBoundingClientRect();
      var left = Math.min(box.right - width, screenWidth - MARGIN - width);
      left = Math.max(left, MARGIN);
      list.style.right = 'auto';
      // Sans arrondi : avec des boutons de largeur fractionnaire, un arrondi décalait la liste d'un demi-pixel par
      // rapport au bord droit du bouton et de la barre.
      list.style.left = (left - holder.getBoundingClientRect().left) + 'px';
      // Boutons placés sous la liste des jours (téléphone), souvent en bas de page : le menu s'ouvre au-dessus du
      // bouton quand la place manque en dessous et qu'il y en a plus au-dessus.
      if (holder.closest('.agenda-actions-slot')) {
        var below = Math.floor(window.innerHeight - list.getBoundingClientRect().top - MARGIN);
        var above = Math.floor(toggle.getBoundingClientRect().top - 6 - MARGIN);
        if (below < list.scrollHeight && above > below) {
          list.style.top = 'auto';
          list.style.bottom = 'calc(100% + 6px)';
          if (above >= MIN_HEIGHT && above < list.scrollHeight) list.style.maxHeight = above + 'px';
          return;
        }
      }
      var room = Math.floor(window.innerHeight - list.getBoundingClientRect().top - MARGIN);
      if (room >= MIN_HEIGHT && room < list.scrollHeight) list.style.maxHeight = room + 'px';
    }
    function open(focusFirst) {
      menus.forEach(function (other) { if (other.toggle !== toggle) other.close(false); });
      list.hidden = false;
      toggle.setAttribute('aria-expanded', 'true');
      announce();
      place();
      if (focusFirst) {
        var first = links()[0];
        if (first) first.focus();
      }
    }
    function close(giveFocusBack) {
      if (!isOpen()) return;
      list.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
      announce();
      if (giveFocusBack) toggle.focus();
    }

    toggle.addEventListener('click', function () {
      if (isOpen()) close(false); else open(false);
    });
    toggle.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        open(false);
        var items = links();
        var target = event.key === 'ArrowDown' ? items[0] : items[items.length - 1];
        if (target) target.focus();
      } else if (event.key === 'Escape' && isOpen()) {
        event.preventDefault();
        close(true);
      }
    });
    list.addEventListener('keydown', function (event) {
      var items = links();
      var index = items.indexOf(document.activeElement);
      var target = null;
      if (event.key === 'ArrowDown') target = items[(index + 1) % items.length];
      else if (event.key === 'ArrowUp') target = items[(index - 1 + items.length) % items.length];
      else if (event.key === 'Home') target = items[0];
      else if (event.key === 'End') target = items[items.length - 1];
      else if (event.key === 'Escape') {
        event.preventDefault();
        close(true);
        return;
      }
      if (target) {
        event.preventDefault();
        target.focus();
      }
    });
    // Le focus quitte la liste et son bouton (Tab, clic ailleurs) : elle se referme.
    holder.addEventListener('focusout', function (event) {
      if (isOpen() && event.relatedTarget && !holder.contains(event.relatedTarget)) close(false);
    });
    document.addEventListener('click', function (event) {
      if (isOpen() && !holder.contains(event.target)) close(false);
    });
    // L'écran tourne ou change de taille : la liste ouverte est replacée.
    window.addEventListener('resize', function () {
      if (isOpen()) place();
    });
    // « Imprimer la liste » : la liste se referme avant la feuille d'impression.
    list.addEventListener('click', function (event) {
      if (event.target.closest('[data-action="print-agenda"]')) close(false);
    });
    menus.push({ toggle: toggle, close: close });
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-more-actions]'), setUp);
})();

/* Cadre de la grille à la hauteur de l'écran (tablette 10 pouces).
 *
 * La grille défile dans son propre cadre (au plus 72 % de la hauteur de l'écran). Sous la barre de l'agenda, ce cadre
 * dépassait le bas de l'écran : sur une tablette, il fallait faire défiler la page pour voir la suite des heures, et le
 * doigt posé sur la grille faisait défiler la grille, pas la page. Le cadre est donc réduit à la place qui reste sous
 * la barre (jamais moins de 260 pixels) : à l'arrivée, toute la grille est à l'écran, et les heures défilent dans le
 * cadre. Recalculé quand l'écran tourne ou change de taille. Sans script : le cadre garde sa hauteur d'origine.
 */
(function () {
  'use strict';

  var box = document.querySelector('.agenda-scroll');
  if (!box) return;
  var MIN_FRAME = 260;
  function fit() {
    var before = box.style.maxHeight;
    box.style.maxHeight = '';
    if (box.offsetParent !== null) { // sinon vue « Liste » ou téléphone : pas de grille
      var top = box.getBoundingClientRect().top + window.pageYOffset;
      var room = Math.floor(window.innerHeight - top - 12);
      if (room >= MIN_FRAME && room < box.clientHeight) box.style.maxHeight = room + 'px';
    }
    // Les repères « plus bas » et « Voir samedi et dimanche » (plus bas dans ce fichier) se recalculent.
    if (box.style.maxHeight !== before) box.dispatchEvent(new CustomEvent('agenda-frame'));
  }
  fit();
  var pending = false;
  function later() {
    if (pending) return;
    pending = true;
    window.requestAnimationFrame(function () {
      pending = false;
      fit();
    });
  }
  // Seconde mesure une fois les boutons de la ligne du nombre de rendez-vous ajoutés (ils peuvent la faire passer
  // sur deux lignes), puis à chaque rotation de l'écran.
  later();
  window.addEventListener('resize', later);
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

  // 1. Ouverture sur le premier rendez-vous ou créneau personnel de la semaine : le cadre défile pour qu'il soit en haut,
  // sous les noms des jours, dès qu'une heure vide au moins le précède
  // (l'heure vide du matin prenait la place des rendez-vous). Avant : seulement s'il était sous la partie visible.
  var opened = false;
  var openedHead = headHeight();
  if (gridShown()) {
    var first = Math.min.apply(null, anchors.map(topOf));
    var hour = box.querySelector('.agenda-hours > span:nth-child(2)');
    var hourHeight = hour ? topOf(hour) - topOf(box.querySelector('.agenda-hours > span')) : 0;
    if (box.scrollHeight > box.clientHeight + 1 && (first > box.clientHeight - 60 || (hourHeight > 0 && first - headHeight() >= hourHeight))) {
      box.scrollTop = Math.max(0, first - headHeight() - 16);
      opened = box.scrollTop > 0;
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
  box.addEventListener('agenda-frame', later);
  window.addEventListener('resize', later);
  update();
  // Les repères « N plus bas » agrandissent l'en-tête des jours (collé en haut du cadre) ; le navigateur garde alors
  // la position du contenu (ancrage du défilement) et le premier rendez-vous passerait sous l'en-tête : le défilement
  // d'ouverture est refait avec la hauteur finale de l'en-tête.
  if (opened && headHeight() !== openedHead) {
    box.scrollTop = Math.max(0, Math.min.apply(null, anchors.map(topOf)) - headHeight() - 16);
    update();
  }
})();

/* Jours de la semaine cachés à droite ou à gauche de la grille (semaine chargée, tablette, téléphone en paysage) :
 * samedi et dimanche ne sont jamais coupés sans le dire. À côté du nombre de rendez-vous
 * affichés, un bouton nomme les jours cachés (« Voir samedi et dimanche → », « ← Voir lundi ») et fait défiler la
 * grille jusqu'à eux ; le bord de la grille s'assombrit du côté où elle continue. La grille défile aussi au doigt
 * (glisser de côté) et au clavier (flèches, cadre sélectionné). Rien n'est ajouté quand la semaine tient en largeur,
 * en vue « Liste » et sur téléphone.
 */
(function () {
  'use strict';

  var box = document.querySelector('.agenda-scroll');
  var surface = box && box.closest('.agenda-surface');
  if (!box || !surface) return;
  var headings = Array.prototype.slice.call(box.querySelectorAll('.agenda-day-heading'));
  var corner = box.querySelector('.agenda-corner');
  if (!headings.length) return;
  var counter = document.querySelector('.agenda-caption > span');

  function makeButton() {
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'button secondary small-button agenda-more-below agenda-side-days';
    button.hidden = true;
    if (counter) {
      counter.appendChild(document.createTextNode(' '));
      counter.appendChild(button);
    } else {
      surface.parentNode.insertBefore(button, surface);
    }
    return button;
  }
  var toLeft = makeButton();
  var toRight = makeButton();

  function dayName(heading) {
    var name = heading.querySelector('.agenda-day-label > span');
    return name ? name.textContent.trim() : '';
  }
  // « samedi et dimanche », « vendredi, samedi et dimanche ».
  function names(list) {
    var words = list.map(function (heading) { return dayName(heading).toLowerCase(); });
    if (words.length < 2) return words.join('');
    return words.slice(0, -1).join(', ') + ' et ' + words[words.length - 1];
  }
  function label(button, list, side) {
    var text = names(list);
    var key = side + text;
    if (button.getAttribute('data-shown') === key) return;
    button.setAttribute('data-shown', key);
    button.textContent = '';
    var arrow = document.createElement('span');
    arrow.setAttribute('aria-hidden', 'true');
    arrow.textContent = side === 'gauche' ? '← ' : ' →';
    var hint = document.createElement('span');
    hint.className = 'sr-only';
    hint.textContent = ' (plus à ' + side + ' dans la grille)';
    if (side === 'gauche') button.appendChild(arrow);
    button.appendChild(document.createTextNode('Voir ' + text));
    button.appendChild(hint);
    if (side !== 'gauche') button.appendChild(arrow);
  }
  // Jours dont moins des deux tiers sont visibles dans le cadre (la colonne des heures reste à gauche).
  function hidden() {
    var frame = box.getBoundingClientRect();
    var start = frame.left + (corner ? corner.offsetWidth : 0);
    var end = frame.left + box.clientWidth;
    var before = [];
    var after = [];
    headings.forEach(function (heading) {
      var r = heading.getBoundingClientRect();
      var seen = Math.min(r.right, end) - Math.max(r.left, start);
      if (seen >= r.width * 2 / 3) return;
      // Coupé par le bord gauche (sous la colonne des heures) ou par le bord droit du cadre.
      if (r.left < start) before.push(heading); else after.push(heading);
    });
    return { before: before, after: after };
  }
  function update() {
    var shown = box.offsetParent !== null && box.scrollWidth > box.clientWidth + 1;
    var days = shown ? hidden() : { before: [], after: [] };
    toLeft.hidden = days.before.length === 0;
    toRight.hidden = days.after.length === 0;
    if (days.before.length) label(toLeft, days.before, 'gauche');
    if (days.after.length) label(toRight, days.after, 'droite');
    surface.classList.toggle('more-left', days.before.length > 0);
    surface.classList.toggle('more-right', days.after.length > 0);
  }
  function go(left) {
    box.scrollLeft = left ? 0 : box.scrollWidth;
    update();
    // Le bouton disparaît une fois les jours visibles : le focus va sur la grille, qui défile aux flèches.
    box.focus();
  }
  toLeft.addEventListener('click', function () { go(true); });
  toRight.addEventListener('click', function () { go(false); });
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
  box.addEventListener('agenda-frame', later);
  window.addEventListener('resize', later);
  update();
})();

/* Agenda « comme Outlook » : glisser-déposer, étirer, copier-coller, menu du clic droit.
 *
 * Seulement pour un agent qui gère l'agenda affiché (attribut data-move-base de la grille) et sur la grille de la
 * semaine. Tout ce qui se fait ici se fait aussi sans souris et sans script, par les boutons « Déplacer » et
 * « Dupliquer » des fenêtres de détail et de la liste « Ouvertures et fermetures de la semaine » : ce script ne fait
 * qu'ouvrir les mêmes pages, préremplies. Le serveur revérifie tout (droits, heures libres, changement d'heure).
 *
 *   - Glisser une case (souris ou stylet ; sur écran tactile, rien ne glisse : le doigt fait défiler la grille, les
 *     boutons restent) vers un autre jour ou une autre heure, au quart d'heure près. Rendez-vous : la fenêtre de
 *     confirmation s'ouvre toujours (« Déplacer le rendez-vous de Léa au … ? », case « Prévenir la famille »).
 *     Créneau personnel, ouverture (en glissant un de ses créneaux libres), fermeture : déplacés aussitôt si rien
 *     n'est à confirmer ; sinon la fenêtre dit quoi. En vue « Tous les professeurs », la fenêtre s'ouvre toujours :
 *     on y choisit aussi le professeur.
 *   - Tirer le bas d'une case (créneau personnel, fermeture, dernier créneau libre d'une ouverture) : nouvelle fin.
 *     Rendez-vous : la fenêtre « Changer la durée du rendez-vous de Léa : 14:00 – 15:00 ? » s'ouvre
 *     toujours (page de data-duration-base), avec « Prévenir la famille » ; le serveur refuse tout chevauchement.
 *   - Ctrl+C (ou Cmd+C) sur la case sous la souris ou qui a le focus, puis Ctrl+V sur une heure de la grille : copie
 *     à cette heure (même durée). La case copiée est gardée pour l'onglet (sessionStorage) : on peut changer de
 *     semaine avant de coller. Au clavier, « Coller ici » s'ajoute à la fenêtre « Que voulez-vous faire ? ».
 *   - Clic droit (ou touche Menu, Maj+F10) sur une case : petit menu « Déplacer… », « Dupliquer… », « Copier ».
 *   - Échap annule un glissement en cours.
 */
(function () {
  'use strict';

  var body = document.querySelector('.agenda-grid-body[data-move-base]');
  var api = window.rendevoAgenda;
  if (!body || !api) return;
  var note = document.querySelector('.agenda-grid-note[data-script-only]');
  if (note) note.hidden = false;

  var SLUGS = { booking: 'rendez-vous', personal: 'personnel', opening: 'ouverture', closure: 'fermeture' };
  var startMinute = parseInt(body.getAttribute('data-start-minute'), 10);
  var perMinute = api.pixelsPerMinute(body);
  var several = body.hasAttribute('data-several');
  var today = body.getAttribute('data-today') || '';
  var nextUrl = body.getAttribute('data-next') || '';
  if (!(perMinute > 0) || isNaN(startMinute)) return;

  // Zone lue par les lecteurs d'écran (copie faite, glissement annulé…).
  var live = document.createElement('p');
  live.className = 'sr-only';
  live.setAttribute('role', 'status');
  body.parentNode.insertBefore(live, body);
  function say(text) {
    live.textContent = '';
    window.setTimeout(function () { live.textContent = text; }, 30);
  }

  function pad(value) { return (value < 10 ? '0' : '') + value; }
  function hhmm(minute) { return pad(Math.floor(minute / 60)) + ':' + pad(minute % 60); }

  function drawnHeight(element, box) {
    var starts = Date.parse(element.getAttribute('data-shown-starts') || element.getAttribute('data-starts') || '');
    var ends = Date.parse(element.getAttribute('data-shown-ends') || element.getAttribute('data-ends') || '');
    var minutes = (ends - starts) / 60000;
    return minutes > 0 ? minutes * perMinute : box.height;
  }
  // Ce qu'une case représente : sorte, numéro, et ce qu'on peut en faire.
  function itemOf(element) {
    if (!element || !element.hasAttribute('data-can-edit')) return null;
    var kind = element.getAttribute('data-item-kind');
    var id = element.getAttribute('data-item-id');
    if (kind === 'free') {
      id = element.getAttribute('data-opening-id');
      kind = 'opening';
    }
    if (!id || !SLUGS[kind]) return null;
    var ends = Date.parse(element.getAttribute('data-ends') || '');
    var starts = Date.parse(element.getAttribute('data-starts') || '');
    var now = Date.now();
    return {
      element: element,
      kind: kind,
      id: id,
      teacher: element.getAttribute('data-teacher') || '',
      // Un rendez-vous commencé ne se déplace plus ; un autre élément, tant qu'il n'est pas terminé.
      movable: kind === 'booking' ? starts > now : ends > now,
      copyable: element.hasAttribute('data-copyable'),
      // Un rendez-vous commencé ne change plus de durée ; un autre élément s'étire tant qu'il n'est pas terminé.
      resizable: element.hasAttribute('data-resizable') && (kind === 'booking' ? starts > now : ends > now),
      shownStarts: element.getAttribute('data-shown-starts') || element.getAttribute('data-starts') || '',
      // Nom court (titre d'un créneau personnel, « Fermeture », « Ouverture ») ; à défaut, le début du nom lu.
      label: element.getAttribute('data-label') || (element.getAttribute('aria-label') || '').split(' · ')[0].trim()
    };
  }

  function address(base, item, params) {
    var path = body.getAttribute(base).replace('SORTE/0/', SLUGS[item.kind] + '/' + item.id + '/');
    var url = new URL(path, window.location.href);
    Object.keys(params).forEach(function (key) {
      if (params[key]) url.searchParams.set(key, params[key]);
    });
    if (nextUrl) url.searchParams.set('next', nextUrl);
    return url.toString();
  }

  function columnAt(x, y) {
    var target = document.elementFromPoint(x, y);
    var column = target ? target.closest('.agenda-day-column') : null;
    return column && body.contains(column) ? column : null;
  }
  function minuteIn(column, top) {
    var offset = top - column.getBoundingClientRect().top;
    return startMinute + Math.round(offset / perMinute / 15) * 15;
  }

  // ---------------------------------------------------------------------------------------------------------------
  // Glisser-déposer et étirer
  // ---------------------------------------------------------------------------------------------------------------
  var drag = null;
  var swallowClick = false;
  var ghost = document.createElement('div');
  ghost.className = 'agenda-drop-ghost';
  ghost.setAttribute('aria-hidden', 'true');

  // Poignée en bas des cases qu'on peut étirer (décorative : au clavier, « Déplacer » change aussi la fin).
  Array.prototype.forEach.call(body.querySelectorAll('.agenda-event[data-resizable]'), function (element) {
    var item = itemOf(element);
    if (!item || !item.resizable) return;
    var handle = document.createElement('span');
    handle.className = 'agenda-resize-handle';
    handle.setAttribute('aria-hidden', 'true');
    element.appendChild(handle);
  });
  Array.prototype.forEach.call(body.querySelectorAll('.agenda-event[data-can-edit]'), function (element) {
    var item = itemOf(element);
    if (item && item.movable) element.classList.add('is-draggable');
  });

  function placeGhost(column, top, height, text) {
    if (ghost.parentNode !== column) column.appendChild(ghost);
    ghost.style.top = top + 'px';
    ghost.style.height = Math.max(height, 12) + 'px';
    ghost.textContent = text;
  }
  function clearDrag() {
    if (ghost.parentNode) ghost.parentNode.removeChild(ghost);
    if (drag) drag.item.element.classList.remove('is-dragging');
    drag = null;
  }

  body.addEventListener('pointerdown', function (event) {
    // Écran tactile : le doigt fait défiler la grille ; on passe par les boutons (ou l'appui long, qui ouvre le menu).
    if (event.button !== 0 || event.pointerType === 'touch' || event.ctrlKey || event.metaKey || event.shiftKey) return;
    var element = event.target.closest('.agenda-event');
    var item = itemOf(element);
    if (!item) return;
    var resizing = event.target.classList.contains('agenda-resize-handle');
    if (resizing ? !item.resizable : !item.movable) return;
    var box = element.getBoundingClientRect();
    drag = {
      item: item,
      resizing: resizing,
      x: event.clientX,
      y: event.clientY,
      grab: event.clientY - box.top,
      // Hauteur de la durée, pas celle dessinée : une case peut s'allonger pour son texte (texte agrandi).
      height: drawnHeight(element, box),
      top: box.top,
      // Position de la case dans sa colonne : la grille peut défiler pendant qu'on tire (bord du cadre).
      offset: box.top - element.closest('.agenda-day-column').getBoundingClientRect().top,
      started: false,
      target: null
    };
    if (resizing) event.preventDefault();
  });

  document.addEventListener('pointermove', function (event) {
    if (!drag) return;
    if (!drag.started) {
      if (Math.abs(event.clientX - drag.x) + Math.abs(event.clientY - drag.y) < 6) return;
      drag.started = true;
      drag.item.element.classList.add('is-dragging');
    }
    event.preventDefault();
    // Pointeur hors de la grille : plus de cible. Relâché là, rien ne bouge (« Déplacement annulé. »), comme dans
    // Outlook ; revenu sur la grille, le glissement reprend.
    var column = columnAt(event.clientX, event.clientY);
    if (!column) {
      drag.target = null;
      if (ghost.parentNode) ghost.parentNode.removeChild(ghost);
      return;
    }
    if (drag.resizing) {
      var own = drag.item.element.closest('.agenda-day-column');
      var startTop = drag.offset;
      var bottom = minuteIn(own, event.clientY);
      var first = startMinute + Math.round(startTop / perMinute / 15) * 15 + 15;
      bottom = Math.max(bottom, first);
      bottom = Math.min(bottom, 24 * 60);
      drag.target = { column: own, minute: bottom };
      placeGhost(own, startTop, (bottom - startMinute) * perMinute - startTop, 'Fin ' + hhmm(bottom));
      return;
    }
    var minute = minuteIn(column, event.clientY - drag.grab);
    minute = Math.max(0, Math.min(minute, 24 * 60 - 15));
    drag.target = { column: column, minute: minute };
    placeGhost(column, (minute - startMinute) * perMinute, drag.height, hhmm(minute));
  });

  document.addEventListener('pointerup', function () {
    if (!drag) return;
    var current = drag;
    clearDrag();
    if (!current.started) return;
    swallowClick = true;
    window.setTimeout(function () { swallowClick = false; }, 0);
    if (!current.target) {
      say('Déplacement annulé.');
      return;
    }
    var day = current.target.column.getAttribute('data-day');
    if (day < today) {
      say('Rien n\'est déplacé vers un jour passé.');
      return;
    }
    var item = current.item;
    var params = {};
    if (current.resizing && item.kind === 'booking') {
      // Rendez-vous : la fenêtre de confirmation s'ouvre toujours (jamais d'envoi direct).
      if (current.target.minute >= 24 * 60) {
        say('Un rendez-vous finit le jour même.');
        return;
      }
      api.open(address('data-duration-base', item, { fin: hhmm(current.target.minute) }),
        'Changer la durée du rendez-vous', item.element, false);
      return;
    }
    if (current.resizing) {
      params.jour_fin = day;
      params.fin = current.target.minute >= 24 * 60 ? '00:00' : hhmm(current.target.minute);
      if (current.target.minute >= 24 * 60) {
        var next = new Date(day + 'T12:00:00Z');
        next.setUTCDate(next.getUTCDate() + 1);
        params.jour_fin = next.toISOString().slice(0, 10);
      }
    } else {
      params.jour = day;
      params.debut = hhmm(current.target.minute);
      params.depuis = item.shownStarts;
      params.prof = item.teacher;
    }
    if (item.kind !== 'booking' && !several) params.direct = '1';
    var label = (item.kind === 'booking' ? 'Déplacer le rendez-vous' : 'Déplacer');
    api.open(address('data-move-base', item, params), label, item.element, item.kind !== 'booking' && !several);
  });

  // Le navigateur ne doit pas glisser le lien lui-même (image du lien) pendant notre glissement.
  body.addEventListener('dragstart', function (event) {
    if (drag) event.preventDefault();
  });

  // Le clic qui suit un glissement n'ouvre pas le détail de la case.
  document.addEventListener('click', function (event) {
    if (swallowClick && body.contains(event.target)) {
      event.preventDefault();
      event.stopPropagation();
      swallowClick = false;
    }
  }, true);

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && drag && drag.started) {
      clearDrag();
      say('Déplacement annulé.');
    }
  });

  // ---------------------------------------------------------------------------------------------------------------
  // Copier-coller
  // ---------------------------------------------------------------------------------------------------------------
  var KEY = 'rendevo-agenda-copie';
  var hovered = null;
  var pointer = null;
  body.addEventListener('mousemove', function (event) {
    hovered = event.target.closest('.agenda-event');
    var column = event.target.closest('.agenda-day-column');
    pointer = column ? { column: column, y: event.clientY } : null;
  });
  body.addEventListener('mouseleave', function () { hovered = null; pointer = null; });

  function readCopy() {
    try {
      var value = JSON.parse(window.sessionStorage.getItem(KEY) || 'null');
      return value && SLUGS[value.kind] && /^[0-9]+$/.test(value.id) ? value : null;
    } catch (error) {
      return null;
    }
  }
  // Gardée aussi en mémoire : sessionStorage peut être indisponible (navigation privée, données bloquées).
  var memory = null;
  function keepCopy(item) {
    var value = { kind: item.kind, id: item.id, label: item.label, teacher: item.teacher };
    memory = value;
    try {
      window.sessionStorage.setItem(KEY, JSON.stringify(value));
    } catch (error) {
      // Rien d'autre à faire : la copie reste en mémoire pour cette page.
    }
  }
  function currentCopy() { return readCopy() || memory; }

  function copyItem(item) {
    keepCopy(item);
    say('« ' + item.label + ' » copié. Placez la souris sur une heure de la grille puis appuyez sur Ctrl+V, ou '
      + 'choisissez « Coller ici » dans la fenêtre d\'une heure.');
  }

  function pasteAt(day, time, from) {
    var copy = currentCopy();
    if (!copy) return;
    var teacher = body.getAttribute('data-teacher') || copy.teacher;
    var params = { jour: day, debut: time, prof: teacher };
    if (!several) params.direct = '1';
    api.open(address('data-copy-base', copy, params), 'Dupliquer', from || null, !several);
  }

  function typing(target) {
    return target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
  }

  document.addEventListener('keydown', function (event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || typing(event.target) || api.dialog.open) return;
    var key = (event.key || '').toLowerCase();
    if (key === 'c') {
      var selection = window.getSelection ? String(window.getSelection()) : '';
      if (selection) return; // copie d'un texte sélectionné : comportement normal
      var focused = document.activeElement && document.activeElement.closest
        ? document.activeElement.closest('.agenda-event') : null;
      var item = itemOf(focused && body.contains(focused) ? focused : hovered);
      if (!item || !item.copyable) return;
      event.preventDefault();
      copyItem(item);
    } else if (key === 'v') {
      if (!currentCopy() || !pointer) return;
      var day = pointer.column.getAttribute('data-day');
      if (day < today) return;
      var minute = startMinute + Math.floor((pointer.y - pointer.column.getBoundingClientRect().top) / perMinute / 15) * 15;
      if (minute < 0 || minute >= 24 * 60) return;
      event.preventDefault();
      pasteAt(day, hhmm(minute), null);
    }
  });

  // « Coller ici » dans la fenêtre « Que voulez-vous faire ? » d'une heure (clavier, ou sans Ctrl+V).
  var actionsBase = body.getAttribute('data-actions-url');
  api.dialog.addEventListener('agenda-loaded', function (event) {
    var copy = currentCopy();
    if (!copy || !actionsBase) return;
    var url = new URL(event.detail.url);
    var base = new URL(actionsBase, window.location.href);
    if (url.pathname !== base.pathname) return;
    var day = url.searchParams.get('jour');
    var time = url.searchParams.get('heure') || '';
    var moment = url.searchParams.get('creneau');
    if (moment && moment.length >= 16) {
      day = moment.slice(0, 10);
      time = moment.slice(11, 16);
    }
    var place = api.dialog.querySelector('.dialog-body');
    if (!day || !place || day < today) return;
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'button secondary small-button agenda-paste';
    button.textContent = 'Coller ici « ' + copy.label + ' »' + (time ? ' à ' + time : '');
    button.addEventListener('click', function () {
      var params = { jour: day, prof: body.getAttribute('data-teacher') || copy.teacher };
      if (time) params.debut = time;
      api.open(address('data-copy-base', copy, params), 'Dupliquer', null, false);
    });
    place.insertBefore(button, place.firstChild);
  });

  // ---------------------------------------------------------------------------------------------------------------
  // Clic droit : petit menu « Déplacer… », « Dupliquer… », « Copier »
  // ---------------------------------------------------------------------------------------------------------------
  var menu = null;
  function closeMenu(restore) {
    if (!menu) return;
    var owner = menu.owner;
    menu.element.parentNode.removeChild(menu.element);
    menu = null;
    if (restore && owner) owner.focus();
  }
  function menuButton(text, action) {
    var button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'menuitem');
    button.textContent = text;
    button.addEventListener('click', function () {
      closeMenu(false);
      action();
    });
    return button;
  }
  body.addEventListener('contextmenu', function (event) {
    var element = event.target.closest('.agenda-event');
    var item = itemOf(element);
    if (!item || !(item.movable || item.copyable || item.resizable)) return;
    event.preventDefault();
    closeMenu(false);
    var box = document.createElement('div');
    box.className = 'agenda-context-menu';
    box.setAttribute('role', 'menu');
    box.setAttribute('aria-label', item.label);
    if (item.movable) {
      box.appendChild(menuButton('Déplacer…', function () {
        api.open(address('data-move-base', item, {}), 'Déplacer', item.element, false);
      }));
    }
    if (item.copyable) {
      box.appendChild(menuButton('Dupliquer vers un autre jour…', function () {
        api.open(address('data-copy-base', item, {}), 'Dupliquer', item.element, false);
      }));
      box.appendChild(menuButton('Copier (puis Ctrl+V sur une heure)', function () { copyItem(item); }));
    }
    if (item.kind === 'booking' && item.resizable && body.hasAttribute('data-duration-base')) {
      box.appendChild(menuButton('Changer la durée…', function () {
        api.open(address('data-duration-base', item, {}), 'Changer la durée du rendez-vous', item.element, false);
      }));
    }
    // Dans la zone principale de la page (repère « main ») : les lecteurs d'écran le trouvent avec le reste du
    // contenu. Placé en position fixe, à l'endroit du clic.
    (body.closest('main') || document.querySelector('main') || document.body).appendChild(box);
    var x = event.clientX || element.getBoundingClientRect().left;
    var y = event.clientY || element.getBoundingClientRect().bottom;
    box.style.left = Math.max(8, Math.min(x, window.innerWidth - box.offsetWidth - 8)) + 'px';
    box.style.top = Math.max(8, Math.min(y, window.innerHeight - box.offsetHeight - 8)) + 'px';
    menu = { element: box, owner: element };
    box.querySelector('button').focus();
  });
  document.addEventListener('keydown', function (event) {
    if (!menu) return;
    var items = Array.prototype.slice.call(menu.element.querySelectorAll('button'));
    var index = items.indexOf(document.activeElement);
    if (event.key === 'Escape') {
      event.preventDefault();
      closeMenu(true);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      var step = event.key === 'ArrowDown' ? 1 : -1;
      items[(index + step + items.length) % items.length].focus();
    } else if (event.key === 'Tab') {
      closeMenu(true);
    }
  });
  document.addEventListener('pointerdown', function (event) {
    if (menu && !menu.element.contains(event.target)) closeMenu(false);
  });
  // Menu en position fixe : il se ferme quand la page ou la grille défile (il ne suivrait plus sa case).
  window.addEventListener('scroll', function () { closeMenu(false); }, true);
})();
