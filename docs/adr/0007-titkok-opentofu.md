# ADR-0007: A titkokat az OpenTofu generálja, a Gitben nincs titok

**Állapot:** elfogadva

## Kontextus
Két titok kell környezetenként: az adatbázis jelszava és a bootstrap API-kulcs. A
követelmény kettős: valódi titok nem kerülhet a repóba (az előzményekbe sem), ugyanakkor
a rendszernek **tiszta gépen, friss clone-ból** reprodukálhatónak kell lennie.

## Döntés
A titkokat az OpenTofu hozza létre a cluster létrehozásakor:
`random_password` → `kubernetes_secret_v1` (`orszem-secrets`) mindkét névtérben, külön
értékekkel. A Helm chart csak hivatkozik a Secretre (`existingSecret`), soha nem generál
és nem tárol titkot. Az OpenTofu állapotfájlja helyi és gitignore-olt.

## Következmények
- **Reprodukálható:** `make cluster` után azonnal működő rendszer van, kézi titokbevitel
  nélkül; minden új cluster új titkokat kap.
- A Gitben semmilyen formában nincs titok – titkosítva sem –, így nincs mit kiszivárogtatni
  és nincs kulcs, amit rotálni kellene egy kompromittálódott repó miatt.
- Az állapotfájl (`terraform.tfstate`) tartalmazza a generált értékeket, ezért érzékeny:
  gitignore-olt, és csak a fejlesztői gépen létezik. Csapatmunkához titkosított távoli
  backend kellene.
- A titkok rotálása: `tofu taint random_password.database[...]` + `make secrets`, majd az
  érintett podok újraindítása (az adatbázis-jelszónál a szerepkör jelszavát is át kell
  állítani – ez a megoldás tudatos korlátja).
- A Compose-környezet `.env` fájlja gitignore-olt; a `.env.example` csak `change-me`
  értékeket tartalmaz.
- A CI csak a `GITHUB_TOKEN`-t és az OIDC-t használja, saját repository secret nincs.
- Védvonalak: gitleaks a pre-commitban és a CI-ban (teljes előzményre), `.gitignore`
  (`.env`, `*.tfstate*`, kubeconfig), és a naplózó maszkolja az ismert titokmezőket.

## Elvetett alternatívák
- **Sealed Secrets:** a titkosított titok a cluster privát kulcsához kötött. Egy friss
  kind clusternek új kulcsa van, tehát a repóba commitolt SealedSecret **nem fejthető
  vissza** – a tiszta gépes reprodukálhatóság sérülne (vagy a kulcsot is tárolni kellene
  valahol, ami ugyanazt a problémát hozza vissza).
- **SOPS (age/GPG):** a visszafejtő kulcsot az értékelőnek is meg kellene kapnia egy külön
  csatornán; egy egyfős, helyben futó projektnél ez több kockázat, mint haszon.
- **External Secrets + külső titoktár (Vault):** éles környezetben ez lenne a helyes irány,
  itt egy további, önmagában is üzemeltetendő rendszer lenne.
