# DPP validation profiles

JSON Schemas for the resolver's `schema` validator (`validator.type: schema`,
`schema_path: ...`). The validator fetches the target DPP document and checks
it against the configured schema, surfacing any violations in the link-set
response under `gs1:validationStatus` — advisory only, never blocking.

## What ships here

- **`illustrative-dpp.schema.json`** — a deliberately minimal, **non-normative**
  example profile. It exists so the `schema` validator has something to run out
  of the box and so the docs have a concrete reference. **Do not rely on it for
  compliance.**

## Why no bundled "CIRPASS-2 textile/battery" profile

There is, as of this writing (December 2026), **no canonical, machine-readable
CIRPASS-2 JSON Schema to bundle**:

- **CIRPASS-2** (2024–2027; textiles, electronics, tyres, construction; *not*
  batteries) is a pilots-and-standardisation project. It publishes **data models
  and architecture documents**, not downloadable JSON Schemas.
- The closest emerging machine-readable standard is the **UN Transparency
  Protocol (UNTP)** by UNECE. Its newest released version is `v0.7.0`, which the
  UNTP versions page rates "Pilots"; `v0.8.0` is an untagged working version, a
  candidate for `v1.0.0`, and still changes. No version is rated "Production".
- **Licence.** UNTP was GPL-3.0 until December 2026, which ruled out vendoring
  into this Apache-2.0 project. It is **CC BY 4.0** since commit `e97089ae`
  (9 Dec 2026, on `main` since 11 Dec 2026), so a copy may be shipped here with
  attribution, under its own licence. We still **reference it rather than copy
  it** until a stable release exists (issue #4).

## Bring your own

Point the validator at any JSON Schema you control or trust:

```yaml
validator:
  type: schema
  schema_path: /app/profiles/your-profile.schema.json
  profile: my-espr-textile-2026
```

To validate against UNTP, download its schema from
<https://untp.unece.org/artefacts/schema/v0.7.0/dpp/> (check the
version first: UNTP is CC BY 4.0 since December 2026, and the `v0.7.0` tag
predates that change) and reference the local copy, or use the `http` validator to
delegate to an external validation service.
