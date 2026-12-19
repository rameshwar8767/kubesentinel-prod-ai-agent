"""Core SRE incident analysis and notification tools for ai-ops-agent."""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger("ai_ops_agent.agent")

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"


def _build_mock_diagnosis(pod_name: str, namespace: str, logs: str) -> str:
    """Return a deterministic mock SRE diagnosis when OPENAI_API_KEY is unset."""
    lower_logs = logs.lower()
    if "oomkilled" in lower_logs or "exit code 137" in lower_logs or "out of memory" in lower_logs:
        root_cause = (
            f"Pod `{namespace}/{pod_name}` was terminated by the Linux OOM killer "
            "(exit code 137) after exceeding its container memory limit."
        )
        fix_cmd = (
            f"kubectl set resources deployment/{pod_name.rsplit('-', 1)[0]} "
            f"-n {namespace} --limits=memory=512Mi --requests=memory=256Mi"
        )
    elif "imagepullbackoff" in lower_logs or "errimagepull" in lower_logs:
        root_cause = (
            f"Pod `{namespace}/{pod_name}` failed to pull its container image due to an "
            "invalid image tag or missing registry authentication secret."
        )
        fix_cmd = f"kubectl describe pod {pod_name} -n {namespace}"
    elif "crashloopbackoff" in lower_logs or "error" in lower_logs:
        root_cause = (
            f"Pod `{namespace}/{pod_name}` is restarting repeatedly due to an application "
            "startup or runtime exception visible in container logs."
        )
        fix_cmd = f"kubectl logs {pod_name} -n {namespace} --previous --tail=100"
    else:
        root_cause = (
            f"No well-known crash signature detected in `{namespace}/{pod_name}` logs; "
            "manual inspection of recent pod events is recommended."
        )
        fix_cmd = f"kubectl get events -n {namespace} --sort-by='.lastTimestamp'"

    return (
        f"[MOCK DIAGNOSIS]\n"
        f"Root Cause: {root_cause}\n"
        f"Recommended Fix: `{fix_cmd}`"
    )


def analyze_incident(pod_name: str, namespace: str, logs: str) -> str:
    """Analyze Kubernetes pod failure logs using OpenAI gpt-4o-mini or mock fallback."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        logger.info("OPENAI_API_KEY not set; returning [MOCK DIAGNOSIS].")
        return _build_mock_diagnosis(pod_name=pod_name, namespace=namespace, logs=logs)

    system_prompt = (
        "You are a Senior Site Reliability Engineer (SRE). Given a Kubernetes pod name, "
        "namespace, and logs, concisely identify: (1) Root Cause, and (2) Exact kubectl "
        "or remediation command to fix or verify it."
    )
    user_prompt = (
        f"Namespace: {namespace}\n"
        f"Pod: {pod_name}\n"
        f"Recent Logs:\n{logs[:4000]}"
    )

    payload = {
        "model": DEFAULT_OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 400,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        with httpx.Client(timeout=30.0) as client:
            response = client.post(OPENAI_CHAT_URL, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
            return str(data["choices"][0]["message"]["content"]).strip()
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        logger.exception("OpenAI API request failed: %s", exc)
        raise RuntimeError(f"Incident analysis failed via OpenAI API: {exc}") from exc


def send_slack_alert(pod_name: str, diagnosis: str) -> bool:
    """Post a formatted incident alert to Slack if SLACK_WEBHOOK_URL is configured."""
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        logger.info("SLACK_WEBHOOK_URL not configured; skipping Slack alert.")
        return False

    payload = {
        "text": (
            f":rotating_light: *Kubernetes Incident Detected*\n"
            f"*Pod:* `{pod_name}`\n"
            f"*Diagnosis:*\n```{diagnosis[:2500]}```"
        )
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.post(webhook_url, json=payload)
            response.raise_for_status()
        return True
    except httpx.HTTPError as exc:
        logger.warning("Failed to send Slack alert for pod %s: %s", pod_name, exc)
        return False


def create_github_ticket(pod_name: str, namespace: str, diagnosis: str) -> str | None:
    """Create a GitHub issue for the incident if GITHUB_TOKEN and GITHUB_REPO are set."""
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("GITHUB_REPO", "").strip()
    if not token or not repo:
        logger.info("GITHUB_TOKEN or GITHUB_REPO not configured; skipping GitHub issue creation.")
        return None

    url = f"https://api.github.com/repos/{repo}/issues"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {
        "title": f"[Incident] Pod {namespace}/{pod_name} failure analysis",
        "body": (
            f"### Automated SRE Incident Report\n"
            f"- **Namespace:** `{namespace}`\n"
            f"- **Pod:** `{pod_name}`\n\n"
            f"### Diagnosis\n{diagnosis}\n"
        ),
        "labels": ["incident", "automated"],
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            issue_url = response.json().get("html_url")
            return str(issue_url) if issue_url else None
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Failed to create GitHub ticket for %s/%s: %s", namespace, pod_name, exc)
        return None
