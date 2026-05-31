#!/usr/bin/env python3
"""
AI Code Reviewer - Main review script.
Supports Claude (Anthropic) and Ollama (local LLM) as backends.
"""

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Optional

import requests

# ─── CONFIG ───────────────────────────────────────────────────────────────────

GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
GITHUB_REPOSITORY = os.environ["GITHUB_REPOSITORY"]
PR_NUMBER = int(os.environ["PR_NUMBER"])
PR_HEAD_SHA = os.environ.get("PR_HEAD_SHA", "HEAD")

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "ollama")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODEL = os.environ.get("MODEL", "llama3.2")
MAX_FILES = int(os.environ.get("MAX_FILES", "10"))
FOCUS_AREAS = [
    a.strip()
    for a in os.environ.get("FOCUS_AREAS", "bugs,security,performance").split(",")
]
POST_COMMENTS = os.environ.get("POST_COMMENTS", "true").lower() == "true"
MIN_SEVERITY = os.environ.get("MIN_SEVERITY", "medium")

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}

SEVERITY_EMOJI = {
    "critical": "🔴",
    "high": "🟠",
    "medium": "🟡",
    "low": "🔵",
}

# Patterns for files that should never be reviewed
SKIP_PATTERNS = [
    r"package-lock\.json$",
    r"yarn\.lock$",
    r"poetry\.lock$",
    r"Pipfile\.lock$",
    r"\.lock$",
    r"\.min\.js$",
    r"\.min\.css$",
    r"dist/",
    r"build/",
    r"\.pb\.go$",
    r"_generated\.",
    r"vendor/",
    r"node_modules/",
    r"\.svg$",
    r"\.png$",
    r"\.jpg$",
    r"\.jpeg$",
    r"\.gif$",
    r"\.ico$",
    r"\.woff",
    r"\.ttf$",
    r"\.eot$",
    r"migrations/.*\.sql$",
    r"\.snap$",
]

CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".go", ".java", ".cs", ".cpp", ".c",
    ".h", ".hpp", ".rb", ".rs", ".php", ".swift", ".kt", ".scala", ".r",
    ".sh", ".bash", ".yml", ".yaml", ".tf", ".hcl", ".dockerfile",
    ".json", ".xml", ".sql",
}

# ─── LLM BACKENDS ─────────────────────────────────────────────────────────────


def call_claude(prompt: str, system_prompt: str) -> str:
    """Call Anthropic Claude API."""
    import anthropic

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    message = client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=system_prompt,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


def call_ollama(prompt: str, system_prompt: str) -> str:
    """Call local Ollama /api/chat endpoint."""
    url = f"{OLLAMA_URL}/api/chat"
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {"temperature": 0.1, "num_ctx": 8192},
    }
    resp = requests.post(url, json=payload, timeout=120)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def call_llm(prompt: str, system_prompt: str) -> str:
    """Dispatch to the configured LLM backend."""
    if LLM_PROVIDER == "claude":
        if not ANTHROPIC_API_KEY:
            raise ValueError("ANTHROPIC_API_KEY is required when llm_provider=claude")
        return call_claude(prompt, system_prompt)
    if LLM_PROVIDER == "ollama":
        return call_ollama(prompt, system_prompt)
    raise ValueError(f"Unknown LLM provider: {LLM_PROVIDER!r}. Use 'claude' or 'ollama'.")


# ─── FILE FILTERING ────────────────────────────────────────────────────────────


def should_skip_file(filename: str) -> bool:
    """Return True if the file should not be reviewed."""
    for pattern in SKIP_PATTERNS:
        if re.search(pattern, filename, re.IGNORECASE):
            return True
    ext = Path(filename).suffix.lower()
    # Allow files without extensions (Makefile, Dockerfile, etc.) and known code extensions
    if ext and ext not in CODE_EXTENSIONS:
        return True
    return False


# ─── SYSTEM PROMPT ─────────────────────────────────────────────────────────────


def load_system_prompt() -> str:
    """Load system prompt from file, falling back to a built-in default."""
    prompt_path = Path(__file__).parent.parent / "system_prompts" / "code_review.md"
    if prompt_path.exists():
        return prompt_path.read_text()
    return _default_system_prompt()


def _default_system_prompt() -> str:
    focus_str = ", ".join(FOCUS_AREAS)
    return f"""You are an expert code reviewer. Your job is to identify real issues in code diffs.

Focus areas: {focus_str}

STRICT RULES:
1. Only report issues that are GENUINELY IMPORTANT — bugs, security vulnerabilities, data loss risks, crashes
2. DO NOT comment on style, formatting, naming conventions, or subjective preferences
3. DO NOT praise good code — only report problems
4. Be SPECIFIC: cite exact line numbers from the diff (lines starting with +)
5. Severity levels: critical (data loss/RCE/auth bypass), high (crashes/security), medium (bugs/logic errors), low (minor issues)
6. If there are no issues worth noting, return an empty issues array

Output MUST be valid JSON in this exact format:
{{
  "issues": [
    {{
      "line": <line_number_in_new_file>,
      "severity": "critical|high|medium|low",
      "category": "bug|security|performance|logic",
      "title": "Short title",
      "description": "Specific explanation of the problem and why it matters",
      "suggestion": "How to fix it"
    }}
  ],
  "summary": "One paragraph overall assessment."
}}

If no issues found: {{"issues": [], "summary": "No significant issues found in this diff."}}
"""


# ─── RESPONSE PARSING ──────────────────────────────────────────────────────────


def parse_llm_response(response: str) -> dict:
    """Extract JSON from LLM response, tolerating markdown code fences."""
    # Strip markdown code block if present
    json_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", response)
    if json_match:
        response = json_match.group(1)

    # Find the outermost JSON object
    json_match = re.search(r"\{[\s\S]*\}", response)
    if json_match:
        response = json_match.group(0)

    try:
        return json.loads(response)
    except json.JSONDecodeError:
        print(f"  Warning: Could not parse JSON from LLM response.", file=sys.stderr)
        return {"issues": [], "summary": "Could not parse LLM response."}


# ─── CORE REVIEW ──────────────────────────────────────────────────────────────


def review_file_diff(filename: str, diff: str) -> dict:
    """Send a file diff to the LLM and return structured review results."""
    system_prompt = load_system_prompt()

    prompt = f"""Review this code diff for file: `{filename}`

Lines starting with `+` are additions; lines starting with `-` are deletions.
Focus on the new code (lines with `+`).

```diff
{diff[:6000]}
```

Focus areas: {', '.join(FOCUS_AREAS)}

Respond with JSON only."""

    try:
        response = call_llm(prompt, system_prompt)
        return parse_llm_response(response)
    except Exception as e:
        print(f"  Warning: LLM call failed for {filename}: {e}", file=sys.stderr)
        return {"issues": [], "summary": f"Review failed: {e}"}


def severity_passes_filter(severity: str) -> bool:
    """Return True if the severity meets the minimum threshold."""
    return SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER.get(MIN_SEVERITY, 1)


# ─── GITHUB COMMENT FORMATTING ────────────────────────────────────────────────


def format_inline_comment(issue: dict) -> str:
    """Format a single issue as a GitHub PR comment body."""
    emoji = SEVERITY_EMOJI.get(issue.get("severity", "medium"), "🟡")
    severity_label = issue.get("severity", "medium").upper()
    title = issue.get("title", "Issue")
    description = issue.get("description", "")
    suggestion = issue.get("suggestion", "")
    return (
        f"{emoji} **[{severity_label}] {title}**\n\n"
        f"{description}\n\n"
        f"**Suggestion:** {suggestion}"
    )


def format_summary_comment(
    all_issues: list[dict],
    reviewable_count: int,
    total_files: int,
    file_summaries: list[str],
) -> str:
    """Build the PR-level summary comment."""
    critical_count = sum(1 for i in all_issues if i.get("severity") == "critical")
    high_count = sum(1 for i in all_issues if i.get("severity") == "high")
    medium_count = sum(1 for i in all_issues if i.get("severity") == "medium")
    low_count = sum(1 for i in all_issues if i.get("severity") == "low")

    if critical_count:
        overall = "🔴 Critical issues found — please fix before merging"
    elif high_count:
        overall = "🟠 High severity issues found"
    elif medium_count:
        overall = "🟡 Medium severity issues found"
    elif low_count:
        overall = "🔵 Minor issues found"
    else:
        overall = "✅ No significant issues found"

    per_file = "\n".join(file_summaries) if file_summaries else "_No summaries available._"

    return f"""## 🤖 AI Code Review Summary

{overall}

| Severity | Count |
|----------|-------|
| 🔴 Critical | {critical_count} |
| 🟠 High | {high_count} |
| 🟡 Medium | {medium_count} |
| 🔵 Low | {low_count} |

**Files reviewed:** {reviewable_count} / {total_files} changed files
**Model:** `{MODEL}` ({LLM_PROVIDER})

### Per-file Summaries

{per_file}

---
<sub>Generated by [AI Code Reviewer Action](https://github.com/your-username/ai-code-reviewer-action). Review AI suggestions critically — they may contain false positives.</sub>
"""


# ─── MAIN ─────────────────────────────────────────────────────────────────────


def main():
    sys.path.insert(0, str(Path(__file__).parent))
    from github_api import GitHubAPI

    github = GitHubAPI(GITHUB_TOKEN, GITHUB_REPOSITORY)

    print("🔍 AI Code Reviewer starting...")
    print(f"  Provider : {LLM_PROVIDER} | Model: {MODEL}")
    print(f"  PR       : #{PR_NUMBER} | Max files: {MAX_FILES}")
    print(f"  Focus    : {FOCUS_AREAS}")
    print(f"  Severity : >= {MIN_SEVERITY}")

    # Fetch all changed files for this PR
    files = github.get_pr_files(PR_NUMBER)
    print(f"\n  Found {len(files)} changed files in PR")

    # Filter to reviewable files
    reviewable = []
    for f in files:
        filename = f["filename"]
        if f.get("status") == "removed":
            print(f"  Skip (deleted): {filename}")
            continue
        if not f.get("patch"):
            print(f"  Skip (no diff): {filename}")
            continue
        if should_skip_file(filename):
            print(f"  Skip (pattern): {filename}")
            continue
        reviewable.append(f)

    reviewable = reviewable[:MAX_FILES]
    print(f"\n  Reviewing {len(reviewable)} file(s)...\n")

    all_issues: list[dict] = []
    file_summaries: list[str] = []

    for file_info in reviewable:
        filename = file_info["filename"]
        patch = file_info.get("patch", "")
        changes = file_info.get("changes", 0)
        print(f"  → {filename} ({changes} line changes)")

        review = review_file_diff(filename, patch)

        issues = review.get("issues", [])
        summary = review.get("summary", "")

        filtered = [i for i in issues if severity_passes_filter(i.get("severity", "low"))]

        for issue in filtered:
            issue["filename"] = filename
        all_issues.extend(filtered)

        if summary:
            file_summaries.append(f"**`{filename}`**: {summary}")

        # Post inline comments for each issue
        if POST_COMMENTS:
            for issue in filtered:
                line = issue.get("line")
                if not line:
                    continue
                body = format_inline_comment(issue)
                try:
                    github.post_review_comment(
                        PR_NUMBER, PR_HEAD_SHA, filename, int(line), body
                    )
                    print(
                        f"    ↳ [{issue.get('severity','?').upper()}] line {line}: {issue.get('title','')}"
                    )
                except Exception as e:
                    print(
                        f"    ↳ Warning: could not post inline comment (line {line}): {e}",
                        file=sys.stderr,
                    )

        time.sleep(0.5)  # Avoid hammering the API

    # Post PR-level summary comment
    if POST_COMMENTS:
        summary_body = format_summary_comment(
            all_issues, len(reviewable), len(files), file_summaries
        )
        try:
            github.post_pr_comment(PR_NUMBER, summary_body)
            print("\n  ✅ Summary comment posted.")
        except Exception as e:
            print(f"\n  Warning: could not post summary comment: {e}", file=sys.stderr)

    # Write GitHub Actions outputs
    total_issues = len(all_issues)
    summary_line = f"Found {total_issues} issue(s) across {len(reviewable)} file(s)"
    github_output = os.environ.get("GITHUB_OUTPUT", "")
    if github_output:
        with open(github_output, "a") as fh:
            fh.write(f"review_summary={summary_line}\n")
            fh.write(f"issues_found={total_issues}\n")

    print(f"\n✅ Review complete: {summary_line}")

    # Fail the step if any critical issues were found
    critical = sum(1 for i in all_issues if i.get("severity") == "critical")
    if critical > 0:
        print(f"❌ {critical} critical issue(s) found — failing step.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
