# Water seen by the satellite: implementation plan

**Goal:** the set of an event also shows the flood that Copernicus GFM saw, and where the satellite could not judge.

**Architecture:** the command that saves the photos also reads GFM from the open EODC catalogue, merges the
scenes of one pass on the same square and saves one classified image next to the photos. No table, no
migration, no processing units.

**Spec:** `docs/superpowers/specs/2026-12-27-satellite-on-request-design.md`, part B (FR-029 to FR-032, SC-008).

## Global constraints

- Water changes no score, class or alert. GFM failing or slow never loses the photos, and the other way round.
- "Not observable" is never dry, and `flood_km2` is never 0 when less than half of the area was judged.
- Numbers and colours live in `src/limen/config/satellite_images.yaml`. HTTP goes through `fetch_with_retry`.
- Only files under the archive address written in the configuration are downloaded.

## Contract: `water` in each set of `GET /api/satellite/images`

```json
{"status": "observed", "file": "water_after_20230522T051946.webp", "satellite": "Sentinel-1",
 "acquired_at": "2023-05-22T05:19:46Z", "hours_from_event": 125.3,
 "flood_km2": 0.38, "permanent_km2": 0.5, "observable_pct": 52.1,
 "attribution": "Contains modified Copernicus Emergency Management Service information, 2023"}
```

- `water` is `null` for a set saved before this change: not searched, so nothing is shown.
- `status`: `observed` | `not_observable` (a pass, but less than half of the area can be judged) |
  `no_pass` | `not_yet` | `failed`. Only the first two have a file; the others have `null` everywhere else.
- `observable_pct` is the share of the land (usual water left out) that GFM could judge. `flood_km2` is a lower bound; with
  `not_observable` it is `null` when no flood was seen, never 0.
- The image has the `bounds` of the set, one colour per class, and is served like the photos.

| Class | Colour | Opacity |
|---|---|---|
| flood seen | `#6fd3ee` | 1 |
| water usually there | `#2f62c4` | 1 |
| not observable | `#4f5965` (the "not measured" grey) | 0.85 |
| observed, no flood | `#f3ead2` | 0.5 |

## Pass and pixels

- Passes after the event, grouped when their scenes are minutes apart; the first whose exclusion mask
  has data (it is empty only outside the scene; the flood extent is also empty over the sea) on at least `ricerca.copertura_min` of the square. None: `not_yet` inside the search window, else `no_pass`.
- A pixel seen by two scenes takes flood, then usual water, then dry; it is not observable only if no scene judges it.

## Tasks

- [x] **1. Decisions** — `core/satellite_water.py`, models in `core/satellite_images.py`, YAML. Covers: FR-029, FR-030, FR-031.
- [x] **2. Source and command** — `integrations/copernicus/gfm.py`, `cli/satellite_images.py`, `data/satellite_images.py`,
  `demo/esporta.py`. Covers: FR-029, FR-031.
- [x] **3. Map** — `frontend/`: "Water" next to optical and radar, legend, notice. Covers: FR-030, FR-032.
- [x] **4. Proof** — Romagna 2023, Tuscany 2025, Lombardy 2025; guide. Covers: SC-008, FR-032.

## Evidence (2026-12-27)

Real catalogue, squares of 20 km. No processing unit spent on water.

| Municipality | Pass after the event | Status | Flood seen | Land that can be judged |
|---|---|---|---|---|
| Forlì, May 2023 | 125 h | `observed` | 0.38 km² | 52.5% |
| Cervia, May 2023 | 125 h | `observed` | 3.02 km² | 83.4% |
| Sesto Fiorentino, March 2025 | 65 h | `not_observable` | 0.24 km² | 26.3% |
| Seveso, September 2025 | 71 h | `not_observable` | 0.05 km² | 35.1% |

- **SC-008.** Romagna and Tuscany show flood; Lombardy shows "not observable".
- The figures are small because the pass comes days after the peak and most of the land cannot be judged.
- Cervia is there because a review found that the sea, empty in the flood raster, made every pass on the
  coast look like "no pass".
- The whole command ran on Niscemi (January 2026) with photos and water.
- Public build in Chrome at 1400 and 390 px: legend, notice and attribution visible, no console error.
