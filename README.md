# 🤖 AI Code Reviewer Action

A GitHub Action that automatically reviews pull requests using an LLM — either **Claude** (Anthropic cloud API) or **Ollama** (100% local, zero data leaves your infrastructure).

It posts inline comments on problematic lines and a summary comment with an issue table, helping teams catch real bugs and security issues before they merge.

---

## Features

- **Inline PR comments** on specific diff lines for each issue found
- **PR-level summary comment** with severity table and per-file summaries
- **Configurable focus areas** — bugs, security vulnerabilities, performance, logic errors
- **Severity filtering** — ignore low-noise issues, surface only what matters
- **File filtering** — automatically skips lock files, generated code, binaries, and `vendor/`
- **Cost controls** — `max_files` input caps the number of files reviewed per PR
- **Dual backend**: Claude (fast, high-quality) or Ollama (private, self-hosted, free)
- **Fails the step** on critical issues, allowing you to block merges via branch protection

---

## Privacy

> **Ollama mode sends zero code to third parties.**
> Your diffs are processed entirely on your own infrastructure.
> Use this mode when working with proprietary code or when data residency requirements apply.

When using `llm_provider: claude`, diffs are sent to Anthropic's API.
Anthropic's [API data policy](https://www.anthropic.com/legal/privacy) applies.

---

## Cost Estimates (Claude)

Pricing is based on the [claude-3-5-haiku-20241022](https://www.anthropic.com/pricing) model as of 2024:

| Files per PR | Avg tokens/file | Approx cost/PR |
|-------------|-----------------|----------------|
| 5           | ~800 tokens     | ~$0.002        |
| 10          | ~1 200 tokens   | ~$0.006        |
| 15          | ~1 500 tokens   | ~$0.011        |

*Costs are estimates. Actual usage depends on diff size. Use `max_files` to cap spending.*

---

## Quick Start

### Option A — Ollama (self-hosted, private)

```yaml
# .github/workflows/ai-review.yml
name: AI Code Review

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write

jobs:
  review:
    runs-on: self-hosted   # Runner must have Ollama running
    steps:
      - uses: actions/checkout@v4
      - uses: your-username/ai-code-reviewer-action@v1
        with:
          llm_provider: ollama
          ollama_url: http://localhost:11434
          model: llama3.2
          max_files: 10
          focus_areas: bugs,security,performance
          min_severity: medium
```

### Option B — Claude (cloud, highest quality)

```yaml
# .github/workflows/ai-review.yml
name: AI Code Review

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write

jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: your-username/ai-code-reviewer-action@v1
        with:
          llm_provider: claude
          anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          model: claude-3-5-haiku-20241022
          max_files: 15
          focus_areas: bugs,security
          min_severity: medium
```

Add `ANTHROPIC_API_KEY` to your repository **Settings → Secrets and variables → Actions**.

---

## Configuration Reference

| Input | Default | Description |
|-------|---------|-------------|
| `llm_provider` | `ollama` | Backend to use: `claude` or `ollama` |
| `anthropic_api_key` | _(empty)_ | Anthropic API key — required when `llm_provider=claude` |
| `ollama_url` | `http://localhost:11434` | Base URL of your Ollama instance |
| `model` | `llama3.2` | Model name. For Claude: `claude-3-5-haiku-20241022`. For Ollama: any pulled model |
| `max_files` | `10` | Maximum files reviewed per PR (cost/time guard) |
| `focus_areas` | `bugs,security,performance` | Comma-separated list of areas to focus on |
| `post_comments` | `true` | Set to `false` to dry-run without posting comments |
| `min_severity` | `medium` | Filter threshold: `low`, `medium`, `high`, or `critical` |

### Outputs

| Output | Description |
|--------|-------------|
| `review_summary` | Human-readable one-line summary (e.g. `Found 3 issue(s) across 5 file(s)`) |
| `issues_found` | Integer count of issues meeting the `min_severity` threshold |

---

## Example Review Comment

When an issue is detected, the action posts a comment like this directly on the relevant diff line:

```
🟠 [HIGH] SQL injection via unsanitized user input

The `user_id` variable is interpolated directly into the SQL query string on
line 47 without parameterization, allowing an attacker to craft a malicious
value that modifies the query structure.

Suggestion: Use parameterized queries:
cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
```

And a PR-level summary is posted as a regular comment:

```
## 🤖 AI Code Review Summary

🟠 High severity issues found

| Severity | Count |
|----------|-------|
| 🔴 Critical | 0 |
| 🟠 High | 1 |
| 🟡 Medium | 2 |
| 🔵 Low | 0 |

Files reviewed: 6 / 8 changed files
Model: `llama3.2` (ollama)

### Per-file Summaries
`src/api/users.py`: One high-severity SQL injection risk and two missing error handlers.
`infra/main.tf`: No significant issues found.
```

---

## Self-Hosting with Ollama

### 1. Install Ollama on your runner

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

### 2. Pull a model

```bash
# Fast, good quality (recommended for CI — fits in 8 GB RAM)
ollama pull llama3.2

# Higher quality, requires ~16 GB RAM
ollama pull llama3.1:8b

# Code-specialized
ollama pull codellama:7b
ollama pull deepseek-coder:6.7b
```

### 3. Start Ollama as a service

```bash
# systemd
sudo systemctl enable --now ollama

# Or manually
ollama serve &
```

### 4. Configure a self-hosted GitHub Actions runner

Register a runner on your server and set `runs-on: self-hosted` in your workflow.
The action will call Ollama at `http://localhost:11434` by default.

### Docker Compose setup

```yaml
# docker-compose.yml (on your runner host)
services:
  ollama:
    image: ollama/ollama:latest
    ports:
      - "11434:11434"
    volumes:
      - ollama_data:/root/.ollama
    deploy:
      resources:
        reservations:
          devices:
            - capabilities: [gpu]   # Remove if no GPU

volumes:
  ollama_data:
```

---

## Supported Models

### Ollama (local)

| Model | RAM required | Notes |
|-------|-------------|-------|
| `llama3.2` | ~4 GB | Best balance of speed and quality |
| `llama3.1:8b` | ~8 GB | Higher quality, slower |
| `codellama:7b` | ~8 GB | Code-specialized |
| `deepseek-coder:6.7b` | ~8 GB | Excellent for code review |
| `mistral:7b` | ~8 GB | Good general purpose |
| `phi3:mini` | ~2 GB | Fastest, lower quality |

### Claude (Anthropic)

| Model | Speed | Cost | Notes |
|-------|-------|------|-------|
| `claude-3-5-haiku-20241022` | Fast | Low | **Recommended** for CI |
| `claude-3-5-sonnet-20241022` | Medium | Medium | Higher quality |
| `claude-3-opus-20240229` | Slow | High | Best quality, not worth the cost for CI |

---

## How It Works

1. The action fetches the list of changed files from the GitHub API
2. Files matching skip patterns (lock files, generated code, binaries) are excluded
3. Up to `max_files` files are sent one-by-one to the LLM with the unified diff
4. The LLM returns structured JSON with issues (line, severity, description, suggestion)
5. Issues above `min_severity` are posted as inline PR review comments
6. A summary comment is posted with aggregate counts and per-file summaries
7. If any `critical` issues are found, the action exits with code 1 (fails the check)

---

## Project Structure

```
ai-code-reviewer-action/
├── action.yml                    # Action definition (inputs, outputs, runner)
├── scripts/
│   ├── review.py                 # Main entry point — orchestrates the review
│   └── github_api.py             # GitHub REST API client
├── system_prompts/
│   └── code_review.md            # LLM system prompt (editable)
├── examples/
│   └── usage.yml                 # Ready-to-use workflow examples
└── .github/
    └── workflows/
        └── test.yml              # CI for this action itself
```

---

## License

MIT
