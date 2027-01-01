"""GOG - descoberta pela catalog API oficial.

A API ja devolve tudo o que precisamos numa paginacao so:
  finalMoney.amount  -> preco atual
  baseMoney.amount   -> preco cheio
  slug               -> identificador do jogo na loja
  coverVertical      -> capa do jogo (600x800)

Pedimos ordenado por desconto decrescente, que e' o piso editorial da casa.
Nenhum dado passa por terceiro.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

API = "https://catalog.gog.com/v1/catalog"
PAGE_SIZE = 50          # acima disso a API devolve "Invalid request parameters"
MAX_PAGINAS = 4


def _get(params):
    url = API + "?" + urllib.parse.urlencode(params, safe=":,")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch(limit=60, min_discount=50.0):
    """Devolve dicts no formato que o run.py espera."""
    vistos = set()
    saida = []
    pagina = 1

    while pagina <= MAX_PAGINAS and len(saida) < limit:
        try:
            d = _get({
                "limit": PAGE_SIZE,
                "page": pagina,
                "countryCode": "US",
                "locale": "en-US",
                "currencyCode": "USD",
                "productType": "in:game",
                "order": "desc:discount",
            })
        except Exception as exc:
            print("[gog] falha na pagina %d: %s" % (pagina, exc))
            break

        produtos = d.get("products") or []
        if not produtos:
            break

        for p in produtos:
            try:
                preco = float(p["price"]["finalMoney"]["amount"])
                cheio = float(p["price"]["baseMoney"]["amount"])
            except (KeyError, TypeError, ValueError):
                continue

            slug = p.get("slug")
            titulo = (p.get("title") or "").strip()
            # coverVertical ja vem na mesma resposta, em 600x800. Sem ela o card
            # do site e' uma caixa vazia.
            capa = p.get("coverVertical") or p.get("coverHorizontal") or None
            if not slug or not titulo or cheio <= preco or preco <= 0:
                continue

            desconto = round((1 - preco / cheio) * 100, 1)
            if desconto < min_discount:
                continue
            if slug in vistos:
                continue
            vistos.add(slug)

            saida.append({
                "title": titulo,
                "image_url": capa,
                "store_slug": "gog",
                "store_product_slug": slug,
                "product_url": "https://www.gog.com/en/game/%s" % slug,
                "offer_price": preco,
                "reference_price": cheio,
                "currency": "USD",
                "market": "US",
                "metacritic": None,
                "discount_pct": desconto,
                "source": "gog-catalog",
                "source_url": "https://www.gog.com/en/game/%s" % slug,
                "price_verified": True,
            })
            if len(saida) >= limit:
                break

        if len(produtos) < PAGE_SIZE:
            break
        pagina += 1

    print("[gog] %d ofertas" % len(saida))
    return saida


if __name__ == "__main__":
    for x in fetch(limit=5)[:5]:
        print(x["title"], x["offer_price"], "de", x["reference_price"], "-%s%%" % x["discount_pct"])
