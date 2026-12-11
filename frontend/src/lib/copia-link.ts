/** Copia l'indirizzo della pagina: l'hash porta già lo stato della mappa
 *  (`lib/map-state`), quindi l'URL corrente è il link da condividere. */
export function copiaIndirizzo(): Promise<"ok" | "fallita"> {
  const scritto = navigator.clipboard?.writeText(window.location.href);
  if (!scritto) return Promise.resolve("fallita");
  return scritto.then(
    () => "ok" as const,
    () => "fallita" as const,
  );
}
