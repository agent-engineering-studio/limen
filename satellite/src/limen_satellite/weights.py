"""``python -m limen_satellite.weights CARTELLA``: scarica i pesi alla revisione fissata.

Quelli già presenti e giusti non si riscaricano; un file diverso dall'impronta si rifiuta.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import httpx

from limen_satellite.model import WEIGHTS, WeightsError, check_weights

log = logging.getLogger(__name__)
URL = "https://huggingface.co/{name}/resolve/{revision}/{file}"


def download(url: str, path: Path) -> None:
    part = path.with_name(path.name + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
        response.raise_for_status()
        with part.open("wb") as out:
            for chunk in response.iter_bytes(1 << 20):
                out.write(chunk)
    part.replace(path)


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for hazard, w in WEIGHTS.items():
        try:
            check_weights(folder, hazard)
            log.info("%s: already there", hazard)
            continue
        except WeightsError:
            pass
        for file in (w.config, w.file):
            download(URL.format(name=w.name, revision=w.revision, file=file), folder / file)
        check_weights(folder, hazard)
        log.info("%s: downloaded", hazard)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
