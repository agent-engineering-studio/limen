# Sensitive buildings next to the scores

Date: 2026-12-27. Status: approved 2026-12-27. Issue: #1127. Epic: none.

## Intent

A person looking at a comune sees how many cells are in a high class, not whether a school, a
hospital or a fire station stands there. The Italian OpenStreetMap extract is already one of
Limen's sources, but only roads and railways are taken from it. This change adds the three kinds
of building as information beside the score. It never changes the score.

## Scenarios

### S1: buildings in high-class cells

- **Given** a comune with 3 schools and 1 hospital in cells of class High or VeryHigh for
  landslide, **when** its detail is opened, **then** it reads «Frana: 3 scuole e 1 ospedale in
  celle di classe alta o molto alta», with the OpenStreetMap credit.

### S2: nothing to report, for different reasons

- **Given** buildings loaded and none in a high class, **when** the detail is opened, **then** it
  says that none of the buildings known to OpenStreetMap is in those classes, and that the map may
  be incomplete.
- **Given** buildings never loaded, **when** the detail is opened, **then** it says the data is not
  available, with no number.

## Requirements

Data:

- **FR-001**: `limen fetch-static` and `scripts/osm_data.sh` MUST extract `amenity` = `school`,
  `hospital` and `fire_station` from the configured OSM extract, both points and areas, into one
  file of their own.
- **FR-002**: `limen bootstrap-static` MUST load that file into a table of its own holding only OSM
  values: OSM type and id, kind, name (nullable), position. An area is placed at a point inside it.
- **FR-003**: A point inside an area of the same kind MUST be counted once, as the area.
- **FR-004**: Loading an unchanged file MUST write nothing. Loading a changed one MUST replace the
  content in one transaction, so that no reader sees a partial table.
- **FR-005**: An unreadable or empty file MUST leave the previous content in place and log a warning.
- **FR-006**: The data catalogue (`dati.yaml`) MUST list the dataset with its ODbL licence and
  attribution, and `limen data-status` MUST say whether it is loaded.

Reading:

- **FR-007**: `GET /api/comune/{istat}/edifici-sensibili` MUST return, for the buildings inside the
  comune's border, kind, name, position and the cell that contains them; the load date; the licence
  and the attribution.
- **FR-008**: The same answer MUST give, as a separate list, class and `measured` per hazard of the
  cells named by FR-007, read from the latest assessment. No OSM value is stored in a scoring
  table, and no class in the OSM table.
- **FR-009**: The endpoint MUST distinguish «not loaded» (`disponibile: false`, no list) from
  «loaded, none found» (an empty list). An unknown comune gets 404.

Interface (comune detail, IT and EN):

- **FR-010**: The detail MUST show, per hazard, the number of buildings of each kind in cells of
  class High or VeryHigh.
- **FR-011**: Buildings in unmeasured or unassessed cells MUST be counted apart as «non misurati»,
  never as being in a calm cell.
- **FR-012**: The text MUST say that OpenStreetMap may be incomplete and that the class describes
  the 1 km cell, not the building.
- **FR-013**: «© OpenStreetMap contributors» with the ODbL link MUST be shown beside the numbers,
  and the sources page MUST name this use.
- **FR-014**: Where the endpoint does not exist (public site) or fails, the detail MUST omit the
  numbers without breaking the rest: the public site shows nothing, the installation says the data
  is not available.

Limits:

- **FR-015**: Scores, classes, breakdowns, priority, attention and alerts MUST NOT read the new
  table.

## Edge cases

- **Source missing or degraded:** never loaded, FR-009; unreadable file, FR-005; failed request,
  FR-014.
- **OSM extract absent on an installation that already has roads and railways:** `fetch-static`
  downloads it again, about 2 GB, once.
- **Building without a name:** counted, shown by its kind.
- **Building outside every cell (coast, border):** counted as «non misurati» (FR-011).
- **Several buildings on one site, mapped separately in OSM:** counted separately (FR-012 covers it).

## Success criteria

- **SC-001**: On the full Italian extract, table rows per kind equal the features extracted minus
  the duplicates of FR-003, all three kinds above zero. Read from the load log and SQL.
- **SC-002**: For three comuni, the numbers shown equal an independent SQL count.
- **SC-003**: Scoring output for a test AOI is identical with the table empty and full. Read from an
  integration test.
- **SC-004**: The endpoint answers in under 300 ms for the comune with most buildings, measured on
  the installation.
- **SC-005**: A second load of the same file writes zero rows. Read from an integration test.

## Invariants touched

| Row in `CLAUDE.md` | How this change respects it |
|---|---|
| «Non misurato» non è «nessun pericolo» | FR-009, FR-011, FR-014 |
| Scoring engine purity; V1 stays the baseline | FR-015, SC-003 |
| Migrations | One new file; applied ones are untouched |
| Geometry CRS | Stored in EPSG:4326 |
| Idempotency (sync jobs); il bootstrap statico è idempotente | FR-004, through `dataset_versions` |
| External HTTP | The download reuses `fetch_static` and `call_with_retry` |
| Degradation | FR-005, FR-009 |
| API has no business logic | The route calls a repository |
| Views pin the default hazard | Classes are read for every hazard and labelled |
| Two products, one codebase | FR-014 |

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| Own table, classes read at request time | A small spatial query per comune; the OSM data stays separate | **Proposed** |
| Counts in `mv_comune_risk` | Fast lists, but mixes ODbL and CC BY-SA values and slows every sweep | Rejected |
| Reuse `osm_infrastructure` | Its columns accept only lines, and its rows feed the priority | Rejected |
| QLever or its public endpoint | A second database, or a third-party API | Rejected |

## Non-goals

- The public site: a second step, because it adds data to the daily snapshot.
- Markers on the map, MCP tools, alert texts, ordering comuni by buildings.
- Kindergartens, universities, care homes, police.

## Assumptions

- High means classes High and VeryHigh, as `n_alert` already does.
- OSM and score values are separate lists in the answer, so each keeps its licence. This follows the
  separation already used by the static package; it is not legal advice.
- A building belongs to the 1 km cell containing its point, even if it extends into another.

## Open points

- None.
