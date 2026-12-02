"""
Compressed GS1 Digital Link URIs (GS1 Digital Link Standard 1.1.4, section 2).

Source: GS1 Digital Link Standard, Release 1.1.4, Ratified, Dec 2025,
https://ref.gs1.org/standards/digital-link/1.1.4/ (c) GS1 AISBL. Vectors are
copied verbatim from the standard, section by section:

  - 2.7.4.1 gives two complete compressed URIs and their decoded content.
  - 2.8.1 and 2.8.2 give one partially and one fully compressed URI each but do
    not print what they decode to. The expected values below come from decoding
    them by the rules of section 2.5; they are not published in the standard.
    Both URIs decode to the same element strings, which carry the example data
    GS1 uses elsewhere ((01)05412345000013, (10)ABC&+123, a valid GTIN-14).
  - 2.7.1 to 2.7.3 give bit-level diagrams; the bits are copied from them.

A decoder that takes the wrong number of bits anywhere fails these vectors:
every field is read sequentially, so one misread bit shifts all the rest.
"""

from __future__ import annotations

import pytest

from resolver.compression import (
    TABLE_F,
    TABLE_OPT,
    DecompressionError,
    decompress_path,
    decompress_segment,
)
from resolver.parser import parse, validate_gtin14

_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def bits_to_segment(bits: str) -> str:
    """Flowchart C16: right-pad with '0' to a multiple of 6, 6 bits per char."""
    bits += "0" * (-len(bits) % 6)
    return "".join(_B64[int(bits[i : i + 6], 2)] for i in range(0, len(bits), 6))


# --- 2.7.4.1: complete compressed URIs --------------------------------------


class TestSection274Vectors:
    """(01)10614141123459(7003)1903111228, with and without Table Opt code 0E."""

    @pytest.mark.parametrize(
        "uri",
        [
            "http://example.org/DhNOmDj3Bji3lh4",  # optimisation code 0E
            "http://example.org/ARNOmDj3BuAGOLeWHg",  # AIs 01 and 7003 spelled out
        ],
    )
    def test_decodes_gtin_and_expiry_datetime(self, uri):
        r = parse(uri)
        assert r.compressed is True
        assert r.primary_ai == "01"
        assert r.gtin == "10614141123459"
        assert r.attributes == {"7003": "1903111228"}
        assert r.qualifiers == {}
        assert validate_gtin14(r.gtin)

    def test_optimised_segment_matches_published_bits(self):
        # 2.7.4.1: "Code: 0000 1110", then the two value rows.
        bits = (
            "00001110"
            + "00010011010011101001100000111000111101110000011"
            + "0001110001011011110010110000111100"
        )
        assert bits_to_segment(bits) == "DhNOmDj3Bji3lh4"

    def test_equivalent_to_uncompressed_form(self):
        compressed = parse("http://example.org/DhNOmDj3Bji3lh4")
        plain = parse("http://example.org/01/10614141123459/7003/1903111228")
        assert compressed.primary_value == plain.primary_value
        assert compressed.qualifiers == plain.qualifiers
        assert compressed.attributes == plain.attributes
        assert plain.compressed is False


# --- 2.8.1 / 2.8.2: partially and fully compressed ---------------------------


class TestSection28Patterns:
    def test_partially_compressed_alpha_primary(self):
        r = parse("http://example.org/gtin/05412345000013/EIiDChplbFkzcAMcW5qmg")
        assert r.compressed is True
        assert r.gtin == "05412345000013"
        # (10)ABC&+123: reported percent-encoded, as for an uncompressed path.
        assert r.qualifiers == {"10": "ABC%26%2B123"}
        assert r.attributes == {"7003": "1903061658"}

    def test_fully_compressed(self):
        r = parse("http://example.org/DgnYUc1gmji3NU0IREGFDTK2LJm")
        assert r.compressed is True
        assert r.gtin == "05412345000013"
        assert r.qualifiers == {"10": "ABC%26%2B123"}
        assert r.attributes == {"7003": "1903061658"}

    def test_partial_and_full_agree_with_uncompressed(self):
        plain = parse("/01/05412345000013/10/ABC%26%2B123/7003/1903061658")
        for uri in (
            "/gtin/05412345000013/EIiDChplbFkzcAMcW5qmg",
            "/01/05412345000013/EIiDChplbFkzcAMcW5qmg",
            "/DgnYUc1gmji3NU0IREGFDTK2LJm",
            "/some/stem/DgnYUc1gmji3NU0IREGFDTK2LJm/",
        ):
            r = parse(uri)
            assert (r.primary_ai, r.primary_value) == (plain.primary_ai, plain.primary_value)
            assert r.qualifiers == plain.qualifiers
            assert r.attributes == plain.attributes

    def test_query_string_is_kept(self):
        r = parse("/DgnYUc1gmji3NU0IREGFDTK2LJm?linkType=gs1:pip")
        assert r.link_type == "gs1:pip"


# --- 2.7.1 to 2.7.3: bit-level diagrams, one AI each -------------------------

_GTIN_01 = "00000001" + "00010011010011101001100000111000111101110000011"


class TestSection27BitDiagrams:
    """Each diagram is prefixed with (01) from 2.7.1.1 so it forms a whole URI."""

    def _decode(self, bits: str) -> dict[str, str]:
        ai_pairs, other = decompress_segment(bits_to_segment(bits))
        assert other == []
        return dict(ai_pairs)

    def test_2711_gtin_fixed_numeric(self):
        assert self._decode(_GTIN_01) == {"01": "10614141123459"}

    def test_2712_expiry_datetime_fixed_numeric(self):
        bits = "0111000000000011" + "0001110001011011110010110000111100"
        assert self._decode(_GTIN_01 + bits)["7003"] == "1903111228"

    def test_2721_count_variable_numeric(self):
        # The 2.7.2.1 diagram draws a 3-bit length indicator for AI (30), max
        # 8 digits. The normative table in 2.5.4.2 needs n bits with
        # 2**n - 1 >= max (N..2 -> 2 bits, N..6 -> 3), so 8 needs 4 bits, as
        # a 3-bit field could not express 8. We follow 2.5.4.2.
        bits = "00110000" + "0100" + "01001110001000"
        assert self._decode(_GTIN_01 + bits)["30"] == "5000"

    def test_2731_batch_ascii(self):
        value = "10110001011001101101001010100111000011011101101100110101"
        bits = "00010000" + "100" + "01000" + value
        assert self._decode(_GTIN_01 + bits)["10"] == "XYZ*8765"

    def test_2732_batch_base64(self):
        value = "010111011000011001111101111100111011111010111001"
        bits = "00010000" + "011" + "01000" + value
        assert self._decode(_GTIN_01 + bits)["10"] == "XYZ98765"

    def test_2733_batch_upper_hex(self):
        value = "10101011110010011000011101100101"
        bits = "00010000" + "010" + "01000" + value
        assert self._decode(_GTIN_01 + bits)["10"] == "ABC98765"

    def test_2734_batch_integer(self):
        bits = "00010000" + "000" + "01000" + "000101111010011000010101101"
        assert self._decode(_GTIN_01 + bits)["10"] == "12398765"


# --- Other parts of the algorithm (2.5.4.1, 2.6, D7, D13) --------------------


class TestAlgorithm:
    def test_lower_hex_encoding(self):
        bits = _GTIN_01 + "00100001" + "001" + "00011" + "101010110001"  # (21)ab1
        assert dict(decompress_segment(bits_to_segment(bits))[0])["21"] == "ab1"

    def test_version_indicator_d0_is_accepted(self):
        segment = bits_to_segment("11010000" + _GTIN_01)
        assert decompress_segment(segment)[0] == [("01", "10614141123459")]

    def test_non_standard_extension_stops_decoding(self):
        # 1110xxxx hands over to a non-GS1 algorithm: what follows is ignored.
        segment = bits_to_segment(_GTIN_01 + "11100000" + "101010101010")
        assert decompress_segment(segment)[0] == [("01", "10614141123459")]

    def test_non_gs1_key_value_pair_goes_to_query(self):
        # 1111 + 7-bit key length (2) + "ab" in base 64, then encoding 3,
        # 7-bit length 3, value "xyz" in base 64.
        key = "011010011011"
        value = "110001110010110011"
        pair = "1111" + "0000010" + key + "011" + "0000011" + value
        r = parse("/" + bits_to_segment(_GTIN_01 + pair))
        assert r.gtin == "10614141123459"
        assert r.query_params["ab"] == ["xyz"]

    def test_table_opt_entries_have_table_f_formats(self):
        for code, ais in TABLE_OPT.items():
            for ai in ais:
                assert ai in TABLE_F, (hex(code), ai)

    def test_table_f_length_classes(self):
        assert TABLE_F["01"][0].fixed == 14
        assert TABLE_F["3103"][0].fixed == 6
        assert TABLE_F["3695"][0].fixed == 6
        assert "3176" not in TABLE_F
        assert TABLE_F["99"][0].max == 90
        assert [c.encoding for c in TABLE_F["8003"]] == ["N", "X"]


# --- Rejection and additivity ------------------------------------------------


class TestRejection:
    @pytest.mark.parametrize(
        "segment",
        [
            "eh30164596f40c0e5cbe991a83",  # 7A: EPC binary string, DL-C 4.2.1
            "exMBZFlvQMDly-mRqD",  # 7B: EPC binary string, DL-C 4.2.2
            "health",  # reserved header
            "AAAA",  # (00) SSCC truncated
        ],
    )
    def test_undecodable_segment_raises(self, segment):
        with pytest.raises(DecompressionError):
            decompress_segment(segment)

    def test_non_zero_padding_rejected(self):
        with pytest.raises(DecompressionError):
            decompress_segment(bits_to_segment(_GTIN_01 + "1"))

    def test_length_above_table_f_maximum_rejected(self):
        bits = _GTIN_01 + "00010000" + "011" + "10101"  # (10) length 21 > 20
        with pytest.raises(DecompressionError):
            decompress_segment(bits_to_segment(bits + "0" * 126))

    def test_numeric_overflow_rejected(self):
        with pytest.raises(DecompressionError):
            decompress_segment(bits_to_segment("00000001" + "1" * 47))

    def test_not_a_gs1_path_still_raises_value_error(self):
        with pytest.raises(ValueError):
            parse("/not/a/gs1/path")
        with pytest.raises(ValueError):
            parse("https://example.com/exMBZFlvQMDly-mRqD")


class TestAdditivity:
    """Uncompressed URIs must parse exactly as before compression support."""

    @pytest.mark.parametrize(
        "uri",
        [
            "/01/09780345418913/21/ABC123",
            "/gtin/09780345418913/ser/ABC123",
            # A lot value "01" sits where a partial URI has its primary key.
            "/01/09780345418913/10/01/21/ABC",
            # Trailing junk after a valid path is still ignored, not decoded.
            "/01/09780345418913/21/SER/DhNOmDj3Bji3lh4",
        ],
    )
    def test_uncompressed_shapes_are_not_decompressed(self, uri):
        assert decompress_path(uri.split("?")[0], allow_full=False) is None
        assert parse(uri).compressed is False

    @pytest.mark.parametrize("segment", ["4-word", "A", "0A"])
    def test_segment_that_decodes_to_nothing_is_not_compressed(self, segment):
        # A hand-over header (1110xxxx, flowchart D7) or a short segment stops
        # the decoder before any AI: that is no compressed data at all.
        assert parse(f"/01/09506000134352/{segment}").compressed is False

    def test_value_that_looks_compressed_is_left_alone(self):
        r = parse("/01/09780345418913/21/DhNOmDj3Bji3lh4")
        assert r.compressed is False
        assert r.serial_number == "DhNOmDj3Bji3lh4"


# Independent pairs from a second implementation, the Trust Codes gs1-compression
# library that GS1's own toolkit README points to
# (https://github.com/TrustCodes/gs1-compression, tests/compress and
# tests/decompress test_core_functions.py). Read as data, not run. Compared as
# (AI, value) sets: that library writes data attributes in the query string,
# this resolver keeps them in the path (see TestSection28Patterns).
TRUST_CODES_PAIRS = [
    ("/ARHKVAdpQg", {("01", "09780345418913")}),
    (
        "/AQnYUc1gmiERBhQ0ytiyZuAGOLc1TXgpNWCv1",
        {("01", "05412345000013"), ("10", "ABC%26%2B123"), ("7003", "1903061658"), ("k1", "v1")},
    ),
    ("/ABeRcNWtKMPA", {("00", "106141412345678908")}),
    ("/QUCO_anbfA", {("414", "0614141123452")}),
    ("/JAaasHt_dNNt4ADESMALumsUfMAm34", {("8003", "09421012301014f9804dbf"), ("240", "qwe390023")}),
    (
        "/AREjalurbiAUO-cgohCz45Z67b8A",
        {("01", "09421902960055"), ("10", "2010005828"), ("21", "xyz1234")},
    ),
    ("/AQEd-1O2-GIGAD6A", {("01", "00614141123452"), ("3103", "000500")}),
    (
        "/AQnYUc1gmiCNV4JGYgYAF6ckaEPg",
        {("01", "05412345000013"), ("10", "ABC123"), ("3103", "000189"), ("3923", "2172")},
    ),
    ("/AQEd-1O2-A", {("01", "00614141123452")}),
]


@pytest.mark.parametrize("compressed, expected", TRUST_CODES_PAIRS)
def test_matches_trust_codes_decompression(compressed, expected):
    r = decompress_path(compressed)
    assert r is not None
    segs = r.path.strip("/").split("/")
    got = set(zip(segs[0::2], segs[1::2], strict=True)) | set(r.query_pairs)
    assert got == expected
