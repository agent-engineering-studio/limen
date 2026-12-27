# Installing and running Limen

**This site shows a snapshot of the data. For data that is always fresh and computed by you, install Limen on your computer or on a server.** It is free and open. You need no key to start.

> Limen is not an official warning system. For warnings, rely on the bulletins of the Italian Civil Protection and of your municipality.

## Public site or installation?

| | Public site | Installed Limen |
|---|---|---|
| What it is for | looking at the map and learning how it works | working with the data every day |
| The data | the last published snapshot | recomputed every hour |
| The regions | those in the snapshot | those you choose |
| Querying the data | no | yes, from the API, Claude or QGIS |
| The pages | all of them: map, analysis, laboratory, wiki, data | map, state of the installation, regions; for the rest it opens the public site |
| Alerts | the list only | Telegram, email, MQTT, webhook |

## What you need

- **A Linux computer or a Mac.** Linux needs Docker with Compose. A Mac only needs Homebrew: Limen can use its own virtual machine, separate from Docker Desktop.
- **Disk space.** The initial check asks for at least 80 GB free, even for a single region: the terrain model is one file for the whole of Italy and takes about 34 GB. An external disk is fine.
- **Memory.** With less than 16 GB, choose just a few regions.
- **An internet connection.** The first data download is long.

## Installing on a Mac

With the data on an external disk, which must be in APFS format:

```
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --disco /Volumes/NAME --regioni puglia,basilicata --meteo autonomous
```

Write `--disco interno` to keep everything on the Mac's own disk. Limen never formats a disk: if the format is wrong, it stops and says so.

To turn it on and off:

- `scripts/mac.sh avvia` starts the services that do the computing, the map and the server for Claude. At the end it prints the two addresses to open.
- `scripts/mac.sh stato` shows what is running and the space left.
- `scripts/mac.sh ferma` stops everything. Always use it before unplugging the disk.

If the disk is not connected, Limen does not start: this way it never writes data in the wrong place.

## Installing on a Linux server

```
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --regioni puglia,basilicata --meteo autonomous
```

Add `--dominio limen.example.org` to publish it with an automatic HTTPS certificate. The domain must already point to the server, and ports 80 and 443 must be reachable.

The other ports stay visible only from the machine itself. This is on purpose: Docker bypasses the `ufw` firewall, so do not open them to everyone for convenience.

## Opening the map

At the end the installation prints the address. Without a domain it is `https://localhost`; if another program already uses that port, it picks a free one, for example `https://localhost:8443`.

The first time, the browser warns that it does not know the certificate: this is normal, Limen created it on this computer. The installation also prints the command to make it trusted.

## The configuration file

The settings live in a text file, `.env`. The installation creates it for you. A `#` at the start of a line means that line is off.

| Variable | What it is for |
|---|---|
| `INSTALLAZIONE__REGIONI` | the regions to compute; `tutte` for the whole of Italy |
| `DATA_ROOT` | the folder of all the data |
| `OPENMETEO__PROFILE` | `autonomous`, recommended, uses a weather service of your own; `public` the public one, which has a daily limit and does not give the rain history: landslides flag more, even under clear skies |
| `COPERNICUS__EWDS_KEY` | the free key for river data |
| `FIRMS_MAP_KEY` | the free key for fires seen by satellites |
| `WEKEO__USERNAME`, `WEKEO__PASSWORD` | the free [WEkEO](https://wekeo.copernicus.eu/register) account for the 2024 sealed-soil map; accept the data licence on their site. Without it, rain does not weigh more on built-up areas |
| `LLM__PROVIDER` | `none`: Limen calls no AI model |
| `MCP_ADMIN_TOKEN` | the secret word for the commands that start computations; empty, they stay off |

The advanced options are split by topic in the [`env` folder](https://github.com/agent-engineering-studio/limen/tree/main/env): notifications, weather, backup, sensors and more. Copy only the files you need. If a variable is in two files, `.env` wins.

Keys are secret: keep them only in these files, never in a chat or a repository. The [Sources](#/fonti) page explains how to get each dataset and each key.

## Loading the data

The installation already prepares everything by itself, the first time, in this order:

1. it creates the database tables;
2. it splits the regions into one-kilometre cells;
3. it downloads terrain, land use, geology and hazard maps;
4. it brings these data into the cells, links them to the municipalities and loads past landslides (floods arrive the following night);
5. it calibrates the computations and rebuilds the history of rain and fires, if you use `--meteo autonomous`.

The first two steps take a few minutes. The others go on in the background, even for many hours, mostly for the terrain model; until then landslides are grey, «not measured». The page the installation points you to at the end tells how far they are.

To redo a load or add data by hand you also need [uv](https://docs.astral.sh/uv/), the program that starts Python:

```
scripts/init_data.sh
```

If only the computation on data already downloaded stopped, `docker exec limen-core limen data process` is enough.

You can stop it and run it again: it skips what is already done. If a source does not answer, it goes on with the others. To see what has been loaded and what is missing:

```
docker exec limen-core limen data-status
```

On a Mac, first type `eval "$(scripts/mac.sh ambiente)"`, so that `docker` talks to Limen's machine.

> Missing data does not mean "no hazard". Cells that cannot be computed are grey on the map: "not measured".

To add a region later, change `INSTALLAZIONE__REGIONI` and run the command again.

## What updates by itself

| When | What happens |
|---|---|
| every hour | a new computation for landslides, floods and wildfires |
| four times a day | the forecast at 24, 48 and 72 hours |
| every night | maintenance, checks and backup |

The research laboratory, which measures how often the models are right, is already on under Linux. On a Mac it is off because it uses up to 3 GB more memory: to turn it on, write `LIMEN_LAB=1` in the `.env` and run `scripts/mac.sh avvia` again.

The computer must stay on. If it is off, the map shows the last computation, with its date.

The wildfire part needs history: the installation rebuilds the past days, and `docker exec limen-core limen fwi-backfill` does it again. Without it, its indices take about a month to settle.

## Using the data

- **From the map.** Click a cell or search for a municipality.
- **From a program.** The API is public and read-only; the full list is at `/docs` on your installation. Examples are in [Integrations](#/integrazioni).
- **From Claude.** Limen has an MCP server, a connection for AI assistants. Claude reads the data and answers your questions, with no keys inside Limen. It cannot change a score. The [guide to connect it](https://github.com/agent-engineering-studio/limen/blob/main/docs/claude-mcp.md) (in Italian) has the commands ready.

## Publishing a static copy

On a Mac with the data on an external disk you can publish your own snapshot of the data on GitHub Pages, as the public site does:

- `scripts/refresh.sh` does everything: backup, up-to-date data, snapshot, checks, publication.
- `scripts/refresh.sh --prova` prepares and checks the snapshot without publishing it. Claude can do it too, with the `tool_export` tool.
- `scripts/refresh.sh --pubblica` publishes the last snapshot that passed the checks, if it is less than 24 hours old.

Publication only happens from the computer, never from a container: the GitHub token is not in there.

## Backup and restore

Almost all the data can be downloaded or computed again. The backup saves the rest: verified events, wildfire history, alerts, sensor data.

If you do not name an external store, the installation creates one on the same machine. **It protects against mistakes, not against a broken disk:** set `LIMEN_BACKUP_DIR` to a different disk, or use an external store with the `BACKUP__` variables.

```
docker exec limen-core limen backup
docker exec limen-core limen backup list
```

The first command makes a backup now, the second lists the complete ones. On a Mac, first type `eval "$(scripts/mac.sh ambiente)"`, so that `docker` talks to Limen's machine.

A restore replaces the current data, so everything must be stopped first. The steps are in the [runbook](https://github.com/agent-engineering-studio/limen/blob/main/docs/runbook.md) (in Italian).

## If something goes wrong

| What you see | What to check |
|---|---|
| Limen does not start on a Mac | is the external disk connected? `scripts/mac.sh stato` |
| the map is empty | the first map comes after the first computation, within an hour; then look at `docker exec limen-core limen data-status` |
| many grey cells | data is missing, often the weather: `scripts/openmeteo_sync.sh --check` |
| floods look the same everywhere | the flood hazard maps are missing: run `scripts/load_static_data.sh` again |
| a service keeps restarting | read its messages: `scripts/stack.sh compose logs -f core` |

No answer here? Open an [issue on GitHub](https://github.com/agent-engineering-studio/limen/issues), without pasting keys or passwords.

## Learn more

- [How it works](#/come-funziona) and [The algorithms](#/algoritmi)
- [Installing on a server, in detail](https://github.com/agent-engineering-studio/limen/blob/main/docs/deployment.md)
- [Publishing a site like this one](https://github.com/agent-engineering-studio/limen/blob/main/docs/demo.md)
- [The code](https://github.com/agent-engineering-studio/limen), under the EUPL-1.2 licence
