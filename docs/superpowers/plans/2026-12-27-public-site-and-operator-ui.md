# Public site and operator UI: implementation plan

> **For agentic workers:** steps use checkboxes. The tech lead owns tasks 1, 5 and 7; tasks 2, 3 and 4
> go to implementers in separate worktrees after task 1 is committed on `spec/public-site-operator-ui`.

**Goal:** one SPA, two builds: the public site with every page on the snapshot, the Docker UI with the
live map and the state of the installation; jobs and snapshot startable from the MCP container.

**Architecture:** `App` receives its pages from `src/pagine/prodotto.ts`. The default file exports the
operator pages; with `VITE_DEMO` Vite resolves it to the public list, so the other pages never enter the
bundle. A route the product does not have opens on the public site. The container runs the same
`scripts/refresh.sh` as the host, in a reduced mode.

**Tech stack:** Vite 8, React 19, Mantine 9, Vitest; bash; Python 3.12; Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-27-public-site-and-operator-ui-design.md`

## Global constraints

- Texts in Italian and English through `testi(...)`; no new dependency; no threshold or score changes.
- «Not measured» is never calm: an unread or uncomputed list says so.
- Endpoints, MCP tools and exported fields do not change (FR-007, FR-018).
- No GitHub token in a container. No test loosened: tests about moved pages move with them.
- `#/installazione?token=…` never leaves the installation.

## Review focus

- Link opened directly to a removed route, with a query: same route on the public site, query kept.
- Click on a link to a removed route inside the map: new tab, the map stays where it was.
- Public site address set empty by Docker: the default is used.
- Two jobs at once, one on the host and one in the container: the second refuses.
- Container killed during a job: the next run is not blocked forever.

---

### Task 1: two lists of pages, menus and redirects

Covers: FR-001, FR-002, FR-003, FR-004, FR-008, FR-009, FR-011, FR-012, FR-013, FR-014, SC-002

**Files:** create `frontend/src/pagine/{tipi,operative,pubbliche,prodotto}.ts(x)`,
`frontend/src/lib/sito-pubblico.ts`, `frontend/src/components/RegistraSensorePage.tsx`; modify `App.tsx`,
`AppNav.tsx`, `HomePage.tsx`, `lib/navigation.ts`, `lib/env.ts`, `vite.config.ts`, `InstallazionePage.tsx`,
`zen/PiePagina.tsx`, `Dockerfile`, `docker-compose.frontend.yml`, `env/network.env.example`.

**Interfaces produced:**

- `type Pagine = Partial<Record<Page, () => JSX.Element>>`; `PAGINE: Pagine` from `pagine/prodotto`.
- Operator pages: `installazione`, `meteo`, `regioni`, `sensori` (registration only), `privacy`;
  `dashboard` is always in `App`; `home` and unknown routes open the map.
- `config.publicSiteUrl` from `VITE_PUBLIC_SITE_URL`, default `https://agentengineering.it/limen/`.
- `indirizzoPubblico(hash: string): string`; `apriSulSitoPubblico(pagine: Pagine, hash: string): string | null`,
  the address when the product does not have the page, else `null`. In the public build always `null`.

- [ ] Tests (`src/__tests__/prodotti.test.tsx`): menu entries and order of both products; every public entry
  has a page; `#/come-funziona/in-breve` and `#/laboratorio?x=1` give the public address with the hash
  kept; `#/installazione?token=abc`, `#/dashboard?cella=…`, `#/regioni` and `""` give `null`; a click on a
  removed route calls `window.open` and not the hash; an empty variable gives the default address.
- [ ] Implement; the build of the operator bundle fails if a module of a removed page or its text enters it
  (plugin in `vite.config.ts`, list of files, `generateBundle`).
- [ ] Both builds pass: `npm run build` and `VITE_DEMO=1 npx vite build --base=/limen/`; compare sizes.

### Task 2: notifications from the snapshot

Covers: FR-005, FR-006, FR-009

**Files:** `NotificationsPage.tsx` (public only), new `StatoBot.tsx` (the live state of the bot, moved from
it and shown in `InstallazionePage`), `NotificationsPage.test.tsx`, new `StatoBot.test.tsx`.

- Sources: `getComuniAlerts` for hazard × horizon 24/48/72 (municipalities over the threshold),
  `getForecastAlerts({ sinceHours: 72 })` (notices sent, region when there is no municipality),
  `getForecastSchedule` (did the run succeed).
- [ ] Tests: a row shows municipality, hazard, horizon; empty with a successful run says that no
  municipality is over the threshold; empty with no successful run, or a failed read, says that it was not
  computed; municipalities not measured are counted, never dropped in silence; the page has the steps to
  turn on the bot; no text contains `chat_id` or a token value.
- [ ] Implement; `npx vitest run` on the two files.

### Task 3: exports of a municipality from the map

Covers: FR-010

**Files:** new `EsportaComune.tsx`, new `lib/workspace-hooks.ts` (hooks moved from `WorkspacePage.tsx`),
`ComuniBoard.tsx`, `App.tsx` side panel link, tests `EsportaComune.test.tsx`.

- `EsportaComune({ comune }: { comune: ComuneRisk }): JSX.Element`: CSV, GeoJSON, PDF. In the public build
  `ComuniBoard` keeps `FissaNelWorkspace`; it must not import `WorkspacePage` in the operator build.
- [ ] Tests: CSV and GeoJSON have the same content as the workspace export of one municipality; the PDF
  link is `dossierPdfUrl(config.apiUrl, [istat])`; events not readable ⇒ the export says so on screen;
  the side panel links to `#/regioni`.
- [ ] Implement; run the workspace, board and new tests.

### Task 4: cycle and snapshot from the MCP container

Covers: FR-016, FR-017, FR-018

**Files:** `scripts/refresh.sh`, `src/limen/mcp/lavori.py`, `infra/docker/Dockerfile.api`,
`docker-compose.backend.yml` (service `mcp`), `scripts/stack.sh`, `tests/unit/test_refresh_sh.py`,
`tests/unit/test_mcp_ciclo.py`.

- `LIMEN_NEL_CONTAINER=1` (set by compose on `mcp`): only `--dati` and `--prova`; no `stack.sh`, Docker,
  backup, `gh`; `DEMO=/var/lib/limen/demo`, logs in `$DEMO/log`; any other mode exits 64.
- The host folder is `$LIMEN_DISCO_DATI/limen/demo`, or `DATA_ROOT/demo` without that disk: `stack.sh`
  exports it as `LIMEN_FOTO_DIR`. A folder that is not writable stops with a `FERMO` line.
- Lock: `.refresh.lock/{pid,dove}`, `dove` = `host` or `container`. The owner touches `battito` every
  minute. From the other side the lock is stale after 5 minutes without a beat; on the same side the
  process check stays as today.
- A snapshot that passed the checks gets `.pronta`. `scripts/refresh.sh --pubblica` (host only) publishes the
  newest one with that mark and marks the site as done; none ⇒ exit 1.
- [ ] Tests: the two modes in the container without `docker` or `gh` on the path; refusal of the default
  mode; lock of the other side with a fresh and an old beat; `--pubblica` picks the newest ready snapshot
  and refuses an incomplete one; `avvia` finds the script in the image path.
- [ ] Implement, `shellcheck`, the two test files, `mypy`.

### Task 5: one setting for the laboratory worker

Covers: FR-015

**Files:** `scripts/mac.sh`, `tests/unit/test_installa_mac.py`, `env/lab.env.example`, install guide.

- `LIMEN_LAB=1` in the `.env` adds `lab` to the services of `mac.sh avvia`. On Linux it already starts with the
  stack. `lab-api` and `lab-agents` stay as they are.
- [ ] Test: with and without the setting. Then implement.

### Task 6: guides, skill and rules

Covers: FR-015, FR-017

**Files:** `docs/guida/installare(.en).md` and generated content, `docs/claude-mcp.md`, `docs/manual.md`,
`docs/manuale.md`, `.claude/skills/limen-refresh/SKILL.md`, `.claude/rules/frontend.md`, `CLAUDE.md` (frontend row).

- [ ] Two products, how to publish a snapshot made through MCP, the laboratory setting.

### Task 7: checks

Covers: SC-001, SC-003, SC-004, SC-005

- [ ] `make check`, SPA tests, both builds, `limen-converge code`, `invariant-reviewer`.
- [ ] Browser on both builds with today's snapshot, every menu entry, Italian and English: console errors
  and external requests.
- [ ] After the merge and only with the user's yes: rebuild the stack, switch on the laboratory watching memory and
  the time of the hourly cycle, then cycle, export and publication from Claude through the container.
