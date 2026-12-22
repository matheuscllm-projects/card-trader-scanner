"""Piso em US$ (--min-price-usd) sobre o VALOR DE MERCADO da carta, não sobre o preço de compra (dono, 2026-12-22)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

for _p in (Path(__file__).resolve().parent.parent, Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cardtrader_postprocess as pp  # noqa: E402
from test_tcgcsv_fallback import (_fake_groups, _fake_prices, _fake_products, _listing, _provider_with,  # noqa: E402
                                  _run_scan_expansion, _scanner_with)

USD_BRL = 5.0       # câmbio do _scanner_with


def _card(name, num, buy_usd):
    return _listing(name, num, rarity="Holo Rare", price_brl=buy_usd * USD_BRL)


def _bulk(markets):
    """tcgcsv fake: {número: preço de mercado em US$}."""
    nums = {i: n for i, n in enumerate(markets, 1)}
    return _provider_with(_fake_groups(), _fake_products(nums),
                          _fake_prices([(i, "Holofoil", markets[n]) for i, n in nums.items()]))


def _scan(listings, markets, primary="tcgcsv", ptcg=None, bulk=None):
    prov = bulk or _bulk(markets)
    s = _scanner_with(ptcg or {}, prov, listings, tcgcsv_fallback=primary != "tcgcsv", max_misses=0)
    if primary == "tcgcsv":
        s.pricing = prov
    return s, _run_scan_expansion(s, listings)


def _funnel(st):
    parts = ("listings_after_filters", "listings_mercado_abaixo_piso", "listings_baratas_sem_mercado", "listings_deduped",
             "listings_rejected_by_filters")
    return sum(st.get(k, 0) for k in parts)


@pytest.mark.parametrize("primary,ptcg", [("tcgcsv", None), ("pokemontcg", {("asc", "001/100"): 30.0})])
def test_card_bought_for_7_and_worth_30_is_an_opportunity(primary, ptcg):
    s, opps = _scan([_card("Card A", "001/100", 7)], {"001/100": 30.0}, primary, ptcg)
    assert [round(o.margin_pct, 3) for o in opps] == [round(23 / 30, 3)]
    assert s.stats["opportunities_found"] == 1 and s._set_status == "complete"


def test_floor_boundary_is_the_market_value():
    s, opps = _scan([_card("Card A", "001/100", 5), _card("Card B", "002/100", 5)], {"001/100": 10.0, "002/100": 9.99})
    assert [o.listing.card_name for o in opps] == ["Card A"]
    assert s.stats["listings_mercado_abaixo_piso"] == 1


def test_cheap_offers_left_out_are_counted_and_do_not_change_the_set_outcome():
    cards = [_card("Card A", "001/100", 20), _card("Card B", "002/100", 0.05), _card("Card Z", "099/100", 1)]
    s, opps = _scan(cards, {"001/100": 50.0, "002/100": 0.1})
    assert [o.listing.card_name for o in opps] == ["Card A"]
    st = s.stats
    assert (st["listings_mercado_abaixo_piso"], st["listings_baratas_sem_mercado"], st["listings_after_filters"]) == (1, 1, 1)
    assert _funnel(st) == st["listings_fetched"] == 3
    assert s._set_status == "complete" and s._set_total == 1 and not s.__dict__.get("noref_rows")
    assert "1 com valor de mercado abaixo do piso" in "\n".join(s.funnel_summary_lines())
    foot = "\n".join(pp._origin_lines(dict(st), 1))
    assert "1 oferta(s) com valor de mercado abaixo dele e 1 barata(s)" in foot


def test_offer_above_the_floor_without_reference_stays_visible():
    s, opps = _scan([_card("Card Z", "099/100", 20)], {"001/100": 50.0})
    assert opps == [] and s._set_total == 1 and s._set_unpriced == 1


def test_card_by_card_source_is_not_asked_about_each_cheap_card():
    cards = [_card(f"Card {i}", f"{i:03d}/100", 0.1) for i in range(1, 30)]
    s, opps = _scan(cards, {c.collector_number: 0.2 for c in cards}, "pokemontcg")
    assert opps == [] and s.pricing.market_price_usd.call_count == 0


def test_without_the_bulk_source_the_cheap_offers_are_counted_as_not_checked():
    s = _scanner_with({("asc", "001/100"): 30.0}, None, [], tcgcsv_fallback=False)
    assert _run_scan_expansion(s, [_card("Card A", "001/100", 7)]) == []
    assert s.stats["listings_baratas_sem_mercado"] == 1


@pytest.mark.parametrize("buys", [[7], [7, 20]])
def test_bulk_source_down_never_ends_as_a_complete_set(buys):
    prov = _bulk({"001/100": 30.0})
    prov.prefill_set = lambda *a, **k: (setattr(prov, "last_prefill_status", "fetch_failed"), False)[1]
    cards = [_card(f"Card {i}", f"{i:03d}/100", b) for i, b in enumerate(buys, 1)]
    s, opps = _scan(cards, {}, "pokemontcg", {("asc", "002/100"): 50.0}, bulk=prov)
    assert s._set_status == "operational_failure" and len(opps) == len(buys) - 1


def test_cheap_copy_without_market_value_gives_way_to_the_sellers_next_copy():
    cheap, dear = _card("Card Z", "099/100", 7), _card("Card Z", "099/100", 20)
    dear.product_id += 1
    assert cheap.uid == dear.uid
    s, _ = _scan([cheap, dear], {"001/100": 50.0})
    assert s._set_total == 1 and s._set_all[0].price_brl == 20 * USD_BRL
    assert _funnel(s.stats) == 2


def test_floor_zero_turns_the_check_off():
    listings = [_card("Card B", "002/100", 0.05)]
    s = _scanner_with({}, None, listings, tcgcsv_fallback=False, max_misses=0)
    s.pricing, s.min_price_usd = _bulk({"002/100": 0.1}), 0.0
    assert len(_run_scan_expansion(s, listings)) == 1
