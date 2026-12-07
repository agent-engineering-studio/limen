import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import LabBenchmark, {
    intervallo,
    obiettivoRaggiunto,
} from "../components/LabBenchmark";
import { scheda } from "../components/LaboratorioPage";
import { defaultApiClient } from "../lib/api-client";
import { render } from "../test-utils";
import type { BenchmarkLab, LetturaMotore } from "../types";

const MOTORE: LetturaMotore = {
    soglia_calibrata: 0.4123,
    carico_in_calibrazione: 0.0998,
    a_carico: {
        soglia: 0.4123,
        eventi: 40,
        verificabili: 38,
        colti: 30,
        recall: 0.79,
        carico: 0.096,
        far: 0.6,
        pr_auc: 0.31,
        comuni_giorno: 1000,
    },
    recall_a_carico: { stima: 0.79, basso: 0.65, alto: 0.9 },
    recall_certa_a_carico: { stima: 0.61, basso: 0.5, alto: 0.72 },
    pubblica: null,
    note: [],
};

const FINITO: BenchmarkLab = {
    id: 35,
    nome: "#826 Benchmark frane",
    pericolo: "landslide",
    stato: "finito",
    finito_at: "2026-12-08T10:00:00Z",
    decisione: null,
    metriche: {
        pericolo: "landslide",
        motori: { "V1-era5": MOTORE },
        confronti: {},
    },
};

afterEach(() => vi.restoreAllMocks());

describe("pure", () => {
    it("non misurato è un trattino, mai zero", () => {
        expect(intervallo(undefined)).toBe("—");
        expect(intervallo({ stima: null, basso: null, alto: null })).toBe("—");
        expect(intervallo({ stima: 0.5, basso: 0.4, alto: 0.6 })).toBe(
            "50.0 % [40.0 % – 60.0 %]",
        );
    });

    it("l'obiettivo si legge sulla recall con anticipo dimostrato", () => {
        expect(obiettivoRaggiunto(MOTORE)).toBe(false);
        expect(
            obiettivoRaggiunto({
                ...MOTORE,
                recall_certa_a_carico: { stima: 0.92, basso: 0.85, alto: 0.97 },
            }),
        ).toBe(true);
        expect(
            obiettivoRaggiunto({ ...MOTORE, recall_certa_a_carico: undefined }),
        ).toBeNull();
    });

    it("la scheda viene dall'hash", () => {
        expect(scheda("#/laboratorio")).toBe("esperimenti");
        expect(scheda("#/laboratorio/benchmark")).toBe("benchmark");
    });
});

describe("LabBenchmark", () => {
    it("mostra benchmark, registro vuoto e parametri in vigore", async () => {
        vi.spyOn(defaultApiClient, "getBenchmarkLab").mockResolvedValue({
            benchmark: [
                FINITO,
                {
                    ...FINITO,
                    id: 36,
                    nome: "in coda",
                    stato: "in_coda",
                    metriche: null,
                },
            ],
        });
        vi.spyOn(defaultApiClient, "getCalibrazioniLab").mockResolvedValue({
            landslide: {
                model_version: "limen-deterministic-v1.1",
                sha256_yaml: "a".repeat(64),
                parametri: { weights: { s: 0.4 } },
            },
        });
        vi.spyOn(defaultApiClient, "getApplicazioniLab").mockResolvedValue({
            applicazioni: [],
            nota: "non ancora attiva",
        });
        render(<LabBenchmark />);
        await waitFor(() =>
            expect(
                screen.getByText("#826 Benchmark frane"),
            ).toBeInTheDocument(),
        );
        expect(
            screen.getByText("61.0 % [50.0 % – 72.0 %]"),
        ).toBeInTheDocument();
        expect(screen.getByText("non raggiunto")).toBeInTheDocument();
        expect(
            screen.getByText(/in_coda: non ancora misurato/),
        ).toBeInTheDocument();
        expect(
            screen.getByText(/Nessun parametro è stato cambiato/),
        ).toBeInTheDocument();
        expect(screen.getByText("aaaaaaaaaaaa")).toBeInTheDocument();
    });
});
