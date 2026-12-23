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
