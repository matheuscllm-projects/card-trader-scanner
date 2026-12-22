"""Revisão 2026-12-22 — assinada/alterada, nome × referência, descrição do vendedor, códigos de set inexistentes,
coleções modernas do --skip-backcatalog e Retry-After não inteiro."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
for _p in (REPO_ROOT, Path(__file__).resolve().parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cardtrader_postprocess as pp  # noqa: E402
import cardtrader_scanner as sc  # noqa: E402
import ct_variants as cv  # noqa: E402
from test_b1_wiring import _opp, _plain_scanner, _xlsx_rows  # noqa: E402
from test_b1e import _real_provider  # noqa: E402

REAL = json.loads((REPO_ROOT / "tests/fixtures/ct/blueprint_117903_listings.json").read_text(encoding="utf-8"))["listings"]
BP = {117903: {"name": "Typhlosion", "fixed_properties": {"pokemon_rarity": "Holo Rare"}}}


def _raw(description=None, **props):
    r = json.loads(json.dumps(REAL[0]))
    r["properties_hash"].update(props)
    if description is not None:
        r["description"] = description
    return r


def _s():
    s = _plain_scanner()
    s.language, s.exclude_graded, s.min_price_usd = "en", True, 0.0
    s.hub_fee_rate = 0.06
    return s


# ───────── assinada / alterada ─────────
@pytest.mark.parametrize("prop", ["signed", "altered"])
def test_signed_or_altered_offer_never_passes_the_filters(prop):
    s = _s()
    assert s._passes_filters(s._parse_listing(_raw(), BP)) is True
    assert s._passes_filters(s._parse_listing(_raw(**{prop: True}), BP)) is False
    assert s._passes_filters(s._parse_listing(_raw(**{prop: "false"}), BP)) is True


@pytest.mark.parametrize("prop", ["signed", "altered"])
def test_signed_or_altered_copy_of_the_seller_never_validates_the_clean_one(prop):
    s = _s()
    o = _opp()
    o.listing = s._parse_listing(_raw(), BP)
    bad = _raw(**{prop: True})
    bad["price"]["cents"] = 10000                       # a assinada é a mais barata do mesmo vendedor
    s._enrich_validation(o, [bad, _raw()])
    assert o.live_price_brl == pytest.approx(345.36)
    s._enrich_validation(o, [bad])
    assert o.validation_status == "STALE"


# ───────── nome da oferta × nome do produto de referência (tcgcsv casa só por número) ─────────
def _prov(name, number="57/191", market=60.0):
    return _real_provider("ssp", 23651, "SV08: Surging Sparks", "2024-11-08T00:00:00",
                          [{"pid": 7, "name": name, "number": number, "rarity": "Double Rare",
                            "prices": [["Holofoil", market]]}])


def test_reference_of_another_card_with_the_same_number_is_incompatible():
    p = _prov("Pikachu ex")                             # incidente real: Palossand ex 057 × Pikachu ex 057/191
    assert p.market_price_usd("Pikachu ex", "ssp", "057", rarity="Ultra Rare") == 60.0
    assert p.market_price_usd("Palossand ex", "ssp", "057", rarity="Ultra Rare") is None
    assert p.last_ref_status == cv.INCOMPATIVEL
    assert "Palossand ex" in p.last_ref_reason and "Pikachu ex" in p.last_ref_reason
    assert p.last_tcg_url == "https://www.tcgplayer.com/product/7"


def test_full_number_tie_break_also_checks_the_name():
    p = _real_provider("wiz", 1418, "WoTC Promo", "1999-07-01T00:00:00", [
        {"pid": 1, "name": "Dark Gyarados", "number": "08/82", "rarity": "Promo", "prices": [["Normal", 90.0]]},
        {"pid": 2, "name": "Mew", "number": "8", "rarity": "Promo", "prices": [["Normal", 12.0]]}])
    assert p.market_price_usd("Meowth", "wiz", "008/082", rarity="Promo") is None
    assert p.last_ref_status == cv.INCOMPATIVEL


@pytest.mark.parametrize("ct,ref", [
    ("Charizard ☆ Gold Star δ Delta Species", "Charizard Star (Delta Species)"),
    ("Ampharos δ Delta Species", "Ampharos (Delta Species)"), ("Porygon2", "Porygon 2"),
    ("Farfetch'd", "Farfetchd"), ("Pokédex", "Pokedex"), ("Nidoran♀", "Nidoran F"), ("Flabébé", "Flabebe"),
    ("Basic Fire Energy", "Fire Energy"), ("Unown", "Unown [J]"), ("N", "N"), ("Ho-Oh LEGEND", "Ho-Oh (Top)"),
    ("Mewtwo EX", "M Mewtwo EX"), ("Meowstik", "Meowstic"), ("", "Pikachu"), ("ピカチュウ", "Pikachu"),
    ("Mr. Mime", "Mr Mime"), ("Rocket's Zapdos", "Rocket\u2019s Zapdos"), ("Dark Charizard", "Dark Charizard (4)"),
    ("Professor's Research", "Professor's Research (Professor Oak)"), ("Boss's Orders", "Boss's Orders (Giovanni)"),
    ("N's Zoroark ex", "N's Zoroark ex - 185/159"), ("Darkness Energy", "Basic Darkness Energy"), ("Dark Energy", "Energy"),
    ("Rapid Strike Urshifu VMAX", "Urshifu VMAX (Rapid Strike)"), ("Team Rocket", "Team Rocket's Mewtwo"), ("Ho-Oh", "HoOh"),
    ("White Kyurem EX", "White Kyurem EX - BW63 (Black Star Promo)"), ("Kyurem", "Black Kyurem"), ("Tapu Lele GX", "Tapu Lele GX (Secret)"),
    ("M Rayquaza EX", "Mega Rayquaza EX"), ("Charizard LV.X", "Charizard"), ("Rocket's Sneasel ex", "Rocket's Sneasel ex"), ("Pikachu & Zekrom GX", "Pikachu & Zekrom GX (Alternate Art Secret)")])
def test_same_card_with_different_spelling_is_never_a_conflict(ct, ref):
    assert cv.names_conflict(ct, ref) is False


@pytest.mark.parametrize("ct,ref", [("Exeggutor", "Hypno"), ("Palossand ex", "Pikachu ex"), ("Mewtwo V", "Lugia V"),
                                    ("Gardevoir GX", "Charizard GX"), ("Brock's Vulpix", "Misty's Seadra"),
                                    # só dono, forma ou tipo em comum não faz a mesma carta
                                    ("Team Rocket's Mewtwo ex", "Team Rocket's Nidoking ex"), ("Dark Blastoise", "Dark Charizard"),
                                    ("Mega Lucario ex", "Mega Gardevoir ex"), ("Alolan Vulpix", "Alolan Exeggutor"),
                                    ("Brock\u2019s Onix", "Brock's Geodude"), ("Uxie LV.X", "Mesprit LV.X"), ("Latias", "Latios"),
                                    ("Basic Fire Energy", "Basic Water Energy"), ("Mew ex", "Mewtwo ex"),
                                    ("Iron Hands ex", "Iron Valiant ex"), ("Tapu Lele GX", "Tapu Koko GX"),
                                    ("Professor Elm", "Professor Oak"), ("Black Kyurem ex", "White Kyurem ex"),
                                    ("Great Ball", "Great Tusk"), ("Double Rainbow Energy", "Double Colorless Energy"),
                                    ("Rare Candy", "Rare Fossil"), ("Pidgeot", "Pidgeotto"), ("Nidorino", "Nidorina"),
                                    ("Rapid Strike Urshifu VMAX", "Single Strike Urshifu VMAX"), ("Alolan Raichu", "Galarian Raichu")])
def test_different_cards_conflict_even_when_they_share_the_card_type(ct, ref):
    assert cv.names_conflict(ct, ref) is True


# ───────── descrição do vendedor contradiz a oferta (caso real: Typhlosion uf 017 "non holo", ref. US$ 979,82) ─────────
@pytest.mark.parametrize("desc", ["non holo", "NON-HOLO version", "light scratches", "Lightly Played", "NM/LP", "japanese",
                                  "proxy card", "signed by the artist", "small crease", "jumbo", "reverse holo",
                                  "Excellent", "NM/EX", "MP", "Poor", "GD", "edge wear", "print line", "stained", "JP", "ITA", "italiano",
                                  "Deutsch", "español", "NM or LP", "Not mint, LP", "no returns, played condition", "no returns. LP"])
def test_contradicting_description_is_flagged(desc):
    assert cv.seller_description_alert(desc, finish=cv.FIN_HOLO, first_edition=False), desc


@pytest.mark.parametrize("desc", ["", None, "17/115", "pack fresh, no scratches", "never played", "unplayed NM", "Near Mint",
                                  "no whitening", "not signed", "120 HP", "Pikachu ex", "Staraptor SP", "non reverse",
                                  "ships from Italy", "playset available", "see my other cards", "NM-M", "Italian seller", "damage free",
                                  "no scratches or whitening", "no creases, dents or scratches", "free of scratches", "scratch free",
                                  "without any damage", "no signs of whitening", "0 whitening", "LP free", "never been played",
                                  "Original, not a proxy", "ships from Japan", "no visible wear", "Pikachu 120 HP ex"])
def test_ordinary_description_is_not_flagged(desc):
    assert cv.seller_description_alert(desc, finish=cv.FIN_HOLO, first_edition=False) == "", desc


def test_description_rules_depend_on_the_offer_variant():
    a = cv.seller_description_alert
    assert a("non holo", finish=cv.FIN_NORMAL, first_edition=False) == ""
    assert a("reverse holo", finish=cv.FIN_REVERSE, first_edition=False) == ""
    assert a("Unlimited", finish=cv.FIN_HOLO, first_edition=False) == ""
    assert a("Unlimited", finish=cv.FIN_HOLO, first_edition=True)
    assert a("chinese", finish=cv.FIN_HOLO, first_edition=False, english=False) == ""      # scan --language zh-CN


def test_real_non_holo_listing_reaches_the_delivery_as_revisar(tmp_path):
    s = _s()
    l = s._parse_listing(_raw(), BP)                     # descrição real: "non holo"
    prov = _real_provider("uf", 1398, "EX Unseen Forces", "2005-08-01T00:00:00",
                          [{"pid": 90103, "name": "Typhlosion", "number": "17/115", "rarity": "Holo Rare",
                            "prices": [["Holofoil", 979.82]]}])
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    px = prov.market_price_usd(l.card_name, "uf", l.collector_number, rarity=l.rarity)
    opp = s._build_opportunity(l, px, prov)
    assert "non holo" in opp.seller_alert
    s._enrich_validation(opp, [_raw()])
    assert opp.validation_status == "VALIDATED_REAL" or opp.validation_status == "VALIDATED_MARKUP"
    row = _xlsx_rows(tmp_path, [opp])[2][0]
    assert "non holo" in row["Alerta Descrição"]
    df = pp.enrich_df(pd.DataFrame([row]))
    df["ref_age_dias"] = 1.0
    cfg = pp.DecisionConfig()
    dec, why = pp.classify_decision(df.iloc[0], cfg, check_liquidity=False)
    assert dec == "REVISAR" and "non holo" in why
    df["Alerta Descrição"] = None
    df["alerta_vendedor"] = None                         # sem o alerta a MESMA linha seria COMPRA
    assert pp.classify_decision(df.iloc[0], cfg, check_liquidity=False)[0] == "COMPRA"


# ───────── set pedido que não existe na CardTrader: nunca "scan ok, 0 deals" ─────────
def _run_main(tmp_path, monkeypatch, argv, expansions):
    class FakeCT:
        rate_limit_hits = 0

        def __init__(self, *_a, **_k):
            pass

        def list_expansions(self, *_a):
            return expansions

        def list_blueprints(self, *_a, **_k):
            return []

        def list_listings_by_expansion(self, *_a, **_k):
            return []
    monkeypatch.setenv("CT_JWT", "x")
    monkeypatch.setattr(sc, "CardTraderClient", FakeCT)
    monkeypatch.setattr(sc, "get_usd_to_brl", lambda c: 5.0)
    monkeypatch.setattr(sc, "get_eur_to_brl", lambda c: 6.0)
    monkeypatch.setattr(sc, "SKIP_LIST_FILE", sc.SKIP_LIST_FILE)
    monkeypatch.setattr(sc, "CACHE_DB", sc.CACHE_DB)
    out = tmp_path / "out.xlsx"
    monkeypatch.setattr(sys, "argv", ["x", "--state-dir", str(tmp_path / "st"), "--output", str(out), *argv])
    try:
        sc.main()
        return 0, out
    except SystemExit as e:
        return e.code, out


EXPS = [{"id": 1, "code": "svi", "name": "Scarlet & Violet", "game_id": 5}]


def test_all_requested_sets_unknown_is_an_error_not_an_empty_scan(tmp_path, monkeypatch):
    code, out = _run_main(tmp_path, monkeypatch, ["--sets", "sv3pt5", "xyzw"], EXPS)
    assert code == 2 and not out.exists()


def test_some_requested_sets_unknown_are_reported_as_not_evaluated(tmp_path, monkeypatch):
    code, out = _run_main(tmp_path, monkeypatch, ["--sets", "svi", "sv3pt5"], EXPS)
    assert code == sc.EXIT_SET_OPERATIONAL_FAILURE and out.exists()
    head = pp._set_outcome_header(pp._read_scan_stats(out))
    assert "sv3pt5" in head and "NÃO avaliados" in head


def test_vintage_ignores_the_config_list(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "load_config", lambda: {"sets": ["naoexiste"]})
    assert _run_main(tmp_path, monkeypatch, ["--vintage"], [{"id": 2, "code": "bs", "name": "Base Set"}])[0] == 0


def test_known_set_only_still_exits_zero(tmp_path, monkeypatch):
    assert _run_main(tmp_path, monkeypatch, ["--sets", "svi"], EXPS)[0] == 0


# ───────── coleções modernas ─────────
def _g1():
    txt = (REPO_ROOT / ".claude/commands/scan.md").read_text(encoding="utf-8")
    return txt.split("**G1 —")[1].split("--sets ")[1].split("\\")[0].split()


def test_skip_backcatalog_keeps_every_modern_set_of_group_1():
    kept = [e["code"] for e in sc.filter_modern_sets([{"code": c} for c in _g1()])]
    assert len(_g1()) == 21 and kept == _g1()


def test_config_default_sets_are_cardtrader_codes_with_a_reference():
    cfg = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))["sets"]
    assert cfg and [c for c in cfg if c not in sc.CT_SET_TO_TCGCSV_GROUP_IDS] == []


# ───────── Retry-After fracionário/data não derruba o set ─────────
@pytest.mark.parametrize("header", ["1.5", "Tue, 22 Dec 2026 10:00:00 GMT", ""])
def test_retry_after_that_is_not_an_integer_still_retries(monkeypatch, header):
    slept = []
    monkeypatch.setattr(sc.time, "sleep", slept.append)
    ct = sc.CardTraderClient("jwt", delay=0)
    bad, ok = MagicMock(status_code=429, headers={"Retry-After": header}), MagicMock(status_code=200)
    ok.json.return_value = [1]
    ct.session = MagicMock()
    ct.session.get.side_effect = [bad, ok]
    assert ct._get("/x") == [1] and all(0 < x <= 60 for x in slept) and slept


# ───────── CardTrader devolveu 0 ofertas: não é "0 deals" ─────────
def test_set_with_cards_and_zero_offers_is_announced_in_the_delivery(tmp_path, monkeypatch):
    s = _s()
    s.stats.update(listings_fetched=0, listings_after_filters=0, expansions_scanned=0)
    s.per_set_timeout_s, s.ignore_skip_list, s.max_consecutive_misses, s.tcgcsv = 0, True, 0, None
    s.pricing = MagicMock(spec=sc.TcgCsvFallbackProvider)
    s.pricing.name, s.tcgcsv_fallback = "tcgcsv", False
    s.ct = MagicMock()
    s.ct.list_blueprints.return_value = [{"id": 1, "name": "X"}]
    s.ct.list_listings_by_expansion.return_value = []
    s.scan([{"id": 1, "code": "svi", "name": "SV"}])
    assert s.stats["sets_zero_ofertas"] == "svi"
    head = pp._set_outcome_header(s.stats)
    assert "0 ofertas" in head and "svi" in head


# ───────── cópia suspeita × cópia limpa do mesmo vendedor ─────────
def test_cheaper_suspicious_copy_does_not_hide_the_clean_one_of_the_same_seller():
    s = _s()
    bad, good = _raw("non holo"), _raw("17/115")
    bad["id"], good["id"] = 1, 2
    bad["price"]["cents"], good["price"]["cents"] = 10000, 34536
    kept, _ = s._ingest_raw_listings([bad, good], BP)
    assert sorted((l.product_id, l.description_flagged) for l in kept.values()) == [(1, True), (2, False)]
    for wanted, live in ((good, 345.36), (bad, 100.0)):          # cada uma é conferida pela sua própria oferta
        o = _opp()
        o.finish, o.listing = cv.FIN_HOLO, s._parse_listing(wanted, BP)
        s._enrich_validation(o, [bad, good])
        assert o.live_price_brl == pytest.approx(live)


def test_clean_offer_validated_only_by_a_suspicious_copy_carries_the_alert():
    s = _s()
    o = _opp()
    o.finish, o.listing = cv.FIN_HOLO, s._parse_listing(_raw("17/115"), BP)
    s._enrich_validation(o, [_raw("non holo")])
    assert o.live_price_brl and "non holo" in o.seller_alert


# ───────── impressão especial declarada só de um lado ─────────
@pytest.mark.parametrize("name,version,product,hit", [
    ("Pikachu", "", "Pikachu (Staff)", "staff"), ("Pikachu", "Prerelease", "Pikachu", "prerelease"),
    ("Eevee", "Poké Ball Reverse Holo", "Eevee", "poke ball"), ("Eevee", "", "Eevee (Master Ball Pattern)", "master ball"),
    ("Gengar", "Cosmos Holo", "Gengar", "cosmos"), ("Lusamine", "1st Place Pokemon League", "Lusamine", "league")])
def test_special_print_on_one_side_only_is_flagged(name, version, product, hit):
    assert hit in cv.print_mismatch_alert(name, version, product)


@pytest.mark.parametrize("name,version,product", [
    ("Pikachu", "", "Pikachu"), ("Pikachu ex", "Special Illustration Rare | 161/131", "Pikachu ex - 161/131"), ("X", None, ""),
    ("Eevee", "Master Ball", "Eevee (Master Ball Pattern)"), ("Pikachu", "Staff | Prerelease", "Pikachu (Prerelease) [Staff]"),
    ("Poké Ball", "", "Poke Ball"), ("Master Ball", "", "Master Ball (Ace Spec)"), ("Charizard", "Holo Rare", "Charizard (Secret)")])
def test_ordinary_version_text_is_not_flagged(name, version, product):
    assert cv.print_mismatch_alert(name, version, product) == ""


def test_staff_reference_never_turns_a_regular_offer_into_compra(tmp_path):
    s = _s()
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    l = s._parse_listing(_raw("17/115"), BP)
    def build(product):
        prov = _real_provider("uf", 1398, "EX Unseen Forces", "2005-08-01T00:00:00",
                              [{"pid": 1, "name": product, "number": "17/115", "rarity": "Holo Rare", "prices": [["Holofoil", 979.82]]}])
        o = s._build_opportunity(l, prov.market_price_usd(l.card_name, "uf", l.collector_number, rarity=l.rarity), prov)
        s._enrich_validation(o, [_raw("17/115")])
        df = pp.enrich_df(pd.DataFrame([_xlsx_rows(tmp_path, [o])[2][0]]))
        df["ref_age_dias"] = 1.0
        return pp.classify_decision(df.iloc[0], pp.DecisionConfig(), check_liquidity=False)
    assert build("Typhlosion")[0] == "COMPRA"
    dec, why = build("Typhlosion (Staff)")
    assert dec == "REVISAR" and "staff" in why


# ───────── recuperação de run interrompido ─────────
def test_recovery_keeps_inferred_and_alerts_so_the_row_is_not_promoted(tmp_path):
    from dataclasses import asdict
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import recover_from_checkpoint as rec
    o = _opp()
    o.ref_compatible, o.ref_inferred, o.ref_swap = True, "só tem a impressão holo", "trocada"
    o.seller_alert, o.version_alert, o.edition = "lp", "a oferta é da versão especial staff", cv.ED_NONE
    back = rec._reconstruct_opportunity(json.loads(json.dumps(asdict(o))))
    assert asdict(back) == asdict(o)
    assert _xlsx_rows(tmp_path, [back])[2][0]["Ref Compatível"] == "Inferido"      # antes: "Sim" (liberada para COMPRA)


def test_priority_list_has_only_cardtrader_codes_with_a_reference():
    assert [c for c in sc.PRIORITY_SET_CODES if c not in sc.CT_SET_TO_TCGCSV_GROUP_IDS] == []


# ───────── 2ª revisão ─────────
def test_contradiction_at_the_end_of_a_long_description_still_reaches_the_row():
    s = _s()
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    l = s._parse_listing(_raw("Loja com envio rápido. " * 20 + "Card is non holo, lightly played"), BP)
    prov = _real_provider("uf", 1398, "EX Unseen Forces", "2005-08-01T00:00:00",
                          [{"pid": 1, "name": "Typhlosion", "number": "17/115", "rarity": "Holo Rare", "prices": [["Holofoil", 979.82]]}])
    o = s._build_opportunity(l, prov.market_price_usd(l.card_name, "uf", l.collector_number, rarity=l.rarity), prov)
    assert l.description_flagged and "non holo" in o.seller_alert


def _clean(cents, _id, **props):
    r = _raw("17/115", **props)
    r["price"]["cents"], r["id"] = cents, _id
    return r


def test_copy_in_another_language_never_validates_the_english_one():
    s = _s()
    o = _opp()
    o.listing = s._parse_listing(_clean(34536, 1), BP)
    s._enrich_validation(o, [_clean(5000, 2, pokemon_language="it"), _clean(34536, 1)])
    assert o.live_price_brl == pytest.approx(345.36)
    s._enrich_validation(o, [_clean(5000, 2, pokemon_language="it")])
    assert o.validation_status == "STALE"


@pytest.mark.parametrize("live_id,status,decision", [(1, "VALIDATED_REAL", "COMPRA"), (2, "OUTRO_ANUNCIO", "REVISAR")])
def test_much_cheaper_live_price_only_counts_for_the_same_listing(tmp_path, live_id, status, decision):
    s = _s()
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    l = s._parse_listing(_clean(34536, 1), BP)
    prov = _real_provider("uf", 1398, "EX Unseen Forces", "2005-08-01T00:00:00",
                          [{"pid": 1, "name": "Typhlosion", "number": "17/115", "rarity": "Holo Rare", "prices": [["Holofoil", 979.82]]}])
    o = s._build_opportunity(l, prov.market_price_usd(l.card_name, "uf", l.collector_number, rarity=l.rarity), prov)
    s._enrich_validation(o, [_clean(5000, live_id)])
    assert o.validation_status == status
    df = pp.enrich_df(pd.DataFrame([_xlsx_rows(tmp_path, [o])[2][0]]))
    df["ref_age_dias"] = 1.0
    assert pp.classify_decision(df.iloc[0], pp.DecisionConfig(), check_liquidity=False)[0] == decision


def test_declared_print_picks_its_own_product_among_the_same_number():
    p = _real_provider("pre", 23821, "SV: Prismatic Evolutions", "2025-01-17T00:00:00", [
        {"pid": i, "name": n, "number": "074/131", "rarity": "Common", "prices": [["Normal", px]]}
        for i, (n, px) in enumerate([("Eevee", 0.3), ("Eevee (Poke Ball Pattern)", 9.0), ("Eevee (Master Ball Pattern)", 60.0)], 1)])
    s = _s()
    bp = {117903: {"name": "Eevee", "version": "Master Ball", "fixed_properties": {"pokemon_rarity": "Common"}}}
    l = s._parse_listing(_raw("", collector_number="074"), bp)
    l.set_code = "pre"
    assert s._ask(p, l) == 60.0 and p.last_product_name == "Eevee (Master Ball Pattern)"
    l.version = ""
    assert s._ask(p, l) == 0.3                       # a versão da oferta anterior não vaza para a seguinte
    l.version = "Staff"
    assert s._ask(p, l) == 0.3 and "staff" in cv.print_mismatch_alert(l.card_name, l.version, p.last_product_name)


@pytest.mark.parametrize("product", ["Pikachu (Pokemon Center Exclusive)", "Pikachu (Sheen Holo)", "Pikachu (Build & Battle)",
                                     "Pikachu (Holiday Calendar)", "Pikachu (Professor Program)"])
def test_promo_reference_for_a_regular_offer_is_flagged(product):
    assert cv.print_mismatch_alert("Pikachu", "", product)
