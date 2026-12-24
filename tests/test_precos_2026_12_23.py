"""Correção 2026-12-23: impressão especial não casa com o nome de outra carta nem com a premiação de outra colocação."""
import pandas as pd
import pytest

import cardtrader_postprocess as pp
import cardtrader_scanner as sc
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
def _floor_scan(name, version, products, buy_usd=7, dear_usd=None, sub="Holofoil"):
    prov = _real_provider("asc", 1, "Set", "2025-01-17T00:00:00", [
        {"pid": i, "name": n, "number": "001/100", "rarity": "Holo Rare", "prices": [[sub, px]] if px else []}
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


# ───────── Codex rodada 2: qualificador ao lado da impressão especial ─────────
@pytest.mark.parametrize("version,product", [
    ("Staff", "Pikachu (Full Art Staff)"), ("Staff", "Pikachu (VMAX Staff)"), ("Staff", "Pikachu [Staff VMAX]"), ("Staff", "Pikachu - Full Art Staff"),
    ("Staff", "Pikachu VMAX Staff"), ("Full Art | Staff", "Pikachu (Full Art VMAX Staff)"), ("Cosmos Holo", "Pikachu (Full Art Cosmos Holo)"),
    ("Master Ball", "Pikachu (VMAX Master Ball Pattern)"), ("State Championships", "Pikachu (City Championships)")])
def test_qualifier_next_to_the_print_is_not_ignored(version, product):
    assert _pick([product, "Snorlax"], "Pikachu", version)[0] is None
    alert = cv.print_mismatch_alert("Pikachu", version, product)
    assert "nome da referência" in alert or "a referência é da versão especial city e" in alert


@pytest.mark.parametrize("version,product", [
    ("Full Art | Staff", "Pikachu (Full Art Staff)"), ("Full Art | Staff", "Pikachu Full Art Staff"), ("Staff Prerelease", "Pikachu (Staff Prerelease Promo)"),
    ("Staff", "Pikachu (5/25 Staff)"), ("Staff", "Pikachu (Staff SWSH020)"), ("Staff", "Pikachu [Staff Promo]"), ("Cosmos", "Pikachu (Cosmos Holofoil)"),
    ("World Championships | Staff", "Pikachu (2019 World Championships Staff)"), ("Staff | Pokemon League", "Pikachu [Staff] (Pokemon League)")])
def test_declared_or_neutral_words_next_to_the_print_still_match(version, product):
    assert _pick([product, "Pikachu"], "Pikachu", version) == (product, "")
    assert cv.print_mismatch_alert("Pikachu", version, product) == ""


@pytest.mark.parametrize("version,special", [
    ("4th Place Pokemon League", "Lusamine 4th Place Pokemon League"), ("4º Lugar Pokémon League", "Lusamine Pokemon League 4th Place"),
    ("Pokémon League", "Lusamine Pokemon League"), ("Cosmos Holo", "Lusamine Cosmos Holo"), ("Cosmos", "Lusamine Cosmos Holofoil"),
    ("Cracked Ice Holo", "Lusamine Cracked Ice Holo"), ("World Championships", "Lusamine Pokemon World Championships"), ("Staff", "Lusamine Staff Promo")])
def test_print_without_parentheses_wins_over_the_common_card(version, special):
    assert _pick([special, "Lusamine"], "Lusamine", version) == (special, "")
    assert cv.print_mismatch_alert("Lusamine", version, special) == "" == cv.print_mismatch_alert(special, version, special)
    assert _pick([f"Dark {special}", "Lusamine"], "Lusamine", version)[0] == "Lusamine"


@pytest.mark.parametrize("version", ["Pokemon League (1st)", "Pokemon League - First", "Pokemon League, 1º", "1ª Pokemon League"])
@pytest.mark.parametrize("shape", ["Lusamine ({})", "Lusamine {}", "Lusamine [{}]", "Lusamine - {}"])
def test_ordinal_split_from_the_tournament_by_punctuation(version, shape):
    for same in ("Pokemon League (1.º)", "Pokemon League - Primeiro", "First Pokemon League"):
        assert cv.print_mismatch_alert("Lusamine", version, shape.format(same)) == ""
    for other in ("Pokemon League (4th)", "Pokemon League - 2º", "3rd Pokemon League"):
        assert cv.print_mismatch_alert("Lusamine", version, shape.format(other))


# ───────── Codex rodada 2: símbolos do nome ─────────
_FEMALE, _MALE = ("Nidoran♀", "Nidoran F", "Nidoran ♀\ufe0f", "Nidoran (F)", "Nidoran Female"), ("Nidoran♂", "Nidoran M", "Nidoran [M]", "Nidoran Male")


@pytest.mark.parametrize("offer,other", [(f, m) for f in _FEMALE for m in _MALE] + [(m, f) for f in _FEMALE for m in _MALE])
def test_nidoran_female_and_male_are_different_cards(offer, other):
    assert cv.names_conflict(offer, other) is True is cv.names_conflict(offer, f"{other} (Staff)", "Staff")
    assert "nome da referência" in cv.print_mismatch_alert(offer, "Staff", f"{other} (Staff)")
    assert _pick([f"{other} (Staff)", "Snorlax"], offer, "Staff")[0] is None


@pytest.mark.parametrize("group", [_FEMALE, _MALE])
def test_same_nidoran_in_any_spelling_matches(group):
    for offer in group:
        for ref in group:
            assert cv.names_conflict(offer, ref) is False is cv.names_conflict(offer, f"{ref} (Staff)", "Staff")
            assert _pick([f"{ref} (Staff)", "Snorlax"], offer, "Staff") == (f"{ref} (Staff)", "")
            assert cv.print_mismatch_alert(offer, "Staff", f"{ref} (Staff)") == ""


@pytest.mark.parametrize("offer,product,same", [
    ("Unown !", "Unown ? (Staff)", False), ("Unown [!]", "Unown (? Staff)", False), ("Unown", "Unown! (Staff)", False), ("Unown !", "Unown [!] (Staff)", True),
    ("Pikachu ☆", "Pikachu (Staff)", False), ("Pikachu ☆", "Pikachu Star (Staff)", True), ("Pikachu δ", "Pikachu (Staff)", False),
    ("Pikachu δ Delta Species", "Pikachu (Delta Species) (Staff)", True), ("Lele ◇", "Lele (Staff)", False), ("Lele ◇", "Lele Prism Star (Staff)", True)])
def test_other_name_symbols_are_kept(offer, product, same):
    assert (cv.print_mismatch_alert(offer, "Staff", product) == "") is same
    assert (_pick([product, "Snorlax"], offer, "Staff")[0] == product) is same


def test_provider_never_prices_one_nidoran_with_the_other():
    p, l = _staff_ask("Nidoran♀", "", ["Nidoran M"])
    assert _s()._ask(p, l) is None and p.last_ref_status == cv.INCOMPATIVEL and "outra carta" in p.last_ref_reason
    p, l = _staff_ask("Nidoran♀", "", ["Nidoran F"])
    assert _s()._ask(p, l) == 91.0


# ───────── Codex rodada 2: colocação ─────────
_SPELLINGS = {
    "1st place": ("1st Place", "First Place", "1st-Place", "1stPlace", "1º Lugar", "1ª Lugar", "1° Lugar", "1.º Lugar", "1 Lugar", "1ºLugar", "Primeiro Lugar", "Primeira Lugar"),
    "2nd place": ("2nd Place", "Second Place", "2nd-Place", "2ndPlace", "2º Lugar", "2ª Lugar", "2° Lugar", "2.º Lugar", "2 Lugar", "2ºLugar", "Segundo Lugar", "Segunda Lugar"),
    "3rd place": ("3rd Place", "Third Place", "3rd-Place", "3rdPlace", "3º Lugar", "3ª Lugar", "3° Lugar", "3.º Lugar", "3 Lugar", "3ºLugar", "Terceiro Lugar", "Terceira Lugar"),
    "4th place": ("4th Place", "Fourth Place", "4th-Place", "4thPlace", "4º Lugar", "4ª Lugar", "4° Lugar", "4.º Lugar", "4 Lugar", "4ºLugar", "Quarto Lugar", "Quarta Lugar")}
_ORDINALS = {
    "1st place": ("1º", "1ª", "1°", "1.º", "1st", "First", "Primeiro"), "2nd place": ("2º", "2ª", "2°", "2.º", "2nd", "Second", "Segundo"),
    "3rd place": ("3º", "3ª", "3°", "3.º", "3rd", "Third", "Terceiro"), "4th place": ("4º", "4ª", "4°", "4.º", "4th", "Fourth", "Quarto")}


@pytest.mark.parametrize("mark,spelling", [(m, s) for m, group in _SPELLINGS.items() for s in group])
def test_every_place_spelling_has_its_own_mark_and_equals_the_canonical_one(mark, spelling):
    assert cv.print_markers(spelling) == {mark} == cv.print_markers(mark)
    canonical = f"Lusamine ({mark.title()})"
    assert cv.print_mismatch_alert("Lusamine", spelling, canonical) == "" == cv.print_mismatch_alert("Lusamine", mark, f"Lusamine ({spelling})")
    assert _pick([canonical, "Lusamine"], "Lusamine", spelling) == (canonical, "")


@pytest.mark.parametrize("mark,ordinal", [(m, o) for m, group in _ORDINALS.items() for o in group])
def test_ordinal_next_to_the_tournament_is_a_placement(mark, ordinal):
    for text in (f"{ordinal} Pokémon League", f"{ordinal} - League", f"Pokémon League {ordinal}", f"Pokémon League ({ordinal})", f"{ordinal} Pokemon League | Staff"):
        assert cv.print_markers(text) - {"staff"} == {mark, "league"}, text
    version, right = f"{ordinal} Pokémon League", f"Lusamine ({mark.title()} Pokemon League)"
    assert cv.print_mismatch_alert("Lusamine", version, right) == ""
    assert _pick([right, "Lusamine"], "Lusamine", version) == (right, "")
    assert _pick([f"Lusamine {ordinal} Pokemon League", "Lusamine"], "Lusamine", version)[0] == f"Lusamine {ordinal} Pokemon League"
    for other in _ORDINALS:
        if other != mark:
            for ref in (f"Lusamine ({_ORDINALS[other][0]} Pokémon League)", f"Lusamine {other} Pokemon League"):
                assert mark in cv.print_mismatch_alert("Lusamine", version, ref) and other in cv.print_mismatch_alert("Lusamine", version, ref)
                assert _pick([ref, "Snorlax"], "Lusamine", version)[0] is None
    # colocação declarada só de um lado
    assert mark in cv.print_mismatch_alert("Lusamine", version, "Lusamine (Pokemon League)")
    assert mark in cv.print_mismatch_alert("Lusamine", "Pokemon League", f"Lusamine ({version})")


@pytest.mark.parametrize("text", ["1st Edition", "First Edition", "1st Edition Pokemon League", "Pokemon League 1st Edition", "1ª Edição Pokemon League",
                                  "Pokemon League 4th Anniversary", "First Partner Pack", "Pokemon League 4", "Championships 2019"])
def test_first_edition_is_not_a_placement(text):
    assert not any("place" in m for m in cv.print_markers(text))


@pytest.mark.parametrize("version,mark", [("1º World Championships 2019", "1st place"), ("2nd Regional Championship", "2nd place"), ("3º Torneio Regional", "3rd place"), ("4th National Championships", "4th place")])
def test_ordinal_with_other_tournaments(version, mark):
    assert mark in cv.print_markers(version)


# ───────── Codex rodada 2: guarda de nome do provedor ─────────
def _staff_ask(name, version, products):
    p = _real_provider("pre", 23821, "SV: Prismatic Evolutions", "2025-01-17T00:00:00", [
        {"pid": i, "name": n, "number": "074/131", "rarity": "Common", "prices": [["Normal", 90.0 + i]]} for i, n in enumerate(products, 1)])
    l = _s()._parse_listing(_raw("", collector_number="074"), {117903: {
        "name": name, "version": version, "fixed_properties": {"pokemon_rarity": "Common"}}})
    l.set_code = "pre"
    return p, l


@pytest.mark.parametrize("others", [[], ["Snorlax"], ["Porygon2"]])
@pytest.mark.parametrize("offer,version,product", [
    ("Porygon 2", "Staff", "Porygon2 (Staff)"), ("Porygon2", "Staff", "Porygon 2 (Staff)"), ("Porygon 2", "Staff", "Porygon2 - 074/131 [Staff]"),
    ("Porygon 2", "Staff", "Porygon2 Staff"), ("Porygon 2", "4º Pokémon League", "Porygon2 4th Place Pokemon League")])
def test_provider_prices_the_same_card_with_the_number_glued_or_not(offer, version, product, others):
    p, l = _staff_ask(offer, version, [product] + others)
    assert _s()._ask(p, l) == 91.0 and p.last_product_name == product
    assert cv.print_mismatch_alert(l.card_name, l.version, p.last_product_name) == ""


def test_provider_still_rejects_another_card():
    for name, product in [("Snorlax", "Porygon2 (Staff)"), ("Dark Blastoise", "Dark Charizard (Staff)")]:
        p, l = _staff_ask(name, "Staff", [product])
        assert _s()._ask(p, l) is None and "outra carta" in p.last_ref_reason


# ───────── Codex rodada 2: piso com referência sem o acabamento, e resumo do terminal ─────────
@pytest.mark.parametrize("version,products,why", [
    ("Staff", [("Pikachu", 3.0)], "a oferta é da versão especial staff"),
    ("Staff", [("Pikachu", 3.0), ("Snorlax", 3.0)], "a oferta é da versão especial staff"),
    ("Staff", [("Pikachu", None), ("Snorlax", 3.0)], "a oferta é da versão especial staff"),
    ("", [("Pikachu (Staff)", 3.0)], "a referência é da versão especial staff"),
    ("Staff", [("Flying Pikachu (Staff)", 3.0)], "nome da referência"), ("", [("Snorlax", 3.0)], "outra carta")])
@pytest.mark.parametrize("dear", [None, 20])
def test_cheap_offer_without_the_finish_in_a_doubtful_reference_goes_to_individual_check(version, products, why, dear):
    s, opps = _floor_scan("Pikachu", version, products, dear_usd=dear, sub="Normal")
    rows = s.__dict__.get("noref_rows") or []
    assert opps == [] and len(rows) == 1 and why in rows[0]["motivo"] and rows[0]["ct_price_brl"] == 35.0
    assert not s.stats.get("listings_baratas_sem_mercado") and _funnel(s.stats) == s.stats["listings_fetched"]


@pytest.mark.parametrize("version,product", [("Staff", "Pikachu (Staff)"), ("", "Pikachu")])
def test_right_reference_without_the_finish_is_still_counted_as_before(version, product):
    s, opps = _floor_scan("Pikachu", version, [(product, 3.0)], sub="Normal")
    assert opps == [] and not s.__dict__.get("noref_rows") and s.stats["listings_baratas_sem_mercado"] == 1


@pytest.mark.parametrize("live", [None, 30.0])
def test_terminal_summary_shows_the_version_alert_only_when_there_is_one(capsys, live):
    o = _opp_for("Flying Pikachu (Staff)")
    if live:
        o.validation_status, o.live_price_brl, o.markup_tier = "ok", live, "x"
        o.real_lucro_brl, o.real_margin_pct, o.real_net_margin_pct = 5.0, 0.5, 0.4
    sc.print_top_opportunities([o])
    out = capsys.readouterr().out
    assert "CONFERIR" in out and o.version_alert in out and "Margem" in out and f"{o.tcg_market_usd:.2f}" in out
    for quiet in ("", None):
        o.version_alert = quiet
        sc.print_top_opportunities([o])
        assert "CONFERIR" not in capsys.readouterr().out


# ───────── Mew "Glossy" = "Mew - 8 (Glossy Finish)" (colisão real do wiz, 2026-12-24) ─────────
def test_glossy_finish_is_the_glossy_print_of_the_same_card():
    from test_b1i import _wiz
    p, s = _wiz(), _s()
    l = s._parse_listing(_raw("", collector_number="008"), {117903: {
        "name": "Mew", "version": "Glossy", "fixed_properties": {"pokemon_rarity": "Promo"}}})
    l.set_code = "wiz"
    assert s._ask(p, l) == 38.14 and p.last_product_name == "Mew - 8 (Glossy Finish)"
    assert cv.print_mismatch_alert(l.card_name, l.version, p.last_product_name) == ""


def test_glossy_finish_of_another_card_is_still_another_card():
    assert _pick(["Dark Mew (Glossy Finish)", "Snorlax"], "Mew", "Glossy")[0] is None
    assert "glossy" in cv.print_mismatch_alert("Mew", "", "Mew - 8 (Glossy Finish)")


# ───────── texto do vendedor nunca vira fórmula (Segurança, 2026-12-24) ─────────
def test_seller_name_starting_with_equals_stays_text_in_both_workbooks(tmp_path):
    import openpyxl
    from test_p1_e2e import SINTETICO
    df = pd.read_excel(SINTETICO).astype({"Seller": object})
    df["Seller"] = '=HYPERLINK("http://falso.invalid","loja")'
    out = tmp_path / "rel.xlsx"
    pp.write_report(df, pp.DecisionConfig(), out, fx_usd_brl=5.5)
    cells = [c for ws in openpyxl.load_workbook(out) for r in ws.iter_rows() for c in r if str(c.value).startswith("=")]
    assert cells and all(c.data_type == "s" for c in cells)

    noref = [{"card": "Mew", "set": "wiz", "seller": "=1+1", "ct_price_brl": 10.0, "qty": 1}]
    out2 = tmp_path / "scan.xlsx"
    sc.export_xlsx([], {}, out2, 5.5, 6.0, 0.30, 0.06, noref=noref)
    cell, = [c for r in openpyxl.load_workbook(out2)["Sem Ref Compatível"].iter_rows() for c in r if c.value == "=1+1"]
    assert cell.data_type == "s"


@pytest.mark.parametrize("texto", ["=1+1", "+1", "-1", "@A1", "\t=1", "\r=1"])
def test_todo_comeco_de_formula_ganha_apostrofo_no_csv(texto):
    from scripts.checkpoint_to_partial import _csv_text
    assert _csv_text(texto) == "'" + texto and _csv_text("Booster Box") == "Booster Box"


# ───────── Revisão de 24/12: a impressão especial na mesma chave nunca cai no preço da comum ─────────
@pytest.mark.parametrize("offer,version,special", [
    ("Umbreon", "Staff", "Umbreon (Full Art) (Staff)"), ("Pikachu", "Staff", "Pikachu (Alternate Art Promo) (Staff)"),
    ("Boss's Orders", "League", "Boss's Orders (Ghetsis) (League)"), ("Flareon", "Championship", "Flareon (City Championships)"),
    ("Pikachu", "Exclusive", "Pikachu (Pokemon Center Exclusive)"), ("Pikachu", "Staff", "Pikachu Full Art Staff"),
    ("Pikachu", "Full Art | Staff", "Pikachu (Staff)"), ("Pikachu", "Staff Prerelease", "Pikachu (Prerelease)")])
@pytest.mark.parametrize("flip", [False, True])
def test_special_print_with_another_qualifier_is_ambiguous_not_the_common_card(offer, version, special, flip):
    name, why = _pick([special, offer] if flip else [offer, special], offer, version)
    assert name is None and why.startswith("referência ambígua")


def test_full_number_still_separates_two_prints_and_ignores_the_special_of_another_total():
    cands = [{"pid": i, "name": n, "number": x} for i, (n, x) in enumerate(
        [("Pikachu (Staff)", "5/25"), ("Pikachu (Staff)", "5/30"), ("Pikachu", "5/30")], 1)]
    assert cv.resolve_candidates(cands[:2], "Pikachu", "5/25", version="Staff")[0]["pid"] == 1
    assert cv.resolve_candidates([cands[0], cands[2]], "Pikachu", "5/30", version="Staff")[0]["pid"] == 3
    assert "staff" in cv.print_mismatch_alert("Pikachu", "Staff", "Pikachu")


# ───────── P1 antigos (iguais à main até 24/12) ─────────
@pytest.mark.parametrize("version,price", [("Pokemon Center NY", 124.37), ("Pokémon Center New York", 124.37), ("", 59.01)])
def test_pokemon_center_ny_is_another_print(version, price):
    from test_b1i import _wiz
    p, s = _wiz(), _s()
    l = s._parse_listing(_raw("", collector_number="052"), {117903: {
        "name": "Ho-oh", "version": version, "fixed_properties": {"pokemon_rarity": "Promo"}}})
    l.set_code = "wiz"
    assert s._ask(p, l) == price and cv.print_mismatch_alert(l.card_name, l.version, p.last_product_name) == ""
    other = "Ho-oh" if version else "Ho-oh [Pokemon Center NY]"
    assert "pokemon center ny" in cv.print_mismatch_alert("Ho-oh", version, other)
    assert cv.print_mismatch_alert("Pokemon Center Lady", "", "Pokemon Center Lady") == ""


@pytest.mark.parametrize("version,product", [
    ("Staff", "Porygon 2 Staff"), ("Prerelease | Staff", "Porygon 2 Staff Prerelease")])
def test_porygon_never_takes_porygon_2_without_parentheses(version, product):
    assert "nome da referência" in cv.print_mismatch_alert("Porygon", version, product)
    assert _pick([product, "Snorlax"], "Porygon", version)[0] is None
    assert cv.print_mismatch_alert("Porygon 2", version, product) == ""


@pytest.mark.parametrize("art", ["Full Art", "Alternate Art"])
def test_art_declared_only_in_the_offer_is_flagged(art):
    assert "nome da referência" in cv.print_mismatch_alert("Pikachu", f"{art} | Staff", "Pikachu (Staff)")
    assert cv.print_mismatch_alert("Pikachu", f"{art} | Staff", f"Pikachu ({art}) (Staff)") == ""
    assert cv.print_mismatch_alert(f"Pikachu ({art})", f"{art} | Staff", f"Pikachu ({art}) (Staff)") == ""


@pytest.mark.parametrize("a", ["State", "City", "Regional", "National", "International", "World"])
@pytest.mark.parametrize("shape", ["1st {} Championships", "{} Championships 1st Place"])
def test_placement_does_not_erase_which_championship(a, shape):
    version = shape.format(a)
    assert cv.print_mismatch_alert("Pikachu", version, f"Pikachu ({version})") == ""
    for b in ("State", "City", "Regional", "National", "International", "World"):
        if a != b:
            assert "versão especial" in cv.print_mismatch_alert("Pikachu", version, f"Pikachu ({shape.format(b)})")
    assert a.lower() in cv.print_mismatch_alert("Pikachu", version, "Pikachu (1st Place Championships)")
    assert cv.print_mismatch_alert("Viridian City Gym", "", "Viridian City Gym") == ""


@pytest.mark.parametrize("ordinal,mark", [("1º", "1st place"), ("2nd", "2nd place"), ("Terceiro", "3rd place")])
@pytest.mark.parametrize("sep", [" | ", "|", " / ", ", ", ": "])
def test_ordinal_split_from_the_tournament_by_a_field_separator(ordinal, mark, sep):
    version = f"{ordinal}{sep}Pokémon League"
    assert cv.print_markers(version) == {mark, "league"}
    assert mark in cv.print_mismatch_alert("Lusamine", version, "Lusamine (Pokemon League)")
    assert cv.print_mismatch_alert("Lusamine", version, f"Lusamine ({mark.title()} Pokemon League)") == ""
    assert not any("place" in m for m in cv.print_markers(f"1st Edition{sep}Pokemon League"))


@pytest.mark.parametrize("name,version,product,why", [
    ("Pikachu", "Staff", "Pikachu", "a oferta é da versão especial staff"), ("Pikachu", "", "Pikachu (Staff)", "a referência é da versão especial staff"),
    ("Pikachu", "", "Snorlax", "outra carta")])
def test_only_product_without_any_price_does_not_vanish_at_the_floor(name, version, product, why):
    prov = _unpriced(product)
    c = _card(name, "001", 7)
    c.version = version
    s, opps = _scan([c], {}, bulk=prov)
    rows = s.__dict__.get("noref_rows") or []
    assert opps == [] and len(rows) == 1 and why in rows[0]["motivo"]
    assert not s.stats.get("listings_baratas_sem_mercado") and _funnel(s.stats) == s.stats["listings_fetched"]


def _unpriced(product):
    prov = _real_provider("asc", 1, "Set", "2025-01-17T00:00:00", [
        {"pid": 1, "name": product, "number": "001/100", "rarity": "Holo Rare", "prices": []},
        {"pid": 2, "name": "Eevee", "number": "002/100", "rarity": "Common", "prices": [["Normal", 1.0]]}])
    prov.prefill_set = lambda *a, **k: True
    return prov


def test_only_product_without_price_keeps_its_name_and_is_still_a_miss():
    p = _unpriced("Pikachu")
    assert p.market_price_usd("Pikachu", "asc", "001", rarity="Holo Rare") is None
    assert p.last_ref_status == "" and p.last_product_name == "Pikachu"
    assert p.market_price_usd("Eevee", "asc", "002", rarity="Common") == 1.0
    assert p.market_price_usd("Mew", "asc", "003", rarity="Common") is None and p.last_ref_status == ""


def test_price_cache_keeps_the_version_alert(tmp_path):
    p = sc.PokemonTcgIoProvider.__new__(sc.PokemonTcgIoProvider)
    p.cache = sc.Cache(db_path=tmp_path / "c.db")
    calls = []
    p._search = lambda *a: calls.append(a) or {
        "name": "Pikachu (Staff)", "number": "5", "rarity": "Common", "set": {"id": "base1", "releaseDate": "1999/01/09"},
        "tcgplayer": {"url": "u", "prices": {"normal": {"market": 90.0}}}}
    for _ in range(2):
        assert p.market_price_usd("Pikachu", "bs", "5", rarity="Common") == 90.0 and p.last_product_name == "Pikachu (Staff)"
        assert "a referência é da versão especial staff" in cv.print_mismatch_alert("Pikachu", "", p.last_product_name)
    assert len(calls) == 1


# ───────── Releitura de 24/12: arte declarada, grafia da arte e do campeonato, especial sem parênteses ─────────
@pytest.mark.parametrize("version,special", [
    ("Full Art", "Umbreon (Full Art)"), ("Full-Art", "Umbreon (Full Art)"), ("Full Art", "Umbreon (98 Full Art)"),
    ("Alt Art", "Umbreon (Alternate Full Art)"), ("Alternate Art", "Umbreon (Alternate Full Art)")])
@pytest.mark.parametrize("flip", [False, True])
def test_declared_art_picks_the_art_product_never_the_common_one(version, special, flip):
    names = [special, "Umbreon"] if flip else ["Umbreon", special]
    assert _pick(names, "Umbreon", version) == (special, "")
    assert cv.print_mismatch_alert("Umbreon", version, special) == ""
    assert _pick(names, "Umbreon", "")[0] == "Umbreon"


@pytest.mark.parametrize("version,special", [
    ("Full Art", "Umbreon (Full Art) (Staff)"), ("Staff", "Umbreon Secret Rare Staff"), ("Exclusive", "Umbreon Pokemon Center Exclusive"),
    ("Staff", "Umbreon Worlds 2019 Staff"), ("Master Ball", "Umbreon Secret Rare Master Ball Pattern")])
def test_special_print_not_fully_declared_or_without_parentheses_is_ambiguous(version, special):
    name, why = _pick(["Umbreon", special], "Umbreon", version)
    assert name is None and why.startswith("referência ambígua")


def test_art_declared_and_missing_in_the_only_product_is_flagged():
    assert "full art" in cv.print_mismatch_alert("Umbreon", "Full Art", "Umbreon")
    assert "alternate art" in cv.print_mismatch_alert("Umbreon", "Alt Art", "Umbreon")
    assert cv.print_mismatch_alert("Umbreon", "", "Umbreon") == ""


@pytest.mark.parametrize("offer,version,product", [
    ("Umbreon", "Alt Art | Staff", "Umbreon (Alternate Art) (Staff)"), ("Umbreon", "Alternate Art | Staff", "Umbreon (Alt Art) (Staff)"),
    ("Umbreon", "Full Art | Staff", "Umbreon (Full-Art) (Staff)"), ("Umbreon", "Full-Art | Staff", "Umbreon (Full Art) (Staff)"),
    ("Flareon", "State Championships", "Flareon (State/Province/Territory Championships)"),
    ("Flareon", "State/Province/Territory Championships", "Flareon (State Championships)")])
def test_same_art_or_championship_in_another_spelling_is_clean(offer, version, product):
    assert _pick([offer, product], offer, version) == (product, "")
    assert cv.print_mismatch_alert(offer, version, product) == ""
