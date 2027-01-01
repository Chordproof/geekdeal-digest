"""Sinal de procura: o que o publico realmente joga.

Duas fontes oficiais da Valve, gratuitas e sem chave:

  GetMostPlayedGames   -> os 100 jogos mais jogados agora, com o pico do dia
  featuredcategories   -> mais vendidos, promocoes, lancamentos

Cruzado com as nossas ofertas, isso responde a pergunta que o visitante faz
antes de comprar: "esse jogo e' bom / tem gente jogando?". Sem isso o site
ordena so por porcentagem de desconto, que premeia jogo esquecido de $2 com
-95% e esconde Cyberpunk 2077 com -70%.

Guarda o resultado em pipeline/state/steam_rank.json, que o workflow devolve ao
repositorio, para o refresh.py e o site usarem sem bater na API de novo.
"""
from __future__ import annotations

import datetime
import json
import os
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

MAIS_JOGADOS = "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/"
VITRINE = "https://store.steampowered.com/api/featuredcategories?cc=us&l=en"

STATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "state", "steam_rank.json")


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def coletar():
    """Devolve {appid: {rank, peak, sellers, specials, new}}."""
    dados = {}

    try:
        ranks = _get(MAIS_JOGADOS).get("response", {}).get("ranks", [])
        for r in ranks:
            appid = str(r.get("appid") or "")
            if not appid:
                continue
            dados.setdefault(appid, {})["rank"] = int(r.get("rank") or 0)
            dados[appid]["peak"] = int(r.get("peak_in_game") or 0)
        print("[rank] %d jogos no ranking de mais jogados" % len(ranks))
    except Exception as exc:
        print("[rank] mais jogados falhou: %s" % exc)

    try:
        fc = _get(VITRINE)
        for sec, chave in (("top_sellers", "sellers"),
                           ("specials", "specials"),
                           ("new_releases", "new")):
            itens = (fc.get(sec) or {}).get("items") or []
            for pos, it in enumerate(itens, 1):
                appid = str(it.get("id") or "")
                if not appid:
                    continue
                dados.setdefault(appid, {})[chave] = pos
            print("[rank] %s: %d itens" % (sec, len(itens)))
    except Exception as exc:
        print("[rank] vitrine falhou: %s" % exc)

    return dados


def score(dados, appid):
    """0-100. Peso maior para quem tem gente jogando de verdade.

    O ranking de mais jogados e' o sinal mais honesto de procura: e' medido pela
    Valve, nao e' curadoria nossa nem desconto. Mais vendidos e' o segundo.
    """
    if not appid:
        return None
    d = dados.get(str(appid))
    if not d:
        return None

    pontos = 0.0

    rank = d.get("rank")
    if rank:
        # rank 1 -> 60 pontos ; rank 100 -> 0
        pontos += max(0.0, 60.0 * (1 - (rank - 1) / 99.0))

    if d.get("peak"):
        # 1 milhao de jogadores simultaneos -> 25 pontos
        pontos += min(25.0, 25.0 * d["peak"] / 1_000_000.0)

    if d.get("sellers"):
        pontos += max(0.0, 15.0 * (1 - (d["sellers"] - 1) / 10.0))

    if d.get("specials"):
        pontos += max(0.0, 10.0 * (1 - (d["specials"] - 1) / 10.0))

    if d.get("new"):
        pontos += max(0.0, 5.0 * (1 - (d["new"] - 1) / 30.0))

    return round(min(100.0, pontos), 1)


def carregar():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def gravar(dados):
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as f:
            json.dump({"atualizado_em": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                       "jogos": dados}, f)
    except OSError as exc:
        print("[rank] nao consegui gravar: %s" % exc)


if __name__ == "__main__":
    d = coletar()
    gravar(d)
    print("total de jogos com sinal:", len(d))
    top = sorted(d.items(), key=lambda kv: kv[1].get("rank") or 999)[:5]
    for appid, v in top:
        print("  appid %-9s rank %-4s pico %-9s score %s"
              % (appid, v.get("rank"), v.get("peak"), score(d, appid)))
