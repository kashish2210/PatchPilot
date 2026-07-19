<div align="center">
  <img src="./dashboard/public/vite.svg" alt="PatchPilot Logo" width="120" />
  <h1>PatchPilot</h1>
  <p><strong>The Autonomous AI DevOps Copilot for Self-Healing CI/CD Pipelines</strong></p>
  
  <p>
    <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python" alt="Python Version" />
    <img src="https://img.shields.io/badge/React-18%2B-61DAFB?logo=react&logoColor=black" alt="React Version" />
    <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License" />
  </p>
</div>

---

## What is PatchPilot?

**PatchPilot** is a one-of-a-kind, intelligent multi-agent system designed to automatically diagnose and fix broken CI/CD pipelines. It transforms the tedious, time-consuming task of scrolling through thousands of lines of build logs into a seamless, **one-click self-healing workflow**.

When a build fails in GitHub Actions, Jenkins, CircleCI, or GitLab, PatchPilot intercepts the failure, parses the error, leverages state-of-the-art LLMs (like GPT-4o or Claude 3.5 Sonnet) to determine the root cause, and generates a precise code patch. It can even verify the fix in an isolated Docker sandbox and open a Pull Request on your behalf.

Say goodbye to "Build Failed" fatigue and let your team focus on shipping features.

---

## Key Features

- **Autonomous Triage:** Employs specialized AI agents to analyze verbose logs, pinpointing the exact exception or configuration issue.
- **Automated Fix Generation:** Proposes concrete code patches (e.g., adding missing dependencies, fixing syntax errors, or updating config files).
- **Docker Sandboxing:** Verifies proposed fixes in isolated, ephemeral Docker containers before submitting them, ensuring maximum safety.
- **Multi-CI Support:** Seamlessly integrates with GitHub Actions, GitLab CI, Jenkins, and CircleCI via official APIs.
- **Premium Mission Control Dashboard:** A sleek, glassmorphism-styled React dashboard to monitor Mean Time To Recovery (MTTR), success rates, and live agent terminal activity.
- **Enterprise Security:** Runs fixes with least-privilege tokens and requires human-in-the-loop (HIL) approval for PR merges by default.

---

## Architecture

PatchPilot operates on a **Supervisor-Worker Agent Pattern**. All agents share a central `PipelineState` object to ensure smooth data flow.

1. **Log Loader Agent:** Interfaces with CI APIs to detect failures and fetch raw logs.
2. **Parser Agent:** Cleans the logs using Regex and heuristics to extract the primary error signature.
3. **Triage Agent (LLM):** Transforms the parsed error into a structured diagnosis (Severity, Root Cause, Confidence).
4. **Fix Generator Agent:** Crafts the actual git patch or shell commands needed to resolve the issue.
5. **PR / Executor Agent:** Applies the fix, verifies it in a sandbox, and opens a Pull Request on your repository.
6. **Notifier Agent:** Pushes debugging briefs to Slack/Teams and updates the dashboard.

---

## Getting Started

### Prerequisites
- **Python 3.10+**
- **Node.js 18+** (for the Dashboard)
- **Docker** (for sandboxed test verification)
- API Keys for an LLM provider (OpenAI, Anthropic, or Groq) and your CI platform (e.g., GitHub PAT).

### 1. Clone the Repository
```bash
git clone https://github.com/your-org/PatchPilot.git
cd PatchPilot
```

### 2. Backend Setup (FastAPI & Agents)
Create a virtual environment and install the dependencies:
```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Set up your environment variables:
```bash
cp .env.example .env
# Edit .env with your specific tokens (GITHUB_TOKEN, OPENAI_API_KEY, etc.)
```

Start the FastAPI backend:
```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. Frontend Setup (React Dashboard)
In a new terminal window, navigate to the `dashboard` directory:
```bash
cd dashboard
npm install
npm run dev
```
Open your browser to `http://localhost:5173` to view the Mission Control Dashboard.

---

## Configuration

PatchPilot is highly configurable via the `.env` file or directly through the UI Configuration panel (`http://localhost:8000/api/ui`).

- **AI Providers:** Choose between `gemini`, `groq`, or standard OpenAI/Anthropic APIs as your primary/fallback models.
- **Pipeline Controls:** Toggle `auto_merge`, configure `max_retries`, or set a `severity_threshold` for notifications.
- **Sandboxing:** Enable or disable Docker isolation and configure memory/timeout limits.

---

## Security & Privacy

We take the execution of untrusted code seriously.
- **No Arbitrary Execution:** Fixes are executed inside disposable Docker containers with restricted network egress.
- **Data Privacy:** Secrets and sensitive tokens are stripped from logs before being sent to the LLM.
- **Human in the Loop:** By default, PatchPilot operates in a "draft" mode. It will open a PR labeled `[AI-SUGGESTED]` for a human to review.

---

## Contributing

We welcome contributions! Whether you're adding support for a new CI provider, improving the log parsing regex, or adding new visualizations to the dashboard. 

Please read our [CONTRIBUTING.md](./CONTRIBUTING.md) to get started.

---

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

<div align="center">
  <i>Built with care by DevOps Engineers, for DevOps Engineers.</i>
</div>
