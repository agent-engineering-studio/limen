# Public site and operator UI: two products from one SPA

Date: 2026-12-27. Status: draft, awaiting approval. Issue: #1066. Epic: none.

## Intent

Decided by the user on 2026-12-25 and restated on 2026-12-27: the public site on GitHub Pages holds
everything that explains, analyses and studies; the UI that anyone downloads and starts with Docker
is for operating Limen on live data.

Today neither matches. The public site already publishes every morning the data of the regions, the
layers, the analysis pages and the laboratory, but its menu has only Map, Wiki, Data and Install:
those pages open only from a direct link. The Docker UI still carries every page, documentation
included. The published laboratory is almost empty, because its worker is off on the Mac that computes.
And the MCP server in the container refuses to start a cycle or an export.

| | Public site (GitHub Pages) | Docker installation |
|---|---|---|
| Data | snapshot, taken by the scheduled skills | live |
| Pages | all | map, state of the installation |
| Services | none | UI, API, MCP, workers, database |

## Scenarios

### S1: a visitor explores the public site

- **Given** today's snapshot, **when** a visitor opens the menu, **then** they reach regions, layer
  catalogue, notifications, the analysis pages and the laboratory, each with the date of its data.

### S2: an operator opens the Docker UI

- **Given** a running installation, **when** the operator opens it, **then** they land on the live map
  and find regions, municipalities, cards and exports from there.

### S3: an old link

- **Given** a link such as `#/come-funziona/in-breve` opened on the Docker UI, **when** it loads,
  **then** the browser goes to the same section of the public site.

### S4: Claude updates the public site

- **Given** Claude connected to the MCP server of the installation, **when** the scheduled skill
  runs, **then** it brings the data up to date, takes the snapshot and publishes it.

## Requirements

**Public site**

- **FR-001**: The menu MUST have Map, Analysis, Laboratory, Wiki, Data, Install.
- **FR-002**: Analysis MUST list Regions to watch, Layer catalogue, Notifications, Checks, Events
  atlas and Territorial workspace.
- **FR-003**: Laboratory MUST list the laboratory and the scientific observatory.
- **FR-004**: Every page in the menu MUST render from the snapshot alone, with no request to a Limen
  server, and MUST show the date of the snapshot.
- **FR-005**: Notifications MUST show the forecast alerts of the last 72 hours in the snapshot, by
  municipality, hazard and horizon, and explain how to turn on the Telegram bot in an installation.
  It MUST NOT contain subscribers, chat ids or the bot's token.
- **FR-006**: A list with no rows MUST say whether nothing happened or the data was not computed.
- **FR-007**: The list of exported fields MUST stay closed. A new field stops the export until it is
  declared.

**Docker UI**

- **FR-008**: The start page MUST be the live map.
- **FR-009**: The menu MUST have Map, State of the installation, and one link to the public site.
- **FR-010**: Regions, municipalities, cell cards and the PDF, CSV and GeoJSON exports MUST be
  reachable from the map.
- **FR-011**: The routes of analysis, laboratory and documentation MUST redirect to the same route of
  the public site, whose address is configurable.
- **FR-012**: The bundle of the Docker image MUST NOT contain the code or the texts of those pages.
- **FR-013**: The UI MUST keep the notice that it is not an official warning, the age of the data,
  grey for "not measured", licences, attributions and privacy.
- **FR-014**: Sensor registration and expert contributions, which write to the installation, MUST
  stay in the Docker UI.

**Services**

- **FR-015**: `core`, `api` and `mcp` MUST start with the installation. The laboratory worker MUST be
  switched on by one setting, documented in the install guide.
- **FR-016**: `tool_cycle_start` and `tool_export` MUST work when the MCP server runs in its
  container, with the same token and the same refusal when another job is running.
- **FR-017**: Publishing MUST stay outside the containers: the skill does it on the host with the
  user's own `gh`. No GitHub token may enter a container.
- **FR-018**: The API and the MCP server MUST keep the endpoints and tools they have today.

## Edge cases

- **Source missing or degraded:** unchanged: grey and "not measured" on both products (FR-013).
- **Laboratory off:** the public laboratory says that no measure ran, not that all is well (FR-006).
- **Snapshot older than 24 hours:** the existing banner says so on every page (FR-004).
- **Installation without internet:** the map works; the links to the public site do not open.
- **Export during a sweep:** it fails and the site of the day before stays online, as today.

## Success criteria

- **SC-001**: On the published site, each menu entry opens with no error in the console and no request
  outside the site, map tiles and fonts. Read with a browser on every entry, in Italian and English.
- **SC-002**: The JavaScript of the Docker image is smaller than today's, and no text of the removed
  pages is found in it. Read from the build output.
- **SC-003**: From Claude, through the container's MCP server: cycle, export and publication succeed,
  and `manifest.json` online carries the new date.
- **SC-004**: The package stays under the 300 MB cap (202.6 MB on 2026-12-27).
- **SC-005**: `make check`, the SPA tests and CI are green. No test is loosened: tests about moved
  pages move with them.

## Invariants touched

| Row in `CLAUDE.md` | How this change respects it |
|---|---|
| Frontend = Vite, and no user auth | One SPA, two builds. No login |
| Three roles, boundaries tested in CI | Services keep their roles; the API gains no logic |
| MCP admin tools are token-gated | FR-016 keeps the token |
| Region texts come from outside | Publishing is still not an MCP tool (FR-017) |
| «Non misurato» non è «nessun pericolo» | FR-006, FR-013 |
| Copernicus attribution stays | On both products (FR-013) |
| Risk palette | Unchanged |

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| One SPA, two builds, two lists of routes | Shared map and cards; the build must leave pages out | **Proposed** |
| Two separate frontends | Clean split, but the map is maintained twice | Rejected |
| Only hide menu entries in Docker | Quick, but the image still carries everything | Rejected: the user wants only the operating part |

## Non-goals

- New scores, thresholds, alerts or data sources.
- Language models inside Limen. `lab-agents` stays off without a key, as today.
- Removing anything from the API or the MCP server.

## Assumptions

- "All the workers" means `core` and the laboratory worker. On the Mac that computes, the laboratory
  worker is switched on so that the public laboratory has measures to show, after checking its memory
  and that the hourly cycle stays within its time.
- Sources, weather, sensors guide and integrations stay on the public site, under Data and Wiki.
  Live weather status is part of the state of the installation.

## Open points

- None.
