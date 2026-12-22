#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
╔══════════════════════════════════════════════════════════════════════╗
║  OP SCANNER — CardTrader → TCGplayer (ONE PIECE CARD GAME)           ║
║  v1.0 (2026-07-18)                                                   ║
╚══════════════════════════════════════════════════════════════════════╝

Scanner PARALELO ao fluxo Pokémon deste repo (não passa pelo skill /scan),
irmão do dbs_scanner.py (mesmo molde, PR #57): varre expansões de One Piece
no CardTrader (game_id 15) com ofertas AO VIVO do marketplace e compara com
o preço market do TCGplayer via tcgcsv.com (categoria 68 = One Piece EN).

Direção do fluxo: COMPRAR no CardTrader → VENDER/referenciar no TCGplayer US.

Origem: handoff scanners-commons/HANDOFF-ONEPIECE-SCANNER.md (pedido do
operador, 2026-07-17). IDs/schema verificados com API real lá e reconfirmados
em 2026-07-18 nesta implementação.

Diferenças vs Dragon Ball (as pegadinhas do handoff, provadas com dados reais):
  • SELADOS MISTURADOS nos blueprints da expansão (booster box/booster/case,
    fixed_properties vazio) — filtro de SINGLES por collector_number presente,
    com contagem explícita dos pulados (no OP-01: 156 singles vs 9 selados).
  • IDIOMA: o CT vende MUITO One Piece JP — no OP-01, 18% das 15.986 ofertas
    eram jp/zh-CN/kr, TODAS com a chave `onepiece_language` na properties_hash
    (provado 2026-07-18). O filtro genérico de idioma (qualquer chave contendo
    "language" ≠ EN → rejeita) cobre; a categoria 68 do tcgcsv é o catálogo
    INGLÊS, então JP vazando = margem errada — por isso o teste offline trava
    a chave real.
  • Raridade em fixed_properties["onepiece_rarity"]; alt arts são blueprints
    próprios com sufixo no número (OP01-001a/OP01-064b) e tcg_player_id
    próprio (97% de cobertura no OP-01 → join primário domina).
  • DON!! são singles legítimos (têm collector_number); o piso US$10 os corta.

Invariantes herdados da frota:
  • Margem sobre a VENDA: (TCG_BRL − CT_BRL) / TCG_BRL (corte = threshold);
    ROI = (TCG_BRL − CT_BRL) / CT_BRL só informativo — sem taxa embutida.
  • --threshold em FRAÇÃO (0.30 = 30%) — convenção CardTrader/COMC/Selados.
  • Só Near Mint — match EXATO == "Near Mint" na condição da oferta; nunca
    substring. Graded/assinada nunca entra.
  • Nunca inventar preço: sem referência → fica FORA com contagem explícita
    e vai pro sidecar _semref.csv (sem fuzzy por nome).
  • Nunca recomendar compra: buckets são classificação técnica.
  • Entrega = tabela markdown gerada AQUI (build_markdown), 2 links por linha:
    [oferta](cardtrader) · [TCG](tcgplayer).

Join oferta↔referência: DETERMINÍSTICO por blueprint.tcg_player_id ==
productId do tcgcsv; join SECUNDÁRIO (nome EXATO + cauda do número, match
único, só blueprint sem versão) pros raros sem tcg_player_id.

Uso:
    python op_scanner.py --expansions op01 --threshold 0.30
    python op_scanner.py --list-expansions          # códigos disponíveis
    python op_scanner.py --all --threshold 0.30     # catálogo OP inteiro (lento)

Requer CT_JWT (env var ou .env deste repo). Câmbio: --fx OU automático
(open.er-api.com) — sem fonte de câmbio o run FALHA ALTO (nunca chuta).
"""

from __future__ import annotations

from chat_format import reference_price
from ct_economics import low_listing_alert

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

CT_API = "https://api.cardtrader.com/api/v2"
TCGCSV = "https://tcgcsv.com/tcgplayer"
GAME_ID_OP = 15                    # "One Piece Card Game" no CardTrader
TCGCSV_CATEGORIES = (68,)          # 68 = One Piece Card Game (catálogo EN do TCGplayer)
USER_AGENT = "MasterBox-TCG-Scanner/1.0 (contato via cardtrader.com)"
FX_URL = "https://open.er-api.com/v6/latest/USD"
JUNK_RATIO = 0.5                   # oferta < 50% da ref = possível lixo/scam (padrão da frota)
VOLATILE_REF_RATIO = 2.0           # market vs menor anúncio atual divergindo >2× (qualquer direção)
                                   # = referência volátil/fina → COMPRA vira REVISAR (sinal-only)
EXIT_SET_FAILURE = 23              # mesma convenção do cardtrader_scanner.py: expansão(ões) NÃO avaliada(s)
CHECKOUT_MAX_FAILS = 3             # falhas seguidas na conferência de checkout → para de insistir no run
CT_CALL_SLEEP = 0.5                # gentileza com a API do CT

REPO_DIR = Path(__file__).resolve().parent
CACHE_DIR = REPO_DIR / "outputs" / "op_cache"   # NUNCA compartilhar com dbs_cache (categorias diferentes)


# ───────────────────────── segredo / HTTP ─────────────────────────

def clean_secret(value: str) -> str:
    """Remove BOM (U+FEFF), zero-width (U+200B) e espaços — erro nº 1 da frota."""
    return (value or "").replace("﻿", "").replace("​", "").strip()


def get_jwt() -> str:
    jwt = clean_secret(os.environ.get("CT_JWT", ""))
    if not jwt:
        env_file = REPO_DIR / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.strip().startswith("CT_JWT="):
                    jwt = clean_secret(line.split("=", 1)[1])
                    break
    if not jwt:
        sys.exit("ERRO: CT_JWT não configurado (env var ou .env). Nunca rodo sem credencial real.")
    return jwt


def http_json(url: str, headers: dict | None = None, retries: int = 3, timeout: int = 90):
    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=headers or {"User-Agent": USER_AGENT}, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
        except requests.RequestException as exc:  # rede/timeout
            last = repr(exc)
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} falhou após {retries} tentativas: {last}")


# ───────────────────────── câmbio ─────────────────────────

def resolve_rates(fx_flag: float | None) -> dict:
    """Retorna taxas por USD: {"BRL": x, "EUR": y, "USD": 1.0, "_fonte": ...}.
    Com --fx só o BRL é conhecido (ofertas em outras moedas serão puladas com contagem)."""
    if fx_flag:
        return {"BRL": float(fx_flag), "USD": 1.0, "_fonte": f"--fx {fx_flag} (manual)"}
    data = http_json(FX_URL)
    rates = data.get("rates") or {}
    if not rates.get("BRL"):
        raise RuntimeError("Fonte de câmbio sem BRL — abortando (nunca inventar câmbio).")
    out = {k: float(v) for k, v in rates.items()}
    out["_fonte"] = f"open.er-api.com ({data.get('time_last_update_utc', '?')})"
    return out


def to_brl(cents: int, currency: str, rates: dict) -> float | None:
    """Converte preço de oferta para BRL. Moeda sem taxa conhecida → None (pula, conta)."""
    amount = cents / 100.0
    cur = (currency or "").upper()
    if cur == "BRL":
        return amount
    per_usd = rates.get(cur)
    brl_per_usd = rates.get("BRL")
    if per_usd and brl_per_usd:
        return amount / per_usd * brl_per_usd
    return None


# ───────────────────────── CardTrader ─────────────────────────

def fetch_op_expansions(headers: dict) -> list[dict]:
    exps = http_json(f"{CT_API}/expansions", headers)
    return [e for e in exps if e.get("game_id") == GAME_ID_OP]


def fetch_blueprints(exp_id: int, headers: dict) -> list[dict]:
    time.sleep(CT_CALL_SLEEP)
    return http_json(f"{CT_API}/blueprints/export?expansion_id={exp_id}", headers)


def fetch_offers(exp_id: int, headers: dict) -> dict:
    """{blueprint_id(int): [ofertas]} do marketplace ao vivo."""
    time.sleep(CT_CALL_SLEEP)
    raw = http_json(f"{CT_API}/marketplace/products?expansion_id={exp_id}", headers)
    return {int(k): v for k, v in raw.items()}


def fetch_blueprint_offers(bp_id: int, headers: dict) -> list[dict]:
    """Ofertas de UMA carta: este endpoint devolve o preço de CHECKOUT (o por expansão devolve o preço cru)."""
    time.sleep(CT_CALL_SLEEP)
    raw = http_json(f"{CT_API}/marketplace/products?blueprint_id={bp_id}", headers)
    return [o for sub in raw.values() for o in sub] if isinstance(raw, dict) else list(raw or [])


# ───────────────────── filtros de oferta (puros/testáveis) ─────────────────────

_EN_OK = {"", "en", "english"}


def offer_ok(offer: dict) -> bool:
    """NM EXATO + não-graded + não-assinada/alterada + idioma EN (ou ausente) + qty > 0.

    Idioma: no game 15 a chave REAL é `onepiece_language` (provado com as
    15.986 ofertas do OP-01 em 2026-07-18 — valores en/jp/zh-CN/kr); o match
    genérico por "language" na chave cobre e rejeita tudo que não é EN."""
    props = offer.get("properties_hash") or {}
    if props.get("condition") != "Near Mint":
        return False
    if offer.get("graded") or props.get("graded"):
        return False
    if props.get("signed") or props.get("altered"):
        return False
    for key, val in props.items():
        if "language" in str(key).lower():
            if str(val or "").strip().lower() not in _EN_OK:
                return False
    return int(offer.get("quantity") or 0) > 0


def cheapest_offer_brl(offers: list[dict], rates: dict) -> tuple[float, int, int, int] | None:
    """(preço_BRL, qty, nº ofertas válidas, nº puladas por moeda) da oferta NM mais barata."""
    best = None
    valid = skipped_fx = 0
    for o in offers or []:
        if not offer_ok(o):
            continue
        price = o.get("price") or {}
        cents = int(price.get("cents") or 0)
        if cents <= 0 and any(int((x.get("price") or {}).get("cents") or 0) > 0 for x in offers if offer_ok(x)):
            continue                    # oferta sem preço não pode "ganhar" (R$ 0) e esconder a válida
        brl = to_brl(cents, price.get("currency"), rates)
        if brl is None:
            skipped_fx += 1
            continue
        valid += 1
        if best is None or brl < best[0]:
            best = (brl, int(o.get("quantity") or 0))
    if best is None:
        return None
    return (best[0], best[1], valid, skipped_fx)


# ───────────────────────── tcgcsv (referência) ─────────────────────────

def _cached_json(url: str, cache_file: Path, cache_hours: float):
    if cache_hours > 0 and cache_file.exists():
        age_h = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_h < cache_hours:
            return json.loads(cache_file.read_text(encoding="utf-8"))
    data = http_json(url)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    return data


def load_tcg_index(cache_hours: float = 20.0, log=print) -> dict:
    """productId → {"name", "url", "number", "prices": {subTypeName: marketPrice}} (cat 68)."""
    index: dict[int, dict] = {}
    for cat in TCGCSV_CATEGORIES:
        groups = _cached_json(f"{TCGCSV}/{cat}/groups", CACHE_DIR / f"groups_{cat}.json", cache_hours)
        gids = [g["groupId"] for g in groups.get("results", [])]
        log(f"[tcgcsv] categoria {cat}: {len(gids)} grupos")
        for gid in gids:
            prods = _cached_json(f"{TCGCSV}/{cat}/{gid}/products",
                                 CACHE_DIR / f"products_{cat}_{gid}.json", cache_hours)
            prices = _cached_json(f"{TCGCSV}/{cat}/{gid}/prices",
                                  CACHE_DIR / f"prices_{cat}_{gid}.json", cache_hours)
            for p in prods.get("results", []):
                num = next((ed.get("value") for ed in (p.get("extendedData") or [])
                            if ed.get("name") == "Number"), "") or ""
                index[int(p["productId"])] = {"name": p.get("name", ""), "url": p.get("url", ""),
                                              "number": num, "prices": {}, "lows": {}}
            for r in prices.get("results", []):
                pid = int(r["productId"])
                if pid not in index:
                    continue
                sub = r.get("subTypeName") or "?"
                # subtipo sem market fica registrado como None: a impressão EXISTE, só não tem preço
                mkt = r.get("marketPrice")
                if mkt is not None or sub not in index[pid]["prices"]:
                    index[pid]["prices"][sub] = float(mkt) if mkt is not None else None
                if r.get("lowPrice") is not None:
                    index[pid]["lows"][sub] = float(r["lowPrice"])
    return index


def pick_subtype(version: str | None, prices: dict) -> tuple[str, float] | None:
    """Escolhe o subtipo TCGplayer coerente com a versão do blueprint CT.
    1 subtipo → ele; 'foil' na versão → Foil/Holofoil; senão Normal. Vários e nenhum deles certo → None.
    Sem market price NO SUBTIPO CERTO → None (nunca o preço de outro acabamento)."""
    avail = {k: v for k, v in (prices or {}).items() if v is not None}
    if not avail:
        return None
    if len(prices) == 1:
        return next(iter(avail.items()))
    ver = re.sub(r"non[\s-]*(?:holo)?foil", "", (version or "").lower())
    if "foil" in ver:
        for k in ("Foil", "Holofoil"):
            if k in prices:
                return (k, avail[k]) if k in avail else None
    if "Normal" in prices:
        return ("Normal", avail["Normal"]) if "Normal" in avail else None
    return None                         # ex.: Foil + Holofoil sem a versão dizer qual: não se escolhe por ordem alfabética


# ───────────────────────── linha / classificação ─────────────────────────

def _norm_name(s: str) -> str:
    return " ".join((s or "").casefold().split())


def _num_tail(s: str) -> str:
    """Cauda do número de coleção p/ casar convenções: 'OP01-064' e '064' → '64'.
    Sufixo de alt art é preservado ('OP01-064b' → '64B' ≠ '64' — nunca colapsa
    a alt art na base)."""
    s = (s or "").strip().upper()
    tail = s.split("-")[-1] if s else ""
    return tail.lstrip("0") or tail


def _prefix_conflict(a: str, b: str) -> bool:
    """Os dois números trazem prefixo de set ("OP01-064") e os prefixos são diferentes?"""
    pa, pb = ((s or "").strip().upper().rpartition("-")[0] for s in (a, b))
    return bool(pa and pb and pa != pb)


def is_single(bp: dict) -> bool:
    """Singles têm collector_number; selados/acessórios vêm MISTURADOS nos
    blueprints da expansão com fixed_properties vazio (booster box, booster,
    case, premium box…). Provado no OP-01 (156 singles vs 9 selados) e no
    game 9 (fuspromo: 31 packs; csvol2: o box 'Collector's Selection Vol.2'
    que vazou na entrega do scan DBS). Filtrar aqui é o que impede selado com
    tcg_player_id de virar 'carta' na tabela."""
    return bool((bp.get("fixed_properties") or {}).get("collector_number"))


def build_secondary_index(tcg_index: dict) -> dict:
    """(nome normalizado, cauda do número) → {productIds}. Base do join SECUNDÁRIO
    para blueprint sem tcg_player_id: nome EXATO + número, match ÚNICO obrigatório
    — nunca fuzzy (lição da frota). Colisão (ex. reprint com mesmo nome+número em
    2 grupos) fica ambígua e NÃO casa."""
    sec: dict = {}
    for pid, info in tcg_index.items():
        num = info.get("number") or ""
        if not num or not info.get("name"):
            continue
        sec.setdefault((_norm_name(info["name"]), _num_tail(num)), set()).add(pid)
    return sec


def ref_volatile(market_usd: float, low_usd: float | None) -> bool:
    """Referência volátil: menor anúncio ATUAL do TCGplayer diverge do market price
    em >2× em QUALQUER direção (caso real DBS: Bulma SB01-057 market US$506 vs
    menor anúncio US$2.000). Sinal-only: rebaixa COMPRA→REVISAR, nunca muda
    margem/preço."""
    if not low_usd or low_usd <= 0 or market_usd <= 0:
        return False
    ratio = max(market_usd, low_usd) / min(market_usd, low_usd)
    return ratio > VOLATILE_REF_RATIO


def carta_label(bp: dict) -> str:
    name = bp.get("name", "").strip()
    ver = (bp.get("version") or "").strip()
    num = ((bp.get("fixed_properties") or {}).get("collector_number") or "").strip()
    label = name
    if ver:
        label += f" ({ver})"
    if num and num.lower() not in label.lower():
        label += f" {num}"
    return label


def margem_venda_roi(ct_brl: float, tcg_brl: float) -> tuple[float | None, float | None]:
    """(margem sobre a VENDA, ROI sobre a COMPRA). Ct ou tcg ≤ 0 → (None, None).
    Corte (threshold) vale para a margem sobre a venda; ROI é só informativo."""
    if ct_brl <= 0 or tcg_brl <= 0:
        return None, None
    return (tcg_brl - ct_brl) / tcg_brl, (tcg_brl - ct_brl) / ct_brl


def classify(margin: float, ct_brl: float, tcg_brl: float, threshold: float) -> tuple[str, str]:
    """(bucket, flag). Buckets: compra | revisar | quase | resto."""
    junk = ct_brl < JUNK_RATIO * tcg_brl
    if margin >= threshold:
        if junk:
            return "revisar", "⚠️ possível lixo (<50% da ref)"
        return "compra", ""
    if margin >= threshold / 2:
        return "quase", "abaixo do limiar"
    return "resto", ""


def build_rows(expansion: dict, blueprints: list[dict], offers_by_bp: dict,
               tcg_index: dict, rates: dict, min_price_usd: float,
               sec_index: dict | None = None) -> tuple[list[dict], dict, list[dict]]:
    """Cruza blueprints × ofertas × referência.
    Retorna (linhas, contadores honestos, sem_ref) — sem_ref lista todo blueprint
    SINGLE com oferta NM viva que ficou sem referência TCG, com o motivo: nada
    some em silêncio (vai pro sidecar _semref.csv para conferência manual).
    Selados/acessórios (sem collector_number) são pulados ANTES de tudo, com
    contagem própria — booster box nunca vira linha."""
    stats = {"blueprints": 0, "selados_pulados": 0, "sem_oferta_nm": 0,
             "sem_ref_tcg": 0, "abaixo_piso": 0, "avaliadas": 0,
             "ofertas_moeda_pulada": 0, "resgatadas_join2": 0,
                   "sem_preco_valido": 0}
    brl_per_usd = rates["BRL"]
    rows = []
    semref: list[dict] = []
    for bp in blueprints:
        stats["blueprints"] += 1
        if not is_single(bp):
            stats["selados_pulados"] += 1
            continue
        cheapest = cheapest_offer_brl(offers_by_bp.get(int(bp["id"]), []), rates)
        if cheapest is None:
            stats["sem_oferta_nm"] += 1
            continue
        ct_brl, qty, n_valid, skipped_fx = cheapest
        stats["ofertas_moeda_pulada"] += skipped_fx
        tcg_pid = bp.get("tcg_player_id")
        product = tcg_index.get(int(tcg_pid)) if tcg_pid else None
        chosen = pick_subtype(bp.get("version"), product["prices"]) if product else None
        join_via = "tcg_player_id"
        amb = 0
        if chosen is None and sec_index is not None and not bp.get("version"):
            # resgate: nome EXATO + cauda do número, match ÚNICO, só blueprint SEM
            # versão (evita casar variante errada — Alt Art/Manga nunca entram aqui)
            num = (bp.get("fixed_properties") or {}).get("collector_number") or ""
            cands = sec_index.get((_norm_name(bp.get("name")), _num_tail(num))) or set()
            # prefixo de set declarado nos DOIS lados tem de ser o mesmo (OP01-001 nunca casa com ST01-001)
            cands = {c for c in cands if not _prefix_conflict(num, tcg_index[c].get("number"))}
            amb = len(cands)
            if amb == 1:
                product = tcg_index[next(iter(cands))]
                chosen = pick_subtype(None, product["prices"])
                if chosen is not None:
                    join_via = "nome+numero(unico)"
                    stats["resgatadas_join2"] += 1
        if chosen is None:
            stats["sem_ref_tcg"] += 1
            if not tcg_pid:
                motivo = "tcg_player_id vazio no blueprint CT"
            elif product is None:
                motivo = "productId fora do índice tcgcsv"
            elif sum(v is not None for v in product["prices"].values()) > 1:
                motivo = "mais de um acabamento na referência e a versão da oferta não diz qual"
            else:
                motivo = "produto tcgcsv sem market price"
            if amb > 1:
                motivo += f" | join secundário ambíguo ({amb} produtos)"
            semref.append({"set": expansion.get("name", ""), "carta": carta_label(bp),
                           "ct_brl": round(ct_brl, 2), "motivo": motivo,
                           "oferta_url": f"https://www.cardtrader.com/cards/{bp['id']}"})
            continue
        subtype, tcg_usd = chosen
        if tcg_usd < min_price_usd:
            stats["abaixo_piso"] += 1
            continue
        tcg_low = (product.get("lows") or {}).get(subtype)
        tcg_brl = tcg_usd * brl_per_usd
        margin, roi = margem_venda_roi(ct_brl, tcg_brl)
        if margin is None:
            stats["sem_preco_valido"] += 1
            print(f"AVISO sem preço válido: {carta_label(bp)} ({expansion.get('name', '')}) "
                  f"ct_brl={ct_brl:.2f} tcg_usd={tcg_usd:.2f} — fora da tabela, contado no rodapé",
                  file=sys.stderr, flush=True)
            continue
        stats["avaliadas"] += 1
        rows.append({
            "carta": carta_label(bp),
            "set": expansion.get("name", ""),
            "raridade": (bp.get("fixed_properties") or {}).get("onepiece_rarity") or "—",
            "bp_id": int(bp["id"]), "preco_ct": "scan",
            "ct_brl": ct_brl, "tcg_usd": tcg_usd, "tcg_brl": tcg_brl,
            "tcg_low_usd": tcg_low, "ref_volatil": ref_volatile(tcg_usd, tcg_low),
            "dif_brl": tcg_brl - ct_brl, "margem": margin, "roi": roi,
            "qtd": qty, "ofertas_nm": n_valid, "subtipo": subtype, "join": join_via,
            "oferta_url": f"https://www.cardtrader.com/cards/{bp['id']}",
            "tcg_url": product["url"],
        })
    return rows, stats, semref


def confirm_checkout(rows: list[dict], rates: dict, threshold: float, fetch, stats: dict) -> None:
    """Refaz, com o preço de CHECKOUT (por carta), a conta das linhas que passariam no corte. O preço por expansão é
    cru: no Pokémon o checkout saiu ~17,6% acima dele. Não confirmou (erro, oferta sumiu) → `checkout_alerta`
    e a linha vai a REVISAR; nunca some. `fetch(bp_id)` = ofertas da carta (injetável nos testes)."""
    for r in rows:
        if r["margem"] < threshold:
            continue
        if stats.get("_falhas_seguidas", 0) >= CHECKOUT_MAX_FAILS:
            r["checkout_alerta"] = "preço de checkout não conferido (API da CardTrader falhando neste run)"
            stats["checkout_nao_conferido"] = stats.get("checkout_nao_conferido", 0) + 1
            continue
        try:
            best = cheapest_offer_brl(fetch(r["bp_id"]), rates)
            stats["_falhas_seguidas"] = 0
        except Exception as exc:  # noqa: BLE001 — falha de rede/API: rotulada na linha, nunca silenciosa
            stats["_falhas_seguidas"] = stats.get("_falhas_seguidas", 0) + 1
            r["checkout_alerta"] = f"preço de checkout não conferido ({type(exc).__name__})"
            stats["checkout_nao_conferido"] = stats.get("checkout_nao_conferido", 0) + 1
            continue
        margin, roi = margem_venda_roi(best[0], r["tcg_brl"]) if best else (None, None)
        if margin is None:
            r["checkout_alerta"] = "oferta não encontrada na conferência de checkout (pode ter sido vendida)"
            stats["checkout_nao_conferido"] = stats.get("checkout_nao_conferido", 0) + 1
            continue
        r.update(ct_scan_brl=r["ct_brl"], ct_brl=best[0], qtd=best[1], ofertas_nm=best[2],
                 margem=margin, roi=roi, dif_brl=r["tcg_brl"] - best[0], preco_ct="checkout")
        stats["checkout_conferido"] = stats.get("checkout_conferido", 0) + 1


# ───────────────────────── entrega ─────────────────────────

def fmt_brl(v: float) -> str:
    return f"R${v:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


HEADER = "| # | Margem venda % | ROI aquisição % | CT R$ | TCG US$ | Dif | Carta | Set | Raridade | Cond | Qtd | Links |"
SEP = "|---|---|---|---|---|---|---|---|---|---|---|---|"


def _table(rows: list[dict], bold: bool, with_flag: bool = False) -> list[str]:
    """Tabela canônica; o bucket REVISAR ganha coluna Flag com o MOTIVO por linha
    (possível lixo vs referência volátil), no estilo da entrega do CT Pokémon."""
    if with_flag:
        out = ["| # | Margem venda % | ROI aquisição % | CT R$ | TCG US$ | Dif | Carta | Set | Raridade | Cond | Qtd | Flag | Links |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    else:
        out = [HEADER, SEP]
    for i, r in enumerate(rows, 1):
        marg = f"{r['margem'] * 100:.1f}%"
        roi_s = f"{r['roi'] * 100:.1f}%"
        if bold:
            marg = f"**{marg}**"
        links = f"[oferta]({r['oferta_url']}) · [TCG]({r['tcg_url']})"
        # '|' literal dentro de célula (ex. versão "Alternate Art | Fixed Reprint")
        # quebra a tabela
        carta = str(r['carta']).replace("|", "\\|")
        flag_txt = str(r.get('flag') or '—').replace("|", "\\|")
        flag_col = f"{flag_txt} | " if with_flag else ""
        out.append(
            f"| {i} | {marg} | {roi_s} | {fmt_brl(r['ct_brl'])} | {reference_price(format(r['tcg_usd'], '.2f'), r.get('tcg_url'))} | "
            f"{fmt_brl(r['dif_brl'])} | {carta} | {r['set']} | {r['raridade']} | NM | "
            f"{r['qtd']} | {flag_col}{links} |"
        )
    return out


def build_markdown(rows: list[dict], stats: dict, meta: dict) -> str:
    """Entrega canônica (padrão MYP): buckets COMPRA / REVISAR / QUASE + contagens honestas."""
    threshold = meta["threshold"]
    buckets = {"compra": [], "revisar": [], "quase": [], "resto": []}
    for r in rows:
        bucket, flag = classify(r["margem"], r["ct_brl"], r["tcg_brl"], threshold)
        if bucket == "compra" and r.get("ref_volatil"):
            low = r.get("tcg_low_usd")
            bucket = "revisar"
            flag = f"⚠️ ref volátil (menor anúncio US${low:.2f} vs market US${r['tcg_usd']:.2f})"
        if bucket == "compra" and r.get("tcg_low_usd") and r.get("tcg_usd"):
            low_alert = low_listing_alert(r["ct_brl"] * r["tcg_usd"] / r["tcg_brl"], r["tcg_usd"], r["tcg_low_usd"])
            if low_alert:
                bucket, flag = "revisar", f"⚠️ {low_alert}"
        if bucket == "compra" and r.get("checkout_alerta"):
            bucket, flag = "revisar", f"⚠️ {r['checkout_alerta']}"
        r["flag"] = flag
        buckets[bucket].append(r)
    for b in buckets.values():
        b.sort(key=lambda x: -x["margem"])

    out = [f"## Scan ONE PIECE CardTrader → TCGplayer — {meta['data']}", ""]
    if meta.get("parcial"):
        out.append(f"⏳ **PARCIAL — {meta['parcial']} expansões varridas** (entrega incremental; "
                   f"a tabela cresce a cada expansão concluída).")
        out.append("")
    if meta.get("falhas"):
        out.append(f"⚠️ **{len(meta['falhas'])} expansão(ões) NÃO avaliada(s) por falha operacional: "
                   f"{', '.join(meta['falhas'])}** — tentar de novo; a ausência de deals nelas não significa nada.")
        out.append("")
    out.append(
        f"Expansões: **{meta['expansoes']}** · Referência: TCGplayer market via tcgcsv.com "
        f"(categoria 68 EN, dump {meta.get('tcg_dump', 'n/d')}) · "
        f"Câmbio: US$1 = R${meta['fx']:.4f} ({meta['fx_fonte']}) · "
        f"Threshold: {threshold:.2f} (fração = {threshold * 100:.0f}%) · Piso ref: US${meta['min_price_usd']:.2f} · "
        f"Margem venda = (TCG R$ − CT R$) ÷ TCG R$ · ROI = (TCG R$ − CT R$) ÷ CT R$ (informativo) · sem taxas · Ofertas: menor NM/EN não-graded AO VIVO"
    )
    out.append("")
    out.append(
        f"Cobertura honesta: {stats['blueprints']} blueprints · "
        f"{stats.get('selados_pulados', 0)} selados/acessórios pulados (sem collector_number — booster box nunca vira linha) · "
        f"{stats['sem_oferta_nm']} sem oferta NM · "
        f"{stats['sem_ref_tcg']} sem referência TCG (join `tcg_player_id` vazio ou sem market price — ficam FORA, nunca inventamos) · "
        f"{stats.get('resgatadas_join2', 0)} com referência recuperada pelo join secundário "
        f"(nome+número, match único; contadas antes do piso) · "
        f"{stats['abaixo_piso']} abaixo do piso · {stats.get('sem_preco_valido', 0)} sem preço válido (ct ou ref ≤ 0) · "
        f"**{stats['avaliadas']} avaliadas**"
    )
    if stats.get("checkout_conferido") or stats.get("checkout_nao_conferido"):
        out.append(f"Preço de checkout (por carta) conferido em {stats.get('checkout_conferido', 0)} linha(s) que passavam no "
                   f"corte; {stats.get('checkout_nao_conferido', 0)} sem conferência (vão a REVISAR). As demais linhas usam o "
                   f"preço cru do scan, que costuma ser menor que o do checkout.")
    if stats.get("ofertas_moeda_pulada"):
        out.append(f"⚠️ {stats['ofertas_moeda_pulada']} ofertas puladas por moeda sem câmbio conhecido.")
    out.append("")

    out.append(f"### 🟢 COMPRA (margem ≥ {threshold * 100:.0f}%) — {len(buckets['compra'])}")
    out.append("")
    if buckets["compra"]:
        out.extend(_table(buckets["compra"], bold=True))
    else:
        out.append("Nenhum item atinge o corte.")
    out.append("")

    if buckets["revisar"]:
        out.append(f"### 🚨 REVISAR — validar manualmente (possível lixo/scam, referência volátil OU checkout não conferido) — {len(buckets['revisar'])}")
        out.append("")
        out.extend(_table(buckets["revisar"], bold=False, with_flag=True))
        out.append("")

    out.append(f"### 🔎 Quase (entre {threshold * 50:.0f}% e {threshold * 100:.0f}%) — {len(buckets['quase'])}")
    out.append("")
    if buckets["quase"]:
        out.extend(_table(buckets["quase"], bold=False))
    else:
        out.append("Nenhum.")
    out.append("")
    out.append(f"_{len(buckets['resto'])} linhas avaliadas abaixo de {threshold * 50:.0f}% ficaram fora da tabela do chat "
               f"(sem corte silencioso: TODAS estão no CSV ao lado do .md)._")
    return "\n".join(out)


def write_csv(rows: list[dict], path: Path) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    cols = ["margem", "roi", "ct_brl", "preco_ct", "ct_scan_brl", "tcg_usd", "tcg_low_usd", "ref_volatil", "tcg_brl", "dif_brl", "carta", "set", "raridade", "join",
            "qtd", "ofertas_nm", "subtipo", "flag", "oferta_url", "tcg_url"]
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda x: -x["margem"]):
            w.writerow(r)


def write_semref(semref: list[dict], path: Path) -> None:
    """Sidecar de honestidade: singles com oferta NM viva mas SEM referência TCG."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["set", "carta", "ct_brl", "motivo", "oferta_url"])
        w.writeheader()
        for r in semref:
            w.writerow(r)


# ───────────────────────── main ─────────────────────────

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Scanner One Piece: CardTrader → TCGplayer")
    ap.add_argument("--expansions", nargs="*", default=[],
                    help="códigos de expansão do CT (ex.: op01 op05 opeb01)")
    ap.add_argument("--all", action="store_true", help="todas as expansões One Piece do CT (lento)")
    ap.add_argument("--list-expansions", action="store_true", help="lista códigos e sai")
    ap.add_argument("--threshold", type=float, default=0.30,
                    help="margem mínima em FRAÇÃO (0.30 = 30%%; convenção CT/COMC/Selados)")
    ap.add_argument("--min-price-usd", type=float, default=10.0,
                    help="piso de relevância da referência TCG (frota: ~US$10 p/ singles)")
    ap.add_argument("--fx", type=float, default=None, help="câmbio USD→BRL manual (senão: open.er-api.com)")
    ap.add_argument("--cache-hours", type=float, default=0.0, help="TTL do cache tcgcsv (0 = sem cache)")
    ap.add_argument("--no-checkout", action="store_true",
                    help="não conferir o preço de checkout (por carta) das linhas que passam no corte")
    ap.add_argument("--out", default=None, help="prefixo de saída (default outputs/op_scan_<ts>)")
    args = ap.parse_args(argv)

    if args.threshold > 1.5:
        sys.exit(f"ERRO: --threshold aqui é FRAÇÃO (0.30 = 30%). Recebi {args.threshold} — "
                 f"isso seria {args.threshold * 100:.0f}%. (Pegadinha nº 1 da frota.)")

    headers = {"Authorization": f"Bearer {get_jwt()}", "User-Agent": USER_AGENT}
    print("[ct] baixando expansões One Piece…")
    exps = fetch_op_expansions(headers)
    by_code = {e.get("code"): e for e in exps}

    if args.list_expansions:
        for e in sorted(exps, key=lambda x: x.get("code") or ""):
            print(f"{e.get('code'):<12} {e.get('name')}")
        return 0

    if args.all:
        # mais novas primeiro: parciais entregam cedo onde os deals costumam morar
        targets = sorted(exps, key=lambda e: -(e.get("id") or 0))
    else:
        if not args.expansions:
            sys.exit("ERRO: informe --expansions <codes> (ou --all, ou --list-expansions).")
        missing = [c for c in args.expansions if c not in by_code]
        if missing:
            sys.exit(f"ERRO: expansões não encontradas no CT: {missing} (use --list-expansions).")
        targets = [by_code[c] for c in args.expansions]

    rates = resolve_rates(args.fx)
    print(f"[fx] US$1 = R${rates['BRL']:.4f} ({rates['_fonte']})")
    print("[tcgcsv] carregando índice de referência (cat 68)…")
    tcg_index = load_tcg_index(cache_hours=args.cache_hours)
    sec_index = build_secondary_index(tcg_index)
    print(f"[tcgcsv] {len(tcg_index)} produtos indexados ({len(sec_index)} chaves de join secundário)")

    try:
        tcg_dump = requests.get("https://tcgcsv.com/last-updated.txt",
                                headers={"User-Agent": USER_AGENT}, timeout=15).text.strip()
    except requests.RequestException:
        tcg_dump = "n/d"

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = Path(args.out) if args.out else REPO_DIR / "outputs" / f"op_scan_{stamp}"
    prefix.parent.mkdir(parents=True, exist_ok=True)
    md_path = prefix.with_suffix(".md")

    meta = {
        "data": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "expansoes": (", ".join(e.get("code") or "?" for e in targets)
                      if len(targets) <= 12 else f"{len(targets)} expansões One Piece (--all)"),
        "fx": rates["BRL"], "fx_fonte": rates["_fonte"],
        "threshold": args.threshold, "min_price_usd": args.min_price_usd,
        "tcg_dump": tcg_dump,
    }

    all_rows: list[dict] = []
    all_semref: list[dict] = []
    total_stats = {"blueprints": 0, "selados_pulados": 0, "sem_oferta_nm": 0,
                   "sem_ref_tcg": 0, "abaixo_piso": 0, "avaliadas": 0,
                   "ofertas_moeda_pulada": 0, "resgatadas_join2": 0,
                   "sem_preco_valido": 0}
    for i, exp in enumerate(targets, 1):
        print(f"[scan] ({i}/{len(targets)}) {exp.get('code')} — {exp.get('name')}…", flush=True)
        try:
            bps = fetch_blueprints(exp["id"], headers)
            offers = fetch_offers(exp["id"], headers)
            rows, stats, semref = build_rows(exp, bps, offers, tcg_index, rates, args.min_price_usd,
                                             sec_index=sec_index)
        except Exception as exc:  # noqa: BLE001 — uma expansão com falha não derruba as demais; sai NÃO avaliada
            print(f"ERRO: {exp.get('code')} NÃO avaliada: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            meta.setdefault("falhas", []).append(exp.get("code") or "?")
            rows, stats, semref = [], dict.fromkeys(total_stats, 0), []
        for k in stats:
            total_stats[k] += stats[k]
        total_stats["_falhas_seguidas"] = 0      # uma queda da API numa expansão não desliga a conferência das próximas
        if not args.no_checkout:
            confirm_checkout(rows, rates, args.threshold, lambda b: fetch_blueprint_offers(b, headers), total_stats)
        all_rows.extend(rows)
        all_semref.extend(semref)
        # entrega PARCIAL cumulativa a cada expansão — run longo nunca fica mudo
        meta["parcial"] = f"{i}/{len(targets)}" if i < len(targets) else None
        md_path.write_text(build_markdown(all_rows, total_stats, meta), encoding="utf-8")
        write_csv(all_rows, prefix.with_suffix(".csv"))
        write_semref(all_semref, Path(str(prefix) + "_semref.csv"))
        print(f"       {stats['avaliadas']} avaliadas / {stats['blueprints']} blueprints "
              f"(acum.: {total_stats['avaliadas']} avaliadas) → parcial em {md_path}", flush=True)

    md = md_path.read_text(encoding="utf-8")
    print("\n" + md)
    print(f"\n[out] {md_path} + {prefix.with_suffix('.csv')} + {Path(str(prefix) + '_semref.csv')}")
    if meta.get("falhas"):
        print(f"ERRO: expansões NÃO avaliadas (tentar de novo): {', '.join(meta['falhas'])}", file=sys.stderr)
        return EXIT_SET_FAILURE
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
