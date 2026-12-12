# OpenClaw, Hermes, OpenCode and Pi

## OpenClaw

Install from the GitHub marketplace with the OpenClaw CLI. Select the skill in a new agent session. [OpenClaw marketplace sources](https://docs.openclaw.ai/cli/plugins/install#marketplace-sources)

```sh
openclaw plugins install ism-repo-review --marketplace Status-Green/ism-repo-review
```

For a graphical ZIP import in the Control UI, follow these steps.

1. Download the [standalone skill ZIP](https://github.com/Status-Green/ism-repo-review/releases/latest/download/ism-repo-review.zip) from GitHub Releases. Keep the ZIP intact.
2. In the OpenClaw Control UI, open **Plugins → Skills** using a Gateway profile with personal skill library access. Choose the ZIP import, select the file, review its contents and save.
3. Select the new skill in the skill picker for your agent or start a new session with it enabled. Run reviews on a host that can read the repository and execute the included Python helpers.

Once the ClawHub release is public, open **Plugins → Skills**, choose ClawHub and add `ism-repo-review` from the publisher shown on its listing. [OpenClaw personal skill library](https://docs.openclaw.ai/tools/skills#personal-skills-on-a-shared-gateway)

## Hermes Agent

With a current Hermes Desktop installed, paste this address into your browser after the marketplace files reach the public default branch. Open Hermes when prompted, check the source and destination agent, then select **Install**. [Hermes Desktop install links](https://hermesagent.com/docs/user-guide/features/skills#desktop-install-links)

```text
hermes://skill/install?identifier=Status-Green%2Fism-repo-review%2Fskills%2Fism-repo-review
```

Alternatively, paste this command in a Hermes chat that supports skill management.

```text
/skills install Status-Green/ism-repo-review/skills/ism-repo-review
```

Review the third-party install prompt, then use `/ism-repo-review` in a new session. Teams can also add the repository as a skill catalog with `hermes skills tap add Status-Green/ism-repo-review`. [Hermes skill taps](https://hermesagent.com/docs/user-guide/features/skills#publishing-a-custom-skill-tap) After ClawHub publication, Hermes Skills Hub can find the skill by name. On installations using the legacy web dashboard, open **Skills → Browse hub**, search for `ism-repo-review` and install the matching result. [Hermes Skills Hub](https://hermesagent.com/docs/user-guide/features/skills#skills-hub) · [Web dashboard](https://hermesagent.com/docs/user-guide/features/web-dashboard#skills)

## OpenCode

OpenCode v2 supports HTTP skill catalogs. A team maintainer can add this URL to the existing `skills` array in the project’s `opencode.json` and check in the configuration. Then team members can select `@ism-repo-review` in their prompt without a per-user install. The repository and catalog must be reachable by each OpenCode instance.

```json
{
  "skills": [
    "https://raw.githubusercontent.com/Status-Green/ism-repo-review/main/skills/"
  ]
}
```

The URL serves the catalog once these files reach `main`. To pin a release, substitute its tag or commit for `main`. [OpenCode catalogs](https://opencode.ai/docs/skills/#catalogs)

## Pi

For a graphical file install, download the [skill ZIP](https://github.com/Status-Green/ism-repo-review/releases/latest/download/ism-repo-review.zip), extract it and copy the resulting `ism-repo-review` folder into your personal Pi skills directory (`~/.pi/agent/skills/` by default). Start a new Pi session and type `/skill:ism-repo-review`. [Pi skills](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md)

Once these files reach the public default branch, install the Git package with `pi install git:github.com/Status-Green/ism-repo-review`. After npm publication, search the Pi gallery for `@status-green/ism-repo-review`, copy its install command and run `pi install npm:@status-green/ism-repo-review`. [Pi packages](https://pi.dev/packages) · [Pi package distribution](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md)

## Public listings for maintainers

- **ClawHub for OpenClaw and Hermes.** The repository uses MIT. ClawHub releases every skill under MIT-0, which permits redistribution without attribution. Confirm that the rights holders authorize MIT-0 for the uploaded files. Sign in with an account authorized for the intended publisher and preview `clawhub skill publish skills/ism-repo-review --slug ism-repo-review --name "ISM Repository Review" --categories security --dry-run`. When the owner, slug and files are correct, repeat without `--dry-run`. Search and install become available once ClawHub's automated checks pass. Verify both hosts can find the skill and add the assigned listing URL here. [ClawHub publishing](https://docs.openclaw.ai/clawhub/publishing) · [ClawHub skill license](https://github.com/openclaw/clawhub/blob/main/docs/skill-format.md#license)
- **Hermes official catalog.** To request inclusion in the optional skills that ship with Hermes, submit a pull request to `NousResearch/hermes-agent` with the skill and its supporting files under `optional-skills/security/ism-repo-review/`. Include `name`, `description`, `version` and `author` in the skill frontmatter. Once merged, it gets a catalog page. Users running a Hermes release containing the skill can select **Install** under **Capabilities → Skills**. [Contributing optional skills](https://hermesagent.com/docs/reference/optional-skills-catalog#contributing-optional-skills) · [Desktop management panes](https://hermesagent.com/docs/user-guide/desktop#management-panes)
- **Pi gallery.** From the repository root, run `npm pack --dry-run` and check that the bundle includes the skill and its helpers. From an npm account authorized for the `@status-green` scope, run `npm publish --access public`. Keep the existing `pi-package` keyword for gallery discovery. Search for the full package name and link the gallery entry once it appears. [Pi package gallery](https://pi.dev/packages) · [Publishing a scoped public package](https://docs.npmjs.com/creating-and-publishing-scoped-public-packages/)
- **OpenCode.** Share the catalog URL above with project maintainers or distribute the skill through a connected OpenCode Console workspace. OpenCode documents these opt-in sources. When publishing changed files to the same URL, update the entry’s `version` in `skills/index.json` so clients fetch the new copy, and keep its file list in sync with the skill bundle. [OpenCode sources and catalogs](https://opencode.ai/docs/skills/#sources)
