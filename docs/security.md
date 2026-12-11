# Biztonság és ellátási lánc

## Titokkezelés

| Hol | Hogyan | Bizonyíték |
|---|---|---|
| Git | Semmilyen titok nincs a repóban, az előzményekben sem. A `.env.example` csak `change-me` értékeket tartalmaz. | gitleaks a CI-ban a teljes előzményre (`secrets-scan` job) és a pre-commitban |
| `.gitignore` | `.env`, `*.tfstate*`, `.terraform/`, kubeconfig, kulcsfájlok | `.gitignore` |
| Kubernetes | Az adatbázis-jelszót és a bootstrap API-kulcsot az OpenTofu generálja, környezetenként külön; a chart csak hivatkozik rá | [ADR-0007](adr/0007-titkok-opentofu.md), `infra/tofu/main.tf` |
| Alkalmazás | Az API-kulcsnak csak a SHA-256 hash-e van a DB-ben; a nyers kulcs létrehozáskor egyszer jelenik meg | `src/orszem/cli.py`, `test_cli_creates_working_key_and_stores_only_hash` |
| Naplók | Az ismert titokmezőket (`x-api-key`, `password`, …) a naplózó maszkolja; kérésfejléceket nem naplózunk | `src/orszem/core/logging.py`, `test_secret_fields_are_masked` |
| CI | Csak a `GITHUB_TOKEN` és a GitHub OIDC; saját repository secret nincs. A jogosultságok jobonként, minimálisan vannak megadva | `.github/workflows/ci.yml` |
| AI-eszköz | Valódi titok nem került AI-eszközhöz (a clusterben generált titkok csak a gépen léteznek) | [ai-usage.md](ai-usage.md) |

## Az image útja

```
build (helyben a runneren) → Trivy-kapu → push a GHCR-be → SBOM (Syft, SPDX) → cosign aláírás + SBOM-attestation → dev tagfrissítés
```

1. **Trivy-kapu a publikálás előtt.** A build először csak a runneren készül el; ha a
   Trivy javítható `HIGH` vagy `CRITICAL` sérülékenységet talál, a job elbukik, és az
   image nem kerül a registrybe. A teljes jelentés SARIF-ként a repó Security tabjára megy.
   A kapu a fejlesztés közben valódi hibát fogott: az alap-image-ben 16 csomag javítható
   sérülékenysége volt, ezért a futtató image a build során felveszi a Debian biztonsági
   frissítéseit ([evidence/trivy-before-base-upgrade.txt](evidence/trivy-before-base-upgrade.txt)).
2. **SBOM:** Syft készíti SPDX JSON formátumban a publikált digestről; workflow-artifact,
   release-melléklet és cosign-attestation formájában is elérhető.
3. **Aláírás kulcs nélkül (keyless):** a cosign a GitHub OIDC-azonosságával ír alá; nincs
   tárolandó privát kulcs. Mindig a digestet írjuk alá, nem a mozgatható taget.
4. **Csak aláírt image kerül telepítésre:** a dev tagfrissítése az aláírás után történik;
   a release workflow előléptetés előtt ellenőrzi a forrás-image aláírását.

### Ellenőrzés

```bash
cosign verify ghcr.io/slityak/orszem:<tag> \
  --certificate-identity-regexp '^https://github.com/Slityak/orszem/\.github/workflows/(ci|release)\.yml@refs/(heads/main|tags/v.*)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

cosign verify-attestation --type spdxjson ghcr.io/slityak/orszem:<tag> \
  --certificate-identity-regexp '^https://github.com/Slityak/orszem/\.github/workflows/ci\.yml@refs/heads/main$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Lefuttatott kimenet: [evidence/cosign-verify.txt](evidence/cosign-verify.txt).

## Futásidejű keményítés

- Az image nem root felhasználóval fut (uid 10001); a futtató rétegben nincs build-eszköz.
- Kubernetesben minden konténer: `runAsNonRoot`, `readOnlyRootFilesystem`,
  `allowPrivilegeEscalation: false`, minden capability eldobva, `RuntimeDefault` seccomp;
  a podok nem kapnak ServiceAccount-tokent (`automountServiceAccountToken: false`).
- Compose-ban ugyanez: `read_only`, `cap_drop: [ALL]`, `no-new-privileges`; a portok csak
  a `127.0.0.1`-re vannak kinyitva.
- SSRF-védelem a kimenő hívásokra: [ADR-0005](adr/0005-ssrf-allowlist.md).
- Az API-kulcsok erőforrásai el vannak különítve: más kulcs monitorja `404`.

## Ismert korlátok

- Az API-ban nincs kérésszám-korlátozás (rate limit) és kulcsvisszavonó végpont.
- DNS rebinding ellen az allowlist nem véd teljesen (ADR-0005).
- A névterek között nincs NetworkPolicy; az elkülönítés névtér- és titokszintű (ADR-0004).
- A cosign-aláírást a cluster nem kényszeríti ki (nincs admission policy); az ellenőrzés
  a release-folyamatban és kézzel történik.
