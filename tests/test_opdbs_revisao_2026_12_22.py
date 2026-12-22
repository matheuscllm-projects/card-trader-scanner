# -*- coding: utf-8 -*-
"""Revisão 2026-12-22 (op + dbs): oferta sem preço, alterada, referência do acabamento errado, conferência de
checkout e expansão com falha de API."""

import pytest

import dbs_scanner as dbs
import op_scanner as op

MODS = pytest.mark.parametrize("mod", [op, dbs])
RATES = {"BRL": 5.0, "USD": 1.0, "EUR": 0.8, "_fonte": "teste"}
EXP = {"id": 1, "code": "x1", "name": "Expansão X"}


def _offer(cents, **props):
    return {"price": {"cents": cents, "currency": "BRL"}, "quantity": 1,
            "properties_hash": {"condition": "Near Mint", **props}}


def _bp(i, version=""):
    return {"id": i, "name": f"Carta {i}", "version": version, "tcg_player_id": i,
            "fixed_properties": {"collector_number": f"X-{i:03d}"}}


def _rows(mod, offers, market=100.0, low=100.0):
    idx = {i: {"name": f"Carta {i}", "url": f"https://tcg/{i}", "prices": {"Foil": market}, "lows": {"Foil": low}} for i in offers}
    return mod.build_rows(EXP, [_bp(i) for i in offers], offers, idx, RATES, 10.0)


@MODS
def test_offer_without_price_does_not_hide_the_valid_one(mod):
    bad = _offer(0)
    none = dict(_offer(1), price=None)
    assert mod.cheapest_offer_brl([bad, _offer(9000), none], RATES)[0] == 90.0
    rows, stats, _ = _rows(mod, {1: [bad, _offer(9000)]})
    assert [r["ct_brl"] for r in rows] == [90.0] and stats["sem_preco_valido"] == 0


@MODS
def test_altered_offer_is_rejected(mod):
    assert not mod.offer_ok(_offer(100, altered=True))
    assert mod.offer_ok(_offer(100, altered=False, signed=False))


# ── referência: nunca o preço de OUTRO acabamento ──
@MODS
def test_normal_without_market_price_never_uses_the_foil_price(mod):
    assert mod.pick_subtype(None, {"Normal": None, "Foil": 40.0}) is None
    assert mod.pick_subtype("Foil", {"Normal": 1.0, "Foil": None}) is None
    assert mod.pick_subtype("Foil", {"Normal": 1.0, "Foil": 40.0}) == ("Foil", 40.0)
    assert mod.pick_subtype("Non-Foil", {"Normal": 1.0, "Foil": 40.0}) == ("Normal", 1.0)


@MODS
def test_index_keeps_the_unpriced_subtype_so_the_card_goes_to_semref(mod, monkeypatch):
    def fake(url, _file, _h):
        if url.endswith("/groups"):
            return {"results": [{"groupId": 1}]} if f"/{mod.TCGCSV_CATEGORIES[0]}/" in url else {"results": []}
        if url.endswith("/products"):
            return {"results": [{"productId": 1, "name": "Carta 1", "url": "https://tcg/1",
                                 "extendedData": [{"name": "Number", "value": "X-001"}]}]}
        return {"results": [{"productId": 1, "subTypeName": "Normal", "marketPrice": None, "lowPrice": 3.0},
                            {"productId": 1, "subTypeName": "Foil", "marketPrice": 40.0, "lowPrice": 38.0}]}
    monkeypatch.setattr(mod, "_cached_json", fake)
    idx = mod.load_tcg_index(log=lambda *_: None)
    rows, stats, semref = mod.build_rows(EXP, [_bp(1)], {1: [_offer(2500)]}, idx, RATES, 10.0)
    assert rows == [] and stats["sem_ref_tcg"] == 1          # antes: margem 87,5% contra o preço da Foil
    assert semref[0]["motivo"] == "produto tcgcsv sem market price"


# ── conferência de checkout ──
def _md(mod, rows, stats, **meta):
    base = {"data": "t", "expansoes": "x1", "fx": 5.0, "fx_fonte": "t", "threshold": 0.30, "min_price_usd": 10.0}
    return mod.build_markdown(rows, stats, {**base, **meta})


@MODS
def test_checkout_price_replaces_the_raw_one_and_the_false_deal_leaves_compra(mod):
    rows, stats, _ = _rows(mod, {1: [_offer(34000)], 2: [_offer(30000)], 3: [_offer(45000)]})   # ref. R$ 500: 32%, 40%, 10%
    asked = []

    def fetch(b):
        asked.append(b)
        return [_offer({1: 40000, 2: 33000}[b]), _offer(100, altered=True)]
    mod.confirm_checkout(rows, RATES, 0.30, fetch, stats)
    assert asked == [1, 2]                                    # só quem passava no corte
    by = {r["bp_id"]: r for r in rows}
    assert by[1]["margem"] == pytest.approx(0.20) and by[1]["ct_scan_brl"] == 340.0
    assert by[2]["margem"] == pytest.approx(0.34) and by[2]["preco_ct"] == "checkout" and by[3]["preco_ct"] == "scan"
    md = _md(mod, rows, stats)
    assert "COMPRA (margem ≥ 30%) — 1" in md and "conferido em 2 linha(s)" in md


@MODS
def test_unconfirmed_checkout_goes_to_revisar_and_never_disappears(mod):
    rows, stats, _ = _rows(mod, {i: [_offer(30000)] for i in range(1, 7)})
    calls = []

    def fetch(b):
        calls.append(b)
        if b == 1:
            return []
        raise RuntimeError("HTTP 500")
    mod.confirm_checkout(rows, RATES, 0.30, fetch, stats)
    assert calls == [1, 2, 3, 4]                              # 3 falhas seguidas: para de insistir
    md = _md(mod, rows, stats)
    assert "COMPRA (margem ≥ 30%) — 0" in md and "checkout não conferido) — 6" in md
    assert "oferta não encontrada na conferência" in md and "API da CardTrader falhando" in md


# ── expansão com falha de API ──
@MODS
def test_one_failing_expansion_does_not_kill_the_run_and_is_reported(mod, monkeypatch, tmp_path, capsys):
    exps = [{"id": 1, "code": "a1", "name": "A"}, {"id": 2, "code": "b2", "name": "B"}]
    monkeypatch.setenv("CT_JWT", "x")
    monkeypatch.setattr(mod, "fetch_op_expansions" if mod is op else "fetch_dbs_expansions", lambda h: exps)
    monkeypatch.setattr(mod, "resolve_rates", lambda f: RATES)
    monkeypatch.setattr(mod, "load_tcg_index", lambda **k: {5: {"name": "Carta 5", "url": "https://tcg/5", "number": "X-005",
                                                                "prices": {"Foil": 100.0}, "lows": {}}})
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: (_ for _ in ()).throw(mod.requests.ConnectionError()))

    def bps(eid, _h):
        if eid == 1:
            raise RuntimeError("HTTP 502")
        return [_bp(5)]
    monkeypatch.setattr(mod, "fetch_blueprints", bps)
    monkeypatch.setattr(mod, "fetch_offers", lambda *_: {5: [_offer(30000)]})
    monkeypatch.setattr(mod, "fetch_blueprint_offers", lambda *_: [_offer(31000)])
    code = mod.main(["--expansions", "a1", "b2", "--out", str(tmp_path / "s")])
    md = (tmp_path / "s.md").read_text(encoding="utf-8")
    assert code == 23 and "NÃO avaliada(s) por falha operacional: a1" in md
    assert "Carta 5" in md and "PARCIAL" not in md


@MODS
def test_two_foil_kinds_without_a_hint_are_not_chosen_alphabetically(mod):
    assert mod.pick_subtype(None, {"Foil": 40.0, "Holofoil": 5.0}) is None
    idx = {1: {"name": "Carta 1", "url": "u", "prices": {"Foil": 40.0, "Holofoil": 5.0}, "lows": {}}}
    rows, _, semref = mod.build_rows(EXP, [_bp(1)], {1: [_offer(2500)]}, idx, RATES, 10.0)
    assert rows == [] and "mais de um acabamento" in semref[0]["motivo"]


@MODS
@pytest.mark.parametrize("ref_number,matches", [("X-001", 1), ("001", 1), ("Y-001", 0)])
def test_secondary_join_never_crosses_set_prefixes(mod, ref_number, matches):
    idx = {9: {"name": "Carta 1", "url": "u", "number": ref_number, "prices": {"Foil": 100.0}, "lows": {}}}
    bp = dict(_bp(1), tcg_player_id=None)
    rows, _, _ = mod.build_rows(EXP, [bp], {1: [_offer(30000)]}, idx, RATES, 10.0, sec_index=mod.build_secondary_index(idx))
    assert len(rows) == matches


@MODS
def test_api_blip_in_one_expansion_does_not_turn_off_the_check_of_the_next(mod, monkeypatch, tmp_path):
    exps = [{"id": 1, "code": "a1", "name": "A"}, {"id": 2, "code": "b2", "name": "B"}]
    monkeypatch.setenv("CT_JWT", "x")
    monkeypatch.setattr(mod, "fetch_op_expansions" if mod is op else "fetch_dbs_expansions", lambda h: exps)
    monkeypatch.setattr(mod, "resolve_rates", lambda f: RATES)
    monkeypatch.setattr(mod, "load_tcg_index", lambda **k: {i: {"name": f"Carta {i}", "url": f"https://tcg/{i}", "number": "",
                                                                "prices": {"Foil": 100.0}, "lows": {}} for i in range(1, 6)})
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: (_ for _ in ()).throw(mod.requests.ConnectionError()))
    monkeypatch.setattr(mod, "fetch_blueprints", lambda e, _h: [_bp(i) for i in ((1, 2, 3, 4) if e == 1 else (5,))])
    monkeypatch.setattr(mod, "fetch_offers", lambda *_: {i: [_offer(30000)] for i in range(1, 6)})

    def checkout(b, _h):
        if b != 5:
            raise RuntimeError("HTTP 500")
        return [_offer(31000)]
    monkeypatch.setattr(mod, "fetch_blueprint_offers", checkout)
    assert mod.main(["--expansions", "a1", "b2", "--out", str(tmp_path / "s")]) == 0
    md = (tmp_path / "s.md").read_text(encoding="utf-8")
    assert "COMPRA (margem ≥ 30%) — 1" in md and "conferido em 1 linha(s)" in md
