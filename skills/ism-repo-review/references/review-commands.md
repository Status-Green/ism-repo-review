# Running a review in batches

The helpers use Python 3.9+ and its standard library. The repository inventory also uses Git. In these examples, set `SCRIPTS` to this skill's scripts directory, `REPO` to the checkout being examined, and `RUN` to a new, retained review directory outside the checkout. Run the helpers from a shell. Their large inputs and outputs stay on disk. Use each command's `--help` for options.

## Build the control index

Follow the current edition link from ASD at review time. Record the edition URL and retrieval date alongside the downloaded blank SSP annex. Use the exact annex linked from that edition. Confirm the indexed total and spot-check IDs, revision, text and classification against the dated ISM chapters, including any unexpected rows. Investigate discrepancies before using the count as the review denominator.

With `EDITION` set to the month and year printed by ASD, and `ANNEX_URL` to the verified download link, download and index the file locally.

```bash
curl --fail --location --output "$RUN/annex.xlsx" "$ANNEX_URL"
python3 "$SCRIPTS/catalog.py" index "$RUN/annex.xlsx" "$RUN/catalog.json" --edition "$EDITION" --source "$ANNEX_URL"
python3 "$SCRIPTS/catalog.py" topics "$RUN/catalog.json"
python3 "$SCRIPTS/catalog.py" batch "$RUN/catalog.json" --guideline "$GUIDELINE" --offset 0 --limit 10
```

Set `GUIDELINE` to an exact guideline name from `topics`. For pending IDs, run `python3 "$SCRIPTS/catalog.py" show "$RUN/catalog.json" "$CONTROL_ID"`. This accepts up to 20 IDs and prints their statements, revisions, applicability and source worksheet rows. If the official workbook layout changes and import fails, inspect the new edition's headings and reconcile its full list of control IDs before producing an equivalent index. Document the source of any alternate index. A partial chapter extract supports a review scoped to that chapter or control.

## Inventory the repository

```bash
python3 "$SCRIPTS/scope.py" capture "$REPO" "$RUN/scope.jsonl"
python3 "$SCRIPTS/scope.py" areas "$RUN/scope.jsonl" --limit 20
```

The inventory includes tracked paths and nonignored untracked files, and fingerprints local contents. Root files use the area `.`. The helper records symlinks and repository boundaries. Read any relevant ignored local inputs only if they are part of the requested scope and record their provenance separately. Use the area names returned by the helper. Page areas and paths with `--offset` and `--limit`. For example, `python3 "$SCRIPTS/scope.py" paths "$RUN/scope.jsonl" "$AREA" --limit 20` lists the first paths in the selected area. Open selected files and follow references across area boundaries. Track which deployables and entry points use each implementation. Keep compact evidence notes keyed by path and symbol so several controls can reference one inspected artifact.

For an in-scope submodule, review its available checkout as a separate inventory and cite its own revision. For a source archive without Git metadata, make an equivalent path inventory (including hidden files), record how it was obtained and identify its digest. Use a durable path-to-area mapping and check for unmapped paths when reconciling that inventory.

## Record decisions and shared actions

Use the repository revision and inventory digest in a stable `SNAPSHOT` label. New ledgers also pin the inventory file itself. A scoped review adds `--ids` and the selected control IDs to `init`. Record the reason for the subset.

```bash
python3 "$SCRIPTS/coverage.py" init "$RUN/catalog.json" "$RUN/review.db" --snapshot "$SNAPSHOT" --scope "$RUN/scope.jsonl"
python3 "$SCRIPTS/coverage.py" pending "$RUN/review.db" --limit 10
```

Register a finding or request once, then link its ID from all relevant controls. Each JSONL line has an ID, kind (`finding` or `request`), title, owner and action. For a finding, specify the remediation. For a request, specify the artifact and what it should establish. Keep an ID when correcting its description with `actions --replace`; give a different cause or artifact its own ID. The following illustrative entries support a review of optional outbound mail.

```jsonl
{"id":"F-MAIL-TLS","kind":"finding","title":"Optional mail permits an older TLS version","owner":"Mail integration maintainer","action":"Raise the minimum TLS version in live mail mode and verify supported relay connections."}
{"id":"R-MAIL-TLS","kind":"request","title":"Effective mail relay policy","owner":"Messaging administrator","action":"Supply the relay policy and a redacted connection record for the deployed service showing protocol and peer validation."}
```

```bash
python3 "$SCRIPTS/coverage.py" actions "$RUN/review.db" "$RUN/actions.jsonl"
```

Use the following fields in each control decision. The official classification markings come directly from the pinned catalogue.

| Decision field | Values and use |
| --- | --- |
| `id` | Exact indexed ISM control ID, including leading zeros. |
| `assessed_applicability` | `applicable`, `conditional`, `unknown` or `not-applicable`. Use conditional when the trigger is known, such as enabling optional mail. Use unknown when the system facts or classification are insufficient to determine scope. |
| `status` | `evidenced`, `partial`, `gap`, `external`, `unknown` or `not-applicable`. Pair the last with an evidenced exclusion in assessed applicability. |
| `evidence_boundary` | `source-design`, `deployed-configuration`, `operation`, `external` or `unknown`. Choose the boundary supporting the conclusion. |
| `component`, `configuration`, `condition` | Name the affected component(s), choose `shipped-default`, `permitted-option`, `observed-deployment`, `other` or `unknown`, and state the relevant environment or condition in text. |
| `basis` | Control-specific rationale. Include contrary paths, overrides and any unresolved production fact. |
| `observed` | List of structured references. For a regular file in the pinned inventory, use `{"path":"src/mail.py","start":20,"end":24,"symbol":"minimum_version"}`. Line numbers are 1-based and inclusive. The symbol must occur literally in that range, or anywhere in the file when no range is given. Use just the range for a function body whose declaration is elsewhere. A path alone identifies a whole file. Cite a registered external record with `{"artifact_id":"A-IDP-POLICY"}`. A named local test result or an earlier descriptive reference can use `{"artifact":"…"}`. Empty lists are permitted for unknown or external decisions. |
| `expected` | Artifact and observable control-specific acceptance condition, including coverage, environment and any required cadence. |
| `finding_ids`, `request_ids` | Lists of registered IDs of the matching kind. Gaps link to a finding. External and unknown dispositions link to a request. Use empty lists where no link is needed. |

Optional `component_results` is a list of assessments. Each uses the decision fields above except `id`. Each unique combination of component, configuration and condition identifies one detail row within the control. Put the overall disposition and its rationale on the parent. For example, a partial sign-in control can have a directory component with a gap linked to the application team’s finding and a federation component with an external disposition linked to the identity provider’s evidence request. Each component carries its own observed evidence and acceptance condition. A decisive outcome on any component queues a single review of the whole control.

Register dated external records before citing their IDs in either the overall assessment or a component. [External evidence commands](external-evidence.md)

Example decision for the illustrative mail service, using ISM-1139 from the December 2026 edition. Check the actual ID, revision, statement, code path and lines for the review being performed.

```jsonl
{"id":"ISM-1139","assessed_applicability":"conditional","status":"gap","evidence_boundary":"source-design","component":"Outbound SMTP client","configuration":"permitted-option","condition":"Live mail enabled","basis":"The SMTP client permits TLS 1.2 when the optional sender runs. The relay may enforce a higher minimum.","observed":[{"path":"src/mail.py","start":20,"end":24,"symbol":"minimum_version"}],"expected":"The sender configuration and a connection record for the production relay show that only TLS 1.3 is permitted and used.","finding_ids":["F-MAIL-TLS"],"request_ids":["R-MAIL-TLS"]}
```

```bash
python3 "$SCRIPTS/coverage.py" record "$RUN/review.db" "$RUN/batch.jsonl"
python3 "$SCRIPTS/coverage.py" review-queue "$RUN/review.db" --limit 10
```

## Second pass and action lists

For each queued decision, compare its current version to the exact statement. Recheck the normal entry or responsible workflow, alternate paths and overrides, and any contribution by external operators. Record a short result for each field. Use the decision digest displayed in the queue to bind the review to the decision you read.

```jsonl
{"id":"ISM-1139","decision_sha256":"<digest from review-queue>","subject":"The statement covers versions used for TLS connections.","entry_point":"Live mail calls the SMTP constructor with the lower minimum.","alternative_paths":"Disabled and preview modes open no relay connection.","external_ownership":"The messaging owner sets the relay policy. Negotiation in production still needs the requested record."}
```

```bash
python3 "$SCRIPTS/coverage.py" review "$RUN/review.db" "$RUN/second-pass.jsonl"
python3 "$SCRIPTS/coverage.py" action-list "$RUN/review.db" --kind finding --csv "$RUN/findings.csv"
python3 "$SCRIPTS/coverage.py" action-list "$RUN/review.db" --kind request --csv "$RUN/requests.csv"
```

If the second pass changes the conclusion, record the corrected decision using `record --replace`, then work from the current queue. Identical retries preserve sign-off. Replacing the owner, meaning or requested work of a finding or request reopens the signed controls that reference it, including links from individual components. `actions --replace --editorial` records a spelling or wording correction that preserves meaning and ownership. Read revisions with `python3 "$SCRIPTS/coverage.py" action-history "$RUN/review.db" --id F-MAIL-TLS`. Each revision records its contents and the sign-offs it reopened. The action lists group linked controls under one ID and omit actions that no current decision references. A request list can be used for follow-up without contacting any third party.

## Reconcile and publish

Verify the path inventory on resume and before publication. Record one disposition per inventory area in `areas.jsonl`, using its exact name, a status of `reviewed`, `excluded` or `unavailable`, and a short basis. For example, a tracked CI area can cite a named build job and its referenced script. Re-run the original `init` command for a resumed ledger, preserving the selection and snapshot label.

```bash
python3 "$SCRIPTS/scope.py" verify "$RUN/scope.jsonl"
python3 "$SCRIPTS/scope.py" check "$RUN/scope.jsonl" "$RUN/areas.jsonl"
python3 "$SCRIPTS/coverage.py" check "$RUN/review.db"
python3 "$SCRIPTS/coverage.py" export "$RUN/review.db" "$RUN/matrix.csv" --components "$RUN/components.csv"
python3 "$SCRIPTS/coverage.py" export "$RUN/review.db" "$RUN/matrix.xlsx"
python3 "$SCRIPTS/coverage.py" reconcile "$RUN/review.db" "$RUN/catalog.json" "$RUN/matrix.csv" "$RUN/matrix.xlsx" --scope "$RUN/scope.jsonl" --components "$RUN/components.csv"
```

Export the format(s) being delivered to fresh paths. Pass each delivered matrix to `reconcile`. The helper checks the selected official records against the pinned catalogue and compares every exported control with the ledger by ID. You can sort the rows and rearrange columns. The main CSV includes `component_results` as JSON when present. The optional `--components` CSV and the workbook’s `Components` sheet give each component outcome its own filterable row, including finding and request owners. The workbook keeps each ISM ID once in `Controls`. Preserve the headers and values of both sheets when styling. Registered evidence used by a control is embedded in `artifact_records`. Supply `--artifact-root` to reconciliation when cited records have retained files. For new reviews reconciliation also checks repository evidence locations against the pinned inventory. External records, test outcomes and the meaning of cited code require substantive review.

For a completed review, both `check` and `reconcile` must succeed. A matching export can also capture an interrupted review. Label it partial and report outstanding decisions and second passes from `check`.

**Repeat reviews.** Compare the previous and new baselines, inspect potential impacts and prepare selected decisions for review using the [baseline comparison commands](baseline-comparison.md).

**Existing ledgers.** Structured ledgers gain action history when their register is next written. The first history entry for an older action captures its last known contents with an unknown date. Prior sign-offs survive until a material change. A ledger created by the earlier five-field workflow keeps its original schema, CSV columns and resume commands. Its original CSV can be reconciled against the matching catalogue without `--scope`. Legacy evidence is free text. New fields, range verification and second-pass sign-offs require a new ledger with explicit judgments. Keep the earlier review as its own baseline.
