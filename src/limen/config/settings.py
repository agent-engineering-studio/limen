"""Application settings.

Loaded from environment variables (and optional `.env`) via pydantic-settings.
All nested fields use ``__`` as delimiter, e.g. ``DB__CONNECTION_STRING``.

The settings are intentionally engine-agnostic: switching between local
PostgreSQL+PostGIS, Neon, a filesystem object store, or any S3-compatible
endpoint (MinIO, Aruba Cloud Object Storage, R2, B2) requires *only*
environment changes, never code changes.
"""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from limen.config.percorsi import radice_dati
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import RiskLevel

if TYPE_CHECKING:
    from limen_agents.llm.tool_loop import ToolLoopLimits


class ObjectStoreBackend(StrEnum):
    FILESYSTEM = "filesystem"
    S3 = "s3"


class SchedulerBackend(StrEnum):
    PG_CRON = "pg_cron"
    APSCHEDULER = "apscheduler"


class LLMProvider(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    FOUNDRY = "foundry"
    OLLAMA = "ollama"
    LLAMACPP = "llamacpp"
    # Nessun modello: core, api e mcp non parlano con l'AI (Task 5). Ogni
    # chiamata fallisce e chi la fa ripiega sul testo deterministico.
    NONE = "none"


class ScoringEngineKind(StrEnum):
    """Which scoring engine drives the workflow's authoritative numbers.

    The V1 ``deterministic`` engine remains the default and the champion
    that drives alerts. ``ml`` swaps it for the V2 :class:`MLScoringEngine`
    once a model has been promoted.

    ``regional`` is the per-region landslide challenger (#828): it exists
    only as a challenger (``SCORING__CHALLENGER``) or in a backtest, and the
    resolver refuses it as the champion.
    """

    DETERMINISTIC = "deterministic"
    ML = "ml"
    REGIONAL = "regional"


#: Implementations that may run as shadow or benchmark only, never as champion.
CHALLENGER_ONLY_ENGINES: frozenset[ScoringEngineKind] = frozenset({ScoringEngineKind.REGIONAL})


class ScoringMode(StrEnum):
    """Champion-challenger mode for the workflow.

    * ``champion_only`` — only the configured engine runs.
    * ``shadow`` — the deterministic engine remains champion (its scores
      drive alerts + persistence), and the ML engine runs in parallel
      with its predictions logged for evaluation only.
    """

    CHAMPION_ONLY = "champion_only"
    SHADOW = "shadow"


class DBSettings(BaseSettings):
    """PostgreSQL / PostGIS connection settings."""

    model_config = SettingsConfigDict(extra="ignore")

    connection_string: str = Field(
        default="postgresql://limen:limen@localhost:5432/limen",
        description="PostgreSQL DSN. Use ?sslmode=require for Neon.",
    )
    pool_min_size: int = Field(default=2, ge=1, le=100)
    pool_max_size: int = Field(default=20, ge=1, le=200)
    statement_cache_size: int = Field(default=1024, ge=0)
    command_timeout_seconds: float = Field(default=30.0, gt=0)
    tiles_password: SecretStr | None = Field(
        default=None,
        description=(
            "Password del ruolo `limen_tiles` (migrazione 078) con cui si collega "
            "pg_tileserv: la imposta `limen-core` all'avvio. Solo esadecimale "
            "(`openssl rand -hex 24`), perché finisce dentro un URL."
        ),
    )
    lab_password: SecretStr | None = Field(
        default=None,
        description=(
            "Password del ruolo `limen_lab` (migrazione 110) con cui si collegano "
            "i container `lab` e `lab-api` (la compose passa a quel ruolo quando "
            "è impostata): la imposta `limen-core` all'avvio. Solo esadecimale "
            "(`openssl rand -hex 24`)."
        ),
    )

    lab_agents_password: SecretStr | None = Field(
        default=None,
        description=(
            "Password del ruolo `limen_lab_agents` (migrazione 125) con cui si "
            "collega `lab-agents`, il solo servizio che scrive la verità e la "
            "spesa dei modelli: la imposta `limen-core` all'avvio. Solo esadecimale "
            "(`openssl rand -hex 24`)."
        ),
    )

    @model_validator(mode="after")
    def _validate_pool(self) -> DBSettings:
        if self.pool_max_size < self.pool_min_size:
            raise ValueError("DB__POOL_MAX_SIZE must be >= DB__POOL_MIN_SIZE")
        return self


class ObjectStoreSettings(BaseSettings):
    """Object-storage settings (backend-agnostic).

    The S3 fields target any S3-compatible endpoint via ``endpoint_url`` —
    MinIO, Aruba Cloud Object Storage, R2, B2 — not just AWS S3.
    """

    model_config = SettingsConfigDict(extra="ignore")

    backend: ObjectStoreBackend = ObjectStoreBackend.FILESYSTEM
    root: Path = Path("./object_store_root")

    # S3-compatible
    bucket: str | None = None
    prefix: str = ""
    region: str | None = None
    endpoint_url: str | None = None
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None


class LLMModels(BaseSettings):
    """Per-role model mapping. Populated lazily from env (``LLM__MODELS__*``).

    The defaults below assume Anthropic Claude is the primary provider. The
    per-provider concrete factories translate role names to provider-specific
    model ids when a different provider is selected (e.g. Ollama uses
    ``qwen2.5:32b`` regardless of role unless overridden).
    """

    model_config = SettingsConfigDict(extra="allow")

    orchestrator: str = "claude-opus-4-7"
    scorer: str = "claude-sonnet-4-6"
    summarizer: str = "claude-haiku-4-5"
    risk_analyst: str = "claude-haiku-4-5"
    briefing: str = "claude-sonnet-4-6"
    # Il revisore di fedeltà. Opt-in: il job gira solo se LLM__MODELS__FEDELTA
    # è dichiarato. Va sempre all'API di Claude in batch, mai al gateway: è un
    # id Claude, e non lo stesso modello che scrive le spiegazioni (Haiku).
    fedelta: str = "claude-sonnet-5-5"
    # L'estrattore degli eventi dalla stampa (#347). Opt-in come il revisore:
    # il job gira solo se LLM__MODELS__EVENTI è dichiarato, in batch all'API.
    eventi: str = "claude-sonnet-5-5"
    # Il planner del laboratorio (#870): `limen lab plan`, a mano, dal
    # worker. Propone misure; il broker le valida e un operatore le accetta.
    planner: str = "claude-sonnet-5-5"
    # Il decisore AI del laboratorio (migrazione 131): accetta o rifiuta le
    # proposte, dà GO/NO-GO, attiva i parametri, sempre dentro i gate
    # deterministici. Non tocca i punteggi.
    decider: str = "claude-sonnet-5-5"
    # L'estrattore degli eventi in chat (`LLM__EVENTS_EXTRACTOR=chat`): un
    # ruolo del gateway come gli altri, dentro il tetto mensile.
    extractor: str = "claude-sonnet-5-5"
    # La verifica settimanale degli agenti (limen-agents#24): un pilota delle
    # quattro suite, dentro il tetto mensile. Haiku costa poco ed è a listino
    # (`anthropic_prezzi_usd_mtok`): un modello senza prezzo sfuggirebbe al tetto.
    # Su un motore locale non dichiarato vale `LLM__LLAMACPP_MODEL`.
    live_eval: str = "claude-haiku-5-5"


class LLMSettings(BaseSettings):
    """LLM provider configuration.

    Resolution order at runtime (see ``limen.core.llm_resolver.resolve_provider``):

    1. ``provider`` override (this field) wins.
    2. else ``ANTHROPIC_API_KEY`` → :class:`LLMProvider.ANTHROPIC`.
    3. else ``OPENAI_API_KEY`` → :class:`LLMProvider.OPENAI`.
    4. else Foundry creds → :class:`LLMProvider.FOUNDRY`.
    5. else → :class:`LLMProvider.LLAMACPP` (the self-hosted inference server).

    Claude therefore stays available but opt-in: setting ``ANTHROPIC_API_KEY``
    *is* the configuration that selects it.

    .. warning::
       The no-credentials fallback changed from Ollama to llama.cpp. A
       deployment that relied on the implicit Ollama fallback — the Aruba VPS,
       which sets only ``LLM__OLLAMA_BASE_URL`` — must now set
       ``LLM__PROVIDER=ollama`` explicitly.
    """

    model_config = SettingsConfigDict(extra="ignore")

    provider: LLMProvider | None = None

    @field_validator("provider", mode="before")
    @classmethod
    def _blank_provider_is_none(cls, v: object) -> object:
        # An empty env var (LLM__PROVIDER=) means "auto-detect", not an
        # invalid enum — coerce blanks to None at the boundary.
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    models: LLMModels = Field(default_factory=LLMModels)
    # Profilo solo locale (#878): nessun ruolo raggiunge un provider cloud,
    # nemmeno con le chiavi impostate; revisore di fedeltà e raccolta eventi,
    # che vanno solo a Claude, non partono. Un provider cloud esplicito, una
    # chiave di Ollama Cloud o un nome del gateway instradato a pagamento sono
    # un errore all'avvio, e una risposta del gateway servita da un modello a
    # pagamento viene scartata.
    local_only: bool = False
    # Host Ollama (no auth) → http://localhost:11434 (or host.docker.internal
    # from a container). Ollama Cloud → https://ollama.com with ollama_api_key.
    ollama_base_url: str = "http://localhost:11434"
    ollama_api_key: SecretStr | None = None
    # Single Ollama model used for every agent role (the per-role defaults are
    # Claude ids, which Ollama can't serve). Override per host/cloud.
    ollama_model: str = "qwen3.6:latest"
    # Run the RiskAnalyst + Briefing LLM nodes only when the assessment has at
    # least one cell at/above this level (hard escalation always runs them).
    # Local models take minutes per briefing; skipping all-quiet cycles keeps
    # the hourly job inside its hour. "None" = always run.
    briefing_min_level: Literal["None", "Low", "Moderate", "High", "VeryHigh"] = "Moderate"
    # Per-request ceiling for Ollama chat calls. Local models writing a
    # 200-word Italian briefing routinely exceed the shared HTTP client's
    # default timeout, which silently downgraded briefings to the
    # deterministic fallback.
    ollama_timeout_seconds: float = Field(default=300.0, gt=0)

    # ── llama.cpp / llama-swap (self-hosted inference server) ──────────────
    # llama-swap fronts llama-server and loads the requested model on demand,
    # exposing the OpenAI shape at /v1/chat/completions. Point this at the
    # LiteLLM gateway (:8091), not at llama-swap: routing by model name, the
    # spend cap and the local->cloud fallback all live there. The embedding
    # server is a separate process on :8082 — NOT :8081, which on this host is
    # GeoServer.
    # 8091 = the gateway. NOT 8080: that is Limen's own API on the reference
    # host, and pointing the LLM client at it yields a 404 from Limen itself
    # — an engine that "answers" but never generates.
    llamacpp_base_url: str = "http://127.0.0.1:8091"
    # Set only if llama-server was started with --api-key.
    llamacpp_api_key: SecretStr | None = None
    # Logical model id: behind LiteLLM this is a key in the gateway's
    # model_list, not a file name. Fallback for any agent role NOT declared in
    # ``models`` — an undeclared role must not inherit the Claude default,
    # which the gateway would reject.
    llamacpp_model: str = "qwen3.5-9b"
    # Ceiling for a role with no entry in ``llamacpp_role_timeout_seconds``.
    # Sized for the GPU-resident models behind the gateway (fast/chat/extract)
    # on NVMe, where a llama-swap load is seconds — not the ~2 minutes from
    # spinning disk that the old 600 s default was budgeting for.
    #
    # Too high is as harmful as too low, in opposite ways. Too low cuts off a
    # healthy model mid-answer. Too high makes a *broken* engine
    # indistinguishable from a slow one for as long as the ceiling lasts: the
    # caller blocks, falls back to the deterministic text anyway, and the only
    # signal is that the fallback arrived later. The number is "how long a
    # working model can plausibly take", not "how long we will wait".
    llamacpp_timeout_seconds: float = Field(default=120.0, gt=0)
    # Per-role override, keyed by the agent-role label ("Briefing", ...) rather
    # than the env-var name. A role deliberately pointed at a slow model needs
    # its own ceiling, and the others must not inherit it and spend minutes
    # waiting for an error:
    #   LLM__LLAMACPP_ROLE_TIMEOUT_SECONDS='{"Briefing": 5400}'
    llamacpp_role_timeout_seconds: dict[str, float] = Field(default_factory=dict)

    # Cadenza di `briefing_enrichment` (#78). Dieci minuti: il briefing non è
    # più dentro lo sweep, e la finestra fra un tick orario e il successivo è
    # abbastanza larga da assorbire una decina di regioni anche con un modello
    # locale. La finestra di recupero è più lunga dell'ora dello sweep perché
    # un riavvio del worker non deve lasciare regioni senza narrativa.
    briefing_interval_minutes: int = Field(default=10, ge=1)
    briefing_lookback_hours: int = Field(default=3, ge=1)
    # Una regione si rispiega solo se la sua classe dominante è cambiata o
    # dopo queste ore (#155). Senza, ogni sweep orario è uno sweep nuovo e,
    # con tre pericoli e un modello a pagamento, sarebbero fino a 1.440
    # spiegazioni al giorno per dire spesso la stessa cosa. 24 e non 12: il
    # 10 ottobre 2026, 14 riscritture su 18 venivano dal timer e non da un
    # cambio di classe — si pagava due volte al giorno lo stesso racconto.
    # Non oltre: il testo parla di giorni («domenica», «72 ore»), e a 48 ore
    # parlerebbe di giorni già passati.
    briefing_min_hours: int = Field(default=24, ge=1)

    # Quante spiegazioni il revisore rilegge per sera, e a che ora (UTC). Le
    # 21: dopo la previsione per cella delle 20:20, prima della notte.
    fedelta_campione: int = Field(default=4, ge=1)
    fedelta_ora_utc: int = Field(default=21, ge=0, le=23)
    # Quanto il job aspetta il batch prima di annullarlo. Di solito finisce in
    # minuti, ma l'API si riserva fino a 24 ore: oltre questo tetto i verdetti
    # restano a null, come per un revisore che non risponde.
    fedelta_attesa_massima_minuti: int = Field(default=120, ge=1)
    # La chiave Anthropic del solo revisore (LLM__FEDELTA_ANTHROPIC_API_KEY).
    # Vince su ANTHROPIC_API_KEY, che resta il ripiego. Il resolver dei
    # provider non la legge: con solo questa chiave gli altri ruoli restano
    # sul motore locale (o su OpenAI), e Claude lo usa solo il revisore.
    fedelta_anthropic_api_key: SecretStr | None = None

    # Il tetto mensile, in dollari, di **tutto** quello che Limen spende su
    # Claude: le chiamate dal gateway e quelle dirette (il revisore e la
    # raccolta degli eventi, in batch).
    # Ogni chiamata scrive token e costo in `spesa_llm` (migrazione 083); a
    # tetto raggiunto ogni chiamata a Claude si ferma prima di partire fino al
    # primo del mese, e i chiamanti ripiegano sul testo deterministico. Il
    # `max_budget` di LiteLLM non lo fa: senza un database collegato al
    # gateway non viene applicato. Il limite del workspace in Console resta
    # l'unico che l'API fa rispettare anche a un bug di Limen.
    anthropic_budget_mensile_usd: Decimal = Field(default=Decimal("10"), ge=0)
    # Dollari per milione di token, (ingresso, uscita), a listino: il batch ne
    # paga la metà (`anthropic_sconto_batch`). Un modello che qui non c'è è
    # locale, e costa zero; il revisore, che va solo a Claude, con un modello
    # senza prezzo non parte: una spesa che non si sa calcolare non si ferma.
    anthropic_prezzi_usd_mtok: dict[str, tuple[Decimal, Decimal]] = Field(
        default_factory=lambda: {
            "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
            "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
            "claude-opus-5-5": (Decimal("4"), Decimal("20")),
        }
    )
    anthropic_sconto_batch: Decimal = Field(default=Decimal("0.5"), gt=0, le=1)
    # I nomi del gateway che possono finire su Claude: a tetto raggiunto sono
    # questi a fermarsi. Con `litellm.yaml` (GPU) gli altri (`fast`, `chat`,
    # `extract`) sono locali; con `litellm.cpu.yaml` vanno a Claude anche loro,
    # e la lista va estesa (il valore è nell'intestazione di quel file e in
    # `env/ai.env.example`). Un nome dimenticato qui entra nel tetto dalla prima
    # risposta a pagamento (`llm.budget.nome_non_dichiarato`): le chiamate già
    # partite prima di quella sfuggono.
    anthropic_modelli_gateway: frozenset[str] = frozenset({"fast-cloud", "quality-cloud"})

    # Il tetto mensile, in dollari, di quello che Limen spende su OpenAI
    # (`LLM__PROVIDER=openai`). Stessa regola di quello su Claude: controllato
    # prima di ogni chiamata, spesa illeggibile ⇒ la chiamata non parte, a tetto
    # raggiunto `BudgetSuperatoError` e testo deterministico. I due tetti sono
    # separati: la spesa su OpenAI non consuma quello di Claude, né il contrario.
    openai_budget_mensile_usd: Decimal = Field(default=Decimal("10"), ge=0)
    # Listino OpenAI (developers.openai.com/api/docs/pricing, 12/12/2026), in
    # dollari per milione di token, (ingresso, uscita), fino a 272K token
    # d'ingresso. L'ingresso in cache non si distingue: si conta a prezzo
    # pieno, il conto sbaglia per eccesso. Un id OpenAI che qui non c'è **non
    # parte**: un modello senza prezzo sfuggirebbe al tetto.
    openai_prezzi_usd_mtok: dict[str, tuple[Decimal, Decimal]] = Field(
        default_factory=lambda: {
            "gpt-6.3-astra": (Decimal("8"), Decimal("40")),
            "gpt-6.2-astra": (Decimal("8"), Decimal("40")),
            "gpt-6.2-sol": (Decimal("2"), Decimal("10")),
            "gpt-6.1-sol": (Decimal("2"), Decimal("10")),
            "gpt-6.1-terra": (Decimal("1"), Decimal("5")),
            "gpt-6-luna": (Decimal("0.10"), Decimal("0.50")),
            "gpt-6-sol": (Decimal("2"), Decimal("10")),
            "gpt-6-astra": (Decimal("10"), Decimal("50")),
        }
    )
    openai_sconto_batch: Decimal = Field(default=Decimal("0.5"), gt=0, le=1)
    # Il modello di ogni ruolo quando il provider è OpenAI, per campo di
    # `LLMModels`: i ruoli che su Claude vanno a Haiku qui vanno a `gpt-6-luna`,
    # quelli che vanno a Sonnet a `gpt-6.2-sol`. Un `LLM__MODELS__<RUOLO>`
    # dichiarato con un id OpenAI vince; un id Claude o un nome del gateway
    # (`chat`, `extract`: i valori del compose) non vale per OpenAI e lascia il
    # ruolo su questo valore.
    openai_role_models: dict[str, str] = Field(
        default_factory=lambda: {
            "risk_analyst": "gpt-6-luna",
            "briefing": "gpt-6-luna",
            "summarizer": "gpt-6-luna",
            "orchestrator": "gpt-6-luna",
            "scorer": "gpt-6-luna",
            "live_eval": "gpt-6-luna",
            "planner": "gpt-6.2-sol",
            "decider": "gpt-6.2-sol",
            "extractor": "gpt-6.2-sol",
        }
    )

    def fornitore(self, modello: str) -> Literal["anthropic", "openai"] | None:
        """Chi fa pagare ``modello``: il listino in cui sta, o ``None`` (locale).

        ``modello`` può arrivare con il prefisso del provider, come lo riporta
        il gateway (`anthropic/claude-haiku-5-5`).
        """
        nome = modello.rsplit("/", 1)[-1]
        if nome in self.anthropic_prezzi_usd_mtok:
            return "anthropic"
        if nome in self.openai_prezzi_usd_mtok:
            return "openai"
        return None

    def costo_usd(
        self, modello: str, input_tokens: int, output_tokens: int, *, batch: bool = False
    ) -> Decimal | None:
        """Il costo di una chiamata, o ``None`` se il modello non ha prezzo."""
        nome = modello.rsplit("/", 1)[-1]
        fornitore = self.fornitore(nome)
        if fornitore is None:
            return None
        if fornitore == "anthropic":
            ingresso, uscita = self.anthropic_prezzi_usd_mtok[nome]
            sconto = self.anthropic_sconto_batch
        else:
            ingresso, uscita = self.openai_prezzi_usd_mtok[nome]
            sconto = self.openai_sconto_batch
        lordo = (input_tokens * ingresso + output_tokens * uscita) / Decimal(1_000_000)
        return lordo * sconto if batch else lordo

    # La raccolta degli eventi dalla stampa (#347): a che ora (UTC), quanti
    # giorni all'indietro — meno dei 14 di retention di risk_assessments, o la
    # misura dell'anticipo non c'è più — e quanti titoli al massimo per
    # pericolo, i più recenti.
    eventi_ora_utc: int = Field(default=6, ge=0, le=23)
    eventi_giorni: int = Field(default=3, ge=1, le=7)
    eventi_titoli_massimi: int = Field(default=150, ge=1)
    #: Comuni dove il radar ha visto una pioggia rara (#643) cercati per nome
    #: nella stampa, i più rari prima. Ogni comune costa sei ricerche RSS.
    eventi_comuni_radar: int = Field(default=10, ge=0)
    eventi_attesa_massima_minuti: int = Field(default=120, ge=1)
    #: Chi estrae gli eventi dai titoli: ``batch`` (Message Batch su Claude,
    #: com'era) o ``chat`` (il ruolo ``Extractor`` della fabbrica, dal gateway,
    #: con il tetto mensile e ``LLM__LOCAL_ONLY``). Resta ``batch`` finché il
    #: braccio live della valutazione di limen-agents non è misurato.
    events_extractor: Literal["batch", "chat"] = "batch"

    @field_validator("llamacpp_role_timeout_seconds")
    @classmethod
    def _positive_role_timeouts(cls, v: dict[str, float]) -> dict[str, float]:
        bad = sorted(role for role, seconds in v.items() if seconds <= 0)
        if bad:
            raise ValueError(
                "LLM__LLAMACPP_ROLE_TIMEOUT_SECONDS needs a positive ceiling "
                f"for every role; got <= 0 for: {', '.join(bad)}"
            )
        return v


class SchedulerSettings(BaseSettings):
    """Background scheduling settings."""

    model_config = SettingsConfigDict(extra="ignore")

    cache_cleanup: SchedulerBackend = SchedulerBackend.APSCHEDULER
    cache_cleanup_interval_seconds: int = Field(default=300, ge=10)
    # Run the MAF workflow for every active AOI every N minutes.
    hourly_monitoring_minutes: int = Field(default=60, ge=5)
    # Quanto tenere la tracciatura dei job (#75). Novanta giorni: abbastanza
    # per confrontare uno sweep di oggi con quello di due mesi fa — che è il
    # motivo per cui la tabella esiste — e poche migliaia di righe al giorno,
    # quindi nessuna ragione di essere avari.
    job_runs_retention_days: int = Field(default=90, ge=1)
    # Quanto tenere lo storico delle chiamate alle fonti (`source_health_events`,
    # migrazione 134). La pagina ne mostra sette giorni; trenta bastano a
    # dire se una caduta si ripete. Purgato dal passo `retention` del notturno.
    # Mai sotto i 30 giorni che l'endpoint può chiedere: un giorno purgato
    # si leggerebbe «nessuna chiamata».
    source_health_retention_days: int = Field(default=30, ge=30)
    # Se lo scheduler parte in questo processo (#77). Nel container `api` è
    # `false`: l'API torna HTTP puro e read-only, coerente con la mappa
    # pubblica di #69. Il processo `limen worker` ignora questo flag — è la
    # sua unica ragione di esistere, e un worker che si spegne da solo per
    # una variabile d'ambiente sarebbe un modo silenzioso di fermare i batch.
    enabled: bool = True
    # Quante regioni valutare in parallelo nello sweep. Quattro: il limite non
    # è la CPU (64 core) ma il rate limit di Open-Meteo e la contesa sul
    # database, e con l'LLM che domina il tempo per regione bastano poche
    # regioni concorrenti per riempire l'attesa.
    sweep_concurrency: int = Field(default=4, ge=1, le=32)
    # Il bollettino di criticità DPC: esce entro le 16:00 e a volte si
    # aggiorna dopo, quindi un controllo all'ora. Pubblico, nessuna chiave.
    enable_dpc_bollettini: bool = True
    dpc_bollettini_minutes: int = Field(default=60, ge=10)
    # Terremoti INGV e scuotimento per cella dalle ShakeMap (#284). Spento:
    # accenderlo porta in vita la componente E delle frane (peso 0,15), che
    # finora valeva zero ovunque, e sposta il campione V1. Il backtest della
    # #287 dice di non farlo: sulla sequenza 2016-17 nessuna frana in più, e
    # fino a ventitré volte le ore-cella in allerta.
    enable_ingv_sync: bool = False
    ingv_sync_minutes: int = Field(default=60, ge=10)
    # Acceso ma fermo da più di così, lo sweep lo dice (#287): E additiva
    # sbaglia al più di 0,15, ma tornare a zero in silenzio in piena sequenza
    # sismica è lo stesso guasto rassicurante della #143.
    ingv_sync_ritardo_massimo_minuti: int = Field(default=180, ge=30)
    #: Ovest, sud, est, nord: il riquadro del portale ShakeMap INGV.
    ingv_bbox: tuple[float, float, float, float] = (5.0, 35.0, 20.0, 49.0)
    # Hot-table partition maintenance + retention. Partitions are created a
    # week ahead, so anything well under that is safe; 6 h keeps retention
    # responsive without hammering the catalogue.
    partitions_interval_hours: int = Field(default=6, ge=1)
    # Ora UTC della pipeline notturna (#78): shadow ML, drift, retrain,
    # forecast history, partizioni, retention. Le due del mattino perché è
    # dopo l'ultimo sweep della notte e prima del report delle sei.
    nightly_hour_utc: int = Field(default=2, ge=0, le=23)
    # Il tetto del giorno per l'API pubblica GloFAS (#200), su 10.000: la
    # notte ne toglie la previsione dei fiumi dello sweep (un nodo con fiume
    # = una chiamata al giorno, per ogni regione che lo vede) e spende il
    # resto nella portata ordinaria dei nodi, ~52 chiamate a nodo. A tabella
    # vuota sono ~150 nodi a notte, poi meno man mano che la previsione
    # cresce. Il margine di 2.000 è per la previsione delle onde e i rilanci.
    glofas_chiamate_per_notte: int = Field(default=8000, ge=0)
    # La previsione per cella (+24/+48/+72), quattro volte al giorno e non
    # una: calcolata una volta a notte restava in mappa per 24 ore. Il 7
    # ottobre 2026 dava la Basilicata «molto alto» per l'incendio di sabato
    # con il meteo delle 2 di notte, mentre i modelli del mattino portavano
    # pioggia e umidità all'84 % — rifatta con quelli, sabato valeva zero.
    # Venti minuti dopo le ore sinottiche: le corse dei modelli arrivano
    # qualche ora dopo, e la corsa precedente è comunque la più recente.
    forecast_cells_hours_utc: list[int] = Field(default=[2, 8, 14, 20])
    forecast_cells_minute: int = Field(default=20, ge=0, le=59)
    enable_hourly_monitoring: bool = True


class ApiSettings(BaseSettings):
    """FastAPI server + CORS + OTel exporter settings."""

    model_config = SettingsConfigDict(extra="ignore")

    host: str = "0.0.0.0"
    port: int = Field(default=8080, ge=1, le=65535)
    # Jolly, dopo la rimozione dell'auth (#69). Le origini esplicite non erano
    # una protezione dei dati: erano il vincolo che il browser impone al CORS
    # **credenziato**, e le credenziali esistevano solo per il cookie di
    # sessione. Le API sono una mappa pubblica in sola lettura, quindi elencare
    # i domini sarebbe una cosa in più da sbagliare al deploy senza niente in
    # cambio. Chi vuole restringere lo fa con API__CORS_ORIGINS; l'esposizione
    # vera resta governata dal binding su loopback + reverse proxy.
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])
    # Path prefix a reverse proxy strips before forwarding. Empty when the
    # app owns its hostname. Set it (e.g. ``/limen``) when the app is served
    # under a prefix: FastAPI then advertises ``/limen/openapi.json`` in the
    # docs page instead of ``/openapi.json``, which would 404 behind the
    # proxy. It does NOT change the routes the app matches.
    root_path: str = ""
    pg_tileserv_url: str | None = None
    # Tolleranza in metri (EPSG:3035) dei confini comunali serviti al
    # workspace (#848): il bordo serve a riconoscere il comune, non a
    # misurarlo. La richiesta può chiederne un'altra solo dentro gli stessi
    # limiti.
    boundary_tolerance_m: int = Field(default=30, ge=5, le=500)
    otel_otlp_endpoint: str | None = None
    otel_service_name: str = "limen-api"


class TelegramSubscriptionsSettings(BaseSettings):
    """Il bot con le iscrizioni per comune (#838).

    Spento di default. Acceso, il passo d'allerta mette in coda per ogni chat
    solo i comuni a cui è iscritta, e il worker riceve i comandi in long
    polling (nessuna porta pubblica) e spedisce la coda. Usa il ``bot_token``
    del canale operatori; il ``chat_id`` fisso resta il canale operatori.
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = False
    max_municipalities: int = Field(default=10, ge=1, le=100)
    poll_timeout_seconds: int = Field(default=50, ge=1, le=60)
    #: Il tetto globale di Telegram è ~30 messaggi al secondo.
    max_messages_per_second: float = Field(default=25.0, gt=0.0, le=30.0)
    #: Un'allerta rimasta in coda oltre questo non parte più: è vecchia.
    outbox_max_age_minutes: int = Field(default=180, ge=5, le=1440)
    outbox_max_attempts: int = Field(default=5, ge=1, le=20)


class TelegramChannelSettings(BaseSettings):
    """Telegram bot config. Disabled when ``bot_token`` is empty."""

    model_config = SettingsConfigDict(extra="ignore")

    bot_token: SecretStr | None = None
    #: Il nome pubblico del bot (senza «@»), per il link della pagina
    #: «Notifiche». Non si chiede a Telegram: una route non chiama ``getMe``.
    bot_username: str | None = None
    chat_id: str | None = None
    parse_mode: Literal["HTML", "MarkdownV2"] = "HTML"
    disable_web_page_preview: bool = True
    api_base_url: str = "https://api.telegram.org"
    subscriptions: TelegramSubscriptionsSettings = Field(
        default_factory=TelegramSubscriptionsSettings
    )


class MqttChannelSettings(BaseSettings):
    """MQTT publisher config. Disabled when ``broker_host`` is empty."""

    model_config = SettingsConfigDict(extra="ignore")

    broker_host: str | None = None
    broker_port: int = Field(default=1883, ge=1, le=65535)
    topic: str = "limen/alerts"
    username: str | None = None
    password: SecretStr | None = None
    tls: bool = False
    qos: Literal[0, 1, 2] = 1
    client_id: str = "limen-notifier"


class EmailChannelSettings(BaseSettings):
    """SMTP email config. Disabled when ``smtp_host`` or recipients are empty."""

    model_config = SettingsConfigDict(extra="ignore")

    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    username: str | None = None
    password: SecretStr | None = None
    from_address: str | None = None
    recipients: list[str] = Field(default_factory=list)
    use_starttls: bool = True
    use_tls: bool = False
    timeout_seconds: float = Field(default=15.0, gt=0)


class WebhookChannelSettings(BaseSettings):
    """Generic webhook POST (e.g. OpenClaw ``/hooks``). Disabled when ``url`` is empty."""

    model_config = SettingsConfigDict(extra="ignore")

    url: str | None = None
    token: SecretStr | None = None


class RateLimitSettings(BaseSettings):
    """Quanto può uscire, e cosa succede oltre (issue #59).

    Il limite è **per canale**: Telegram e la posta hanno soglie di tolleranza
    diverse, e un unico contatore condiviso farebbe tacere il canale lento per
    colpa di quello veloce.
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = True
    # Messaggi in uscita per canale nell'ultima ora, oltre i quali si accoda.
    # Sei: un centro operativo può leggere un messaggio ogni dieci minuti
    # senza smettere di leggerli.
    max_per_hour: int = Field(default=6, ge=0)
    # Classe oltre la quale il limite non si applica. Il digest è una risposta
    # al volume, non alla gravità.
    bypass_level: Literal["Low", "Moderate", "High", "VeryHigh"] = "VeryHigh"
    # Ogni quanto la coda viene svuotata in un messaggio riepilogativo.
    digest_interval_minutes: int = Field(default=60, ge=5)
    # Età oltre la quale una voce in coda si scarta invece di spedirla: un
    # riepilogo di allerte di ieri è disinformazione, non ritardo.
    digest_max_age_minutes: int = Field(default=360, ge=10)


class NotificationsSettings(BaseSettings):
    """Top-level notifications block — enabled channels + per-channel config."""

    model_config = SettingsConfigDict(extra="ignore")

    rate_limit: RateLimitSettings = Field(default_factory=RateLimitSettings)

    # When the list is empty no channels are constructed: alerts are
    # recorded with no outcome and reach no operator. Telegram subscribers
    # do not depend on this list.
    enabled_channels: list[Literal["telegram", "mqtt", "email", "webhook"]] = Field(
        default_factory=list
    )
    telegram: TelegramChannelSettings = Field(default_factory=TelegramChannelSettings)
    mqtt: MqttChannelSettings = Field(default_factory=MqttChannelSettings)
    email: EmailChannelSettings = Field(default_factory=EmailChannelSettings)
    webhook: WebhookChannelSettings = Field(default_factory=WebhookChannelSettings)


class SensoriRegistrazioneSettings(BaseSettings):
    """Il modulo pubblico di registrazione dei sensori (#253, epic #247).

    Chiuso finché un operatore non lo apre: una richiesta non crea niente, ma
    promette una risposta. La mail va a ``CONTRIBUTI__DESTINATARI``, cioè a chi
    cura il progetto, che approva dalla CLI. Non va aperto finché pg_tileserv
    si collega come `limen` invece che come `limen_tiles` (#269): pubblicherebbe
    `sensor_devices` con la posizione esatta.
    """

    model_config = SettingsConfigDict(extra="ignore")

    aperta: bool = False
    # Dispositivi per registrante, contando le richieste in attesa e i
    # dispositivi revocati: revocare non libera un posto, o la quota si
    # aggirerebbe facendosi revocare.
    max_dispositivi_per_registrante: int = Field(default=3, ge=1)
    max_per_ip_ora: int = Field(default=3, ge=1)
    max_totali_ora: int = Field(default=20, ge=1)
    # Il modulo ha una CSR da incollare: sotto questo tempo l'ha riempito un
    # programma.
    secondi_minimi: float = Field(default=20.0, ge=0.0)
    max_foto_kb: int = Field(default=1024, ge=1)
    # Lo script della CA, dalla radice del repo: la CLI gira sull'host, dove sta
    # la chiave della CA, mai in un container.
    ca_script: str = "scripts/sensori_ca.sh"
    giorni_certificato: int = Field(default=730, ge=1)
    # Dove si collega il dispositivo, scritto nella mail di approvazione, e il
    # webhook di The Things Network per un sensore LoRaWAN (#266). Vuoti ⇒ si
    # ricavano da ``PUBBLICO__URL``; vuoto anche quello ⇒ quel tipo di sensore
    # non si registra su questa installazione (#517).
    broker_pubblico: str = ""
    webhook_ttn_pubblico: str = ""

    @property
    def disponibile(self) -> bool:
        """Il modulo si offre solo se è aperto e almeno un ingresso è raggiungibile."""
        return self.aperta and bool(self.broker_pubblico or self.webhook_ttn_pubblico)


class IotCittadiniSettings(BaseSettings):
    """Ingestore del protocollo v2 sul broker dei sensori (#252, epic #247).

    È il kill switch dei dispositivi di terzi: spento, nessun messaggio v2
    entra. Gira solo nel `worker`, mai nell'API pubblica. Le misure che fa entrare
    non toccano lo scoring finché il dispositivo non è di livello 2 (#251).
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = False
    # Il broker dei sensori (#260): mTLS con il certificato dell'ingestore,
    # firmato dalla CA privata. Dentro la rete docker il nome è quello del
    # container, che è nel SAN del certificato del server.
    broker_host: str = "limen-mosquitto-sensori"
    broker_port: int = Field(default=8883, ge=1, le=65535)
    cafile: str = "/run/limen-sensori/ca.crt"
    certfile: str = "/run/limen-sensori/ingestore.crt"
    keyfile: str = "/run/limen-sensori/ingestore.key"
    client_id: str = "limen-ingestore-v2"
    # Password di `limen_ingestore` (migrazione 079, #267): con questa
    # l'ingestore scrive col ruolo ristretto invece che con quello del worker.
    # Solo esadecimale (`openssl rand -hex 24`): finisce nel DSN. Vuota ⇒ il
    # pool principale, com'era.
    db_password: SecretStr | None = None

    # Guardrail. Il broker tronca già a 4096 byte (`max_packet_size`).
    max_payload_bytes: int = Field(default=2048, ge=64)
    # Un orologio avanti di più di così è un dispositivo senza NTP: il
    # messaggio si rifiuta, perché non si sa a che ora si riferisce.
    tolleranza_futuro_secondi: int = Field(default=120, ge=0)
    # Più vecchia di così una misura è «in ritardo»: si salva ma non entra nel
    # rollup che alimenta lo scoring.
    ritardo_minuti: int = Field(default=15, ge=1)
    # Oltre quest'età il messaggio si rifiuta come uno dal futuro: un
    # arretrato di settimane è un orologio rotto, non una rete caduta, e
    # cadrebbe fuori dalle partizioni facendo perdere anche le righe buone.
    max_ritardo_giorni: int = Field(default=30, ge=1)
    # Messaggi al minuto per dispositivo; oltre si scartano. Una lettura ogni
    # cinque secondi è già più di quanto serva a un pluviometro.
    max_messaggi_al_minuto: int = Field(default=12, ge=1)
    # Messaggi scartati per frequenza, nell'ultima ora, prima della quarantena:
    # un firmware in loop si ferma senza toccare gli altri dispositivi.
    scarti_per_quarantena: int = Field(default=60, ge=1)
    # Dopo una riconnessione il broker consegna in pochi secondi tutto ciò che
    # ha tenuto per l'ingestore (#273): per un dispositivo sono minuti di
    # messaggi nello stesso minuto d'arrivo. Per questa finestra un messaggio
    # le cui misure sono tutte anteriori alla connessione è arretrato e non
    # passa dal limite al minuto. La finestra limita quanto un dispositivo
    # possa approfittarne datando indietro le misure.
    grazia_arretrato_minuti: int = Field(default=10, ge=0)
    # Ingresso HTTP firmato (#265), per chi non tiene una sessione MQTT: un
    # listener nel worker, mai nell'API pubblica, dietro nginx. Spento finché
    # non lo si accende; il kill switch resta `enabled`, che lo spegne con
    # l'MQTT. Nel container si ascolta su 0.0.0.0 e la porta si pubblica solo
    # sul loopback (docker-compose.sensori-worker.yml).
    http_attivo: bool = False
    http_host: str = "127.0.0.1"
    http_porta: int = Field(default=8087, ge=1, le=65535)
    # Quanto può distare dall'arrivo il tempo dentro la firma: oltre, la firma
    # è vecchia (un replay) o l'orologio è rotto. La sequenza resta l'altro
    # muro contro i replay, dentro la finestra.
    finestra_firma_secondi: int = Field(default=300, ge=10)
    # Un uplink del webhook TTN (#266) porta i metadati di ogni gateway che
    # l'ha ricevuto: qualche KB, non i 50 byte della misura.
    ttn_max_corpo_bytes: int = Field(default=65536, ge=1024)
    registrazione: SensoriRegistrazioneSettings = Field(
        default_factory=SensoriRegistrazioneSettings
    )


class IotSettings(BaseSettings):
    """V1.5 in-situ ingestion knobs.

    The whole subsystem is gated by :attr:`Settings.enable_insitu`.
    With it off the ingestor never starts, the rollup job never runs,
    and the engine's K component is dormant — the scores are byte-for-
    byte identical to the pure V1 path.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # MQTT broker for the ingestor. Defaults to the demo Mosquitto.
    broker_host: str = "localhost"
    broker_port: int = Field(default=1883, ge=1, le=65535)
    broker_tls: bool = False
    username: str | None = None
    password: SecretStr | None = None
    client_id: str = "limen-iot-ingestor"

    # Topic taxonomy: limen/v1/{region}/{site}/{thing}/{datastream}/obs
    topic_root: str = "limen/v1"
    subscribe_pattern: str = "limen/v1/+/+/+/+/obs"
    lwt_pattern: str = "limen/v1/+/+/+/status"

    # QC range checks per ObservedProperty.
    qc_rainfall_range: tuple[float, float] = (0.0, 200.0)
    qc_pore_pressure_range: tuple[float, float] = (0.0, 1000.0)
    qc_soil_moisture_range: tuple[float, float] = (0.0, 1.0)
    qc_displacement_range: tuple[float, float] = (-50000.0, 50000.0)
    qc_velocity_range: tuple[float, float] = (-2000.0, 2000.0)
    qc_acceleration_range: tuple[float, float] = (-2000.0, 2000.0)
    # Il livello è riferito allo zero dell'idrometro, che può stare sopra il
    # pelo dell'acqua in magra: un valore negativo è una misura, non un guasto.
    qc_water_level_range: tuple[float, float] = (-20.0, 50.0)
    qc_air_temperature_range: tuple[float, float] = (-40.0, 55.0)
    qc_relative_humidity_range: tuple[float, float] = (0.0, 100.0)
    qc_wind_speed_range: tuple[float, float] = (0.0, 250.0)
    spike_step_factor: float = Field(default=5.0, gt=0.0)
    flatline_window_minutes: int = Field(default=120, ge=5)
    flatline_min_samples: int = Field(default=12, ge=2)
    gap_threshold_minutes: int = Field(default=60, ge=1)
    # Oltre quest'età l'ultimo aggregato di una cella non è più una misura e
    # la cella torna al modello (#262): senza, un pluviometro guasto dopo
    # uno zero terrebbe M bassa per sempre, e un estensimetro tacitato dopo
    # un'ora in accelerazione terrebbe acceso `hard_escalation`.
    max_age_minutes: int = Field(default=120, ge=10)

    cittadini: IotCittadiniSettings = Field(default_factory=IotCittadiniSettings)

    # Rollup + partition rollover cadence.
    rollup_minutes: int = Field(default=10, ge=1)
    partition_window_months: int = Field(default=6, ge=1, le=24)


class ScoringSettings(BaseSettings):
    """Selects the scoring engine + champion-challenger mode (V2)."""

    model_config = SettingsConfigDict(extra="ignore")

    engine: ScoringEngineKind = ScoringEngineKind.DETERMINISTIC
    mode: ScoringMode = ScoringMode.CHAMPION_ONLY
    # Lo sfidante dello shadow (#828). Vuoto = l'altra implementazione, come
    # prima (champion V1 ⇒ ML). `regional` = i parametri per regione di
    # `config/hazards/regional/landslide.yaml`.
    challenger: ScoringEngineKind | None = None
    # MLflow tracking — sqlite for the dev default (MLflow >=3.13 rejects the
    # legacy ./mlruns file store), postgresql:// for prod
    # (the project's Postgres can host the MLflow backend, avoiding a
    # separate database). Artifacts go to the ObjectStore root by default.
    mlflow_tracking_uri: str = "sqlite:///mlflow.db"
    # Dove un esperimento NUOVO tiene gli artefatti (#302). Vuoto = il default
    # di MLflow, `./mlruns` della cartella di lavoro: nel container è /app,
    # che non è montato, e gli artefatti sparirebbero al primo rebuild. Il
    # compose lo punta a file:///var/lib/limen/mlruns, montato dalla radice
    # dati. Un esperimento che esiste già resta dov'è.
    mlflow_artifact_root: str = ""
    mlflow_experiment: str = "limen-landslide"
    mlflow_registered_model: str = "limen-landslide-ml"
    # Shadow rows older than this are purged by the cleanup job — the
    # national hourly sweep writes ~1M rows/day (~1 GB/day). 0 = keep all.
    model_runs_retention_days: int = Field(default=30, ge=0)
    # Quante celle per regione ricevono l'attribuzione SHAP nel challenger
    # (#76). L'attribuzione per cella è il costo dominante dello shadow, e su
    # 312.000 celle produce spiegazioni che nessuno leggerà: chi apre il
    # dettaglio lo fa per le celle che contano. Le altre prendono il ripiego
    # sulle magnitudini, che è il percorso già previsto quando l'explainer
    # manca. 0 disattiva lo SHAP del tutto.
    shadow_shap_top_k: int = Field(default=50, ge=0)
    # Hot-table retention for per-cell assessments. Con la scrittura selettiva
    # (#135) sono ~1,7 GB al giorno sull'Italia (misurati a novembre 2026).
    # 30 e non 14: una verifica legge i 10 giorni prima dell'evento
    # (`anticipo.sql`), e con 14 un evento si verificava solo entro 4 giorni,
    # mentre il fact check guarda fino a 13 giorni indietro. 0 = keep all.
    assessments_retention_days: int = Field(default=30, ge=0)
    # Le allerte per comune (#884) sono una riga per comune e giorno: poche
    # decine di migliaia al giorno, e il laboratorio ci misura le regole su
    # più di un anno. 0 = keep all.
    comune_alerts_retention_days: int = Field(default=400, ge=0)
    # Quando una cella merita una riga di storico (#135). Lo sweep orario
    # scriveva ogni cella a ogni giro — ~19 milioni di righe al giorno — e la
    # maggioranza diceva la stessa cosa dell'ora prima: con il 70% delle
    # celle in classe «Nessuno» per distribuzione obiettivo, il volume era
    # quasi tutto fermo. Lo stato corrente vive in `latest_risk` dal #125,
    # quindi lo storico può registrare i cambiamenti invece dei fotogrammi.
    #
    # `history_min_delta` è lo scostamento di punteggio sotto il quale due
    # calcoli sono la stessa notizia: 0,02 su una scala 0-1 sta sotto la
    # risoluzione visibile della spezzata del trend. 0 = scrivi sempre, cioè
    # il comportamento di prima.
    history_min_delta: float = Field(default=0.02, ge=0.0, le=1.0)
    # Il battito: anche una cella immobile lascia una traccia ogni tanto.
    # Senza, la retention le farebbe scadere l'ultima riga e la sua storia si
    # azzererebbe — il trend mostrerebbe il vuoto dove c'è la calma.
    history_heartbeat_hours: int = Field(default=24, ge=1)
    # Oltre questa dimensione il passo notturno avvisa che il database sta
    # crescendo verso il bordo del volume. 0 = nessun avviso: la soglia
    # dipende dal disco del deployment, e un default inventato qui sarebbe
    # sbagliato ovunque tranne che su una macchina.
    db_size_warn_gb: int = Field(default=0, ge=0)
    mlflow_model_stage: Literal["Staging", "Production", "Archived"] = "Production"
    # Promotion gate — the ML model is blocked from champion until it
    # clears these floors on the same backtest the V1 baseline ran on.
    promotion_auc_pr_min: float = Field(default=0.55, ge=0.0, le=1.0)
    promotion_brier_max: float = Field(default=0.20, ge=0.0, le=1.0)
    promotion_hit_rate_min: float = Field(default=0.70, ge=0.0, le=1.0)
    promotion_far_max: float = Field(default=0.30, ge=0.0, le=1.0)
    promotion_lead_time_hours_min: float = Field(default=18.0, ge=0.0)

    @field_validator("challenger", mode="before")
    @classmethod
    def _challenger_vuoto(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value


class HazardsSettings(BaseSettings):
    """Which hazards the application scores.

    The database has its own copy in the ``hazards`` table, because
    ``mv_latest_risk`` cross-joins it and a view cannot read settings. The two
    are checked for drift at startup and a mismatch is a warning, not a
    refusal: during a deploy one side moves first, and the public map must
    keep serving.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # Tutti e tre, dalla Fase 3 (#63): ognuno ha motore, configurazione e
    # workflow. `check_scorable` li verifica comunque a ogni avvio, così un
    # deployment che ne toglie uno lo scopre lì e non a metà sweep.
    enabled: list[HazardType] = Field(
        default_factory=lambda: [DEFAULT_HAZARD, HazardType.WILDFIRE, HazardType.FLOOD]
    )


class TrainingSettings(BaseSettings):
    """Feature-store + training pipeline knobs (V2)."""

    model_config = SettingsConfigDict(extra="ignore")

    # Background (negative) sample density — multiplier over positive count.
    background_ratio: float = Field(default=5.0, gt=0.0)
    # Spatial-block grid edge (degrees) — coarse enough that nearby cells
    # don't end up in different folds. 0.5° ≈ 50 km in southern Italy.
    spatial_block_deg: float = Field(default=0.5, gt=0.0, le=2.0)
    # Almeno 3: la calibrazione separa calibratore, bande e misura per fold (limen-ml#14).
    spatial_cv_folds: int = Field(default=5, ge=3, le=10)
    # Feature QA: drop the later feature of any pair with |Pearson r|
    # above this before training (SHAP credit otherwise splits across
    # collinear twins). 1.0 disables pruning.
    collinearity_prune_r: float = Field(default=0.95, gt=0.0, le=1.0)
    # Optuna search.
    optuna_trials: int = Field(default=50, ge=1, le=2000)
    optuna_timeout_seconds: int = Field(default=900, ge=10)
    seed: int = Field(default=42, ge=0)
    # Riaddestramento automatico quando il drift lo chiede (#78). Default
    # **false**: addestrare da soli è accettabile, promuovere no, e finché
    # l'operatore non guarda il tag di promozione un modello nuovo è solo
    # un run MLflow in più. Acceso, gira in un sottoprocesso `uv run limen
    # train` — Optuna non condivide il processo del worker.
    auto_retrain: bool = False


class EgmsSettings(BaseSettings):
    """Copernicus EGMS, prodotto Ortho L3: la velocità media del terreno a 100 m.

    Fail-closed: senza chiave di servizio CLMS (profilo su land.copernicus.eu
    → «API Tokens») il sync e il controllo delle release si saltano. La
    chiave si dà in uno dei due modi, il primo vince:

    * ``EGMS_SERVICE_KEY`` — il JSON della chiave, su una riga;
    * ``EGMS_SERVICE_KEY_FILE`` — il percorso del file JSON (un secret
      Docker, per esempio).

    ``EGMS__TOKEN`` (l'``id`` copiato da un link dell'Explorer) non vale più:
    era l'id di una ricerca e scadeva. Se è l'unica credenziale, il sync lo
    dice nel log e si salta.
    """

    model_config = SettingsConfigDict(extra="ignore")

    service_key: SecretStr | None = None
    service_key_file: str | None = None
    #: Non più usato: resta per dire nel log perché il sync si salta.
    token: SecretStr | None = None
    archive_url: str = "https://egms.land.copernicus.eu/insar-api/archive"
    #: La finestra della release, una all'anno. Non è sempre di cinque anni: dopo
    #: la 2020-2024 è uscita la 2020-2025 (verificato sull'archivio il 2026-11-02).
    release: str = "2020_2025"
    #: Dove tenere i GeoTIFF delle tile (~4 MB l'uno, due per tile; ~0,5 GB
    #: per l'Italia): ``$DATA_ROOT/egms-client``, la cartella della libreria,
    #: che deve sopravvivere ai riavvii. Nel compose è montata su
    #: ``/var/lib/limen/egms``.
    cartella: str = Field(default_factory=lambda: str(radice_dati() / "egms-client"))
    #: Tile scaricate insieme (~60 MB l'una). Non più di 2: l'archivio
    #: risponde 429 «At most 2 downloads may be performed simultaneously» al
    #: terzo download in corso dello stesso account (verificato il 2026-11-03).
    concorrenza: int = Field(default=2, ge=1, le=2)

    @property
    def attivo(self) -> bool:
        chiave = self.service_key is not None and bool(self.service_key.get_secret_value().strip())
        return chiave or bool((self.service_key_file or "").strip())


class GeodatiSettings(BaseSettings):
    """I dati geografici di base ISPRA (IdroGEO) per lo stack GeoServer.

    L'inventario IFFI regione per regione e i mosaici PAI e idraulico, nella
    cartella che ``geoserver-init`` carica nel PostGIS di GeoServer:
    ``GEOSERVER_SHAPEFILE_DIR``, la stessa del compose
    (:func:`~limen.config.percorsi.cartella_geoserver`).
    """

    model_config = SettingsConfigDict(extra="ignore")

    #: Download insieme.
    concorrenza: int = Field(default=3, ge=1, le=6)
    #: Un file scaricato da meno di tanto non si chiede neanche. ISPRA rigenera
    #: i file IFFI ogni notte e l'ETag di nginx è data+dimensione, quindi cambia
    #: ogni giorno anche a contenuto identico: senza questa soglia ogni
    #: `make up` di un giorno nuovo riscaricherebbe ~1 GB. I mosaici, fermi dal
    #: 2023, passata la soglia rispondono 304.
    rivalida_dopo_giorni: int = Field(default=30, ge=0)
    #: Quale mosaicatura PAI frane si scarica, si carica e si legge (#670), con
    #: i nomi di ``ispra_idrogeo.MOSAICS``: ``pai_frane`` è la v. 4.0
    #: (2020-2021), ``pai_frane_2024`` la v. 5.0, il default dal 26/11/2026:
    #: sulle dodici finestre della #122 dà gli stessi comuni colti con lo
    #: stesso carico della 4.0, ed è quella su cui ISPRA calcola gli indicatori
    #: (CC BY 4.0, non share-alike).
    mosaico_pai: Literal["pai_frane", "pai_frane_2024"] = "pai_frane_2024"


class WekeoSettings(BaseModel):
    """WEkEO, il servizio Copernicus dei prodotti del suolo (#1060).

    Account gratuito. Serve al suolo sigillato 2024 del ramo pluviale e ai
    campioni di ricerca. ``BaseModel`` di proposito: un ``BaseSettings`` leggerebbe anche le
    variabili nude ``URL`` e ``USERNAME``, e a ``url`` si manda la password.
    """

    url: str = "https://gateway.prod.wekeo2.eu"
    username: str = ""
    password: SecretStr | None = None


class SatelliteSettings(BaseSettings):
    """Il servizio che analizza le immagini dopo un evento (#1052), in `satellite/`.

    È un container a parte, spento di base: se non risponde l'analisi risulta
    «non eseguita» e il resto di Limen non se ne accorge.
    """

    model_config = SettingsConfigDict(extra="ignore")

    url: str = "http://127.0.0.1:8771"
    timeout_seconds: float = Field(default=10.0, gt=0)


class CopernicusSettings(BaseSettings):
    """L'Early Warning Data Store di Copernicus (EWDS): GloFAS.

    Fail-closed come FIRMS: senza ``COPERNICUS__EWDS_KEY`` la previsione di
    portata resta sull'API pubblica di Open-Meteo, com'era. La chiave è
    gratuita (account ECMWF) e la licenza CEMS-Floods va accettata una volta
    sul sito.
    """

    model_config = SettingsConfigDict(extra="ignore")

    ewds_url: str = "https://ewds.climate.copernicus.eu/api"
    ewds_key: SecretStr | None = None
    #: Dove tenere i file delle corse scaricate (pochi centinaia di KB l'una).
    cartella: str = "/tmp/limen-ewds"
    #: Quanto aspettare la coda dell'EWDS prima di rinunciare per questo giro.
    #: Il download non si interrompe: il file arriva e il giro dopo lo trova.
    attesa_massima_secondi: int = Field(default=900, ge=60)
    #: Oltre questa età la corsa salvata non vale più come previsione, e il
    #: ramo fluviale torna a chiedere a Open-Meteo.
    eta_massima_giorni: int = Field(default=2, ge=1)
    #: Tetto mensile di Limen sulle processing unit del Copernicus Data Space
    #: (`limen ems-sentinel1`), sotto le 10.000 al mese di un account generico:
    #: il resto resta a chi usa lo stesso account per altro. Le credenziali le
    #: legge la libreria (CDSE_CREDENTIALS_FILE, o CDSE_CLIENT_ID/_SECRET).
    cdse_pu_mensili: float = Field(default=1000.0, ge=0)
    #: Chiavi S3 dell'archivio `eodata` del CDSE (#507): leggono i prodotti
    #: Copernicus Land (SWI 1 km) a pixel dai COG, senza processing unit. Non
    #: sono l'OAuth client qui sopra. Assenti ⇒ la misura della #507 non parte.
    cdse_s3_access_key: SecretStr | None = None
    cdse_s3_secret_key: SecretStr | None = None
    #: 40 m e non i 20 di default della libreria: è la risoluzione delle coppie
    #: già pagate (artifact ems-data), che si riusano a 0 PU solo così, e costa
    #: un quarto.
    s1_risoluzione_m: float = Field(default=40.0, gt=0)
    #: Anche il passaggio pre-evento della stessa orbita (circa il doppio delle
    #: PU): è ciò che fa il change detection, l'unico che migliora sulle
    #: etichette indipendenti.
    s1_riferimento: bool = True
    #: Il Climate Data Store (#856): ERA5 e CERRA orari per la pioggia
    #: d'addestramento, solo su scelta esplicita (``LIMEN_TRAIN_RAIN_SOURCE``).
    #: Senza ``cds_key`` vale la chiave dell'EWDS: è lo stesso token ECMWF
    #: (verificato il 7/12/2026).
    cds_url: str = "https://cds.climate.copernicus.eu/api"
    cds_key: SecretStr | None = None
    #: I file scaricati, uno per (dataset, giorno o mese): una richiesta già
    #: fatta non si ripete.
    cds_folder: str = Field(default_factory=lambda: str(radice_dati() / "cds"))

    @property
    def attivo(self) -> bool:
        return self.ewds_key is not None and bool(self.ewds_key.get_secret_value())

    @property
    def cds_secret(self) -> str | None:
        """La chiave del CDS, o quella dell'EWDS; ``None`` se non ce n'è nessuna."""
        for chiave in (self.cds_key, self.ewds_key):
            if chiave is not None and chiave.get_secret_value().strip():
                return chiave.get_secret_value().strip()
        return None


class PluviometriSettings(BaseSettings):
    """I pluviometri regionali per le zone franose (ARPA Lombardia, Meteotrentino).

    Il passo notturno ``pluviometri`` tiene l'archivio orario: riprende i mesi
    recenti e recupera lo storico un blocco di mesi per notte, così un server
    nuovo lo completa da solo senza tenere ferma la pipeline.
    """

    model_config = SettingsConfigDict(extra="ignore")

    attivo: bool = True
    #: Primo anno dell'archivio: prima del 2009 Meteotrentino salvava solo gli
    #: intervalli piovosi, e le ore asciutte non sarebbero misurate.
    dal_anno: int = Field(default=2009, ge=1987)
    #: Mesi dello storico recuperati al massimo per notte, per fonte.
    mesi_per_notte: int = Field(default=12, ge=1)
    #: Quanto lontano da una cella franosa un pluviometro le si associa.
    raggio_km: float = Field(default=5.0, gt=0.0)


class RadarArchiveSettings(BaseSettings):
    """L'archivio locale del radar DPC «Merging» (corretto con i pluviometri).

    L'API pubblica del DPC tiene circa cinque mesi: quello che non si salva
    in tempo si perde, e lo storico che serve al backtest e alle verifiche
    sparisce un mese alla volta. Vuoto ``RADAR_ARCHIVE__CARTELLA`` = il passo
    notturno non fa niente, come ogni sorgente non configurata.
    """

    model_config = SettingsConfigDict(extra="ignore")

    cartella: str = ""
    #: Quanto indietro guarda il passo: oltre quello che il DPC tiene ancora
    #: (~150 giorni) le richieste rispondono 403 e si contano come perse.
    giorni: int = Field(default=160, ge=1)
    #: File scaricati al massimo per notte: il primo giro recupera i mesi già
    #: pubblicati in poche notti senza tenere ferma la pipeline.
    file_per_notte: int = Field(default=1500, ge=1)
    #: Le frane leggono le ore passate dal «Merging» invece che dal modello
    #: (#360), e lo sweep orario aggiorna l'archivio delle ultime ore. Spento:
    #: misurato su 4 frane soltanto, sposta il champion V1.
    frane: bool = False

    @property
    def attivo(self) -> bool:
        return bool(self.cartella)

    @property
    def per_frane(self) -> bool:
        return self.attivo and self.frane


class WeatherBatchSettings(BaseSettings):
    """Il lotto meteo del notturno (#854): archivio delle corse, canary, potatura.

    Un passo solo del notturno, non uno schedule: ogni compito ha il suo tetto
    di tempo, e il lotto intero un budget. Un compito che non trova più budget
    si salta (``skipped``), non parte con un tetto a zero.
    """

    model_config = SettingsConfigDict(extra="ignore")

    #: Il tempo dell'intero lotto. Oltre, i compiti rimasti si saltano: la
    #: notte ha passi dopo (GloFAS dura ore) che non devono aspettare il meteo.
    budget_seconds: float = Field(default=5400.0, gt=0)
    archive_timeout_seconds: float = Field(default=3600.0, gt=0)
    canary_timeout_seconds: float = Field(default=300.0, gt=0)
    prune_timeout_seconds: float = Field(default=600.0, gt=0)


class WorkerSettings(BaseSettings):
    """Quando il worker si accorge di essere stato fermo, e a chi lo dice (#655).

    Dal 13 al 19/11/2026 la macchina è rimasta sospesa per cinque giorni e
    mezzo: nessuna riga in ``job_runs``, e se n'è accorto un report sei giorni
    dopo. Dentro lo stack nessun controllo può vederlo, perché è sospeso
    anche lui: al risveglio il worker lo dice, e mentre dorme lo dice il ping.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # Un buco fra due battiti riusciti più lungo di così è un'interruzione.
    # Il worker non scende mai sotto un riavvio da sentinella (watchdog +
    # attesa dello schema + 5 minuti, oggi 25): quello non è una notizia.
    interruzione_minuti: int = Field(default=30, ge=1)
    # Un monitor «push» su un'altra macchina (Uptime Kuma, healthchecks):
    # chiamato a ogni battito riuscito, avvisa quando smette di esserlo. Su
    # questa stessa macchina non serve: si sospenderebbe con lei. Vuoto = spento.
    ping_url: str = ""


class LabSettings(BaseSettings):
    """Il laboratorio degli esperimenti, il container ``limen-lab`` (#834).

    Esegue la coda di ``esperimenti`` una corsa alla volta, in un processo
    figlio: un backtest che finisce la memoria muore da solo, il runner lo
    segna fallito e passa al prossimo. Il worker delle previsioni è un altro
    container e non se ne accorge.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # Ogni quanto guarda la coda quando è vuota.
    intervallo_secondi: float = Field(default=60.0, gt=0)
    # Oltre questa durata la corsa si ferma e si segna fallita: un backtest
    # nazionale di un anno sta sotto, uno bloccato non occupa la coda per sempre.
    durata_massima_ore: float = Field(default=24.0, gt=0)
    # Ogni quanto, al massimo, scrive l'avanzamento nel database.
    avanzamento_secondi: float = Field(default=30.0, gt=0)
    # Dove ogni corsa scrive report, metriche e log: `<id>/<tentativo>`.
    cartella: Path = Path("reports/lab")
    # Una corsa `in_corso` senza battito da più di tanto è interrotta (#871).
    # Il battito arriva ogni `avanzamento_secondi`: il margine copre un DB lento.
    lease_secondi: float = Field(default=300.0, gt=0)
    # L'autorizzazione del laboratorio ad attivare da solo i parametri che
    # passano la policy (#880, config/parameter_promotion.yaml). Spenta, ogni
    # decisione resta in prova: registrata, non eseguita. Con
    # `ALERT__LEVEL=comune` una versione attiva decide l'allerta per comune.
    apply: bool = False
    # Il token degli strumenti MCP di scrittura del laboratorio (#884). Suo, non
    # `MCP_ADMIN_TOKEN` e senza ripiego su di lui: chi può lanciare un
    # monitor non per questo può decidere GO/NO-GO. Vuoto: gli strumenti non
    # esistono (fail-closed).
    admin_token: SecretStr | None = None
    # Le proposte valide del planner AI (#870) entrano in coda da sole, entro
    # i tetti di config/lab_planner.yaml. Spento (default): restano proposte,
    # e l'operatore le accetta con `limen lab proposals accept ID`.
    planner_enqueue: bool = False
    # Dove il planner può girare. Il laboratorio e lab-api lo spengono: non
    # hanno chiavi, il loro ruolo DB non scrive `spesa_llm`, e una chiamata
    # al gateway da lì sfuggirebbe al tetto mensile (#870).
    planner_allowed: bool = True
    # L'ora (UTC) della sessione giornaliera del planner nel servizio `lab-agents`.
    planner_hour_utc: int = Field(default=7, ge=0, le=23)
    # Ogni quanti minuti gira il decisore AI (`limen-lab-decider`, in `lab-agents`):
    # decide ciò che aspetta dentro i gate e chiude gli esiti delle decisioni passate.
    decider_interval_minutes: int = Field(default=60, ge=5)
    # La verifica settimanale degli agenti su un modello vero (limen-agents#24):
    # le quattro suite di sviluppo sul modello locale di `lab-agents`, con i
    # cancelli G2, G3, G4 e il verdetto in `#/lab`. Giorno (0 = lunedì) e ora UTC.
    live_eval_weekday: int = Field(default=6, ge=0, le=6)
    live_eval_hour_utc: int = Field(default=5, ge=0, le=23)
    # Casi per suite, sparsi sulla suite: un pilota, così una corsa su Claude
    # costa pochi centesimi. Gli stessi casi per il modello e per le regole.
    live_eval_cases_per_suite: int = Field(default=3, ge=1)
    # `lab-agents` parte solo come `limen_lab` (migrazione 125): collegato come
    # proprietario scriverebbe ovunque. Vero solo in sviluppo, dove c'è un ruolo solo.
    agents_allow_owner: bool = False
    # Il commento dell'LLM sulla revisione scientifica (#877, `limen lab
    # rivedi`). Spento (default): la revisione è solo la checklist
    # deterministica. Acceso aggiunge prosa, mai un cambio di voce o verdetto;
    # passa dal gateway e dal tetto mensile, e gira solo dove gira il planner.
    review_llm: bool = False
    # `limen lab book` (#881): una sintesi in prosa per pagina d'issue, dal
    # ruolo Summarizer, dentro il tetto mensile. Spenta, il registro è solo
    # deterministico; accesa, quel paragrafo cambia a ogni rigenerazione.
    book_summary: bool = False


class BackupSettings(BaseSettings):
    """Il backup notturno dello stato, fuori dal server (#304).

    Ha il suo object store, separato da quello dell'app: il backup deve
    sopravvivere al server, e un errore di configurazione dell'app non deve
    poterlo cancellare. Vuoti ``BACKUP__BUCKET`` e ``BACKUP__ROOT`` = il passo
    notturno si salta, e lo dice.
    """

    model_config = SettingsConfigDict(extra="ignore")

    backend: ObjectStoreBackend = ObjectStoreBackend.S3
    #: Solo per ``backend=filesystem``: utile in prova, non protegge da un
    #: guasto della macchina.
    root: Path | None = None
    bucket: str | None = None
    prefix: str = "limen"
    region: str | None = None
    endpoint_url: str | None = None
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None

    #: I backup più vecchi si cancellano, ma gli ultimi ``tieni_almeno``
    #: restano sempre: un notturno fermo per un mese non deve svuotare il bucket.
    retention_giorni: int = Field(default=30, ge=1)
    tieni_almeno: int = Field(default=3, ge=1)
    #: Oltre questa età dell'ultimo backup riuscito lo sweep orario avvisa.
    eta_massima_ore: int = Field(default=36, ge=1)
    #: Tabelle di cui si salva solo lo schema (pattern di ``pg_dump``): calde,
    #: derivate o ricaricabili dalle sorgenti. Misurate il 2026-10-24: ~29 GB
    #: di 31, contro ~2 GB di stato.
    solo_schema: tuple[str, ...] = (
        "public.risk_assessments*",
        "public.model_runs*",
        "public.latest_risk",
        "public.latest_forecast*",
        "public.rain_ens_forecast",
        "public.app_cache",
        "public.pai_hazard*",
        "public.flood_hazard*",
        "public.iffi_landslides",
        "public.osm_infrastructure",
        "public.osm_edifici",
        "public.esposizione_comuni",
    )
    #: Tabelle escluse del tutto (pattern di ``pg_dump``), schema compreso.
    #: ``sorgenti.*`` (#426) del tutto, non solo i dati: è il mosaico PAI
    #: e gli IFFI, gigabyte che `load-vectors` ricostruisce dai file, e con
    #: il commento-impronta ripristinato su tabelle vuote li salterebbe.
    escluse: tuple[str, ...] = ("public.tmp_*", "sorgenti.*")
    #: Cartelle salvate come tar.gz accanto al dump (per esempio ``mlruns``),
    #: separate da virgola.
    cartelle: str = ""
    #: Prefisso dei comandi PostgreSQL. Vuoto nel worker, che ha il client;
    #: ``docker exec -i limen-postgres`` dall'host, dove pg_dump non c'è.
    comando_pg: str = ""
    #: La connessione vista da ``pg_dump``: vuota = ``DB__CONNECTION_STRING``.
    #: Con ``comando_pg`` dentro un container serve quella del container.
    dsn: SecretStr | None = None
    #: La passphrase che cifra la CA dei sensori (#304). Sta nel .env
    #: dell'host, e una copia fuori dal server: senza, il backup non si apre.
    passphrase_ca: SecretStr | None = None
    #: La CA da salvare: vuota = ``$LIMEN_SENSORI_DIR/ca``.
    cartella_ca: Path | None = None
    #: Le versioni di ``dataset_versions`` (``sorgente:dataset``, LIKE) delle
    #: tabelle solo schema: dopo un ripristino si dimenticano, o il loader
    #: direbbe «già caricato» e le lascerebbe vuote.
    versioni_da_dimenticare: tuple[str, ...] = (
        "geoserver:flood:%",
        "osm:%",
        "ispra:idrogeo",
        "ispra:pir_comuni",
    )
    #: Un backup con meno di questa frazione delle righe di stato del
    #: precedente sospende la retention: un volume ricreato vuoto non deve
    #: far uscire dal bucket i backup buoni.
    soglia_crollo: float = Field(default=0.5, gt=0.0, le=1.0)

    @field_validator("passphrase_ca", mode="before")
    @classmethod
    def _passphrase_vera(cls, v: object) -> object:
        # `BACKUP__PASSPHRASE_CA=` scommentata vuota cifrerebbe la CA con la
        # stringa vuota, cioè in chiaro su un bucket di terzi.
        testo = v.get_secret_value() if isinstance(v, SecretStr) else v
        if testo in (None, ""):
            return None
        if isinstance(testo, str) and len(testo) < 20:
            raise ValueError("BACKUP__PASSPHRASE_CA: almeno 20 caratteri")
        return v

    @property
    def attivo(self) -> bool:
        if self.backend is ObjectStoreBackend.FILESYSTEM:
            return self.root is not None
        return bool(self.bucket)


class OpenMeteoSettings(BaseSettings):
    """Dove chiedere il meteo (#142).

    Vuote, si usano gli endpoint pubblici e non cambia niente. Valorizzate,
    puntano a un'istanza Open-Meteo propria — che e' open source e gira in
    Docker, quindi rispetta l'invariante "self-hosted, nessun cloud" fino in
    fondo e toglie il tetto di 10.000 chiamate al giorno che ha spento
    alluvione e incendio su tutta l'Italia.

    Portata (GloFAS) e onde hanno i loro due URL (#858): l'istanza propria
    le serve dal bucket AWS Open Data, verificato in produzione il 7/12/2026,
    e l'API pubblica ne pagava la quota (un 429 GloFAS il 1/12). Anche qui
    vuote vuol dire API pubblica.
    """

    model_config = SettingsConfigDict(extra="ignore")

    #: L'interruttore unico (#862). ``autonomous``: previsione, archivio,
    #: portate e onde dall'istanza ``instance_url``, tutte e quattro insieme;
    #: ``public``: tutte e quattro dall'API pubblica. Impostato, vince sui
    #: quattro URL singoli qui sotto, che restano ignorati: così non esiste
    #: uno stato mezzo e mezzo. Vuoto vuol dire il comportamento di prima,
    #: URL per URL. Corse passate e previsioni storiche non le cambia mai:
    #: l'istanza non le serve (``profile.PUBLIC_ONLY``). Lo scrive
    #: ``limen weather-profile`` (``scripts/weather_profile.sh autonomous`` /
    #: ``public``), il primo solo dopo il canary.
    profile: Literal["public", "autonomous"] | None = None
    #: La radice dell'istanza propria per il profilo ``autonomous``. Vuota
    #: vuol dire ``http://openmeteo:8080``, il nome del servizio sulla rete
    #: dello stack: da un container ``host.docker.internal:8085`` non arriva.
    instance_url: str | None = None
    #: Sostituisce `https://api.open-meteo.com/v1/forecast`. Da qui passano
    #: le due griglie grosse -- FWI e pioggia per nodo -- piu' quella
    #: pluviale dell'alluvione: e' il 95 % del traffico.
    forecast_url: str | None = None
    #: Sostituisce `https://archive-api.open-meteo.com/v1/archive`. Serve al
    #: backfill della catena FWI e ai backtest, non allo sweep.
    archive_url: str | None = None
    #: Sostituisce `https://flood-api.open-meteo.com/v1/flood` (GloFAS): lo
    #: scalare fluviale per AOI, la previsione per nodo senza chiave EWDS, i
    #: riferimenti notturni e l'archivio delle portate di `backtest-flood`.
    flood_url: str | None = None
    #: Sostituisce `https://marine-api.open-meteo.com/v1/marine`: l'altezza
    #: d'onda sul centroide, per il componente H delle frane.
    marine_url: str | None = None
    #: Il modello da nominare nelle richieste. Un'istanza propria serve solo
    #: i modelli che ha sincronizzato e non sa scegliere da se' come fa
    #: `best_match` sull'API pubblica: senza questo risponde a vuoto.
    #: Per l'Italia `dwd_icon_eu` (7 km, umidita' del suolo e neve comprese);
    #: per l'archivio il sync e' `copernicus_era5` (``models=era5``).
    models: str | None = None
    #: La ridondanza della lettura meteo dello sweep (#859): i modelli da
    #: provare **dopo** ``models``, in ordine e separati da virgola (per
    #: esempio ``icon_eu,gfs_global``). Si passa al successivo quando la
    #: corsa del modello è ferma (``static/meta.json`` del bucket, solo con la
    #: previsione sull'istanza propria) o la sua serie di pioggia è vuota o
    #: finisce prima della valutazione. Un modello solo per tick, mai misti
    #: nella finestra; il modello usato va in ``ctx.notes["meteo"]``. Tutti
    #: falliti ⇒ «non misurato». Vuota ⇒ nessun ripiego, comportamento di prima.
    #: Lo stesso endpoint configurato: mai un ripiego verso l'API pubblica.
    sweep_fallback_models: str | None = None
    #: Il bucket da cui l'istanza propria sincronizza (``REMOTE_DATA_DIRECTORY``
    #: del compose ``meteo``): la pagina «Meteo» (#861) ne legge
    #: ``<dominio>/static/meta.json`` per sapere l'ultima corsa di ogni modello.
    #: Vuoto ⇒ il bucket pubblico AWS Open Data di Open-Meteo, senza account.
    bucket_url: str | None = None
    #: Sostituisce `https://previous-runs-api.open-meteo.com/v1/forecast`
    #: (``precipitation_previous_dayN``, il correttore della pioggia). Vuota
    #: vuol dire API pubblica: l'istanza propria non serve queste variabili,
    #: risponde 200 tutto ``null`` (misurato il 7/12/2026, #855).
    previous_runs_url: str | None = None
    #: Sostituisce `https://historical-forecast-api.open-meteo.com/v1/forecast`
    #: (pioggia emessa dei backtest di frane e alluvioni). Vuota vuol dire API
    #: pubblica, con la stessa riserva di ``previous_runs_url``.
    historical_forecast_url: str | None = None
    #: L'archivio delle corse emesse (#855): un file per (modello, corsa)
    #: sotto questa cartella. Vuota vuol dire ``$DATA_ROOT/archivio/meteo-corse``.
    run_archive_dir: str | None = None
    #: I modelli archiviati, separati da virgola. Solo quelli che l'istanza
    #: serve con ``run=`` dal bucket: ``ecmwf_ifs025`` sì, ``dwd_icon_eu`` si
    #: è fermato sul bucket il 30/11/2026.
    run_archive_models: str = "ecmwf_ifs025"
    #: Ore di ogni corsa che si tengono: 72 coprono gli anticipi +24/+48/+72 h
    #: dei backtest.
    run_archive_hours: int = Field(default=72, ge=1, le=384)
    #: Quanto indietro cercare corse non ancora archiviate. Il bucket le tiene
    #: per circa tre mesi (dal 5/9/2026 al 7/12/2026): un recupero una tantum
    #: si fa con un valore grande, il giro quotidiano con 48 h.
    run_archive_lookback_hours: int = Field(default=48, ge=6)
    #: Giorni di corse da tenere; 0 vuol dire per sempre. L'archivio pesa
    #: circa 0,1 GB l'anno per il reticolo Italia a 0,25°: il default tiene
    #: tutto, perché i backtest vogliono la storia lunga.
    run_archive_retention_days: int = Field(default=0, ge=0)

    @property
    def sweep_fallback(self) -> tuple[str, ...]:
        """``sweep_fallback_models`` come tupla ordinata, senza vuoti né doppioni."""
        names = (m.strip() for m in (self.sweep_fallback_models or "").split(","))
        return tuple(dict.fromkeys(m for m in names if m))

    @field_validator("profile", mode="before")
    @classmethod
    def _profilo_vuoto(cls, v: object) -> object:
        # Il compose passa ``${OPENMETEO__PROFILE:-}``: vuoto vuol dire «non scelto».
        return v or None


class MonitoringSettings(BaseSettings):
    """Drift + retraining monitor cadence + thresholds (V2)."""

    model_config = SettingsConfigDict(extra="ignore")

    psi_warn: float = Field(default=0.1, ge=0.0)
    psi_alert: float = Field(default=0.25, ge=0.0)
    ks_alert: float = Field(default=0.2, ge=0.0)
    prediction_drift_alert: float = Field(default=0.15, ge=0.0)
    # APScheduler cadence — coarse, drift checks aren't a hot path.
    drift_check_hours: int = Field(default=24, ge=1)
    enable_drift_monitoring: bool = True
    # Features whose distribution is compared training-vs-live (#482); each
    # must exist both in training_samples.features and in the shadow's
    # persisted breakdown["features"] (same keys, same scales). Empty = every
    # feature of the vector the challenger persisted. The trigger reads the
    # worst one (`drift.peggiore`).
    drift_features: list[str] = Field(default_factory=list)


class GeoServerSourceSettings(BaseSettings):
    """Where the ISPRA and ISTAT vector tables are read from.

    ``limen geoserver-sync``, ``seed-municipalities`` and the comune lookup read the
    IFFI inventory, the PAI and hydraulic mosaics and the ISTAT boundaries
    from PostGIS tables named after their shapefiles. Since #426 they live by
    default in Limen's **own** database, schema ``sorgenti``, loaded by
    ``limen load-vectors``: GeoServer is no longer needed for the numbers,
    only for the WMS overlays. Setting ``db_dsn`` points them back at an
    external PostGIS — the mcp-geo-server one, whose tables sit in ``public``.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # Empty ⇒ Limen's own database. Set ⇒ an external PostGIS, e.g. the
    # mcp-geo-server one on port 55433.
    db_dsn: str | None = None
    # Empty ⇒ ``sorgenti`` in Limen's database, ``public`` in an external one.
    schema_name: str | None = None

    def sorgente(self, db: DBSettings) -> tuple[str, str]:
        """(DSN, schema) to read the vector tables from."""
        if self.db_dsn:
            return self.db_dsn, self.schema_name or "public"
        return db.connection_string, self.schema_name or "sorgenti"


class EvidenzeSettings(BaseSettings):
    """Le evidenze delle librerie per l'analista del rischio (#781).

    Le legge :mod:`limen_core.evidence` con le funzioni Python delle librerie:
    pioggia radar, frane vicine, terremoti, pericolo incendi, fuochi FIRMS,
    portate GloFAS, attivazioni Copernicus EMS, movimento del suolo EGMS
    sulle celle in testa. Spento di default: l'analista lavora solo sulla
    valutazione del motore.

    Dalla 0.8 di limen-core il piano di default legge anche ``river_discharge``
    e ``flood_activations`` per le alluvioni e ``ground_motion`` per le frane.
    ``river_discharge`` legge l'archivio GloFAS su disco
    (``$GLOFAS_EWDS_DATA_DIR``, altrimenti ``$DATA_ROOT/glofas-ewds``);
    ``ground_motion`` vuole la chiave CLMS in ``EGMS_SERVICE_KEY`` o
    ``EGMS_SERVICE_KEY_FILE``. Senza, quelle letture restano fuori come una
    fonte spenta. Dalla 0.13 il piano di default legge anche ``land_cover``
    (imperviousness per le alluvioni, copertura arborea per gli incendi) sulle
    prime tre celle: fino a tre richieste EEA in più per corsa.

        EVIDENZE__ENABLED=true
        EVIDENZE__PIANO='{"flood": [["radar_rain", 2, {"hours": 6}]]}'

    **Gli strumenti** (fase 2 di #781, spenti di default). Con
    ``EVIDENZE__STRUMENTI=true`` e un fornitore che sa chiamare strumenti
    (Anthropic, OpenAI, Foundry) l'analista sceglie da sé le letture sulle
    celle in testa, in un ciclo limitato da giri, chiamate e tempi
    (``limen_agents.llm.tool_loop.ToolLoopLimits``). Con un fornitore che non
    li sa chiamare (llama.cpp, Ollama, lo stub), o se il ciclo fallisce,
    l'analista torna al piano qui sopra: le letture di ``EVIDENZE__ENABLED``,
    fatte solo allora.

        EVIDENZE__STRUMENTI=true
        EVIDENZE__STRUMENTI_PER_PERICOLO='{"landslide": ["radar_rain", "landslides_near"]}'
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = False
    #: Il tempo massimo di una lettura.
    timeout_s: float = Field(default=20.0, gt=0)
    #: Il tempo massimo di tutte le letture di un'esecuzione.
    budget_s: float = Field(default=60.0, gt=0)
    #: Le letture per pericolo, ``[lettura, celle, parametri]``; un pericolo
    #: assente usa ``limen_core.evidence.DEFAULT_PLAN``.
    piano: dict[str, list[tuple[str, int, dict[str, Any]]]] = Field(default_factory=dict)

    #: L'analista sceglie le letture da sé, dove il fornitore lo permette.
    strumenti: bool = False
    #: I giri del modello che possono chiedere strumenti (uno in più risponde).
    strumenti_max_giri: int = Field(default=3, ge=0, le=10)
    #: Le chiamate a strumenti di tutta un'analisi.
    strumenti_max_chiamate: int = Field(default=8, ge=0, le=50)
    #: Il tempo massimo di una chiamata a uno strumento.
    strumenti_timeout_s: float = Field(default=20.0, gt=0)
    #: Il tempo massimo di tutto il ciclo, chiamate al modello comprese.
    strumenti_budget_s: float = Field(default=120.0, gt=0)
    #: Quanto lontano dalle celle in testa un punto può essere letto.
    strumenti_distanza_km: float = Field(default=50.0, gt=0, le=500)
    #: Gli strumenti per pericolo (nomi di ``limen_agents.evidence_tools.
    #: READING_TOOLS``); un pericolo assente usa ``DEFAULT_TOOLS``.
    strumenti_per_pericolo: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("strumenti_per_pericolo")
    @classmethod
    def _strumenti_noti(cls, valore: dict[str, list[str]]) -> dict[str, list[str]]:
        # Un nome sbagliato si scopre all'avvio, non a metà di un'analisi.
        from limen_agents.evidence_tools import READING_TOOLS

        pericoli = {h.value for h in HazardType}
        if fuori := sorted(set(valore) - pericoli):
            raise ValueError(f"pericoli sconosciuti {fuori}; sono {sorted(pericoli)}")
        ignoti = sorted({n for nomi in valore.values() for n in nomi} - set(READING_TOOLS))
        if ignoti:
            raise ValueError(f"strumenti sconosciuti {ignoti}; sono {sorted(READING_TOOLS)}")
        return valore

    def limiti_strumenti(self) -> ToolLoopLimits:
        """I limiti del ciclo come ``ToolLoopLimits`` di limen-agents."""
        from limen_agents.llm.tool_loop import ToolLoopLimits

        return ToolLoopLimits(
            max_rounds=self.strumenti_max_giri,
            max_tool_calls=self.strumenti_max_chiamate,
            tool_timeout_s=self.strumenti_timeout_s,
            total_timeout_s=self.strumenti_budget_s,
        )

    def tabella_strumenti(self) -> dict[str, tuple[str, ...]]:
        """Gli strumenti per pericolo: i default di limen-agents, sovrascritti dalla tabella."""
        from limen_agents.evidence_tools import DEFAULT_TOOLS

        return {**DEFAULT_TOOLS, **{k: tuple(v) for k, v in self.strumenti_per_pericolo.items()}}


class KgSettings(BaseSettings):
    """Knowledge-graph sidecar (V2.x advisory grounding).

    Off by default. The deterministic scoring path runs unchanged when
    the KG is disabled; with it enabled, the BriefingAgent calls the
    sidecar via :mod:`limen.agents.grounding.kg_client` with a short
    timeout and caches results in ``app_cache``. KG failures NEVER
    block the workflow and NEVER alter numeric scores.
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = False
    # REST endpoint of the knowledge-graph FastAPI service (the project's
    # sidecar). MCP is also supported via the same transport layer.
    base_url: str = "http://localhost:8000"
    # Stable thread id under which the landslide corpus is ingested.
    thread_id: str = "landslide-kb"
    # Short timeout — the briefing must NEVER stall on KG latency.
    timeout_seconds: float = Field(default=3.0, gt=0.0, le=30.0)
    # How long a (region, mechanism) grounding result stays cached.
    cache_ttl_seconds: int = Field(default=3600, ge=60, le=86_400)
    # Optional bearer token for the KG sidecar (None ⇒ unauthenticated).
    api_token: SecretStr | None = None
    # Top-K passages to ask for; the BriefingAgent surfaces the first N.
    top_k: int = Field(default=4, ge=1, le=20)


class AlertSettings(BaseSettings):
    """Alert-dispatch rules used by the AlertDispatchExecutor."""

    model_config = SettingsConfigDict(extra="ignore")

    # Minimum :class:`RiskLevel` to dispatch. Stored as a string so
    # operators can override via env without importing the enum.
    # Default Moderate: the §2.5 gauge-rain validation measured that real
    # landslides reach High in only ~3% of cases even with perfect rain, so a
    # High-only pipeline is effectively silent. Sub-High dispatches are gated
    # by each hazard's `alerts.min_predisposition` (#477) to keep them selective.
    min_level: Literal["Low", "Moderate", "High", "VeryHigh"] = "Moderate"
    # Window during which a repeat alert for the same cell is suppressed.
    dedup_window_minutes: int = Field(default=180, ge=0)
    # How many top-priority cells to mention explicitly in the payload.
    top_k: int = Field(default=5, ge=1, le=50)
    # Public map base URL used to build deep links inside the payload.
    map_base_url: str = "http://localhost:5173"
    # `cell`: l'allerta di sempre, per cella. `comune`: l'allerta pubblica per
    # comune (#884), letta da `comune_alerts` con la regola in vigore. Il
    # default resta `cell` finché il carico non è stato confrontato.
    level: Literal["cell", "comune"] = "cell"


class ForecastSettings(BaseSettings):
    """Scheduled predictive runs (event-driven pipeline). ON by default."""

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = True
    # Predictive horizon: score at now + this many hours with forecast rain.
    horizon_hours: int = Field(default=48, ge=1, le=384)
    # A orari fissi UTC, non «ogni sei ore dall'avvio» (#489): con
    # l'intervallo ogni riavvio del worker spostava la corsa successiva, e il
    # 7-8 novembre 2026 sono passate 19 ore senza avvisi. Stesse ore della
    # previsione per cella, trenta minuti dopo: quella corsa (12-22 minuti,
    # dalle :20) scarica la previsione GloFAS dall'EWDS che l'alluvione di
    # questo job legge da `glofas_previsione`.
    hours_utc: list[int] = Field(default=[2, 8, 14, 20], min_length=1)
    minute: int = Field(default=50, ge=0, le=59)
    # Minimum champion level a forecast cell must reach to trigger an alert.
    min_level: Literal["Low", "Moderate", "High", "VeryHigh"] = "High"
    # Repeat predictive alerts for the same (AOI, horizon) are suppressed
    # inside this window — coarser than the operational per-cell dedup.
    dedup_window_hours: int = Field(default=24, ge=0)
    # Optional cap on cells per AOI (smoke/dev); None = full grid.
    cell_limit: int | None = None

    @property
    def interval_hours(self) -> int:
        """Il buco più lungo fra due corse, giro di mezzanotte compreso."""
        ore = sorted(set(self.hours_utc))
        return max((b - a) % 24 or 24 for a, b in zip(ore, ore[1:] + ore[:1], strict=True))


class NowcastSettings(BaseSettings):
    """DPC radar (SRI) nowcast trigger. ON by default."""

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = True
    # How often the radar sweep polls the latest SRI frame.
    interval_minutes: int = Field(default=15, ge=5)
    # Rain intensity (mm/h) that counts as a trigger signal.
    min_intensity_mmh: float = Field(default=30.0, gt=0)
    # At least this many 1 km pixels over threshold inside the AOI bbox
    # (a single hot pixel is usually radar clutter).
    min_pixels: int = Field(default=3, ge=1)
    # Skip AOIs whose latest assessment is fresher than this.
    cooldown_minutes: int = Field(default=45, ge=0)
    # I temporali che la sveglia salva per la mappa e l'API (#643): macchie
    # sopra questa intensità. 10 mm/h disegna i nuclei convettivi
    # (dpc-radar); è un'informazione, non decide la sveglia.
    storm_mmh: float = Field(default=10.0, gt=0)
    # Spento (#643): la sveglia legge l'SRI corretto con la mappa del bias di
    # dpc-radar (il solo radar legge 1,6-1,7 volte il «Merging» intorno a Roma,
    # Genova e Milano, meno della metà a Palermo). Si accende dopo la misura.
    bias_correction: bool = False


class FirmsSettings(BaseSettings):
    """NASA FIRMS active-fire hotspots (VIIRS 375 m / MODIS 1 km, NRT).

    Fail-closed: without ``FIRMS_MAP_KEY`` the feed is inert — the free
    key is per-user, so there is no sensible default to fall back on.
    """

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = True
    map_key: SecretStr | None = None
    # NRT latency is ~3 h, so polling faster buys nothing.
    interval_minutes: int = Field(default=45, ge=5)
    sources: list[str] = Field(
        default_factory=lambda: [
            "VIIRS_SNPP_NRT",
            "VIIRS_NOAA20_NRT",
            "VIIRS_NOAA21_NRT",
        ]
    )
    # FIRMS caps the area endpoint at 1..5 trailing days per request.
    day_range: int = Field(default=1, ge=1, le=5)
    # VIIRS reports a category; MODIS a 0..100 percentage. Industrial
    # flares and sun glint show up mostly as low-confidence detections.
    min_confidence: Literal["low", "nominal", "high"] = "nominal"
    min_confidence_pct: int = Field(default=50, ge=0, le=100)
    min_frp_mw: float = Field(default=0.0, ge=0.0)
    # A single detection is not an event: require a cluster before an AOI
    # is triggered or its post-fire window is opened.
    min_hotspots: int = Field(default=2, ge=1)
    trigger_window_hours: int = Field(default=24, ge=1)
    # Skip AOIs whose latest assessment is fresher than this.
    cooldown_minutes: int = Field(default=90, ge=0)
    # National bbox (west, south, east, north) — one transaction per source.
    bbox: tuple[float, float, float, float] = (6.0, 35.0, 19.0, 48.0)

    @property
    def active(self) -> bool:
        """Feed is usable: switched on *and* a MAP_KEY is present."""
        return self.enabled and self.map_key is not None


class ReportSettings(BaseSettings):
    """Daily national report dispatched on the notification channels."""

    model_config = SettingsConfigDict(extra="ignore")

    enabled: bool = True
    # UTC hour of the daily dispatch (07:00 Europe/Rome in winter = 06 UTC).
    hour_utc: int = Field(default=6, ge=0, le=23)

    # --- Report HTML statico (job limen-html-report) ---
    html_enabled: bool = True
    html_interval_hours: int = Field(default=1, ge=1)
    html_run_at_startup: bool = True
    html_output_dir: Path = Path("site")
    html_max_clusters: int = Field(default=50, ge=1)
    html_min_level: RiskLevel = RiskLevel.High
    html_cluster_eps_deg: float = Field(default=0.02, gt=0)
    # Salienza: quando un AOI ha più di *trigger* celle a rischio, invece di
    # clusterizzare l'intera macchia (mezza regione a Moderate) si evidenziano
    # solo le celle che spiccano sullo sfondo: score >= percentile(ref) + margin.
    # Il resto ("coda lunga") è riportato come conteggio, mai scartato in silenzio.
    html_salience_volume_trigger: int = Field(default=200, ge=1)
    html_salience_reference_pct: float = Field(default=0.5, ge=0.0, le=1.0)
    html_salience_min_anomaly: float = Field(default=0.08, ge=0.0)
    html_archive_keep: int = Field(default=240, ge=1)
    html_basemap_url_template: str = "https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
    html_basemap_attribution: str = "© OpenStreetMap contributors © CARTO"
    html_publish: bool = False


class McpSettings(BaseSettings):
    """Server MCP ``limen-ops``."""

    model_config = SettingsConfigDict(extra="ignore")

    # L'estensione sperimentale MCP Events (#371), solo poll: spenta finché la
    # specifica è una bozza. `MCP__EVENTI=true` la annuncia nelle capability.
    eventi: bool = False
    # Gli strumenti di sola lettura sui dati aperti di limen-agents (pioggia
    # radar, frane IFFI, terremoti, incendi, portate, attivazioni EMS,
    # movimento del suolo, `evidence`, `check_numbers`) accanto ai `tool_*`
    # di Limen. Nessuna credenziale propria: le chiavi (FIRMS, EGMS) sono
    # quelle dell'ambiente, e senza una chiave quella fonte risponde di no.
    # `MCP__DATI_APERTI=false` lascia solo gli strumenti di Limen.
    dati_aperti: bool = True


class VerifySettings(BaseSettings):
    """Fact-checking of archived report zones vs real events (#17)."""

    model_config = SettingsConfigDict(extra="ignore")

    # Match radius from a zone's cells (m), computed in EPSG:3035. ~grid scale.
    match_radius_m: float = Field(default=2000.0, gt=0.0)
    # Window after valuation_time in which an event counts as triggered.
    horizon_hours: int = Field(default=72, ge=1)
    # Extra wait before a build is verifiable (late-arriving events).
    grace_hours: int = Field(default=24, ge=0)


class ContributiSettings(BaseSettings):
    """I contributi degli esperti dall'ispettore della cella.

    Partono per mail con il server SMTP di ``NOTIFICATIONS__EMAIL`` ma verso
    destinatari propri: chi cura il progetto non è il centro operativo che
    riceve le allerte. Non si salvano: senza destinatari o senza SMTP il
    modulo risponde che il contributo non è partito.
    """

    model_config = SettingsConfigDict(extra="ignore")

    destinatari: list[str] = Field(default_factory=list)
    max_per_ip_ora: int = Field(default=3, ge=1)
    # Un tetto complessivo, perché un indirizzo IP si cambia e la casella che
    # riceve è di una persona.
    max_totali_ora: int = Field(default=30, ge=1)
    # Sotto questo tempo di compilazione il modulo l'ha riempito un programma.
    secondi_minimi: float = Field(default=5.0, ge=0.0)


class InstallazioneSettings(BaseSettings):
    """Il token delle azioni di installazione (#403, epic #409).

    Non è un login: niente utenti, niente sessioni, niente dati personali.
    È lo schema di ``MCP_ADMIN_TOKEN``: chi installa lo trova nel ``.env``
    (``nuovo_host.sh`` lo genera) e la pagina ``#/installazione`` lo manda
    con le azioni che cambiano qualcosa — avviare un download. Leggere lo
    stato resta pubblico. Vuoto ⇒ azioni disabilitate (fail-closed).
    """

    model_config = SettingsConfigDict(extra="ignore")

    token: SecretStr | None = None
    #: Le regioni da seminare (#407), separate da virgole: ``it-puglia`` o solo
    #: ``puglia``. Vuoto o ``tutte`` ⇒ tutta Italia. Una Protezione Civile regionale non ha
    #: bisogno delle 312.550 celle delle venti regioni; le altre si aggiungono
    #: dopo dalla pagina, e costano solo la regione aggiunta.
    regioni: str = ""

    @property
    def abilitato(self) -> bool:
        """Le azioni sono aperte solo con un token non vuoto: fail-closed."""
        return self.token is not None and bool(self.token.get_secret_value().strip())

    @property
    def regioni_scelte(self) -> list[str] | None:
        """Gli id delle regioni scelte, ``None`` per tutta Italia."""
        ids = [
            r if r.startswith("it-") else f"it-{r}"
            for r in (p.strip().lower() for p in self.regioni.replace(" ", ",").split(","))
            if r and r != "tutte"
        ]
        return ids or None


class PubblicoSettings(BaseSettings):
    """L'indirizzo con cui questa installazione si raggiunge da fuori (#517).

    Uno per installazione, chiesto da ``nuovo_host.sh``: da qui si ricavano il
    broker MQTT e il webhook TTN dei sensori, e nginx il ``server_name``. Vuoto
    ⇒ le funzioni che vanno raggiunte da fuori non si offrono: un default qui
    manderebbe i sensori di chi installa sul server di qualcun altro.
    """

    model_config = SettingsConfigDict(extra="ignore")

    url: str = ""

    @property
    def host(self) -> str | None:
        """L'host dell'URL, senza schema, porta né percorso; ``None`` se manca."""
        resto = self.url.strip().split("://", 1)[-1]
        host = resto.split("/", 1)[0].rsplit("@", 1)[-1].split(":", 1)[0].strip().lower()
        return host or None


class OpenDecisionSettings(BaseSettings):
    """Limen come situation room di OpenDecision (#768).

    Solo letture: i quattro strumenti del protocollo delle applicazioni su
    ``limen-ops`` e il collegamento «Apri in OpenDecision» nella situazione
    del comune. Niente viene scritto né conservato di una decisione firmata.
    """

    model_config = SettingsConfigDict(extra="ignore")

    # `describe_application`, `gather_evidence`, `on_decision` e
    # `report_outcome` su limen-ops. Spenti: i client di oggi vedono gli
    # stessi strumenti di prima finché chi amministra non registra Limen.
    mcp_tools: bool = False
    # L'indirizzo pubblico dell'istanza OpenDecision e l'id con cui Limen vi è
    # registrato: insieme danno il link `/nuova?app=…`. Vuoto ⇒ nessun link.
    public_url: str = ""
    app_id: str = "limen"
    # Sotto i 10 s di `OD_APP_TIMEOUT` (la chiamata a mano), e quindi anche
    # sotto i 120 s della raccolta automatica.
    timeout_s: float = Field(default=8.0, gt=0.0, le=110.0)
    # Quanto indietro guardare nel registro delle verifiche del comune.
    events_window_days: int = Field(default=365, ge=1, le=3650)


def _env_files() -> tuple[str, ...]:
    """I file per contesto e poi il .env, che vince: come `scripts/env.sh`.

    `env/` sta accanto al .env vero, che in un worktree può essere un link."""
    main = Path(".env")
    folder = main.resolve().parent / "env" if main.exists() else Path("env")
    return (*sorted(str(p) for p in folder.glob("*.env")), ".env")


ENV_FILES = _env_files()


class Settings(BaseSettings):
    """Top-level application settings."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
        case_sensitive=False,
    )

    db: DBSettings = Field(default_factory=DBSettings)
    object_store: ObjectStoreSettings = Field(default_factory=ObjectStoreSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    notifications: NotificationsSettings = Field(default_factory=NotificationsSettings)
    contributi: ContributiSettings = Field(default_factory=ContributiSettings)
    installazione: InstallazioneSettings = Field(default_factory=InstallazioneSettings)
    alert: AlertSettings = Field(default_factory=AlertSettings)
    forecast: ForecastSettings = Field(default_factory=ForecastSettings)
    report: ReportSettings = Field(default_factory=ReportSettings)
    verify: VerifySettings = Field(default_factory=VerifySettings)
    nowcast: NowcastSettings = Field(default_factory=NowcastSettings)
    firms: FirmsSettings = Field(default_factory=FirmsSettings)
    iot: IotSettings = Field(default_factory=IotSettings)
    hazards: HazardsSettings = Field(default_factory=HazardsSettings)
    scoring: ScoringSettings = Field(default_factory=ScoringSettings)
    training: TrainingSettings = Field(default_factory=TrainingSettings)
    egms: EgmsSettings = Field(default_factory=EgmsSettings)
    geodati: GeodatiSettings = Field(default_factory=GeodatiSettings)
    copernicus: CopernicusSettings = Field(default_factory=CopernicusSettings)
    satellite: SatelliteSettings = Field(default_factory=SatelliteSettings)
    wekeo: WekeoSettings = Field(default_factory=WekeoSettings)
    radar_archive: RadarArchiveSettings = Field(default_factory=RadarArchiveSettings)
    weather_batch: WeatherBatchSettings = Field(default_factory=WeatherBatchSettings)
    pluviometri: PluviometriSettings = Field(default_factory=PluviometriSettings)
    backup: BackupSettings = Field(default_factory=BackupSettings)
    worker: WorkerSettings = Field(default_factory=WorkerSettings)
    lab: LabSettings = Field(default_factory=LabSettings)
    monitoring: MonitoringSettings = Field(default_factory=MonitoringSettings)
    openmeteo: OpenMeteoSettings = Field(default_factory=OpenMeteoSettings)
    kg: KgSettings = Field(default_factory=KgSettings)
    evidenze: EvidenzeSettings = Field(default_factory=EvidenzeSettings)
    geoserver_source: GeoServerSourceSettings = Field(default_factory=GeoServerSourceSettings)
    pubblico: PubblicoSettings = Field(default_factory=PubblicoSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)
    opendecision: OpenDecisionSettings = Field(default_factory=OpenDecisionSettings)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_json: bool = False

    # Workflow toggles
    # `enable_insitu` gates the conditional IoT (sensor_fetch) edge in the
    # MAF workflow. V1 default = False (no IoT). V1.5 will flip this when
    # the real sensor ingestion lands.
    enable_insitu: bool = False
    # Issue #8: dynamic flood feed (forecast rain + GloFAS river discharge +
    # marine surge), scaled by the ISPRA hydraulic hazard. ON by default — flood
    # risk is a first-class output alongside landslides. Each signal degrades to
    # None where not applicable (inland ⇒ no marine, off-reach ⇒ no discharge),
    # so the assessment stays correct. Set False to disable the extra fetches.
    # NOT the flood hazard. This gates the dynamic hydrology signals that feed
    # component H of *landslide* scoring (issue #8). The flood hazard is a
    # separate engine selected through HAZARDS__ENABLED (Fase 3, issue #63).
    enable_flood_forecast: bool = True
    # Rainfall sampling-node grid step (degrees) for the live MeteoFetch —
    # each cell gets the series of its nearest node instead of one AOI-wide
    # centroid series. 0 disables the grid (centroid-only).
    meteo_rain_node_deg: float = Field(default=0.25, ge=0.0)

    # Provider credentials are read as *top-level* env vars (no nesting) so the
    # canonical names from each vendor's SDK keep working unchanged.
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    foundry_endpoint: str | None = None
    foundry_api_key: SecretStr | None = None
    azure_ai_endpoint: str | None = None
    azure_ai_api_key: SecretStr | None = None
    anthropic_foundry_endpoint: str | None = None
    anthropic_foundry_api_key: SecretStr | None = None
    # Le chiavi delle librerie col nome che hanno nella libreria (egms-client,
    # firms-client): una variabile sola per Limen e per la libreria. Vincono
    # su EGMS__SERVICE_KEY*, FIRMS__MAP_KEY, letti ancora per un rilascio.
    egms_service_key: SecretStr | None = None
    egms_service_key_file: str | None = None
    firms_map_key: SecretStr | None = None

    @model_validator(mode="after")
    def _chiavi_delle_librerie(self) -> Settings:
        if self.egms_service_key is not None and self.egms_service_key.get_secret_value().strip():
            self.egms.service_key = self.egms_service_key
        if (self.egms_service_key_file or "").strip():
            self.egms.service_key_file = self.egms_service_key_file
        if self.firms_map_key is not None and self.firms_map_key.get_secret_value().strip():
            self.firms.map_key = self.firms_map_key
        return self

    @model_validator(mode="after")
    def _ingressi_sensori_da_url_pubblico(self) -> Settings:
        registrazione = self.iot.cittadini.registrazione
        host = self.pubblico.host
        if host is not None:
            registrazione.broker_pubblico = registrazione.broker_pubblico or f"mqtts://{host}:8883"
            registrazione.webhook_ttn_pubblico = (
                registrazione.webhook_ttn_pubblico or f"https://{host}/sensori/v2/ttn"
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached :class:`Settings` singleton.

    Callers should always go through this function rather than instantiating
    :class:`Settings` directly so that environment changes during the lifetime
    of a process are intentional.
    """
    return Settings()
