"""Unit tests of `standard.writeback.inplace_name` (P1-S11): the table of the plan, by hand."""

from standard.writeback.inplace_name import Name, inplace_name


def common(name: str, lang: str | None, trusted: bool = True) -> Name:
    return Name(name, lang, "common", "esco_preferred", trusted)


def test_en_us_wins_over_en_for_other_types() -> None:
    names = [common("Colour", "en-US"), common("Color", "en"), common("Farbe", "de")]
    assert inplace_name("skill", names) == "Colour"


def test_en_is_used_when_there_is_no_en_us_and_en_gb_never() -> None:
    assert inplace_name("skill", [common("Colour", "en-GB"), common("Color", "en")]) == "Color"
    assert inplace_name("skill", [common("Colour", "en-GB")]) is None


def test_untrusted_and_non_common_names_are_not_used() -> None:
    names = [common("A", "en-US", trusted=False), Name("B", "en-US", "alias", "esco_alt", True)]
    assert inplace_name("occupation", names) is None


def test_two_names_at_the_first_rule_pass_to_the_next_rule() -> None:
    names = [common("A", "en-US"), common("B", "en-US"), common("C", "en")]
    assert inplace_name("skill", names) == "C"
    assert inplace_name("skill", names[:2]) is None


def test_the_same_name_twice_is_one_name() -> None:
    assert inplace_name("skill", [common("A", "en-US"), common("A", "en-US")]) == "A"


def test_organization_takes_the_legal_name_as_it_is_else_the_ror_display_name() -> None:
    legal = Name("Müller & Söhne GmbH", "de", "legal", "gleif_legal", True)
    display = Name("Mueller and Sons", "en", "common", "ror_display", True)
    assert inplace_name("organization", [display, legal, common("Mueller", "en-US")]) == legal.name
    assert inplace_name("organization", [display, common("Mueller", "en-US")]) == "Mueller and Sons"
    assert inplace_name("organization", [common("Mueller", "en-US")]) is None


def test_technology_takes_linguist_then_onet_and_cpe_only_has_none() -> None:
    linguist = Name("Python", "en", "common", "linguist_name", True)
    onet = Name("Python (software)", "en", "common", "onet_software_name", True)
    cpe = Name("python 3", "en", "alias", "cpe_derived_title", False)
    assert inplace_name("technology", [onet, linguist, cpe]) == "Python"
    assert inplace_name("technology", [onet, cpe]) == "Python (software)"
    assert inplace_name("technology", [cpe]) is None
