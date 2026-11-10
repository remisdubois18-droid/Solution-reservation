/* Rendevo — rappels de l'agenda.
 *
 * Quand l'agenda est ouvert, une alerte s'affiche en haut de la page à l'heure du rappel choisi pour un élément
 * (5 minutes, 15 minutes, 1 heure ou 1 jour avant son début). Les rappels de l'agent sont relus toutes les cinq
 * minutes ; l'heure du serveur corrige une horloge du poste mal réglée. Une alerte fermée (« J'ai vu ») ne revient
 * pas sur ce poste pour cet agent (un collègue qui ouvre ensuite sa session sur le même poste a les siennes). Le titre de l'onglet signale une alerte en attente. Rien ne part ailleurs : ni e-mail, ni
 * notification sur un téléphone. Sans script, aucun rappel ne s'affiche (l'agenda reste utilisable).
 */
(function () {
  'use strict';
  var zone = document.getElementById('rappels');
  if (!zone || !window.fetch) return;
  var url = zone.getAttribute('data-reminders-url');
  // Un poste peut servir à plusieurs agents l'un après l'autre : les alertes fermées sont gardées par compte.
  var STORE = 'rendevo-rappels-vus-' + (zone.getAttribute('data-user') || '');
  var REFRESH = 5 * 60 * 1000;
  var TICK = 20 * 1000;
  var offset = 0; // heure du serveur moins heure du poste
  var reminders = [];
  var shown = {};
  var baseTitle = document.title;

  function readSeen() {
    try {
      var value = JSON.parse(window.localStorage.getItem(STORE) || '{}');
      return value && typeof value === 'object' ? value : {};
    } catch (error) {
      return {};
    }
  }

  function remember(key, until) {
    try {
      var seen = readSeen();
      var now = Date.now();
      Object.keys(seen).forEach(function (old) {
        if (seen[old] < now) delete seen[old];
      });
      seen[key] = until;
      window.localStorage.setItem(STORE, JSON.stringify(seen));
    } catch (error) {
      /* stockage indisponible (navigation privée) : l'alerte fermée reste fermée jusqu'au rechargement */
    }
  }

  function updateTitle() {
    var count = zone.querySelectorAll('.reminder-alert').length;
    document.title = count ? '(' + count + ') Rappel · ' + baseTitle : baseTitle;
  }

  function delayText(startsAt, now) {
    var minutes = Math.round((startsAt - now) / 60000);
    if (minutes <= 0) return 'maintenant';
    if (minutes < 60) return 'dans ' + minutes + ' minute' + (minutes > 1 ? 's' : '');
    var hours = Math.round(minutes / 60);
    if (hours < 24) return 'dans ' + hours + ' heure' + (hours > 1 ? 's' : '');
    return 'dans 1 jour';
  }

  function show(reminder, now) {
    shown[reminder.key] = true;
    var box = document.createElement('div');
    box.className = 'reminder-alert';
    box.setAttribute('role', 'alert');
    var text = document.createElement('p');
    text.textContent = reminder.text + ' Début ' + delayText(reminder.starts_at, now) + '.';
    var link = document.createElement('a');
    link.className = 'button secondary small-button';
    link.href = reminder.url;
    link.textContent = 'Voir';
    var close = document.createElement('button');
    close.type = 'button';
    close.className = 'button small-button';
    close.textContent = 'J’ai vu';
    close.addEventListener('click', function () {
      remember(reminder.key, reminder.starts_at + 24 * 3600 * 1000);
      box.parentNode.removeChild(box);
      updateTitle();
      var next = zone.querySelector('.reminder-alert button');
      if (next) {
        next.focus();
      } else {
        var heading = document.querySelector('h1');
        if (heading) {
          heading.setAttribute('tabindex', '-1');
          heading.focus();
        }
      }
    });
    box.appendChild(text);
    box.appendChild(link);
    box.appendChild(close);
    zone.appendChild(box);
    updateTitle();
  }

  function check() {
    var now = Date.now() + offset;
    var seen = readSeen();
    reminders.forEach(function (reminder) {
      if (shown[reminder.key] || seen[reminder.key]) return;
      if (reminder.alert_at <= now && now < reminder.starts_at) show(reminder, now);
    });
  }

  function load() {
    window.fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (response) {
        if (!response.ok) throw new Error('rappels');
        return response.json();
      })
      .then(function (data) {
        if (typeof data.now === 'number') offset = data.now - Date.now();
        reminders = Array.isArray(data.reminders) ? data.reminders : [];
        check();
      })
      .catch(function () {
        /* session terminée ou réseau coupé : on réessaie au prochain passage */
      });
  }

  load();
  window.setInterval(load, REFRESH);
  window.setInterval(check, TICK);
})();
