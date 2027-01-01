"""Reverificacao das ofertas ja publicadas.

Este e' o job que faltava. O pipeline original so sabia inserir ofertas novas:
nada nunca reconferia o preco de uma oferta que ja estava no ar. O resultado
foi o banco de 07/11 publicado por 20 dias com 19 dos 30 precos errados.

O que faz, para cada oferta publicada:
  1. le o preco na propria loja (sources/verify.py)
  2. compara com o preco publicado
  3. grava um novo deal_price_check (append-only, o historico fica)
  4. recalcula o desconto real contra o preco de lista da loja
  5. retira a oferta se a pagina morreu, se o preco subiu ao ponto de o
     desconto cair abaixo do piso, ou se ficou mais de MAX_IDADE_HORAS sem
     uma verificacao confiavel
  6. preenche a capa e o sinal de procura (demand_score) das ofertas que ja
     estavam no ar antes de o pipeline capturar esses dois campos

Regra editorial: e' melhor publicar menos ofertas do que publicar um preco
errado. Oferta que nao pode ser verificada sai do ar.

O preco NAO e' gravado na tabela deals: ele vive em deal_price_checks, um
registro por verificacao, e a view deals_public le o mais recente. Gravar o
check ja publica o preco novo no site.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timezone

import publish
from config import MIN_DISCOUNT_PCT
from sources import steam_rank, verify

# Quantas horas uma oferta pode ficar sem reverificacao antes de ser retirada.
# 48h e' o limite em que o proprio site ja mostra o marcador vermelho.
MAX_IDADE_HORAS = 48


def _slug_do_produto(deal):
    """Extrai o identificador do jogo dentro da loja a partir do slug da oferta."""
    slug, loja = deal["slug"], deal["retailer_slug"]
    prefixo = loja + "-"
    if slug.startswith(prefixo):
        slug = slug[len(prefixo):]
    # A Epic entra como "epic-free-payday-3", mas o slug real na loja e'
    # "payday-3". Sem tirar o "free-", a busca da capa erra o alvo.
    if loja == "epic" and slug.startswith("free-"):
        slug = slug[len("free-"):]
    return slug


def _horas_desde(iso):
    """Horas desde um timestamp ISO, ou None se nao der para ler."""
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600.0


def _appid(deal):
    m = re.search(r"/apps/(\d+)/", deal.get("image_url") or "")
    if not m:
        m = re.search(r"steampowered\.com/app/(\d+)", deal.get("product_url") or "")
    return m.group(1) if m else None


def _produto(deal):
    loja = deal["retailer_slug"]
    if loja == "steam":
        appid = _appid(deal)
        return {"appid": appid} if appid else None
    if loja == "gog":
        # 1) a URL da loja, quando ja' foi corrigida
        m = re.search(r"gog\.com/(?:en/)?game/([a-z0-9_]+)", deal.get("product_url") or "")
        if m:
            return {"slug": m.group(1)}
        # 2) senao, deriva do titulo (slugs da GOG sao o titulo com "_")
        titulo = deal.get("title") or ""
        derivado = re.sub(r"[^a-z0-9]+", "_", titulo.lower()).strip("_")
        return {"slug": derivado} if derivado else None
    if loja in ("fanatical", "humble", "epic"):
        return {"slug": _slug_do_produto(deal)}
    return None


def verificar(deal, aplicar=True):
    """Reverifica uma oferta. Devolve dict com o resultado e a acao tomada."""
    loja = deal["retailer_slug"]
    produto = _produto(deal)
    saida = {"slug": deal["slug"], "loja": loja, "publicado": float(deal["price"]),
             "verificado": None, "disponibilidade": "unknown", "acao": "nenhuma",
             "motivo": "", "url": deal.get("product_url")}

    if produto is None:
        saida.update(acao="retirar", motivo="nao sei identificar o produto na loja")
        return saida

    preco, cheio, disp, url = verify.check(loja, produto)
    saida["verificado"] = preco
    saida["disponibilidade"] = disp
    saida["url"] = url
    saida["preco_cheio"] = cheio

    if disp == "not_found":
        saida.update(acao="retirar", motivo="pagina do produto nao existe mais")
        return saida
    if preco is None:
        saida.update(acao="retirar", motivo="preco nao pode ser lido na loja")
        return saida

    base = cheio or float(deal.get("price_was") or 0)
    pct = round((1 - preco / base) * 100) if base else 0
    saida["desconto_real"] = pct

    # Oferta que ficou horas sem poder ser verificada nao pode continuar no ar
    # com o preco velho. MAX_IDADE_HORAS era declarado e nunca usado.
    idade = _horas_desde(deal.get("verified_at") or deal.get("updated_at"))
    if idade is not None and idade > MAX_IDADE_HORAS:
        saida.update(acao="retirar",
                     motivo="sem verificacao confiavel ha %dh (limite %dh)"
                            % (int(idade), MAX_IDADE_HORAS))
        if aplicar:
            publish.record_price_check_deal(deal["id"], loja, preco, disp, url)
        return saida

    # Jogo gratuito (Epic) nao tem desconto a comparar: pct sai 0 e a oferta
    # seria retirada pelo piso de 15%. O preco zero E' a oferta.
    if preco <= 0.009:
        saida.update(acao="manter", motivo="jogo gratuito")
        if aplicar:
            publish.record_price_check_deal(deal["id"], loja, 0.0, disp, url)
        return saida

    if pct < MIN_DISCOUNT_PCT:
        saida.update(acao="retirar",
                     motivo="desconto real de %d%% abaixo do piso de %d%%"
                            % (pct, int(MIN_DISCOUNT_PCT)))
        if aplicar:
            # grava o preco real antes de tirar do ar: o historico fica correto
            publish.record_price_check_deal(deal["id"], loja, preco, disp, url)
        return saida

    if abs(preco - float(deal["price"])) >= 0.02:
        saida.update(acao="atualizar", motivo="preco mudou de $%.2f para $%.2f"
                                                  % (float(deal["price"]), preco))
    else:
        saida.update(acao="manter", motivo="preco confere")

    if aplicar:
        if url != deal.get("product_url"):
            publish.atualizar_deal(deal["id"], {"product_url": url})
        # O preco NUNCA e' atualizado na tabela deals: ele vive em
        # deal_price_checks (append-only) e a view deals_public le o mais
        # recente. Gravar o check ja publica o preco novo no site.
        # Aqui so os campos derivados sao recalculados.
        campos = {"discount_pct": pct}
        if base and abs(float(deal.get("price_was") or 0) - base) >= 0.02:
            campos["price_was"] = base
        publish.atualizar_deal(deal["id"], campos)
        publish.record_price_check_deal(deal["id"], loja, preco, disp, url)

    return saida


def main():
    aplicar = "--dry-run" not in sys.argv
    inicio = datetime.now(timezone.utc)
    print("[refresh] inicio %s (aplicar=%s)" % (inicio.isoformat(), aplicar))

    deals = publish.deals_publicadas()

    # As mais VELHAS primeiro. A view vem ordenada por published_at, entao as
    # antigas ficavam sempre no fim e algumas passaram um mes sem nova conferencia
    # enquanto as recem-publicadas eram reconferidas a cada 2h.
    def _idade(d):
        t = d.get("verified_at") or d.get("published_at")
        if not t:
            return 1e9
        try:
            return (datetime.now(timezone.utc) -
                    datetime.fromisoformat(str(t).replace("Z", "+00:00"))).total_seconds()
        except (ValueError, TypeError):
            return 1e9

    deals = sorted(deals, key=_idade, reverse=True)
    print("[refresh] %d ofertas publicadas para reverificar (mais antigas primeiro)"
          % len(deals))

    # Ofertas publicadas antes das imagens existirem no pipeline. Sem esta
    # passada, 59 das 73 ficariam para sempre com o card em branco.
    try:
        sem_imagem = [d for d in deals if not d.get("image_url")]
        preenchidas = 0
        for d in sem_imagem:
            produto = _produto(d)
            if produto is None:
                continue
            try:
                url_img = verify.capa(d["retailer_slug"], produto)
            except Exception:
                url_img = None
            if not url_img:
                continue
            if aplicar:
                try:
                    publish.atualizar_deal(d["id"], {"image_url": url_img})
                    preenchidas += 1
                except Exception:
                    pass
            else:
                preenchidas += 1
        print("[refresh] imagem: %d de %d ofertas sem capa receberam" %
              (preenchidas, len(sem_imagem)))
    except Exception as exc:
        print("[refresh] imagem falhou: %s" % exc)

    # Sinal de procura para o catalogo que JA esta no ar. A coleta so grava
    # demanda nas ofertas que ela mesma insere ou atualiza; sem este passo as
    # ofertas antigas nunca entrariam em "Most wanted".
    try:
        rank = steam_rank.coletar()
        atualizadas = 0
        if aplicar:
            for d in deals:
                valor = steam_rank.score(rank, _appid(d))
                if valor is None or valor == d.get("demand_score"):
                    continue
                try:
                    publish.atualizar_deal(d["id"], {"demand_score": valor})
                    atualizadas += 1
                except Exception:
                    pass
        print("[refresh] sinal de procura: %d jogos no ranking, %d ofertas atualizadas"
              % (len(rank), atualizadas))
    except Exception as exc:
        print("[refresh] sinal de procura falhou: %s" % exc)

    contagem = {"manter": 0, "atualizar": 0, "retirar": 0}
    for i, d in enumerate(deals, 1):
        try:
            r = verificar(d, aplicar=aplicar)
        except Exception as exc:
            print("[refresh] erro em %s: %s" % (d["slug"], exc))
            continue
        contagem[r["acao"]] = contagem.get(r["acao"], 0) + 1
        if r["acao"] != "manter":
            print("[%2d/%d] %-9s %-34s %s" % (i, len(deals), r["acao"],
                                             d["title"][:34], r["motivo"]))
            if aplicar and r["acao"] == "retirar":
                publish.retirar_deal(d["id"])

    print("[refresh] manter=%d atualizar=%d retirar=%d"
          % (contagem.get("manter", 0), contagem.get("atualizar", 0), contagem.get("retirar", 0)))
    if aplicar:
        publish.log_run({
            "started_at": inicio.isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "fetched": len(deals), "approved": contagem.get("manter", 0),
            "written": contagem.get("atualizar", 0),
            "rejected": contagem.get("retirar", 0),
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
