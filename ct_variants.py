"""ct_variants.py - variante (edicao, acabamento) da oferta CardTrader e casamento
com as chaves de preco dos providers (spec-estrutural D1). Modulo PURO: sem rede,
sem estado.

Regra dura (dono, 2026-11-24): correspondencia EXATA de edicao e acabamento. Nenhuma
referencia de preco e associada a variante incompativel; sem chave compativel ->
INCOMPATIVEL (nunca um palpite) e o chamador nao recomenda compra.
"""
from __future__ import annotations

import difflib
import math
import re
import unicodedata
from typing import NamedTuple, Optional

PRICE_LOGIC_VERSION = "4"

OK = "OK"
INCOMPATIVEL = "VARIANTE_INCOMPATIVEL"
NAO_ENCONTRADA = "CARTA_NAO_ENCONTRADA"
SEM_PRECO = "CARTA_SEM_PRECO"  # encontrada, mas nenhuma chave com market utilizavel
DESCONHECIDO = "desconhecido"

# Vocabulario de edicao/acabamento (importar daqui; nao redefinir em outros modulos).
ED_1ST, ED_UNL, ED_NONE = "1st", "unl", ""  # ED_NONE = carta sem divisao de edicao
FIN_NORMAL, FIN_HOLO, FIN_REVERSE = "normal", "holo", "reverse"

# Rotulos exibidos nas colunas `Edição` / `Acabamento` do XLSX do scanner (o postprocess le
# daqui). ED_NONE_LABEL = valor PROPRIO p/ carta sem divisao de edicao (moderno, EX, e-Card):
# distinto de "Unlimited" e da celula vazia (= "nao informada").
ED_NONE_LABEL = "Sem divisão de edição"
FIN_LABELS = {FIN_NORMAL: "Normal", FIN_HOLO: "Holo", FIN_REVERSE: "Reverse"}

# chave pokemontcg.io -> (edicao, acabamento). So grafias vistas em dado real
# (pokemontcg.io neo1/ex1; "1stEditionNormal" nunca apareceu: fora).
PTCG_KEY_TO_CANON = {
    "normal": (ED_NONE, FIN_NORMAL),
    "holofoil": (ED_NONE, FIN_HOLO),
    "reverseHolofoil": (ED_NONE, FIN_REVERSE),
    "1stEdition": (ED_1ST, FIN_NORMAL),
    "1stEditionHolofoil": (ED_1ST, FIN_HOLO),
    "unlimited": (ED_UNL, FIN_NORMAL),
    "unlimitedHolofoil": (ED_UNL, FIN_HOLO),
}

# subTypeName do tcgcsv -> chave no vocabulario pokemontcg.io. Os 7 abaixo sao TODOS
# os subTypeName vistos em tcgcsv 604/605/635/1372/1374/1396/1663/23473 (2026-11-24).
TCGCSV_SUBTYPE_TO_VARIANT = {
    "Normal": "normal",
    "Holofoil": "holofoil",
    "Reverse Holofoil": "reverseHolofoil",
    "1st Edition": "1stEdition",
    "1st Edition Holofoil": "1stEditionHolofoil",
    "Unlimited": "unlimited",
    "Unlimited Holofoil": "unlimitedHolofoil",
}


class Match(NamedTuple):
    key: Optional[str]      # chave original do provider (None se nao casou)
    status: str             # OK | INCOMPATIVEL | NAO_ENCONTRADA | SEM_PRECO
    reason: str
    canon: Optional[tuple]  # (edicao, acabamento) da chave casada, p/ o chamador auditar


def tcgcsv_variant(subtype) -> str:
    """subTypeName do tcgcsv -> chave ptcg, ou DESCONHECIDO (nunca KeyError)."""
    if not isinstance(subtype, str):
        return DESCONHECIDO
    return TCGCSV_SUBTYPE_TO_VARIANT.get(subtype, DESCONHECIDO)


def map_tcgcsv_prices(rows) -> tuple[dict, list]:
    """Linhas de preco do tcgcsv ({subTypeName, marketPrice}) -> ({chave_ptcg: {"market"}},
    [subTypeName ignorados])."""
    prices, ignored = {}, []
    for r in rows or []:
        sub = r.get("subTypeName") if isinstance(r, dict) else None
        key = tcgcsv_variant(sub)
        if key == DESCONHECIDO:
            ignored.append(sub)
        else:
            add_price_row(prices, key, sub, {"market": r.get("marketPrice")})
    return prices, ignored


def add_price_row(variants: dict, key: str, sub, row: dict) -> None:
    """B1j: o MESMO subTypeName duas vezes no mesmo produto. Preços iguais = uma linha; preços diferentes =
    chave AMBÍGUA (market None + `ambiguous`): nunca last-wins."""
    old = variants.get(key)
    if old is None or old.get("ambiguous") is None and old.get("market") == row.get("market"):
        variants[key] = row if old is None else old
        return
    if old.get("ambiguous"):
        return
    variants[key] = {"market": None, "low": None, "mid": None,
                     "ambiguous": f"referência ambígua: o produto tem 2 linhas '{sub}' com preços diferentes "
                                  f"({old.get('market')}; {row.get('market')})"}


_NON_HOLO = re.compile(r"non[\s_-]*holo")
_WORDS = re.compile(r"[a-z0-9]+")

# Raridades holo-POR-NATUREZA: em dado real do tcgcsv (150 grupos, 2026-11-24;
# tests/fixtures/variants/rarity_evidence.json) TODAS as cartas com a raridade tem so
# chave holofoil entre as nao-reverse (0 excecao, >=5 cartas). Grafia tcgcsv, minuscula.
# Raridade com excecao (Ultra/Secret Rare, Promo, Rare) fica fora ou depende de era.
HOLO_NATURAL_NAMES = (
    "illustration rare", "special illustration rare", "hyper rare", "ace spec rare",
    "double rare", "shiny rare", "rainbow rare", "radiant rare", "amazing rare",
    "rare break", "rare ace", "prism rare", "shiny ultra rare", "mega hyper rare",
    "mega attack rare", "classic collection",
)
# Grafias de ptcg.io com palavras diferentes das do tcgcsv (alias por nome; a ordem
# de palavras ja e normalizada pelo conjunto de palavras).
_ALIASES = {"rare prism star": "prism rare",
            # grafia REAL da CardTrader (leitura 2026-11-24, fst 266/270/271): "Illustraion"
            "special illustraion rare": "special illustration rare"}
# Sets em que TODA carta é holofoil. Evidência (tcgcsv grupo 2409, 2026-11-24; ver
# tests/fixtures/variants/b1e_evidence.json): 18/18 cartas só têm chave Holofoil (0 Normal,
# 0 Reverse) e a CardTrader rotula as 18 como "Promo" (inconclusivo). Só `det`.
HOLO_ONLY_SETS = {"det": "Detective Pikachu: 18/18 cartas só têm Holofoil no TCGplayer"}
# Ultra/Secret Rare: tem excecao so ate esta data (ultima excecao observada: Ultra
# 2005-05-09 EX Emerald; Secret 2016-11-02 XY Evolutions). Daqui em diante, 0 excecao.
# B1f: Secret Rare: dado real (tcgcsv, 43 groups, 2026-11-24; tests/fixtures/variants/b1f_secret_evidence.json)
# = 0 exceção de 2008-11-05 (Stormfront) a 2016-08-03; as exceções são Skyridge, FRLG, Deoxys (antes)
# e XY Evolutions (2016-11-02, 5/5 só Normal) -> o corte vira 2008-11-05 e `evo` é exceção por set.
HOLO_FROM = {"ultra rare": "2005-05-10", "secret rare": "2008-11-05"}
HOLO_FROM_EXCEPT_SETS = {"secret rare": frozenset({"evo"})}
# "Rare" simples: holo so a partir de Scarlet & Violet (SV01 = 2023-03-31).
SV_START = "2023-03-31"


def _words(s: str) -> frozenset:
    return frozenset(_WORDS.findall(s.lower()))


_NATURAL = {_words(n) for n in HOLO_NATURAL_NAMES} | {_words(a) for a in _ALIASES}
_FROM = {_words(n): d for n, d in HOLO_FROM.items()}
_FROM_EXCEPT = {_words(n): s for n, s in HOLO_FROM_EXCEPT_SETS.items()}


def _iso(d) -> Optional[str]:
    """data de lancamento do set -> 'YYYY-MM-DD' (aceita date, 'YYYY-MM-DD' e 'YYYY/MM/DD')."""
    if hasattr(d, "isoformat"):
        d = d.isoformat()
    m = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})", str(d or ""))
    return "-".join(m.groups()) if m else None


class HoloDetection(NamedTuple):
    is_holo: bool
    era_missing: bool  # True: alguma raridade dependia da era do set e ela nao foi informada
    basis: str         # texto | natureza | era | ""


def holo_detection(*rarities: Optional[str], set_released=None,
                   set_code: Optional[str] = None) -> HoloDetection:
    """Acabamento holo da oferta a partir da(s) raridade(s) (CardTrader, pokemontcg.io, tcgcsv).

    Qualquer rotulo holo vence. "Reverse" e "Non-Holo" nao contam (reverse e propriedade da
    oferta). `set_released` = data de lancamento do SET (o chamador passa); sem ela, "Rare"
    simples, Ultra Rare e Secret Rare ficam nao-holo (conservador) e `era_missing` avisa.
    """
    rel = _iso(set_released)
    needs_era = False
    if ((set_code or "").lower() in HOLO_ONLY_SETS
            and not any(_NON_HOLO.search((r or "").lower()) for r in rarities)          # "Non-Holo" explícito vence
            and not any(rarity_conclusive(r) for r in rarities if r)):                   # rótulo conclusivo vence
        return HoloDetection(True, False, "set")
    for r in rarities:
        rl = _NON_HOLO.sub("", (r or "").lower())
        if not rl or "reverse" in rl:
            continue
        if "holo" in rl or "shining" in rl:
            return HoloDetection(True, False, "texto")
        w = _words(rl)
        if w in _NATURAL:
            return HoloDetection(True, False, "natureza")
        cut = SV_START if w == frozenset({"rare"}) else _FROM.get(w)
        if cut is not None and (set_code or "").lower() in _FROM_EXCEPT.get(w, ()):
            continue                      # set com exceção comprovada em dado real (ex.: evo)
        if cut is not None:
            if rel is None:
                needs_era = True
            elif rel >= cut:
                return HoloDetection(True, False, "era")
    return HoloDetection(False, needs_era, "")


def rarity_conclusive(rarity: Optional[str]) -> bool:
    """A raridade da CardTrader permite decidir holo/nao-holo? Inconclusiva = vazia, "Promo" ou
    qualquer grafia fora das listas conhecidas (so p/ EXPLICAR o motivo; nao muda o casamento)."""
    rl = _NON_HOLO.sub("", (rarity or "").lower()).strip()
    if not rl:
        return False
    if "holo" in rl or "shining" in rl:
        return True
    w = _words(rl)
    return (w in _NATURAL or w in _FROM
            or w in (frozenset({"rare"}), frozenset({"common"}), frozenset({"uncommon"})))


def rarity_is_holo(*rarities: Optional[str], set_released=None,
                   set_code: Optional[str] = None) -> bool:
    return holo_detection(*rarities, set_released=set_released, set_code=set_code).is_holo


def offer_variant(first_edition: bool, reverse: bool, is_holo: bool) -> tuple[str, str]:
    """(edicao, acabamento) da oferta. Reverse vence holo."""
    return (ED_1ST if first_edition else ED_UNL,
            FIN_REVERSE if reverse else (FIN_HOLO if is_holo else FIN_NORMAL))


def _esc(x) -> str:
    return str(x).replace("\\", "\\\\").replace(":", "\\:")


def offer_uid(blueprint_id, seller, condition, first_edition: bool, reverse: bool) -> str:
    """Injetivo: ':' e '\\' dentro dos campos sao escapados; tipo normalizado (1 == "1")."""
    return (f"{_esc(blueprint_id)}:{_esc(seller)}:{_esc(condition)}:"
            f"{'1st' if first_edition else 'unl'}:{'rev' if reverse else 'std'}")


def price_cache_key(set_code, number, name, first_edition: bool, foil: bool,
                    is_holo: bool) -> str:
    return (f"pokemontcg:{PRICE_LOGIC_VERSION}:{_esc(set_code)}:{_esc(number)}:{_esc(name)}:"
            f"fe={int(first_edition)}:rev={int(foil)}:holo={int(is_holo)}")


def _market(v) -> Optional[float]:
    """market como float finito > 0; aceita numpy/Decimal; rejeita bool, str, inf, NaN."""
    m = v.get("market") if isinstance(v, dict) else None
    if m is None or isinstance(m, (bool, str, bytes)) or type(m).__name__ in ("bool", "bool_"):
        return None
    try:
        f = float(m)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def _usable(prices: dict) -> dict:
    """{chave: (edicao, acabamento)} so das chaves conhecidas com market valido."""
    return {k: PTCG_KEY_TO_CANON[k] for k, v in (prices or {}).items()
            if k in PTCG_KEY_TO_CANON and _market(v) is not None}


def edition_label(edicao: str, divided: bool) -> str:
    """Rotulo da coluna `Edição`. 1st e sempre "1st Edition" (atributo da oferta); a oferta
    nao-1st e "Unlimited" so se a carta tem divisao de edicao, senao ED_NONE_LABEL."""
    if edicao == ED_1ST:
        return _ED_LABEL[ED_1ST]
    return _ED_LABEL[ED_UNL] if divided else ED_NONE_LABEL


def is_divided(prices: dict) -> bool:
    """A carta tem chave de edicao (1stEdition*/unlimited*) entre as chaves conhecidas?"""
    return any(PTCG_KEY_TO_CANON[k][0] for k in (prices or {}) if k in PTCG_KEY_TO_CANON)


def is_exact(match: "Match", edicao: str, acabamento: str) -> bool:
    """`Ref Compatível` = Sim: Match OK cujo par e IDENTICO ao da oferta (sem rotulo de
    edicao so vale como Unlimited, e so em carta sem divisao)."""
    if match.status != OK or match.canon is None:
        return False
    ed, fin = match.canon
    return fin == acabamento and (ed == edicao or (ed == ED_NONE and edicao == ED_UNL))


def available_keys(prices: dict) -> list[str]:
    return sorted(_usable(prices))


_FIN_LABEL = {FIN_NORMAL: "Normal", FIN_HOLO: "Holo", FIN_REVERSE: "Reverse Holo"}
_ED_LABEL = {ED_1ST: "1st Edition", ED_UNL: "Unlimited", ED_NONE: "Unlimited"}


def match_reference_variant(prices: dict, edicao: str, acabamento: str,
                            group_name: Optional[str] = None,
                            era_missing: bool = False) -> Match:
    """Correspondencia EXATA (edicao, acabamento) -> Match. Ver spec D1.3 + decisao do dono.

    `prices` TEM de ser do produto/grupo da propria carta. Edicao `unl`/"" so casa chave
    `unl`; chave sem rotulo (`normal/holofoil/reverseHolofoil`) so vale como Unlimited em
    carta sem NENHUMA chave de edicao (dado real: tcgcsv 604/605 e ptcg moderno);
    misturada com chaves de edicao e ambigua -> INCOMPATIVEL. Grupo "Shadowless" nunca e
    referencia. Nao ha tolerancia de acabamento (holo<->normal<->reverse).
    """
    def fail(status, msg):
        return Match(None, status, msg, None)

    if group_name and "shadowless" in group_name.lower():
        return fail(INCOMPATIVEL, f"grupo '{group_name}' (Shadowless) nunca é referência")
    if not prices:
        return fail(NAO_ENCONTRADA, "sem preços utilizáveis")
    known = [k for k in prices if k in PTCG_KEY_TO_CANON]
    if not known:
        ign = ", ".join(sorted(str(k) for k in prices))
        return fail(INCOMPATIVEL, f"só chaves desconhecidas (ignoradas: {ign})")
    for k in sorted(known):      # B1j: chave certa AMBÍGUA (mesmo subtipo duas vezes, preços diferentes)
        c = PTCG_KEY_TO_CANON[k]
        if (prices[k] or {}).get("ambiguous") and c[1] == acabamento and c[0] in (ED_1ST if edicao == ED_1ST else ED_UNL, ED_NONE):
            return fail(INCOMPATIVEL, prices[k]["ambiguous"])
    usable = _usable(prices)
    if not usable:
        return fail(SEM_PRECO,
                    f"carta encontrada sem preço utilizável (chaves: {', '.join(sorted(known))})")
    avail = ", ".join(sorted(usable))
    want = f"{_ED_LABEL.get(edicao, edicao)} {_FIN_LABEL.get(acabamento, acabamento)}"

    note = " [era do set não informada: raridade tratada como não-holo]" if era_missing else ""

    def inc(msg):
        return fail(INCOMPATIVEL, f"{msg} (disponíveis: {avail}){note}")

    # carta "dividida" = tem chave de edicao (mesmo sem preco): chave sem rotulo e ambigua
    divided = any(PTCG_KEY_TO_CANON[k][0] for k in known)
    want_ed = ED_1ST if edicao == ED_1ST else ED_UNL
    if divided:
        pool = {k: c for k, c in usable.items() if c[0] == want_ed}
        unlabeled = sorted(k for k, c in usable.items() if c[0] == ED_NONE)
        if want_ed == ED_UNL and unlabeled and not pool:
            return inc(f"sem preço {want}: chave sem rótulo de edição ({', '.join(unlabeled)}) "
                       "misturada com chaves de edição, sem prova de que seja Unlimited")
    else:
        if want_ed == ED_1ST:
            return inc("sem preço 1st Edition")
        pool = usable
    for k, c in pool.items():
        if c[1] == acabamento:
            return Match(k, OK, "", c)
    # a chave certa EXISTE no produto mas sem preço: "encontrada, sem preço" (nunca vira outra chave)
    for k in sorted(known):
        c = PTCG_KEY_TO_CANON[k]
        if c[1] == acabamento and (c[0] == want_ed or (not divided and c[0] == ED_NONE)) and k not in pool:
            return fail(SEM_PRECO, f"a chave {k} ({want}) existe no produto mas sem preço (encontrada, sem preço; "
                                   f"disponíveis: {avail}){note}")
    return inc(f"sem preço {want}")


_PUBLISHED_OK = re.compile(r"^(\d{4}-\d{2}-\d{2})T00:00:00$")


def valid_published_on(value) -> Optional[str]:
    """`publishedOn` de group do tcgcsv -> 'YYYY-MM-DD' SÓ se tem o formato de data real
    (`...T00:00:00`). Em 2026-11-24, 19 groups (POP Series 1-9, EX Trainer Kits, promos...) trazem o
    CARIMBO DO LOTE (`2026-11-23T20:00:05.735172Z`): não é data de lançamento (None = era
    não informada -> detecção conservadora)."""
    m = _PUBLISHED_OK.match(str(value or "").strip())
    return m.group(1) if m else None


# DECISÃO DO DONO PENDENTE (ponto único e nomeado): raridades da CardTrader que NUNCA inferem o
# acabamento da referência — a oferta fica SEM referência compatível. Hoje: vazia e "Promo" (a CT não
# informa o acabamento). Outro rótulo INCONCLUSIVO (grafia que não conhecemos, ex.: "Fixed" nas cartas BREAK)
# + produto holo SEM nenhuma impressão normal = acabamento INFERIDO ("Inferido", nunca COMPRA).
NO_INFERENCE_CT_RARITIES = frozenset({"", "promo"})


# DECISÃO DO DONO PENDENTE (ponto único e nomeado): raridade CT vazia/"Promo" (não informa o acabamento)
# + referência com UMA única impressão não-reverse -> política por acabamento dessa impressão:
#   "inferir"        = casa como INFERIDO (margem exibida, nunca COMPRA)
#   "sem_referencia" = continua SEM referência compatível
# Mais de uma impressão não-reverse = INCOMPATIVEL (a oferta é de acabamento desconhecido). Hoje: a única
# impressão normal infere (wiz 76); a única holo fica sem referência (xybsp 187, wiz 9, nbsp 5).
INCONCLUSIVE_SINGLE_PRINT_POLICY = {"normal": "inferir", "holo": "inferir"}      # decisão do dono 2026-11-24 (opção B)


def _may_infer_from_reference(ct_rarity) -> bool:
    return str(ct_rarity or "").strip().lower() not in NO_INFERENCE_CT_RARITIES


class OfferMatch(NamedTuple):
    match: "Match"
    hd: "HoloDetection"
    offer: tuple
    inferred: Optional[str] = None   # texto da inferência (acabamento deduzido da referência) ou None = DECLARADO


def _known(prices: dict) -> dict:
    """{chave: (edicao, acabamento)} das chaves CANÔNICAS que EXISTEM no produto, com ou sem preço."""
    return {k: PTCG_KEY_TO_CANON[k] for k in (prices or {}) if k in PTCG_KEY_TO_CANON}


def match_offer(prices: dict, first_edition: bool, reverse: bool, ct_rarity: Optional[str],
                ref_rarity: Optional[str] = None, set_released=None, set_code: Optional[str] = None,
                group_name: Optional[str] = None) -> OfferMatch:
    """Caminho INTEIRO: acabamento da oferta (a partir das raridades) + casamento exato.

    A existência de uma impressão é dada pela CHAVE no produto, com ou sem preço (um normal sem
    market hoje continua sendo uma impressão normal que existe).

    DECLARADO: o acabamento sai do rótulo da própria CardTrader (era e set) e a referência tem a chave
    igual. INFERIDO (`inferred` preenchido; o chamador marca "Inferido" e nunca recomenda compra): a
    CardTrader diz outra coisa/não diz e o acabamento foi deduzido da referência: (a) raridade
    CT conclusiva p/ não-holo, produto holo e a carta SEM nenhuma chave normal (Rayquaza viv 138);
    (b) override de set holo-only (det). Se a carta TEM impressão normal e as raridades divergem =
    INCOMPATIVEL ("raridades em conflito"); CT inconclusiva + as duas impressões = INCOMPATIVEL."""
    known = _known(prices)
    normal_keys = sorted(k for k, c in known.items() if c[1] == FIN_NORMAL)
    has_holo = any(c[1] == FIN_HOLO for c in known.values())
    hd_ct = holo_detection(ct_rarity, set_released=set_released, set_code=set_code)
    hd, inferred, blocked = hd_ct, None, None
    if reverse:
        hd = holo_detection(ct_rarity, ref_rarity, set_released=set_released, set_code=set_code)
    elif hd_ct.is_holo:
        if hd_ct.basis == "set":
            inferred = (f"acabamento holo inferido pelo set {set_code} ({HOLO_ONLY_SETS[set_code.lower()]}); "
                        f"a CardTrader diz {ct_rarity!r}")
    elif not rarity_conclusive(ct_rarity) and not _NON_HOLO.search(str(ct_rarity or "").lower()):
        # B1j-A1: QUALQUER rótulo inconclusivo (vazio, "Promo", "Fixed", desconhecido): a CardTrader NÃO informa
        # o acabamento -> nada é "declarado"; só a política de única impressão pode inferir (nunca "Sim")
        labeled = any(c[0] for c in known.values())
        want_ed = ED_1ST if first_edition else ED_UNL
        pool = {k: c for k, c in known.items() if c[1] != FIN_REVERSE and (not labeled or c[0] == want_ed)}
        fins = sorted({c[1] for c in pool.values()})
        if len(fins) > 1:
            blocked = (f"acabamento da oferta desconhecido (raridade CardTrader {ct_rarity!r} inconclusiva) e a "
                       f"carta tem mais de uma impressão não-reverse ({', '.join(sorted(pool))}); não se presume")
        elif len(fins) == 1 and fins[0] == FIN_NORMAL and INCONCLUSIVE_SINGLE_PRINT_POLICY.get(FIN_NORMAL) == "inferir":
            hd = HoloDetection(False, False, "")
            inferred = (f"raridade {ct_rarity if ct_rarity else 'vazia'!r} não informa o acabamento; a referência "
                        f"só tem a impressão normal")
        elif len(fins) == 1 and fins[0] == FIN_HOLO and INCONCLUSIVE_SINGLE_PRINT_POLICY.get(FIN_HOLO) == "inferir":
            hd = HoloDetection(True, False, "")
            inferred = (f"raridade {ct_rarity if ct_rarity else 'vazia'!r} não informa o acabamento; a referência "
                        f"só tem a impressão holo")
        elif len(fins) == 1 and fins[0] == FIN_HOLO and _may_infer_from_reference(ct_rarity):
            # rótulo desconhecido (não vazio/Promo) + única impressão holo: infere só se o PRODUTO é holo (BREAK)
            hd_ref = holo_detection(ref_rarity, set_released=set_released, set_code=set_code)
            if hd_ref.is_holo:
                hd = hd_ref
                inferred = (f"CardTrader {ct_rarity!r} inconclusiva; acabamento holo deduzido da referência "
                            f"({ref_rarity!r}, sem impressão normal)")
            elif hd_ref.era_missing:
                hd = HoloDetection(False, True, "")
    else:
        hd_ref = holo_detection(ref_rarity, set_released=set_released, set_code=set_code)   # exceções de era valem p/ os 2 lados
        if hd_ref.is_holo:
            if rarity_conclusive(ct_rarity):
                if normal_keys:
                    blocked = (f"raridades em conflito (CardTrader: {ct_rarity!r}; referência: {ref_rarity!r}) — "
                               f"a carta tem impressão normal ({', '.join(normal_keys)}); o acabamento não é presumido")
                else:
                    hd = hd_ref
                    inferred = (f"CardTrader diz {ct_rarity!r} (não-holo) e a referência diz {ref_rarity!r} (holo); "
                                "a carta não tem nenhuma impressão normal, então o acabamento foi deduzido da referência")
            elif normal_keys and has_holo:
                blocked = (f"acabamento da oferta desconhecido (raridade CardTrader {ct_rarity!r} inconclusiva) e a "
                           f"carta tem as duas impressões ({', '.join(normal_keys)} e holofoil); não se presume")
            elif not normal_keys and _may_infer_from_reference(ct_rarity):
                hd = hd_ref
                inferred = (f"CardTrader {ct_rarity!r} inconclusiva; acabamento holo deduzido da referência "
                            f"({ref_rarity!r}, sem impressão normal)")
        elif hd_ref.era_missing:
            hd = HoloDetection(False, True, "")
    offer = offer_variant(first_edition, reverse, hd.is_holo)
    if blocked:
        avail = ", ".join(sorted(_usable(prices)))
        return OfferMatch(Match(None, INCOMPATIVEL, f"{blocked} (disponíveis: {avail})", None), hd, offer, None)
    m = match_reference_variant(prices, *offer, group_name=group_name, era_missing=hd.era_missing)
    return OfferMatch(m, hd, offer, inferred if m.status == OK else None)


# ─── B1i: colisão de chave no índice da referência ───────────────────────────
def _norm_name(x) -> str:
    return re.sub(r"\s+", " ", str(x or "").strip().lower())


def _full_number(raw) -> tuple:
    """'08/53' -> ('8', '53'); '008' -> ('8', None); letras preservadas; zeros à esquerda de cada run
    numérico removidos (mesma ideia da chave do tcgcsv)."""
    s = str(raw or "").strip().upper()
    num, _, den = s.partition("/")

    def z(t):
        return re.sub(r"(?<!\d)0+(?=\d)", "", t.strip())
    return (z(num), z(den) if den.strip() else None)


def resolve_candidates(cands: list, card_name, collector_number, version: str = ""):
    """Vários PRODUTOS da referência com a mesma chave (numerador). Devolve (candidato|None, motivo).

    Só casa se um dado DECLARADO da oferta desempata de forma inequívoca: (1) número COMPLETO com
    denominador igual ao do produto; (2) nome EXATO do produto (igualdade após caixa/espaços, sem prefixo/substring); denominador declarado que
    contradiz todos os candidatos = ambígua. Critérios que apontam produtos diferentes,
    ou que não reduzem a lista a exatamente um, = ambígua. Nunca ordem de chegada, preço ou nome parcial."""
    n = len(cands)
    if n <= 1:
        return (cands[0] if cands else None), ""
    special = []
    # impressão especial DECLARADA na oferta ("Master Ball") e UM só produto com exatamente essa impressão e o mesmo nome
    arts = _arts(version)
    if arts or print_markers(version):
        marks = [(c, *_offer_ref_markers(card_name, version, c.get("name"))) for c in cands]
        same = [c for c, mine, ref in marks if mine == ref and _same_card_name(card_name, version, c.get("name"))]
        if len(same) == 1 and ("/" not in str(collector_number or "")
                               or _full_number(same[0].get("number")) == _full_number(collector_number)):
            return same[0], ""
        off = _full_number(collector_number)      # denominador diferente nos dois lados = outra carta, não conta
        special = [c for c, mine, ref in marks if (mine & ref or arts & _arts(c.get("name"))) and _maybe_same_card(card_name, c.get("name"))
                   and (not off[1] or _full_number(c.get("number"))[1] in (None, off[1]))]
    lists = []
    if "/" in str(collector_number or ""):
        off_num = _full_number(collector_number)
        a = [c for c in cands if "/" in str(c.get("number") or "") and _full_number(c.get("number")) == off_num]
        if a:
            lists.append(a)
        elif off_num[1] is not None:   # B1l: denominador declarado contradiz TODOS os candidatos -> o nome nao desempata
            names = "; ".join(f"{c.get('name')} [{c.get('number')}]" for c in cands[:4])
            return None, (f"referência ambígua: o denominador declarado ({collector_number}) não confere com nenhum "
                          f"dos {n} produtos ({names}{'…' if n > 4 else ''})")
    b = [c for c in cands if _norm_name(c.get("name")) == _norm_name(card_name)]
    if b:
        lists.append(b)
    if lists:
        pool = [c for c in cands if all(any(c is x for x in l) for l in lists)]   # todos os critérios aplicáveis concordam
        # a especial está na mesma chave com um qualificador que a oferta não declara: a comum tem outro preço
        if len(pool) == 1 and (not special or any(pool[0] is c for c in special)):
            return pool[0], ""
    names = "; ".join(f"{c.get('name')} [{c.get('number')}]" for c in cands[:4])
    return None, f"referência ambígua: {n} produtos com a mesma chave ({names}{'…' if n > 4 else ''})"


# ─── Revisão 2026-12-22: nome da oferta × nome do produto de referência ──────
# O índice tcgcsv casa set+número; número repetido entre cartas diferentes já precificou carta errada
# (Palossand ex 057 × Pikachu ex 057/191; Exeggutor 012 × Hypno H12). Tipo de carta não identifica a carta.
_NAME_TYPE_WORDS = frozenset({"ex", "gx", "v", "vmax", "vstar"})
# Forma, dono e tipo se repetem em dezenas de cartas do mesmo set: ter só isso em comum NÃO prova que é a mesma carta
# ("Team Rocket's Mewtwo ex" × "Team Rocket's Nidoking ex", "Dark Blastoise" × "Dark Charizard").
_NAME_FORM_WORDS = frozenset({
    "team", "rocket", "dark", "light", "mega", "m", "primal", "shining", "radiant", "galarian", "alolan", "hisuian",
    "paldean", "ancient", "origin", "forme", "single", "rapid", "strike", "ultra", "lv", "lvx", "x", "star", "gold", "delta",
    "species", "legend", "prime", "break", "tag", "basic", "special", "energy", "the", "of", "and",
    "iron", "tapu", "professor", "great", "double", "rare", "mr", "black", "white", "super"})
# Formas que se excluem: mesmo Pokémon, cartas diferentes ("Black Kyurem ex" × "White Kyurem ex").
_NAME_RIVAL_FORMS = ({"black", "white"}, {"single", "rapid"}, {"dark", "light"}, {"alolan", "galarian", "hisuian", "paldean"},
                     {"f", "m"})                              # Nidoran♀ × Nidoran♂
_NAME_RIVALS = {frozenset({"nidorino", "nidorina"})}


# Símbolos que fazem parte do nome da carta: viram palavra antes de o texto perder o que não é ASCII.
_NAME_SYMBOLS = (("\u2019", "'"), ("♀", " f "), ("♂", " m "), ("°", "o"), (r"[☆★](?:\s*gold star\b)?", " star "),
                 (r"δ(?:\s*delta species\b)?", " delta species "), (r"◇(?:\s*prism star\b)?", " prism star "))
_NAME_SYMBOLS = tuple((re.compile(rx, re.I), word) for rx, word in _NAME_SYMBOLS)
_NIDORAN = re.compile(r"\bnidoran[\s(\[-]*(f(?:emale)?|m(?:ale)?)\b[)\]]?")


def _ascii_lower(text) -> str:
    t = str(text or "")
    for rx, word in _NAME_SYMBOLS:
        t = rx.sub(word, t)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return _NIDORAN.sub(lambda m: f"nidoran {m.group(1)[0]}", t)      # "Nidoran♀" = "Nidoran (F)" = "Nidoran Female"


def _name_words(name) -> list:
    words = _WORDS.findall(_ascii_lower(name).replace("'", ""))      # "Brock's"/"Misty's" não compartilham um "s" solto
    return [w for w in words if w not in _NAME_TYPE_WORDS] or words


def _name_core(name) -> list:
    """Palavras que identificam a carta: sem o dono ("Rocket's", "Brock's") nem a forma ("Dark", "Mega", "Alolan")."""
    t = re.sub(r"\b[a-z.]+(?:'s|s')(?= )", " ", _ascii_lower(name))
    return [w for w in _WORDS.findall(t.replace("'", "")) if w not in _NAME_TYPE_WORDS and w not in _NAME_FORM_WORDS]


def names_conflict(offer_name, product_name, offer_version="") -> bool:
    """True só quando os dois nomes são claramente de cartas DIFERENTES: nenhuma palavra em comum além de dono e forma, e
    grafias distantes. Conservador: nome vazio/não latino, ou só de palavras genéricas = compara o nome inteiro. Mesmo nome
    fora a impressão especial nunca é conflito ("Porygon 2" Staff = "Porygon2 (Staff)")."""
    if _same_card_name(offer_name, offer_version, product_name):
        return False
    a, b = _name_core(offer_name), _name_core(product_name)
    if not a or not b:
        a, b = _name_words(offer_name), _name_words(product_name)
    fa, fb = (set(_WORDS.findall(re.sub(r"[(\[].*| - .*", "", _ascii_lower(n)))) for n in (offer_name, product_name))
    if any(len(fa & g) == 1 and len(fb & g) == 1 and fa & g != fb & g for g in _NAME_RIVAL_FORMS):
        return True
    if not a or not b or set(a) & set(b):
        return False
    ja, jb = "".join(a), "".join(b)
    if ja != jb and (abs(len(ja) - len(jb)) >= 2 or frozenset({ja, jb}) in _NAME_RIVALS):
        return True                                          # Pidgeot × Pidgeotto: 1 letra a menos é grafia, 2 já é outra carta
    return ja != jb and difflib.SequenceMatcher(None, ja, jb).ratio() < 0.86     # 1 letra de diferença = grafia


_TOURNAMENT = r"(?:leagues?|championships?|tournaments?|cup|regionals?|nationals?|worlds|liga|torneio|campeonato|copa)"
_TOURNAMENT_GAP = r"(?:(?:pokemon|world|regional|national|international|state|city|at|in|the|da|do|de|na|no|\d{4})[\s-]+)*"


def _place(english: str, digit: str, portuguese: str) -> str:
    """"1st Place", "First Place", "1º/1ª/1° Lugar" (o sinal já virou o/a), "Primeiro Lugar". Sem "place/lugar", o ordinal só
    vale junto do torneio ("1º Pokémon League", "Pokemon League (1st)"), nunca em "1st Edition"."""
    ordinal = rf"(?:{english}|{digit}\.?[oa]|{portuguese}[oa])"
    return (rf"\b(?:{ordinal}[\s-]*(?:place|lugar)|{digit}[\s-]*lugar|{ordinal}[\s|/,:-]*{_TOURNAMENT_GAP}{_TOURNAMENT}"
            rf"|{_TOURNAMENT}(?: \d{{4}})?[\s()\[\],:|-]*{ordinal}(?= ?(?:$|[)\],;/|]|- |staff\b|holo|foil|promo)))(?![a-z0-9])")


# ─── Revisão 2026-12-22: impressão especial (mesmo nº, preço muito diferente) ─
# O blueprint da CardTrader diz a impressão em `version`; o produto do TCGplayer, no nome ("Pikachu (Staff)"). Só grafias
# inequívocas; marca presente em UM dos lados = a referência pode ser de outra impressão. Só sinaliza (REVISAR).
_PRINT_MARKERS = (
    ("staff", r"\bstaff\b"), ("prerelease", r"\bpre-?\s?release\b"), ("stamp", r"\bstamp(?:ed)?\b"),
    ("cosmos", r"\bcosmos\b"), ("cracked ice", r"\bcracked ice\b"), ("non-holo", r"\bnon[\s-]*holo\w*"),
    ("jumbo", r"\b(?:jumbo|oversized?)\b"), ("league", r"\b(?:pokemon )?league\b"), ("winner", r"\bwinner\b"),
    # colocação: cada uma é outro produto, com outro preço ("4th Place" nunca vale por "1st Place")
    ("1st place", _place("1st|first", "1", "primeir")), ("2nd place", _place("2nd|second", "2", "segund")),
    ("3rd place", _place("3rd|third", "3", "terceir")), ("4th place", _place("4th|fourth", "4", "quart")),
    ("champion", r"\bchampion\b(?!')"), ("finalist", r"(?<!semi)(?<!semi[\s-])(?<!quarter)(?<!quarter[\s-])\bfinalist\b"),
    ("semi-finalist", r"\bsemi[\s-]?finalist\b"), ("quarter-finalist", r"\bquarter[\s-]?finalist\b"),
    ("top 4", r"\btop[\s-]?(?:4|four)\b"), ("top 8", r"\btop[\s-]?(?:8|eight)\b"),
    ("top 16", r"\btop[\s-]?(?:16|sixteen)\b"), ("top 32", r"\btop[\s-]?(?:32|thirty[\s-]?two)\b"),
    ("championship", r"\b(?:pokemon )?championships?\b"),
    *((k, rf"\b{k}s?(?= (?:\d{{4}} )?(?:pokemon )?championships?\b)") for k in ("state", "city", "world", "international")),
    ("regional", r"\bregionals?\b"), ("national", r"\bnationals?\b"),
    ("pokemon center ny", r"\bpokemon center (?:ny|nyc|new york)\b"),
    ("theme deck", r"\b(?:theme deck|deck exclusive)s?\b"), ("shadowless", r"\bshadowless\b"),
    ("error", r"\b(?:error|misprint)\b"), ("glossy", r"\bglossy\b(?: finish\b)?"), ("energy symbol", r"\benergy symbol\b"),
    ("exclusive", r"\bexclusive\b"), ("holo pattern", r"\b(?:sheen|mirror|confetti|galaxy|swirl) (?:holo|foil)"),
    ("build & battle", r"\bbuild (?:&|and) battle\b"), ("holiday calendar", r"\bholiday calendar\b"),
    ("professor program", r"\bprofessor program\b"), ("battle academy", r"\bbattle academy\b"))
_PRINT_MARKERS = tuple((k, re.compile(p)) for k, p in _PRINT_MARKERS)
_BALL = re.compile(r"\b(poke|master|great|ultra|love|friend|quick|dusk|premier) ?ball\b")


# Grafias da mesma coisa: "Full-Art", "Alt Art" = "Alternate Full Art", "State/Province/Territory" = "State"
_SAME_WORDS = ((re.compile(r"\bfull-art\b"), "full art"), (re.compile(r"\balt(?:ernat(?:e|ive))?[ -](?:full )?art\b"), "alternate art"),
               (re.compile(r"\bstate ?/ ?province(?: ?/ ?territor(?:y|ies))?\b"), "state"))


def _plain(text) -> str:
    """Minúsculas sem acento, um espaço só, e uma grafia só: "Pokeball" = "Poke Ball", "Alt Art" = "Alternate Art"."""
    t = _BALL.sub(r"\1 ball", " ".join(_ascii_lower(text).split()))
    for rx, word in _SAME_WORDS:
        t = rx.sub(word, t)
    return t


def no_formulas(wb) -> None:
    """Apelido de vendedor que começa com "=" fica texto. Os scanners não escrevem fórmula nenhuma."""
    for cell in (c for ws in wb for row in ws.iter_rows() for c in row):
        if cell.data_type == "f":
            cell.data_type = "s"


def print_markers(*texts) -> set:
    t = _plain(" ".join(str(x or "") for x in texts))
    return {k for k, p in _PRINT_MARKERS if p.search(t)} | {f"{m} ball" for m in _BALL.findall(t)}


def _split_shared_name(offer_name, product_name) -> tuple:
    """(oferta, produto, nome comum). "Poke Ball" e "Pokemon League Headquarters" são nomes de carta: quando os dois lados
    começam por eles, saem do texto para não valer como impressão especial. "Poke Ball Pattern" é sempre impressão."""
    o, p = _plain(offer_name), _plain(product_name)
    base = re.split(r" ?[(\[]| - ", re.sub(_BALL.pattern + r" pattern\b", "(", o))[0]
    base = min([base] + [base[:m.start()].rstrip() for k, rx in _PRINT_MARKERS if k != "league" for m in rx.finditer(base)], key=len)
    base = re.sub(r"(?<=[a-z0-9]) (?:pokemon )?league$", "", base)       # "Lusamine Pokemon League": aqui a liga é a impressão
    if re.search(r"\b(?:ball|league)\b", base) and re.match(re.escape(base) + r"(?![a-z0-9'])", p):
        return o[len(base):], p[len(base):], base
    return o, p, ""


def _offer_ref_markers(offer_name, offer_version, product_name) -> tuple:
    o, p, _ = _split_shared_name(offer_name, product_name)
    return print_markers(o, offer_version), print_markers(p)


# Tipo de arte: distingue a impressão especial mesmo quando só a oferta o declara ("Full Art | Staff" × "Pikachu (Staff)")
_ART = re.compile(r"\b(?:full|alternate) art\b")
# Depois do nome, estas palavras fazem outra carta ("Pikachu VMAX"); o resto ("Secret Rare") pode ser só a impressão
_OTHER_CARD = re.compile(r"\b(?:ex|gx|v|vmax|vstar|x|lv|star|prime|break|legend|delta|prism|\d{1,3})\b")


def _arts(text) -> set:
    return set(_ART.findall(_plain(text)))


def _maybe_same_card(offer_name, product_name) -> bool:
    """Mesmo nome antes da impressão, com ou sem parênteses: "Umbreon" e "Umbreon Secret Rare Staff"."""
    o, p = _name_base(offer_name), _name_base(product_name)
    return o.replace(" ", "") == p.replace(" ", "") or (p.startswith(o + " ") and not _OTHER_CARD.search(p[len(o):]))


def _name_base(name) -> str:
    """Nome da carta antes de número, qualificador ou impressão: "Umbreon (Full Art) (Staff)" -> "umbreon"."""
    text = _ART.sub("(", _plain(name))
    head = _PART.split(text)[0]
    cut = min([m.start() for _, rx in _PRINT_MARKERS for m in rx.finditer(head) if m.start()] + [len(head)])
    return " ".join(_WORDS.findall(re.sub(r"(?<!\S)(?:\d+/\d+|0\d+)(?!\S)", " ", head[:cut]).replace("'", "")))


_CARD_NUMBER = r"(?:\d+|[a-z]{1,6}-?\d+)[a-z]?(?:/[a-z]*\d+)?"      # "8", "5/25", "SWSH020", "TG05/TG30": só entre parênteses ou após " - "

_PART = re.compile(r"[(\[)\]]| - ")
_LONE_SIGN = re.compile(r"(?:(?<=\bunown)|(?<=\bunown )|(?<=[(\[]))[!?](?=[\s)\]]|$)")      # "Unown [!]" × "Unown [?]"
_PRINT_FILLER = frozenset({"pokemon", "promo", "promos", "holo", "holofoil", "foil", "pattern", "version", "card", "the", "and"})


def _same_card_name(offer_name, offer_version, product_name) -> bool:
    """Mesmo nome de carta INTEIRO, fora número de coleção e impressão especial: "Pikachu" = "Pikachu - 5/25 (Staff)", mas não é
    "Flying Pikachu (Staff)" nem "Pikachu VMAX (Staff)". Dono, forma, tipo, número do nome ("Porygon 2") e letra ("Unown [A]")
    contam; qualificador só do produto, mesmo ao lado da impressão ("Full Art Staff"), passa se a versão da oferta o declara.
    Arte declarada na oferta ("Full Art") tem de estar no produto."""
    if _arts(offer_version) - _arts(product_name):
        return False
    declared = set(_WORDS.findall(_plain(offer_version)))
    o, p, base = _split_shared_name(offer_name, product_name)
    o, p = (_LONE_SIGN.sub(lambda m: " exclamation " if m.group() == "!" else " question ", t) for t in (o, p))
    head = _PART.split(o)[0].strip()

    def qualifiers(text, known) -> str:
        words = [w for w in text.split() if not re.fullmatch(_CARD_NUMBER, w) or re.fullmatch(r"\d+[oa]", w)]
        return " ".join(w for w in _WORDS.findall(" ".join(words).replace("'", "")) if w not in known | _PRINT_FILLER)

    def key(text, known=frozenset()) -> str:
        kept, spans = [], [m.span() for rx in [rx for _, rx in _PRINT_MARKERS] + [_BALL] for m in rx.finditer(text)]
        marked = "".join("\0" if any(x <= n < y for x, y in spans) else c for n, c in enumerate(text))
        cuts = [(0, 0)] + [m.span() for m in _PART.finditer(text)] + [(len(text), len(text))]
        for i, ((_, x), (y, _)) in enumerate(zip(cuts, cuts[1:])):
            part, end = text[x:y], marked[x:y].find("\0")
            bare = marked[x:y].replace("\0", " ")                                 # só a marca sai
            if i and end >= 0:
                bare = qualifiers(bare, known)
            elif i and (re.fullmatch(_CARD_NUMBER, part.strip())
                        or {w for w in _WORDS.findall(part) if not (known and _ART.search(part) and w.isdigit())} <= known):   # "(98 Full Art)"
                continue
            elif end >= 0:                              # "Lusamine 4th Place Pokemon League": o nome acaba onde a marca começa
                if known and head and part.startswith(head + " ") and not re.match(r" [1-9]\d*(?!\S)", part[len(head):]):   # "Porygon" × "Porygon 2 Staff"
                    end = min(end, len(head))           # "Pikachu Full Art Staff" com "Full Art" declarado na oferta
                if base or part[:end].strip():
                    bare = bare[:end] + " " + qualifiers(bare[end:], known)
            kept.append(re.sub(r"(?<!\S)(?:\d+/\d+|0\d+)(?!\S)", " ", bare))
        return "".join(_WORDS.findall(" ".join(kept).replace("'", "")))       # "Porygon 2" = "Porygon2"
    a = key(o)
    return bool(a or base) and a in (key(p), key(p, declared))


def print_mismatch_alert(offer_name, offer_version, product_name) -> str:
    """Impressão especial só de um lado, ou a mesma nos dois com nome de carta diferente; "" = nada a apontar."""
    offer, ref = _offer_ref_markers(offer_name, offer_version, product_name)
    out = []
    if missing := _arts(offer_version) - _arts(product_name):
        out.append(f"a oferta é {', '.join(sorted(missing))} e a referência não diz")
    if offer - ref:
        out.append(f"a oferta é da versão especial {', '.join(sorted(offer - ref))} e a referência não")
    if ref - offer:
        out.append(f"a referência é da versão especial {', '.join(sorted(ref - offer))} e a oferta não")
    if offer & ref and not _same_card_name(offer_name, offer_version, product_name):   # "Pikachu" Staff × "Flying Pikachu (Staff)"
        out.append(f"o nome da referência é diferente do da oferta ('{offer_name}' × '{product_name}')")
    return "; ".join(out)


# ─── Revisão 2026-12-22: descrição livre do vendedor que contradiz a oferta ──
# Caso real (tests/fixtures/ct/blueprint_117903_listings.json): Typhlosion uf 017 anunciada como Holo Rare/NM com a
# descrição "non holo" contra a referência holofoil de US$ 979,82. Só sinaliza (a linha vai a REVISAR).
_DEFECT = (r"(?:(?:lightly|slightly|moderately|heavily|light|heavy)[ -]played|played|damaged?|creas(?:e|es|ed)|bent|(?:in)?dent(?:s|ed)?|"
           r"scratch(?:es|ed)?|(?:edge |corner )?wear|whitening|print ?lines?|stain(?:s|ed)?|ink(?:ed)?)")
_DESC_ALWAYS = re.compile(
    r"\b(?:" + _DEFECT + r"|excellent|ex condition|(?:nm|lp)[/ -]*ex|poor|gd|lp|mp|proxy|fake|replica|orica|signed|autograph(?:ed)?|"
    r"altered|jumbo|oversized?)\b", re.I)
_DESC_FOREIGN = re.compile(
    r"\b(?:japanese|japan|jpn|jap|jp|korean|chinese|italian|italiano|ita|german|deutsch|french|fran[cç]ais|spanish|espa[nñ]ol|"
    r"portuguese|portugu[eê]s)\b(?! (?:seller|shop|store|vanilla)\b)", re.I)
_DESC_NONHOLO = re.compile(r"\b(?:non|not|no)[ -]*holo", re.I)
_DESC_REVERSE = re.compile(r"\breverse\b", re.I)
_DESC_UNLIMITED = re.compile(r"\bunlimited\b|\b(?:non|not|no)[ -]*(?:1st|first)\b", re.I)
# Negação vale só até o termo: "no creases, dents or scratches", "never been played". "Not mint, LP" continua avisando.
_NEG_BEFORE = re.compile(
    r"(?:\b(?:no|without|zero|0|free (?:of|from))(?:\s+(?:any|visible|signs?|of|major|minor|noticeable)\b)*(?:[\s,/&]*(?:\b(?:or|and|nor|any)\b[\s,/&]*)*"
    + _DEFECT + r"\b)*[\s,/&]*(?:\b(?:or|and|nor|any)\b[\s,/&]*)*|\b(?:not|never|non)[\s-]+(?:(?:been|a|an|ever)\s+)*)$", re.I)
_FREE_AFTER = re.compile(r"[ -]free\b", re.I)


def _contradictions(pattern, d: str) -> list:
    return [m.group(0) for m in pattern.finditer(d)
            if not _NEG_BEFORE.search(d[:m.start()]) and not _FREE_AFTER.match(d, m.end())
            and not (pattern is _DESC_FOREIGN and re.search(r"\b(?:from|in)\s+$", d[:m.start()], re.I))]


def seller_description_alert(description, finish: str, first_edition: bool, english: bool = True) -> str:
    """Trechos da descrição do vendedor que contradizem a oferta (NM, inglesa, limpa, acabamento/edição); "" = nada."""
    d = re.sub(r"\s+", " ", str(description or "")).strip()
    if not d:
        return ""
    hits = _contradictions(_DESC_ALWAYS, d)
    if english:
        hits += _contradictions(_DESC_FOREIGN, d)
    if finish == FIN_HOLO:
        hits += [m.group(0) for m in _DESC_NONHOLO.finditer(d)]
    if finish != FIN_REVERSE:
        hits += _contradictions(_DESC_REVERSE, d)
    if first_edition:
        hits += _contradictions(_DESC_UNLIMITED, d)
    return ", ".join(dict.fromkeys(h.strip().lower() for h in hits))
