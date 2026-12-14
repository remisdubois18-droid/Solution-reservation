/* Rendevo — rappels de l'agent, sur toutes les pages de l'espace agents.
 *
 * - La cloche de l'en-tête devient un bouton : il ouvre la liste des rappels du jour (vus ou non), avec « Ouvrir ».
 *   Sans ce script, la cloche reste un lien vers la page « Mes rappels », qui permet tout.
 * - À l'heure d'un rappel, une fenêtre s'ouvre en bas à droite, comme dans Outlook, sans bloquer la page et sans
 *   prendre le focus. Pour chaque rappel : « Ouvrir », « Rappeler dans » (5 min, 15 min, 1 h) et « Ignorer ».
 *   Rangés par heure de l'élément (ordre donné par le serveur), comme la liste de la cloche.
 * - Sur une tablette, elle ne doit pas cacher longtemps les horaires ni les commandes de la page : hauteur bornée
 *   (la liste défile dedans), bouton « Réduire » qui la replie en une pastille « 🔔 4 rappels · Afficher »
 *   (gardée repliée d'une page à l'autre, jusqu'à un nouveau rappel), Échap qui la replie et rend le focus à
 *   l'élément d'où l'on venait, croix « Masquer » (les rappels restent dans la cloche).
 * *   La liste de la cloche et la fenêtre ne se superposent jamais : ouvrir la liste replie la fenêtre (elle se rouvre
 *   quand la liste se ferme), afficher la fenêtre ferme la liste. De même pour une liste déroulante de la page
 *   (« Plus d'actions » de l'agenda) : son bouton porte data-fold-reminders et annonce chaque ouverture ou fermeture
 *   par l'événement « menu-toggle ». Cibles de 44 × 44 pixels au moins.
 *   Ce choix est enregistré sur le serveur pour le compte de l'agent : un rappel ignoré ou ouvert ne revient sur
 *   aucun de ses postes, un rappel reporté revient partout à la nouvelle heure.
 * - Le titre de l'onglet commence par « (N) Rappel – » tant qu'un rappel reste à traiter.
 * - Annonce aux lecteurs d'écran par une zone d'annonce (le focus ne bouge pas). Alt + Maj + R mène à la fenêtre,
 *   ou ouvre la liste de la cloche ; Échap ramène là où l'on était.
 * - Petit son au choix (coupé par défaut), produit par le navigateur : il ne sonne qu'après un premier clic ou une
 *   première touche dans la page, comme le veulent les navigateurs.
 * La liste est relue chaque minute sans prolonger la session (en-tête « X-Resco-Automatique ») ; l'heure du serveur
 * corrige une horloge du poste mal réglée.
 */
(function () {
  'use strict';

  var win = document.getElementById('rappels-fenetre');
  var bellLink = document.getElementById('rappels-cloche');
  var live = document.getElementById('rappels-annonce');
  if (!win || !bellLink || !live || !window.fetch || !window.JSON) return;

  var DATA_URL = win.getAttribute('data-url');
  var ACTION_URL = win.getAttribute('data-action-url');
  var PAGE_URL = win.getAttribute('data-page-url');
  var CSRF = win.getAttribute('data-csrf');
  var SHORTCUT = win.getAttribute('data-shortcut') || 'Alt + Maj + R';
  var USER = win.getAttribute('data-user') || '';
  var soundOn = false;
  var REFRESH = 60 * 1000;
  var TICK = 15 * 1000;
  var SNOOZES = [[5, '5 min'], [15, '15 min'], [60, '1 h']];
  var SEEN_KEY = 'rendevo-rappels-annonces-' + USER;
  var MASK_KEY = 'rendevo-rappels-masques-' + USER;
  var FOLD_KEY = 'rendevo-rappels-replies-' + USER;

  var offset = 0;
  var reminders = [];
  var stopped = false;
  var baseTitle = document.title;
  var list = win.querySelector('.reminder-window-list');
  var countText = win.querySelector('.reminder-window-count');
  var returnFocus = null;
  var channel = null;
  try {
    channel = window.BroadcastChannel ? new window.BroadcastChannel('rendevo-rappels-' + USER) : null;
  } catch (error) {
    channel = null;
  }

  // --- Petits outils ------------------------------------------------------------------------------------------------

  function now() {
    return Date.now() + offset;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function srOnly(text) {
    return el('span', 'sr-only', text);
  }

  function readStore(storage, key) {
    try {
      var value = JSON.parse(window[storage].getItem(key) || '{}');
      return value && typeof value === 'object' ? value : {};
    } catch (error) {
      return {};
    }
  }

  function writeStore(storage, key, value) {
    try {
      window[storage].setItem(key, JSON.stringify(value));
    } catch (error) { /* stockage indisponible : sans conséquence */ }
  }

  function isPending(reminder, at) {
    return !reminder.done && reminder.alert_at <= at && at < reminder.ends_at;
  }

  function pendingList(at) {
    return reminders.filter(function (reminder) { return isPending(reminder, at); });
  }

  // Signature d'une apparition : un rappel reporté qui revient est une nouvelle apparition.
  function signature(reminder) {
    return reminder.key + '@' + reminder.alert_at;
  }

  function plural(count, word) {
    return count + ' ' + word + (count > 1 ? 's' : '');
  }

  function delayText(reminder, at) {
    if (at >= reminder.ends_at) return 'terminé';
    if (at >= reminder.starts_at) return 'en cours';
    var minutes = Math.round((reminder.starts_at - at) / 60000);
    if (minutes <= 0) return 'maintenant';
    if (minutes < 60) return 'dans ' + plural(minutes, 'minute');
    var hours = Math.round(minutes / 60);
    if (hours < 24) return 'dans ' + plural(hours, 'heure');
    return 'dans 1 jour';
  }

  function capital(text) {
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function stateText(reminder, at) {
    if (reminder.done) return 'Vu';
    if (isPending(reminder, at)) return 'À traiter, ' + delayText(reminder, at);
    if (at >= reminder.ends_at) return 'Non traité, terminé';
    return (reminder.snoozed ? 'Reporté à ' : 'Rappel prévu à ') + reminder.alert_time;
  }

  // --- Son (produit par le navigateur, sans fichier) ----------------------------------------------------------------

  var audio = null;

  function prepareAudio() {
    var Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return null;
    try {
      if (!audio) audio = new Context();
      if (audio.state === 'suspended' && audio.resume) audio.resume();
    } catch (error) {
      audio = null;
    }
    return audio;
  }

  function beep(context, start, frequency) {
    var oscillator = context.createOscillator();
    var gain = context.createGain();
    oscillator.type = 'sine';
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.2, start + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.25);
    oscillator.connect(gain);
    gain.connect(context.destination);
    oscillator.start(start);
    oscillator.stop(start + 0.3);
  }

  function playSound() {
    // Tant que l'agent n'a ni cliqué ni tapé dans la page, le navigateur bloque le son : on n'insiste pas.
    if (!audio || audio.state !== 'running') return;
    try {
      var start = audio.currentTime + 0.02;
      beep(audio, start, 880);
      beep(audio, start + 0.3, 660);
    } catch (error) { /* son indisponible : le rappel s'affiche quand même */ }
  }

  // Premier clic ou première touche : le navigateur autorise alors le son pour cette page.
  function unlockAudio() {
    prepareAudio();
    document.removeEventListener('pointerdown', unlockAudio, true);
    document.removeEventListener('keydown', unlockAudio, true);
  }
  document.addEventListener('pointerdown', unlockAudio, true);
  document.addEventListener('keydown', unlockAudio, true);

  var soundCheckbox = document.getElementById('id_reminder_sound');
  var testButton = document.getElementById('rappels-tester-son');
  if (testButton) {
    testButton.hidden = false;
    testButton.addEventListener('click', function () {
      if (prepareAudio()) window.setTimeout(playSound, 60);
    });
  }
  if (soundCheckbox) {
    soundCheckbox.addEventListener('change', function () {
      if (soundCheckbox.checked) prepareAudio();
    });
  }

  // --- Cloche : bouton et liste du jour -----------------------------------------------------------------------------

  var bell = document.createElement('button');
  bell.type = 'button';
  bell.className = bellLink.className;
  bell.id = bellLink.id;
  bell.setAttribute('aria-expanded', 'false');
  bell.setAttribute('aria-controls', 'rappels-liste');
  while (bellLink.firstChild) bell.appendChild(bellLink.firstChild);
  bellLink.parentNode.replaceChild(bell, bellLink);
  var badge = bell.querySelector('.reminder-badge');
  var bellCount = bell.querySelector('.reminder-bell-count');

  var panel = el('div', 'reminder-panel');
  panel.id = 'rappels-liste';
  panel.hidden = true;
  bell.parentNode.appendChild(panel);

  function openForm(reminder, label, className) {
    var form = el('form', 'inline-form');
    form.method = 'post';
    form.action = ACTION_URL;
    [['csrfmiddlewaretoken', CSRF], ['cle', reminder.key], ['action', 'ouvrir']].forEach(function (pair) {
      var input = document.createElement('input');
      input.type = 'hidden';
      input.name = pair[0];
      input.value = pair[1];
      form.appendChild(input);
    });
    var button = el('button', className, label);
    button.type = 'submit';
    button.appendChild(srOnly(' : ' + reminder.title));
    form.appendChild(button);
    form.addEventListener('submit', function () {
      reminder.done = true;
      if (channel) channel.postMessage('maj');
    });
    return form;
  }

  function renderPanel() {
    var at = now();
    panel.textContent = '';
    panel.appendChild(el('p', 'reminder-panel-title', 'Rappels d’aujourd’hui'));
    var today = reminders.filter(function (reminder) { return reminder.today || isPending(reminder, at); });
    if (!today.length) {
      panel.appendChild(el('p', 'reminder-panel-empty', 'Aucun rappel aujourd’hui.'));
    } else {
      var items = el('ul', 'reminder-panel-list');
      today.forEach(function (reminder) {
        var item = el('li', 'reminder-panel-item' + (isPending(reminder, at) ? ' is-pending' : '') +
          (reminder.done ? ' is-done' : ''));
        var text = el('div', 'reminder-panel-text');
        var title = el('p', 'reminder-panel-name');
        title.appendChild(el('strong', '', reminder.time));
        title.appendChild(document.createTextNode(' · ' + reminder.title));
        text.appendChild(title);
        text.appendChild(el('p', 'reminder-panel-state',
          stateText(reminder, at) + (reminder.teacher ? ' · ' + reminder.teacher : '')));
        item.appendChild(text);
        item.appendChild(openForm(reminder, 'Ouvrir', 'button secondary small-button'));
        items.appendChild(item);
      });
      panel.appendChild(items);
    }
    var foot = el('div', 'reminder-panel-foot');
    if (pendingList(at).length) {
      var show = el('button', 'button small-button', 'Afficher la fenêtre des rappels');
      show.type = 'button';
      show.addEventListener('click', function () {
        closePanel(false);
        focusWindow(bell);
      });
      foot.appendChild(show);
    }
    var page = el('a', 'reminder-panel-link', 'Voir la page « Mes rappels »');
    page.href = PAGE_URL;
    foot.appendChild(page);
    foot.appendChild(el('p', 'reminder-panel-hint', 'Raccourci : ' + SHORTCUT));
    panel.appendChild(foot);
  }

  function openPanel() {
    renderPanel();
    panel.hidden = false;
    bell.setAttribute('aria-expanded', 'true');
    // La liste et la fenêtre ne se superposent pas : la fenêtre se replie le temps que la liste est ouverte.
    applyFold();
  }

  function closePanel(restoreFocus) {
    if (panel.hidden) return;
    panel.hidden = true;
    bell.setAttribute('aria-expanded', 'false');
    applyFold();
    if (restoreFocus) bell.focus();
  }

  bell.addEventListener('click', function () {
    if (panel.hidden) {
      openPanel();
      load();
    } else {
      closePanel(false);
    }
  });
  document.addEventListener('click', function (event) {
    if (!panel.hidden && !panel.contains(event.target) && !bell.contains(event.target)) closePanel(false);
  });
  panel.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      closePanel(true);
    }
  });
  bell.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') closePanel(false);
  });

  // --- Fenêtre de rappel --------------------------------------------------------------------------------------------

  var head = win.querySelector('.reminder-window-head');
  list.id = 'rappels-fenetre-liste';
  // « Réduire » / « Afficher » : replie la fenêtre en une pastille (titre et boutons seulement), ou la déplie.
  var fold = el('button', 'reminder-window-fold');
  fold.type = 'button';
  fold.setAttribute('aria-controls', list.id);
  fold.setAttribute('aria-expanded', 'true');
  var foldWord = el('span', 'reminder-window-fold-word', 'Réduire');
  fold.appendChild(foldWord);
  head.appendChild(fold);
  var hide = el('button', 'reminder-window-close');
  hide.type = 'button';
  hide.appendChild(el('span', '', '×'));
  hide.firstChild.setAttribute('aria-hidden', 'true');
  hide.appendChild(srOnly('Masquer la fenêtre des rappels'));
  hide.title = 'Masquer (les rappels restent dans la cloche)';
  head.appendChild(hide);
  var errorLine = el('p', 'reminder-window-error');
  errorLine.setAttribute('role', 'status');
  win.appendChild(errorLine);

  hide.addEventListener('click', function () {
    var masked = {};
    pendingList(now()).forEach(function (reminder) { masked[signature(reminder)] = 1; });
    writeStore('sessionStorage', MASK_KEY, masked);
    closeWindow(true);
  });

  // Repliée par l'agent : gardée ainsi (dans l'onglet, d'une page à l'autre) tant qu'aucun nouveau rappel n'arrive.
  function remember(folded) {
    var store = {};
    if (folded) pendingList(now()).forEach(function (reminder) { store[signature(reminder)] = 1; });
    writeStore('sessionStorage', FOLD_KEY, store);
  }
  function foldedByAgent() {
    var store = readStore('sessionStorage', FOLD_KEY);
    var pending = pendingList(now());
    return pending.length > 0 && pending.every(function (reminder) { return store[signature(reminder)]; });
  }
  function setFolded(folded) {
    win.classList.toggle('is-folded', folded);
    list.hidden = folded;
    fold.setAttribute('aria-expanded', folded ? 'false' : 'true');
    foldWord.textContent = folded ? 'Afficher' : 'Réduire';
  }
  // Liste déroulante de la page ouverte (bouton data-fold-reminders, aria-expanded) : elle passerait sous la fenêtre.
  function pageMenuOpen() {
    return document.querySelector('[data-fold-reminders][aria-expanded="true"]') !== null;
  }
  // Repliée si l'agent l'a voulu, ou le temps que la liste de la cloche, ou une liste déroulante de la page, est
  // ouverte.
  function applyFold() {
    var byAgent = foldedByAgent();
    // Un nouveau rappel a déplié la fenêtre : le « Réduire » d'avant ne vaut plus (sinon, le nouveau rappel traité,
    // la fenêtre se replierait d'elle-même sur les anciens).
    if (!byAgent) remember(false);
    setFolded(!panel.hidden || pageMenuOpen() || byAgent);
  }
  document.addEventListener('menu-toggle', applyFold);

  // État au moment de l'appui (souris, doigt) : appuyer sur « Afficher » pendant qu'une liste déroulante de la page
  // est ouverte lui fait perdre le focus, elle se referme et la fenêtre se déplie AVANT le clic ; le clic doit
  // garder le sens de ce qui était affiché (« Afficher »), sinon il replierait aussitôt la fenêtre.
  var foldedAtPress = null;
  fold.addEventListener('pointerdown', function () {
    foldedAtPress = win.classList.contains('is-folded');
  });
  fold.addEventListener('click', function (event) {
    var folded = event.detail > 0 && foldedAtPress !== null ? foldedAtPress : win.classList.contains('is-folded');
    foldedAtPress = null;
    if (folded) {
      remember(false);
      closePanel(false);
      setFolded(false);
    } else {
      remember(true);
      setFolded(true);
    }
  });

  // Élément d'où l'on vient (lien, bouton de la page) quand le focus entre dans la fenêtre : Échap et « Masquer »
  // le lui rendent.
  win.addEventListener('focusin', function (event) {
    var from = event.relatedTarget;
    if (from && !win.contains(from) && !panel.contains(from) && from !== document.body) returnFocus = from;
  });

  win.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      if (!win.classList.contains('is-folded')) {
        remember(true);
        setFolded(true);
      }
      origin().focus();
    }
  });

  // Élément à qui rendre le focus : celui d'où l'on venait s'il est encore là et visible, sinon la cloche.
  function origin() {
    var target = returnFocus && document.contains(returnFocus) && returnFocus.getClientRects().length ? returnFocus : bell;
    returnFocus = null;
    return target;
  }

  function closeWindow(moveFocus) {
    var hadFocus = win.contains(document.activeElement);
    win.hidden = true;
    if (moveFocus || hadFocus) origin().focus();
  }

  function focusWindow(from) {
    var pending = pendingList(now());
    if (!pending.length) {
      openPanel();
      var first = panel.querySelector('button, a');
      if (first) first.focus();
      return;
    }
    writeStore('sessionStorage', MASK_KEY, {});
    remember(false);
    returnFocus = from || document.activeElement;
    renderWindow();
    win.hidden = false;
    closePanel(false);
    setFolded(false);
    var button = list.querySelector('button');
    if (button) button.focus();
  }

  function snoozeGroup(reminder) {
    var wrap = el('div', 'reminder-snooze');
    var toggle = el('button', 'button secondary small-button', 'Rappeler dans');
    toggle.type = 'button';
    toggle.setAttribute('aria-expanded', 'false');
    toggle.appendChild(srOnly(' (' + reminder.title + ')'));
    var choices = el('div', 'reminder-snooze-choices');
    choices.hidden = true;
    choices.setAttribute('role', 'group');
    choices.setAttribute('aria-label', 'Rappeler dans');
    SNOOZES.forEach(function (choice) {
      var button = el('button', 'button secondary small-button', choice[1]);
      button.type = 'button';
      button.addEventListener('click', function () {
        act(reminder, 'reporter', choice[0]);
      });
      choices.appendChild(button);
    });
    toggle.addEventListener('click', function () {
      var open = choices.hidden;
      choices.hidden = !open;
      toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (open) choices.querySelector('button').focus();
    });
    wrap.appendChild(toggle);
    wrap.appendChild(choices);
    return wrap;
  }

  var shownKeys = '';

  // Reconstruit la fenêtre si la liste a changé ; sinon met seulement à jour « dans 15 minutes » (le focus et un
  // choix « Rappeler dans » ouvert restent en place).
  function renderWindow() {
    var at = now();
    var pending = pendingList(at);
    var keys = pending.map(signature).join(' ');
    if (keys === shownKeys) {
      pending.forEach(function (reminder, index) {
        var when = list.children[index] && list.children[index].querySelector('.reminder-item-when');
        if (when) when.textContent = capital(delayText(reminder, at)) + (reminder.teacher ? ' · ' + reminder.teacher : '');
      });
      return;
    }
    shownKeys = keys;
    var focusedKey = null;
    if (win.contains(document.activeElement)) {
      var current = document.activeElement.closest('[data-key]');
      focusedKey = current ? current.getAttribute('data-key') : null;
    }
    countText.textContent = plural(pending.length, 'rappel');
    list.textContent = '';
    pending.forEach(function (reminder) {
      var item = el('li', 'reminder-item');
      item.setAttribute('data-key', reminder.key);
      var title = el('p', 'reminder-item-title');
      title.appendChild(el('strong', 'reminder-item-time', reminder.time));
      title.appendChild(document.createTextNode(' · ' + reminder.title));
      item.appendChild(title);
      item.appendChild(el('p', 'reminder-item-when',
        capital(delayText(reminder, at)) + (reminder.teacher ? ' · ' + reminder.teacher : '')));
      var actions = el('div', 'reminder-item-actions');
      actions.appendChild(openForm(reminder, 'Ouvrir', 'button small-button'));
      actions.appendChild(snoozeGroup(reminder));
      var dismiss = el('button', 'button secondary small-button', 'Ignorer');
      dismiss.type = 'button';
      dismiss.appendChild(srOnly(' : ' + reminder.title));
      dismiss.addEventListener('click', function () { act(reminder, 'ignorer'); });
      actions.appendChild(dismiss);
      item.appendChild(actions);
      list.appendChild(item);
    });
    if (focusedKey) {
      var again = list.querySelector('[data-key="' + focusedKey.replace(/[^\w@-]/g, '') + '"] button');
      if (again) again.focus();
    }
  }

  function focusAfterRemoval(index) {
    var items = list.querySelectorAll('.reminder-item');
    if (!items.length) {
      closeWindow(true);
      return;
    }
    var next = items[Math.min(index, items.length - 1)].querySelector('button');
    if (next) next.focus();
  }

  function act(reminder, action, minutes) {
    var hadFocus = win.contains(document.activeElement);
    var items = Array.prototype.slice.call(list.querySelectorAll('.reminder-item'));
    var index = 0;
    items.forEach(function (item, position) {
      if (item.getAttribute('data-key') === reminder.key) index = position;
    });
    // Tout de suite à l'écran ; le serveur confirme juste après.
    if (action === 'reporter') {
      reminder.alert_at = now() + minutes * 60000;
      var date = new Date(reminder.alert_at - offset);
      reminder.alert_time = ('0' + date.getHours()).slice(-2) + ':' + ('0' + date.getMinutes()).slice(-2);
      reminder.snoozed = true;
    } else {
      reminder.done = true;
    }
    refreshViews(true);
    if (hadFocus) focusAfterRemoval(index);
    var body = new window.URLSearchParams();
    body.append('cle', reminder.key);
    body.append('action', action);
    if (minutes) body.append('minutes', String(minutes));
    window.fetch(ACTION_URL, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'X-CSRFToken': CSRF },
      body: body
    }).then(function (response) {
      return response.json().then(function (data) { return { ok: response.ok, data: data }; });
    }).then(function (result) {
      errorLine.textContent = result.ok ? '' : (result.data.error || '');
      receive(result.data);
      if (channel) channel.postMessage('maj');
    }).catch(function () {
      errorLine.textContent = 'Votre choix n’a pas pu être enregistré. Réessayez dans un instant.';
      load();
    });
  }

  // --- Mise à jour de la page ---------------------------------------------------------------------------------------

  function announce(text) {
    live.textContent = '';
    window.setTimeout(function () { live.textContent = text; }, 120);
  }

  function refreshViews(dataChanged) {
    var at = now();
    var pending = pendingList(at);
    var count = pending.length;
    badge.textContent = String(count);
    badge.hidden = count === 0;
    bell.classList.toggle('has-pending', count > 0);
    bellCount.textContent = count ? ', ' + count + ' à traiter' : '';
    document.title = count ? '(' + count + ') Rappel – ' + baseTitle : baseTitle;
    if (!panel.hidden && dataChanged) {
      var hadFocus = panel.contains(document.activeElement);
      renderPanel();
      if (hadFocus) {
        var first = panel.querySelector('button, a');
        if (first) first.focus();
      }
    }
    if (!count) {
      if (!win.hidden) closeWindow(false);
      return;
    }
    // Nouvelles apparitions : annonce, son, et la fenêtre se rouvre même si elle a été masquée.
    var seen = readStore('localStorage', SEEN_KEY);
    var masked = readStore('sessionStorage', MASK_KEY);
    var fresh = pending.filter(function (reminder) { return !seen[signature(reminder)]; });
    var unmasked = pending.filter(function (reminder) { return !masked[signature(reminder)]; });
    if (unmasked.length) {
      renderWindow();
      win.hidden = false;
      applyFold();
    } else if (!win.hidden) {
      renderWindow();
      applyFold();
    }
    if (fresh.length) {
      var keep = {};
      Object.keys(seen).forEach(function (key) {
        if (seen[key] > at - 2 * 86400000) keep[key] = seen[key];
      });
      fresh.forEach(function (reminder) { keep[signature(reminder)] = at; });
      writeStore('localStorage', SEEN_KEY, keep);
      var first = fresh[0];
      var text = 'Rappel : ' + first.time + ', ' + first.title + ', ' + delayText(first, at) + '.';
      if (fresh.length > 1) text = plural(fresh.length, 'rappel') + '. ' + text;
      announce(text + ' ' + SHORTCUT + ' pour aller à la fenêtre des rappels.');
      if (soundOn) playSound();
    }
  }

  function receive(data) {
    if (!data || !Array.isArray(data.reminders)) return;
    if (typeof data.now === 'number') offset = data.now - Date.now();
    soundOn = data.sound === true;
    reminders = data.reminders;
    refreshViews(true);
  }

  function load() {
    if (stopped) return;
    window.fetch(DATA_URL, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'X-Resco-Automatique': '1' }
    }).then(function (response) {
      // Session terminée : la page de connexion répond à la place. Plus rien à demander depuis cette page.
      if (response.redirected || response.status === 401 || response.status === 403) {
        stopped = true;
        throw new Error('session');
      }
      if (!response.ok) throw new Error('rappels');
      return response.json();
    }).then(receive).catch(function () { /* nouvel essai au prochain passage */ });
  }

  document.addEventListener('keydown', function (event) {
    if (event.altKey && event.shiftKey && !event.ctrlKey && !event.metaKey && event.code === 'KeyR') {
      event.preventDefault();
      focusWindow(document.activeElement);
    }
  });
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) load();
  });
  if (channel) channel.onmessage = function () { load(); };

  load();
  window.setInterval(load, REFRESH);
  window.setInterval(function () { refreshViews(false); }, TICK);
})();
