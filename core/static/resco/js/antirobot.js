/* Vérification anti-robot invisible (preuve de travail au format ALTCHA).
 * Usage : <input type="hidden" name="antirobot" data-antirobot="/anti-robot/defi">
 * Le calcul démarre au chargement de la page et se termine pendant que la
 * famille remplit le formulaire. À l'envoi, on attend la fin si nécessaire.
 *
 * Un défi n'est valable que 20 minutes : si le formulaire est resté ouvert plus de 15 minutes, un nouveau défi
 * est demandé (au retour sur l'onglet, et au plus tard à l'envoi), pour que la famille n'ait jamais à
 * confirmer deux fois.
 *
 * Le calcul se fait par lots, avec une empreinte SHA-256 écrite ici (quelques lignes, aucune bibliothèque) :
 * appeler crypto.subtle pour chaque essai, avec une attente à chaque tour, prenait jusqu'à 25 secondes sur un
 * téléphone lent. Cette empreinte est comparée à celle du navigateur avant usage ; en cas de désaccord (ou sans
 * crypto.subtle, sur une adresse non chiffrée), le calcul passe par le navigateur, par lots également.
 */
(function () {
  'use strict';

  var REFRESH_AFTER_MS = 15 * 60 * 1000;  // le serveur accepte un défi 20 minutes : marge de 5 minutes
  var SLICE_MS = 12;                      // durée d'un lot de calcul avant de rendre la main à la page
  var SUBTLE_BATCH = 256;                 // empreintes demandées ensemble au navigateur (solution de repli)

  // --- Empreinte SHA-256 (norme FIPS 180-4) ---------------------------------------------------------
  var K = new Int32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
  ]);
  var W = new Int32Array(64);
  var H = new Int32Array(8);

  // Empreinte d'un texte ASCII (le sel et le nombre le sont toujours) ; résultat dans H (8 mots de 32 bits).
  function sha256Ascii(text) {
    var length = text.length;
    var blocks = ((length + 8) >> 6) + 1;
    var words = new Int32Array(blocks * 16);
    for (var i = 0; i < length; i++) {
      words[i >> 2] |= (text.charCodeAt(i) & 0xff) << (24 - (i & 3) * 8);
    }
    words[length >> 2] |= 0x80 << (24 - (length & 3) * 8);
    words[blocks * 16 - 1] = length * 8;
    H[0] = 0x6a09e667; H[1] = 0xbb67ae85; H[2] = 0x3c6ef372; H[3] = 0xa54ff53a;
    H[4] = 0x510e527f; H[5] = 0x9b05688c; H[6] = 0x1f83d9ab; H[7] = 0x5be0cd19;
    for (var block = 0; block < blocks; block++) {
      var t;
      for (t = 0; t < 16; t++) W[t] = words[block * 16 + t];
      for (t = 16; t < 64; t++) {
        var w15 = W[t - 15], w2 = W[t - 2];
        var s0 = ((w15 >>> 7) | (w15 << 25)) ^ ((w15 >>> 18) | (w15 << 14)) ^ (w15 >>> 3);
        var s1 = ((w2 >>> 17) | (w2 << 15)) ^ ((w2 >>> 19) | (w2 << 13)) ^ (w2 >>> 10);
        W[t] = (W[t - 16] + s0 + W[t - 7] + s1) | 0;
      }
      var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (t = 0; t < 64; t++) {
        var S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        var ch = (e & f) ^ (~e & g);
        var temp1 = (h + S1 + ch + K[t] + W[t]) | 0;
        var S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        var maj = (a & b) ^ (a & c) ^ (b & c);
        var temp2 = (S0 + maj) | 0;
        h = g; g = f; f = e; e = (d + temp1) | 0; d = c; c = b; b = a; a = (temp1 + temp2) | 0;
      }
      H[0] = (H[0] + a) | 0; H[1] = (H[1] + b) | 0; H[2] = (H[2] + c) | 0; H[3] = (H[3] + d) | 0;
      H[4] = (H[4] + e) | 0; H[5] = (H[5] + f) | 0; H[6] = (H[6] + g) | 0; H[7] = (H[7] + h) | 0;
    }
  }

  function wordsOf(hexText) {
    var words = new Int32Array(8);
    for (var i = 0; i < 8; i++) words[i] = parseInt(hexText.substr(i * 8, 8), 16) | 0;
    return words;
  }

  function sameAsH(words) {
    for (var i = 0; i < 8; i++) {
      if (H[i] !== words[i]) return false;
    }
    return true;
  }

  function hex(buffer) {
    return Array.prototype.map.call(new Uint8Array(buffer), function (b) {
      return ('0' + b.toString(16)).slice(-2);
    }).join('');
  }

  function hHex() {
    var out = '';
    for (var i = 0; i < 8; i++) out += ('0000000' + (H[i] >>> 0).toString(16)).slice(-8);
    return out;
  }

  function hasSubtle() {
    return !!(window.crypto && window.crypto.subtle && window.TextEncoder);
  }

  function isAscii(text) {
    return /^[\x00-\x7f]*$/.test(text);
  }

  // Vrai si l'empreinte écrite ici donne le même résultat que le navigateur (ou qu'une valeur connue).
  var selfCheck = null;
  function localHashIsSound(sample) {
    if (selfCheck) return selfCheck;
    sha256Ascii('abc');
    var known = hHex() === 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad';
    if (!known) {
      selfCheck = Promise.resolve(false);
    } else if (!hasSubtle()) {
      selfCheck = Promise.resolve(true);
    } else {
      selfCheck = crypto.subtle.digest('SHA-256', new TextEncoder().encode(sample)).then(function (digest) {
        sha256Ascii(sample);
        return hHex() === hex(digest);
      }, function () { return true; });
    }
    return selfCheck;
  }

  function payloadFor(challenge, n) {
    // Base64 du texte encodé en UTF-8 (comme le lit le serveur), même si le sel devait contenir un accent.
    return btoa(unescape(encodeURIComponent(JSON.stringify({
      algorithm: challenge.algorithm,
      challenge: challenge.challenge,
      number: n,
      salt: challenge.salt,
      signature: challenge.signature
    }))));
  }

  function nextTick() {
    return new Promise(function (resolve) { window.setTimeout(resolve, 0); });
  }

  // Calcul local par tranches de quelques millisecondes : la page reste fluide pendant la saisie.
  function solveLocally(challenge) {
    var target = wordsOf(challenge.challenge);
    var n = 0;
    function slice() {
      var stop = Date.now() + SLICE_MS;
      while (n <= challenge.maxnumber) {
        sha256Ascii(challenge.salt + n);
        if (sameAsH(target)) return payloadFor(challenge, n);
        n++;
        if ((n & 255) === 0 && Date.now() >= stop) return nextTick().then(slice);
      }
      throw new Error('Défi sans solution');
    }
    return Promise.resolve().then(slice);
  }

  // Solution de repli : empreintes du navigateur, demandées par lots (et non une à une, avec une attente à chaque tour).
  function solveWithSubtle(challenge) {
    var encoder = new TextEncoder();
    var n = 0;
    function batch() {
      if (n > challenge.maxnumber) throw new Error('Défi sans solution');
      var first = n;
      var last = Math.min(n + SUBTLE_BATCH - 1, challenge.maxnumber);
      var digests = [];
      for (var i = first; i <= last; i++) {
        digests.push(crypto.subtle.digest('SHA-256', encoder.encode(challenge.salt + i)));
      }
      n = last + 1;
      return Promise.all(digests).then(function (results) {
        for (var j = 0; j < results.length; j++) {
          if (hex(results[j]) === challenge.challenge) return payloadFor(challenge, first + j);
        }
        return batch();
      });
    }
    return Promise.resolve().then(batch);
  }

  function solve(challenge) {
    if (!isAscii(challenge.salt)) return solveWithSubtle(challenge);
    return localHashIsSound(challenge.salt + '0').then(function (sound) {
      if (sound) return solveLocally(challenge);
      if (hasSubtle()) return solveWithSubtle(challenge);
      throw new Error('Calcul impossible');
    });
  }

  function start(input) {
    var url = input.getAttribute('data-antirobot');
    input.value = '';
    input.rescoStartedAt = Date.now();
    var attempt = fetch(url, { credentials: 'same-origin', cache: 'no-store' })
      .then(function (response) {
        if (!response.ok) throw new Error('Défi indisponible');
        return response.json();
      })
      .then(solve)
      .then(function (payload) {
        // Un calcul plus récent a pu être lancé entre-temps : seul le dernier remplit le champ.
        if (input.resco === attempt) input.value = payload;
        return payload;
      });
    input.resco = attempt;
    return attempt;
  }

  function isStale(input) {
    return !input.rescoStartedAt || Date.now() - input.rescoStartedAt > REFRESH_AFTER_MS;
  }

  document.querySelectorAll('input[data-antirobot]').forEach(function (input) {
    start(input).catch(function () { /* réessayé à l'envoi */ });
    var form = input.form;
    if (!form) return;

    // Retour sur l'onglet après une longue pause : nouveau défi tout de suite, il sera prêt à l'envoi.
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible' && isStale(input)) {
        start(input).catch(function () { /* réessayé à l'envoi */ });
      }
    });

    form.addEventListener('submit', function (event) {
      var stale = isStale(input);
      if (input.value && !stale) return;
      event.preventDefault();
      var status = form.querySelector('[data-antirobot-status]');
      if (status) status.textContent = 'Vérification en cours, merci de patienter…';
      var pending = stale ? start(input) : (input.resco || start(input));
      pending.catch(function () { return start(input); }).then(function () {
        form.dataset.submitted = '';
        form.requestSubmit ? form.requestSubmit() : form.submit();
      }).catch(function () {
        if (status) status.textContent = 'La vérification a échoué. Rechargez la page puis réessayez.';
      });
    });
  });
})();
