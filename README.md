# ISM Repository Review

Review a Git repository against the Australian Signals Directorate’s current Information Security Manual (ISM) using Codex, Claude Code, Google Antigravity, OpenCode, Pi, OpenClaw or Hermes Agent. Each uses the same assessment workflow, Python helpers, ledger and filterable CSV or Excel evidence matrix. [ASD Information Security Manual](https://www.cyber.gov.au/ism)

## Install from GitHub

Choose your host. Commands marked **chat** go in the host’s prompt. Commands marked **terminal** run in your shell.

| Host | Install ISM Repository Review |
| --- | --- |
| Codex Desktop | In **Plugins → Add marketplace**, paste `https://github.com/Status-Green/ism-repo-review.git`. Open **Status Green → ISM Repository Review → Install**. |
| Claude Code | **Terminal** — `claude plugin install ism-repo-review --marketplace Status-Green/ism-repo-review`. For a graphical install, use the [Claude Code plugin manager in VS Code](https://github.com/Status-Green/ism-repo-review/blob/main/docs/marketplaces.md#claude-code). |
| Google Antigravity | **Terminal** — `agy plugin install https://github.com/Status-Green/ism-repo-review` |
| OpenCode v2 | In `opencode.json`, add `https://raw.githubusercontent.com/Status-Green/ism-repo-review/main/skills/` to the `skills` array. Then select `@ism-repo-review` in a prompt. [Configuration example](https://github.com/Status-Green/ism-repo-review/blob/main/docs/community-catalogs.md#opencode) |
| Pi | **Terminal** — `pi install git:github.com/Status-Green/ism-repo-review` |
| OpenClaw | **Terminal** — `openclaw plugins install ism-repo-review --marketplace Status-Green/ism-repo-review`. Confirm the source and permissions when prompted. |
| Hermes Agent | **Chat** — `/skills install Status-Green/ism-repo-review/skills/ism-repo-review` |

Download packaged ZIPs from the **Assets** section of a [GitHub Release](https://github.com/Status-Green/ism-repo-review/releases). For a file-manager install or workspace distribution, see the [graphical install guide](https://github.com/Status-Green/ism-repo-review/blob/main/docs/marketplaces.md). Maintainers can find the archive build and public directory submission steps in the [release guide](https://github.com/Status-Green/ism-repo-review/blob/main/docs/marketplace-release.md).

## Run a review

Open the repository you want to assess in a new session. The host needs Python 3.9 or later, Git and access to the current ASD publication. Ask the agent to run the review.

> Use ism-repo-review to review this repository against the current ASD ISM. Give me the findings and the full control evidence matrix.

The skill checks the current dated release and uses its official control workbook. The catalogue, repository inventory and assessment ledger stay on disk so the review can resume against the same snapshot.

Each row preserves ASD’s applicability flags and records the reviewer’s applicability decision, implementation status, component and evidence boundary. You can filter shipped defaults, permitted configurations and observed deployments independently. Findings and evidence requests have shared IDs so one fix or one provider record can address several controls. Mixed outcomes can be filtered by component and action owner. Supplied external records have reusable IDs and optional file hashes. Material action edits reopen linked sign-offs. For repeat reviews, the helpers compare both baselines, record explicitly selected prior decisions and verify the resulting matrix. [Review workflow](skills/ism-repo-review/SKILL.md) · [Helper commands](skills/ism-repo-review/references/review-commands.md)

## Licence

The skill code and documentation are distributed under the [MIT licence](skills/ism-repo-review/LICENSE). ASD publishes the ISM and its control workbook separately. [Official ISM publications](https://www.cyber.gov.au/ism)
