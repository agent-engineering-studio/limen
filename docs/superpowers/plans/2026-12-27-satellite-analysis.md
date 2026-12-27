# Satellite Analysis Service Implementation Plan (part C)

**Goal:** Claude starts a TerraMind analysis of a past flood or wildfire through MCP and reads one of
three outcomes: `observed`, `not_observed`, `not_run`.

**Architecture:** `satellite/` is a separate container with its own lock: it finds the images on the
Copernicus Data Space, runs the two published models on the CPU and answers over local HTTP. Limen
books the processing units, calls the service through `_http` and keeps the result in the object
store. Nothing reaches a score, an alert, a truth table or the public site.

**Spec:** [2026-12-27-satellite-on-request-design.md](../specs/2026-12-27-satellite-on-request-design.md)

## Global constraints

- `satellite/` never imports `limen` or a database driver; `src/limen` never imports `satellite/`,
  `torch` or `terratorch` because of it (FR-001).
- Weights: floods `22627584…`, wildfires `c16c070d…`, checked before loading (FR-004).
- Limits in `satellite/src/limen_satellite/config.yaml`: 400 km², 15 minutes, 8 GiB, units per run.
- An unknown is `not_observed` or `not_run` with its reason, never 0 km².

## Order

Task 1 decides whether the rest is built. A hazard that fails SC-001 is not connected.

### Task 1: images prepared like the measured ones

Covers: SC-001, FR-001, FR-004, FR-009, FR-010.

Files: `satellite/src/limen_satellite/{imagery,model}.py`, `satellite/benchmarks/parity.py`.

**Protocol, fixed on 27 December 2026 before any score:**

- Events: for each hazard, the five clean events of the measure with the largest labelled area.
- Tiles: in each event, the tiles with at least 1% of labelled pixels in alphabetical order; four of
  them evenly spaced, first and last included. All of them if there are fewer than four.
- Images: the same passes as the measure, by the time written in the tile, asked again from the
  Copernicus Data Space on the same 256 × 256 grid. Floods: radar and terrain only. Wildfires:
  Sentinel-2, radar and terrain. The event image is repeated in place of the one after.
- Reference: the masks already saved by the measure for the same tiles, `radar only` for floods and
  `primary` for wildfires.
- **Pass:** pooled CSI at most 0.05 below the reference. A tile with a pass the archive no longer has
  is left out of both sides and counted; with fewer than five events left the hazard is inconclusive
  and not connected.
- Budget: 200 processing units, booked in Limen's ledger before the first request.

**First result, 27 December 2026:** wildfires pass (CSI 0.874 against 0.879); floods **fail** (0.285
against 0.757).

**Cause, found on the images alone.** Copernicus removes the noise from the radar, so over still
water VH reaches zero or less. Our encoding wrote those pixels as "no data", which the model reads as
0 dB, the brightest value: up to 30% of the pixels of a tile, in the water. It is a defect of ours,
not of the model.

**Second protocol, fixed before its scores:**

- Zero or less is the darkest value, not missing data. Radar is then cut at the 1st percentile of the
  images of the measure, taken on events outside both tests: VV −21.2 and VH −26.1 dB for floods,
  −20.2 and −25.6 dB for wildfires. No score was used to choose them.
- Floods are judged on **five new events**, the next five by labelled area, same rule for the tiles
  and same margin. The first five are reported too, but do not decide.
- Wildfires are computed again on the same tiles and must still pass.
- No third attempt: if floods fail again, they are not connected.

**Second result, 27 December 2026:** both pass.

| Hazard | Tiles | Our images | Reference | Pass |
|---|---|---|---|---|
| Floods, five new events (decides) | second round | 0.426 | 0.338 | yes |
| Floods, first five events | first round | 0.788 | 0.757 | reported only |
| Wildfires, same tiles | first round | 0.873 | 0.879 | yes |

One of the five new floods (EMSR867) scores zero with both sets of images: the model misses it.

### Task 2: the service

Covers: FR-001 to FR-007, FR-009 to FR-014, SC-002, SC-004.

- `search.py`: which passes to use for each of the three dates; `None` when there is none.
- `water.py`: JRC permanent water; missing ⇒ no flooded area, with the reason (FR-011).
- `runner.py`: one run at a time, limits, a result written only when complete.
- `app.py`: `GET /health`, `GET /cost`, `POST /analyses`, `GET /analyses/{id}`.
- Compose profile `satellite`, off by default, `LIMEN_SATELLITE_BIND`.
- CI job with its own tests, no network and no weights.

### Task 3: Limen and MCP

Covers: FR-008, FR-015 to FR-020.

- `integrations/satellite_service.py`: client through `_http`; service off ⇒ `not_run`.
- `tool_satellite_start` (admin token) and `tool_satellite_status` (read only).
- `limen-fact-check` says when to start an analysis and how to report the three outcomes.

### Task 4: shutdown test and measures

Covers: SC-002, SC-003 and the three tests of #1052. The report is
`docs/misure/satellite_analysis_2026-12-27.md`: both criteria are met.

## Review focus

- The service stops halfway: the run is `not_run`, never a partial km².
- Cloud over part of the area: the visible share is stated; under half ⇒ `not_observed`.
- Sea and permanent water inside the area never count as flood.
- Two starts together: one runs, the other is refused with a clear message.
- The unit cap is reached: refused before any request.
