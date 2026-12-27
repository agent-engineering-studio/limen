import { render, screen, waitFor } from "../test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { getEdificiSensibili, config } = vi.hoisted(() => ({
  getEdificiSensibili: vi.fn(),
  config: { demo: false },
}));
vi.mock("../lib/api-client", () => ({ defaultApiClient: { getEdificiSensibili } }));
vi.mock("../lib/env", async (vero) => {
  const m = await vero<typeof import("../lib/env")>();
  return { ...m, config: new Proxy(m.config, { get: (o, k) => (k === "demo" ? config.demo : Reflect.get(o, k)) }) };
});

import EdificiSensibili, { contaEdifici } from "../components/EdificiSensibili";
import type { EdificiSensibiliCaricati, TipoEdificio } from "../types";

const e = (tipo: TipoEdificio, cell_id: string | null) => ({ tipo, nome: null, lon: 16, lat: 41, cell_id });
const DATI: EdificiSensibiliCaricati = {
  disponibile: true,
  caricato: "2026-12-27T18:00:00Z",
  licenza: "ODbL",
  attribuzione: "© OpenStreetMap contributors",
  edifici: [e("school", "a"), e("school", "a"), e("school", "b"), e("hospital", "b"), e("school", "c"), e("school", null), e("fire_station", "d")],
  classi: [
    { cell_id: "a", hazard: "landslide", level: "High", measured: true },
    { cell_id: "b", hazard: "landslide", level: "VeryHigh", measured: true },
    { cell_id: "c", hazard: "landslide", level: "None", measured: false },
    { cell_id: "d", hazard: "landslide", level: "Low", measured: true },
    { cell_id: "a", hazard: "flood", level: "Low", measured: true },
  ],
};
const mostra = () => render(<EdificiSensibili istatCode="072006" pericoli={["landslide"]} />);

beforeEach(() => {
  config.demo = false;
  getEdificiSensibili.mockReset();
});

describe("contaEdifici", () => {
  it("conta le classi alte e tiene a parte ciò che non è misurato", () => {
    expect(contaEdifici(DATI, "landslide")).toEqual({
      alte: { school: 3, hospital: 1, fire_station: 0 },
      nonMisurati: 2,
    });
  });
  it("una cella senza valutazione per quel pericolo non è una cella calma", () => {
    expect(contaEdifici(DATI, "flood").nonMisurati).toBe(5);
  });
});

describe("EdificiSensibili", () => {
  it("dice quanti edifici, i non misurati, i limiti e la fonte", async () => {
    getEdificiSensibili.mockResolvedValue(DATI);
    mostra();
    expect(await screen.findByText(/3 scuole e 1 ospedale in celle di classe alta o molto alta; 2 in celle non misurate/)).toBeInTheDocument();
    expect(screen.getByText(/può essere incompleta\. La classe è della cella di 1 km/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /© OpenStreetMap contributors \(ODbL\)/ })).toHaveAttribute("href", "https://www.openstreetmap.org/copyright");
  });

  it("tutto non misurato non diventa «nessuno in classe alta»", async () => {
    getEdificiSensibili.mockResolvedValue({ ...DATI, classi: [] });
    mostra();
    expect(await screen.findByText(/7 in celle non misurate/)).toBeInTheDocument();
    expect(screen.queryByText(/nessuno di quelli/)).toBeNull();
  });

  it("nessuna classe alta si dice, senza prometterlo", async () => {
    getEdificiSensibili.mockResolvedValue({ ...DATI, edifici: [e("school", "d")] });
    mostra();
    expect(await screen.findByText(/nessuno di quelli in celle misurate è in celle di classe alta/)).toBeInTheDocument();
  });

  it("quasi tutto non misurato: la frase vale solo per gli edifici misurati", async () => {
    getEdificiSensibili.mockResolvedValue({ ...DATI, edifici: [e("school", "d"), e("school", "c"), e("school", null)] });
    mostra();
    expect(
      await screen.findByText(/nessuno di quelli in celle misurate è in celle di classe alta o molto alta; 2 in celle non misurate/),
    ).toBeInTheDocument();
  });

  it("caricato ma senza edifici è diverso da non caricato", async () => {
    getEdificiSensibili.mockResolvedValue({ ...DATI, edifici: [], classi: [] });
    mostra();
    expect(await screen.findByText(/non ne segna in questo comune/)).toBeInTheDocument();
  });

  it.each([
    ["non caricato", () => Promise.resolve({ ...DATI, disponibile: false, edifici: null, classi: null })],
    ["errore", () => Promise.reject(new Error("500"))],
  ])("%s: dato non disponibile, nessun numero", async (_n, risposta) => {
    getEdificiSensibili.mockImplementation(risposta);
    mostra();
    expect(await screen.findByText(/dato non disponibile/)).toBeInTheDocument();
  });

  it("sul sito pubblico non chiede e non mostra niente", async () => {
    config.demo = true;
    mostra();
    await waitFor(() => expect(getEdificiSensibili).not.toHaveBeenCalled());
    expect(screen.queryByText(/ospedali/)).toBeNull();
  });
});
