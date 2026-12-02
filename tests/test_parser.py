"""Tests for GS1 Digital Link URI parser."""

import pytest

from resolver.parser import MAX_URI_LENGTH, parse, validate_gtin14


def test_parse_numeric_ai_gtin_serial():
    result = parse("/01/09780345418913/21/ABC123")
    assert result.primary_ai == "01"
    assert result.primary_value == "09780345418913"
    assert result.qualifiers["21"] == "ABC123"
    assert result.gtin == "09780345418913"
    assert result.serial_number == "ABC123"


def test_parse_alpha_coded():
    result = parse("/gtin/09780345418913/ser/ABC123")
    assert result.primary_ai == "01"
    assert result.primary_value == "09780345418913"
    assert result.serial_number == "ABC123"


def test_parse_with_expiry_and_batch():
    result = parse("/01/09780345418913/17/251231/10/BATCH01/21/SER001")
    assert result.expiry_date == "251231"
    assert result.batch_lot == "BATCH01"
    assert result.serial_number == "SER001"


def test_parse_full_uri():
    result = parse("https://resolver.example.com/01/09780345418913/21/ABC123?linkType=gs1:pip")
    assert result.gtin == "09780345418913"
    assert result.link_type == "gs1:pip"


def test_parse_no_ai_raises():
    with pytest.raises(ValueError):
        parse("/invalid/path")


def test_validate_gtin14_valid():
    assert validate_gtin14("09780345418913") is True


def test_validate_gtin14_wrong_check_digit():
    assert validate_gtin14("09780345418914") is False


def test_validate_gtin14_wrong_length():
    assert validate_gtin14("978034541891") is False


def test_validate_gtin14_non_numeric():
    assert validate_gtin14("0978034541891X") is False


def test_parse_rejects_oversized_uri():
    """Input beyond MAX_URI_LENGTH is rejected before parsing (DoS guard)."""
    oversized = "/01/09780345418913/21/" + ("A" * (MAX_URI_LENGTH + 1))
    with pytest.raises(ValueError, match="maximum length"):
        parse(oversized)


def test_parse_accepts_uri_at_limit():
    """A URI at exactly the limit still parses."""
    serial = "A" * (MAX_URI_LENGTH - len("/01/09780345418913/21/"))
    result = parse("/01/09780345418913/21/" + serial)
    assert result.serial_number == serial


# --- Data attributes in the query string ------------------------------------


def test_query_data_attributes_are_read_as_attributes():
    r = parse("/01/09506000134352/10/ABC?17=251231&7003=2512312359&linkType=gs1:pip")
    assert r.attributes == {"17": "251231", "7003": "2512312359"}
    assert r.expiry_date == "251231"
    # still available for forward_query
    assert r.query_params["17"] == ["251231"]
    assert r.as_dict()["expiry"] == "251231"


def test_query_and_path_attribute_agree():
    r = parse("/01/09506000134352/17/251231?17=251231")
    assert r.attributes == {"17": "251231"}


def test_query_and_path_attribute_conflict_is_rejected():
    with pytest.raises(ValueError, match="more than one value"):
        parse("/01/09506000134352/17/251231?17=260101")


def test_repeated_query_attribute_with_two_values_is_rejected():
    with pytest.raises(ValueError, match="more than one value"):
        parse("/01/09506000134352?17=251231&17=260101")


def test_query_qualifier_and_non_ai_keys_are_not_attributes():
    r = parse("/01/09506000134352?21=XYZ&foo=bar&9999=1")
    assert r.attributes == {}
    assert r.serial_number is None


# --- Measure AIs 310n to 369n -------------------------------------------------


def test_measure_ais_are_known_data_attributes():
    from resolver.ai_table import AI_TO_SPEC, AICategory
    from resolver.compression import _MEASURE_GROUPS

    for group in _MEASURE_GROUPS.split():
        for n in range(6):
            spec = AI_TO_SPEC[f"{group}{n}"]
            assert spec.category is AICategory.ATTRIBUTE
            assert spec.fixed_length == 6
    assert "3106" not in AI_TO_SPEC  # n is 0 to 5 only
    assert "317" + "0" not in AI_TO_SPEC  # 317n is not a measure group


def test_measure_ai_in_path_is_an_attribute_not_unknown():
    r = parse("/01/09506000134352/10/ABC/3103/000189")
    assert r.attributes == {"3103": "000189"}
    assert r.unknown_ais == []
    assert r.as_dict()["3103"] == "000189"


def test_measure_ai_in_query_is_an_attribute():
    r = parse("/01/09506000134352?3103=000189")
    assert r.attributes == {"3103": "000189"}
