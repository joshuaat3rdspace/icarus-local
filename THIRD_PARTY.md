# Third-party components

The installer downloads model files and packages separately. This page identifies the main components and their upstream documentation. Each component retains its own license and notices. The license labels below come from the model card, installed package metadata and npm lockfiles. They do not grant rights to the Icarus source code.

## Model and runtime

| Component | Use | Upstream license label |
| --- | --- | --- |
| [Meta Muse Glimmer 1.5 30B ExecuTorch](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-ExecuTorch) | Local generation from text and images | Apache-2.0 |
| [Muse Inference](https://github.com/meta-models/muse-inference) 0.1.0rc7 | Apple silicon inference engine and OpenCode adapter | Apache-2.0 |
| [Hugging Face Hub](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache) | Download and cache the pinned model | Apache-2.0 |
| [OpenCode](https://opencode.ai/docs/cli/) 2.6.6 | Standalone project agent and terminal UI | MIT |
| [Playwright MCP](https://github.com/microsoft/playwright-mcp) 0.0.88 | Chrome control through the Model Context Protocol | Apache-2.0 |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | Local tool servers and test clients | MIT |
| [PyObjC](https://pyobjc.readthedocs.io/en/latest/) and [Pillow](https://pillow.readthedocs.io/en/stable/) | macOS interaction and image handling | MIT and MIT-CMU respectively |
| [pypdf](https://pypdf.readthedocs.io/en/stable/) | Extract text from local PDF pages | BSD-3-Clause |
| [PyYAML](https://pyyaml.org/) | Read workflow metadata | MIT |

The model export is `metal-int4-text-vision` at revision `e290bb1556dce9ffc4d90b19ee819ea3b5ad89f9`. The two expected sizes and SHA-256 digests live in [runtime.py](icarus/runtime.py). See the [model card](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) for the original model and [Meta's serving guide](https://dev.meta.ai/docs/muse-glimmer/muse-inference) for platform requirements. This project pins a release candidate of the engine and uses its launch interface.

For the full package lists and transitive dependencies, see the [Python requirements](icarus/requirements.lock), [terminal lockfile](icarus/terminal/package-lock.json), and [browser lockfile](icarus/chrome/package-lock.json). Review installed distributions and their bundled notices before redistributing binaries or weights.

## External programs and services

- macOS supplies the desktop APIs, shell utilities and permission controls. [uv](https://docs.astral.sh/uv/), [Python](https://www.python.org/), [Node.js](https://nodejs.org/), [npm](https://docs.npmjs.com/), and [Git](https://git-scm.com/) have separate installation and distribution terms.
- Browser mode uses an existing [Google Chrome](https://www.google.com/chrome/) installation. Visited sites and connected applications can receive data.
- [Claude Code](https://code.claude.com/docs/en/skills) and [Codex](https://developers.openai.com/codex/skills/) are optional skill hosts. Their account, privacy and billing policies apply to host conversations.
- Optional Ergo consultations use the [AWS CLI](https://docs.aws.amazon.com/cli/latest/reference/bedrock-runtime/converse.html) and [Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html). This integration calls a managed service and does not install Ergo weights. Check [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) and your organization's data-routing requirements before enabling it.
