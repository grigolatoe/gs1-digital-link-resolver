# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Three shapes parse differently from 1.2.0: a partially compressed URI, whose
trailing compressed segment was previously ignored and is now decoded, and a
URI with data attributes in the query string, which now fill `attributes`
(and a conflicting value now gets a 400). A measure AI (310n to 369n) in
the path is now an attribute rather than an unknown AI.
Test suite 166 to 237.

### Added

- **Compressed GS1 Digital Link URIs** ([#3](https://github.com/grigolatoe/gs1-digital-link-resolver/issues/3)),
  per GS1 Digital Link Standard 1.1.4 section 2: partially compressed
  (`/gtin/{gtin}/{segment}`) and fully compressed (`/{segment}`) URIs are
  expanded to numeric AI form and parsed as before. Covers Table F formats,
  Table Opt optimisation codes, all five value encodings, the version 1.0
  header and non-GS1 key/value pairs (returned as query parameters). New
  module `resolver/compression.py`, no new dependency. `GS1ParseResult` gains
  `compressed: bool`.
- **Data attributes in the query string** are read into `attributes`, as GS1
  Digital Link writes them (`/01/{gtin}/10/{lot}?17=251231`). Until now only
  the non-standard path form (`/01/{gtin}/17/251231`) filled `attributes`, so
  `expiry_date`, template variables and `canonicalise()` missed a
  standard-form expiry. The values stay in `query_params`, so `forward_query`
  is unchanged. One AI with two different values (repeated in the query, or
  in both path and query) is refused as ambiguous. Only AIs the table classes
  as data attributes are read.
- **Weight and measure AIs 310n to 369n** (net weight, dimensions, area,
  volume; trade and logistic, metric and imperial) in `resolver/ai_table.py`:
  318 data attributes, fixed six digits, n = decimals. Previously a link such
  as `/01/{gtin}/3103/000189` put 3103 in `unknown_ais` and the GS1 validator
  warned about it; it is now an attribute and the warning is gone. GS1 has no
  alpha name for these, so the name is the numeric AI.
- Not decoded: EPC binary strings (`eh` / `ex`, GS1 DL URI Compression
  Technical Standard for EPC binary strings 1.0.0). Such a URI gets a 400 as
  before.
- Optional OpenTelemetry tracing (#5) behind a new `[otel]` extra. Enabled only
  when the standard `OTEL_*` variables configure an exporter; otherwise, and
  whenever the extra is not installed, it is a silent no-op with no behaviour
  change. One server span per request (continuing an incoming `traceparent`)
  carries the existing `X-Request-ID` as `resolver.request_id`, plus route,
  status, outcome and link-type attributes; the `http` validator's outbound
  call is a child client span that propagates the trace context.
- Keyless cosign (sigstore) signing in parallel to the PGP release signature
  (#6). A new `cosign-sign` workflow, dispatched from `main` with a release
  tag, verifies the PGP-signed manifest, then signs the container image by
  digest (signature stored in GHCR) and the manifest as a blob (bundle
  attached to the release as `SIGNATURES-vX.Y.Z.txt.sigstore.json`).
  `SIGNING.md` documents `cosign verify` and `cosign verify-blob`. PGP
  verification is unchanged.

## [1.2.0] — "Relay" — 2026-11-01

Backward compatible: a config without the new key behaves exactly as in 1.1.0.
Test suite 159 → 166.

### Added

- `forward_query` per route: a list of query parameter names copied from the
  incoming URI onto the target and every link `href`. Lets a key printed after
  the `?` of a carrier (for example a scan or verification token) reach the DPP
  endpoint. Opt-in: a route without it drops the query string as before.

## [1.1.0] — "Signpost" — 2026-09-04

Closes a genuine conformance gap: the resolver now publishes the **GS1 resolver
description file** required of a GS1-conformant resolver. Backward compatible —
both contracts hold, no config change is needed to upgrade. Test suite 129 → 159.

### Added

- **`GET /.well-known/gs1resolver`** — the resolver description file, served as
  `application/json` and validated against GS1's published
  [description-file schema](https://ref.gs1.org/standards/resolver/description-file-schema)
  (v1.2.0). The two mandatory fields are **derived from the running config** so
  the published document cannot drift from actual behaviour:
  - `supportedPrimaryKeys` — inferred from the primary keys the configured routes
    can match (`primary_ai`, plus AI `01` for `gtin_prefix` / `gtin_regex`
    clauses). A catch-all route is deliberately *not* reported as `"all"`.
  - `resolverRoot` — the request origin, unless configured.
- **Optional `well_known:` config block** — operator metadata (`name`,
  `terms_of_use`, `contact`, `json_ld_context_location`, `extension_profile`,
  `supported_link_type`, `link_type_default_can_be_linkset`, the
  `supported_context_values_*` pair) and explicit overrides for the two
  mandatory fields. Snake_case in YAML, mapped to the standard's camelCase.
  Validated at **startup**: an unknown key, a non-GS1 primary key or a wrong
  type raises `ConfigError` and refuses to start, so a non-conformant
  description file can never be served.

### Changed

- **One version pin, not four.** `resolver/__init__.__version__` is now the
  single source of truth: `pyproject.toml` reads it dynamically, `app.py`
  re-exports it, and a test asserts the `Dockerfile` label matches. 1.0.0 shipped
  with these out of step and needed a follow-up fix commit — this closes that
  class of bug.
- **README** — corrected the "Who built this" section, which stated that
  OrigoVero runs *this* resolver in production. It does not: OrigoVero serves GS1
  Digital Link URIs through its own routing layer, and this project is the
  independently released, self-hostable implementation of that layer, built from
  scratch against the public GS1 standards.

### Notes

The config schema major is **unchanged (1)** — `well_known:` is optional and
additive, which the stability contract permits in a minor release.

## [1.0.0] — "Hallmark" — 2026-06-22

First **stable** release. From this version the **configuration schema** and the
**HTTP contract** are stable under Semantic Versioning — see
[docs/stability.md](docs/stability.md). This is the first published release since
0.2.0; the `0.2.1` and `0.3.0` tags were development waypoints (never published
as images) and are consolidated here. Delivers Milestones 3 (DPP validator
wire-up) and 4 (deployment docs) as proposed in the NGI Zero Commons Fund
application. Test suite 95 → 129.

### Added

- **Four DPP validators, fully implemented** — `noop`, `smoke`, `schema`
  (fetches the target DPP via `httpx` and validates it against a JSON Schema with
  `jsonschema`, surfacing *every* violation), and `http` (delegates to an
  external validator `endpoint`). All advisory: any fetch/transport/parse failure
  or missing optional dependency degrades to a soft warning and never blocks
  resolution. Behind the `validators` optional extra
  (`pip install '.[validators]'`) so the core package stays slim.
- **Illustrative DPP profile** (`profiles/illustrative-dpp.schema.json`, shipped
  in the image) — minimal, **non-normative**, so the `schema` validator runs out
  of the box. No canonical machine-readable CIRPASS-2 profile exists to bundle
  (CIRPASS-2 ships data models, not schemas; the closest standard, UNTP, is
  pre-stable and copyleft-licensed), so operators bring their own / point at UNTP.
- **Prometheus `/metrics` endpoint** — dependency-free text exposition:
  `gs1_resolver_requests_total{outcome}`, `gs1_resolver_validations_total{ok}`, a
  resolve-latency summary, and `gs1_resolver_build_info{version}`.
- **Structured JSON logging + request IDs** — one JSON access line per request
  (`request_id`, `method`, `path`, `status`, `duration_ms`); `X-Request-ID`
  generated/propagated; verbosity via `LOG_LEVEL`.
- **Versioned config schema** — optional `version:` field
  (`CONFIG_SCHEMA_VERSION = 1`); unsupported majors fail fast at startup.
- **Fail-fast config validation** — `Router` validates `routes.yaml` shape at
  load time and raises `ConfigError` with an actionable message; the service
  refuses to start on a malformed config.
- **Input bound (DoS guard)** — URIs longer than `MAX_URI_LENGTH` (2048) are
  rejected with a 400 before parsing.
- **Operator documentation** — deployment & operator guide
  ([docs/deployment.md](docs/deployment.md)), stability/SemVer contract
  ([docs/stability.md](docs/stability.md)), `ROADMAP.md`, and `SECURITY.md`
  (vulnerability disclosure policy).
- **Expanded HTTP integration tests** against the shipped example config
  (content negotiation, `?linkType=` filtering, GTIN boundary, validator sidecar,
  metrics, request-id propagation).

### Fixed

- **Canonical URI pads a GTIN primary key to GTIN-14** (GS1 DL §4.6) — a GTIN-13
  input previously produced a 13-digit canonical URI; it is now left-padded.

### Changed

- Docs corrected: no canonical "CIRPASS-2 textile/battery" profile ships
  (CIRPASS-2 publishes data models, not schemas, and does not cover batteries);
  the validator docs reflect the four implemented types and bring-your-own/UNTP.

## [0.2.0] — "Gift" — 2026-05-18

Substantial expansion from the initial scaffold: full GS1 Digital Link v1.2
compliance, RFC 9264 link-set responses, pluggable DPP validator interface,
and the open-source infrastructure (CI, contributor onboarding, architecture
documentation) needed for community use.

### Added

- **Parser** — full DL-compatible GS1 Application Identifier table in
  `resolver/ai_table.py`: name, fixed/variable length, category
  (primary / qualifier / attribute), and per-primary qualifier ordering for
  canonical URI generation. Primary keys: GTIN (`01`), GRAI (`8003`), GIAI
  (`8004`), ITIP (`8006`), CPID (`8010`), GMN (`8013`), GSRN-Provider (`8017`),
  GSRN-Recipient (`8018`), GLN (`414`, `417`).
- **Parser** — alpha-coded URI form (`/gtin/.../ser/...`) is normalised to
  numeric AI form at the AI position only, so a serial of value `SER` or a
  lot of value `LOT` is no longer misread as an alpha-coded AI.
- **Parser** — GTIN-14 GS1 Modulo-10 check-digit validation, GTIN-8/12/13
  left-pad helper, canonical URI generation per GS1 DL §4.6.
- **Link-set builder** — RFC 9264 `application/linkset+json` responses with
  GS1 Web Vocabulary relation IRIs (`https://gs1.org/voc/...`), short-form
  expansion (`gs1:pip` → full IRI), JSON-LD wrapper for `application/ld+json`
  consumers, automatic default-link promotion when none is declared, and
  GS1 DL §6.4 `?linkType=` filter handling.
- **Router** — declarative YAML route configuration with match clauses
  `primary_ai`, `gtin_prefix`, `gtin_regex`, `has_qualifier`, `serial_in`,
  and `*`/fallback. Template substitution with longest-key-first replacement
  to disambiguate `{serial}` from `{ser}`.
- **Content negotiation** — full Accept-header parsing with q-values
  (RFC 7231 §5.3.2); four media types offered (`application/linkset+json`
  default, `application/ld+json`, `application/json`, `text/html` 302).
- **Validator** — pluggable `Validator` protocol with three in-tree
  implementations: `NoOpValidator` (default, zero overhead), `SmokeValidator`
  (URI-shape sanity checks), `SchemaValidator` (JSON-Schema against a
  CIRPASS-2 profile). Configured via the `validator:` YAML block. Failures
  are advisory only — never block resolution. Surfaced in the link-set as
  a `gs1:validationStatus` sidecar.
- **Conformance test suite** — 86 tests covering GS1 DL §4.4–§4.6, RFC 9264
  link-set shape, content negotiation q-value ordering, validator protocol
  contract, and routing match clauses. Runs in under 0.1 s.
- **CI** — GitHub Actions workflow (`.github/workflows/ci.yml`) running on
  push to main and on pull requests: `pytest` matrix against Python 3.11
  and 3.12, `ruff check`, `ruff format --check`, and a Docker build that
  starts the container and polls `/healthz` as a smoke test.
- **Ruff** — baseline format + import-sort across `resolver/` and `tests/`;
  `[tool.ruff]` config in `pyproject.toml` (line-length 100, target py311,
  rules E/F/I/B/UP/W).
- **Architecture documentation** — `docs/ARCHITECTURE.md` covers the
  five-layer design (parser, router, link-set builder, content negotiation,
  validator) with standards citations per layer (GS1 DL v1.2 §4.4/§4.6/§6.4,
  GS1 General Specifications, GS1 Web Vocabulary, RFC 9264, RFC 8288,
  RFC 7231 §5.3.2, ISO/IEC 15459, JSON-LD 1.1), an extension-points table,
  and an explicit non-goals section.
- **Contributor onboarding** — `CONTRIBUTING.md` (dev setup, PR checklist,
  AI-table extension guide, validator extension guide, security-report
  channel, scope guardrails), `CODE_OF_CONDUCT.md` (Contributor Covenant
  2.1 by reference), GitHub issue templates (bug report, feature request)
  with standards-citation prompts, an issue-template config disabling blank
  issues, and a pull-request template requiring summary / type / standards
  reference / test plan.

### Fixed

- `pyproject.toml` `build-backend` corrected from `setuptools.backends.legacy:build`
  (non-existent module) to `setuptools.build_meta`. Explicit
  `[tool.setuptools.packages.find]` added so flat-layout autodiscovery picks
  `resolver/` and excludes `config/`, `tests/`, `docs/`. Allows
  `pip install -e ".[dev]"` to succeed in CI.

### Changed

- FastAPI app version bumped to `0.2.0` (was previously written in code
  ahead of the package version; this release aligns them).

## [0.1.0] — 2026-04-21

Initial scaffold.

### Added

- GS1 Digital Link URI parser (numeric AI form, basic AI coverage), routing
  engine over YAML, FastAPI HTTP service, Dockerfile, Apache 2.0 licence,
  `README.md` with project context and quick-start, `.gitignore`.

[Unreleased]: https://github.com/grigolatoe/gs1-digital-link-resolver/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/grigolatoe/gs1-digital-link-resolver/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/grigolatoe/gs1-digital-link-resolver/releases/tag/v0.1.0
