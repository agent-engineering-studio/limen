# shellcheck shell=bash
# Un tetto di tempo per un comando (macOS non ha `timeout`). Da includere.
#
#   entro SECONDI COMANDO…    il codice del comando, o 124 se scade
#
# Non basta un `alarm` prima di `exec`: gh e docker ignorano quel segnale, e i
# figli sopravvivrebbero al padre. Qui il comando ha un gruppo suo, e si ferma tutto.
entro() {
  perl -e '
    my $t = shift; my $p = fork // die "$!\n";
    if (!$p) { setpgrp; exec @ARGV or do { warn "$!\n"; exit 127 } }
    my $ferma = sub { kill "TERM", -$p; sleep 2; kill "KILL", -$p; exit shift };
    $SIG{ALRM} = sub { $ferma->(124) };
    $SIG{TERM} = $SIG{INT} = $SIG{HUP} = sub { $ferma->(143) };
    alarm $t; waitpid $p, 0;
    exit($? & 127 ? 128 + ($? & 127) : $? >> 8)' "$@"
}
