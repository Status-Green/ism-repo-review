---
name: ism-repo-review
description: Review a repository against the Australian Signals Directorate's current Information Security Manual (ISM). Use for an ISM control assessment, repository evidence matrix, or gap review that needs verified control IDs and implementation evidence.
---

# ISM repository review

Produce a revision-specific assessment with a short findings report and a full, filterable control matrix. Use the **whole official catalogue** as the starting population for a whole-repository review. If the user specifies a narrower scope, state that boundary and report coverage against it.

## Establish the two baselines

1. Open [ASD's ISM landing page](https://www.cyber.gov.au/ism) at review time. Follow the current dated edition and its **System security plan annex template**. Use the blank official template. Record the edition, dated landing page, exact download URL, retrieval date and file digest. A newer ISM can precede its OSCAL publication. Verify edition agreement before using any alternate official source. When currency cannot be verified, disclose the dated baseline available and qualify any work done against it.
2. Map the repository at the requested revision. Record the working-tree boundary, classification if known, system purpose, deployable components, environments, external providers and shared responsibilities. Include root files, hidden CI configuration, build and release tooling, infrastructure, application entry points, tests, migrations and security documentation where present. Identify submodules, generated or vendored areas, inaccessible content and assets managed elsewhere. Record how each area was examined or why it was excluded. Keep inferred scope decisions explicit.
3. Keep the catalogue, path inventory, assessment ledger, area notes and report files in a dedicated review directory, outside the assessed tree when possible. Choose a location the user can access and retain for resumption. Use the [review commands](references/review-commands.md) to initialise the work and to resume it. Keep raw source and large indexes on disk.

## Work a batch at a time

- Start with a compact component and trust-boundary map. Identify where access, data flows, configuration, deployment and operational ownership can be checked. When one directory holds multiple systems, split it into meaningful units. Trace shared libraries and default settings into each relevant caller or deployment.
- Page through pending controls by ISM topic. For each small batch, load the exact statements, revisions and applicability, then retrieve only relevant files, symbols and ranges. Read the surrounding official chapter when definitions, exceptions or scope affect a judgement. Search terms help locate evidence. Check how the normal entry point uses it, where overrides apply, and whether other in-scope paths contradict it.
- Apply the system boundary, data classification, conditions in the control text and any documented tailoring. Record uncertainty when scope or ownership is unknown. For organisational, physical, inherited or hosted controls, identify who could supply the evidence and what it must demonstrate. Finding no match in source code is insufficient grounds for a gap or exclusion.
- Record each decision immediately. Keep a compact checkpoint of completed areas, evidence pointers, open dependencies, next areas/topics and unresolved cross-component checks. After interruption, verify both baselines and continue from durable records. Reassess affected decisions if the tree, catalogue or scope changes. Keep results from different baselines identifiable.
- Use passive inspection and existing, understood local checks within the requested scope. Cite the result and context of any test actually run. Distinguish a test definition from a successful run. Keep secrets and personal data out of review artifacts. External evidence requests belong in the report unless the user asks for collection.

## Judge implementation against evidence

Keep one row per control. Preserve ASD’s revision and classification flags. Separately record whether the control applies to this installation and how much of its implementation the evidence demonstrates. For example, classify a service known to be in use as applicable even when its operator holds all the deciding records.

Record the component, configuration and condition under which each conclusion holds. Distinguish a shipped default from a permitted option and from an observed deployment. A transport that permits an older protocol establishes a finding about the permitted configuration. A claim about negotiated production traffic needs deployment evidence. For mixed outcomes, give the control an overall disposition, then record each distinct component or configuration outcome with its own evidence, acceptance condition and action links. Use the component detail rows in the workbook or companion CSV to follow up with each owner. Record the evidence boundary, cite repository paths with lines or symbols, and explain any remaining uncertainty.

| Status | Use when |
| --- | --- |
| evidenced | Available artifacts demonstrate every material part within the stated boundary. Specify whether that boundary is source design, deployed configuration or operation over time. |
| partial | Evidence establishes some elements. Name the missing element, component or environment. |
| gap | Affirmative evidence shows a requirement is unmet. Cite the conflicting path, behaviour or authoritative record. |
| external | The deciding evidence is held outside available repository materials. Identify the source or responsible role and request a specific artifact. |
| unknown | The implementation outcome is unresolved. Record the open question and the artifact that would resolve it. Track any uncertainty about applicability in its own field. |
| not-applicable | A supported system fact or documented tailoring decision removes the control from scope. Cite the basis and what evidence would substantiate that exclusion. |

Describe sufficient evidence as an **artifact plus an observable acceptance condition**. Use the subject, environment, coverage, time period or cadence specified by that control. For example, for an environment segregation control, separate deployment manifests can show intended boundaries. Identify the deployed account and network configuration and the effective access policy that would demonstrate segregation across the named environments. A diagram alone leaves effective access unresolved. Verify the actual ID and statement in the selected edition before mapping an example.

Link controls to shared findings and evidence requests. Reuse a finding ID when one cause and corrective action cover several controls. Reuse a request ID when one owner can supply an artifact for several decisions. Keep each control’s acceptance condition in its own row. Register supplied external records by issuer, locator, evidence type, date, environment and period covered. Reuse the record ID wherever it supports a decision. Check whether it demonstrates an effective configuration or operation over the period the control requires. [External evidence commands](references/external-evidence.md)

## Review decisive conclusions

Give every gap, evidenced result and exclusion a second pass after recording the initial decision. Reread the exact control subject and qualifiers. Trace the normal entry point and check other supported paths, configuration overrides and external ownership. For example, logging a server-side export says little about a separate browser download. For an organisational control, trace the responsible workflow and authority. Record what the second pass checked and found. Correct a decision that overstates its evidence, then review its new version if still required. A decisive component result also puts its parent control in the queue. Review the linked actions and supplied records shown with the decision. A material change to a linked finding or evidence request reopens every affected sign-off. Record wording-only corrections as editorial revisions. [Review commands](references/review-commands.md)

## Repeat a review

Start a new ledger for the new baseline. Compare official statements and markings, scope membership and inventory changes. Inspect shared defaults, callers and newly added entry points even when no earlier decision cited them. Propose individual prior decisions only after checking those impacts and the continued relevance of external evidence. Record the reviewer and rationale. Record selected decisions through the normal workflow and complete their required second passes on the new baseline. [Baseline comparison and carry-forward](references/baseline-comparison.md)

## Deliver and reconcile

Reconcile the delivered CSV and any workbook against the pinned catalogue and ledger, including all assessment fields, official applicability flags and second-pass records. Verify component rows, cited repository locations and the hashes of cited retained evidence files. Reconcile reviewed areas, and report pending controls, outstanding reviews and unresolved applicability. If the run stops early, deliver the partial matrix, counts and resume location. A completed disposition count measures review coverage. A claim of implemented controls requires supporting evidence.

Deliver a short report and link the full matrix. Lead with distinct findings, citing the affected control IDs, evidence, consequences and next action. Group evidence requests by owner and shared artifact. Give the counts of control dispositions separately from the number of findings or requests. Include the edition, repository snapshot, boundary and exclusions. Keep the matrix on disk for filtering and follow-up.

## Bundled review helpers

Resolve helper paths relative to this skill’s directory. Use [catalog.py](scripts/catalog.py) for the annex, [scope.py](scripts/scope.py) for the repository inventory, [coverage.py](scripts/coverage.py) for the ledger and [baseline.py](scripts/baseline.py) for repeat reviews. The ledger also loads [actions.py](scripts/actions.py), [evidence.py](scripts/evidence.py) and [matrix.py](scripts/matrix.py).
