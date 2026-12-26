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

## Acceptance testing

Before we call it a first version, Limen has to pass eleven tests: installing from scratch, data, map, answers to Claude, failures, restore and security. The tests, the pass criteria and the results are in [the acceptance plan](./docs/collaudo.md) (in Italian).

## Free accounts for the data

Limen starts without any key. Some Copernicus and NASA data are open and free, but can only be downloaded with an account. Credentials go in the `.env` file, never in a chat or in the repository.

| Data | Sign-up | Variables in `.env` |
|---|---|---|
| River discharge (GloFAS) | [Copernicus EWDS](https://ewds.climate.copernicus.eu/how-to-api) | `COPERNICUS__EWDS_KEY` |
| Fires seen by satellites | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/api/map_key/) | `FIRMS_MAP_KEY` |
| Sealed soil (flooding in towns) | [WEkEO](https://wekeo.copernicus.eu/register) | `WEKEO__USERNAME`, `WEKEO__PASSWORD` |

For WEkEO: fill in the form, confirm with the link you receive by email, then write the username and password in `.env`, the password in single quotes. On the WEkEO site also accept the licence of the Copernicus land data: without it the download is refused.

Limen supports decisions. Its results are estimates, **not official Civil Protection warnings**.

Contains modified Copernicus Emergency Management Service information, 2026. Map © OpenStreetMap contributors. All sources and licences are in the [manual](./docs/manual.md#licences-and-attribution). The code is released under [EUPL-1.2](./LICENSE).
