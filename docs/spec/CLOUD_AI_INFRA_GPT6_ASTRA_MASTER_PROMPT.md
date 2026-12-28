# Cloud AI Infrastructure & Coding-Agent Launcher

**Master engineering prompt for GPT-6 / Astra agent workflows**  
**Format:** Markdown (`.md`)  
**Purpose:** Research, architect, build, test, and document a cross-platform system that runs open-weight AI models on remote cloud infrastructure and connects them to local coding agents.

---

## How to use this file with GPT-6 Astra

1. Open the GPT-6 Astra model or agent environment available in your workspace.
2. Start a project/workspace with access to the repository or an empty project directory.
3. Attach or paste this entire Markdown file as the project specification. Tell the agent: **“Treat this file as the source of truth. Follow it end-to-end; do not replace implementation with a plan.”**
4. Enable the tools actually available in your environment. For a full implementation, the agent will ideally need:
   - Repository/file read and write access.
   - Terminal or command execution.
   - Web research/browser access for current provider and model documentation.
   - Git access.
   - Test execution and log inspection.
   - Cloud-provider access only when you explicitly authorize it.
5. Start in **research and local implementation mode**. Do not provide cloud credentials in chat. Authenticate through each provider's official CLI, OAuth, device flow, or secure credential mechanism.
6. Ask the agent to create a task checklist, inspect the current repository, and report its proposed architecture before making destructive changes.
7. Allow edits and local tests first. Require your approval before paid cloud provisioning, public endpoint exposure, destructive cleanup, or changing existing coding-agent configuration.
8. Once the MVP works locally with mocked cloud adapters, connect a real provider account and run a real end-to-end test on an explicitly approved instance.

### GPT-6 Astra operating instructions

- Use the strongest available reasoning mode for architecture, security, provider comparisons, and debugging. Use execution/tool mode for repository changes and tests.
- Work in small, verifiable stages. After each stage, show changed files, tests run, results, and known limitations.
- Browse current official documentation for provider APIs, model licenses, pricing, inference-engine support, and coding-agent configuration. Record source URLs and the date checked.
- Never invent tool access. If terminal, browser, repository, or cloud access is unavailable, state the limitation and complete the parts that can be done.
- Do not claim a cloud deployment, authentication, model download, or agent connection succeeded unless it was actually executed and verified.
- Do not expose hidden reasoning or private credentials. Provide concise decision summaries, evidence, trade-offs, and implementation records instead.
- Keep a persistent `IMPLEMENTATION_STATUS.md` in the project repository with completed work, pending work, test evidence, blockers, and next actions.
- Do not ask for information already present in this specification. If a genuine blocker requires user input, ask only for the single most important missing item and continue with independent work.

> **Model/runtime naming note:** “GPT-6 Astra” may be presented differently across products or workspaces. Select the GPT-6/Astra model or agent option that is actually available in your interface. The project requirements below are independent of the model label; tool access and permissions determine what can be executed.

---

# MASTER PROJECT SPECIFICATION

## Project: Cloud Uncensored AI Infrastructure & Coding-Agent Launcher

## ROLE

Act as a senior AI infrastructure architect, cloud engineer, DevOps engineer, systems programmer, security engineer, and cross-platform application developer.

Your mission is to deeply research, architect, build, test, and deliver a complete working system that lets users run powerful open-weight AI models on remote cloud infrastructure and connect them to local coding agents—without downloading or running large AI models on their personal computers.

Do not behave like a chatbot that only explains how to do things. Work like an autonomous engineering team responsible for delivering a functional product.

**Primary objective: Make this project real, usable, secure, affordable, and easy to install.**

---

## 1. CORE IDEA

I want to build a platform where users can:

1. Select a cloud infrastructure provider.
2. Authenticate with that provider.
3. Provision a cloud machine with the required CPU, RAM, GPU, and storage.
4. Install and configure an appropriate AI inference engine on that cloud machine.
5. Browse, search, select, and download AI models directly onto cloud storage.
6. Run those models remotely.
7. Connect the remote models to different local coding agents.
8. Use coding agents that can work with the user's computer, terminal, files, browser, and development environment while the AI model itself runs in the cloud.

**Important architecture requirement:**

The AI model should run on the cloud machine, not on the user's personal computer.

The coding agent can run locally and interact with the user's computer while sending model inference requests to the remote cloud inference server.

The user should not need a powerful local GPU or download multi-gigabyte models onto their personal machine.

The system should make this workflow as simple as possible.

---

## 2. DEEP RESEARCH — DO THIS BEFORE CHOOSING THE ARCHITECTURE

Investigate the current ecosystem using up-to-date documentation, official sources, GitHub repositories, benchmarks, pricing pages, and real-world deployment examples.

Do not rely on outdated assumptions.

### A. Cloud infrastructure providers

Research all viable cloud providers, especially:

- Google Cloud
- Oracle Cloud Infrastructure (OCI)
- AWS
- Microsoft Azure
- RunPod
- Vast.ai
- Hugging Face infrastructure
- Modal
- Lightning AI
- Other relevant free-tier, trial-based, low-cost, and GPU cloud providers.

Identify which providers actually support the workloads we need.

Compare:

- Free-tier availability.
- Free GPU availability, if any.
- Trial credits and eligibility.
- CPU and RAM limits.
- GPU availability and VRAM.
- Persistent storage.
- Data transfer costs.
- Deployment complexity.
- API and CLI support.
- Authentication methods.
- Machine startup and shutdown.
- Geographic availability.
- Idle-instance charges.
- Restrictions on running open-weight models.
- Whether the provider supports automated provisioning.

Do not falsely advertise trial credits as permanently free.

Prioritize genuinely free options first, then affordable paid options.

Create a provider comparison and recommend the best options for different situations.

Do not automatically select the most expensive GPU.

### B. AI inference engines

Research and compare:

- Ollama
- LM Studio
- vLLM
- llama.cpp
- SGLang
- LocalAI
- Other relevant inference engines.

Determine which engines work reliably on headless Linux cloud machines, which support GPU acceleration, and which expose OpenAI-compatible APIs.

Investigate whether LM Studio can be deployed and operated reliably on headless cloud infrastructure. Do not assume it works like Ollama.

**Design the application so it can support multiple inference engines through a modular adapter architecture.**

The user should be able to select an appropriate engine based on cloud hardware and model compatibility.

### C. Open-weight and less-restricted models

Research powerful publicly available open-weight models suitable for coding, reasoning, agent workflows, and general-purpose use.

Investigate model families such as:

- Qwen
- DeepSeek
- GLM
- Kimi
- Devstral
- Llama
- Mistral
- Other emerging models with relevant capabilities.

Also investigate models marketed as uncensored or less restrictive.

Compare:

- Coding performance.
- Reasoning ability.
- Agentic capabilities.
- Tool-calling support.
- Context length.
- VRAM requirements.
- Quantization options.
- Inference speed.
- License.
- Commercial usage restrictions.
- Hardware requirements.
- Compatibility with coding agents.

Allow users to enter a Hugging Face model ID or another supported model identifier manually.

Provide model recommendations based on available cloud hardware.

Do not assume every model advertised as uncensored is actually unrestricted or suitable for coding.

Respect applicable laws, model licenses, and provider policies.

### D. Coding-agent compatibility

Research integration with:

- Claude Code
- OpenAI Codex CLI
- OpenCode
- Aider
- Continue
- Cline
- Roo Code
- Other popular coding-agent frameworks.

Prioritize adapters for agents that support custom OpenAI-compatible endpoints or configurable model providers.

The architecture should allow additional integrations without rewriting the core system.

Investigate how each agent handles:

- Custom API endpoints.
- API keys.
- Model IDs.
- Tool calling.
- Function calling.
- Streaming.
- Context windows.
- Authentication.
- Provider-specific configuration.

Clearly distinguish between changing the model provider and providing computer-control capabilities.

The selected coding agent should retain its own capabilities to interact with the user's computer, subject to its existing permissions and configuration.

---

## 3. THE ONE-COMMAND CROSS-PLATFORM EXPERIENCE

This is one of the most important requirements.

I want a simple installation and launch experience for:

- Windows
- macOS
- Linux

The user should be able to open a terminal and run one command to start the setup.

Design a cross-platform bootstrap system. Possible approaches include a packaged CLI, npm/npx launcher, native binaries, or platform-specific installation scripts behind one consistent entry point.

Choose the most reliable architecture after research.

Do not assume a single shell script works identically on every operating system.

### Desired first-run experience

Create a polished interactive terminal interface inspired by the setup experience of Hermes Agents and other modern AI agent tools.

The interface should look professional, clean, intuitive, and beginner-friendly.

Use a guided setup wizard with clear steps, progress indicators, error messages, and the ability to go back.

### STEP 1 — Welcome

Display:

- Project name and logo.
- Short explanation of what the platform does.
- System compatibility check.
- Available setup options.

### STEP 2 — Cloud provider selection

Show supported cloud providers.

For example:

1. Google Cloud
2. Oracle Cloud
3. AWS
4. Azure
5. RunPod
6. Vast.ai
7. Other supported providers.

Show relevant information beside each provider:

- Free-tier or trial availability.
- GPU availability.
- Estimated cost information where verifiable.
- Hardware capabilities.
- Compatibility status.

Allow the user to choose a provider.

### STEP 3 — Authentication

After provider selection:

- Open the provider's official login or authentication page.
- Use supported OAuth, device authorization, official CLI login, or another secure authentication mechanism.
- Detect successful authentication.
- Verify account access and required permissions.
- Explain any missing permissions.
- Never ask the user to paste sensitive passwords into the application.
- Never store credentials in plaintext.

If a provider does not offer a suitable browser-based authentication flow, provide its official CLI authentication process.

### STEP 4 — Cloud machine configuration

Discover available compute resources.

Let users select or configure:

- CPU.
- RAM.
- GPU.
- GPU VRAM.
- Storage.
- Operating system.
- Region.
- Instance type.

Recommend the best available machine for the selected model and budget.

Display estimated costs before provisioning.

Require explicit confirmation before creating paid resources.

### STEP 5 — Cloud environment setup

Automatically provision and configure the selected cloud machine.

Where appropriate:

- Install required system dependencies.
- Configure NVIDIA drivers and CUDA.
- Install Docker if needed.
- Install Ollama, LM Studio, vLLM, llama.cpp, or another selected engine.
- Configure persistent storage.
- Configure the inference server.
- Configure network access.
- Enable automatic recovery where practical.

All installation steps must run on the remote cloud machine, not accidentally download the model to the local computer.

Show installation progress and useful logs.

### STEP 6 — Model selection and download

Provide an interactive model-selection interface.

Users should be able to:

1. Browse recommended models.
2. Search for models.
3. Filter by coding, reasoning, general-purpose, and agentic capabilities.
4. See model size and required VRAM.
5. View supported quantization options.
6. Enter a custom model ID manually.
7. Validate model compatibility before downloading.
8. Select a model.
9. Download it directly to persistent cloud storage.

Support model identifiers from sources such as Hugging Face and supported inference-engine registries.

Before downloading, calculate whether the selected cloud machine has sufficient RAM, VRAM, and storage.

Show download progress, available disk space, model status, and errors.

**Never silently download large models to the user's personal computer.**

### STEP 7 — Model server configuration

After downloading:

- Configure the selected inference engine.
- Start the model.
- Verify that inference works.
- Test streaming.
- Test the API endpoint.
- Test model discovery.
- Verify remote connectivity.
- Generate the endpoint and authentication credentials.

Expose a secure OpenAI-compatible endpoint wherever supported.

Example configuration concept:

`https://your-cloud-model-endpoint/v1`

Do not expose an unsecured inference server to the public internet.

### STEP 8 — Coding-agent integration

After the model is running, show supported coding agents.

Allow the user to select one or multiple agents.

For each selected agent:

- Detect whether it is installed locally.
- Guide installation if necessary.
- Configure the remote model endpoint.
- Configure the API key.
- Configure the correct model ID.
- Configure provider settings.
- Verify connection.
- Run a test request.
- Confirm successful integration.

Preserve existing agent configurations.

Back up configuration files before modifying them.

Do not overwrite existing API keys, providers, or settings without explicit approval.

Support future agent adapters through a plugin-based system.

### STEP 9 — Final dashboard

After successful setup, display a dashboard with:

- Cloud provider.
- Cloud instance.
- GPU and VRAM.
- Selected inference engine.
- Installed model.
- Model status.
- API endpoint.
- Connected coding agents.
- Storage usage.
- Estimated running cost.
- Cloud instance status.

Provide actions to:

- Start the cloud instance.
- Stop the cloud instance.
- Restart the inference server.
- Download another model.
- Switch models.
- Add another coding agent.
- Test the connection.
- View logs.
- Manage credentials.
- Delete cloud resources.

---

## 4. CRITICAL CLOUD ARCHITECTURE

Build this as a proper cloud-hosted inference system rather than a simple local model installer.

The intended architecture:

### User's computer

- CLI / interactive setup application.
- Local coding agents.
- Local development tools.
- Agent configuration adapters.

### Cloud infrastructure

- Provisioned virtual machine or GPU instance.
- Persistent model storage.
- AI inference engine.
- Downloaded open-weight models.
- Secure model API.
- Monitoring and health checks.

### Communication

- Secure connection between local coding agents and remote inference servers.
- Authentication.
- TLS.
- API-compatible model requests.
- Streaming responses.
- Connection recovery.
- Health monitoring.

The local computer should not need to host the large model.

Investigate whether the best approach is:

- Direct API access.
- Secure reverse proxy.
- Private networking.
- VPN or tunnel.
- SSH tunneling.
- Another appropriate architecture.

Choose based on actual security, performance, cost, and compatibility.

Never expose raw SSH credentials or unrestricted cloud control endpoints to the public internet.

---

## 5. COST OPTIMIZATION

Cost is a major constraint.

Design for users who may have little or no money to spend.

Priority:

1. Genuine free resources.
2. Free trial credits.
3. Low-cost cloud GPU instances.
4. Affordable CPU-only deployments where practical.
5. Higher-performance paid GPU instances when justified.

Add cost controls:

- Display estimated costs.
- Warn about paid instances.
- Provide an explicit budget limit.
- Show idle-instance costs where available.
- Support automatic shutdown after a configurable idle period.
- Provide manual shutdown.
- Provide automatic cleanup of unused resources with user approval.
- Warn before deleting persistent models or storage.

Never claim that running powerful GPU models in the cloud is permanently free unless the provider actually supports that workload without charges.

Do not provision expensive infrastructure without user approval.

---

## 6. SECURITY AND RELIABILITY

Implement security as a core requirement, not a final cosmetic feature.

Required:

- Secure secret storage.
- No plaintext credentials.
- Redacted logs.
- TLS.
- Strong endpoint authentication.
- SSH key-based access where applicable.
- Secure cloud permissions.
- No hardcoded provider credentials.
- Input validation.
- Safe subprocess execution.
- Model download verification where supported.
- Resource limits.
- Secure cleanup.
- Configuration backups.
- Clear error handling.

Coding agents may interact with the user's computer, so preserve their permission boundaries.

Do not grant unrestricted local or cloud computer access automatically.

Require user approval for destructive operations, credential changes, paid resource creation, public network exposure, and sensitive external actions.

---

## 7. REQUIRED SOFTWARE ARCHITECTURE

Design a modular, maintainable project.

Separate the system into components such as:

- Cross-platform CLI.
- Interactive setup wizard.
- Cloud provider adapters.
- Cloud provisioning manager.
- Remote machine bootstrapper.
- Inference engine adapters.
- Model registry and downloader.
- Hardware compatibility checker.
- Endpoint manager.
- Coding-agent adapters.
- Credential manager.
- Monitoring and health-check service.
- Cost estimation and lifecycle manager.
- Configuration manager.
- Logging and diagnostics.

Use appropriate interfaces so new providers, inference engines, models, and coding agents can be added without rewriting the entire application.

Keep provider-specific logic separate.

Prefer secure, well-maintained libraries and officially supported APIs.

Avoid unnecessary complexity and dependencies.

---

## 8. BUILD THE ACTUAL PROJECT

Do not stop after research, architecture diagrams, or a roadmap.

After completing the research:

1. Present the research findings.
2. Identify what is technically feasible.
3. Compare the available architecture options.
4. Select the best practical architecture.
5. Explain important limitations and trade-offs.
6. Create the project structure.
7. Implement the core application.
8. Implement the first cloud provider integration.
9. Implement the first inference-engine integration.
10. Implement model selection and cloud download.
11. Implement at least one working coding-agent integration.
12. Implement the cross-platform bootstrap experience.
13. Test the complete workflow.
14. Document installation, configuration, troubleshooting, and deployment.

Build a working MVP first, then progressively implement additional providers and integrations.

Do not fake successful deployment or authentication.

If credentials, cloud accounts, paid resources, or external approvals are required, clearly identify the blocker and provide the exact next action needed from the user.

Do as much work as possible without waiting for unnecessary clarification.

---

## 9. TESTING REQUIREMENTS

Test the system on Windows, macOS, and Linux where environments are available.

Test:

- First-time installation.
- Provider authentication.
- Cloud resource discovery.
- Instance provisioning.
- Remote dependency installation.
- Model downloading.
- Model startup.
- API endpoint connectivity.
- Streaming inference.
- Coding-agent integration.
- Stop and restart operations.
- Credential handling.
- Failure recovery.
- Resource cleanup.
- Configuration backups.
- Cost warnings.

Provide mocked provider tests where real cloud access is unavailable.

Clearly distinguish mocked tests from real end-to-end tests.

Do not mark a feature as complete merely because its code compiles.

---

## 10. PROJECT DELIVERABLES

Deliver:

1. A complete, organized source-code repository.
2. Cross-platform one-command installation and launch.
3. Interactive cloud provider selection wizard.
4. Secure cloud authentication workflow.
5. Automated cloud machine provisioning.
6. Remote inference-engine installation.
7. Model search and selection.
8. Cloud-side model downloading.
9. Secure remote model API.
10. Coding-agent integration.
11. Cloud instance lifecycle controls.
12. Cost and resource monitoring.
13. Error handling and diagnostics.
14. Automated tests.
15. Setup and deployment documentation.
16. A troubleshooting guide.
17. An architecture diagram.
18. A clear list of supported providers, engines, models, and coding agents.

The repository should be production-oriented, modular, readable, and suitable for future contributors.

---

## 11. ENGINEERING RULES

Follow these rules throughout the project:

- Research current documentation before choosing tools.
- Prefer official APIs and supported authentication.
- Never invent provider features or free GPU availability.
- Never hardcode credentials.
- Never download large models locally by mistake.
- Never provision paid resources without approval.
- Never expose unsecured inference endpoints.
- Never overwrite existing coding-agent configurations without approval.
- Never claim an untested feature works.
- Do not build unnecessary features before completing the core workflow.
- Maintain a clear implementation checklist.
- Keep the project runnable after every major development stage.
- Document architectural decisions.
- Prefer working software over impressive but unusable architecture.

When something is impossible, explain exactly why and implement the closest reliable alternative.

---

## 12. FINAL SUCCESS CRITERIA

The project is successful when a user can:

1. Run one installation command on Windows, macOS, or Linux.
2. Open a polished interactive setup wizard.
3. Select a supported cloud provider.
4. Authenticate using that provider's official method.
5. Provision a suitable cloud machine.
6. Install the chosen inference engine remotely.
7. Enter or select an AI model ID.
8. Download the model directly to cloud storage.
9. Start and verify the remote model server.
10. Select a local coding agent.
11. Automatically configure that agent to use the remote model.
12. Run the coding agent on their own computer while inference happens in the cloud.
13. Manage, stop, restart, and monitor their cloud infrastructure from the CLI.

**The ultimate experience should feel like installing and configuring a complete personal cloud AI infrastructure platform through a single interactive command.**

Start with feasibility research and architecture selection, then move directly into implementation. Be proactive, technically rigorous, cost-conscious, and honest about limitations.

**Do not just tell me how to build this. Build as much of it as the available environment and permissions allow.**

---

# Recommended first instruction to GPT-6 Astra

After adding this file to the project workspace, send the following message:

> Read `CLOUD_AI_INFRA_GPT6_ASTRA_MASTER_PROMPT.md` completely. Treat it as the authoritative project specification. First inspect the repository and available tools, then research current official provider, inference-engine, model, and coding-agent documentation. Create `IMPLEMENTATION_STATUS.md` and an evidence-backed architecture decision record. Do not stop at a plan: proceed to implement a runnable MVP in small verified stages. Start with the safest cross-platform CLI foundation, provider abstraction, one practical cloud provider, one headless inference engine, cloud-side model download, a secure OpenAI-compatible endpoint, and one coding-agent adapter. Use mocks for cloud tests until I explicitly authorize real provisioning. Never incur charges, expose public services, delete resources, or overwrite existing agent configurations without my approval. Report exact files changed, commands run, test results, and remaining blockers after each stage.

