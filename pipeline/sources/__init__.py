"""Descoberta de ofertas SEM agregador nenhum.

Substitui o cheapshark.py. A regra que passou a valer: o GeekDeal Digest nunca
descobre uma oferta num agregador e nunca manda o visitante para um.

Tres fontes, todas propriedade da propria loja:

  gog.py       - catalog API oficial, pagina de promocao ordenada por desconto.
                 Devolve preco e preco cheio de uma vez: nada a reverificar.
  steam.py     - busca oficial da loja (search/results infinite=1).
                 Devolve preco e preco cheio de uma vez.
  fanatical.py - o sitemap da loja lista os jogos; o preco so existe no DOM
                 renderizado, entao a leitura e' feita pelo sources/verify.py,
                 igual na reverificacao.

Nenhuma das tres toca cheapshark.com, nem para descobrir, nem para linkar.
"""
