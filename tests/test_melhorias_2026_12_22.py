"""Melhorias pedidas pelo dono em 2026-12-22: sinal do menor anúncio, alarme de coleção nova, --chase-only às claras."""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
for _p in (REPO, Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cardtrader_postprocess as pp  # noqa: E402
import cardtrader_scanner as sc  # noqa: E402
import dbs_scanner  # noqa: E402
import op_scanner  # noqa: E402
from ct_economics import low_listing_alert  # noqa: E402
from test_b1_wiring import _opp, _plain_scanner, _xlsx_rows  # noqa: E402
from test_tcgcsv_fallback import _listing, _run_scan_expansion, _scanner_with  # noqa: E402


# ───────── 1) menor anúncio do TCGplayer ─────────
@pytest.mark.parametrize("buy,market,low,hit", [
    (7, 30, 6.5, "igual ou abaixo da compra"), (7, 30, 7, "igual ou abaixo da compra"), (7, 30, 7.01, None),
    (7, 30, 61, "dobro"), (7, 30, 60, None),
    (7, 30, None, None), (7, 30, 0, None), (7, 30, float("nan"), None), (0, 30, 5, None), (7, None, 5, None),
])
def test_low_listing_alert(buy, market, low, hit):
    msg = low_listing_alert(buy, market, low)
    assert (hit in msg) if hit else msg == ""


def _provider(low):
    from test_b1e import _real_provider
    p = _real_provider("ssp", 23651, "SV08: Surging Sparks", "2024-11-08T00:00:00",
                       [{"pid": 7, "name": "Pikachu ex", "number": "57/191", "rarity": "Double Rare",
                         "prices": [["Holofoil", 60.0]]}])
    for variants in p._set_index["ssp"].values():
        for v in variants.values():
            v["low"] = low
    return p


def test_low_listing_follows_the_same_variant_and_is_cleared_between_cards():
    p = _provider(11.0)
    assert p.market_price_usd("Pikachu ex", "ssp", "057", rarity="Ultra Rare") == 60.0 and p.last_low == 11.0
    assert p.market_price_usd("Pikachu ex", "ssp", "999", rarity="Ultra Rare") is None and p.last_low is None


def test_scan_carries_the_low_listing_to_the_opportunity():
    l = _listing("Pikachu ex", "057", set_code="ssp", rarity="Ultra Rare", price_brl=100)
    s = _scanner_with({}, None, [l], tcgcsv_fallback=False, max_misses=0)
    s.pricing = _provider(11.0)
    assert [o.tcg_low_usd for o in _run_scan_expansion(s, [l])] == [11.0]


@pytest.mark.parametrize("live,alert", [(None, False), (400.0, True)])
def test_xlsx_alert_uses_the_checkout_price_when_there_is_one(tmp_path, live, alert):
    o = _opp()                                          # câmbio 5: compra crua R$ 250 = US$ 50; checkout R$ 400 = US$ 80
    o.ct_price_brl, o.live_price_brl, o.tcg_market_usd, o.tcg_low_usd = 250.0, live, 100.0, 60.0
    row = _xlsx_rows(tmp_path, [o])[2][0]
    assert row["TCG Menor Anúncio (USD)"] == 60.0 and bool(row["Alerta Menor Anúncio"]) is alert


@pytest.mark.parametrize("low,decision", [(None, "COMPRA"), (900.0, "COMPRA"), (1.0, "REVISAR"), (2500.0, "REVISAR")])
def test_alert_sends_a_buy_to_review_from_scan_to_decision(tmp_path, low, decision):
    from test_revisao_2026_12_22 import BP, _clean, _real_provider, _s
    s = _s()
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    l = s._parse_listing(_clean(34536, 1), BP)
    prov = _real_provider("uf", 1398, "EX Unseen Forces", "2005-08-01T00:00:00",
                          [{"pid": 1, "name": "Typhlosion", "number": "17/115", "rarity": "Holo Rare", "prices": [["Holofoil", 979.82]]}])
    for variants in prov._set_index["uf"].values():
        for v in variants.values():
            v["low"] = low
    o = s._build_opportunity(l, prov.market_price_usd(l.card_name, "uf", l.collector_number, rarity=l.rarity), prov)
    s._enrich_validation(o, [_clean(34536, 1)])
    df = pp.enrich_df(pd.DataFrame([_xlsx_rows(tmp_path, [o])[2][0]]))
    df["ref_age_dias"] = 1.0
    dec, why = pp.classify_decision(df.iloc[0], pp.DecisionConfig(), check_liquidity=False)
    assert dec == decision and ("anúncio" in why) is (decision == "REVISAR")


@pytest.mark.parametrize("mod", [op_scanner, dbs_scanner])
@pytest.mark.parametrize("low,bucket", [(60.0, "revisar"), (70.0, "compra")])
def test_op_dbs_low_listing_below_the_purchase_goes_to_review(mod, low, bucket):
    row = {"carta": "Luffy (OP01-001)", "set": "OP01", "raridade": "L", "bp_id": 1, "preco_ct": "checkout",
           "ct_brl": 325.0, "tcg_usd": 100.0, "tcg_brl": 500.0, "tcg_low_usd": low, "ref_volatil": False,
           "dif_brl": 175.0, "margem": 0.35, "roi": 0.54, "qtd": 1, "ofertas_nm": 1, "subtipo": "Normal", "join": "pid",
           "oferta_url": "u", "tcg_url": "t"}
    from collections import defaultdict
    meta = {"data": "t", "expansoes": "x1", "fx": 5.0, "fx_fonte": "t", "threshold": 0.30, "min_price_usd": 10.0}
    mod.build_markdown([row], defaultdict(int), meta)
    assert ("igual ou abaixo da compra" in row["flag"]) is (bucket == "revisar")


# ───────── 4) coleção nova fora das listas ─────────
TODAY = date(2026, 12, 22)
# nomes, ids e datas reais do tcgcsv (scanners-commons, tcgcsv_groups_pokemon.md)
GROUPS = [{"groupId": g, "name": n, "publishedOn": d} for g, n, d in [
    (24655, "ME04: Chaos Rising", "2026-05-22T00:00:00"), (24688, "ME05: Pitch Black", "2026-07-17T00:00:00"),
    (24722, "ME: 30th Celebration", "2026-09-16T00:00:00"), (24831, "ME06: Delta Reign", "2026-11-06T00:00:00"),
    (24451, "ME: Mega Evolution Promo", "2026-09-26T00:00:00"), (24461, "MEE: Mega Evolution Energies", "2026-09-26T00:00:00"),
    (24584, "First Partner Collection 2026", "2026-03-30T00:00:00"),
    (1422, "POP Series 1", "2026-09-05T20:00:05.735172Z"), (1, "SM: Coleção Antiga", "2019-01-01T00:00:00")]]


def test_new_sets_are_listed_with_the_cardtrader_code_when_the_name_matches():
    catalog = [{"code": "ptb", "name": "Pitch Black"}, {"code": "cri", "name": "Chaos Rising"},
               {"code": "sv8", "name": "Delta Reign"}]                       # código japonês conhecido: nunca é sugerido
    out = sc.new_sets_outside_lists(GROUPS, catalog, ["cri"], TODAY)
    assert [t.split(" (")[0] for t in out] == ["Pitch Black", "30th Celebration", "Delta Reign"]
    assert "--sets ptb" in out[0] and "não identificado" in out[1] and "não identificado" in out[2]
    assert "lançada em 17/07/2026" in out[0]


def test_new_set_already_in_the_run_is_not_news_and_future_one_says_so():
    catalog = [{"code": "ptb", "name": "Pitch Black"}]
    assert not any("Pitch" in t for t in sc.new_sets_outside_lists(GROUPS, catalog, ["PTB"], TODAY))
    assert "sai em 17/07/2026" in sc.new_sets_outside_lists(GROUPS, catalog, [], date(2026, 7, 1))[0]


def test_new_set_alarm_reaches_the_delivery_and_never_breaks_the_scan():
    s = _plain_scanner()
    s.pricing = _provider(1.0)
    assert s._new_sets_text([]) == ""                                          # sem catálogo (testes/diagnóstico) não roda
    s.catalog = [{"code": "ptb", "name": "Pitch Black"}]
    s.pricing._groups, s.pricing._groups_fetched = GROUPS, True
    assert "Pitch Black" in s._new_sets_text([]) or date.today() > date(2027, 7, 17)
    s.pricing._groups = None                                                   # a fonte caiu: diz que não conferiu
    assert "não conferido" in s._new_sets_text([])
    s.pricing._groups_fetched = False
    assert s._new_sets_text([]) == ""
    s.pricing._groups_fetched = True
    s.pricing._groups = [{"groupId": 5, "name": 3}]
    assert "não conferido" in s._new_sets_text([])
    foot = "\n".join(pp._origin_lines({"listings_fetched": 1, "listings_after_filters": 1, "sets_novos": "Pitch Black (x)"}, 1))
    assert "Coleção nova fora das listas do scanner: Pitch Black (x)" in foot


def test_the_four_lists_of_modern_sets_agree():
    cfg = yaml.safe_load((REPO / "config.yaml").read_text(encoding="utf-8"))["sets"]
    g1 = (REPO / ".claude/commands/scan.md").read_text(encoding="utf-8").split("**G1 —")[1].split("--sets ")[1].split("\\")[0].split()
    src = (REPO / "cardtrader_scanner.py").read_text(encoding="utf-8")
    block = src.split("# Scarlet & Violet + Mega Evolution\n")[1].split("# Sword & Shield")[0]
    mapped = set(re.findall(r'^\s+"(\w+)":', block, re.M))
    assert set(cfg) == set(g1) == set(sc.PRIORITY_SET_CODES) == mapped


def test_every_mapped_set_is_in_some_scan_group():
    txt = (REPO / ".claude/commands/scan.md").read_text(encoding="utf-8")
    groups = {c for line in re.findall(r"--sets ([^\\\n]+)", txt) for c in line.split()}
    assert set(sc.CT_SET_TO_TCGCSV_GROUP_IDS) <= groups


# ───────── 5) --chase-only não descarta em silêncio ─────────
def test_chase_only_names_the_good_offers_it_leaves_out(tmp_path, monkeypatch):
    from test_set_outcomes import _run
    ls = [_listing("Card A", "001/100", price_brl=60), _listing("Card B", "002/100", price_brl=240)]
    s = _scanner_with({("asc", "001/100"): 50.0, ("asc", "002/100"): 50.0}, None, ls, tcgcsv_fallback=False, max_misses=0)
    s.language, s.chase_only = "en", True
    _run(s, ls, tmp_path, monkeypatch)
    st = s.stats
    assert st["skipped_non_chase"] == 2 and st["skipped_non_chase_deals"] == 1
    assert st["fora_das_procuradas"] == "Card A 001/100 (asc) 76%"
    assert any("Card A" in line and "1 delas acima do corte" in line for line in s.run_summary_lines())
    foot = "\n".join(pp._origin_lines(dict(st), 0))
    assert "2 oferta(s)" in foot and "1 passariam no corte de margem: Card A" in foot


# ───────── custo zero ─────────
def test_scan_instructions_do_not_tell_to_use_the_paid_lookup():
    assert "--pc-firecrawl N" not in (REPO / ".claude/commands/scan.md").read_text(encoding="utf-8")
