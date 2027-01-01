"""Verificacao de preco direto na loja.

Substitui o cheapshark como fonte de preco. O preco e' lido da propria pagina
da loja, nunca de um agregador, e a URL guardada e' sempre a URL da loja.

Estrategia por loja:
  Steam     - API oficial appdetails (JSON, barato e estavel)
  GOG       - catalog.gog.com/v1/catalog (JSON, casa pelo slug exato)
  Fanatical - JSON-LD da pagina + bloco de preco do DOM renderizado
  Humble    - aria-label de product-price, precisa de DOM renderizado

Fanatical e Humble nao tem API publica de preco: o preco so existe depois que o
JavaScript roda. Por isso os dois usam Chromium headless. Nao ha atalho: uma
requisicao HTTP simples devolve 200 com a pagina vazia, o que produziria preco
nenhum (ou, pior, um preco velho).

Importante (Fanatical): o JSON-LD traz apenas o preco ATUAL. O preco de lista
fica so no DOM, no bloco "$1.59 | $19.99 | -92%". Ler apenas o JSON-LD faz o
desconto sair como 0% e a oferta parece nao ter desconto nenhum.
"""
from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

CHROMIUM_TIMEOUT = 60


def _http_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _dom(url, timeout=CHROMIUM_TIMEOUT):
    """Renderiza a pagina e devolve o HTML final."""
    try:
        r = subprocess.run(
            ["chromium", "--headless", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=9000", "--dump-dom", url],
            capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def _ld_offers(html):
    """Primeiro (price, availability) de um Offer em JSON-LD de produto."""
    for bloco in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            dados = json.loads(bloco)
        except ValueError:
            continue
        for item in (dados if isinstance(dados, list) else [dados]):
            if not isinstance(item, dict) or not item.get("offers"):
                continue
            ofertas = item["offers"]
            for o in (ofertas if isinstance(ofertas, list) else [ofertas]):
                if isinstance(o, dict) and o.get("price") is not None:
                    try:
                        return float(o["price"]), str(o.get("availability", ""))
                    except (TypeError, ValueError):
                        continue
    return None, ""


def _pagina_morta(html):
    t = re.sub(r'<script[\s\S]*?</script>', ' ', html)
    t = re.sub(r'<style[\s\S]*?</style>', ' ', t)
    t = re.sub(r'<[^>]+>', ' ', t).lower()
    return ("page not found" in t or "ooops" in t
            or "unable to find the page" in t)


# ---------- Steam ----------

def steam(appid, market="US"):
    """Preco Steam via API oficial. Devolve (preco, preco_cheio, disponibilidade, url)."""
    url = "https://store.steampowered.com/app/%s/" % appid
    api = ("https://store.steampowered.com/api/appdetails?appids=%s&cc=%s"
           "&filters=price_overview" % (appid, market.lower()))
    try:
        d = _http_json(api)
    except Exception:
        return None, None, "unknown", url
    v = list(d.values())[0] if d else {}
    if not v.get("success"):
        return None, None, "unknown", url
    p = (v.get("data") or {}).get("price_overview")
    if not p:
        return None, None, "unknown", url
    return p["final"] / 100.0, p["initial"] / 100.0, "in_stock", url


# ---------- GOG ----------

def gog(slug, market="US"):
    """Preco GOG via catalog API. Casa pelo slug exato (nao aceita variante)."""
    q = urllib.parse.quote("like:" + slug.replace("_", " "))
    api = ("https://catalog.gog.com/v1/catalog?limit=10&query=%s"
           "&countryCode=US&locale=en-US&currencyCode=USD" % q)
    url = "https://www.gog.com/en/game/%s" % slug
    try:
        d = _http_json(api)
    except Exception:
        return None, None, "unknown", url
    for p in d.get("products", []):
        if p.get("slug") == slug:
            try:
                final = float(p["price"]["finalMoney"]["amount"])
                base = float(p["price"]["baseMoney"]["amount"])
            except (KeyError, TypeError, ValueError):
                continue
            disp = "out_of_stock" if str(p.get("availability", "")).lower() == "outofstock" else "in_stock"
            return final, base, disp, url
    return None, None, "unknown", url


def _preco_e_cheio_dom(html):
    """Le o trio que a Fanatical mostra: "$1.59 | $19.99 | -92%".

    O JSON-LD so traz o preco atual; o preco de lista (o "was") existe apenas no
    DOM renderizado. Sem ele o desconto sai como 0% e a oferta parece nao ter
    desconto nenhum.
    """
    t = re.sub(r'<script[\s\S]*?</script>', ' ', html)
    t = re.sub(r'<style[\s\S]*?</style>', ' ', t)
    t = re.sub(r'<svg[\s\S]*?</svg>', ' ', t)
    t = re.sub(r'<[^>]+>', ' | ', t)
    t = re.sub(r'(\s*\|\s*)+', ' | ', t)
    m = re.search(
        r'\$([0-9][0-9,]*\.[0-9]{2})\s*\|\s*\$([0-9][0-9,]*\.[0-9]{2})\s*\|\s*-([0-9]{1,2})%',
        t)
    if not m:
        return None, None
    atual = float(m.group(1).replace(",", ""))
    cheio = float(m.group(2).replace(",", ""))
    if cheio <= atual:
        return atual, None
    return atual, cheio


# ---------- Fanatical ----------

def og_imagem(html):
    """Imagem de capa declarada pela propria pagina (og:image).

    A Fanatical e a Epic nao tem API publica de catalogo, mas todo produto
    declara og:image no HTML. Custa zero requisicao extra: a pagina ja foi baixada
    para ler o preco.
    """
    if not html:
        return None
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
    return m.group(1) if m else None


def fanatical(slug):
    """Preco Fanatical pelo JSON-LD + bloco de preco do DOM renderizado."""
    url = "https://www.fanatical.com/en/game/%s" % slug
    html = _dom(url)
    if not html:
        return None, None, "unknown", url
    if _pagina_morta(html):
        return None, None, "not_found", url
    preco, disp = _ld_offers(html)
    if preco is None:
        return None, None, "unknown", url
    # o JSON-LD nao traz o preco de lista: le do DOM, que traz "$X | $Y | -Z%"
    preco_dom, cheio = _preco_e_cheio_dom(html)
    if preco_dom is not None and abs(preco_dom - preco) < 0.02:
        preco = preco_dom
    return preco, cheio, ("in_stock" if "InStock" in disp else "unknown"), url


def fanatical_capa(slug):
    """So a og:image do jogo. Uma requisicao, sem abrir navegador.

    A og:image vem no HTML cru (o React nao a reescreve), entao basta baixar o
    inicio da pagina. Chamada so para as ofertas que passaram no piso de
    desconto, nunca para o sitemap inteiro.
    """
    url = "https://www.fanatical.com/en/game/%s" % slug
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read(200000).decode("utf-8", "replace")
        return og_imagem(html)
    except Exception:
        return None


# ---------- Humble ----------

def humble(slug):
    """Preco Humble. A pagina nao tem JSON-LD: o preco esta' no aria-label de
    data-testid="product-price" ("$29.99" ou "Sale price $1.50, original price $29.99")."""
    url = "https://www.humblebundle.com/store/%s" % slug
    html = _dom(url)
    if not html:
        return None, None, "unknown", url
    if _pagina_morta(html):
        return None, None, "not_found", url

    preco, disp = _ld_offers(html)
    if preco is not None:
        return preco, None, ("in_stock" if "InStock" in disp else "unknown"), url

    m = re.search(
        r'data-testid="product-price"[^>]*aria-label="([^"]+)"', html)
    if m:
        rotulo = m.group(1)
        venda = re.search(r'(?:Sale|Current) price \$([0-9.]+)', rotulo, re.I)
        cheio = re.search(r'original price \$([0-9.]+)', rotulo, re.I)
        if venda:
            return (float(venda.group(1)),
                    float(cheio.group(1)) if cheio else None,
                    "in_stock", url)
        # sem promocao: o aria-label e' so o preco cheio ("$29.99")
        so_preco = re.search(r'\$([0-9.]+)', rotulo)
        if so_preco:
            return float(so_preco.group(1)), None, "in_stock", url
    return None, None, "unknown", url


# ---------- capa por loja (para oferta que ja esta no ar) ----------

def capa_steam(appid):
    """CDN da Valve: URL montada do appid, sem requisicao."""
    if not appid:
        return None
    return "https://cdn.cloudflare.steamstatic.com/steam/apps/%s/header.jpg" % appid


def capa_gog(slug):
    """coverVertical da catalog API. JSON, sem navegador."""
    q = urllib.parse.quote("like:" + slug.replace("_", " "))
    api = ("https://catalog.gog.com/v1/catalog?limit=10&query=%s"
           "&countryCode=US&locale=en-US&currencyCode=USD" % q)
    try:
        d = _http_json(api)
    except Exception:
        return None
    for p in d.get("products", []):
        if p.get("slug") == slug:
            return p.get("coverVertical") or p.get("coverHorizontal") or None
    return None


def capa(store_slug, produto):
    """Capa de uma oferta que ja esta publicada e nao tem imagem.

    Caminho barato por loja: nenhuma delas abre navegador aqui. A da Epic e' a
    excecao conhecida (a pagina devolve 403 para requisicao simples), entao ela
    vem da API de jogos gratuitos, que declara keyImages na mesma resposta do
    preco.
    """
    if store_slug == "steam":
        return capa_steam(produto.get("appid"))
    if store_slug == "gog":
        return capa_gog(produto.get("slug"))
    if store_slug == "fanatical":
        return fanatical_capa(produto.get("slug"))
    if store_slug == "epic":
        try:
            from sources import epic_free
            alvo = (produto.get("slug") or "").lower()
            for item in epic_free.fetch():
                if not alvo or alvo in item["product_url"].lower():
                    return item.get("image_url")
        except Exception:
            return None
    return None


# ---------- despacho ----------

def check(store_slug, produto):
    """produto: dict com 'slug' (slug do jogo na loja) e, para Steam, 'appid'."""
    if store_slug == "steam":
        return steam(produto["appid"])
    if store_slug == "gog":
        return gog(produto["slug"])
    if store_slug == "fanatical":
        return fanatical(produto["slug"])
    if store_slug == "humble":
        return humble(produto["slug"])
    return None, None, "unsupported_store", ""


if __name__ == "__main__":
    # teste rapido de fumo
    for loja, arg in [("steam", {"appid": "990080"}),
                      ("gog", {"slug": "warhammer_chaosbane"}),
                      ("fanatical", {"slug": "roguebook"}),
                      ("humble", {"slug": "soundfall"})]:
        print(loja, check(loja, arg))
