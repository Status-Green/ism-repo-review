# Install ISM Repository Review without a terminal

Codex and Claude Code can install from the **Status Green** marketplace on GitHub. For an offline copy of the entire marketplace, download **Source code (zip)** from the desired [GitHub Release](https://github.com/Status-Green/ism-repo-review/releases), extract it, and use the folder containing the top-level `README.md`.

## Codex Desktop

1. Open **Plugins → Add marketplace**, enter `https://github.com/Status-Green/ism-repo-review.git` and add the source.
2. Select **Status Green**, open **ISM Repository Review** and click **Install**. Open a new chat in the repository you want to assess and select the installed skill. [Codex marketplace sources](https://developers.openai.com/plugins/build/plugins#add-a-marketplace-from-the-cli)

For a local install, open the extracted repository folder as a project in Codex Desktop, restart the app if necessary, and choose **Status Green** in **Plugins**. A workspace administrator can also use **Admin → Plugins → Add → Import marketplace** with `https://github.com/Status-Green/ism-repo-review` and the repository root. Once the admin makes the plugin available, members can install it from the workspace tab. A public OpenAI Plugin Directory listing requires a separate publisher submission. [Local plugin installation](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually) · [Workspace marketplace import](https://learn.chatgpt.com/docs/enterprise/plugin-management) · [Release guide](marketplace-release.md)

## Claude Code

The VS Code extension provides a graphical installer for the same Claude Code plugin you can install from the terminal. A user-scope install is available in both interfaces when they share your local Claude Code settings. [Claude Code installation scopes](https://code.claude.com/docs/en/plugins/install)

1. In the Claude Code extension’s prompt box, type `/plugins` to open **Manage plugins**.
2. Open **Marketplaces** and add `Status-Green/ism-repo-review`, or select the extracted repository folder by its full path.
3. On **Plugins**, search for **ism-repo-review** from **status-green** and select **Install**. Choose your user scope to use it across repositories.

To install from a terminal, run `claude plugin install ism-repo-review --marketplace Status-Green/ism-repo-review`. After either install, start a new Claude Code session in the repository you want to review and select `/ism-repo-review:ism-repo-review`. The doubled name identifies the plugin and its skill. [Claude Code plugin manager](https://code.claude.com/docs/en/plugins/install#manage-marketplaces-in-vs-code)

Users can also install through Claude’s public directory when Anthropic has approved and the publisher has released a listing. Directory installs sync to Claude Code through the user’s Claude account. [How directory installs reach Claude Code](https://code.claude.com/docs/en/plugins/publish#submit-to-anthropics-directory)

## Google Antigravity

To install directly from GitHub, run `agy plugin install https://github.com/Status-Green/ism-repo-review`. [Antigravity installation](https://antigravity.google/docs/marketplace/)

For a file-manager install, download the [Antigravity plugin ZIP](https://github.com/Status-Green/ism-repo-review/releases/latest/download/ism-repo-review-antigravity.zip) and extract it. In a file manager, copy the extracted `ism-repo-review` folder into the personal plugins directory, `~/.gemini/config/plugins/`. The folder you copy contains `plugin.json`, `assets/` and `skills/`. Reopen Antigravity and check **Customizations** for the installed skill. [Manual plugin installation](https://antigravity.google/docs/plugins/#manual-plugin-installation)

For a remote conversation, use the [standalone skill ZIP](https://github.com/Status-Green/ism-repo-review/releases/latest/download/ism-repo-review.zip), extract it and select the folder containing `SKILL.md` in **Customizations → Skills → + Add Skill**. [Remote agent skills](https://antigravity.google/docs/remote-agents/)

Google reviews submissions to its public Marketplace. The bundled plugin is ready for submission. A public install button becomes available after Google approves and publishes a listing. [Antigravity publishing guide](https://antigravity.google/docs/build-plugins/#publish-to-the-antigravity-marketplace)

## OpenClaw, Hermes Agent, Pi and OpenCode

The [community installation guide](community-catalogs.md) covers the OpenClaw Control UI, Hermes Skills Hub and the Pi and OpenCode package and catalog routes. For a file-manager install, extract the [standalone skill ZIP](https://github.com/Status-Green/ism-repo-review/releases/latest/download/ism-repo-review.zip) into your host’s personal skills directory. The inner folder is named `ism-repo-review`.

## Run your first review

Open the repository you want to review and enter this request.

> Use ISM Repository Review to review this repository against the current ASD ISM. Give me the findings and the full control evidence matrix.

The host needs Python 3.9+, Git, access to the target repository and the ASD publication for a current review. The same prerequisites apply to marketplace installs and direct installs.
