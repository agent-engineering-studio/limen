# Forecast maturity checks and final acceptance of the forecasts

Date: 2026-12-27. Status: approved 2026-12-27, extended the same day with FR-020, FR-021 and FR-022, and with FR-014.5 changed. Issues: #1044, #1054, #1055, #1056, #1057.
Epic: #1048.

## Intent

Six open issues wait for data that does not exist yet. An issue that only waits gets forgotten.
The curator wants each of them to become a check that watches its own data, runs when the data is
mature, and reports the result. The curator also wants one final acceptance that verifies the truth
of the data and the soundness of the method before Limen's forecasts are presented to others.

The lab already has periodic runs (`every`), start dates (`not_before`), reports and a public page.
This change adds what is missing: a readiness condition measured on the data, one list of all the
checks, and the acceptance protocol.

## Scenarios

### S1: Data becomes mature

- **Given** the first comparable day is over, **when** the lab reads the register the next day,
  **then** it queues the comparison with the bulletin by itself, and the next morning summary says so.

### S2: Data is still missing

- **Given** GloFAS v5 reforecasts are not published, **when** the curator opens the list, **then** the
  check says "waiting", what it waits for, the value measured today and the value it needs.

### S3: Final acceptance

- **Given** a hazard has enough verified events, **when** the acceptance runs, **then** it gives GO,
  NO-GO or INCONCLUSIVE for that hazard, with the evidence for data, method and results.

## Requirements

### The register

- **FR-001**: `src/limen/config/forecast_checks.yaml` MUST list every check with: id, question in
  Italian and English, origin issue, readiness condition, lab command, completion criterion copied
  from the issue without loosening it, and next step for each outcome.
- **FR-002**: A readiness condition MUST be a typed rule with a number, evaluated on stored data. The
  first version has: comparable days, verified events and episodes per hazard, Limen errors to
  explain, consecutive days of fact-checking, and a passed source canary.
- **FR-003**: Each check MUST be in exactly one state: `waiting`, `mature`, `running`, `passed`,
  `failed`, `inconclusive`, `unknown`. `unknown` means the condition could not be read. It MUST NOT be
  shown as `waiting` or `passed`.
- **FR-004**: The lab MUST queue the command of a `mature` check through the ordinary queue, at most
  once per check and period.
- **FR-005**: `forecast-vs-bulletin` and `disagreements` MUST become lab commands, repeated weekly
  once mature.
- **FR-006**: An `inconclusive` check MUST stay in the register and run again in the next period. It
  leaves the list only when it passes, fails, or the curator withdraws it with a written reason.

### The first checks

- **FR-007**: The register MUST contain these checks:

| Check | From | Mature when | Done when |
|---|---|---|---|
| Limen against the bulletin | #1054 | one comparable day | the report is published |
| Causes of the errors | #1055 | the comparison lists an error of Limen | the measure says whether a model beats the simple rule, with the number of cases, or the curator writes a NO-GO |
| From cause to proposal | #1056 | one error has a cause | one real error reaches an accepted or rejected proposal |
| Automatic fact-checking | #1057 | seven days have passed | seven days in a row succeed without intervention |
| GloFAS v5 reforecast | #1044 | the canary finds a v5 cycle | the criteria of #1044 are met |
| Hit rate and load, per hazard | #345 | 30 events in 10 episodes | the acceptance gives its verdict |

- **FR-020**: The register MUST also contain six checks that repeat with no end date. They measure and
  propose; they never pass for good:

| Check | Repeats | Mature when | What it reports |
|---|---|---|---|
| Forecast against the score of the day | daily | one day has both the +24 h forecast and the day's score for every comune | comuni in alert in both, only in the forecast, only on the day, per hazard |
| Events that escape us | daily | at once | rare rain seen by the radar, fires and floods seen by satellite, with no event in the register |
| Forecast rain against measured rain | weekly | seven days with both | the difference per region and lead time |
| Do the classes tell the truth | monthly | 30 events in 10 episodes | events per 1,000 comune-days in each class, with the counts |
| Comuni always in alert | weekly | 28 measured days | comuni in alert on every measured day, with no event |
| Ageing territory data | monthly | at once | edition loaded, age, and whether the source has a newer one |

- **FR-021**: A repeating check MUST show its last report and the date of the next run. A number that
  could not be measured is "not measured", never zero.

- **FR-008**: The daily fact-check MUST leave a record of each completed run, also when it finds no
  event, so that a quiet day and a day that did not run are different.

### Where they are seen

- **FR-009**: `limen checks` and the read-only MCP tool `tool_checks_status` MUST return every check
  with its state, today's value, the value needed and the last report.
- **FR-010**: The public page `#/laboratorio` MUST show the same list, in Italian and English.
- **FR-011**: The daily `limen-refresh` summary MUST name every check whose state changed since the
  day before.

### The final acceptance

- **FR-012**: `docs/collaudo-previsioni.md` MUST fix the protocol before any result is read, and
  `limen forecast-acceptance` MUST run it, read-only, one hazard at a time.
- **FR-013** (truth of the data): the acceptance MUST verify that:
  1. every counted event has two independent sources, or one outlet and one institution. All events
     are re-read up to 30, then a sample of 30 with a fixed seed. An error found is corrected through
     `event_corrections` and the count is repeated;
  2. scores recomputed from the stored factors match the stored ones within 0.001;
  3. "not measured" and "no bulletin" are counted apart, never as calm;
  4. the forecast rain is set beside the rain measured by the DPC radar. This is reported, not gated.
- **FR-014** (soundness of the method): the acceptance MUST verify that:
  1. every forecast counted was computed before the day of the event began;
  2. no event used to choose a threshold is used to judge it;
  3. every hit rate has its base rate beside it;
  4. a second count, written in SQL without the application code, gives the same numbers;
  5. each event is moved to a random day of the same season, in its own comuni, 2,000 times. The real
     hit rate must be above the upper limit of the shuffled ones (97.5 %). If it is not, the method
     rewards chance and the verdict is NO-GO. The national base rate stays beside it (point 3) and is
     not the term of comparison: events fall in the more fragile places, so even a good forecast
     would stay above it. (Changed 2026-12-27, approved by the curator; it was "the hit rate falls to
     the base rate".)
- **FR-015** (results): the verdict MUST use the values already fixed in `benchmark.yaml`: at least 90 %
  of events caught within 72 hours, with at most 10 % of comune-days in alert, on at least 30 events
  in 10 episodes. Below those counts it is INCONCLUSIVE.
- **FR-022**: Events that could not be measured MUST NOT make the verdict better. If counting them all
  as missed brings the hit rate below the target, the verdict cannot be GO: it is INCONCLUSIVE, unless
  another point gives NO-GO. (Added 2026-12-27, approved by the curator.)
- **FR-016**: Replays of the past and live forecasts MUST be reported apart. A replay MUST NOT be
  called a forecast.
- **FR-017**: No check and no verdict MUST change a threshold, a score or an alert. An improvement
  goes through the lab's existing proposal, gate and authorization.

### The issues

- **FR-018**: #1044, #1054, #1055, #1056, #1057 and epic #1048 MUST be closed only after their checks
  are in `main` and visible on the page. Each closing comment names the check that replaces it and
  its criterion.
- **FR-019**: When a check needs a decision by the curator, its summary MUST say so and propose one
  new issue. Nothing opens an issue by itself.

## Edge cases

- **Source missing or degraded:** the state is `unknown` with the reason (FR-003).
- **The lab is stopped or paused:** a mature check stays `mature`; the summary still names it (FR-011).
- **No events for months:** the check stays `waiting` with its count; it never expires (FR-006).
- **An event corrected after a report:** the next run counts it again from the corrected catalogue.

## Success criteria

- **SC-001**: all six issues have a check, and each criterion matches the text of its issue. Read by
  comparing the register with the issues.
- **SC-002**: with fixtures, a check moves from `waiting` to `mature` on the exact day its data is
  enough and is queued once. Read from tests.
- **SC-003**: on synthetic data with a perfect, a random and a look-ahead forecast, the acceptance
  gives GO, NO-GO and NO-GO. Read from tests.
- **SC-004**: the comparison of #1054 runs by itself from 2026-12-29. Read from the lab registry.
- **SC-005**: the page and the MCP tool show the same states as the command. Read from a test.

## Invariants touched

| Row in `CLAUDE.md` | How this change respects it |
|---|---|
| Three cadences, not thirteen schedules | No new schedule: the checks are entries of the lab queue |
| Three roles, boundaries tested in CI | The lab measures; it persists no assessment and sends no alert |
| «Non misurato» non è «nessun pericolo» | `unknown` and "not measured" have their own state and count |
| An experiment cannot rewrite its own yardstick | The checks read the truth tables, corrections stay an overlay |
| A hit rate without a base rate is unreadable | FR-014 makes it part of the verdict |
| Lab parameters: propose, validate, authorize | FR-017 |
| MCP admin tools are token-gated | `tool_checks_status` only reads |

## Approaches

| Approach | Trade-off | Outcome |
|---|---|---|
| Keep the issues open with a "waiting" label | No code, but somebody must remember to look | Rejected: it is today's problem |
| Scheduled tasks in Claude Desktop | Quick, but they live on one computer and leave no public trace | Rejected |
| Extend the lab programme | Reuses queue, reports and page; needs a readiness rule | **Chosen** |

## Non-goals

- Changing thresholds, formulas or the active alert rule.
- Turning on river discharge, long rain or earthquakes.
- Publishing a version or writing social posts.

## Assumptions

- #1066 stays open: it is the acceptance of the program, and waits for the curator's GO.
- The minimum counts and targets are the ones already in `benchmark.yaml`.

## Open points

None.
