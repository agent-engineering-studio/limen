# Sensitive buildings next to the scores: implementation plan

**Goal:** the comune detail says how many schools, hospitals and fire stations stand in high-class cells.

**Architecture:** the OSM extract gives one GeoPackage with two layers (`aree`, `punti`); the bootstrap
loads it into `osm_edifici`; one endpoint reads it next to `latest_risk`; the SPA does the counting.

**Spec:** `docs/superpowers/specs/2026-12-27-sensitive-buildings-design.md`

## Contract: `GET /api/comune/{istat}/edifici-sensibili`

```json
{"disponibile": true, "caricato": "2026-12-27T18:00:00Z",
 "licenza": "ODbL", "attribuzione": "© OpenStreetMap contributors",
 "edifici": [{"tipo": "school", "nome": "Scuola Rossi", "lon": 16.5, "lat": 41.1, "cell_id": "it-puglia|1|2"}],
 "classi": [{"cell_id": "it-puglia|1|2", "hazard": "landslide", "level": "High", "measured": true}]}
```

- Not loaded: `disponibile` false, `caricato` null, both lists null.
- `cell_id` is null outside every cell. A cell with no `classi` row for a hazard is not measured.

## Tasks

- [x] **1. Extraction.** `fetch_static.py`, `scripts/osm_data.sh`: `osm_edifici.gpkg`, written to a
  `.part` file and renamed. Test: `test_fetch_static.py`. Covers: FR-001
- [x] **2. Table and load.** Migration `141_osm_edifici.sql`, `integrations/osm/edifici.py`, called by
  `bootstrap_static.py`. The table carries `dataset_version_id`, and the skip compares that and not only
  the registry: after a restore the registry is full and the table empty. Test:
  `test_osm_edifici.py` (integration). Covers: FR-002, FR-003, FR-004, FR-005, SC-005
- [x] **3. Catalogue and configuration.** `dati.yaml`, `dati_download.py`, `load_static_data.sh`,
  `env/static-data.env.example`, backup schema-only list. Covers: FR-006
- [x] **4. Reading.** `data/repos/edifici_repo.py`, schemas, route, `demo_export.yaml` (`fuori`). Tests:
  unit for the route, integration for the query. Covers: FR-007, FR-008, FR-009
- [x] **5. SPA.** `EdificiSensibili.tsx` in the comune detail, client, types, `fonti.ts`. Test:
  `EdificiSensibili.test.tsx`. Covers: FR-010, FR-011, FR-012, FR-013, FR-014
- [x] **6. Scores untouched.** Integration test: same score, table empty and full. Covers: FR-015, SC-003
- [x] **7. Real data.** Load the Italian extract in a throwaway database, compare counts and time the
  query. Covers: SC-001, SC-002, SC-004
