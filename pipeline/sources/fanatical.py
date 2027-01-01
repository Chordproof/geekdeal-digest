"""Fanatical - descoberta pela propria loja, sem agregador.

A Fanatical nao publica catalogo com preco em JSON: o preco so existe depois que
o React renderiza a pagina do jogo. Entao a descoberta funciona em duas etapas:

  1. DESCOBRIR QUAIS JOGOS EXISTEM
     O sitemap oficial (sitemaps-products-en.xml) lista todos os jogos da loja,
     um por URL /en/game/<slug>. E a fonte mais completa que a loja publica.

  2. LER O PRECO DE CADA UM
     Pelo sources/verify.py, que abre a pagina no Chromium e le o bloco
     "$1.59 | $19.99 | -92%".

Como varrer 11 mil jogos por rodada e' inviavel (cada leitura custa ~2s), a
varredura e' ROTATIVA: o estado de onde parou fica em
pipeline/state/fanatical_cursor.json, que o workflow devolve ao repositorio.
Cada rodada visita um bloco novo; com o cron de 6h, a loja inteira e' coberta em
alguns dias e o catalogo continua crescendo sozinho.

Nada aqui toca cheapshark.com. Nem na descoberta, nem no preco, nem no link.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

from sources import verify

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

SITEMAP = "https://www.fanatical.com/sitemaps-products-en.xml"
CURSOR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "state", "fanatical_cursor.json")

# Quantos jogos visitar por rodada. 120 x ~2s = ~4 min, folgado no limite do
# Actions e suficiente para renovar o catalogo.
LOTE = 120


def _baixar_slugs():
    """Todos os slugs de jogo do sitemap oficial da Fanatical."""
    req = urllib.request.Request(SITEMAP, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        xml = r.read()
    try:
        raiz = ET.fromstring(xml)
        locs = [e.text for e in raiz.iter() if e.tag.endswith("loc") and e.text]
    except ET.ParseError:
        locs = re.findall(r"<loc>([^<]+)</loc>", xml.decode("utf-8", "replace"))

    slugs = []
    for u in locs:
        m = re.search(r"/en/game/([a-z0-9\-]+)/?$", u)
        if m:
            slugs.append(m.group(1))
    # ordem estavel para o cursor fazer sentido entre rodadas
    return sorted(set(slugs))


def _ler_cursor():
    try:
        with open(CURSOR) as f:
            return int(json.load(f).get("posicao", 0))
    except (OSError, ValueError, TypeError):
        return 0


def _gravar_cursor(pos):
    try:
        os.makedirs(os.path.dirname(CURSOR), exist_ok=True)
        with open(CURSOR, "w") as f:
            json.dump({"posicao": pos,
                       "atualizado_em": datetime.datetime.now(datetime.timezone.utc).isoformat()}, f)
    except OSError as exc:
        print("[fanatical] nao consegui gravar o cursor: %s" % exc)


def fetch(limit=60, min_discount=50.0, lote=None):
    """Visita o proximo bloco de jogos e devolve os que estao com desconto."""
    lote = lote or LOTE

    try:
        todos = _baixar_slugs()
    except Exception as exc:
        print("[fanatical] sitemap falhou: %s" % exc)
        return []

    if not todos:
        print("[fanatical] sitemap vazio")
        return []

    inicio = _ler_cursor() % len(todos)
    bloco = [todos[(inicio + i) % len(todos)] for i in range(min(lote, len(todos)))]
    print("[fanatical] %d jogos no sitemap, visitando %d a partir de %d"
          % (len(todos), len(bloco), inicio))

    saida = []
    for slug in bloco:
        if len(saida) >= limit:
            break
        try:
            preco, cheio, disp, url = verify.fanatical(slug)
        except Exception as exc:
            print("[fanatical] erro em %s: %s" % (slug, exc))
            continue

        if preco is None or disp == "not_found" or not cheio:
            continue
        if cheio <= preco or preco <= 0:
            continue

        desconto = round((1 - preco / cheio) * 100, 1)
        if desconto < min_discount:
            continue

        imagem = None
        try:
            imagem = verify.fanatical_capa(slug)
        except Exception:
            pass

        saida.append({
            "title": slug.replace("-", " ").title(),
            "image_url": imagem,
            "store_slug": "fanatical",
            "store_product_slug": slug,
            "product_url": url,
            "offer_price": preco,
            "reference_price": cheio,
            "currency": "USD",
            "market": "US",
            "metacritic": None,
            "discount_pct": desconto,
            "source": "fanatical-sitemap",
            "source_url": url,
            "price_verified": True,
        })

    _gravar_cursor((inicio + len(bloco)) % len(todos))
    print("[fanatical] %d ofertas com desconto >= %d%%" % (len(saida), int(min_discount)))
    return saida


if __name__ == "__main__":
    for x in fetch(limit=5, lote=30)[:5]:
        print("%-40s $%-7s de $%-7s -%s%%" % (x["title"][:40], x["offer_price"],
                                              x["reference_price"], x["discount_pct"]))
