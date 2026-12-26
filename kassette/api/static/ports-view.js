/* ports-view.js — composant commun de la section « Ports » (v2, 2026-12-26), identique dans toutes les applis.
 * Copie identique du composant Ports commun (recopiée depuis sa référence, jamais modifiée sur place).
 *
 * Usage : PortsView.render(element, donnees, 'fr'|'en', 'auto'|'light'|'dark')
 *   donnees = sortie de ports_schema.module_ui() (ports-data.js / ports-data.json généré par tools/docs/schema-ports.py).
 * Rendu : onglets par mode de déploiement (si plusieurs), schéma SVG (le schéma porte les ports), légende courte,
 * tableau 3 colonnes Source → Destination | Port | Protocole avec badge « optionnel », bouton Copier.
 * Thème : 'auto' suit prefers-color-scheme ; l'appli passe 'light'/'dark' si elle a son propre sélecteur.
 * CSS : fourni par les données (data.css, injecté une fois) ou, en CSP stricte, par la feuille ports.css générée
 * à côté (ports_schema.generer(..., ui_css=...)) que l'appli charge elle-même.
 * Aucune dépendance, aucune ressource externe (réseaux isolés). */
(function (racine) {
  'use strict';
  var STYLE_ID = 'psv-style';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function copier(texte, bouton, ok) {
    var fini = function () {
      var avant = bouton.textContent; bouton.textContent = ok;
      setTimeout(function () { bouton.textContent = avant; }, 1500);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texte).then(fini, function () { secours(); });
    } else { secours(); }
    function secours() {
      var t = document.createElement('textarea'); t.value = texte; t.setAttribute('readonly', '');
      t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
      try { document.execCommand('copy'); fini(); } finally { document.body.removeChild(t); }
    }
  }

  function render(el, data, lang, theme) {
    var L = data[lang] || data.fr, t = L.txt;
    // data.css absent = feuille de style séparée (ports.css, CSP style-src 'self') déjà chargée par l'appli.
    if (data.css && !document.getElementById(STYLE_ID)) {
      var st = document.createElement('style'); st.id = STYLE_ID; st.textContent = data.css;
      document.head.appendChild(st);
    }
    el.classList.add('psv');
    el.classList.remove('psv-auto', 'psv-light', 'psv-dark');
    el.classList.add('psv-' + (theme || 'auto'));
    var h = [];
    if (L.intro) h.push('<p class="psv-intro">' + esc(L.intro) + '</p>');
    if (L.schemas.length > 1) {
      h.push('<div class="psv-tabs" role="tablist">');
      L.schemas.forEach(function (s, i) {
        h.push('<button type="button" class="psv-tab" role="tab" data-i="' + i + '" aria-selected="' + (i === 0) +
               '">' + esc(s.titre) + '</button>');
      });
      h.push('</div>');
    }
    h.push('<p class="psv-desc"></p><div class="psv-canvas"></div>');
    h.push('<div class="psv-leg"><span><i></i>' + esc(t.leg_tcp) + '</span><span><i class="u"></i>' + esc(t.leg_udp) +
           '</span><span><i class="a"></i>' + esc(t.leg_autre) + '</span><span>→ ' + esc(t.leg_sens) +
           '</span><span><b>443/TCP</b>' + esc(t.leg_opt.replace(/^[^:]*:\s*/, '')) + '</span></div>');
    h.push('<div class="psv-head"><h3>' + esc(t.tableau) + '</h3><button type="button" class="psv-copy">' +
           esc(t.copier) + '</button></div><div class="psv-tw"><table><thead><tr><th>' + esc(t.flux) + '</th><th class="psv-c">' +
           esc(t.port) + '</th><th class="psv-c">' + esc(t.proto) + '</th></tr></thead><tbody>');
    L.lignes.forEach(function (r) {
      h.push('<tr><td>' + esc(r.de) + '<span class="psv-ar">→</span>' + esc(r.vers) +
             (r.opt ? '<span class="psv-opt">' + esc(t.option) + '</span>' : '') +
             (r.note ? '<span class="psv-note">' + esc(r.note) + '</span>' : '') +
             '</td><td class="psv-n">' + esc(r.port) + '</td><td>' + esc(r.proto) + '</td></tr>');
    });
    h.push('</tbody></table></div>');
    if (L.notes && L.notes.length) {
      h.push('<ul class="psv-notes">' + L.notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('') + '</ul>');
    }
    h.push('<p class="psv-marques">' + esc(t.marques) + '</p>');
    el.innerHTML = h.join('');
    var desc = el.querySelector('.psv-desc'), toile = el.querySelector('.psv-canvas');
    function montrer(i) {
      var s = L.schemas[i];
      desc.textContent = s.desc || ''; desc.style.display = s.desc ? '' : 'none';
      toile.innerHTML = s.svg; // SVG généré au build par ports_schema.py (texte échappé), aucune donnée utilisateur
      toile.setAttribute('aria-label', s.titre);
      el.querySelectorAll('.psv-tab').forEach(function (b) { b.setAttribute('aria-selected', String(+b.dataset.i === i)); });
    }
    el.querySelectorAll('.psv-tab').forEach(function (b) {
      b.addEventListener('click', function () { montrer(+b.dataset.i); });
    });
    var copy = el.querySelector('.psv-copy');
    copy.addEventListener('click', function () { copier(L.copie, copy, t.copie); });
    montrer(0);
  }

  var api = { render: render, version: 2 };
  if (typeof module === 'object' && module.exports) module.exports = api;
  racine.PortsView = api;
})(typeof window !== 'undefined' ? window : this);
