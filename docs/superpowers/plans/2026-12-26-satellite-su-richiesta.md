# TerraMind specializzato, avviato dall'AI esterna con il report

> Piano approvato il 26/12/2026. Prima la misura, poi il collegamento, che parte solo con un GO.

**Obiettivo.** Quando l'AI esterna (Claude) chiede il report, può far partire via MCP l'analisi
satellitare di un evento: dove c'è acqua, dove è bruciato. Il risultato entra nel report come
osservazione, con data dell'immagine e limiti.

**Decisioni dell'utente, 26/12/2026.** I testi li scrive l'AI esterna e li invia al server MCP:
nessun modello di testo sul Mac. I modelli usati devono essere specifici per il monitoraggio del
territorio. TerraMind si avvia su richiesta dell'AI esterna.

**Cosa non cambia.** Punteggi, classi, soglie e allerte. Guarda un evento **già avvenuto**: non prevede.

## I modelli

| | Alluvioni | Incendi |
|---|---|---|
| Modello | `ibm-esa-geospatial/TerraMind-base-Flood` | `ibm-esa-geospatial/TerraMind-base-Fire` |
| Peso, licenza | 0,67 GB, Apache-2.0 | 0,67 GB, Apache-2.0 |
| Ingressi | Sentinel-2, Sentinel-1 RTC, altimetria, 4 date | gli stessi |
| Dati di prova | ImpactMesh-Flood `test`, circa 8,5 GB, CC BY 4.0 | ImpactMesh-Fire `test`, circa 8,2 GB, CC BY 4.0 |

Per le frane non c'è un modello equivalente fra quelli trovati: restano fuori.

## Perché non si provano sui nostri casi italiani

Il modello delle alluvioni è stato costruito con EMSR664, 705, 762, 795, 855 (addestramento) e 843
(convalida): sono sei delle nostre otto attivazioni. Mancano solo EMSR659 e EMSR800, troppo poche per
un verdetto.

**Corretto prima di calcolare qualsiasi punteggio.** Gli elenchi di prova oggi pubblicati
(`test_holdout`) sono stati rifatti nell'estate 2026, dopo i pesi del 20/11/2025: 5 delle 12
alluvioni e molti incendi erano fra i dati con cui i pesi sono stati costruiti. Si usano quindi gli
elenchi `train` e `val` pubblicati **insieme ai pesi**, e un evento vale solo se non c'è in nessuno
dei due: 17 alluvioni (838 ritagli) e 21 incendi (816 ritagli). Il protocollo è in `copernicus-ems`,
`docs/terramind-impactmesh-protocol.md`.

## Parte A · Misura (senza toccare Limen)

Codice in `copernicus-ems`, `benchmarks/`, come la prova di oggi. Pesi e dati su CrucialHD.

1. Protocollo scritto e salvato in git **prima** dei punteggi.
2. Prova tecnica: 16 ritagli, al massimo 15 minuti e 8 GiB. Se non ci sta, ci si ferma.
3. Confronto sugli stessi pixel con la regola semplice: per l'acqua la soglia radar prima/dopo, per
   il bruciato la differenza dell'indice NBR. Le soglie della regola si scelgono sugli eventi di `test`
   che il modello ha già visto, mai su quelli del verdetto.
4. Tre situazioni:
   - **principale**: senza l'immagine successiva all'evento, che quando si chiede il report di solito
     non esiste ancora (al suo posto si ripete quella dell'evento);
   - solo radar, senza Sentinel-2, come sotto le nubi;
   - tutte e quattro le date, solo come riferimento.

**GO, per ogni pericolo da solo**, nella situazione principale e solo se valgono tutte:

- CSI almeno 0,05 sopra la regola semplice;
- FAR non più alto;
- CSI migliore in almeno metà degli eventi;
- le prime due valgono anche senza l'evento più grande.

Meno di 5 eventi misurabili: INCONCLUSIVE. Se con il solo radar non batte la regola, sotto le nubi il
collegamento userà la regola semplice. I minimi non si abbassano dopo aver visto i numeri.

## Parte B · Collegamento (solo con un GO, con una specifica da approvare)

```
AI esterna ── chiede il report ──> MCP limen-ops
      │                               │ tool_satellite_start (token)
      │                               v
      │                 processo separato con TerraMind
      │                 immagini Copernicus -> mappa -> file
      └── legge tool_satellite_status <┘ e scrive il report
```

- **Processo separato**, con il suo ambiente Python. `core`, `api` e `mcp` restano senza modelli.
- `tool_satellite_start` avvia un lavoro: chiede `MCP_ADMIN_TOKEN` ed è spento se manca.
  `tool_satellite_status` legge soltanto. Un lavoro alla volta, con limiti di area, tempo e quota.
- L'esito dice sempre una di tre cose: osservato, con km² e data dell'immagine; **non osservato**
  (nubi, nessun passaggio); non eseguito. Le ultime due non diventano mai «nessun danno».
- Il risultato non entra nel catalogo degli eventi veri: un modello non scrive la verità con cui si
  misura Limen.
- Le skill `limen-refresh` e `limen-fact-check` dicono all'AI esterna quando avviarlo.
- Serve un account gratuito Copernicus Data Space: il file delle credenziali indicato nel `.env` oggi
  manca o è vuoto. **Non serve per la parte A.** Quota mensile gratuita, con il tetto già presente in Limen.

## Testi delle regioni (#1050)

Il candidato si chiude senza misura, per decisione: li scrive l'AI esterna via MCP. Si aggiornano la
#1050 e l'ADR in `docs/architecture.md`, che lo elencano ancora fra i compiti candidati.

## Limiti

- I dati di prova sono mondiali: un GO non dimostra la stessa qualità in Italia. Il risultato sugli
  eventi italiani già visti dal modello, se riportato, è segnato come non valido per il verdetto.
- L'immagine arriva quando passa il satellite, spesso giorni dopo: l'acqua può essersi già ritirata.

## Esito della parte A, 26/12/2026

| | Esito | CSI modello | CSI regola migliore | Falsi allarmi |
|---|---|---|---|---|
| Alluvioni, 17 eventi | **GO** | 0,632 | 0,417 | 23 % contro 44 % |
| Incendi, 21 eventi | **GO** con Sentinel-2 | 0,843 | 0,673 | 14 % contro 29 % |

- **Alluvioni sotto le nubi:** il solo radar basta (0,666).
- **Incendi sotto le nubi:** il modello trova il 4 % del bruciato e la regola radar sbaglia l'80 % di
  ciò che segna. La parte B risponde «non osservato», e non usa la regola semplice come previsto sopra.
- **Alluvioni piccole:** sotto 3 km² spesso sfuggono. Una mappa vuota non prova che non ci sia stata acqua.
- L'acqua permanente va tolta con una mappa a parte: il modello non la distingue dalla piena.

Il documento completo è in `copernicus-ems`, `docs/terramind-impactmesh-results.md`. La parte B
aspetta una specifica approvata.
