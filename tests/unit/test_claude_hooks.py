"""Gli hook di Claude Code (.claude/hooks): che cosa bloccano e che cosa lasciano passare.

Girano sul Python di sistema, da un altro processo: qui si lanciano allo stesso modo, su un
repository finto.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

RADICE = Path(__file__).parents[2]
HOOKS = RADICE / ".claude/hooks"
SISTEMA = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
MIGRAZIONE = "src/limen/data/migrations/001_a.sql"


class Repo:
    def __init__(self, radice: Path) -> None:
        self.radice = radice
        radice.mkdir()
        self.git("init", "-q", "-b", "main")
        self.scrivi(MIGRAZIONE, "SELECT 1;\n")
        self.scrivi("src/limen/api/a.py", "x = 1\n")
        self.commit("inizio")
        self.git("checkout", "-q", "-b", "lavoro")

    def git(self, *args: str) -> str:
        nome = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(
            ["git", "-C", str(self.radice), *nome, *args],
            check=True,
            capture_output=True,
            text=True,
            env=ambiente,
        ).stdout.strip()

    def scrivi(self, nome: str, testo: str) -> None:
        file = self.radice / nome
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(testo, encoding="utf-8")

    def commit(self, messaggio: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", messaggio)

    def lancia(self, script: str, *args: str, **evento: Any) -> subprocess.CompletedProcess[str]:
        ambiente = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(
            [SISTEMA, str(HOOKS / f"{script}.py"), *args],
            input=json.dumps({"cwd": str(self.radice), **evento}),
            capture_output=True,
            text=True,
            cwd=self.radice,
            env=ambiente,
            check=False,
        )

    def apri(self, comando: str = "gh pr create --fill") -> subprocess.CompletedProcess[str]:
        return self.lancia("pr_guard", tool_name="Bash", tool_input={"command": comando})

    def gate(self) -> None:
        albero = self.lancia("receipts", "tree").stdout.strip()
        assert self.lancia("receipts", "write", "gate", albero).returncode == 0

    def rivedi(self, nome: str, durante: str | None = None) -> None:
        evento = {"agent_type": nome, "agent_id": f"id-{nome}"}
        self.lancia("review_receipt", hook_event_name="SubagentStart", **evento)
        if durante is not None:
            self.scrivi("src/limen/api/a.py", durante)
            self.commit("durante la revisione")
        self.lancia("review_receipt", hook_event_name="SubagentStop", **evento)


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path / "repo")


def test_una_pr_di_codice_aspetta_gate_e_revisori(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    esito = repo.apri()
    assert esito.returncode == 2
    for manca in ("gate:", "invariant-reviewer", "bug-reviewer"):
        assert manca in esito.stderr
    repo.gate()
    repo.rivedi("invariant-reviewer")
    assert "invariant-reviewer" not in repo.apri().stderr
    repo.rivedi("bug-reviewer")
    assert repo.apri().returncode == 0


def test_solo_documenti_chiede_il_gate_e_nessun_revisore(repo: Repo) -> None:
    repo.scrivi("docs/a.md", "ciao\n")
    repo.commit("doc")
    assert "tier light" in repo.apri().stderr
    repo.gate()
    assert repo.apri().returncode == 0


@pytest.mark.parametrize(
    ("file", "livello", "revisore"),
    [
        ("CLAUDE.md", "normal", "invariant-reviewer"),
        (".claude/rules/x.md", "normal", "invariant-reviewer"),
        ("src/limen/config/hazards/flood.yaml", "top", "scoring-analyst"),
        ("src/limen/data/migrations/002_b.sql", "top", "migration-reviewer"),
        ("src/limen/notifications/base.py", "top", "bug-reviewer"),
    ],
)
def test_il_livello_viene_dai_file(repo: Repo, file: str, livello: str, revisore: str) -> None:
    repo.scrivi(file, "x\n")
    repo.commit("cambia")
    errore = repo.apri().stderr
    assert f"tier {livello}" in errore
    assert revisore in errore


def test_un_commit_dopo_il_gate_lo_annulla(repo: Repo) -> None:
    repo.scrivi("docs/a.md", "uno\n")
    repo.commit("doc")
    repo.gate()
    repo.git("commit", "-q", "--amend", "-m", "altro messaggio")
    assert repo.apri().returncode == 0
    repo.scrivi("docs/a.md", "due\n")
    repo.commit("doc")
    assert "gate:" in repo.apri().stderr


def test_nessuna_ricevuta_se_i_file_cambiano_durante_il_gate(repo: Repo) -> None:
    repo.scrivi("docs/a.md", "uno\n")
    repo.commit("doc")
    albero = repo.lancia("receipts", "tree").stdout.strip()
    repo.scrivi("docs/a.md", "due\n")
    repo.commit("durante il gate")
    assert repo.lancia("receipts", "write", "gate", albero).returncode == 1
    assert "gate:" in repo.apri().stderr


def test_nessuna_ricevuta_con_codice_che_git_non_conosce(repo: Repo) -> None:
    """Il gate lo vede e passa; la PR, senza quel file, no."""
    repo.scrivi("src/limen/api/dimenticato.py", "y = 1\n")
    albero = repo.lancia("receipts", "tree").stdout.strip()
    esito = repo.lancia("receipts", "write", "gate", albero)
    assert esito.returncode == 1
    assert "dimenticato.py" in esito.stderr


def test_una_modifica_nello_stesso_secondo_conta(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.git("add", "-A")
    prima = repo.lancia("receipts", "tree").stdout
    repo.scrivi("src/limen/api/a.py", "x = 3\n")
    assert repo.lancia("receipts", "tree").stdout != prima


def test_una_correzione_piccola_non_richiede_un_altra_revisione(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    repo.rivedi("invariant-reviewer")
    repo.rivedi("bug-reviewer")
    repo.scrivi("src/limen/api/a.py", "x = 3\n")
    repo.scrivi("tests/unit/test_a.py", "def test_a(): ...\n" * 80)
    repo.commit("corregge, con il suo test")
    assert "bug-reviewer" not in repo.apri().stderr
    repo.scrivi("src/limen/api/altro.py", "y = 1\n")
    repo.commit("file mai visto")
    assert "bug-reviewer" in repo.apri().stderr


def test_main_unito_nel_ramo_non_richiede_un_altra_revisione(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    repo.rivedi("bug-reviewer")
    repo.git("checkout", "-q", "main")
    repo.scrivi("src/limen/api/di_un_altro.py", "z = 1\n" * 90)
    repo.commit("lavoro di un altro")
    repo.git("checkout", "-q", "lavoro")
    repo.git("merge", "-q", "--no-edit", "main")
    assert "bug-reviewer" not in repo.apri().stderr


def test_la_revisione_di_un_ramo_non_vale_per_un_altro(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    repo.rivedi("bug-reviewer")
    repo.git("checkout", "-q", "-b", "altro", "main")
    repo.scrivi("src/limen/api/a.py", "x = 7\n")
    repo.commit("stesso file, altro lavoro")
    assert "bug-reviewer" in repo.apri().stderr


def test_commit_e_pr_nello_stesso_comando_si_separano(repo: Repo) -> None:
    repo.scrivi("docs/a.md", "ciao\n")
    repo.commit("doc")
    repo.gate()
    assert repo.apri("git push -u origin lavoro && gh pr create").returncode == 0
    for prima in ("git add -A && git commit -qm altro", "git checkout altro", "git -C . merge x"):
        esito = repo.apri(f"{prima} && git push && gh pr create")
        assert esito.returncode == 2
        assert "command of its own" in esito.stderr


def test_un_file_tolto_dopo_la_revisione_la_richiede(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.scrivi("src/limen/api/guardia.py", "g = 1\n" * 90)
    repo.commit("cambia")
    repo.rivedi("bug-reviewer")
    repo.git("rm", "-q", "src/limen/api/guardia.py")
    repo.commit("toglie la guardia")
    assert "bug-reviewer" in repo.apri().stderr


def test_una_soglia_cambiata_dopo_la_revisione_la_richiede(repo: Repo) -> None:
    repo.scrivi("src/limen/config/hazards/flood.yaml", "a: 1\n")
    repo.commit("soglia")
    repo.rivedi("scoring-analyst")
    assert "scoring-analyst" not in repo.apri().stderr
    repo.scrivi("src/limen/config/hazards/flood.yaml", "a: 2\n")
    repo.commit("altra soglia")
    assert "scoring-analyst" in repo.apri().stderr


def test_chi_rivede_sa_che_cosa_gli_viene_attribuito(repo: Repo) -> None:
    evento = {"agent_type": "bug-reviewer", "agent_id": "x"}
    uscita = repo.lancia("review_receipt", hook_event_name="SubagentStart", **evento).stdout
    nota = json.loads(uscita)["hookSpecificOutput"]["additionalContext"]
    assert "whole branch lavoro" in nota


def test_una_correzione_grande_la_richiede(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    repo.rivedi("bug-reviewer")
    repo.scrivi("src/limen/api/a.py", "x = 3\n" * 80)
    repo.commit("riscrive")
    assert "bug-reviewer" in repo.apri().stderr


def test_conta_cio_che_il_revisore_ha_letto_non_cio_che_c_e_alla_fine(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    repo.rivedi("bug-reviewer", durante="x = 3\n" * 80)
    assert "bug-reviewer" in repo.apri().stderr


@pytest.mark.parametrize(
    "comando",
    [
        "git push && gh pr create --fill",
        "GH_TOKEN=x gh pr create",
        "git push\ngh pr create --title a",
        "cd {radice} && gh pr create",
        'LIMEN_PR_SKIP="" gh pr create',
        "gh pr create --head lavoro",
        "gh pr new",
        "gh -R o/r pr create",
        "/opt/homebrew/bin/gh pr create",
        "env GH_TOKEN=x gh pr create",
        "timeout 60 gh pr create",
        "if true; then gh pr create; fi",
        'url="$(gh pr create --fill)"',
        "gh api repos/o/r/pulls -f title=x",
        "gh pr create \\\n  --title a --body \"$(cat <<'EOF'\nl'apostrofo\nEOF\n)\"",
    ],
)
def test_riconosce_la_pr_nel_comando(repo: Repo, comando: str) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    assert repo.apri(comando.format(radice=repo.radice)).returncode == 2


@pytest.mark.parametrize(
    "comando",
    [
        "gh pr view 1",
        "gh pr view 1 --json body",
        "gh api repos/o/r/pulls",
        "gh api -X GET repos/o/r/pulls -f state=all",
        'rg "a|gh pr create" docs',
        "git commit -F - <<'EOF'\ntitolo\n\ngh pr create si blocca\nEOF",
        "echo 'l apostrofo",
        'LIMEN_PR_SKIP="lo ha chiesto l utente" gh pr create --fill',
    ],
)
def test_lascia_passare_il_resto(repo: Repo, comando: str) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    assert repo.apri(comando).returncode == 0


def test_la_pr_aperta_da_github_mcp_passa_dallo_stesso_controllo(repo: Repo) -> None:
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    esito = repo.lancia(
        "pr_guard",
        tool_name="mcp__claude_ai_GitHub__create_pull_request",
        tool_input={"head": "lavoro"},
    )
    assert esito.returncode == 2


@pytest.mark.parametrize("ramo", ["altro", '"altro"', "'altro'", "me:altro", '"$RAMO"'])
def test_guarda_il_ramo_della_pr_non_quello_aperto(repo: Repo, ramo: str) -> None:
    repo.git("checkout", "-q", "-b", "altro")
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("mai controllato")
    repo.git("checkout", "-q", "lavoro")
    repo.scrivi("docs/a.md", "ciao\n")
    repo.commit("doc")
    repo.gate()
    assert repo.apri().returncode == 0
    assert repo.apri(f"gh pr create --head {ramo}").returncode == 2
    assert repo.apri('gh pr create --body "passa --head altro qui"').returncode == 0


def test_una_pr_in_un_altro_repository_non_ci_riguarda(repo: Repo) -> None:
    repo.git("remote", "add", "origin", "git@github.com:o/limen.git")
    repo.scrivi("src/limen/api/a.py", "x = 2\n")
    repo.commit("cambia")
    assert repo.apri("gh pr create -R o/altro").returncode == 0
    assert repo.apri("gh pr create -R o/limen").returncode == 2


def test_un_controllo_rotto_non_apre_la_pr(repo: Repo) -> None:
    esito = repo.apri("gh pr create --head ramo-inesistente")
    assert esito.returncode == 2
    assert "could not read" in esito.stderr


def test_una_migrazione_su_main_non_si_tocca(repo: Repo) -> None:
    def tocca(nome: str) -> int:
        file = {"file_path": str(repo.radice / nome)}
        return repo.lancia("edit_guard", tool_name="Edit", tool_input=file).returncode

    assert tocca(MIGRAZIONE) == 2
    assert tocca("src/limen/data/migrations/002_nuova.sql") == 0
    assert tocca("src/limen/api/a.py") == 0
    # git che non risponde non vuol dire «si può».
    (repo.radice / ".git").rename(repo.radice / "git-rotto")
    assert tocca(MIGRAZIONE) == 2


@pytest.mark.parametrize(
    ("messaggio", "file", "atteso"),
    [
        ("fix(api): valore", ["src/limen/api/a.py"], 2),
        ("Corregge il valore", ["src/limen/api/a.py"], 2),
        ("fix(api): valore", ["src/limen/api/a.py", "tests/unit/test_a.py"], 0),
        ("Nuova pagina", ["src/limen/api/a.py"], 0),
        ("fix: refuso", ["docs/a.md"], 0),
    ],
)
def test_una_correzione_senza_test_fa_una_domanda(
    repo: Repo, messaggio: str, file: list[str], atteso: int
) -> None:
    for nome in file:
        repo.scrivi(nome, "x = 9\n")
    repo.commit(messaggio)
    esito = repo.lancia("fix_check", tool_name="Bash", tool_input={"command": "git commit -m x"})
    assert esito.returncode == atteso


def test_ruff_segnala_ma_non_gli_import_in_attesa(repo: Repo) -> None:
    repo.scrivi("src/limen/__init__.py", "")
    ruff = repo.radice / ".venv/bin/ruff"
    ruff.parent.mkdir(parents=True)
    ruff.symlink_to(Path(sys.executable).parent / "ruff")

    def controlla(testo: str) -> subprocess.CompletedProcess[str]:
        repo.scrivi("src/limen/api/a.py", testo)
        file = {"file_path": str(repo.radice / "src/limen/api/a.py")}
        return repo.lancia("python_check", tool_name="Edit", tool_input=file)

    assert controlla("import os\n").returncode == 0
    ruff.rename(ruff.with_name("via"))
    assert "uv sync" in controlla("x = 1\n").stderr
    ruff.with_name("via").rename(ruff)
    rotto = controlla("x = y\n")
    assert rotto.returncode == 2
    assert "F821" in rotto.stdout + rotto.stderr


def test_ogni_hook_dichiarato_esiste_e_non_blocca_se_il_file_manca(tmp_path: Path) -> None:
    """``python3 file-che-manca`` esce con 2, che per un hook vuol dire «blocca»: su un ramo
    vecchio fermerebbe ogni comando, anche quello per tornare indietro."""
    eventi = json.loads((RADICE / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]
    comandi = [h["command"] for g in eventi.values() for voce in g for h in voce["hooks"]]
    assert comandi
    for comando in comandi:
        nome = comando.split("/.claude/hooks/")[1].split('"')[0]
        assert (HOOKS / nome).exists()
        vuoto = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}
        assert subprocess.run(["sh", "-c", comando], env=vuoto, check=False).returncode == 0
    revisori = eventi["SubagentStop"][0]["matcher"].split("|")
    for nome in revisori:
        assert (RADICE / f".claude/agents/{nome}.md").exists()
