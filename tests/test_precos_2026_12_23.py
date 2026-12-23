"""Correção 2026-12-23: impressão especial não casa com o nome de outra carta nem com a premiação de outra colocação."""
import pytest

import ct_variants as cv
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
_PLACES = ["1st Place", "2nd Place", "3rd Place", "4th Place", "Champion", "Finalist", "Semi-Finalist", "Quarter-Finalist",
           "Top 8", "Top 16", "Top 32"]


@pytest.mark.parametrize("offer", _PLACES)
def test_each_placement_only_matches_itself(offer):
    for ref in _PLACES:
        product = f"Lusamine ({ref} Pokemon League)"
        alert = cv.print_mismatch_alert("Lusamine", f"{offer} Pokemon League", product)
        assert (alert == "") == (ref == offer), (offer, ref, alert)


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
