/* Rendevo — comportements communs, sans dépendance.
 * Les pages fonctionnent sans JavaScript ; ce fichier ne fait qu'améliorer
 * le confort (confirmations, fermeture des messages, hauteur en iframe).
 */
(function () {
  'use strict';

  // Message affiché après une redirection (« Votre réservation est confirmée », « Le compte d'Inès Fabre est
  // créé ») : il reçoit le focus, pour qu'un lecteur d'écran le lise et qu'un utilisateur du clavier le voie. Sauf si la
  // page met déjà le focus ailleurs (résumé d'erreurs, champ choisi par la page) ou si elle est affichée dans le site
  // d'un partenaire (version intégrée : le focus ne doit pas quitter sa page).
  function focusFirstNotice() {
    var area = document.getElementById('notifications');
    var notice = area && area.querySelector('.toast');
    if (!notice || document.body.classList.contains('embedded')) return;
    if (document.querySelector('[data-focus-on-load], [autofocus]')) return;
    var active = document.activeElement;
    if (active && active !== document.body && active !== document.documentElement) return;
    notice.setAttribute('tabindex', '-1');
    notice.focus();
  }
  focusFirstNotice();

  // Menu « Mon compte » de l'espace agents (élément details, qui s'ouvre sans script) : un clic à côté ou la touche
  // Échap le referme, comme un menu habituel ; Échap rend le focus au bouton du menu.
  var accountMenu = document.querySelector('details.account-menu');
  if (accountMenu) {
    document.addEventListener('click', function (event) {
      if (accountMenu.open && !accountMenu.contains(event.target)) accountMenu.open = false;
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && accountMenu.open) {
        accountMenu.open = false;
        accountMenu.querySelector('summary').focus();
      }
    });
  }

  // Fermer un message d'information.
  document.addEventListener('click', function (event) {
    var button = event.target.closest('[data-action="dismiss-notice"]');
    if (button) {
      var toast = button.closest('.toast');
      if (toast) toast.remove();
    }
  });

  // Demander confirmation avant une action sensible : <form data-confirm="Texte">.
  document.addEventListener('submit', function (event) {
    if (event.defaultPrevented) return;
    var form = event.target;
    var message = form.getAttribute('data-confirm');
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    // Évite le double envoi d'un formulaire.
    if (form.dataset.submitted === '1') {
      event.preventDefault();
      return;
    }
    form.dataset.submitted = '1';
    window.setTimeout(function () { form.dataset.submitted = ''; }, 8000);
  });

  // Catégorie, couleur et rappel d'un élément de l'agenda : choisir une couleur coche « Donner une couleur propre à
  // cet élément », pour qu'elle soit bien gardée ; le changement est annoncé aux lecteurs d'écran. Sans script, il
  // suffit de cocher la case soi-même.
  Array.prototype.forEach.call(document.querySelectorAll('[data-look-fields]'), function (group) {
    var color = group.querySelector('input[name="color"]');
    var own = group.querySelector('input[type="checkbox"][name="own_color"]');
    var live = group.querySelector('[data-look-announce]');
    if (!color || !own) return;
    function check() {
      if (own.checked) return;
      own.checked = true;
      if (live) {
        live.textContent = '';
        window.setTimeout(function () {
          live.textContent = '«\u00a0Donner une couleur propre à cet élément\u00a0» est maintenant cochée.';
        }, 50);
      }
    }
    color.addEventListener('input', check);
    color.addEventListener('change', check);
  });
})();
