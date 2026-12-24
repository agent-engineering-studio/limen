// Il protocollo `pmtiles://` di MapLibre: PAI, IFFI, rilievo e, in demo, tutte
// le tile. Un archivio mancante è un errore della sorgente; una tile che
// l'archivio non ha è una tile vuota.

import * as maplibregl from "maplibre-gl";
import { Protocol } from "pmtiles";

// `addProtocol` una volta sola: la seconda lancerebbe.
let registrato = false;

export function assicuraPmtiles(): void {
  if (registrato) return;
  // `metadata`: la TileJSON porta l'attribuzione scritta nell'archivio, che
  // per il DEM la imposta `limen dem-tiles`. Un'attribuzione scritta nella
  // sorgente (PAI, IFFI) vince comunque su quella della TileJSON.
  const protocol = new Protocol({ metadata: true });
  maplibregl.addProtocol("pmtiles", protocol.tile);
  registrato = true;
}
