# Satellite images before and after an event: implementation plan

**Goal:** Claude asks for the Sentinel images of an area around an event; the map and the public site show them.

**Architecture:** a pure module decides area, passes and requests; a command does the network, the
budget and the saving through `ObjectStore`; the API and the snapshot only read. No table, no migration.

**Spec:** `docs/superpowers/specs/2026-12-27-satellite-on-request-design.md`, part A. Parts B and C get
their own plans.

## Global constraints

- Images change no score, class or alert. No credential or instance id reaches the browser.
- One monthly cap, `COPERNICUS__CDSE_PU_MENSILI`, shared with `limen ems-sentinel1`.
- Numbers live in `src/limen/config/satellite_images.yaml`.
- Outbound HTTP goes through `fetch_with_retry` (the library's `send=` hook).

## Contract: `GET /api/satellite/images`

```json
{"available": true,
 "sets": [{
  "id": "20261225-012120-wildfire", "istat_code": "012120", "name": "Sangiano",
  "aoi_id": "it-lombardia", "hazard": "wildfire",
  "event_at": "2026-12-25T12:00:00Z", "created_at": "2026-12-27T16:00:00Z",
  "bounds": [8.5, 45.78, 8.76, 45.96],
  "attribution": "Contains modified Copernicus Sentinel data 2026",
  "images": [
   {"kind": "optical", "moment": "before", "file": "optical_before_20261222T102000.webp", "satellite": "Sentinel-2A",
    "acquired_at": "2026-12-22T10:20:00Z", "cloud_pct": 3.1, "hours_from_event": -73.7, "relative_orbit": 65,
    "missing_reason": null},
   {"kind": "optical", "moment": "after", "file": null, "satellite": null, "acquired_at": null,
    "cloud_pct": null, "hours_from_event": null, "relative_orbit": null, "missing_reason": "not_yet"}]}]}
```

- `images` always has four entries, in the order optical before, optical after, radar before, radar after.
- `kind`: `optical` | `radar`. `moment`: `before` | `after`. `cloud_pct` is `null` for radar.
- `missing_reason`: `null` when `file` is set, else `cloudy` | `no_pass` | `not_yet` | `failed`.
- `available: false` means the archive could not be read: never shown as "no images".
- `bounds`: west, south, east, north in degrees. The image is a Web Mercator rectangle on them.
- Image: `GET /api/satellite/images/{id}/{file}`, `image/webp`, RGBA. In the snapshot:
  `data/satellite/{id}/{file}`, and the list is `data/api/satellite_images.json`.

## Tasks

- [x] **1. Decisions** — `src/limen/core/satellite_images.py`, `config/satellite_images.yaml`,
  `tests/unit/test_satellite_images.py`. Area (Web Mercator, 20 km on the ground), choice of the pass
  (coverage, cloud over the area, same radar orbit), requests, units, manifest, reasons for absence.
  Covers: FR-022, FR-023, FR-024.
- [x] **2. Command** — `src/limen/cli/satellite_images.py`, `integrations/copernicus/cdse_budget.py`
  (shared ledger, used by `ems_sentinel1.py` too), `data/satellite_images.py` (saving, listing,
  retention). An image already saved for the same pass is not asked again. Covers: FR-008, FR-021, FR-028.
- [x] **3. API and MCP** — `api/endpoints/satellite.py`; `tool_satellite_images_start` (admin) and
  `tool_satellite_images_status` (read-only); `mcp/lavori.py`; compose: `mcp` gets the `cdse` secret and
  writes the objects volume; the image creates the folder for its own user. Covers: FR-021, FR-025.
- [x] **4. Snapshot** — `config/demo_export.yaml`, `demo/esporta.py`: newest sets within number and
  weight limits, images copied next to the list. Covers: FR-027.
- [x] **5. Map** — `frontend/`: a "Satellite photos" panel and an image layer. Covers: FR-025, FR-026.
- [x] **6. Proof** — three real events, screenshots, units compared with Copernicus, public build with
  no request to Copernicus; guide, MCP guide and `CLAUDE.md`. Covers: SC-004, SC-005, SC-006, SC-007.

## Evidence (2026-12-27)

- **SC-005.** Sangiano (wildfire, 2026-12-25), Niscemi (landslide, 2026-01-25), Bagnacavallo (flood,
  2024-09-19). The returned GeoTIFF has exactly the edges that were asked for (0.0 pixels off).
- **SC-006.** Units recorded against `x-processingunits-spent`: optical 15.26 / 15.26, radar 10.17 /
  10.17, cloud probe 0.14 / 0.14. A full set costs about 51 units.
- **SC-007.** Public build in Chrome, 1400 and 390 px: no console error.
- The catalogue and the Process API give different times to the same pass: a 10-minute window returned
  empty images for 2024. The window is now 45 minutes, and an empty image is never "cloudy".
