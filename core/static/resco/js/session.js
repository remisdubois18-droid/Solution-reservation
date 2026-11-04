/* Rendevo — avertissement avant la déconnexion pour inactivité (espace agents).
 *
 * Sans ce script, rien ne change : l'agent est déconnecté après le délai réglé par l'administrateur. Le script :
 * - prévient deux minutes avant (fenêtre « Votre session va bientôt expirer »), avec un bouton « Rester connecté(e) »
 *   qui prolonge la session ; il ne la prolonge JAMAIS de lui-même ;
 * - si la session expire quand même, garde la saisie en cours dans ce navigateur (sessionStorage, cet onglet
 *   seulement) et la remet dans le formulaire après la reconnexion, pour le même agent et la même page (et
 *   seulement après une NOUVELLE connexion : un envoi qui a réussi ne laisse rien derrière lui) ;
 * - consulte le temps restant sans le prolonger (en-tête « X-Resco-Automatique ») : une activité dans un autre
 *   onglet est ainsi prise en compte ;
 * - ne déclare la session expirée que si le serveur le dit (redirection vers la connexion, refus 401 ou 403). Une
 *   panne passagère (serveur qui redémarre, réseau du téléphone pas encore revenu) n'est pas une expiration : nouvel
 *   essai quelques secondes plus tard, sans rien perdre.
 * Données : <div id="session-timer">, posé par le gabarit commun de l'espace agents.
 */
(function () {
  'use strict';

  var timer = document.getElementById('session-timer');
  var DRAFT_KEY = 'resco-brouillon';
  var WARN_SECONDS = 120;
  var DRAFT_MAX_AGE = 3600 * 1000;
  // Serveur injoignable : nouvel essai après 10 secondes, puis de plus en plus espacés (une minute au plus).
  var RETRY_FIRST = 10 * 1000;
  var RETRY_MAX = 60 * 1000;
  // Champs jamais gardés : secrets, codes, jetons.
  var SKIPPED_NAMES = ['csrfmiddlewaretoken', 'code', 'code_recent', 'recovery_code', 'password',
    'old_password', 'new_password1', 'new_password2'];
  var SKIPPED_TYPES = ['hidden', 'password', 'file', 'submit', 'button', 'reset', 'image'];

  // --- Brouillons (sessionStorage peut être indisponible : navigation privée, réglages) ---------------------------

  function store() {
    try {
      return window.sessionStorage;
    } catch (error) {
      return null;
    }
  }

  function readDraft() {
    var storage = store();
    if (!storage) return null;
    try {
      return JSON.parse(storage.getItem(DRAFT_KEY) || 'null');
    } catch (error) {
      return null;
    }
  }

  function clearDraft() {
    var storage = store();
    if (!storage) return;
    try {
      storage.removeItem(DRAFT_KEY);
    } catch (error) { /* rien à faire */ }
  }

  function keptField(element) {
    if (!element.name || element.disabled) return false;
    if (SKIPPED_TYPES.indexOf((element.type || '').toLowerCase()) !== -1) return false;
    return SKIPPED_NAMES.indexOf(element.name) === -1;
  }

  function modified(element) {
    if (element.type === 'checkbox' || element.type === 'radio') return element.checked !== element.defaultChecked;
    if (element.tagName === 'SELECT') {
      return Array.prototype.some.call(element.options, function (option) {
        return option.selected !== option.defaultSelected;
      });
    }
    return element.value !== element.defaultValue;
  }

  function postForms() {
    return Array.prototype.filter.call(document.querySelectorAll('main form'), function (form) {
      return (form.getAttribute('method') || '').toLowerCase() === 'post';
    });
  }

  // `manual` : brouillon gardé par le bouton « Me reconnecter » (rien n'a été envoyé au serveur).
  function saveDrafts(userId, loginAt, manual) {
    var saved = [];
    postForms().forEach(function (form, index) {
      var fields = [];
      var changed = false;
      Array.prototype.forEach.call(form.elements, function (element) {
        if (!keptField(element)) return;
        if (modified(element)) changed = true;
        if (element.type === 'checkbox' || element.type === 'radio') {
          fields.push({ n: element.name, v: element.value, c: element.checked });
        } else if (element.tagName === 'SELECT') {
          fields.push({
            n: element.name,
            s: Array.prototype.filter.call(element.options, function (option) { return option.selected; })
              .map(function (option) { return option.value; })
          });
        } else {
          fields.push({ n: element.name, v: element.value });
        }
      });
      if (changed) saved.push({ index: index, action: form.getAttribute('action') || '', fields: fields });
    });
    var storage = store();
    if (!saved.length || !storage) return;
    try {
      storage.setItem(DRAFT_KEY, JSON.stringify({
        path: window.location.pathname, user: userId, login: loginAt, at: Date.now(), manual: !!manual, forms: saved
      }));
    } catch (error) { /* stockage plein ou refusé : la saisie ne pourra pas être remise */ }
  }

  function announce(text) {
    var area = document.getElementById('notifications');
    if (!area) return;
    var toast = document.createElement('div');
    toast.className = 'toast info';
    toast.setAttribute('role', 'status');
    var span = document.createElement('span');
    span.className = 'toast-text';
    span.textContent = text;
    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'icon-button';
    close.setAttribute('data-action', 'dismiss-notice');
    close.setAttribute('aria-label', 'Fermer ce message');
    close.textContent = '×';
    toast.appendChild(span);
    toast.appendChild(close);
    area.appendChild(toast);
  }

  function restoreDrafts(userId, loginAt) {
    var draft = readDraft();
    if (!draft) return;
    if (String(draft.user) !== String(userId) || !draft.at || Date.now() - draft.at > DRAFT_MAX_AGE) {
      clearDraft();  // saisie d'un autre agent (poste partagé) ou trop ancienne : jamais remise
      return;
    }
    if (String(draft.login) === String(loginAt) && !draft.manual) {
      clearDraft();  // même session : l'envoi a abouti (la session n'avait pas expiré), rien à remettre
      return;
    }
    // Brouillon de « Me reconnecter » dans la même session (elle n'avait pas expiré) : rien n'a été envoyé, il est
    // remis comme après une reconnexion.
    if (draft.path !== window.location.pathname) return;  // gardée jusqu'au retour sur la bonne page
    var forms = postForms();
    var restored = false;
    (draft.forms || []).forEach(function (saved) {
      var form = forms[saved.index];
      if (!form || (form.getAttribute('action') || '') !== saved.action) return;
      (saved.fields || []).forEach(function (field) {
        var elements = Array.prototype.filter.call(form.elements, function (element) {
          return element.name === field.n && keptField(element);
        });
        elements.forEach(function (element) {
          if (element.type === 'checkbox' || element.type === 'radio') {
            if (element.value === field.v) element.checked = !!field.c;
          } else if (element.tagName === 'SELECT' && field.s) {
            Array.prototype.forEach.call(element.options, function (option) {
              option.selected = field.s.indexOf(option.value) !== -1;
            });
          } else if (typeof field.v === 'string') {
            element.value = field.v;
          } else {
            return;
          }
          element.dispatchEvent(new Event('input', { bubbles: true }));
          element.dispatchEvent(new Event('change', { bubbles: true }));
          restored = true;
        });
      });
    });
    clearDraft();
    if (restored) {
      announce('Votre saisie, gardée lors de la déconnexion, a été remise dans le formulaire. Vérifiez-la, puis enregistrez.');
    }
  }

  // Déconnexion volontaire (bouton de l'en-tête) : rien n'est gardé.
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (form && form.closest && form.closest('.site-header')) clearDraft();
  }, true);

  if (!timer) return;
  var userId = timer.getAttribute('data-user');
  var loginAt = timer.getAttribute('data-login-at');
  restoreDrafts(userId, loginAt);

  var statusUrl = timer.getAttribute('data-status-url');
  var extendUrl = timer.getAttribute('data-extend-url');
  var loginUrl = timer.getAttribute('data-login-url');
  var csrf = timer.getAttribute('data-csrf');
  var deadline = 0;  // heure (Date.now) de la fin de la session, d'après le dernier état connu
  var checkTimer = null;
  var endTimer = null;
  var dialog = null;
  var dialogNote = null;
  var expired = false;
  var retryDelay = 0;  // délai du prochain essai quand le serveur ne répond pas (0 : dernier essai réussi)
  var extending = false;

  function clockText(time) {
    try {
      return new Date(time).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Paris' });
    } catch (error) {
      return new Date(time).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    }
  }

  function schedule(idleLeft, maxLeft) {
    var left = Math.min(idleLeft, maxLeft);
    deadline = Date.now() + left * 1000;
    window.clearTimeout(checkTimer);
    checkTimer = window.setTimeout(check, Math.max(0, (left - WARN_SECONDS) * 1000));
  }

  function failure(kind) {
    var error = new Error(kind);
    error.kind = kind;
    return error;
  }

  // Réponse du serveur → données, ou erreur de type :
  // - « expired » : redirection vers la connexion (session terminée), ou refus 401 ;
  // - « denied » : refus 403 (pour la prolongation, souvent un jeton de sécurité périmé : l'état réel décide) ;
  // - « unavailable » : réseau coupé, serveur qui redémarre (502, 503…), réponse illisible. Rien n'est conclu.
  function request(url, options) {
    var settings = {
      credentials: 'same-origin',
      redirect: 'manual',
      cache: 'no-store',
      headers: { 'X-Requested-With': 'fetch' }
    };
    Object.keys(options || {}).forEach(function (key) { settings[key] = options[key]; });
    return window.fetch(url, settings).then(function (response) {
      if (response.type === 'opaqueredirect' || response.status === 401) throw failure('expired');
      if (response.status === 403) throw failure('denied');
      if (!response.ok) throw failure('unavailable');
      return response.json().catch(function () { throw failure('unavailable'); });
    }, function () {
      throw failure('unavailable');
    });
  }

  function setNote(text) {
    if (!dialogNote) return;
    dialogNote.textContent = text;
    dialogNote.hidden = !text;
  }

  // Le serveur ne répond pas : la session n'est PAS déclarée expirée (elle vit sans doute encore). Nouvel essai plus
  // tard ; une fenêtre déjà ouverte reste affichée, avec un mot d'explication.
  function retryLater() {
    retryDelay = retryDelay ? Math.min(retryDelay * 2, RETRY_MAX) : RETRY_FIRST;
    window.clearTimeout(checkTimer);
    window.clearTimeout(endTimer);
    checkTimer = window.setTimeout(check, retryDelay);
    if (dialog && !expired) {
      setNote('Le serveur ne répond pas pour le moment (connexion à Internet coupée, ou mise à jour en cours). ' +
        'Nouvel essai automatique dans quelques secondes. Ce que vous saisissez reste sur cette page.');
    }
  }

  function check() {
    request(statusUrl, { headers: { 'X-Requested-With': 'fetch', 'X-Resco-Automatique': '1' } })
      .then(function (state) {
        retryDelay = 0;
        setNote('');
        if (!state.controlled) return;
        var left = Math.min(state.idle_left, state.max_left);
        if (left <= 0) {
          showExpired();
        } else if (left > WARN_SECONDS + 5) {
          closeDialog();
          schedule(state.idle_left, state.max_left);  // activité dans un autre onglet : rien à dire
        } else {
          deadline = Date.now() + left * 1000;
          showWarning(state.max_left <= state.idle_left);
        }
      })
      .catch(function (error) {
        if (error && (error.kind === 'expired' || error.kind === 'denied')) {
          showExpired();
        } else {
          retryLater();
        }
      });
  }

  // Le réseau revient (téléphone sorti de veille, Wi-Fi retrouvé) : nouvel essai sans attendre.
  window.addEventListener('online', function () {
    if (retryDelay && !expired) {
      window.clearTimeout(checkTimer);
      check();
    }
  });

  function removeDialog() {
    if (!dialog) return;
    if (dialog.open && dialog.close) dialog.close();
    dialog.remove();
    dialog = null;
    dialogNote = null;
  }

  function closeDialog() {
    window.clearTimeout(endTimer);
    removeDialog();
  }

  function openDialog(title, text, buttonLabel, onButton) {
    closeDialog();
    dialog = document.createElement('dialog');
    dialog.className = 'session-dialog';
    dialog.setAttribute('role', 'alertdialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'session-dialog-title');
    dialog.setAttribute('aria-describedby', 'session-dialog-text');
    var heading = document.createElement('h2');
    heading.id = 'session-dialog-title';
    heading.textContent = title;
    var paragraph = document.createElement('p');
    paragraph.id = 'session-dialog-text';
    paragraph.textContent = text;
    // Mot d'explication quand le serveur ne répond pas (annoncé par les lecteurs d'écran).
    var note = document.createElement('p');
    note.className = 'session-dialog-note';
    note.setAttribute('role', 'status');
    note.hidden = true;
    var row = document.createElement('div');
    row.className = 'button-row';
    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'button';
    button.textContent = buttonLabel;
    button.addEventListener('click', onButton);
    row.appendChild(button);
    dialog.appendChild(heading);
    dialog.appendChild(paragraph);
    dialog.appendChild(note);
    dialog.appendChild(row);
    dialogNote = note;
    // Échap : même effet que le bouton (l'agent a réagi).
    dialog.addEventListener('cancel', function (event) {
      event.preventDefault();
      onButton();
    });
    document.body.appendChild(dialog);
    if (typeof dialog.showModal === 'function') {
      dialog.showModal();
    } else {
      dialog.setAttribute('open', '');
    }
    button.focus();
  }

  function showWarning(maximumReached) {
    if (maximumReached) {
      openDialog(
        'Votre session se termine bientôt',
        'Pour protéger les données des élèves, une session dure 8 heures au plus : elle se termine à ' +
          clockText(deadline) + '. Enregistrez dès maintenant ce que vous êtes en train de saisir, puis reconnectez-vous.',
        'J\'ai compris',
        removeDialog  // la fin de session reste surveillée : la fenêtre « session expirée » viendra à l'heure dite
      );
    } else {
      openDialog(
        'Votre session va bientôt expirer',
        'Sans action de votre part, vous serez déconnecté(e) à ' + clockText(deadline) +
          ', pour protéger les données des élèves. Ce que vous êtes en train de saisir serait perdu.',
        'Rester connecté(e)',
        extend
      );
    }
    window.clearTimeout(endTimer);
    endTimer = window.setTimeout(check, Math.max(1000, deadline - Date.now() + 1000));
  }

  function extend() {
    if (extending) return;  // double clic : une seule demande
    extending = true;
    request(extendUrl, { method: 'POST', headers: { 'X-Requested-With': 'fetch', 'X-CSRFToken': csrf } })
      .then(function (state) {
        extending = false;
        retryDelay = 0;
        closeDialog();
        if (state.controlled) schedule(state.idle_left, state.max_left);
      })
      .catch(function (error) {
        extending = false;
        if (error && error.kind === 'expired') {
          showExpired();
        } else if (error && error.kind === 'denied') {
          check();  // jeton périmé (reconnexion dans un autre onglet…) : l'état réel de la session décide
        } else {
          // La fenêtre reste ouverte : l'agent peut réessayer. La session n'est jamais prolongée sans son clic.
          setNote('Le serveur n\'a pas répondu : votre session n\'est pas encore prolongée. Vérifiez votre ' +
            'connexion à Internet, puis cliquez de nouveau sur « Rester connecté(e) ».');
        }
      });
  }

  function reconnect() {
    saveDrafts(userId, loginAt, true);
    window.location.href = loginUrl + '?suite=' + encodeURIComponent(window.location.pathname);
  }

  function showExpired() {
    expired = true;
    retryDelay = 0;
    window.clearTimeout(checkTimer);
    window.clearTimeout(endTimer);
    openDialog(
      'Votre session a expiré',
      'Pour protéger les données des élèves, vous avez été déconnecté(e). Ce que vous aviez saisi sur cette page est ' +
        'gardé dans ce navigateur : reconnectez-vous, il sera remis dans le formulaire.',
      'Me reconnecter',
      reconnect
    );
  }

  // Envoi d'un formulaire après l'expiration (ordinateur en veille, fenêtre ignorée) : la saisie est gardée avant que
  // le serveur ne renvoie vers la connexion ; elle reviendra sur cette page après la reconnexion.
  document.addEventListener('submit', function () {
    if (expired || (deadline && Date.now() >= deadline)) saveDrafts(userId, loginAt);
  }, true);

  schedule(Number(timer.getAttribute('data-idle-left')), Number(timer.getAttribute('data-max-left')));
})();
