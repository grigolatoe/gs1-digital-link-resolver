# Release signing

Every tagged release of this project is published with a detached PGP
signature over a plain-text manifest listing the release artefacts and
their cryptographic digests. Verifying the signature gives you the same
trust anchor that NLnet evaluators received with the NGI Zero Commons
Fund application: a single Ed25519 PGP key under the maintainer's
direct control.

## Signing key

| Field | Value |
|---|---|
| Owner | Edmondo Grigolato `<edmondo.grigolato@grigolato.it>` |
| Fingerprint | `47DE71F021C986123851E8AD65A8E29C92A63D38` |
| Algorithm | Ed25519 (signing) + cv25519 (encryption subkey) |
| Created | 2026-02-04 |
| Expires | 2029-02-03 |
| Public key | Attached to the release as `signing-key.asc`, also retrievable from any major keyserver by fingerprint |

The same fingerprint was attached to the NGI Zero Commons Fund
resubmission on 2026-05-19 (reference `2026-06-1fc`).

## What is signed

For each release tag `vX.Y.Z` a file `SIGNATURES-vX.Y.Z.txt` is
attached to the GitHub Release. The file lists, in plain text:

- The git commit SHA the release was built from.
- Every published container image reference and its `sha256:` digest.
- The platform(s) for which the image was built.
- A free-form notes field (e.g. compiler version, build host).

Alongside it, `SIGNATURES-vX.Y.Z.txt.asc` carries the detached PGP
signature produced with the key above.

## How to verify a release

```bash
# 1. Import the maintainer's public key (one-time setup).
#    Either fetch from a keyserver:
gpg --keyserver hkps://keys.openpgp.org --recv-keys 47DE71F021C986123851E8AD65A8E29C92A63D38

#    Or download signing-key.asc from the release page and import:
gpg --import signing-key.asc

# 2. Download the signed manifest + signature from the release page.
#    (Replace X.Y.Z with the release you want to verify.)
RELEASE=v0.2.0
gh release download "$RELEASE" \
  --repo grigolatoe/gs1-digital-link-resolver \
  --pattern "SIGNATURES-${RELEASE}.txt*"

# 3. Verify the signature.
gpg --verify "SIGNATURES-${RELEASE}.txt.asc" "SIGNATURES-${RELEASE}.txt"
# Expected: Good signature from "Edmondo Grigolato <edmondo.grigolato@grigolato.it>"
#           Primary key fingerprint: 47DE 71F0 21C9 8612 3851  E8AD 65A8 E29C 92A6 3D38

# 4. Pull the image and confirm its digest matches the signed manifest.
docker pull ghcr.io/grigolatoe/gs1-digital-link-resolver:0.2.0
docker inspect --format '{{index .RepoDigests 0}}' \
  ghcr.io/grigolatoe/gs1-digital-link-resolver:0.2.0
# Expected output's @sha256:... must match the digest listed in SIGNATURES-v0.2.0.txt
```

If any of those steps disagree — different fingerprint, failed signature,
mismatched digest — **do not run the image**. Open an issue at
<https://github.com/grigolatoe/gs1-digital-link-resolver/issues> and we
will investigate.

## Keyless cosign signature (sigstore), in parallel

From the first release signed after this section was added, the same
release also carries a keyless [sigstore](https://www.sigstore.dev/)
signature. It is an **additional** trust anchor: the PGP procedure above
is unchanged and remains sufficient on its own.

The GitHub Actions workflow
[`.github/workflows/cosign-sign.yml`](.github/workflows/cosign-sign.yml)
is dispatched from `main` by the maintainer after the PGP-signed manifest
is attached to the release. It first verifies the PGP signature and checks
that the registry serves the digest the manifest lists, and only then
signs, with a short-lived certificate tied to that workflow:

- the **container image**, by digest; the signature is stored in GHCR
  next to the image;
- the **manifest** `SIGNATURES-vX.Y.Z.txt`, as a blob; the sigstore bundle
  (signature, certificate and transparency-log proof) is attached to the
  release as `SIGNATURES-vX.Y.Z.txt.sigstore.json`.

Both signatures are recorded in the public Rekor transparency log. There
is no long-lived cosign key to trust: verification pins the identity of
the signing workflow and the GitHub Actions OIDC issuer.

### How to verify with cosign

Requires [cosign](https://docs.sigstore.dev/cosign/system_config/installation/)
v2.4 or later.

```bash
RELEASE=vX.Y.Z
IDENTITY=https://github.com/grigolatoe/gs1-digital-link-resolver/.github/workflows/cosign-sign.yml@refs/heads/main
ISSUER=https://token.actions.githubusercontent.com

# 1. Download the manifest and its sigstore bundle from the release page.
gh release download "$RELEASE" \
  --repo grigolatoe/gs1-digital-link-resolver \
  --pattern "SIGNATURES-${RELEASE}.txt" \
  --pattern "SIGNATURES-${RELEASE}.txt.sigstore.json"

# 2. Verify the manifest blob.
cosign verify-blob "SIGNATURES-${RELEASE}.txt" \
  --bundle "SIGNATURES-${RELEASE}.txt.sigstore.json" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer "$ISSUER"
# Expected: Verified OK

# 3. Verify the image, by the digest listed in the manifest.
DIGEST=$(awk -v ref="ghcr.io/grigolatoe/gs1-digital-link-resolver:${RELEASE#v}" \
  '$1 == ref { print $2 }' "SIGNATURES-${RELEASE}.txt")
cosign verify "ghcr.io/grigolatoe/gs1-digital-link-resolver@${DIGEST}" \
  --certificate-identity "$IDENTITY" \
  --certificate-oidc-issuer "$ISSUER"
# Expected: "The cosign claims were validated" and a JSON payload whose
#           docker-manifest-digest equals ${DIGEST}.
```

Verify by digest, never by tag: a tag can be moved, a digest cannot.
Releases up to and including v1.2.0 were published before this workflow
existed and carry only the PGP signature, unless a `.sigstore.json` asset
appears on their release page.

## Why PGP first, cosign alongside

PGP stays the primary anchor because:

- The key already anchors the maintainer's identity for the NLnet
  application and for the project's GitHub commits, so verifiers don't
  have to trust a new key.
- Verification needs only `gpg`, which every Linux/macOS developer and
  every EU public-sector security review already has installed.
- Detached signatures over a plain-text manifest are auditable by
  hand: anyone can read what was signed without running additional
  tooling.

Cosign adds what PGP cannot: the image signature lives in the OCI
registry next to the image, so admission controllers (for example
Kyverno or the sigstore policy-controller) can enforce it at deploy
time, and every signature is in a public transparency log.

## Reproducing a signing run (maintainer notes)

```bash
RELEASE=v0.2.0
git checkout "$RELEASE"
COMMIT=$(git rev-parse HEAD)

cat > "SIGNATURES-${RELEASE}.txt" <<EOF
Project: gs1-digital-link-resolver
Release: ${RELEASE}
Git commit: ${COMMIT}
Built by: Edmondo Grigolato <edmondo.grigolato@grigolato.it>

# Container images (linux/amd64)
ghcr.io/grigolatoe/gs1-digital-link-resolver:${RELEASE#v}  sha256:<digest>
ghcr.io/grigolatoe/gs1-digital-link-resolver:latest        sha256:<same digest>
EOF

gpg --armor --detach-sign \
    --local-user 47DE71F021C986123851E8AD65A8E29C92A63D38 \
    --output "SIGNATURES-${RELEASE}.txt.asc" \
    "SIGNATURES-${RELEASE}.txt"

gpg --verify "SIGNATURES-${RELEASE}.txt.asc" "SIGNATURES-${RELEASE}.txt"

gh release upload "$RELEASE" \
  "SIGNATURES-${RELEASE}.txt" \
  "SIGNATURES-${RELEASE}.txt.asc"
```

After the PGP manifest and `.asc` are uploaded, add the keyless
signatures by dispatching the cosign workflow from `main`:

```bash
gh workflow run cosign-sign.yml \
  --repo grigolatoe/gs1-digital-link-resolver \
  --ref main -f tag="$RELEASE"
```
