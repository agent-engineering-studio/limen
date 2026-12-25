# Demo statica su GitHub Pages — piano della fase 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pubblicare in `/demo/`, accanto al libro, la SPA di Limen che legge una fotografia dei dati prodotta sul Mac.

**Architecture:** `limen export-demo` interroga le app FastAPI di Limen nello stesso processo e le funzioni SQL delle tile, filtra i campi con un elenco chiuso e scrive JSON e PMTiles. La SPA resta la stessa: una build con `VITE_DEMO=1` sostituisce il trasporto di `ApiClient` e gli indirizzi delle tile. Un'unica Action costruisce libro e demo e li pubblica insieme.

**Tech Stack:** Python 3.12, FastAPI/httpx `ASGITransport`, asyncpg, `pmtiles`, React 19, MapLibre, Vitest, Zensical, GitHub Actions, `gh`.

**Spec:** l'incarico dell'utente del 24/12/2026 (`limen-prompt-cli.md`, sezione «Fase 1»), fuori dal repository; i requisiti che contano sono riportati qui sotto.

## Global Constraints

- «Elenco **chiuso** di campi esportati: niente iscritti Telegram, registrazioni di sensori, spese, percorsi interni.»
- Fascia: «Demo, dati del …, non è un'allerta ufficiale»; «oltre 24 ore dice che la fotografia è vecchia».
- Due link a GitHub, nella fascia e nel piè di pagina: «Installa Limen» e «Parla con Limen da Claude».
- «Non misurato» resta grigio, mai tranquillo. Le attribuzioni restano su ogni pagina che usa i dati.
- La mappa delle ore passate resta fuori.
- Tetto di peso: 300 MB (dal 25/12/2026; era 200, da confermare con la misura: il pacchetto dell'Italia intera pesa 200,2 MB). Limite di Pages: 1 GB.
- Nessun token nei container; la Release la carica l'host con il `gh` dell'utente.
- Testi della SPA in italiano e in inglese (`testi()` / `useTesti()`).
- Nessuna dipendenza nuova, nessuna migrazione, nessun cambio a soglie o a `config/hazards/`.
- Mai push su `main`, mai merge, mai abbassare un test. **La prima pubblicazione (Release e Action) richiede un sì a parte.**

## Review Focus

1. Uno sweep finisce durante l'esportazione: i file mescolerebbero due momenti. L'esportazione deve fallire e dirlo. → compito 2
2. Meteo spento, molte celle non misurate: devono restare grigie nelle tile, nella scheda e nei comuni, e contare nel manifest. → compiti 2 e 3
3. Un endpoint guadagna un campo nuovo: l'esportazione deve fermarsi nominandolo, né pubblicarlo né perderlo in silenzio. → compito 1
4. La Release manca, è incompleta o danneggiata: il libro si pubblica comunque se manca; se è danneggiata la pubblicazione si ferma e resta online il sito di prima. → compito 8
5. La pagina resta aperta o la fotografia invecchia: niente «LIVE», e la fascia passa a «vecchia» da sola dopo 24 ore. → compito 6

---

## Due scelte da approvare

**Più PMTiles invece di uno.** L'incarico dice «un PMTiles con le celle». Propongo un file per vista (pericolo × scadenza). La SPA sceglie già la vista con un indirizzo diverso, quindi basta cambiare quell'indirizzo; con un file solo andrebbe riscritta la logica dei layer di `RiskMap`, e ogni tile porterebbe con sé anche i pericoli non guardati. Il peso totale è circa lo stesso.

**Alcuni livelli restano spenti.** Nella demo ci sono celle, regioni, comuni, allerte DPC, aree bruciate e divergenza del laboratorio. PAI, IFFI, idraulica, alluvioni storiche, rarità della pioggia, fondovalle, copertura, rilievo, temporali e stazioni compaiono nel catalogo con il motivo e il link «Installa Limen»: pesano troppo, chiedono GeoServer o sono dati dal vivo. I sensori registrati non si esportano.

## Il pacchetto (contratto fra tutti i compiti)

```
data/manifest.json          letto dalla SPA e dall'Action
data/file.json              {percorso: {byte, sha256}} di tutti gli altri file, manifest escluso
data/api/<nome>.json        una risposta per richiesta
data/comuni/<istat>.json.gz {chiave(richiesta): payload}, per esempio "/api/comune/072006/geometry"
data/comuni/indice.json     [{istat_code, name, aoi_id, attention}]
data/celle/<aoi>/<r//16>_<c//16>.json.gz   {cell_id: {"completa": bool, "risposte": {chiave(richiesta): payload}}}
data/tiles/<nome>.pmtiles
```

`manifest.json`, chiavi fisse:

```json
{"formato": 1, "generato": "2026-12-24T07:40:00Z", "istantanea": "2026-12-24T07:05:00Z",
 "limen": "0.6.0", "commit": "<sha>", "aoi": ["it-puglia", "it-basilicata"],
 "celle": {"totale": 0, "complete": 0, "non_misurate": 0},
 "byte_totali": 0, "sha256_file_json": "<hex>", "zoom_celle": [7, 10], "attribuzioni": ["…"]}
```

`istantanea` è l'istante **più vecchio** fra gli ultimi aggiornamenti delle regioni esportate: la demo non si dichiara mai più fresca di quanto è.

I file `.json.gz` sono JSON compressi: le schede ripetono in ogni cella i testi di fonti e licenze (misura su 3453 celle quasi vuote: 12 KB l'una, circa 40 volte meno da compresse). La SPA li apre da sé e accetta anche un server che li decomprime.

Nome di una richiesta: si toglie `/api/`, le query si ordinano, `/` diventa `_`, `?` diventa `__`, `=` e `&` diventano `-`. `/api/report/national?hazard=flood` → `report_national__hazard-flood.json`.

Chiave di una risposta raggruppata: percorso e query ordinata; per una cella solo la parte dopo il suo id (`breakdown?hazard=flood`). `fwi-normale` non porta la query: ne esiste una per cella. I casi condivisi fra Python e TypeScript sono in `tests/fixtures/demo_nomi.json` (`file` e `chiavi`).

Un campo in `ammessi` esce; uno in `esclusi` sparisce, o resta vuoto se è una mappa o una lista; qualunque altro ferma l'esportazione. I testi in `vietati` non devono comparire in nessun file.

Una cella è **completa** se, per almeno un pericolo, adesso o in una scadenza della previsione, è da Moderato in su o non è misurata. Le altre hanno solo le voci con `ridotta: true`.

Nome di una vista: `celle_<pericolo|multi>_<0|24|48|72>`, oppure `regioni`, `comuni`, `dpc`, `bruciate`, `divergenza`. Dentro le tile restano i nomi di layer e gli attributi di oggi.

## File

| File | Compito | Responsabilità |
|---|---|---|
| `src/limen/config/demo_export.yaml` | 1 | richieste esportate, campi ammessi, campi esclusi |
| `src/limen/demo/contratto.py` | 1 | nomi dei file, filtro dei campi |
| `tests/fixtures/demo_nomi.json` | 1 | casi richiesta → file, letti da Python **e** da TypeScript |
| `src/limen/demo/risposte.py`, `esporta.py`, `src/limen/cli/export_demo.py` | 2 | JSON, manifest, comando |
| `src/limen/demo/tile.py` | 3 | PMTiles |
| `frontend/src/lib/demo.ts`, `demo-fetch.ts` | 4 | modalità demo, trasporto |
| `frontend/src/lib/risk-tiles.ts`, componenti con le mappe | 5 | tile statiche |
| `frontend/src/components/FasciaDemo.tsx`, `SoloInstallata.tsx` | 6 | fascia, pagine descritte |
| `README.md`, `docs/claude-mcp.md` | 7 | percorso Mac, guida MCP |
| `scripts/verifica_demo.py`, `scripts/pubblica_demo.sh`, `.github/workflows/docs.yml` | 8 | controlli e pubblicazione |

## Ondate

| Ondata | Compiti | Chi |
|---|---|---|
| 0 | 1 contratto | tech lead (tocca `config/`, non si delega) |
| 1, in parallelo | 2 JSON · 3 PMTiles · 4 trasporto SPA | `py-implementer` · `py-implementer` · `spa-implementer` |
| 2, in parallelo | 5 mappe · 6 fascia e pagine · 7 guide | `spa-implementer` · `spa-implementer` · tech lead |
| 3 | 8 Action · 9 prova completa e PR | tech lead, `gate-runner`, `invariant-reviewer` |

Il tech lead fa il commit di ogni ondata su `feat/demo-statica` prima che parta la successiva. Prima dell'ondata 1 deve essere unita la PR #1077, che contiene gli agenti.

---

### Task 1: Contratto dell'esportazione

**Files:** Create `src/limen/config/demo_export.yaml`, `src/limen/demo/__init__.py`, `src/limen/demo/contratto.py`, `tests/fixtures/demo_nomi.json`; Test `tests/unit/test_demo_contratto.py`

**Regole coinvolte:** Magic numbers (scelte in YAML), API has no business logic, spese mai pubbliche.

**Interfaces — Produces:**
- `nome_file(richiesta: str) -> str`
- `file_cella(cell_id: str) -> str` (id `aoi|riga|colonna`)
- `filtra(payload: Any, ammessi: Sequence[str], esclusi: Sequence[str], *, dove: str) -> Any`; percorsi con i punti, `*` per ogni elemento di lista o chiave di mappa, `**` per un intero sottoalbero; solleva `CampoNonDichiaratoError(dove, percorso)`
- `chiave(richiesta: str) -> str`, la chiave nei file raggruppati
- `carica_contratto() -> Contratto`: `nazionali`, `per_aoi` (`{aoi}`), `per_comune` (`{istat}`), `per_cella` (`{cella}`), `lab`, tuple di `Voce`; `tetto_mb`, `zoom_celle`, `vietati`, `fuori`. `Voce`: `richieste`, `parametri` (valori fissi o `Da(da, percorso)`), `ridotta`, `facoltativa` (un 404 è atteso). `Contratto.campi(voce) -> (ammessi, esclusi)`

- [ ] **Step 1: test che falliscono**

```python
def test_i_nomi_seguono_i_casi_condivisi():
    for richiesta, atteso in json.loads(CASI.read_text()).items():
        assert nome_file(richiesta) == atteso

def test_file_cella():
    assert file_cella("it-puglia|33|15") == "celle/it-puglia/2_0.json"

def test_un_campo_nuovo_ferma_l_esportazione():
    with pytest.raises(CampoNonDichiaratoError, match="comuni.*.telefono"):
        filtra({"comuni": [{"name": "Bari", "telefono": "x"}]}, ["comuni.*.name"], [], dove="/api/comuni")

def test_un_campo_escluso_sparisce():
    assert filtra({"a": 1, "b": 2}, ["a"], ["b"], dove="x") == {"a": 1}

def test_il_contratto_non_nomina_dati_vietati():
    richieste = [r for v in carica_contratto().voci() for r in v.richieste]
    vietate = ("telegram", "sensori", "installazione", "contributi", "ai-usage", "status/llm", "rain-outlook", "rain-models")
    assert not [r for r in richieste if any(v in r for v in vietate)]
```

- [ ] **Step 2:** `uv run pytest tests/unit/test_demo_contratto.py --no-cov` → falliscono per modulo mancante.
- [ ] **Step 3:** implementare `contratto.py`. `demo_nomi.json` contiene almeno: senza query, una query, due query in ordine inverso, un percorso con tre segmenti.
- [ ] **Step 4:** scrivere il YAML campo per campo dagli schemi di `api/schemas.py`, dagli endpoint che restituiscono `dict` e dai tipi in `frontend/src/types.ts`. Esclusi sempre: testo dei report del laboratorio, righe di errore, host, percorsi, costi. `**` è ammesso solo per GeoJSON di confini, `factors` ed `explanation`. Atlante per 30, 90 e 365 giorni; classifica dei comuni con `limit=200` per i due ordini e per tutti i pericoli più ciascuno dei tre; le altre richieste con i parametri che la SPA usa oggi.
- [ ] **Step 5:** gli stessi test passano; `uv run mypy` verde; commit.

**Finito quando** ogni richiesta GET della SPA è nel YAML oppure in un elenco `fuori` con il motivo.

### Task 2: `limen export-demo`, i JSON

**Files:** Create `src/limen/demo/risposte.py`, `src/limen/demo/esporta.py`, `src/limen/cli/export_demo.py`; Modify `src/limen/cli/main.py`; Test `tests/unit/test_demo_risposte.py`, `tests/integration/test_export_demo.py`

**Regole coinvolte:** confini fra i ruoli (`test_service_boundaries.py`: il comando usa le app, non importa raccoglitori né AI), «non misurato», External HTTP (nessuna chiamata uscente), niente `print`, idempotenza.

**Interfaces**
- Consumes: compito 1; `scrivi_tile(uscita: Path, aoi: Sequence[str], zoom: tuple[int, int]) -> list[Path]` del compito 3. I due compiti girano insieme: qui `esporta` riceve la funzione come parametro `tile: ScriviTile | None`, e il tech lead la collega al comando a fine ondata.
- Produces: `async def esporta(uscita: Path, *, aoi: Sequence[str] | None, client: httpx.AsyncClient, lab: httpx.AsyncClient, tile: ScriviTile | None) -> Manifest`; comando `limen export-demo --output DIR [--aoi it-puglia,it-basilicata] [--senza-tile]`.

- [ ] **Step 1: test che falliscono** (integrazione con una sola AOI, `run_seed(only=[SEED_SMALL_AOI])`, punteggi inseriti a mano: una cella Moderate, una Low, una con `measured=false`)

```python
async def test_la_cella_moderata_e_quella_non_misurata_sono_complete(esportato):
    assert cella(esportato, MODERATA)["completa"] is True
    non_misurata = cella(esportato, NON_MISURATA)
    assert non_misurata["completa"] is True
    assert risposta(non_misurata, "breakdown")["measured"] is False

async def test_la_cella_bassa_ha_classe_e_componenti(esportato):
    bassa = cella(esportato, BASSA)
    assert bassa["completa"] is False
    assert risposta(bassa, "breakdown")["level"] == "Low"
    assert risposta(bassa, "breakdown")["factors"]
    assert not any("history" in r for r in bassa["risposte"])

async def test_uno_sweep_a_meta_ferma_l_esportazione(...):
    with pytest.raises(FotografiaMossaError):
        await esporta(...)          # l'ultimo aggiornamento cambia fra inizio e fine
    assert not (uscita / "data").exists()

async def test_nessun_dato_interno_nei_file(esportato):
    testo = "".join(p.read_text() for p in esportato.rglob("*.json"))
    assert not re.search(r"/Users/|/srv/|postgres(ql)?://|chat_id|[\w.]+@[\w.]+\.\w+", testo)

async def test_il_manifest_descrive_i_file(esportato): ...
    # byte_totali = somma di file.json; celle.non_misurate == 1; istantanea = la regione più vecchia
```

- [ ] **Step 2:** lanciarli e vederli fallire.
- [ ] **Step 3:** implementare. Celle complete dalle app, al massimo 8 richieste insieme; per le altre una sola lettura in blocco di `latest_risk`, resa con `CellBreakdownResponse`. Si scrive in `DIR/data.tmp` e si rinomina alla fine. L'ultimo aggiornamento per regione si legge prima e dopo, e se cambia si solleva `FotografiaMossaError`. `scheduler` spento e nessun client HTTP reale nelle app.
- [ ] **Step 4:** il comando registra con `structlog` file, celle, byte e durata, ed esce 1 se il peso supera `tetto_mb`, dicendo quali cartelle pesano di più. Non taglia nulla da solo.
- [ ] **Step 5:** test del compito, `tests/unit/test_service_boundaries.py`, ruff e mypy verdi; commit.

**Finito quando** due esportazioni della stessa fotografia danno lo stesso `file.json`.

### Task 3: le tile statiche

**Files:** Create `src/limen/demo/tile.py`; Test `tests/unit/test_demo_tile.py`, `tests/integration/test_demo_tile_sql.py`

**Regole coinvolte:** `.claude/rules/tiles.md` (viste fissate sul pericolo, `forecast_at` con `EXECUTE`), «non misurato», attribuzione Copernicus.

**Interfaces**
- Consumes: `tile_del_riquadro`, `riquadro_aoi` di `limen.integrations.dem.terrain_tiles`.
- Produces: `VISTE: dict[str, Vista]` (nome → SQL, zoom, attribuzione); `async def scrivi_tile(uscita: Path, aoi: Sequence[str], zoom: tuple[int, int]) -> list[Path]`

- [ ] **Step 1: test che falliscono**

```python
def test_le_viste_coprono_pericoli_e_scadenze():
    attese = {f"celle_{p}_{h}" for p in ("landslide", "flood", "wildfire", "multi") for h in (0, 24, 48, 72)}
    assert attese | {"regioni", "comuni", "dpc", "bruciate", "divergenza"} == set(VISTE)

async def test_la_tile_e_identica_a_quella_del_server(...):
    # il contenuto nell'archivio, decompresso, è uguale ai byte di risk_at(z, x, y, 0, 'flood')

async def test_la_cella_non_misurata_c_e_ed_e_marcata(...):
    # nella tile di celle_landslide_0 la cella ha measured = false

async def test_le_tile_vuote_non_si_scrivono(...): ...
```

- [ ] **Step 2:** lanciarli e vederli fallire.
- [ ] **Step 3:** implementare: `TileType.MVT`, `Compression.GZIP`, tile in ordine di `zxy_to_tileid`, scrittura atomica come in `terrain_tiles.genera`. Celle a zoom 7–10, regioni 0–8, comuni 6–10; oltre, la mappa ingrandisce l'ultima tile. Per le frane si usa `risk_at(…, 'landslide')`, che ha gli stessi attributi di `v_risk_tiles` e parte da zoom 7. Al massimo 4 query insieme. Le viste semplici passano da `ST_AsMVT` con le colonne che la SPA legge.
- [ ] **Step 4:** test, ruff, mypy; commit.

**Finito quando** il rapporto elenca byte e numero di tile per vista.

### Task 4: il trasporto statico della SPA

**Files:** Create `frontend/src/lib/demo.ts`, `frontend/src/lib/demo-fetch.ts`; Modify `frontend/src/lib/api-client.ts` (solo `defaultApiClient`), `frontend/src/lib/env.ts`; Test `frontend/src/__tests__/demo-fetch.test.ts`

**Regole coinvolte:** `.claude/rules/frontend.md`; le chiamate passano da `ApiClient`.

**Interfaces — Produces:**
- `config.demo: boolean` da `VITE_DEMO`
- `demo.ts`: `baseDati(): string` (assoluta, da `import.meta.env.BASE_URL` + `data/`), `caricaManifest(): Promise<ManifestDemo>`, `useManifest(): ManifestDemo | null`, `nomeFile(richiesta: string): string`, `LINK_INSTALLA`, `LINK_CLAUDE`
- `demo-fetch.ts`: `creaFetchDemo(base: string, scarica?: typeof fetch): typeof fetch`

- [ ] **Step 1: test che falliscono**

```ts
it("usa gli stessi nomi dell'esportatore", () => {
  for (const [richiesta, file] of Object.entries(casi)) expect(nomeFile(richiesta)).toBe(file);
});
it("tronca la classifica al limite chiesto", …);          // limit=30 su una lista di 200 → 30 righe
it("cerca un comune senza accenti di maiuscole e per codice", …); // "bari" e "072006"
it("scarica una volta sola il blocco di due celle vicine", …);
it("un dato che la demo non ha risponde 404", …);
it("una scrittura risponde 501 e non tocca la rete", …);
it("un file che manca o non è JSON diventa un errore, mai un elenco vuoto", …);
```

- [ ] **Step 2:** `npx vitest run src/__tests__/demo-fetch.test.ts` → falliscono.
- [ ] **Step 3:** implementare. `/api/comuni` si risolve dalla classifica esportata, o dall'indice più i file dei comuni quando c'è `q` (stessa regola del server: nome contenuto, senza distinguere maiuscole, oppure codice ISTAT uguale). `/api/comuni/boundaries` si compone dai file dei comuni. Una cella ridotta risponde 404 alle richieste che non ha.
- [ ] **Step 4:** `defaultApiClient` usa `creaFetchDemo` quando `config.demo`; senza `VITE_DEMO` nulla cambia. Test, eslint, tsc; commit.

**Finito quando** la suite della SPA passa sia senza sia con `VITE_DEMO=1` nei test del compito.

### Task 5: le mappe sulle tile statiche

**Files:** Modify `frontend/src/lib/risk-tiles.ts`, `lib/overlays.ts`, `lib/rilievo.ts`, `components/RiskMap.tsx`, `CompareMaps.tsx`, `DivergenceMap.tsx`, `lab/LabMaturityMap.tsx`; Test `frontend/src/__tests__/demo-tiles.test.ts`

**Interfaces — Produces:** `urlTile(tileserv: string, layer: string, query?: string): string`, unico punto che costruisce gli indirizzi; in demo restituisce `pmtiles://<baseDati>tiles/<nome>.pmtiles/{z}/{x}/{y}`. `assicuraPmtiles(): void`, spostata da `RiskMap` a `lib/pmtiles.ts`.

- [ ] **Step 1: test che falliscono**

```ts
it("fuori dalla demo l'indirizzo non cambia", …);  // uguale alla stringa di oggi, carattere per carattere
it("in demo ogni vista punta al suo archivio", …); // flood +24 → celle_flood_24; multi 0 → celle_multi_0
it("in demo la sorgente non chiede zoom oltre l'archivio", …); // maxzoom 10
it("in demo le ore passate non si offrono", …);
it("in demo un livello assente è spento con il motivo", …);
```

- [ ] **Step 2–3:** vederli fallire, implementare. Zoom minimo delle celle 7 per tutti in demo. `setTiles` in `RiskMap` usa `urlTile`: il cambio di scadenza resta com'è. In demo `trovaRilievo` non fa richieste.
- [ ] **Step 4:** test, eslint, tsc, build; commit.

**Finito quando** nessun file fuori da `risk-tiles.ts` compone un indirizzo di pg_tileserv (verificato con `code-searcher`).

### Task 6: fascia, pagine descritte, freschezza

**Files:** Create `frontend/src/components/FasciaDemo.tsx`, `SoloInstallata.tsx`; Modify `App.tsx`, `HomePage.tsx` (piè di pagina), `FreshnessBadge.tsx`, `CellPopup.tsx`, `RegioniPage.tsx`, `WorkspacePage.tsx`, `OsservatorioPage.tsx`, `index.html` e i componenti di installazione, sensori, contributi, Telegram, consumi AI; Test `frontend/src/__tests__/demo-pagine.test.tsx`

**Interfaces**
- Consumes: `useManifest`, `LINK_INSTALLA`, `LINK_CLAUDE`, `config.demo`.
- Produces: `<SoloInstallata titolo descrizione />`, `eVecchia(istantanea: string, adesso: number): boolean`

Testi fissati (IT / EN):
- «Demo, dati del {data e ora}, non è un'allerta ufficiale» / «Demo, data from {date and time}, not an official warning»
- «Questa fotografia ha più di 24 ore: la situazione può essere cambiata» / «This snapshot is over 24 hours old: the situation may have changed»
- «Dati della demo non disponibili» / «Demo data not available»
- «Installa Limen» / «Install Limen»; «Parla con Limen da Claude» / «Talk to Limen from Claude»

- [ ] **Step 1: test che falliscono**

```tsx
it("la fascia mostra la data dell'istantanea e i due link", …);
it("a 24 ore e un minuto dice che è vecchia, anche senza ricaricare", …); // orologio finto
it("senza manifest dice che i dati non ci sono e non inventa una data", …);
it("in demo l'intestazione non scrive mai LIVE", …);
it("le pagine con un server si descrivono e portano a Installa Limen", …); // installazione, sensori, contributi, PDF, Telegram
it("la scheda ridotta dice cosa manca; la non misurata resta grigia", …);
it("le attribuzioni ci sono nella mappa, nelle regioni e nella scheda", …);
it("fuori dalla demo la fascia non c'è", …);
```

- [ ] **Step 2–3:** vederli fallire, implementare. La fascia è fissa, visibile su mobile, con `role="status"`. In demo si fermano i `setInterval` di aggiornamento. I percorsi `/logo.png` diventano relativi a `BASE_URL`.
- [ ] **Step 4:** test, eslint, tsc, build con `--base=/demo/`; commit.

**Finito quando** ogni rotta di `navigation.ts` si apre in demo senza errori in console.

### Task 7: le guide su GitHub

**Files:** Modify `README.md` (dopo «Installing on a server»: «Installing on a Mac with an external disk»), `docs/book/10-partecipare.md` (link alla guida MCP; il link alla demo si aggiunge solo a demo pubblicata); Create `docs/claude-mcp.md`

Il README è in inglese e resta in inglese; la guida nuova è in italiano. Il percorso Mac documenta solo comandi provati: ciò che la fase 0 non ha ancora misurato si scrive come tale.

- [ ] **Step 1:** scrivere la guida MCP: cosa serve; collegamento da Claude Code e da Claude Desktop al server locale (`limen mcp-serve` via stdio, oppure `http://127.0.0.1:8766/mcp` con `LIMEN_AGENTI=1`); strumenti in sola lettura; strumenti protetti da `MCP_ADMIN_TOKEN`, spenti se manca; tre domande di esempio; come si legge «non misurato»; «non è un'allerta ufficiale». La sintassi di Claude si controlla sulla documentazione ufficiale, non a memoria.
- [ ] **Step 2:** provare davvero il collegamento stdio e una lettura.
- [ ] **Step 3:** `uv run python scripts/check_doc_links.py` → 0 link rotti; `uv run --group docs zensical build --strict --clean`; commit.

**Finito quando** i due link della fascia portano a sezioni che esistono.

### Task 8: un'unica Action

**Files:** Create `scripts/verifica_demo.py` (solo libreria standard), `scripts/pubblica_demo.sh`; Modify `.github/workflows/docs.yml`; Test `tests/unit/test_verifica_demo.py`

**Interfaces — Produces:** `verifica(archivio: Path, destinazione: Path, *, tetto_mb: int, adesso: datetime) -> list[str]`, solleva `PacchettoNonValidoError`.

- [ ] **Step 1: test che falliscono**

```python
def test_un_pacchetto_buono_passa(...): ...
@pytest.mark.parametrize("guasto", ["manifest_assente", "sha_diverso", "file_in_piu", "file_mancante",
    "oltre_il_tetto", "data_futura", "formato_2", "percorso_con_punti_punti", "link_simbolico"])
def test_un_pacchetto_guasto_ferma_la_pubblicazione(guasto): ...
def test_una_fotografia_vecchia_avvisa_ma_passa(): ...   # la fascia lo dice già; il libro deve poter uscire
```

- [ ] **Step 2–3:** vederli fallire, implementare. Il tetto vale sull'archivio **e** sul contenuto estratto, controllato prima di estrarre.
- [ ] **Step 4:** `docs.yml`. Job `build`: libro in `site/`; poi `gh release download demo-data`. Se la Release non esiste, avviso e solo libro. Se esiste: `verifica_demo.py`, `npm ci`, build con `VITE_DEMO=1` e `--base=/demo/`, copia in `site/demo/`. Controllo finale: `site/index.html` c'è sempre. Su una PR si costruisce la demo con il pacchetto di prova dei test, senza pubblicare. `paths` si estende a `frontend/**` e ai due script. Permessi invariati: `contents: read`, `pages: write` solo nel deploy.
- [ ] **Step 5:** `pubblica_demo.sh DIR`: verifica in locale, crea l'archivio, mostra data, peso e regioni, chiede conferma, poi `gh release upload demo-data … --clobber` e `gh workflow run docs.yml --ref main`. Con `--prova` si ferma prima di `gh`.
- [ ] **Step 6:** test, `bash -n`, build del libro; commit.

**Finito quando** la PR mostra l'Action verde con libro e demo di prova nello stesso artefatto.

### Task 9: prova completa e PR

- [ ] **Step 1:** esportare Puglia e Basilicata in una cartella su CrucialHD; annotare peso per cartella, durata e memoria.
- [ ] **Step 2:** costruire la demo, servirla sotto `/demo/` con un server che accetta le richieste `Range`, aprire tutte le rotte con `frontend/e2e/verifica-ui.mjs` (`LIMEN_UI_BASE`). Nessuna richiesta deve andare a `localhost:8080` o a pg_tileserv; confrontare mappa, regioni e tre schede con l'originale.
- [ ] **Step 3:** gate completo con `gate-runner`: `make check` e SPA. Poi `invariant-reviewer` sul ramo; correggere i rilievi.
- [ ] **Step 4:** aprire la PR con i numeri misurati. **Fermarsi.**
- [ ] **Step 5, dopo il merge e un sì esplicito:** esportare l'Italia, misurare, confermare il tetto, creare la Release e avviare l'Action. Controllare che la demo mostri la data nuova e che il libro sia identico a prima.

**Finito quando** la demo è online con dati veri, sotto il tetto, e il libro è intatto.

## Cosa dipende dalla fase 0

I compiti 1–8 non hanno bisogno del database: usano una regione piccola nei container di prova. I passi 1 e 2 del compito 9 richiedono dati veri, quindi un database ripristinato o ricostruito.

## Fuori da questa fase

Ore passate, PDF, aggiornamento automatico (fase 2), quota di eventi previsti accanto alla quota di comuni in allerta (fase 4: finché manca la nuova misura, la demo mostra gli obiettivi del laboratorio come l'originale), cambio dell'host di riferimento in `CLAUDE.md` (fase 3).

## Rischi

- **Peso.** Con il meteo spento o molta pioggia le celle complete possono essere centomila. L'esportazione si ferma e lo dice; se succede, decide l'utente cosa ridurre.
- **PR #1076.** Tocca `zensical.toml` e il libro: conviene unirla prima del compito 7.
- **Un test rosso su Apple Silicon.** `test_il_raster_corine_dallo_shapefile` fallisce su questo Mac e passa in CI su x86. Finché non si decide come trattarlo, `make check` qui non può essere tutto verde.
