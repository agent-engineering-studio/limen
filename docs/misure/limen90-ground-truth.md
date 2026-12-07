# Limen 90 · Ground Truth indipendente (#825)

Stato al 5 dicembre 2026. Parte dell'epica #345. Il catalogo è in sola lettura:
nessuna tabella nuova, nessun cambio di punteggio o di soglia.

## Cosa c'è

`limen catalogo-verita` mette insieme le fonti degli eventi veri già nel
database e ne fa un catalogo versionato:

1. ogni segnalazione va nel **comune ISTAT** che la contiene. Per i poligoni
   (aree allagate, aree bruciate) si usa un punto interno. Il comune non si
   prende mai dal nome scritto nella fonte, che compare in 28 grafie diverse
   (per esempio «Lombardy» e «Lombardia»);
2. segnalazioni dello stesso pericolo nello stesso comune entro 24 h sono **un
   evento solo**; resta la più precisa e si ricordano tutte le fonti fuse;
3. gli eventi di una regione separati da meno di 48 h formano un **episodio**,
   cioè una perturbazione. Gli intervalli di confidenza si contano su questa
   unità;
4. ogni episodio va **tutto intero** in calibrazione, in prova o in esercizio,
   secondo i periodi fissati oggi in `config/catalogo_verita.yaml`; quello a
   cavallo di due periodi è escluso;
5. escono il CSV, il manifest con l'impronta SHA-256 e il report.

Riproduzione:

```bash
uv run limen catalogo-verita        # LIMEN_REPORTS_DIR per la cartella
```

Due esecuzioni sulle stesse righe danno la stessa impronta (verificato:
`263731114d70…` due volte). Report, provenienza e manifest di questa esecuzione:
[`catalogo_verita_2026-12-05.md`](catalogo_verita_2026-12-05.md),
[`catalogo_verita_263731114d70.manifest.json`](catalogo_verita_263731114d70.manifest.json).

## I numeri

| | Frane | Alluvioni | Incendi |
|---|---|---|---|
| segnalazioni | 19.067 | 363 | 35.670 |
| eventi (comune-evento) | 13.861 | 363 | 27.662 |
| doppioni tolti | 5.206 | 0 | 8.008 |
| eventi visti da più fonti | 160 | 0 | 0 |
| episodi in calibrazione | 4.519 | 4 | 959 |
| episodi in prova | 1.788 | 11 | 291 |
| episodi in esercizio (2026) | 30 | 15 | 6 |
| precisione su un 90 % colto, in prova | ±1,4 punti | ±18,4 punti | ±3,5 punti |
| regioni con almeno un evento | 20 | 14 | 11 |

La precisione è la mezza ampiezza dell'intervallo di Wilson al 95 %, contata
sugli episodi. Il catalogo lascia fuori 157 righe che non cadono in nessun
comune (mare, estero o coordinate sbagliate): 108 frane, 24 poligoni EMS e
25 incendi.

## Cosa dicono

- **Frane: abbastanza per un confronto serio.** 1.788 episodi in prova, in
  tutte le 20 regioni e in tutte le stagioni. Le fonti si sovrappongono poco:
  solo 160 eventi stanno in più di un catalogo. FraneItalia ed e-ITALICA
  sono quindi complementari, e sommarle senza togliere i doppioni contava
  5.206 eventi in più.
  **Limite:** FraneItalia finisce nel 2024 e il 2025 è vuoto; la cronaca
  copre solo dal novembre 2026.
- **Incendi: quasi, ma da tre regioni sole.** 291 episodi in prova. L'81 %
  degli eventi viene dalla Sardegna, il resto da Basilicata ed
  Emilia-Romagna, perché sono le sole regioni con un catasto caricato.
  **Limiti:**
  - i perimetri EFFIS, che coprono tutta Italia, qui non entravano. Questa
    frase diceva che non sono salvati nel database: è sbagliata, stanno in
    `fire_perimeters`. Entrano dal 7/12 (sotto);
  - d'estate in Sardegna c'è un incendio quasi ogni giorno, e la regola delle
    48 h fa di molte settimane un solo episodio. Il conto è prudente: tende a
    sottostimare gli episodi.
- **Alluvioni: non bastano.** Ci sono 12 attivazioni Copernicus EMS e 33
  eventi di cronaca. In prova restano 11 episodi: un «90 %» si misurerebbe
  a ±18 punti. Le attivazioni EMS sono solo quelle chieste per gli eventi
  grandi, quindi i comuni allagati da piogge locali mancano per costruzione.

## Indipendenza e licenze

Nessuna fonte è stata scelta guardando le previsioni di Limen. Le licenze sono
quelle già registrate negli import (`ingest_*`, `dati.yaml`) e riportate nel
report: CC BY 4.0 per FraneItalia, e-ITALICA e i due rilievi; Copernicus ad
accesso libero per EMS; IODL 2.0 e CC BY 4.0 per i catasti.

Due cautele:

- FraneItalia, e-ITALICA e la cronaca nascono **tutte** dalla stampa. Sono
  indipendenti da Limen, non dall'attenzione dei giornali: le frane che non
  fanno notizia (in montagna, di notte, senza danni) sono sottorappresentate
  in tutte e tre allo stesso modo.
- La #825 chiede di campionare la cronaca anche fuori dalle aree segnalate.
  `raccolta-eventi` non è ancora stata misurata da questo punto di vista: qui
  non si afferma che lo faccia.

## Proposta di decisione (la decide una persona)

| Pericolo | Proposta | Perché |
|---|---|---|
| Frane | **GO** come verità del benchmark (#826) | provenienza verificabile, periodi congelati, doppioni tolti, 1.788 episodi in prova |
| Incendi | ~~GO con riserva~~ → **GO**, con la riserva sugli anni 2021-2023 (aggiornamento del 7/12) | 842 episodi in prova in tutte le 20 regioni; sui soli 2024-2025, fuori dalla taratura, 289 |
| Alluvioni | **NO-GO** | 11 episodi in prova: nessun confronto a ±5 punti è possibile |

## Cosa manca, in ordine

1. ~~Salvare i perimetri EFFIS come fonte del catalogo, per avere gli incendi
   su tutta Italia.~~ Fatto il 7/12 (sotto).
2. Per le alluvioni, fonti oltre EMS: inventari regionali degli allagamenti
   e cronaca storica. Ognuna va prima trovata e se ne verifica la licenza;
   qui non se ne cita nessuna che non sia stata controllata.
3. Coprire il 2025 per le frane (cronaca o inventari regionali).
4. Misurare la copertura geografica di `raccolta-eventi` rispetto alle aree
   in allerta.
5. Mettere `catalogo-verita` nel programma del laboratorio (#834), così che
   giri da solo e il benchmark (#826) citi l'impronta del catalogo su cui ha
   misurato.

## Aggiornamento del 7 dicembre 2026: i perimetri EFFIS

I perimetri EFFIS erano già nel database (`fire_perimeters`, 4.104 perimetri
dello strato `nrt.ba.poly` dal novembre 2020, 569 di `ms:modis.ba.poly` dal
settembre 2026). Ora il catalogo li legge come fonte `effis`. Le regole sono:

- **solo lo strato `nrt.ba.poly`**: `ms:modis.ba.poly` mappa gli stessi
  incendi con un sensore più grossolano, e li conterebbe due volte con una
  data spostata;
- **la data è quella d'inizio dell'incendio** (`fire_date`), a mezzogiorno
  UTC, con precisione T3, come i catasti;
- **il comune è quello del punto interno del perimetro**, come per i catasti.
  Un incendio grande a cavallo di due comuni conta in uno solo.

Report, provenienza e manifest:
[`catalogo_verita_2026-12-07.md`](catalogo_verita_2026-12-07.md),
[`catalogo_verita_ffcafc325055.manifest.json`](catalogo_verita_ffcafc325055.manifest.json).
Due esecuzioni danno la stessa impronta, `ffcafc325055…`.

### Gli incendi, prima e dopo

| | 5/12 (senza EFFIS) | 7/12 (con EFFIS) |
|---|---|---|
| eventi | 27.662 | 31.370 |
| doppioni tolti | 8.008 | 8.382 |
| eventi confermati da più fonti | — | 133 (EFFIS e un'altra fonte) |
| regioni con eventi in prova | 4 | **20** |
| episodi in prova | 291 | **842** |
| precisione su un 90 % colto, in prova | ±3,5 punti | ±2,0 punti |

Gli episodi in prova per regione, prima → dopo:

| Regione | Episodi in prova |
|---|---|
| Sardegna | 66 → 66 |
| Sicilia | 0 → 128 |
| Basilicata | 110 → 113 |
| Emilia-Romagna | 104 → 109 |
| Calabria | 0 → 93 |
| Puglia | 3 → 88 |
| Lazio | 0 → 53 |
| Campania | 0 → 41 |
| Molise | 0 → 28 |
| Lombardia | 0 → 25 |
| le altre dieci regioni | da 2 a 20 ciascuna |

### La riserva: EFFIS 2021-2023 è servito a tarare il motore

La tabella `fuel` di `wildfire.yaml` (wildfire-v1.1.0, #295) è stimata sui
perimetri EFFIS del 2021-2023, che stanno dentro il periodo di prova degli
incendi (2021-2025). Su quegli anni un confronto con EFFIS **non è fuori
campione** per il V1. Il catalogo lo dichiara in un campo nuovo della fonte,
`usata_per_tarare`, che il report mostra nella tabella delle fonti.

| Anni in prova | Episodi | Eventi con EFFIS fra le fonti | Fuori campione per il V1 |
|---|---|---|---|
| 2021-2023 | 553 | 1.724 | no, per gli eventi visti da EFFIS |
| 2024-2025 | 289 | 893 | sì |

I periodi **non si spostano** (sono congelati dal 5/12). Il benchmark degli
incendi (#826) deve riportare a parte il sottoinsieme 2024-2025, che da solo
quasi raggiunge l'obiettivo dei 300 episodi.

### Che cosa cambia nella proposta

- **Incendi: GO.** La copertura non è più di tre regioni. La riserva diventa
  quella sugli anni della taratura, che si gestisce riportando a parte il
  2024-2025.
- **Restano due limiti:**
  - EFFIS vede gli incendi da circa 30 ha in su, mentre i catasti vedono
    anche quelli piccoli. Dove c'è solo EFFIS, il catalogo sottostima gli
    incendi piccoli: un tasso di falsi allarmi misurato lì va letto come un
    tetto, non come un valore;
  - la regola delle 48 h per gli episodi resta prudente d'estate (vedi
    sopra).
- **Frane e alluvioni:** nessun cambio. Questa esecuzione dà 13.863 eventi di
  frana, due in più del 5/12, venuti dalla cronaca.
