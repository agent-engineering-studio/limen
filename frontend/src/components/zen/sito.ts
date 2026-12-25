/** Segna il sito pubblico su `<html>`: è lì che `demo-zen.css` si applica. */
export function segnaSito(demo: boolean): void {
  if (demo) document.documentElement.dataset.sito = "pubblico";
}
