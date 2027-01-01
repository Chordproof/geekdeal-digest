/* ============================================================
   GeekDeal Digest - "Most wanted" (sinal de procura)

   Roda DEPOIS de deals-render.js e nao o substitui: le as mesmas ofertas e
   desenha duas coisas que dependem do demand_score:

     1. a secao "Most wanted right now" da home
     2. a troca do destaque quando existe um jogo com gente jogando agora

   O demand_score vem do ranking publico da Valve (mais jogados + mais
   vendidos), calculado pelo pipeline em sources/steam_rank.py. Enquanto a
   coluna nao existir no banco, o valor chega indefinido, a secao fica vazia e
   o destaque continua o de sempre. Nada quebra.
   ============================================================ */

(function () {
  "use strict";

  var MIN_DISCOUNT = 20;   // desconto minimo para entrar em "Most wanted"
  var FRESH_HOURS = 72;    // destaque so com preco conferido recentemente
  var MAX_WANTED = 6;

  function g() { return window.GeekDeal; }

  function fresco(d) {
    var t = new Date(d.verified_at || d.published_at).getTime();
    if (isNaN(t)) return false;
    return (Date.now() - t) / 3600000 <= FRESH_HOURS;
  }

  function porDemanda(lista) {
    return lista.slice().sort(function (a, b) {
      return Number(b.demand_score) - Number(a.demand_score);
    });
  }

  function renderMostWanted(deals, containerId) {
    var box = document.getElementById(containerId);
    if (!box) return 0;

    var quentes = porDemanda(deals.filter(function (d) {
      return Number(d.demand_score) > 0 && Number(d.discount_pct) >= MIN_DISCOUNT;
    })).slice(0, MAX_WANTED);

    if (!quentes.length) { box.innerHTML = ""; return 0; }

    var api = g();
    box.innerHTML = quentes.map(function (d) {
      var href = d.affiliate_url ? d.affiliate_url : d.product_url;
      var img = d.image_url
        ? '<img src="' + api.escapeHtml(d.image_url) + '" alt="' + api.escapeHtml(d.title)
          + '" loading="lazy" width="231" height="87">'
        : '<div class="wanted-card-ph"></div>';
      return '<a class="wanted-card" href="' + api.escapeHtml(href)
        + '" target="_blank" rel="nofollow noopener">' + img
        + '<span class="wanted-body">'
        + '<strong class="wanted-title">' + api.escapeHtml(d.title) + '</strong>'
        + '<span class="wanted-prices">'
        + '<span class="wanted-price">' + api.formatPrice(d.price, d.currency) + '</span>'
        + (Number(d.discount_pct) > 0
          ? '<span class="wanted-discount">-' + Math.round(d.discount_pct) + '%</span>'
          : '')
        + '</span>'
        + '<span class="wanted-store">' + api.escapeHtml(d.retailer_name || '') + '</span>'
        + '</span></a>';
    }).join("");

    return quentes.length;
  }

  // Troca o destaque quando existe um jogo procurado com preco recente. Sem
  // isso o "Deal of the Day" cai sempre no maior desconto, que costuma ser o
  // jogo de $1 que ninguem procura.
  function melhorarDestaque(deals) {
    var featBox = document.getElementById("home-featured");
    if (!featBox) return false;

    var candidatos = porDemanda(deals.filter(function (d) {
      return Number(d.demand_score) > 0
        && Number(d.price) >= 4
        && Number(d.discount_pct) > 0
        && fresco(d);
    }));

    if (!candidatos.length) return false;

    featBox.innerHTML = window.GeekDealRender.renderFeaturedCard(candidatos[0]);
    return true;
  }

  function iniciar() {
    var api = g();
    if (!api || !window.GeekDealRender) return;

    // As mesmas 30 ofertas que a home ja carrega, para nao duplicar chamada
    // com outro limite (e outro resultado).
    api.getDeals({ limit: 30, sort: "discount_desc" }).then(function (deals) {
      if (!deals || !deals.length) return;
      renderMostWanted(deals, "home-wanted");
      melhorarDestaque(deals);
    }).catch(function (err) {
      console.error("[wanted] falhou:", err);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      // um tick depois do initHomePage, que ja rodou no proprio HTML
      setTimeout(iniciar, 50);
    });
  } else {
    setTimeout(iniciar, 50);
  }

  window.GeekDealWanted = {
    renderMostWanted: renderMostWanted,
    melhorarDestaque: melhorarDestaque
  };
})();
