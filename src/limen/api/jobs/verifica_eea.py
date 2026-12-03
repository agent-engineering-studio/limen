"""Una volta al giorno, se l'ImageServer dell'EEA risponde.

Dall'EEA (via ``imageserver-export``) arrivano l'impermeabilizzazione e
l'acqua temporanea dell'alluvione, ma solo quando qualcuno lancia l'ingest:
le sue chiamate non passano da :func:`limen.integrations._http.fetch_with_retry`
e la pagina «Salute» non ne saprebbe nulla. Il 3 dicembre 2026 il servizio
rispondeva 503 su ogni host ``discomap`` con una pagina HTML di «Temporary
disruption»: un ingest lanciato quel giorno sarebbe fallito senza che nessuno
l'avesse visto arrivare.

Una richiesta sola, la descrizione di un layer (``?f=json``, pochi KB), senza
ritentare: è una sonda, e domani ci riprova. Conta come raggiungibile solo un
200 che è JSON e non un errore ArcGIS: una pagina di manutenzione può anche
arrivare con 200.
"""

from __future__ import annotations

from typing import Any

import httpx

from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_VERIFICA_EEA
from limen.integrations import salute
from limen.integrations._http import SharedHttpClient
from limen.integrations.imperviousness.fetch import CLMS_IMD_2018_URL

#: La sonda non aspetta quanto un download.
TIMEOUT_S = 30.0


def esito(risposta: httpx.Response) -> str | None:
    """``None`` se la risposta è la descrizione del layer, altrimenti l'errore in italiano."""
    if risposta.status_code != 200:
        return salute.messaggio(stato_http=risposta.status_code)
    try:
        dati = risposta.json()
    except ValueError:
        return (
            "La fonte risponde con una pagina e non con dati: servizio sospeso o in manutenzione."
        )
    if not isinstance(dati, dict) or "error" in dati:
        return "La fonte risponde con un errore ArcGIS invece della descrizione del layer."
    return None


async def verifica_eea(client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Interroga l'EEA, annota l'esito per la pagina «Salute» e lo restituisce come metriche."""
    cli = client or await SharedHttpClient.get()
    try:
        risposta = await cli.get(CLMS_IMD_2018_URL, params={"f": "json"}, timeout=TIMEOUT_S)
    except httpx.HTTPError as exc:
        errore: str | None = salute.messaggio(eccezione=exc)
        stato: int | None = None
    else:
        errore = esito(risposta)
        stato = risposta.status_code
    salute.annota(CLMS_IMD_2018_URL, errore=errore)
    metriche: dict[str, Any] = {"raggiungibile": errore is None, "stato_http": stato}
    if errore is not None:
        # Un avviso e non un errore: il job ha fatto il suo lavoro, è la fonte a mancare.
        metriche |= {"status": "warn", "avvisi": [errore]}
    return metriche


async def run_verifica_eea(deps: AppDependencies) -> dict[str, Any]:  # noqa: ARG001
    # La riga con lo scope porta l'esito (e l'avviso) nelle metriche di `job_runs`:
    # quello che `track_job` scrive attorno sa solo che il job è finito.
    async with tracked(JOB_VERIFICA_EEA, scope="eea") as metrics:
        metrics.update(await verifica_eea())
        return dict(metrics)
