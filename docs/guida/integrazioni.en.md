# Integrations: API, MCP & A2A

**Other systems can read Limen in five ways: a public REST API, the map's
vector tiles, an MCP server for agent gateways, the A2A protocol for
agent-to-agent interoperability, and push notifications to external
channels.** All of them are read-only with respect to the score: no
integration can alter a risk value, and the few actions that write
(launching a monitoring run, rebuilding a report, steering the laboratory)
sit behind an admin token that switches them off when it is not set.

## Overview: five ways to read Limen

| Surface | For whom | Where | Authentication |
|---|---|---|---|
| REST API | applications, scripts, dashboards | `/api/...` on port 8080 (default) | none |
| Vector tiles | web maps (MapLibre, OpenLayers, QGIS) | pg_tileserv, or the `/api/tiles/...` proxy | none |
| MCP `limen-ops` | agent gateways (OpenClaw, Claude Desktop, …) | `:8766/mcp` | open reads; writes with `MCP_ADMIN_TOKEN` |
| MCP `limen-lab` | whoever supervises the laboratory | `:8770/mcp` | open reads; writes with `LAB__ADMIN_TOKEN` |
| A2A | third-party agents | `/.well-known/agent-card.json` + `POST /a2a` | none (read-only) |
| Push notifications | Telegram, MQTT, email, webhook | configured on the server | the channel's own |

They all read the same numbers: those the deterministic engine wrote in the
latest hourly run. No surface recomputes a score at request time, so two
clients asking for the same cell at the same moment get the same value.

## REST API

**A public HTTP/JSON API with no login, also documented in OpenAPI format
at `/docs`, `/redoc` and `/openapi.json`.** It is the same API the map
uses: there is no "internal" API richer than the public one.

Rules shared by every route:

- **The hazard** is chosen with `hazard`, which accepts `landslide`, `flood`
  or `wildfire`; when omitted it is `landslide`. Any other value is a `422`.
  Which hazards are active in a given installation is answered by
  `GET /api/hazards`.
- **The classes** are five: `None`, `Low`, `Moderate`, `High`, `VeryHigh`
  (none, low, moderate, high, very high); scores run from 0 to 1.
- **"Not measured" is not "calm".** When a hazard's dynamic signal did not
  arrive (the weather source was down, for instance) the score is 0, like
  that of a quiet cell; to tell them apart, responses carry
  `measured: false`. A client that shows the score without looking at
  `measured` may say "no hazard" where Limen says "I don't know".
- **Degradation.** When an external source is missing, read routes still
  answer `200` with an empty field (`null` or `[]`), never with an error; a
  `404` means the cell, municipality or region does not exist.
- **Caching.** Many routes declare `Cache-Control` (from 30 seconds to a
  day): the data changes at most once an hour, so polling more often brings
  nothing new.
- **Language.** Routes have no language parameter: texts come with the
  language as a suffix (`briefing_it`, `briefing_en`).

Example:

```
curl -s 'http://127.0.0.1:8080/api/aoi/it-puglia/risk/latest?hazard=flood'
```

### Territory and hazards

| Route | What it returns |
|---|---|
| `GET /api/aoi` | The monitored areas (`id`, `name`, `kind`): one per region. |
| `GET /api/hazards` | The hazards this installation can score (`hazard`, `label_it`) and the default one. |
| `GET /api/legend?hazard=` | The five classes with their score bounds (`lo`, `hi`), the matching alert level and the model card. The thresholds come from the hazard's YAML, they are not written in the client. |

### Risk per area and per cell

| Route | What it returns |
|---|---|
| `GET /api/aoi/{aoi_id}/risk/latest?hazard=` | A region's latest assessment: every cell with score, class and breakdown, the counts per class and the narrative (`briefing_it`/`briefing_en`). `briefing_is_fallback: true` means the text is the deterministic one, not the one written by the AI. `404` if the region has no assessment yet for that hazard. |
| `GET /api/cell/{cell_id}/breakdown?hazard=` | A cell's current state: score, class, the factors that make it up, explanation and `measured`. |
| `GET /api/cell/{cell_id}/multi-hazard` | All three hazards together for one cell: the worst, how many are at least moderate and how many at least high, and the detail of each. |
| `GET /api/cell/{cell_id}/history?hazard=&hours=72` | The cell's observed series (last `hours` hours) and forecast series (+24/48/72 h). An unknown cell gives two empty lists, not a `404`. |
| `GET /api/cell/{cell_id}/rain-outlook` | Rain forecast for the next 48 hours: total in mm and hourly peak. `outlook: null` if the weather source does not answer. |
| `GET /api/cell/{cell_id}/rain-models` | Rain over the next 72 hours according to five different weather models (ICON, Météo-France, ECMWF IFS, GFS, ECMWF AIFS), from driest to wettest: how much the models agree. |
| `GET /api/cell/{cell_id}/fwi-normale?fwi=&month=` | How unusual a Fire Weather Index (FWI) value is for that month at that spot: percentile, median and 90th percentile of the local climatology. `normale: null` where there is no climatology. |
| `GET /api/cell/{cell_id}/forecast-runs?hazard=` | The latest archived forecast runs for the cell: for each run its slot, when it wrote and, for every lead time, the valid time and the class. The archive keeps only cells from Moderate up: `stored: false` means «below Moderate or not archived», not «Low». |
| `GET /api/cell/{cell_id}/forecast-horizons?hazard=` | The cell's current forecast at +24, +48 and +72 hours, for the cell card: each lead time has a `state` — `forecast` (value and class), `unmeasured` (not measured: grey, no number), `below` (run succeeded, below Moderate: the current state keeps only Moderate and up) or `unknown` (no run covers it) — with the run time and the valid time. |
| `GET /api/cell/{cell_id}/susceptibility-experimental` | Landslide susceptibility computed without the IFFI inventory, next to the production S. It is experimental and does not enter the score. |

### Municipalities and regions

| Route | What it returns |
|---|---|
| `GET /api/comuni?hazard=&aoi=&q=&order=now&limit=50` | The municipalities (comuni) to watch, most urgent first: for each, the worst class, per-hazard details, the +24/48/72 h forecast, the day's official warning if imported, and the attention index (`attention`). Only municipalities at least moderate are listed, unless searching by name with `q`. With `hazard`, threshold and order look at that hazard only; with `order=forecast` the order follows the forecast. |
| `GET /api/comune/{istat_code}` | One municipality with its cells. `404` if the ISTAT code does not exist. |
| `GET /api/comune/{istat_code}/geometry` | The municipality's boundary as GeoJSON. |
| `GET /api/comune/{istat_code}/history?hours=168` | Observed and forecast series per hazard, for the trend charts. |
| `GET /api/comune/{istat_code}/forecast-runs?hazard=` | The latest archived forecast runs for the municipality, with the worst cell at each lead time; same shape and same caveat as the per-cell route. |
| `GET /api/situation/{istat_code}` | A municipality's situation in the `limen.situation` contract (used by OpenDecision): class per hazard, forecast peak within 72 hours, dated sources and a disclaimer. `GET /api/situation/schema` returns its JSON schema. |
| `GET /api/situation/cell/{cell_id}`, `GET /api/situation/aoi/{aoi_id}` | The same situation for a 1 km cell or a region; a hazard without its data comes out «not measured», never calm. |
| `GET /api/situation/cap/{kind}/{id}` | The situation as a CAP 1.2 message (exercise), returned and never sent. |
| `GET /api/regioni` | The picture per region, most to watch first: hazards, forecast, municipalities, today's and tomorrow's official warning, and the narrative per hazard with its translations. |
| `GET /api/regioni/rapporto.pdf?aoi=` | The PDF report for one region, or for all of them without `aoi`. Every page carries the Copernicus attribution. |

A municipality's attention index is the highest among the *measured*
hazards, with a bump when several hazards are above threshold together: it
is not a sum, and an unmeasured hazard does not lower it. If no hazard is
measured, `attention` is `null`, not zero.

### Alerts and forecast

| Route | What it returns |
|---|---|
| `GET /api/alerts?hazard=&threshold=High&since_hours=72&limit=200` | Cells at that class or above, ordered by priority (score weighted by exposure: homes, roads, services), with the municipality name. An unrecognised threshold is read as `High`. |
| `GET /api/alerts/forecast?hazard=&since_hours=72&limit=50` | The forecast notices that were sent: region, hazard, horizon, maximum class, cells involved and text. Without `hazard`, all hazards. |
| `GET /api/alerts/forecast/schedule` | When the next per-cell forecast runs and when the last one ran for each hazard. |
| `GET /api/comuni/alerts?hazard=&horizon=0&aoi=&only_alerting=false` | The alert state per municipality: for each one the day value over measured cells, the threshold, `alert`, `measured_now` and the class. `horizon` is 0 (today) or 24, 48 or 72 hours. `alert: null` means «not measured» (also «not measured now», with `measured_now: false`), never «no alert»; a missing municipality must be read the same way. |
| `GET /api/radar/temporali` | The storms on the latest DPC radar frame (SRI) and where they are heading. Empty list when there is no heavy rain, or when the radar has not been read for more than two rounds: empty does not mean clear. `GET /api/radar/temporali.geojson` returns the same storms for the map, with the line to where they will be in an hour. |
| `GET /api/ems/attivazioni` | The Copernicus EMS flood activations in the catalogue: water observed by satellites, not alerts. |
| `GET /api/ems/attivazioni/{codice}/comuni?formato=json` | The municipalities touched by an activation's observed water, with km² per municipality; `formato=csv` for a spreadsheet. |
| `GET /api/events-atlas?days=365` | The atlas of verified events and of alerts left without an event, for the verification page (at most 3,650 days; cached for an hour). |

### Measured rain for a landslide zone

The regional networks' rain gauges, archived every night (today ARPA
Lombardia and Meteotrentino, since 2009). They are always asked for a
landslide zone, never for a coordinate: for a cell, or for a comune's cells
inside a PAI area or within 500 m of an IFFI landslide. Give `cell_id` or
`istat_code`.

| Route | What it returns |
|---|---|
| `GET /api/pluviometri/zona?cell_id=&istat_code=&ore=72&fino_a=` | The three active gauges nearest the zone (within `PLUVIOMETRI__RAGGIO_KM`, 5 km), with licence and attribution; for each, the 1, 3, 6, 24 and 72 hour totals and the rain event with its macroregion's Caine trigger threshold at its duration. |
| `GET /api/pluviometri/frane?dal=&al=&cell_id=&istat_code=&ore_prima=72` | The zone's dated landslides, most recent first (at most 20), each with its nearest gauge and the rain of the hours before. A landslide dated to the day takes that whole day. |

An unmeasured hour stays unmeasured: a total with a gap is `null` with the
number of missing hours, and an event with unmeasured hours has `almeno:
true`, because the total is what was measured. With no gauge within the
radius the answer is `"copertura": "non coperto"`, which does not mean it
is not raining. The archive is updated nightly: for the last hours there is
the radar. Meteotrentino is CC BY 4.0: whoever republishes the values cites
"Provincia Autonoma di Trento - Meteotrentino".

### Standard formats: CAP 1.2 and OGC API Features

For anyone who already has a system that reads the standards and does not
want to write a client for Limen.

| Route | What it returns |
|---|---|
| `GET /api/cap` | Atom feed of the municipalities in class High or Very high, one message per municipality and hazard, each linking to its CAP. |
| `GET /api/cap/{identifier}` | The **CAP 1.2** message (`application/cap+xml`), valid against the OASIS schema: area = the municipality with its ISTAT code, urgency, severity and certainty from the class (`config/cap.yaml`). After the next computation the old identifier answers 404, like an expired warning. |
| `GET /api/ogc` | **OGC API Features** (Core and GeoJSON classes): landing page, `/conformance`, `/collections`. |
| `GET /api/ogc/collections/comuni-{hazard}/items?bbox=&datetime=&limit=&offset=` | Municipalities with worst class, maximum score and cells above threshold, as GeoJSON with boundaries simplified to ~100 m; `/items/{istat}` a single one. In QGIS: *Layer → Add layer → WFS / OGC API Features* with the `…/api/ogc` address. |

Every CAP message has `status` **Exercise** and a note saying that Limen is
not an official warning system: a real system does not broadcast it as a
warning. Flood messages and the flood collection carry the Copernicus
attribution.

### Explanations and provenance

| Route | What it returns |
|---|---|
| `GET /api/aoi/{aoi_id}/spiegazione?hazard=` | The AI narrative for a region: text, model, time it was written, analysis. `spiegazione: null` when there is none, or when the model did not answer: the deterministic fallback text is never attributed to the AI. |
| `GET /api/report/national?hazard=` | The aggregated national picture: totals, highest-risk cells, a section for each hazard and cascades between hazards. `hazard` picks the hazard that leads the totals. |
| `GET /api/provenienza` | Where the numbers come from *in this installation*: which engine scores, whether the ML challenger runs in shadow, which weather model and which language model writes the narratives. It is configuration read live, not a description. |

### Diagnostics and health

| Route | What it returns |
|---|---|
| `GET /api/status/jobs` | The latest national hourly run (start, end, outcome, duration) and the status per region. |
| `GET /api/status/llm` | The tokens used by the AI in the month, per day and per model, and whether the AI is paused (`in_pausa`, with the `ripresa` date) because the monthly spending cap has been reached. Dollars are not public. |
| `GET /api/shadow/summary?aoi=&since=` | How far the ML challenger diverges from the champion engine, per region, and the comparison on real events. `since` in ISO 8601. The challenger never drives alerts. |
| `GET /api/shadow/reliability?aoi=&since=` | The challenger's reliability curve. `sufficient: false` when there are too few real events to draw it. |
| `GET /health` | Always `200`; `status: degraded` if the database or the cache do not answer. |
| `GET /ready` | `503` until the API is ready: meant for the container orchestrator. |
| `GET /api/sources/health` | The health of the external sources: each source, what it feeds, and how many cells and municipalities are «not measured» today per hazard. |
| `GET /api/notifications/telegram` | The Telegram bot for per-municipality subscriptions: whether it is active, its name, its commands and the messages it sends. Never the token. |
| `GET /api/layers/coverage` | The catalogue of the map's layers: coverage and freshness of each (cached for fifteen minutes). |
| `GET /api/observatory` | The scientific Observatory: the scoreboard of measurements per hazard, with the engine in use (cached for ten minutes). |
| `GET /api/installazione/stato`, `/api/installazione/salute` | What Limen needs, for what, how much is there and what each hazard is missing; once installed, sources, quotas, unmeasured cells, disk and backup. No keys, no amounts. |
| `GET /api/lab/stato`, `/api/lab/esperimenti`, `/api/lab/esperimenti/{id}` (with `/report` in Markdown and `/tentativi`), `/api/lab/programma`, `/api/lab/benchmark?limite=`, `/api/lab/calibrazioni`, `/api/lab/applicazioni`, `/api/lab/storia?issue=` | The laboratory, read-only: queue, pause, health, measurements with their numbers and their runs, the programme of measurement issues, the champion-challenger benchmarks, the tunable numbers in force, the register of applied parameters, the decisions. `lab-api` serves the same routes. |

### Sending a contribution

`POST /api/contributi` accepts a report
about a cell (an unrecorded landslide, an opinion on the assessment, on the
weights or the thresholds, a mitigation). The body is JSON with `cell_id`,
`tipo`, `testo` (20 to 4,000 characters), an email and a name or a LinkedIn
profile, and explicit consent; an unknown field is a `422`. The
contribution **is not stored**: it goes by email to the project's curators,
with the cell's current state, and the `201` arrives only after it has been
sent. Submissions are limited per address and in total every hour (beyond
the limit, `429`); without a mail server configured the route answers
`503`. A contribution never changes a score.

### Guided installation

The installation page's three actions need the installation token in the
`X-Limen-Token` header (`INSTALLAZIONE__TOKEN`; unset ⇒ disabled). It is not
a user login: it is one shared secret, and reading the state stays public.

| Route | What it does |
|---|---|
| `POST /api/installazione/download` | Queues the chosen downloads; the worker runs them, one at a time. |
| `POST /api/installazione/elabora` | Queues again the loading into cells of the files already downloaded, without downloading anything. |
| `POST /api/installazione/regioni` | Queues the seeding of new regions; then the worker brings the data into their cells. |

### Citizen sensors

| Route | What it returns |
|---|---|
| `GET /api/sensori/stazioni?hazard=` | The network's stations as GeoJSON: type, status, latest reading. Third-party stations have a rounded position, and there is no personal data. Cached for 5 minutes. |
| `GET /api/sensori/registrazione` | `{"aperta": true}` when the registration form accepts requests. |
| `POST /api/sensori/registrazione` | The request to register a sensor built by a citizen: type, position, the device's CSR (or, for a LoRaWAN sensor, its The Things Network identifier), an email, the data licence (CC-BY-4.0) and acceptance of the security rules. It does not create a device: it stores the request and notifies the project's curators, who approve it by hand. `201` after the email is sent; `503` when registrations are closed, `429` beyond the submission limit. |

The private key stays on the device: Limen signs the certificate and sends
it by email. How the network works is on the **Sensors** page.

## Vector tiles

**The map is made of vector tiles (Mapbox Vector Tile) served by
pg_tileserv straight from the database: anyone can draw the same cells in
another map.** Each source is a SQL view or function; the path is
`/{source}/{z}/{x}/{y}.pbf`, with parameters in the query string.

| Source | Parameters | Properties of each feature |
|---|---|---|
| `public.v_risk_tiles` | — (landslide only) | `cell_id`, `aoi_id`, `risk_score`, `risk_level`, `computed_at`, `measured` |
| `public.risk_at` | `p_hazard` (default `landslide`), `hours_ago` (default 0) | `cell_id`, `risk_score`, `risk_level`, `measured` |
| `public.multi_hazard_at` | none | `cell_id`, `worst_hazard`, `worst_level`, `worst_score`, `measured`, `hazards_scored`, `hazards_at_high`, `unmeasured_hazards` |
| `public.forecast_at` | `p_horizon` (24, 48 or 72; default 24), `p_hazard` (empty = the worst) | `cell_id`, `risk_score`, `risk_level`, `worst_level`, `worst_hazard`, `measured`, `target_at` |
| `public.v_region_tiles` | — (landslide only) | `aoi_id`, `name`, `cells`, `moderate`, `high_or_above`, `max_score`, `risk_level`, `measured` |
| `public.v_comune_tiles` | — | `istat_code`, `name`, `worst_hazard`, `worst_class`, `max_score`, `attention`, `measured`, `unmeasured_hazards` |
| `public.v_dpc_allerte_oggi` | — | `zona`, `livello` (0 green … 3 red), `emesso`: the day's official warning |

Four things to know to use them well:

- `risk_at` with `hours_ago` above zero reads the past: that is how the map
  scrolls back in time.
- `forecast_at` contains **only cells at least moderate** and unmeasured ones
  (`measured: false`): a missing cell is not "calm", it is below threshold in the forecast.
- Cells with `measured: false` should be drawn like unassessed ones (the map
  uses the same grey), not with the colour of the lowest class.
- `unmeasured_hazards` (municipalities and `multi_hazard_at`) lists the hazards
  without a measurement: if it is not empty and the class is below Moderate,
  draw the area grey.

The API also offers a proxy, `GET /api/tiles/{layer}/{z}/{x}/{y}.pbf`,
which forwards `p_hazard`, `hours_ago` and `properties`. The proxy does not
forward `p_horizon`: to choose the forecast horizon, query pg_tileserv
directly. If pg_tileserv is not configured the proxy answers `503`, if it
cannot be reached `502`.

## MCP — asking Limen for data and actions

The [Model Context Protocol](https://modelcontextprotocol.io) exposes Limen
as "tools" that a gateway (OpenClaw, Claude Desktop, …) can call. The server
speaks `stdio` by default and streamable HTTP with `--transport http`.

### `limen-ops` · `http://127.0.0.1:8766/mcp`

Started with `limen mcp-serve --transport http`; host and port are changed
with `LIMEN_MCP_HTTP_HOST` and `LIMEN_MCP_HTTP_PORT`. The `hazard`
parameter, where present, takes the same values as the API and defaults to
`landslide`.

Read tools (open):

| Tool | What it does |
|---|---|
| `tool_hazards()` | The hazards this installation can score: call it before passing `hazard`. |
| `tool_risk_summary(aoi_id?, hazard?)` | Latest assessment per region: cells scored, cells at least moderate and at least high, maximum score. |
| `tool_top_risk_cells(limit?, aoi_id?, hazard?)` | Ranking of the highest-risk cells (default 10, at most 100). |
| `tool_cell_breakdown(cell_id, hazard?)` | Factor breakdown + explanation of a cell. |
| `tool_recent_alerts(threshold?, since_hours?, limit?, hazard?)` | Cells above threshold in the recent window (default `Moderate`, 24 hours, 50 cells). |
| `tool_multi_hazard_summary(cell_id?, aoi_id?)` | All three hazards together for a cell or a region: give only one of the two. |
| `tool_comune_risk(istat_code)` | A municipality's picture across all hazards, with the attention index. |
| `tool_top_comuni(limit?, aoi_id?)` | The municipalities to watch, ordered by attention (default 10). |
| `tool_national_report()` | Aggregated national picture + ready-made text in `report_it` and `report_en`; accepts `hazard` to choose the hazard that leads the totals. |
| `tool_landslide_zone_rain(cell_id?, istat_code?, hours?, until?)` | Rain from the regional gauges near a landslide zone (a cell, or a comune's PAI/IFFI cells): 1, 3, 6, 24 and 72 hour totals and the rain event against its macroregion's trigger threshold. Never for an arbitrary coordinate. Outside the archived networks (today Lombardy and Trentino) it answers "non coperto", never zero. |
| `tool_rain_before_landslides(cell_id?, istat_code?, since?, until?, hours_before?)` | The zone's dated landslides (e-ITALICA, FraneItalia, fact check) and the gauge rain in the hours before each, against the same threshold. |
| `tool_radar_rain_at(lon, lat, hours?)` | DPC radar: the rain of the last 1/3/6/12/24 hours at a point (mm), with its frame and how far the radar can be trusted there. `{}` means not measured, not dry. |
| `tool_radar_area_summary(west, south, east, north, hours?)` | DPC radar: the rain over a lon/lat box — maximum, mean, km² over the thresholds. |
| `tool_radar_storm_now(west?, south?, east?, north?)` | DPC radar: the storms (≥ 10 mm/h) on the newest frame and where they move. |
| `tool_radar_rain_ahead(lon, lat, minutes?, mm?)` | DPC radar nowcast (a forecast, 5 to 120 minutes): the rain ahead at a point and the chance of at least `mm`. Good on where the rain goes, poor on peaks. |
| `tool_radar_official_alert(lon?, lat?, place?)` | The level of the official DPC criticality bulletin, today and tomorrow. |
| `tool_radar_rarity(lon, lat, hours, mm)` | How rare `mm` of rain in 1/3/6/24 hours is at a place (return period, years). |
| `tool_radar_status(lon?, lat?)` | Which DPC radars are reported on or off (a hint, not proof). |
| `tool_ems_attivazioni()` | The Copernicus EMS flood activations in the catalogue (observed water, not alerts). |
| `tool_ems_registro_comuni(codice)` | The municipalities touched by an EMS activation's observed water, km² per municipality. |
| `tool_situation(istat_code \| cell_id \| aoi_id)` | The situation of a municipality, a cell or a region in the `limen.situation` contract: classes, 72-hour peak, sources. |

Write tools (enabled only by `MCP_ADMIN_TOKEN`: variable unset ⇒
disabled, and the tool answers with an error instead of acting):

| Tool | What it does |
|---|---|
| `tool_run_monitor(aoi_id, admin_token)` | Runs the monitoring workflow once (also accepts `cell_limit` and `hazard`). |
| `tool_build_report(admin_token)` | Builds the static HTML report on demand (idempotent). |
| `tool_forecast_history(admin_token, aoi_ids?)` | Stores the forecast trend (+24/48/72h) for the UI charts. |

Open-data tools (with `MCP__DATI_APERTI=true`, the default): next to the
`tool_*` ones the server carries limen-agents' fourteen read-only tools,
which read the public sources without going through Limen's scores:
`rain_at`, `storms_now`, `landslides_near`, `earthquakes_near`,
`fire_danger`, `fires_in_area`, `river_discharge`, `flood_activations`,
`flood_activation_summary`, `flood_water`, `ground_motion`,
`ground_motion_before`, `evidence` and `check_numbers`. The server's
instructions add the rules of each source (null means not measured, no
reading is an alert, quote the attribution). The keys are the environment's
(`FIRMS_MAP_KEY`, `EGMS_SERVICE_KEY`): without one, that source answers with
an error. `MCP__DATI_APERTI=false` leaves the `tool_*` ones only.

OpenDecision tools (with `OPENDECISION__MCP_TOOLS`): `describe_application`,
`gather_evidence`, `on_decision` and `report_outcome`, with the names
OpenDecision calls. All read-only: Limen brings the municipality's state with
sources and dates, it neither weighs nor ranks the options, and `on_decision`
only returns a link.

Registering in a gateway:

```
openclaw mcp set limen-ops \
  '{"url":"http://127.0.0.1:8766/mcp","transport":"streamable-http"}'
```

### `limen-lab` · `http://127.0.0.1:8770/mcp`

The laboratory's server (`limen-lab`), served by the `lab-api` container
(`limen lab serve`). It is how a person, or their assistant, steers the
laboratory without opening a terminal on the server: the map's
**Laboratorio** (laboratory) page stays read-only.

Read tools (open): `lab_stato`, `lab_esperimenti`, `lab_esperimento`,
`lab_tentativi`, `lab_programma`, `lab_benchmark`, `lab_calibrazioni`,
`lab_applicazioni` and `lab_storia`.

Write tools (enabled only by `LAB__ADMIN_TOKEN`, which never falls back to
`MCP_ADMIN_TOKEN`: switching on the `limen-ops` tools does not switch on the
laboratory's):

| Tool | What it does |
|---|---|
| `lab_add`, `lab_cancel`, `lab_retry` | Queues, cancels or re-runs a measurement (like `limen lab add`, `annulla`, `riprova`). |
| `lab_decide` | Records the GO or NO-GO decision on a measurement, with a note. |
| `lab_params_approve` | Approves a version of the alert rule: it becomes active only if it passes the checks in the database. |
| `lab_params_rollback` | Goes back to the previous version of the rule: the emergency switch. |
| `lab_pause`, `lab_resume` | Pauses and resumes the laboratory: no new measurement, no planner proposal; the explanations and the news collection go on. They accept a `nota`, the reason, kept in the register with the state before. |
| `lab_correct_event` | Corrects a fact in the event catalogue (date, municipality, duplicate, independent source) by adding a row to the corrections register, with a reason. The original event does not change. |

Every action, refused ones included, stays in the laboratory's register.
None of these tools touches a score or sends an alert.

## A2A — interoperability between agents

The [Agent2Agent](https://a2a-protocol.org) protocol lets third-party
agents discover and use Limen in a standard way. The capability card
(Agent Card) is published at:

```
GET /.well-known/agent-card.json
```

(`/.well-known/agent.json` is an alias for older clients.) It declares
`streaming: true` and `pushNotifications: true`, and the available skills
(the same read queries as `limen-ops`; write actions stay on MCP only):

| Skill | What it does |
|---|---|
| `national_report` | National summary (default when no skill is given). |
| `risk_summary` | Summary per region (params `aoi_id`, `hazard`). |
| `top_risk_cells` | Highest-risk cells (params `limit`, `aoi_id`, `hazard`). |
| `cell_breakdown` | Breakdown of a cell (params `cell_id`, `hazard`). |
| `recent_alerts` | Recent alerts (params `threshold`, `since_hours`, `limit`, `hazard`). |
| `top_comuni` | Municipalities to watch (params `limit`, `aoi_id`). |
| `comune_risk` | A municipality's picture (param `istat_code`). |

The JSON-RPC 2.0 endpoint is `POST /a2a`. A skill is selected with a
`DataPart` (or in the message `metadata`); with nothing, or with an unknown
skill, the server answers with the national picture:

```
POST /a2a
{
  "jsonrpc": "2.0", "id": "1", "method": "message/send",
  "params": {
    "message": {
      "role": "user", "messageId": "m1",
      "parts": [{ "kind": "data",
        "data": { "skill": "risk_summary", "params": { "aoi_id": "it-puglia" } } }]
    }
  }
}
```

For incremental updates use `message/stream` (Server-Sent Events, the full
task sequence):

```
POST /a2a   method: "message/stream"   (same params)
→ text/event-stream:
  data: {"result":{"kind":"task","status":{"state":"submitted"}}}
  data: {"result":{"kind":"status-update","status":{"state":"working"}}}
  data: {"result":{"kind":"artifact-update","artifact":{...}}}
  data: {"result":{"kind":"status-update","status":{"state":"completed"},"final":true}}
```

The result arrives as a `DataPart`; when a ready-made text exists
(`report_it`) a `TextPart` precedes it. Other methods: `tasks/get` and
`tasks/cancel` (polling and cancellation), `tasks/pushNotificationConfig/set`
and `/get` to be notified through a webhook when the task ends: Limen sends
the full task to the given URL, with the token as `Authorization:
Bearer`.

## Push notifications

**When an hourly run finds cells above threshold, Limen can warn on its
own, without anyone querying it.** There are four channels: Telegram, MQTT,
email and webhook; they are switched on by listing them in
`NOTIFICATIONS__ENABLED_CHANNELS` and configuring each with its own
`NOTIFICATIONS__TELEGRAM__*`, `__MQTT__*`, `__EMAIL__*`, `__WEBHOOK__*`
variables. With no channel listed, nothing is sent.

What decides whether a notice goes out:

- **the threshold**: at least `Moderate` by default (`ALERT__MIN_LEVEL`);
  below `High` a cell must also have a ground susceptibility of at least
  0.5, because a moderate on stable ground is not news;
- **no repeats**: the same cell is not notified again within 180 minutes
  (`ALERT__DEDUP_WINDOW_MINUTES`); forecast notices are not repeated for the
  same region and horizon within 24 hours;
- **no bursts**: at most 6 messages an hour per channel; the extra ones are
  folded into a digest. A `VeryHigh` always goes through, immediately;
- **per municipality**: cells are grouped by municipality, so the message
  says *where* instead of listing cell codes.

**Per cell today, per municipality next.** Notices go out per cell today
(`ALERT__LEVEL=cell`, the default). With `ALERT__LEVEL=comune` the public
notice becomes the municipality's (the state of `GET /api/comuni/alerts`):
no per-cell threshold notice, neither observed nor forecast; a municipality
is notified again on the same day only if it moves up a class, and only the
cells in kinematic escalation stay per cell. The switch happens after a
three-day read-only comparison of the number of notices.

The notice text is **deterministic**: built from the engine's numbers, with
no language model in the path. A notice does not invent figures and does
not change its wording from one day to the next when the data are the same.

The webhook sends `{"text", "message", "payload"}`: `text` and `message`
are the same Italian summary (for OpenClaw's `/hooks/wake` and
`/hooks/agent` hooks), `payload` is the full notice — region, hazard,
maximum class and score, cells with priority and municipality, summary per
municipality, any cascades between hazards and a link to the map.

**Per-municipality subscriptions.** Next to the operators' channel, a
dedicated Telegram bot lets anyone subscribe to their municipalities
(`/comune Bari`): they always receive those municipalities' alerts, and on
request the forecasts and the daily summary. The
[State of the installation](#/installazione) page explains how to subscribe or, if the bot
is not active, how to create and connect it.

## Weather: own instance or public API

**Limen reads the weather from its own copy of the Open-Meteo service, not
from the free public API: that one is capped at 10,000 calls a day and is
for non-commercial use only.** On 29 September 2026 the cap ran out and
flood and wildfire dropped to zero across Italy
([#142](https://github.com/agent-engineering-studio/limen/issues/142)):
since then the own instance is the normal path. The history, the
measurements and the theory (run, lead time, valid time, reanalysis) are in
[chapter 22 of the book](https://agentengineering.it/limen/libro/22-meteo-autonomo/) (in Italian).

| What | Where it comes from | Why |
|---|---|---|
| Forecast, `era5` archive, GloFAS discharge, waves | own instance with `OPENMETEO__PROFILE=autonomous`, public API with `public` | one switch for all four: no half-way state |
| Previous runs and historical forecasts | always the public API | the instance answers 200 with empty series; Limen keeps its own copy of the runs with `limen weather-archive` (`archive` task of the nightly `weather_batch` step) |
| Historical rain for training | `LIMEN_TRAIN_RAIN_SOURCE`: `openmeteo` (default), `cds-era5`, `cds-cerra` | ERA5 from the CDS and from Open-Meteo is the same data, but Open-Meteo rounds down and loses 2–7 % of the rain: the two sources do not swap at a fixed threshold |

Three rules hold for anyone integrating:

- **a 200 is not enough.** A service that lacks a model answers 200 with
  empty values: `scripts/openmeteo_sync.sh --check` (`limen weather-check`) counts the values
  of every series, consumer by consumer;
- **a missing hour is not a dry hour.** An empty value stays "not measured"
  all the way to the engine, and a cell with no data is grey, not green;
- **the profile never switches by itself.** `scripts/weather_profile.sh autonomous`
  moves to the instance only if five probes answer with data;
  `scripts/weather_profile.sh public` goes back unconditionally. An instance that stops
  answering degrades to "not measured"; it does not silently fall back to
  the public API.

`GET /api/weather/status` and the [Weather](#/meteo) page show the profile,
where each endpoint points, whether every consumer gets data and whether a
model is **stalled**: since 30 November 2026 the Open-Meteo bucket no longer
updates ICON-EU, and the page says "stalled since …" instead of hiding it.
How to switch, roll back and decommission the instance: `docs/runbook.md`,
"Profilo meteo".

## External sources: the traps already paid for

**Anyone calling the same sources as Limen meets the same traps, and none of
them gives a clear error.** They are written here because the code around them
is tied to Limen and did not become a library.

| Source | What happens | What to do |
|--------|--------------|------------|
| Open-Meteo, many points | 677 points in one query string do not answer JSON | Batches of 100 points |
| Open-Meteo, public API | The cap is 10,000 calls a day, and every location and variable counts: a national grid spends it in one run, and with no data the flood and wildfire scores are zero | Your own instance for forecast and archive; treat missing data as "not measured" |
| GloFAS through Open-Meteo | On the public API a 429, even an hourly one, means "try again tomorrow". The own instance serves it from the bucket (measured on 7/12/2026) | `autonomous` profile; on the public API stop until midnight UTC and do not retry; two years of archive weigh ~52 calls per node |
| ISPRA SINAnet (CORINE) | It answers 404 to HEAD but not to GET | Check a file with a streamed GET, never with HEAD |

## Open data and licences

**Limen's code is released under EUPL-1.2; the data it uses keep their
sources' licences, and whoever republishes what Limen produces carries the
same attributions along.** Every source, with what it gives Limen, its
licence and the wording it requires, is on the [Sources](#/fonti) page.

**For floods the Copernicus wording is mandatory.** Every surface showing
flood scores derived from GloFAS must state: "Contains modified Copernicus
Emergency Management Service information [Year]" (in Italian: «Contiene
informazioni modificate del Copernicus Emergency Management Service,
[anno]»), and must not present the result as a flood warning: issuing
warnings is the responsibility of national and regional authorities. The
PDF report and the map already carry it; whoever integrates the API or the
tiles into another application must add it.

**The ISPRA hazard mosaics are under CC BY-SA 4.0.** The PDF inside each ZIP
says so: derived data is distributed under the same licence, citing the source.

The full list, with each source's conditions, is in the
[manual](https://github.com/agent-engineering-studio/limen/blob/main/docs/manual.md#licences-and-attribution).

## Quick setup

The idempotent script
[scripts/setup_openclaw.sh](https://github.com/agent-engineering-studio/limen/blob/main/scripts/setup_openclaw.sh)
registers both MCP servers, enables the gateway's notification hooks, sends
a test message and prints the lines to add to Limen's configuration for the
webhook channel, together with the Agent Card URL. Full guide and
troubleshooting:
[docs/openclaw.md](https://github.com/agent-engineering-studio/limen/blob/main/docs/openclaw.md).

## Security and guarantees

- **No integration changes a score.** API, tiles, read tools and A2A skills
  read what the engine has already written.
- **Write actions are fail-closed.** They require `MCP_ADMIN_TOKEN` (for
  `limen-ops`) or `LAB__ADMIN_TOKEN` (for `limen-lab`); if the variable is
  not set, they are off.
- **The AI lives only in the laboratory.** API, tiles and `limen-ops` run
  without a language model; a monitoring run launched by `tool_run_monitor`
  computes and saves, but writes no narrative and sends no alerts.
- **No language model in the notices.** Notification texts are
  deterministic; the AI only writes the narratives, which are marked as
  such.
- **Ports published by the containers bind to loopback by default.** Public
  exposure goes through a reverse proxy on HTTPS; the MCP servers must not
  be exposed without one.
- **Personal data only where needed.** Contributions are forwarded by
  email and not stored. A sensor registration keeps the registrant's email,
  because it is needed to send the certificate; it is deleted on request.
