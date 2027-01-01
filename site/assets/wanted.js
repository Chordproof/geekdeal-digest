/* ============================================================
   GeekDeal Digest - "Most wanted" + contagem real do catalogo

   Roda DEPOIS de deals-render.js e nao o substitui, mas corrige um erro que o
   initHomePage deixa na tela.

   1. CONTAGEM: o renderStats() da home conta as 30 ofertas que a grade
      carregou e escreve esse numero em "deals verified". O catalogo tem 73.
      Um visitante (ou o revisor de um programa de afiliado) ve "30 deals
      verified" num site com 73 -- parece inconsistencia. Aqui a contagem vai
      para o total real, vindo do mesmo endpoint que a pagina de deals usa.

   2. "MOST WANTED": secao com os jogos que tem gente jogando agora.
      Busca a propria lista ordenada por demand_score: com as 30 da grade
      (ordenadas por desconto) os jogos procurados poderiam nem estar entre
      elas -- Cyberpunk com -70% nao entra no top 30 por porcentagem.

   3. DESTAQUE: troca o "Deal of the Day" por um jogo procurado quando existe.

   O demand_score vem do ranking publico da Valve (mais jogados + mais
   vendidos), calculado pelo pipeline em sources/steam_rank.py. Enquanto a
   coluna nao estiver populada, a secao fica vazia e o destaque continua o de
   sempre: nada quebra.
   ============================================================ */

(function () {
  "use strict";

  var MIN_DISCOUNT = 20;   // desconto minimo para entrar em "Most wanted"
  var MIN_PRICE = 4;       // abaixo disso e' jogo de troco, nao "most wanted"
  var FRESH_HOURS = 72;    // o preco tem que ter sido conferido recentemente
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

  function elegivel(d) {
    return Number(d.demand_score) > 0
      && Number(d.discount_pct) >= MIN_DISCOUNT
      && Number(d.price) >= MIN_PRICE
      && fresco(d);
  }

  // A home mostra 30 ofertas na grade, mas o catalogo e' maior. O numero em
  // "deals verified" tem que ser o do catalogo, nao o da grade.
  function corrigirContagem() {
    var el = document.getElementById("stat-deals");
    if (!el || !g()) return;
    g().getStats().then(function (s) {
      if (s && s.totalDeals) el.textContent = String(s.totalDeals);
    }).catch(function () { /* mantem o numero que ja estava */ });
  }

  function renderMostWanted(deals, containerId) {
    var box = document.getElementById(containerId);
    if (!box) return 0;

    var quentes = porDemanda(deals.filter(elegivel)).slice(0, MAX_WANTED);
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
      return elegivel(d) && Number(d.discount_pct) > 0;
    }));

    if (!candidatos.length) return false;

    featBox.innerHTML = window.GeekDealRender.renderFeaturedCard(candidatos[0]);
    return true;
  }

  function iniciar() {
    var api = g();
    if (!api || !window.GeekDealRender) return;

    corrigirContagem();

    // Lista propria, ordenada pelo sinal de procura.
    api.getDeals({ limit: 50, sort: "wanted" }).then(function (deals) {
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
    melhorarDestaque: melhorarDestaque,
    corrigirContagem: corrigirContagem
  };
})();
