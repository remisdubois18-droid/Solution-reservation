/* Vérification anti-robot invisible (preuve de travail au format ALTCHA).
 * Usage : <input type="hidden" name="antirobot" data-antirobot="/anti-robot/defi">
 * Le calcul démarre au chargement de la page et se termine pendant que la
 * famille remplit le formulaire. À l'envoi, on attend la fin si nécessaire.
 */
(function () {
  'use strict';

  function hex(buffer) {
    return Array.prototype.map.call(new Uint8Array(buffer), function (b) {
      return ('0' + b.toString(16)).slice(-2);
    }).join('');
  }

  async function solve(challenge) {
    var encoder = new TextEncoder();
    for (var n = 0; n <= challenge.maxnumber; n++) {
      var digest = await crypto.subtle.digest('SHA-256', encoder.encode(challenge.salt + n));
      if (hex(digest) === challenge.challenge) {
        return btoa(JSON.stringify({
          algorithm: challenge.algorithm,
          challenge: challenge.challenge,
          number: n,
          salt: challenge.salt,
          signature: challenge.signature
        }));
      }
    }
    throw new Error('Défi sans solution');
  }

  function start(input) {
    var url = input.getAttribute('data-antirobot');
    input.resco = fetch(url, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('Défi indisponible');
        return response.json();
      })
      .then(solve)
      .then(function (payload) { input.value = payload; return payload; });
    return input.resco;
  }

  document.querySelectorAll('input[data-antirobot]').forEach(function (input) {
    start(input).catch(function () { /* réessayé à l'envoi */ });
    var form = input.form;
    if (!form) return;
    form.addEventListener('submit', function (event) {
      if (input.value) return;
      event.preventDefault();
      var status = form.querySelector('[data-antirobot-status]');
      if (status) status.textContent = 'Vérification en cours, merci de patienter…';
      (input.resco || start(input)).catch(function () { return start(input); }).then(function () {
        form.dataset.submitted = '';
        form.requestSubmit ? form.requestSubmit() : form.submit();
      }).catch(function () {
        if (status) status.textContent = 'La vérification a échoué. Rechargez la page puis réessayez.';
      });
    });
  });
})();
