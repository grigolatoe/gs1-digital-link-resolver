# provenance: created by claude-opus-5-5 on 2026-11-30T08:39:46Z
"""
compression.py: decompression of compressed GS1 Digital Link URIs

Implements the decompression side of the GS1 Digital Link compression
algorithm, written from the published standard:

  GS1 Digital Link Standard, Release 1.1.4 (Dec 2025), section 2
  "Compression and decompression" (sections 2.5, 2.6, 2.8 and 2.10).
  https://ref.gs1.org/standards/digital-link/1.1.4/

A compressed URI carries its GS1 element strings as a binary string, written
in the URI-safe base 64 alphabet of RFC 4648 section 5 as the *final* path
segment. Two shapes exist (section 2.8):

  partially compressed:  {stem}/01/09506000134352/{compressed segment}
  fully compressed:      {stem}/{compressed segment}

This module only *decodes*. It turns a compressed path into the equivalent
uncompressed path (numeric AI form), which `parser.parse` then parses exactly
as it parses any uncompressed URI. The core stays dependency-free.

Not supported, by design:

  - EPC binary strings (compression headers 7A / 7B, "eh" / "ex" prefixes,
    GS1 DL URI Compression Technical Standard for EPC binary strings 1.0.0).
    Decoding them requires the EPC Tag Data Standard scheme tables, which is
    a separate piece of work. Such a segment is reported as not decodable.
  - Compression (the encoder). A resolver only needs to read these URIs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote

from .ai_table import NAME_TO_AI, PRIMARY_AIS, QUALIFIER_ORDER


class DecompressionError(ValueError):
    """A segment is not a decodable compressed GS1 Digital Link string."""


# --- Section 2.5.1: URI-safe base 64 alphabet (RFC 4648 section 5) ----------

_B64_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_B64_INDEX = {c: i for i, c in enumerate(_B64_ALPHABET)}

# Section 2.8: compressedSegment = 1*uriSafeBase64char
_COMPRESSED_SEGMENT_RE = re.compile(r"[A-Za-z0-9_-]+")


# --- Section 2.5.3, Table P: AI key length from its first two digits --------


def _table_p() -> dict[str, int]:
    lengths = {
        2: "00 01 02 03 10 11 12 13 15 16 17 20 21 22 30 37 90 91 92 93 94 95 96 97 98 99",
        3: "23 24 25 40 41 42 71",
        4: "31 32 33 34 35 36 39 43 70 72 80 81 82",
    }
    return {prefix: n for n, prefixes in lengths.items() for prefix in prefixes.split()}


TABLE_P: dict[str, int] = _table_p()


# --- Section 2.5.2, Table F: value format of each AI ------------------------
#
# Each AI maps to one or two components. A component is (encoding, fixed, max):
# encoding "N" (numeric) or "X" (alphanumeric), and exactly one of a fixed
# length or a maximum length.


@dataclass(frozen=True)
class Component:
    encoding: str  # "N" or "X"
    fixed: int | None = None
    max: int | None = None


def _n(fixed: int | None = None, max: int | None = None) -> Component:
    return Component("N", fixed, max)


def _x(fixed: int | None = None, max: int | None = None) -> Component:
    return Component("X", fixed, max)


# (first AI, last AI inclusive, components). Single AIs have first == last.
_TABLE_F_ROWS: list[tuple[str, str, tuple[Component, ...]]] = [
    ("00", "00", (_n(18),)),
    ("01", "03", (_n(14),)),
    ("10", "10", (_x(max=20),)),
    ("11", "13", (_n(6),)),
    ("15", "17", (_n(6),)),
    ("20", "20", (_n(2),)),
    ("21", "22", (_x(max=20),)),
    ("235", "235", (_x(max=28),)),
    ("240", "241", (_x(max=30),)),
    ("242", "242", (_n(max=6),)),
    ("243", "243", (_x(max=20),)),
    ("250", "251", (_x(max=30),)),
    ("253", "253", (_n(13), _x(max=17))),
    ("254", "254", (_x(max=20),)),
    ("255", "255", (_n(13), _n(max=12))),
    ("30", "30", (_n(max=8),)),
    ("37", "37", (_n(max=8),)),
    ("3900", "3909", (_n(max=15),)),
    ("3910", "3919", (_n(3), _n(max=15))),
    ("3920", "3929", (_n(max=15),)),
    ("3930", "3939", (_n(3), _n(max=15))),
    ("3940", "3943", (_n(4),)),
    ("3950", "3955", (_n(6),)),
    ("400", "401", (_x(max=30),)),
    ("402", "402", (_n(17),)),
    ("403", "403", (_x(max=30),)),
    ("410", "417", (_n(13),)),
    ("420", "420", (_x(max=20),)),
    ("421", "421", (_n(3), _x(max=9))),
    ("422", "422", (_n(3),)),
    ("423", "423", (_n(3), _n(max=12))),
    ("424", "424", (_n(3),)),
    ("425", "425", (_n(3), _n(max=12))),
    ("426", "426", (_n(3),)),
    ("427", "427", (_x(max=3),)),
    ("4300", "4301", (_x(max=35),)),
    ("4302", "4306", (_x(max=70),)),
    ("4307", "4307", (_x(2),)),
    ("4308", "4308", (_x(max=30),)),
    ("4309", "4309", (_n(20),)),
    ("4310", "4311", (_x(max=35),)),
    ("4312", "4316", (_x(max=70),)),
    ("4317", "4317", (_x(2),)),
    ("4318", "4318", (_x(max=20),)),
    ("4319", "4319", (_x(max=30),)),
    ("4320", "4320", (_x(max=35),)),
    ("4321", "4323", (_n(1),)),
    ("4324", "4325", (_n(10),)),
    ("4326", "4326", (_n(6),)),
    ("4330", "4333", (_n(6), _x(max=1))),
    ("7001", "7001", (_n(13),)),
    ("7002", "7002", (_x(max=30),)),
    ("7003", "7003", (_n(10),)),
    ("7004", "7004", (_n(max=4),)),
    ("7005", "7005", (_x(max=12),)),
    ("7006", "7006", (_n(6),)),
    ("7007", "7007", (_n(6), _n(max=6))),
    ("7008", "7008", (_x(max=3),)),
    ("7009", "7009", (_x(max=10),)),
    ("7010", "7010", (_x(max=2),)),
    ("7011", "7011", (_n(6), _n(max=4))),
    ("7020", "7022", (_x(max=20),)),
    ("7023", "7023", (_x(max=30),)),
    ("7030", "7039", (_n(3), _x(max=27))),
    ("7040", "7040", (_n(1), _x(3))),
    ("7041", "7041", (_x(max=4),)),
    ("710", "717", (_x(max=20),)),
    ("7230", "7239", (_x(max=30),)),
    ("7240", "7240", (_x(max=20),)),
    ("7241", "7241", (_n(2),)),
    ("7242", "7242", (_x(max=25),)),
    ("7250", "7250", (_n(8),)),
    ("7251", "7251", (_n(12),)),
    ("7252", "7252", (_n(1),)),
    ("7253", "7254", (_x(max=40),)),
    ("7255", "7255", (_x(max=10),)),
    ("7256", "7256", (_x(max=90),)),
    ("7257", "7257", (_x(max=70),)),
    ("7258", "7258", (_x(3),)),
    ("7259", "7259", (_x(max=40),)),
    ("8001", "8001", (_n(14),)),
    ("8002", "8002", (_x(max=20),)),
    ("8003", "8003", (_n(14), _x(max=16))),
    ("8004", "8004", (_x(max=30),)),
    ("8005", "8005", (_n(6),)),
    ("8006", "8006", (_n(18),)),
    ("8007", "8007", (_x(max=24),)),
    ("8008", "8008", (_n(8), _n(max=4))),
    ("8009", "8009", (_x(max=50),)),
    ("8010", "8010", (_x(max=30),)),
    ("8011", "8011", (_n(max=12),)),
    ("8012", "8012", (_x(max=20),)),
    ("8013", "8013", (_x(max=30),)),
    ("8014", "8014", (_x(max=25),)),
    ("8017", "8018", (_n(18),)),
    ("8019", "8019", (_n(max=10),)),
    ("8020", "8020", (_x(max=25),)),
    ("8026", "8026", (_n(18),)),
    ("8030", "8030", (_x(max=90),)),
    ("8040", "8041", (_n(15),)),
    ("8042", "8042", (_n(32),)),
    ("8043", "8043", (_n(18), _n(max=2))),
    ("8110", "8110", (_x(max=70),)),
    ("8111", "8111", (_n(4),)),
    ("8112", "8112", (_x(max=70),)),
    ("8200", "8200", (_x(max=70),)),
    ("90", "90", (_x(max=30),)),
    ("91", "99", (_x(max=90),)),
]

# Table F groups the weight and measure AIs 31nn-36nn by decimal-point
# indicator: every listed group "abc0-abc5" (a one-decimal-digit indicator
# 0-5) is fixed-length numeric, 6 digits.
_MEASURE_GROUPS = (
    "310 311 312 313 314 315 316 "
    "320 321 322 323 324 325 326 327 328 329 "
    "330 331 332 333 334 335 336 337 "
    "340 341 342 343 344 345 346 347 348 349 "
    "350 351 352 353 354 355 356 357 "
    "360 361 362 363 364 365 366 367 368 369"
)


def _table_f() -> dict[str, tuple[Component, ...]]:
    table: dict[str, tuple[Component, ...]] = {}
    for first, last, components in _TABLE_F_ROWS:
        width = len(first)
        for ai in range(int(first), int(last) + 1):
            table[str(ai).zfill(width)] = components
    for group in _MEASURE_GROUPS.split():
        for digit in range(6):
            table[f"{group}{digit}"] = (_n(6),)
    return table


TABLE_F: dict[str, tuple[Component, ...]] = _table_f()


# --- Section 2.6, Table Opt: optimisation codes -----------------------------


def _table_opt() -> dict[int, tuple[str, ...]]:
    table: dict[int, tuple[str, ...]] = {
        0x0A: ("01", "22"),
        0x0B: ("01", "10"),
        0x0C: ("01", "21"),
        0x0D: ("01", "17"),
        0x0E: ("01", "7003"),
        0x0F: ("01", "30"),
        0x1A: ("01", "10", "21", "17"),
        0x1B: ("01", "15"),
        0x1C: ("01", "11"),
        0x1D: ("01", "16"),
        0x1E: ("01", "91"),
        0x1F: ("01", "10", "15"),
        0x9A: ("8010", "8011"),
        0x9B: ("8017", "8019"),
        0x9C: ("8018", "8019"),
        0x9D: ("414", "254"),
        0xCA: ("255", "3940"),
        0xCB: ("255", "3941"),
        0xCC: ("255", "3942"),
        0xCD: ("255", "3943"),
    }
    for i in range(6):
        table[0x2A + i] = ("01", f"310{i}")  # GTIN + net weight (kg)
        table[0x3A + i] = ("01", f"320{i}")  # GTIN + net weight (lbs)
    for i in range(10):
        table[0xA0 + i] = ("01", f"392{i}")  # GTIN + amount payable
        table[0xC0 + i] = ("255", f"390{i}")  # GCN + amount payable
    return table


TABLE_OPT: dict[int, tuple[str, ...]] = _table_opt()

# Section 2.6 / DL-C: EPC binary string headers, defined elsewhere.
_EPC_HEADERS = {0x7A: "eh (hexadecimal)", 0x7B: "ex (base 64)"}
_VERSION_1_0 = 0xD0


# --- Bit reading ------------------------------------------------------------


class _Bits:
    def __init__(self, bits: str) -> None:
        self.bits = bits
        self.pos = 0

    @property
    def remaining(self) -> int:
        return len(self.bits) - self.pos

    def read(self, n: int) -> str:
        if n > self.remaining:
            raise DecompressionError("compressed string ends in the middle of a value")
        chunk = self.bits[self.pos : self.pos + n]
        self.pos += n
        return chunk

    def read_int(self, n: int) -> int:
        return int(self.read(n), 2) if n else 0


def segment_to_bits(segment: str) -> str:
    """Section 2.10, flowchart D6: 6 bits per URI-safe base 64 character."""
    try:
        return "".join(format(_B64_INDEX[c], "06b") for c in segment)
    except KeyError as e:
        raise DecompressionError(f"not a URI-safe base 64 character: {e.args[0]!r}") from None


def _numeric_bits(digits: int) -> int:
    """Section 2.5.4.2: ceiling(digits * log(10)/log(2)); 0 for an empty value.

    For digits >= 1, digits * log2(10) is never an integer, so the ceiling is
    the bit length of 10**digits. Computed exactly, without floating point.
    """
    return (10**digits).bit_length() if digits else 0


def _length_bits(max_length: int) -> int:
    """Section 2.5.4.2: the n-bit length indicator covers 0 .. 2**n - 1 >= max.

    Matches the table in 2.5.4.2 (N..2 uses 2 bits, N..6 3, N..12 4, X..20 5,
    X..34 6, X..70 7).
    """
    return max_length.bit_length()


def _read_value(bits: _Bits, encoding: int, count: int) -> str:
    """Section 2.10, flowchart D12: read `count` characters in `encoding`."""
    if encoding == 0:  # all-numeric, as one integer
        value = bits.read_int(_numeric_bits(count))
        if count and value >= 10**count:
            raise DecompressionError(f"numeric value does not fit in {count} digits")
        return str(value).zfill(count) if count else ""
    if encoding == 1:  # lower-case hexadecimal
        return "".join("0123456789abcdef"[bits.read_int(4)] for _ in range(count))
    if encoding == 2:  # upper-case hexadecimal
        return "".join("0123456789ABCDEF"[bits.read_int(4)] for _ in range(count))
    if encoding == 3:  # URI-safe base 64
        return "".join(_B64_ALPHABET[bits.read_int(6)] for _ in range(count))
    if encoding == 4:  # 7-bit ASCII
        return "".join(chr(bits.read_int(7)) for _ in range(count))
    raise DecompressionError(f"unsupported encoding indicator {encoding}")


def _read_ai_value(bits: _Bits, ai: str) -> str:
    """Section 2.10, flowchart D11: read the value of `ai` per Table F."""
    components = TABLE_F.get(ai)
    if components is None:
        raise DecompressionError(f"AI ({ai}) is not in Table F")
    out = []
    for comp in components:
        encoding = bits.read_int(3) if comp.encoding == "X" else 0
        if comp.max is not None:
            count = bits.read_int(_length_bits(comp.max))
            if count > comp.max:
                raise DecompressionError(
                    f"AI ({ai}) length {count} exceeds the maximum of {comp.max}"
                )
        else:
            count = comp.fixed or 0
        if comp.encoding == "N" and encoding != 0:
            raise DecompressionError(f"AI ({ai}) is numeric")
        out.append(_read_value(bits, encoding, count))
    return "".join(out)


def decompress_segment(segment: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """
    Decode one compressed segment (section 2.10, flowcharts D5 to D13).

    Returns ``(ai_pairs, other_pairs)``: GS1 AI key/value pairs in the order
    they were encoded, and non-GS1 key/value pairs (headers Fx), which belong
    in the URI query string. Raises DecompressionError if the segment is not a
    well-formed compressed string.
    """
    if not _COMPRESSED_SEGMENT_RE.fullmatch(segment):
        raise DecompressionError("not a compressed segment")
    bits = _Bits(segment_to_bits(segment))
    ai_pairs: list[tuple[str, str]] = []
    other_pairs: list[tuple[str, str]] = []

    while bits.remaining >= 8:
        header = bits.read_int(8)
        h1, h2 = header >> 4, header & 0x0F

        if h1 <= 9 and h2 <= 9:  # D10: first two digits of an AI
            prefix = f"{h1}{h2}"
            ai_length = TABLE_P.get(prefix)
            if ai_length is None:
                raise DecompressionError(f"no AI starts with {prefix}")
            ai = prefix
            for _ in range(ai_length - 2):
                digit = bits.read_int(4)
                if digit > 9:
                    raise DecompressionError("AI digit out of range")
                ai += str(digit)
            ai_pairs.append((ai, _read_ai_value(bits, ai)))
        elif header == _VERSION_1_0:  # D7: version 1.0 indicator
            continue
        elif h1 == 0xD:
            raise DecompressionError(f"unsupported compression version {header:02X}")
        elif h1 == 0xE:  # D7: hand-over to a non-standard algorithm; stop here
            return _checked(ai_pairs, other_pairs)
        elif h1 == 0xF:  # D13: non-GS1 key/value pair
            key_length = (h2 << 3) | bits.read_int(3)
            key = _read_value(bits, 3, key_length)
            encoding = bits.read_int(3)
            value = _read_value(bits, encoding, bits.read_int(7))
            other_pairs.append((key, value))
        elif header in TABLE_OPT:  # D9: optimised sequence of AIs
            for ai in TABLE_OPT[header]:
                ai_pairs.append((ai, _read_ai_value(bits, ai)))
        elif header in _EPC_HEADERS:
            raise DecompressionError(f"EPC binary string ({_EPC_HEADERS[header]}) is not supported")
        else:
            raise DecompressionError(f"reserved compression header {header:02X}")

    # Flowchart C16 right-pads with '0' bits to a multiple of 6; anything else
    # left over means this was not a compressed string.
    if "1" in bits.read(bits.remaining):
        raise DecompressionError("non-zero padding bits")
    return _checked(ai_pairs, other_pairs)


def _checked(
    ai_pairs: list[tuple[str, str]], other_pairs: list[tuple[str, str]]
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    seen: set[str] = set()
    for ai, _ in ai_pairs:
        if ai in seen:
            raise DecompressionError(f"AI ({ai}) appears more than once")
        seen.add(ai)
    return ai_pairs, other_pairs


# --- Section 2.8 / 2.10 (D1-D4): recognising a compressed path --------------


def _primary_ai(token: str) -> str | None:
    """The numeric primary-key AI that `token` names, if any (01 or gtin)."""
    ai = token if token.isdigit() else NAME_TO_AI.get(token.lower())
    return ai if ai in PRIMARY_AIS else None


def _is_uncompressed(parts: list[str]) -> bool:
    """Flowchart D4: a primary key at a key position, counting pairs from the right."""
    return any(_primary_ai(parts[i]) for i in range(len(parts) - 2, 0, -2))


@dataclass
class DecompressedPath:
    path: str  # uncompressed path, numeric AI form, without the URI stem
    query_pairs: list[tuple[str, str]] = field(default_factory=list)


def decompress_path(path: str, *, allow_full: bool = True) -> DecompressedPath | None:
    """
    Expand a compressed GS1 Digital Link path, or return None.

    Returns None when `path` is not a compressed GS1 Digital Link path or its
    final segment does not decode, so the caller can parse it as uncompressed.
    A path that already reads as uncompressed (flowchart D4) is never treated
    as compressed. The partially compressed pattern is tested before the fully
    compressed one (section 2.8); `allow_full=False` skips the latter.
    """
    parts = path.rstrip("/").split("/")
    if len(parts) < 2 or not _COMPRESSED_SEGMENT_RE.fullmatch(parts[-1]):
        return None
    if _is_uncompressed(parts):
        return None

    try:
        primary = _primary_ai(parts[-3]) if len(parts) >= 4 else None
        if primary is not None:  # section 2.8.1, partially compressed
            ai_pairs, other_pairs = decompress_segment(parts[-1])
            if not ai_pairs and not other_pairs:  # decoded to nothing: not compressed
                return None
            if any(ai == primary for ai, _ in ai_pairs):
                return None
            pairs = [(primary, parts[-2])] + [(ai, quote(v, safe="")) for ai, v in ai_pairs]
        elif allow_full:  # section 2.8.2, fully compressed
            ai_pairs, other_pairs = decompress_segment(parts[-1])
            pairs = [(ai, quote(v, safe="")) for ai, v in ai_pairs]
            primary = next((ai for ai, _ in pairs if ai in PRIMARY_AIS), None)
            if primary is None:
                return None
        else:
            return None
    except DecompressionError:
        return None

    return DecompressedPath(_ordered_path(primary, pairs), other_pairs)


def _ordered_path(primary: str, pairs: list[tuple[str, str]]) -> str:
    """Primary key first, its qualifiers in order, then the rest by AI."""
    values = dict(pairs)
    order = [primary]
    order += [ai for ai in QUALIFIER_ORDER.get(primary, ()) if ai in values]
    order += sorted(ai for ai in values if ai not in order)
    return "".join(f"/{ai}/{values[ai]}" for ai in order)
