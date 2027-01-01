"""Steam - descoberta pela busca oficial da loja.

Usa store.steampowered.com/search/results com infinite=1, que devolve JSON
(success, total_count, results_html). Cada resultado traz appid, nome, o
percentual de desconto e os dois precos (final e cheio), em dolar, do mercado
US. Nada passa por agregador.

Com sort_by=Discount a lista vem do maior desconto para o menor, entao basta
parar quando o desconto cai abaixo do piso.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

BUSCA = "https://store.steampowered.com/search/results/?"
PAGE_SIZE = 50
MAX_PAGINAS = 4          # ate 200 ofertas por rodada


def _pagina(start, count=PAGE_SIZE):
    q = urllib.parse.urlencode({
        "start": start,
        "count": count,
        "sort_by": "Discount",
        "specials": 1,
        "cc": "us",
        "l": "en",
        "infinite": 1,
        "category1": 998,          # jogos
    })
    req = urllib.request.Request(BUSCA + q,
                                 headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _preco(txt):
    """'$17.99' -> 17.99 ; ignora 'Free' e vazio."""
    if not txt:
        return None
    m = re.search(r"([0-9]+(?:[.,][0-9]{2})?)", txt.replace(",", "."))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _parse(bloco):
    appid = re.match(r"(\d+)/", bloco)
    nome = re.search(r'<span class="title">([^<]+)</span>', bloco)
    desc = re.search(r"-(\d+)%", bloco)
    fin = re.search(r'discount_final_price[^>]*>\s*([^<]+?)\s*<', bloco)
    orig = re.search(r'discount_original_price[^>]*>\s*([^<]+?)\s*<', bloco)

    if not (appid and nome and desc):
        return None

    preco = _preco(fin.group(1) if fin else None)
    cheio = _preco(orig.group(1) if orig else None)
    if preco is None or cheio is None or cheio <= preco or preco <= 0:
        return None

    return {
        "appid": appid.group(1),
        "title": nome.group(1).strip(),
        "discount_pct": float(desc.group(1)),
        "offer_price": preco,
        "reference_price": cheio,
    }


def fetch(limit=60, min_discount=50.0):
    saida = []
    vistos = set()

    for pagina in range(MAX_PAGINAS):
        if len(saida) >= limit:
            break
        try:
            d = _pagina(pagina * PAGE_SIZE)
        except Exception as exc:
            print("[steam] falha na pagina %d: %s" % (pagina, exc))
            break

        html = d.get("results_html") or ""
        blocos = re.split(r'<a href="https://store.steampowered.com/app/', html)[1:]
        if not blocos:
            break

        for b in blocos:
            item = _parse(b)
            if not item or item["appid"] in vistos:
                continue
            if item["discount_pct"] < min_discount:
                continue
            vistos.add(item["appid"])

            url = "https://store.steampowered.com/app/%s/" % item["appid"]
            # Imagem do jogo direto no CDN da Valve, montada do appid que ja
            # temos. Nao custa chamada extra e nao expira.
            imagem = ("https://cdn.cloudflare.steamstatic.com/steam/apps/%s/header.jpg"
                      % item["appid"])
            saida.append({
                "title": item["title"],
                "image_url": imagem,
                "store_slug": "steam",
                "store_product_slug": None,
                "appid": item["appid"],
                "product_url": url,
                "offer_price": item["offer_price"],
                "reference_price": item["reference_price"],
                "currency": "USD",
                "market": "US",
                "metacritic": None,
                "discount_pct": item["discount_pct"],
                "source": "steam-search",
                "source_url": url,
                "price_verified": True,
            })
            if len(saida) >= limit:
                break

    print("[steam] %d ofertas" % len(saida))
    return saida


if __name__ == "__main__":
    for x in fetch(limit=8)[:8]:
        print("%-36s $%-7s de $%-7s -%s%%" % (x["title"][:36], x["offer_price"],
                                              x["reference_price"], x["discount_pct"]))
