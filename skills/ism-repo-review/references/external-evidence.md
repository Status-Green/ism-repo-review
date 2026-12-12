# Register external evidence

Give each supplied record a stable ID. Capture the issuer, source locator, issue or capture date, environment and inclusive period it covers. Use an exact date for both period fields for a point-in-time observation. Choose `configuration` for settings, `operating-record` for observed activity, `attestation` for a party’s statement or `document` for other written evidence.

For example, the following JSONL registers a production configuration snapshot and a sample of authentication events. The snapshot identifies the configured policy. The event sample covers activity for the stated period and population. Use each control’s basis to explain what the record establishes and which conditions still need evidence.

```jsonl
{"id":"A-IDP-POLICY","kind":"configuration","issuer":"Identity operations","source":"Identity service, change CHG-84, policy export","date":"2026-12-11","environment":"Production SAML tenant","period_start":"2026-12-11","period_end":"2026-12-11"}
{"id":"A-IDP-EVENTS","kind":"operating-record","issuer":"Identity operations","source":"Service desk, EVD-41, attachment 2","date":"2026-12-11","environment":"Production SAML tenant","period_start":"2026-12-01","period_end":"2026-12-07","retained_path":"idp/events-redacted.csv"}
```

When retaining a redacted copy, set `retained_path` relative to the directory given by `--artifact-root`. Registration reads a regular file and records its SHA-256. Supply `sha256` alongside the relative path to check an independently provided digest at registration. Omit both fields and the root option when recording metadata alone. Keep a locator a reviewer can resolve with the appropriate access.

```bash
python3 "$SCRIPTS/coverage.py" artifacts "$RUN/review.db" "$RUN/artifacts.jsonl" --artifact-root "$RUN/retained"
python3 "$SCRIPTS/coverage.py" artifact-list "$RUN/review.db"
```

Cite registered IDs in the control or component’s `observed` list, for example `[{"artifact_id":"A-IDP-POLICY"},{"artifact_id":"A-IDP-EVENTS"}]`. Reuse the ID wherever the same record supports a decision. Register a revised record under a new ID and update its affected decisions. The matrix includes the metadata for cited IDs. Previous free-text `artifact` descriptions remain readable.

```bash
python3 "$SCRIPTS/coverage.py" reconcile "$RUN/review.db" "$RUN/catalog.json" "$RUN/matrix.csv" --scope "$RUN/scope.jsonl" --artifact-root "$RUN/retained"
```

Reconciliation resolves every cited ID and rechecks the digest of each cited retained copy. A matching digest establishes byte identity. The reviewer still evaluates issuer authority, authenticity, environment, coverage and what any attestation actually supports. External locators are recorded as text and are never fetched.
