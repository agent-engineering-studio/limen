# Satellite images and analysis on request

Date: 2026-12-27. Status: draft, awaiting approval. Issues: #1050, #1051, #1052 (part C). Epic: #1047.

## Intent

When Claude writes a report on a flood or a wildfire that has already happened, it cannot say what
the satellites saw. Two published TerraMind models passed the measure of 26 December 2026
([results](https://github.com/agent-engineering-studio/copernicus-ems/blob/main/docs/terramind-impactmesh-results.md)):
floods CSI 0.632 against 0.417 for the best simple rule, wildfires 0.843 against 0.673. This change
lets the external AI start that analysis through MCP and read the result.

The user also asked, on 27 December 2026, to see the satellite on the map. So the change has three
parts, each useful alone and delivered in this order:

- **A, photos:** Sentinel images of one area before and after an event, as a map layer.
- **B, water:** the flood maps Copernicus already makes (Global Flood Monitoring, GFM).
- **C, analysis:** the two TerraMind models. It is the only part that needs the separate service.

It observes past events. It forecasts nothing and changes no score, class, threshold or alert.

## Scenarios

### S1: a flood is analysed

- **Given** the satellite service is on, **when** Claude calls `tool_satellite_start` with the
  municipality, the hazard and the event time, **then** it gets a run id at once, and
  `tool_satellite_status` later gives the flooded km², the image date and the limits.

### S2: a wildfire under cloud

- **Given** no usable Sentinel-2 image after the event, **when** the analysis ends, **then** the
  outcome is `not_observed` with the reason, and no burnt area is given.

### S3: the service is off, or stops halfway

- **Given** the service is off, **when** Claude starts or reads an analysis, **then** the outcome is
  `not_run`; the scoring cycle, the alerts and the daily skills go on unchanged.

### S4: photos of an event

- **Given** a flood in a municipality, **when** Claude calls `tool_satellite_images_start`, **then**
  Limen saves the images before and after, and the map shows them one at a time with date,
  satellite and cloud share.

### S5: the public site

- **Given** a saved set of images, **when** the next snapshot is published, **then** the public site
  shows the same images without any request to Copernicus.

## Requirements

**Service (part C)**

- **FR-001**: The models MUST run in a separate container with its own `pyproject.toml` and lock, in
  `satellite/`. Nothing under `src/limen` may import it, `torch` or `terratorch` because of it, and
  it MUST NOT import `limen` or a database driver.
- **FR-002**: The compose profile `satellite` MUST be off by default. `make up` and
  `scripts/mac.sh avvia` MUST NOT start it unless the operator turns it on.
- **FR-003**: Its port MUST bind to `127.0.0.1` by default, through a `LIMEN_SATELLITE_BIND` variable.
- **FR-004**: The service MUST refuse to start an analysis if a weight file does not match its pinned
  SHA-256 (floods `22627584…`, wildfires `c16c070d…`).
- **FR-005**: `/health` MUST say whether weights and credentials are present, without their values.
- **FR-006**: It MUST run one analysis at a time and refuse a second one with a clear message.
- **FR-007**: Each analysis MUST have limits on area, time, memory and Copernicus processing units,
  read from its configuration. An analysis over a limit MUST stop before spending, when the cost
  can be known in advance.
- **FR-008**: One monthly cap (`COPERNICUS__CDSE_PU_MENSILI`) MUST cover parts A and C and
  `limen ems-sentinel1`. Limen holds the ledger: it MUST record the spending before each request and
  refuse a new one that would pass the cap.

**Analysis (part C)**

- **FR-009**: Floods MUST use radar and terrain only. In the measure Sentinel-2 added nothing.
- **FR-010**: Wildfires MUST use Sentinel-2 with radar and terrain. Without a usable Sentinel-2
  image the outcome MUST be `not_observed`.
- **FR-011**: Permanent water MUST be removed from a flood result. If the permanent water map is
  missing, the result MUST give no flooded area and say why.
- **FR-012**: The outcome MUST be exactly one of `observed`, `not_observed`, `not_run`.
- **FR-013**: An `observed` result MUST carry the km², the share of the area that was visible, the
  date of each image, the hours between event and image, model, revision and the Copernicus credit.
- **FR-014**: An `observed` result with zero km² MUST carry the sentence that small floods often
  escape the model and that an empty map does not prove there was no event.

**MCP (part C)**

- **FR-015**: `tool_satellite_start` MUST require `MCP_ADMIN_TOKEN` and stay disabled when it is unset.
- **FR-016**: `tool_satellite_status` MUST be read-only, need no token and expose no local path.
- **FR-017**: Both MUST accept only `flood` and `wildfire`. `landslide` MUST be refused: no model
  was found for it.
- **FR-018**: A run that started and left no complete result MUST be reported as `not_run`.
- **FR-019**: No result of parts A, B or C may be written to the truth tables or the scores. No model
  result (part C) may reach the public site.
- **FR-020**: The skill `limen-fact-check` MUST say when to start an analysis, and to report
  `not_observed` and `not_run` as they are, never as "no damage".

**Photos (part A)**

- **FR-021**: `tool_satellite_images_start` MUST take municipality, hazard and event time, require
  `MCP_ADMIN_TOKEN`, and return a run id at once. Landslides are allowed here: a photo needs no model.
- **FR-022**: A set MUST hold up to four images of the same area, at most 20 × 20 km: optical
  (Sentinel-2) and radar (Sentinel-1), each before and after the event. The radar pair MUST come from
  the same orbit.
- **FR-023**: The optical image MUST be the closest one with cloud under 20% **over the area**, not
  over the whole scene. If there is none, that image is absent, with the reason.
- **FR-024**: Each image MUST carry satellite, date and time, cloud share, hours from the event and
  the notice "Contains modified Copernicus Sentinel data [Year]".
- **FR-025**: The browser MUST never call Copernicus and no page may contain a credential or an
  instance id. The map reads saved images only.
- **FR-026**: The map MUST offer the layer only where a set exists, show one image at a time with its
  date, and say that a small landslide or flood may not be visible at 10 metres.
- **FR-027**: The public snapshot MUST include only the newest sets, within limits on number and
  weight, and MUST stay under the 300 MB cap of the package.
- **FR-028**: Sets MUST be deleted only by a retention rule in the configuration.

**Water seen by the satellite (part B)**

- **FR-029**: The same run MUST look for GFM maps of the area after the event and save the observed
  flood, the permanent water and the area where the satellite cannot judge.
- **FR-030**: The map MUST show three different things: flood seen, not observable, observed without
  flood. "Not observable" MUST use the grey of "not measured" and MUST never read as dry.
- **FR-031**: No GFM pass in the search window MUST be reported as "no pass", never as no flood.
- **FR-032**: The notice "Contains modified Copernicus Emergency Management Service information
  [Year]" and the sentence that this is not a warning MUST be shown with the layer.

## Edge cases

- **All images cloudy:** the radar pair alone; the panel says the optical one is missing.
- **No "after" image yet:** the set is saved with the "before" images and says when to try again.

- **Source missing or degraded:** Copernicus down, no credentials, no satellite pass: `not_run` or
  `not_observed` with the reason (FR-012). Never zero km².
- **No image after the event yet:** the event image is repeated, as in the measure.
- **Municipality larger than the area limit:** refused, with the limit in the message (FR-007).
- **Event in the future or before Sentinel-1 and 2 archives:** refused.
- **Service restarted during a run:** FR-018.

## Success criteria

- **SC-001**: The images from Copernicus Data Space are prepared like the ones the models were
  measured on. On at least 5 events of the measure per hazard, pooled CSI with our images is no more
  than 0.05 below the CSI already recorded for the same tiles. **If a hazard fails, it is not
  connected.**
- **SC-002**: One real analysis per hazard, started from MCP, ends within 15 minutes and 8 GiB.
- **SC-003**: Shutdown test of #1052: service on, stopped halfway, on again. Scores and alerts of an
  hourly cycle computed with the service stopped complete as usual, and the next analysis works with
  no manual repair.
- **SC-004**: `make check` and the service's own tests are green in CI, with no network and no weights.

- **SC-005**: For three real events, one per hazard, the saved images lie on the map within 2 pixels
  (20 m) of the coast or river lines of the base map. Checked by eye, with screenshots.
- **SC-006**: The units recorded for a set match the units Copernicus reports, within 10%.
- **SC-007**: On the public site the layer opens with no error and no request to a Copernicus host.
- **SC-008**: For the two events where our measure of GFM was GO (Romagna 2023, Tuscany 2025), the
  layer shows flood; where the exclusion mask covers the area (Lombardy 2025) it shows "not observable".

## Invariants touched

| Row in `CLAUDE.md` | How this change respects it |
|---|---|
| Dedicated agents live outside `limen` | Separate process and environment. It is an image model, not an agent: the ADR already leaves it to this spec |
| LLM is non-authoritative | No model output reaches a score, a class or an alert (FR-019) |
| An experiment cannot rewrite its own yardstick | Nothing is written to the truth tables (FR-019) |
| MCP admin tools are token-gated | FR-015, FR-021. The row and the tool count in `CLAUDE.md` are updated |
| «Non misurato» non è «nessun pericolo» | Three outcomes, never a silent zero (FR-012, FR-014, FR-018, FR-023, FR-030, FR-031) |
| Published ports bind to loopback | FR-003 |
| External HTTP | Limen calls the service through `_http`. The service, outside `src/limen`, has its own bounded retries |
| Copernicus attribution stays | FR-013, FR-024, FR-032 |
| API has no business logic | The API only serves saved sets; the run lives outside the routes |
| Two products | Both show the layer: Docker from the API, the public site from the snapshot |

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| Separate container, called over local HTTP | One more image; clean on/off behaviour, works from the MCP container | **Proposed** |
| Process on the Mac, with its GPU | 1.5 to 1.7 times faster, but the MCP container cannot start it | Rejected: the CPU is fast enough |
| Inside `lab-agents` | Puts torch next to the database and the cloud keys | Rejected |
| A dedicated or rented GPU | Monthly cost for about a second of work per tile | Rejected: this is the choice for #1051 |

For the photos:

| Approach | Trade-off | Outcome |
|---|---|---|
| Saved images of one area, on request | Not everywhere, but free, fast, and works on a static site | **Proposed** |
| Live Copernicus layer (WMS) over Italy | The free account allows 10,000 requests a month, about 500 map screens, and shows the instance id to everybody | Rejected |
| A national mosaic at every pass | About 320 units at 60 m each time, too coarse for a landslide, mostly cloud in winter | Rejected |

## Non-goals

- Landslide models, forecasts, automatic runs, a satellite layer over the whole country.
- Model results (part C) on the map or on the public site.
- Training or tuning a model.
- Dedicated text models: decided on 26 December 2026.

## Assumptions

- Hardware for #1051: the Mac already in use, CPU only. No purchase, no rental.
- Starting limits: 400 km² per analysis, 15 minutes, 8 GiB, 1,000 processing units a month, a tenth
  of the free quota. They live in the service's configuration.
- One set costs about 80 units at 10 m (30 to 40 for each pair), so the cap allows about 12 sets a
  month if no analysis runs. SC-006 replaces this estimate with a measure.
- Public snapshot: the newest 10 sets, at most 40 MB.
- GFM data are read from the open EODC catalogue, already used by `limen gfm-coverage`. The
  [terms](https://global-flood.emergency.copernicus.eu/terms-of-service/), read on 27 December 2026,
  allow reproduction, distribution and adaptation with the notice of FR-032.
- An area less than half visible is `not_observed`.
- Images are searched up to 12 days after the event.
- Permanent water comes from the JRC Global Surface Water seasonality map (12 months of water),
  a free Copernicus/JRC dataset. The Copernicus layer planned for this is not on the disk.
- Weights, images and results stay on CrucialHD.

## Open points

- None. The Copernicus Data Space credentials arrived on 27 December 2026 and the login works.
