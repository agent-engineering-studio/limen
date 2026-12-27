# Limen

**Where in Italy could the ground slide, the water rise or the woods burn, now and in the next 72 hours?**

[Italiano](./README.it.md)

<a href="https://agentengineering.it/limen/"><img src="docs/images/open-map.svg" alt="Open the map" height="52"></a>

Limen looks at Italy one square kilometre at a time and estimates how exposed each square is to landslides, floods and wildfires. It uses public data and written formulas, so every number can be explained: click a square and you see whether it was the rain, the slope or the river.

<img src="docs/images/screenshots/map-italy.webp" alt="The public map: the whole of Italy coloured by estimated landslide hazard, one colour per region" width="100%">

The official warnings give one colour to a whole zone, often dozens of municipalities. Limen tries to say where inside the zone, why, and what comes next.

<img src="docs/images/screenshots/map-flood-forecast.webp" alt="Zoomed into north-western Tuscany: the 1 km cells where flooding is estimated above threshold in 72 hours" width="100%">

The public map shows a snapshot of the data, with its date. Next to it, the same site explains how the calculations work, which data they need, where to get them and how to install Limen on your own computer.

<img src="docs/images/screenshots/wiki.webp" alt="The wiki: where to start for citizens, municipal technicians and developers" width="100%">

## Use it on your computer

You need a Mac or a Linux computer with at least 80 GB free. Limen is free and starts without keys.

**1. Install.** Choose the regions you care about. On a Mac:

```sh
git clone https://github.com/agent-engineering-studio/limen.git
cd limen
./scripts/installa.sh --disco interno --regioni puglia,basilicata --meteo autonomous
```

`--disco interno` means the internal disk; for an external one write `--disco /Volumes/NAME`. On Linux leave that option out. The first run downloads a lot of data: it can take hours.

**2. Open the map.** At the end the installer prints the address, usually `https://localhost`. Pick landslides, flooding or wildfire, search for a municipality, click a square to see why it has that colour.

**3. Ask Claude.** With [Claude Code](https://code.claude.com/docs) on the same computer:

```sh
claude mcp add --scope user --transport http limen http://127.0.0.1:8766/mcp
```

Then ask, for example: "With Limen, what is the situation in Potenza today?" or "Which municipalities in Puglia are most at risk, and why?". Claude reads the data and cannot change the scores.

The server for Claude starts with the rest. To check the connection, type `/mcp` inside Claude Code. To turn everything on and off:

| | On | Off |
|---|---|---|
| Mac | `scripts/mac.sh avvia` | `scripts/mac.sh ferma` |
| Linux | `make up` | `make down` |

Claude only reads. The few tools that start a computation or save something are off until you write `MCP_ADMIN_TOKEN` in `.env`. The details are in the [installation guide](./docs/guida/installare.en.md) and in the [guide for Claude](./docs/claude-mcp.md) (in Italian).

## Documentation

All the documentation, sorted by question, is in the [Limen wiki](./docs/README.md) (mostly in Italian).

## Acceptance testing

Before we call it a first version, Limen has to pass eleven tests: installing from scratch, data, map, answers to Claude, failures, restore and security. The tests, the pass criteria and the results are in [the acceptance plan](./docs/collaudo.md) (in Italian).

## Free accounts for the data

Limen starts without any key. Some Copernicus and NASA data are open and free, but can only be downloaded with an account. Credentials go in the `.env` file, never in a chat or in the repository.

| Data | Sign-up | Variables in `.env` |
|---|---|---|
| River discharge (GloFAS) | [Copernicus EWDS](https://ewds.climate.copernicus.eu/how-to-api) | `COPERNICUS__EWDS_KEY` |
| Fires seen by satellites | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/api/map_key/) | `FIRMS_MAP_KEY` |
| Sealed soil (flooding in towns) | [WEkEO](https://wekeo.copernicus.eu/register) | `WEKEO__USERNAME`, `WEKEO__PASSWORD` |
| Sentinel images (optional, for now only for measurements) | [Copernicus Data Space](https://dataspace.copernicus.eu/) | a file, named by `LIMEN_CDSE_SECRET_FILE` |

For WEkEO: fill in the form, confirm with the link you receive by email, then write the username and password in `.env`, the password in single quotes. On the WEkEO site also accept the licence of the Copernicus land data: without it the download is refused.

## Copernicus data

Much of the data comes from [Copernicus](https://eu-space.europa.eu/), the European Union programme that observes the Earth: river discharge, burnt areas, maps of past floods, land use, past rainfall. The programme is managed by the European Commission; the Copernicus trade marks are owned by the European Union. Limen is an independent project: using these data does not mean that the European Union endorses it.

Limen supports decisions. Its results are estimates, **not official Civil Protection warnings**.

Contains modified Copernicus Emergency Management Service information, 2026. Map © OpenStreetMap contributors. All sources and licences are in the [manual](./docs/manual.md#licences-and-attribution). The code is released under [EUPL-1.2](./LICENSE).
