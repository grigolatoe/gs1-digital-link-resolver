"""
parser.py — GS1 Digital Link URI parser

Parses GS1 Digital Link URIs per GS1 Digital Link Standard v1.2 (the
ISO/IEC 18975 candidate text). Two URI shapes are accepted:

  Numeric AI form:   /01/{gtin14}/22/{cpv}/10/{lot}/21/{serial}?linkType=...
  Alpha-coded form:  /gtin/{gtin14}/cpv/{cpv}/lot/{lot}/ser/{serial}

Compressed URIs (partially or fully compressed, GS1 Digital Link Standard
1.1.4 section 2) are expanded to the numeric AI form by `compression.py`
first, then parsed the same way.

The full DL-compatible AI table lives in `ai_table.py`. The parser only
recognises AIs that the standard permits in a DL URI; unknown numeric path
segments are kept verbatim as qualifiers but flagged via `unknown_ais` so a
caller can decide whether to refuse the request.

The parser does not enforce qualifier *ordering*; ordering is a concern of
canonical URI generation (`canonicalise()`), not of routing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, quote, urlparse

from .ai_table import (
    AI_TO_NAME,
    AI_TO_SPEC,
    NAME_TO_AI,
    PRIMARY_AIS,
    QUALIFIER_ORDER,
    is_known,
)
from .compression import decompress_path

# Regex: numeric AI path segment — /NN.../ followed by value (value cannot
# contain '/' — qualifiers always live in their own path segments).
_AI_PATH_RE = re.compile(r"/(\d{2,4})/([^/?#]+)")


@dataclass
class GS1ParseResult:
    """Result of parsing a GS1 Digital Link URI."""

    primary_ai: str = ""  # e.g. "01"
    primary_value: str = ""  # e.g. "09780345418913"
    qualifiers: dict[str, str] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)
    query_params: dict[str, list[str]] = field(default_factory=dict)
    link_type: str | None = None
    unknown_ais: list[tuple[str, str]] = field(default_factory=list)
    compressed: bool = False  # True if the URI arrived in compressed form

    # ---- convenience accessors --------------------------------------------
    @property
    def gtin(self) -> str | None:
        return self.primary_value if self.primary_ai == "01" else None

    @property
    def serial_number(self) -> str | None:
        return self.qualifiers.get("21")

    @property
    def batch_lot(self) -> str | None:
        return self.qualifiers.get("10")

    @property
    def cpv(self) -> str | None:
        return self.qualifiers.get("22")

    @property
    def expiry_date(self) -> str | None:
        return self.attributes.get("17")

    def as_dict(self) -> dict[str, str]:
        """Flat name → value mapping for template substitution."""
        out: dict[str, str] = {}
        if self.primary_ai:
            out[AI_TO_NAME.get(self.primary_ai, self.primary_ai)] = self.primary_value
            out[self.primary_ai] = self.primary_value
        for ai, value in {**self.qualifiers, **self.attributes}.items():
            name = AI_TO_NAME.get(ai, ai)
            out[name] = value
            out[ai] = value
        # Convenience aliases used in user-supplied templates
        out.setdefault("serial", self.qualifiers.get("21", ""))
        out.setdefault("batch", self.qualifiers.get("10", ""))
        out.setdefault("expiry", self.attributes.get("17", ""))
        return out


# Upper bound on the input URI length. GS1 Digital Link URIs are short (a
# primary key plus a handful of qualifiers/attributes); anything beyond this is
# not a legitimate DL URI. The resolver is public infrastructure that accepts
# arbitrary request paths, so we reject oversized input before parsing rather
# than spend work on it.
MAX_URI_LENGTH = 2048


def parse(uri: str) -> GS1ParseResult:
    """
    Parse a GS1 Digital Link URI into its components.

    Accepts both numeric AI form (/01/...) and alpha-coded form (/gtin/...).
    Strips the scheme and host — only the path and query string are parsed.

    A compressed URI is expanded to numeric AI form first; non-GS1 key/value
    pairs carried inside the compressed string join the query parameters.
    Uncompressed URIs parse exactly as before. A fully compressed path is only
    considered when no primary key is found otherwise; the one shape that
    parsed before and now parses differently is a partially compressed URI
    (primary key, value, decodable segment), whose segment used to be ignored.

    Raises ValueError if the URI exceeds MAX_URI_LENGTH or if no recognised
    primary key is present in the path.
    """
    if len(uri) > MAX_URI_LENGTH:
        raise ValueError(f"URI exceeds maximum length of {MAX_URI_LENGTH} characters")

    parsed = urlparse(uri)
    path = parsed.path
    query = parse_qs(parsed.query, keep_blank_values=True)

    # GS1 DL 1.1.4 section 2.8: try the partially compressed pattern, then
    # (only if the path has no primary key as it stands) the fully compressed.
    expanded = decompress_path(path, allow_full=not _has_primary(path))
    if expanded is not None:
        path = expanded.path
        for key, value in expanded.query_pairs:
            query.setdefault(key, []).append(value)

    result = GS1ParseResult(query_params=query, compressed=expanded is not None)
    result.link_type = query.get("linkType", [None])[0]

    # Normalise alpha-coded segments to numeric AI form
    path = _normalise_alpha(path)

    segments: list[tuple[str, str]] = _AI_PATH_RE.findall(path)
    if not segments:
        raise ValueError(f"No GS1 Application Identifiers found in path: {path!r}")

    primary_set = False
    for ai, value in segments:
        if ai in PRIMARY_AIS and not primary_set:
            result.primary_ai = ai
            result.primary_value = value
            primary_set = True
            continue
        if not is_known(ai):
            result.unknown_ais.append((ai, value))
            continue
        spec = AI_TO_SPEC[ai]
        if spec.category.value == "qualifier":
            result.qualifiers[ai] = value
        else:
            result.attributes[ai] = value

    if not primary_set:
        raise ValueError(f"No recognised primary key in path: {path!r}")

    _read_query_attributes(result)
    return result


def _read_query_attributes(result: GS1ParseResult) -> None:
    """
    Copy data attributes carried in the query string into `result.attributes`.

    GS1 Digital Link puts data attributes (expiry, net weight, ...) in the
    query string, e.g. ``/01/{gtin}/10/{lot}?17=251231``. They stay in
    `query_params` too, so routes can still forward them. Only AIs the table
    classes as data attributes are read; a qualifier or primary key in the
    query is not part of the identifier and is left alone.

    Raises ValueError when one AI carries two different values, whether
    repeated in the query or given in both the path and the query: the
    resolver cannot tell which one the link means.
    """
    for key, values in result.query_params.items():
        if not is_known(key) or AI_TO_SPEC[key].category.value != "attribute":
            continue
        distinct = set(values)
        if key in result.attributes:
            distinct.add(result.attributes[key])
        if len(distinct) > 1:
            raise ValueError(f"AI ({key}) has more than one value: {sorted(distinct)!r}")
        result.attributes[key] = distinct.pop()


def _has_primary(path: str) -> bool:
    """True if the uncompressed parse would find a primary key in `path`."""
    return any(ai in PRIMARY_AIS for ai, _ in _AI_PATH_RE.findall(_normalise_alpha(path)))


def _normalise_alpha(path: str) -> str:
    """
    Convert alpha-coded path segments to numeric AI form (case-insensitive).

    Walks tokens at *AI position* only (odd-numbered segments from the path
    root) and rewrites recognised alpha names. Values at the value position
    are left untouched, which prevents the bug where a serial number like
    'SER' or a lot 'LOT' was misinterpreted as an alpha-coded AI.
    """
    if not path or path == "/":
        return path
    parts = path.split("/")
    # parts[0] is "" (leading slash). Tokens alternate: parts[1]=AI, parts[2]=value,
    # parts[3]=AI, parts[4]=value, ...
    out = [parts[0]]
    for i, token in enumerate(parts[1:], start=1):
        if i % 2 == 1:  # AI position
            ai = NAME_TO_AI.get(token.lower())
            out.append(ai if ai else token)
        else:  # value position — leave verbatim
            out.append(token)
    return "/".join(out)


# --- GTIN check digit -------------------------------------------------------


def validate_gtin14(gtin: str) -> bool:
    """
    Validate a GTIN-14 string using the GS1 Modulo-10 check digit algorithm.

    GTIN-14 is the canonical length used in GS1 Digital Link URIs — shorter
    GTINs (8/12/13) MUST be left-padded with zeros before forming a DL URI.
    """
    if not re.fullmatch(r"\d{14}", gtin):
        return False
    digits = [int(d) for d in gtin]
    weighted = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(digits[:-1]))
    check = (10 - (weighted % 10)) % 10
    return check == digits[-1]


def pad_gtin_to_14(gtin: str) -> str:
    """Left-pad GTIN-8/12/13 with zeros to GTIN-14. Idempotent on GTIN-14."""
    if not gtin.isdigit():
        return gtin
    if len(gtin) in (8, 12, 13, 14):
        return gtin.zfill(14)
    return gtin


# --- Canonical URI generation ----------------------------------------------


def canonicalise(parsed: GS1ParseResult, host: str = "id.gs1.org") -> str:
    """
    Produce a canonical GS1 Digital Link URI for `parsed`.

    Canonical form (per GS1 DL §4.6):
      - host: id.gs1.org by default
      - primary key first
      - a GTIN primary key (AI 01) expressed as GTIN-14 (shorter GTINs are
        left-padded with zeros, per the same rule the parser documents)
      - qualifiers in the order defined for the primary key
      - attributes in numeric-AI order
      - query parameters dropped (canonical form is path-only)
    """
    if not parsed.primary_ai:
        raise ValueError("Cannot canonicalise: no primary key set")

    # GS1 DL §4.6: a GTIN is canonically a GTIN-14. pad_gtin_to_14 is
    # idempotent on values already 14 long and leaves non-GTIN primaries alone.
    primary_value = parsed.primary_value
    if parsed.primary_ai == "01":
        primary_value = pad_gtin_to_14(primary_value)

    parts = [f"/{parsed.primary_ai}/{quote(primary_value, safe='')}"]

    order = QUALIFIER_ORDER.get(parsed.primary_ai, ())
    seen: set[str] = set()
    for ai in order:
        if ai in parsed.qualifiers:
            parts.append(f"/{ai}/{quote(parsed.qualifiers[ai], safe='')}")
            seen.add(ai)
    # Append any qualifiers not in the ordered set, sorted by AI
    for ai in sorted(parsed.qualifiers):
        if ai not in seen:
            parts.append(f"/{ai}/{quote(parsed.qualifiers[ai], safe='')}")
    # Append attributes in numeric-AI order
    for ai in sorted(parsed.attributes):
        parts.append(f"/{ai}/{quote(parsed.attributes[ai], safe='')}")

    return f"https://{host}" + "".join(parts)
