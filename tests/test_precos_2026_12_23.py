"""Correção 2026-12-23: impressão especial não casa com o nome de outra carta nem com a premiação de outra colocação."""
import pandas as pd
import pytest

import cardtrader_postprocess as pp
import ct_variants as cv
from test_piso_valor_de_mercado import _card, _funnel, _scan
from test_revisao_2026_12_22 import _raw, _real_provider, _s


def _cands(*names):
    return [{"pid": i, "name": n, "number": "5"} for i, n in enumerate(names, 1)]


def _pick(names, offer, version):
    chosen, why = cv.resolve_candidates(_cands(*names), offer, "5", version=version)
    return (chosen or {}).get("name"), why


# ───────── (1) nome de outra carta ─────────
@pytest.mark.parametrize("offer,other", [
    ("Pikachu", "Flying Pikachu (Staff)"), ("Pikachu", "Surfing Pikachu (Staff)"), ("Blastoise", "Dark Blastoise (Staff)"),
    ("Meowth", "Rocket's Meowth - 5 (Staff)"), ("Pikachu", "Pikachu VMAX (Staff)"), ("Raichu", "Alolan Raichu [Staff]")])
def test_declared_print_never_picks_another_card_that_contains_the_name(offer, other):
    name, why = _pick([other, "Snorlax"], offer, "Staff")
    assert name is None and "ambígua" in why
    name, _ = _pick([other, offer], offer, "Staff")                  # existe a carta certa, sem Staff: sai com aviso
    assert name == offer and "staff" in cv.print_mismatch_alert(offer, "Staff", name)


@pytest.mark.parametrize("offer,version,product", [
    ("Pikachu", "Staff", "Pikachu (Staff)"), ("Pikachu", "Staff", "Pikachu - 5/25 (Staff)"), ("Pikachu", "Staff", "Pikachu 005/025 [Staff]"),
    ("Pikachu", "Staff", "Pikachu - Staff"), ("Pikachu", "Staff", "Pikachu Staff"), ("Flying Pikachu", "Staff", "Flying Pikachu (Staff)"),
    ("Dark Blastoise", "Staff", "Dark Blastoise (Staff)"), ("Rocket's Meowth", "Staff", "Rocket\u2019s Meowth (Staff)"),
    ("Pikachu (5)", "Staff", "Pikachu - 5 (Staff)"), ("Eevee", "Poké Ball", "Eevee (Poke Ball Pattern)"),
    ("Gengar", "Cosmos Holo", "Gengar - Cosmos Holo"), ("Porygon2", "Staff", "Porygon2 (Staff)"),
    ("Poké Ball", "Staff", "Poke Ball (Staff)"), ("Ho-Oh", "Staff", "Ho-Oh (Staff)")])
def test_declared_print_still_picks_the_same_card(offer, version, product):
    assert _pick([product, "Snorlax"], offer, version) == (product, "")


def test_provider_never_prices_staff_pikachu_with_flying_pikachu():
    p = _real_provider("pre", 23821, "SV: Prismatic Evolutions", "2025-01-17T00:00:00", [
        {"pid": i, "name": n, "number": "074/131", "rarity": "Common", "prices": [["Normal", px]]}
        for i, (n, px) in enumerate([("Flying Pikachu (Staff)", 90.0), ("Pikachu", 3.0)], 1)])
    s = _s()
    l = s._parse_listing(_raw("", collector_number="074"), {117903: {
        "name": "Pikachu", "version": "Staff", "fixed_properties": {"pokemon_rarity": "Common"}}})
    l.set_code = "pre"
    assert s._ask(p, l) == 3.0 and p.last_product_name == "Pikachu"
    assert "staff" in cv.print_mismatch_alert(l.card_name, l.version, p.last_product_name)


def _opp_for(product, name="Pikachu", version="Staff"):
    """Oferta → provedor (único candidato no número) → linha do relatório."""
    p = _real_provider("pre", 23821, "SV: Prismatic Evolutions", "2025-01-17T00:00:00", [
        {"pid": 1, "name": product, "number": "074/131", "rarity": "Common", "prices": [["Normal", 90.0]]}])
    s = _s()
    s.threshold, s.keep_all_priced, s.chase_only = 0.30, True, False
    s.stats.update(tcg_price_found=0, opportunities_found=0, priced_below_threshold=0)
    l = s._parse_listing(_raw("", collector_number="074"), {117903: {
        "name": name, "version": version, "fixed_properties": {"pokemon_rarity": "Common"}}})
    l.set_code = "pre"
    price = s._ask(p, l)
    assert price == 90.0 and p.last_product_name == product
    return s._build_opportunity(l, price, p)


@pytest.mark.parametrize("product", ["Flying Pikachu (Staff)", "Pikachu VMAX (Staff)", "Flying Pikachu - 074/131 [Staff]"])
def test_only_candidate_with_another_card_name_carries_the_alert(product):
    alert = _opp_for(product).version_alert
    assert "nome da referência" in alert and "Pikachu" in alert and product in alert


@pytest.mark.parametrize("name,version,product", [
    ("Pikachu", "Staff", "Pikachu - 5/25 (Staff)"), ("Pikachu", "Staff", "Pikachu (Staff)"),
    ("Flying Pikachu", "Staff", "Flying Pikachu (Staff)"), ("Pikachu", "", "Pikachu"),
    ("Pikachu", "", "Flying Pikachu")])                              # carta comum: nada muda
def test_only_candidate_of_the_same_card_or_without_print_has_no_alert(name, version, product):
    assert _opp_for(product, name, version).version_alert == ""


def test_empty_reference_name_never_adds_the_name_alert():
    for ref in ("", None):
        assert cv.print_mismatch_alert("Pikachu", "", ref) == ""
        alert = cv.print_mismatch_alert("Pikachu", "Staff", ref)
        assert "staff" in alert and "nome da referência" not in alert


# ───────── (2) colocação ─────────
_PLACES = {"1st Place": "1st place", "2nd Place": "2nd place", "3rd Place": "3rd place", "4th Place": "4th place",
           "Champion": "champion", "Finalist": "finalist", "Semi-Finalist": "semi-finalist",
           "Quarter-Finalist": "quarter-finalist", "Top 4": "top 4", "Top 8": "top 8", "Top 16": "top 16", "Top 32": "top 32"}


@pytest.mark.parametrize("offer", _PLACES)
def test_each_placement_only_matches_itself(offer):
    mark = _PLACES[offer]
    assert cv.print_markers(f"{offer} Pokemon League") == {mark, "league"}
    for ref in _PLACES:
        alert = cv.print_mismatch_alert("Lusamine", f"{offer} Pokemon League", f"Lusamine ({ref} Pokemon League)")
        if ref == offer:
            assert alert == ""
        else:
            assert f"a oferta é da versão especial {mark} e" in alert, (offer, ref, alert)
            assert f"a referência é da versão especial {_PLACES[ref]} e" in alert, (offer, ref, alert)
    # colocação de um lado só, nos dois sentidos
    assert f"a oferta é da versão especial {mark} e" in cv.print_mismatch_alert(
        "Lusamine", f"{offer} Pokemon League", "Lusamine (Pokemon League)")
    assert f"a referência é da versão especial {mark} e" in cv.print_mismatch_alert(
        "Lusamine", "Pokemon League", f"Lusamine ({offer} Pokemon League)")


@pytest.mark.parametrize("version", ["4th Place Pokemon League", "Fourth Place Pokemon League"])
def test_fourth_place_never_picks_the_first_place_product(version):
    first, fourth = "Lusamine (1st Place Pokemon League)", "Lusamine (4th Place Pokemon League)"
    assert _pick([first, "Snorlax"], "Lusamine", version)[0] is None
    assert _pick([first, fourth], "Lusamine", version) == (fourth, "")


@pytest.mark.parametrize("version,product", [
    ("First Place", "Lusamine (1st Place)"), ("2nd-Place", "Lusamine (Second Place)"), ("Semi Finalist", "Lusamine (Semifinalist)"),
    ("Top Thirty-Two", "Lusamine (Top 32)"), ("", "Champions Festival"), ("", "Champion's Path Pikachu")])
def test_same_placement_in_another_spelling_is_not_flagged(version, product):
    offer = "Lusamine" if version else product
    assert cv.print_mismatch_alert(offer, version, product) == ""
    assert version or cv.print_markers(product) == set()


@pytest.mark.parametrize("a,b", [("1º Lugar", "4º Lugar"), ("2ª Lugar", "3° Lugar"), ("Primeiro Lugar", "Segundo Lugar"),
                                 ("Top  4", "Top  8"), ("1st   Place", "4th   Place"), ("1º Lugar", ""), ("Top  4", "")])
def test_placement_in_portuguese_or_with_extra_spaces_is_told_apart(a, b):
    for x, y in ((a, b), (b, a)):
        assert "versão especial" in cv.print_mismatch_alert("Lusamine", f"{x} Pokemon League", f"Lusamine ({y} Pokemon League)")
        assert _pick([f"Lusamine ({y} Pokemon League)", "Snorlax"], "Lusamine", f"{x} Pokemon League")[0] is None


@pytest.mark.parametrize("version,product", [("1º Lugar", "Lusamine (1st Place)"), ("Top  4", "Lusamine (Top 4)"),
                                             ("4th Place", "Lusamine (4° Lugar)"), ("Terceiro Lugar", "Lusamine (3rd  Place)")])
def test_same_placement_in_portuguese_or_with_extra_spaces_matches(version, product):
    assert cv.print_mismatch_alert("Lusamine", version, product) == ""


# ───────── Codex rodada 1: o que faz parte do nome da carta ─────────
@pytest.mark.parametrize("offer,product", [
    ("Porygon", "Porygon 2 (Staff)"), ("Porygon 2", "Porygon (Staff)"), ("Porygon", "Porygon2 (Staff)"),
    ("Unown [A]", "Unown [B] (Staff)"), ("Unown (A)", "Unown (B) (Staff)"), ("Unown - A", "Unown - B (Staff)"), ("Unown [!]", "Unown [?] (Staff)"),
    ("Unown", "Unown [B] (Staff)"), ("Pikachu", "Pikachu (Full Art) (Staff)")])
def test_number_or_letter_of_the_card_name_is_not_ignored(offer, product):
    assert "nome da referência" in cv.print_mismatch_alert(offer, "Staff", product)
    assert _pick([product, "Snorlax"], offer, "Staff")[0] is None


@pytest.mark.parametrize("offer,version,product", [
    ("Porygon 2", "Staff", "Porygon2 (Staff)"), ("Porygon2", "Staff", "Porygon 2 - 5/25 (Staff)"),
    ("Unown [A]", "Staff", "Unown [A] (Staff)"), ("Unown [A]", "Staff", "Unown A - 005 (Staff)"),
    ("Pikachu", "Staff", "Pikachu - SWSH020 (Staff)"), ("Pikachu", "Staff", "Pikachu - SM12a (Staff)"), ("Pikachu", "Full Art | Staff", "Pikachu (Full Art) (Staff)")])
def test_same_name_with_number_or_letter_still_matches(offer, version, product):
    assert _pick([product, "Snorlax"], offer, version) == (product, "")
    assert cv.print_mismatch_alert(offer, version, product) == ""


@pytest.mark.parametrize("offer,version,common,special", [
    ("Poke Ball", "Poké Ball", "Poke Ball", "Poke Ball (Poke Ball Pattern)"),
    ("Poké Ball", "Poké Ball", "Pokeball", "Poke Ball (Poke Ball Pattern)"),
    ("Master Ball", "Master Ball", "Master Ball", "Master Ball Master Ball Pattern"),
    ("Team Rocket's Great Ball", "Great Ball", "Team Rocket's Great Ball", "Team Rocket's Great Ball (Great Ball Pattern)"),
    ("Pokémon League Headquarters", "League", "Pokemon League Headquarters", "Pokemon League Headquarters (League)")])
def test_print_with_the_same_words_as_the_card_name(offer, version, common, special):
    assert _pick([common, special], offer, version) == (special, "")
    assert cv.print_mismatch_alert(offer, version, special) == ""
    assert "a oferta é da versão especial" in cv.print_mismatch_alert(offer, version, common)
    assert "a referência é da versão especial" in cv.print_mismatch_alert(offer, "", special)
    assert cv.print_mismatch_alert(offer, "", common) == ""


@pytest.mark.parametrize("ball", ["Master Ball", "Poke Ball"])
def test_ball_pattern_without_parentheses_wins_the_tie(ball):
    special = f"Eevee {ball} Pattern"
    assert _pick([special, "Eevee"], "Eevee", ball) == (special, "")
    assert cv.print_mismatch_alert("Eevee", ball, special) == "" == cv.print_mismatch_alert(special, ball, special)
    assert _pick([f"Dark {special}", "Eevee"], "Eevee", ball)[0] == "Eevee"      # outra carta: segue sem casar


# ───────── Codex rodada 1: piso em US$ e planilha ─────────
def _floor_scan(name, version, products, buy_usd=7, dear_usd=None):
    prov = _real_provider("asc", 1, "Set", "2025-01-17T00:00:00", [
        {"pid": i, "name": n, "number": "001/100", "rarity": "Holo Rare", "prices": [["Holofoil", px]]}
        for i, (n, px) in enumerate(products, 1)])
    prov.prefill_set = lambda *a, **k: True
    cards = [_card(name, "001", b) for b in (buy_usd, dear_usd) if b]
    for i, c in enumerate(cards):
        c.version, c.product_id = version, c.product_id + i
    return _scan(cards, {}, bulk=prov)


@pytest.mark.parametrize("version,products,why", [
    ("Staff", [("Flying Pikachu (Staff)", 90.0), ("Pikachu", 3.0)], "a oferta é da versão especial staff"),
    ("Staff", [("Pikachu", 3.0)], "a oferta é da versão especial staff"),
    ("", [("Pikachu (Staff)", 3.0)], "a referência é da versão especial staff"),
    ("Staff", [("Flying Pikachu (Staff)", 90.0), ("Surfing Pikachu (Staff)", 3.0)], "referência ambígua")])
@pytest.mark.parametrize("dear", [None, 20])
def test_cheap_offer_with_doubtful_reference_goes_to_individual_check(version, products, why, dear):
    s, opps = _floor_scan("Pikachu", version, products, dear_usd=dear)
    rows = s.__dict__.get("noref_rows") or []
    assert opps == [] and len(rows) == 1 and why in rows[0]["motivo"]
    assert rows[0]["status"] == cv.INCOMPATIVEL and rows[0]["ct_price_brl"] == 35.0
    st = s.stats
    assert not st.get("listings_mercado_abaixo_piso") and not st.get("listings_baratas_sem_mercado")
    assert _funnel(st) == st["listings_fetched"] and s._set_total == 1 and s._set_status == "complete"


def test_floor_still_applies_when_the_reference_is_right():
    s, opps = _floor_scan("Pikachu", "Staff", [("Pikachu (Staff)", 3.0), ("Pikachu", 50.0)])
    assert opps == [] and not s.__dict__.get("noref_rows") and s.stats["listings_mercado_abaixo_piso"] == 1
    s, opps = _floor_scan("Pikachu", "Staff", [("Pikachu (Staff)", 30.0), ("Pikachu", 3.0)])
    assert [o.tcg_market_usd for o in opps] == [30.0] and opps[0].version_alert == ""


@pytest.mark.parametrize("alert", ["a oferta é da versão especial staff e a referência não", ""])
def test_processed_sheet_shows_the_version_alert_whatever_the_decision(alert):
    row = {"decisao": "PULAR", "porque": "margem", "card_name": "Pikachu", "card_number": "074", "alerta_versao": alert}
    assert pp._sheet_frame(pd.DataFrame([row]))["Alerta Versão"].tolist() == [alert]
