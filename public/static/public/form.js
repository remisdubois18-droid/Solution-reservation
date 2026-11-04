/* Parcours public : amélioration facultative du formulaire.
 * Les pages fonctionnent sans ce fichier. Il :
 * - amène le focus clavier (et donc la lecture par un lecteur d'écran) sur le message d'erreur ou le résumé des
 *   erreurs, pour que la famille le voie en premier ;
 * - garde la saisie de la famille quand elle change de créneau (« Changer de créneau », retour aux disponibilités) :
 *   le formulaire du nouveau créneau est prérempli. La saisie reste dans l'onglet (sessionStorage) 10 minutes au
 *   plus après la dernière frappe : passé ce délai, elle est effacée à la page suivante (sur un ordinateur partagé,
 *   la personne suivante ne la retrouve pas). Elle est aussi effacée dès que la réservation est enregistrée ;
 * - préremplit l'adresse e-mail et le téléphone après « Réserver pour un autre élève » ;
 * - propose en un clic l'adresse sans doute voulue quand le domaine ressemble à une faute de frappe.
 */
(function () {
  'use strict';

  var KEY = 'rendevo-saisie';
  var MAX_AGE_MS = 10 * 60 * 1000;
  var FIELDS = ['student_last_name', 'student_first_name', 'email', 'instrument', 'class_name', 'phone'];

  function read() {
    try {
      var saved = JSON.parse(window.sessionStorage.getItem(KEY) || 'null');
      if (!saved || typeof saved !== 'object' || !(Date.now() - saved.at <= MAX_AGE_MS)) {
        forget();  // saisie trop ancienne ou illisible : effacée, pas seulement ignorée
        return null;
      }
      return saved.fields || null;
    } catch (error) {
      forget();
      return null;  // stockage refusé (navigation privée, iframe d'un autre site…) : rien à reprendre
    }
  }

  function write(fields) {
    try {
      window.sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), fields: fields }));
    } catch (error) { /* stockage refusé : le formulaire marche comme avant */ }
  }

  function forget() {
    try { window.sessionStorage.removeItem(KEY); } catch (error) { /* rien à faire */ }
  }

  function canTake(element, value) {
    if (element.tagName !== 'SELECT') return true;
    return Array.prototype.some.call(element.options, function (option) { return option.value === value; });
  }

  // Toute page du parcours : une saisie trop ancienne est effacée, même sans formulaire sur la page.
  var saved = read();

  // Formulaire de l'élève : reprise de la saisie, puis mémorisation à chaque changement.
  var form = document.querySelector('form input[name="jeton"]');
  form = form && form.form;
  if (form && form.elements.student_last_name) {
    if (saved) {
      FIELDS.forEach(function (name) {
        var element = form.elements[name];
        var value = saved[name];
        if (!element || typeof value !== 'string' || !value || element.value) return;
        if (canTake(element, value)) element.value = value;
      });
    }
    var remember = function () {
      var fields = {};
      FIELDS.forEach(function (name) {
        var element = form.elements[name];
        if (element) fields[name] = element.value;
      });
      write(fields);
    };
    form.addEventListener('input', remember);
    form.addEventListener('change', remember);
  }

  // Réservation enregistrée : la saisie est effacée. « Réserver pour un autre élève » ne reprend que les
  // coordonnées ; « Réserver de nouveau » (délai de confirmation dépassé) reprend toute la saisie.
  var PREFILL = {
    email: 'data-prefill-email', phone: 'data-prefill-phone', student_last_name: 'data-prefill-last-name',
    student_first_name: 'data-prefill-first-name', instrument: 'data-prefill-instrument', class_name: 'data-prefill-class'
  };
  var done = document.querySelector('[data-booking-done]');
  if (done) {
    forget();
    document.querySelectorAll('a[data-prefill-email]').forEach(function (link) {
      link.addEventListener('click', function () {
        var fields = {};
        Object.keys(PREFILL).forEach(function (name) {
          if (link.hasAttribute(PREFILL[name])) fields[name] = link.getAttribute(PREFILL[name]);
        });
        write(fields);
      });
    });
  }

  // Adresse qui ressemble à une faute de frappe : bouton « Utiliser … » (caché sans ce script).
  document.querySelectorAll('[data-email-suggestion]').forEach(function (button) {
    var input = document.getElementById(button.getAttribute('data-email-target'));
    if (!input) return;
    button.hidden = false;
    button.addEventListener('click', function () {
      input.value = button.getAttribute('data-email-suggestion');
      input.dispatchEvent(new Event('input', { bubbles: true }));
      button.hidden = true;
      input.focus();
    });
  });

  var target = document.querySelector('[data-focus-on-load]');
  if (target) {
    target.focus();
  }
  // Bande des jours qui défile de côté (très petits écrans) : le jour choisi est amené à l'écran, sans faire défiler
  // la page.
  var strip = document.querySelector('.week-strip');
  var chosen = strip && strip.querySelector('.selected');
  if (chosen && strip.scrollWidth > strip.clientWidth) {
    strip.scrollLeft = chosen.offsetLeft - strip.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2;
  }
})();
