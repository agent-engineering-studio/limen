# 15. GeoIntelligence e osservazione della Terra

!!! abstract "In breve"
    Questo capitolo approfondisce i fondamenti scientifici e architetturali del programma Limen 90. Distingue teoria, risultati storici e ipotesi da verificare. Revisione editoriale: 5 dicembre 2026; non è una nuova misura del sistema.

## Rappresentare il territorio

Un raster assegna valori a pixel; un vettore rappresenta punti, linee e poligoni. Un sistema di riferimento delle coordinate (CRS) definisce come le posizioni sono espresse. Latitudine e longitudine in gradi non sono metri: per aree e distanze servono un metodo geodetico o una proiezione appropriata. Il [capitolo 3](03-i-dati.md) descrive le fonti effettive di Limen.

La griglia di un chilometro aggrega dati più fini. Una media di pendenza non conserva necessariamente il versante più ripido; una classe di copertura del suolo non si interpola come una temperatura. Si dichiarano operatore di aggregazione, risoluzione originale, copertura e nodata. Il ricampionamento non crea nuove informazioni.

## Dalla quota ai predittori

Un DEM rappresenta elevazione. Pendenza, direzione di flusso e area contribuente dipendono dalla griglia e dall'algoritmo di drenaggio. TWI = ln(a/tan β), con area contribuente specifica a e pendenza β, è un indice topografico idealizzato della tendenza all'accumulo di umidità; le pendenze quasi nulle richiedono trattamento esplicito. HAND misura la differenza di quota rispetto al drenaggio associato. Entrambi sono predittori, non osservazioni dirette dello stato idrico.

## Satelliti ottici e radar

Sentinel-2 misura radiazione riflessa in diverse bande, utile per vegetazione e copertura del suolo; le nubi limitano l'osservazione. Sentinel-1 usa radar ad apertura sintetica (SAR), sensibile a geometria, rugosità e umidità. L'acqua liscia può apparire scura, ma ombre radar e superfici urbane complicano la segmentazione. Non ogni pixel scuro è acqua.

L'interferometria SAR misura cambiamenti di fase fra acquisizioni e può stimare spostamenti lungo la linea di vista, con limiti di coerenza, geometria e atmosfera. EGMS fornisce prodotti di movimento del terreno: una velocità misurata sull'intero periodo non è una feature disponibile a ogni data passata. L'esperimento as-of di limen-core#42 rimane una validazione separata.

## Foundation model

TerraMind e modelli analoghi possono riusare rappresentazioni preaddestrate di osservazioni terrestri. La #830 e copernicus-ems#32 studiano il riconoscimento delle superfici allagate a partire da chip Sentinel-1. Segmentazione post-evento e previsione futura sono compiti distinti. Si confrontano soglie semplici, encoder congelato e fine-tuning, separando gli eventi nel test e controllando licenze e costi.

??? note "Per chi sviluppa"
    Usare PostGIS e strumenti raster già adottati. Validare CRS, bbox, asse delle coordinate, nodata, sentinel, aggregazione categoriale e temporale. Non introdurre un graph database solo per rappresentare un reticolo.

## Gap e come chiuderli
- Catalogo dei sentinel e riproducibilità: imageserver-export#3/#5.
- Suscettibilità e bias IFFI: #815/#824.
- Segmentazione indipendente: #830.
- Grafi idrologici: #831.

## Per approfondire
- [Copernicus Sentinel missions](https://sentinels.copernicus.eu/).
- [EGMS](https://egms.land.copernicus.eu/).
- [PostGIS documentation](https://postgis.net/documentation/).
- [Capitolo 3](03-i-dati.md).
