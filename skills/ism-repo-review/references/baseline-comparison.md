# Compare a repeat review

Keep each edition and repository snapshot in its own review directory. Initialise the new ledger with its catalogue, inventory and assessment scope. From the skill directory, set `OLD` and `NEW` to the respective review directories, then compare both baselines. In Bash, the array below keeps the same inputs for the comparison and the subsequent proposal.

```bash
inputs=("$OLD/review.db" "$NEW/review.db"
        --old-catalog "$OLD/catalog.json" --new-catalog "$NEW/catalog.json"
        --old-scope "$OLD/scope.jsonl" --new-scope "$NEW/scope.jsonl")
python3 scripts/baseline.py compare "${inputs[@]}" \
  --shared-path 'src/common/auth/*' --output "$NEW/baseline-diff.json"
```

Use `catalogue_changes` to inspect official additions, removals and field changes, including classification markings. A row that moved within the annex has its own `relocated` label. The report shows the selected population in each ledger separately from changes to the full catalogue. Start with the control IDs in `control_review_queue`, which collects changed requirements, changed cited files and controls entering scope or lacking a prior assessment.

Inspect `inventory_changes` for all added, modified and removed files. Each entry lists any citing controls, including component evidence. Follow changed configuration, common libraries and entry points through their consumers. Repeated `--shared-path` patterns identify project-specific shared files. Common configuration filenames are also flagged for inspection. The report lists every added path as a new surface, and highlights uncited paths for impact review. A changed file can affect controls beyond its citations. Check changed routes within existing files as well as entirely new files. Review system boundaries, classification, deployments, owners and external evidence periods again when making a carry-forward decision. The old and new repository headers, catalogue identifiers and scope selections are in the report.

For an earlier five-field ledger, compare the two catalogues and supplied inventories as above. The report labels its unpinned inventory with `inventory_pinned: false`. Read the earlier free-text citations and enter fresh structured decisions in the new ledger.

## Explicit carry-forward

Review the changes before selecting individual, still-supported decisions. Register the current findings, requests and evidence artifacts they rely on in the destination ledger. Check the relevance of each external source to the new environment and period. Give each independently justified selection a named reviewer and specific rationale. Replace the example ID, reviewer and rationale with your actual selection.

```bash
python3 scripts/baseline.py propose "${inputs[@]}" --ids ISM-0001 \
  --reviewer 'Review lead' \
  --basis 'Traced the new upload route through the same access check and checked the revised deployment defaults.' \
  --output "$NEW/selected-decisions.jsonl"
python3 scripts/coverage.py record "$NEW/review.db" "$NEW/selected-decisions.jsonl"
python3 scripts/coverage.py review-queue "$NEW/review.db"
```

Proposals require an assessed control, completed prior second pass where applicable, unchanged substantive official fields, unchanged cited files and matching linked action and artifact records. Cited repository lines and symbols are verified against the destination worktree. Reassess an affected control directly with `coverage.py record`. For a mixed batch, a single failed check stops publication of the whole batch. Both comparison and proposal commands open the ledgers read-only. File outputs require a new path.

Each proposed decision records its control ID, source decision digest, source and target baseline identifiers, reviewer and rationale. The normal recording command checks the destination identity and a digest of the selected assessment, reviewer rationale and linked records. Editing a proposal or changing a linked action before recording requires a fresh selection. It records an initial decision and queues any second pass required for the new baseline. Run the normal area, evidence, matrix and sign-off checks to finish the review.
