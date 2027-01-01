from __future__ import annotations
import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from config import SUPABASE_URL, SERVICE_KEY, MAX_SUMMARY_LEN

HEADERS = {
    "apikey": SERVICE_KEY,
    "Authorization": "Bearer " + SERVICE_KEY,
    "Content-Type": "application/json",
    "Prefer": "return=representation,resolution=merge-duplicates",
}

def _req(method, table, payload=None, params=""):
    url = SUPABASE_URL + "/rest/v1/" + table + params
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=HEADERS, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode()
        return json.loads(body) if body else {}

def slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:80] or "deal"

def ensure_retailers(retailers):
    payload = [{"slug": r.slug, "name": r.name, "website_url": r.website_url,
                "markets": list(r.markets), "affiliate_program": r.affiliate_program,
                "is_active": True} for r in retailers]
    _req("POST", "retailers", payload, "?on_conflict=slug")
    print("[publish] " + str(len(payload)) + " retailers garantidos")

def _e_gratuito(c):
    # O 0.01 da Epic era um marcador para "preco zero" que a coluna numeric nao
    # aceitava. O efeito no site era anunciar "$0.01" num jogo gratuito. Agora
    # zero e zero, e o front (formatPrice) mostra "Free" quando o preco e zero.
    try:
        return c.offer_price is not None and float(c.offer_price) <= 0.009
    except (TypeError, ValueError):
        return False

def upsert_deal(c, retailer_id, slug):
    # price_was e discount_pct sao DERIVADOS do preco de lista que a loja
    # informou. Sem gravar os dois, a oferta entra no ar com o desconto que
    # estava no banco antes (foi assim que um jogo de $29.99 apareceu com
    # "-90%"). O preco em si vem em deal_price_checks.
    base = c.reference_price
    pct = None
    if base and base > 0 and c.offer_price and base > c.offer_price:
        pct = int(round((1 - c.offer_price / base) * 100))

    payload = {
        "retailer_id": retailer_id,
        "slug": slug,
        "title": c.title[:240],
        "summary": (c.source_url or "")[:MAX_SUMMARY_LEN] or None,
        "market": c.market,
        "currency": c.currency,
        "category": c.category,
        "item_condition": c.item_condition,
        "product_url": c.product_url,
        "image_url": getattr(c, "image_url", None) or None,
        "demand_score": getattr(c, "demand_score", None),
        "affiliate_url": c.affiliate_url,
        "affiliate_program": ("affiliate" if c.affiliate_url else None),
        "price_was": round(base, 2) if base else None,
        "discount_pct": pct,
        "status": "published",
        "published_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        result = _req("POST", "deals", [payload], "?on_conflict=slug")
    except urllib.error.HTTPError as exc:
        # Coluna nova que o banco ainda nao tem nao pode derrubar a coleta
        # inteira. Vale para demand_score (sinal de procura) e image_url.
        corpo = exc.read().decode("utf-8", "replace") if exc.fp else ""
        if exc.code != 400 or "does not exist" not in corpo:
            raise
        print("[publish] coluna ausente no banco, gravando sem ela: "
              + corpo[:160])
        for opcional in ("demand_score", "image_url"):
            payload.pop(opcional, None)
        result = _req("POST", "deals", [payload], "?on_conflict=slug")
    if isinstance(result, list) and result:
        return result[0].get("id")
    return None

def record_price_check(deal_id, c):
    payload = {
        "deal_id": deal_id,
        "market": c.market,
        "currency": c.currency,
        "price_kind": "offer_price",
        "price": 0.0 if _e_gratuito(c) else round(c.offer_price, 2),
        "availability": "in_stock",
        "source_url": c.source_url or c.product_url,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "evidence_note": "Preco lido na propria loja",
    }
    _req("POST", "deal_price_checks", [payload])

def log_run(stats):
    _req("POST", "pipeline_runs", [stats])

# ---------------------------------------------------------------- reverificacao

def deals_publicadas():
    """Ofertas no ar, com o preco do check mais recente."""
    return _req("GET", "deals_public", params="?select=*&order=published_at.desc")


def atualizar_deal(deal_id, campos):
    """Atualiza campos de uma oferta existente. Devolve True se gravou.

    Nunca use para gravar preco: a tabela deals nao tem coluna de preco. O preco
    vive em deal_price_checks (append-only) e a view deals_public le o mais
    recente.
    """
    return _req("PATCH", "deals", campos, "?id=eq." + str(deal_id))


def retirar_deal(deal_id, motivo=None):
    """Tira a oferta do ar sem apagar o historico."""
    campos = {"status": "withdrawn"}
    return _req("PATCH", "deals", campos, "?id=eq." + str(deal_id))


def record_price_check_deal(deal_id, loja, preco, disponibilidade, source_url):
    """Grava um check vindo da reverificacao (fonte: a propria loja)."""
    payload = {
        "deal_id": deal_id,
        "market": "US",
        "currency": "USD",
        "price_kind": "offer_price",
        "price": round(float(preco), 2),
        "availability": disponibilidade if disponibilidade in
                        ("in_stock", "out_of_stock", "preorder", "region_limited") else "unknown",
        "source_url": source_url,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "evidence_note": "Verificacao direta na loja (" + loja + ")",
    }
    return _req("POST", "deal_price_checks", [payload])
