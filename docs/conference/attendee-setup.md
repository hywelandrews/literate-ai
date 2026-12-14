# Welcome aboard — Attendee Setup (v1.5.0 / 1.5.1)

Welcome to Jordan Hubbard’s Literate AI session! You can start with a browser,
explore any of the 14 standalone offline labs, and then use your coding assistant
to change a specification and check the resulting software.

Literate AI is the harness around that work. **Components** describe responsibilities
and acceptance criteria. **Flavors** select language, operating system, and build
choices. **Locks** record the exact inputs (contained cleanly under `litai/` per
ADR 0071). The lifecycle builds, tests, and verifies those inputs, and **receipts**
identify what actually passed. Your assistant writes and revises code; Literate AI
keeps the requirements and the evidence connected.

## What you need, starting from zero

- **A computer:** a Mac (Apple Silicon or Intel), a Linux laptop/desktop, or a
  Windows 11 machine. Native Windows, Linux, and macOS all pass full Tier 3
  qualification in `v1.5.0` (28/28 jobs green); on Windows you can run either
  native PowerShell or [WSL 2](https://learn.microsoft.com/windows/wsl/install).
  A normal computer is enough; cloud models do not require a local NVIDIA GPU.
- **A browser and terminal:** a current Chrome, Edge, Firefox, or Safari for the
  visual labs, plus a terminal for the project exercises. Allow audio when an
  audio lab asks you to start it.
- **Python 3.11–3.15, Git, and Git LFS:** Literate AI 1.5.1 supports CPython
  3.11, 3.12, 3.13, 3.14, and 3.15 out of the box with complete published binary
  wheels (including `PyYAML==6.0.4`). Install **Node.js 20 or newer** for the
  JavaScript and TypeScript lab work, **GNU Make** for labs selecting the Make
  Flavor, and optionally **Rust/Cargo** if rebuilding Lab 12 natively. Use the
  [installation guide](../user/installation.md) for host-specific tools.
- **Your OpenRouter or provider API key:** if you are attending a session with an
  emailed OpenRouter key, have it ready before configuring your assistant. Keep
  credentials in your assistant’s credential store or your terminal environment;
  never commit keys with your lab.
- **One supported coding assistant:** choose OpenCode or Claude Code for an
  OpenRouter key. Literate AI also supports Codex CLI and Cursor Agent, with the
  separate credential and isolated-configuration rules described below.
- **Literate AI 1.5.x and the 14-lab kit:** install the published release wheel
  in a Python virtual environment, then clone or unzip the
  [14-lab curriculum](https://github.com/jordanhubbard/literate-ai/blob/main/labs/README.md).
- **Internet access for setup and model calls:** finished browser previews and the
  HTML5 slide deck work completely offline. Generation uses your provider key’s
  available models and credit limits.

**Cross-platform release status:** [v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0)
restored full **Linux, macOS, and Windows Tier 3 native qualification (28/28 jobs
green)**, superseding the historical 1.3.1 Windows exception. All three published
release artifacts (wheel, Claude plugin bundle, and Codex plugin bundle) passed
fresh-download and smoke verification.

## Install the release and get the labs

Install the latest published release wheel from the
[GitHub Releases page](https://github.com/jordanhubbard/literate-ai/releases/latest)
(currently [v1.5.0](https://github.com/jordanhubbard/literate-ai/releases/tag/v1.5.0);
substitute `v1.5.1` / `1.5.1` once the `1.5.1` patch release is tagged). The
following commands use a shell on macOS, Linux, or WSL 2:

```sh
python3 -m venv .venv-litai
. .venv-litai/bin/activate
python -m pip install "literate-ai[browser] @ https://github.com/jordanhubbard/literate-ai/releases/download/v1.5.0/literate_ai-1.5.0-py3-none-any.whl"
python -m playwright install chromium
litai --version
litai doctor

git clone --depth 1 https://github.com/jordanhubbard/literate-ai.git
cd literate-ai
```

To test the `1.5.1` patch line directly from the repository checkout (for example
on CPython 3.15 with `PyYAML==6.0.4`, 3-way `litai update` merge, or the refreshed
14 labs before the `v1.5.1` wheel tag is cut), run `python -m pip install -e ".[browser]"`
inside the cloned repository checkout.

Native Windows PowerShell uses `py -3 -m venv .venv-litai` and
`.venv-litai\Scripts\Activate.ps1`; the wheel installation command is the same
inside the activated environment. Install Git/Node through the Windows instructions
in the installation guide. A terminal-local credential does not automatically reach
an assistant launched separately from the desktop.

For a new project outside the labs, run `litai onboard create PATH`; to adopt an
existing repository in place without moving its source or build tools, run
`litai onboard adopt PATH` (which installs a minimal contained `litai/` profile,
reversible with `litai onboard remove PATH`).

## Choose your assistant

| Assistant used by Literate AI | Use an OpenRouter key | Select it |
| --- | --- | --- |
| OpenCode CLI (v1 or v2) | Connect its built-in OpenRouter provider (v1) or export `OPENROUTER_API_KEY` (v2) | `CODING_CLI=opencode` |
| Claude Code CLI | Configure OpenRouter’s Anthropic-compatible endpoint and token | `CODING_CLI=claude` |
| Codex CLI | Use its separately configured OpenAI credentials for automated runs; see the isolation note below | `CODING_CLI=codex` |
| Cursor Agent CLI | Requires a Cursor login or `CURSOR_API_KEY`; not an OpenRouter key | `CODING_CLI=cursor-agent` |

Install **one**, rather than all four. Each assistant has its own installation and
provider configuration. Successfully opening an assistant is separate from passing a
Literate AI build or acceptance check.

### OpenCode (v1 and v2)

Literate AI automatically detects OpenCode v1 (`opencode --pure run`) and OpenCode
v2 (`opencode run --help` + `debug config --standalone`) while keeping provider
state isolated per run.

- **OpenCode v1:** Follow [OpenCode installation](https://opencode.ai/docs/) and
  [OpenRouter’s OpenCode setup](https://openrouter.ai/docs/cookbook/coding-agents/opencode-integration).
  Start `opencode`, run `/connect`, choose **OpenRouter**, and paste your key at
  the credential prompt. Confirm with `opencode --pure run --help` and list models
  with `opencode models openrouter`.
- **OpenCode v2:** Install `@opencode/cli` following the
  [v2 installation guide](https://opencode.ai/v2/docs/). List models with
  `opencode models`, then export `OPENROUTER_API_KEY` in the Literate AI terminal.
  Isolated v2 uses fresh provider state and does not import interactive OpenCode
  logins; keep credentials out of project files.

In the terminal where you will run Literate AI, pass the chosen model explicitly:

```sh
export CODING_CLI=opencode
litai rebuild COMPONENT_PATH --allow-host-execution --model "openrouter/EXACT_MODEL_ID_FROM_LIST"
```

Replace both placeholders using the lab README and your model list. The explicit
model matters because Literate AI runs with clean configuration; an interactive
model choice alone is not a lifecycle binding. See
[coding-CLI configuration](../user/configuration-and-cli.md) for the exact
capability and isolation checks.

### Claude Code

Install [Claude Code](https://code.claude.com/docs/en/overview). In the terminal you
will use for both Claude and Literate AI, read the key without displaying it:

```sh
printf 'Paste your OpenRouter key: '
read -r -s OPENROUTER_API_KEY
printf '\n'
export OPENROUTER_API_KEY
export ANTHROPIC_BASE_URL=https://openrouter.ai/api
export ANTHROPIC_AUTH_TOKEN="$OPENROUTER_API_KEY"
export ANTHROPIC_API_KEY=''
export CODING_CLI=claude
claude
```

Inside Claude, use `/status` to confirm the OpenRouter base URL and token method.
If you previously used an Anthropic account, follow the login-conflict steps in
[OpenRouter’s Claude Code guide](https://openrouter.ai/docs/cookbook/coding-agents/claude-code-integration).
Choose a model supported by your key; Claude Code works best with Anthropic models.
Pass its OpenRouter model ID explicitly through `litai rebuild ... --model MODEL_ID`
for the lab lifecycle. This keeps the selected model visible in the plan.

### Codex CLI and Cursor Agent

Literate AI supports these adapters, but choose OpenCode or Claude Code if you
want the documented path using only an OpenRouter key.

[Codex CLI](https://developers.openai.com/codex/cli/) supports custom providers,
including [OpenRouter](https://openrouter.ai/docs/cookbook/coding-agents/codex-cli),
when you run Codex directly. Literate AI invokes Codex with isolated configuration
(`--ignore-user-config` / isolated state); a provider block in your personal
`config.toml` therefore must not be assumed to reach the automated lifecycle, and
the Codex adapter does not forward `OPENROUTER_API_KEY`. Use the documented OpenAI
credential flow for this adapter, or use one of the OpenRouter paths above.
See [OpenAI’s provider configuration](https://developers.openai.com/codex/config-advanced/)
for direct Codex use.

[Cursor Agent authentication](https://docs.cursor.com/en/cli/reference/authentication)
uses a Cursor account or `CURSOR_API_KEY`. Cursor IDE custom-provider settings do
not establish that its CLI can use an OpenRouter credential. Set
`CODING_CLI=cursor-agent` only after authenticating that CLI.

## Your first lab session

Start with [Grumpy Counter](https://github.com/jordanhubbard/literate-ai/blob/main/labs/00-grumpy-counter/README.md), then follow the
14-lab sequence in the [labs curriculum](https://github.com/jordanhubbard/literate-ai/blob/main/labs/README.md):
Track I (`00`–`05`) covers single- to five-Component composition across math, physics,
audio, 3D, and video, and Track II (`06`–`13`) covers every Literate AI 1.5.0 and 1.5.1
feature (ADR 0071 `litai/` containment, layout migration, native-first adoption,
3-way lineage updates, native-child journals, authored graph qualification, Rust/Cargo +
sealed TypeScript SDKs, and workers/tasks/release trains). All 14 lab projects use
ADR 0071 `litai/` containment (`project/litai/literate.project.json`) and validate with
Literate AI 1.5.1 (`litai project validate` and `litai project agent-entrypoints`).

```sh
cd labs/00-grumpy-counter/project
litai status
litai project validate .
litai project agent-entrypoints .
```

Read the specification before changing behavior. Ask your
assistant to explain the Component graph and selected Flavors, then change one
requirement, regenerate or rebuild through the documented lifecycle, and inspect
both the running result and its evidence. A pretty page alone is not a passing
lifecycle receipt.

For a general first project outside the labs, use
[Getting started](../user/getting-started.md). The
[HTML repository explorer](../user/html-repository-explorer.md) shows the indexed
Components, relationships, hierarchical receipt trees, and available code-navigation
evidence.
