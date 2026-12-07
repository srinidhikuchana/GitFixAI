import streamlit as st
import requests
import re

st.set_page_config(page_title="GitHub Issue Solver")

OPEN_ROUTER_API_KEY = st.secrets.get("OPENROUTER_API_KEY", "")
MODEL = "openrouter/free"

if "issues" not in st.session_state:
    st.session_state.issues = []
if "selected_index" not in st.session_state:
    st.session_state.selected_index = 0

def _error_message(response):
    """Extract a human-readable message from a GitHub/OpenRouter error response.

    Both APIs return JSON on error, but not reliably - a proxy, a 502 from a
    gateway, or a truncated body can leave a non-JSON payload where
    response.json() would raise ValueError. That turns a clear error message
    into a traceback, so fall through to the raw text instead.
    """
    try:
        payload = response.json()
    except ValueError:
        return response.text.strip() or f"HTTP {response.status_code}"

    if isinstance(payload, dict):
        return payload.get("message") or payload.get("error") or payload.get("detail") or f"HTTP {response.status_code}"
    return f"HTTP {response.status_code}"


def fetch_issues(owner, repo, labels=None):
    """Fetch open issues, optionally filtered by a comma-separated label set.

    The app advertised support for "good first issue" / "bug" labels but never
    sent them to GitHub: the fetch always returned the 20 most recent open
    issues regardless. ``labels`` now sends a real filter, and errors come
    back readable instead of raising.
    """
    params = {"state": "open", "per_page": 20}
    if labels:
        params["labels"] = labels

    try:
        response = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/issues",
            params=params,
            headers={"Accept": "application/vnd.github+json"},
            timeout=10
        )
    except requests.RequestException as exc:
        st.error(f"Could not reach GitHub: {exc}")
        return []

    if response.status_code != 200:
        st.error(f"GitHub Error: {_error_message(response)}")
        return []

    try:
        payload = response.json()
    except ValueError:
        st.error(f"GitHub returned a non-JSON response: {_error_message(response)}")
        return []

    return [
        issue for issue in payload
        if "pull_request" not in issue
    ]


def solve_issue(title, body):
    prompt = f"""
You are an experienced open-source contributor.

Issue Title:
{title}

Issue Description:
{body or "(No description provided)"}

Provide:
1. Root Cause
2. Fix Plan
3. Files Likely To Edit
4. Example Code Hint
5. Testing Steps
"""
    response = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPEN_ROUTER_API_KEY}",
            "Content-Type": "application/json"
        },
        json={
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}]
        },
        timeout=30
    )

    if response.status_code != 200:
        err = response.json().get("error", {}) if response.headers.get("content-type", "").startswith("application/json") else {}
        msg = err.get("message") if isinstance(err, dict) else None
        return f"Error {response.status_code}: {msg or _error_message(response)}"

    return response.json()["choices"][0]["message"]["content"]


st.title("GitHub Issue Solver")
st.write("Fetch GitHub issues and generate AI-powered fix suggestions.")

repo_url = st.text_input(
    "GitHub Repository URL",
    placeholder="https://github.com/owner/repo"
)
labels = st.text_input(
    "Labels to filter by (optional)",
    value="good first issue",
    help='GitHub matches ALL listed labels (AND, not OR). Separate with commas: '
         '"good first issue, help wanted" returns only issues carrying both. '
         "Leave empty for the 20 most recent open issues."
)

if st.button("Fetch Issues"):
    match = re.search(r"github\.com/([^/]+)/([^/?#]+)", repo_url.strip())
    if not match:
        st.error("Enter a valid GitHub repository URL")
        st.stop()

    owner, repo = match.groups()
    with st.spinner("Fetching issues..."):
        st.session_state.issues = fetch_issues(owner, repo, labels=labels or None)
        st.session_state.selected_index = 0

if st.session_state.issues:
    selected_issue = st.selectbox(
        "Choose an Issue",
        st.session_state.issues,
        index=st.session_state.selected_index,
        format_func=lambda x: f"#{x['number']} - {x['title']}"
    )

    with st.expander("Issue Details"):
        st.markdown(selected_issue.get("body") or "_No description provided._")

    if st.button("Generate Solution"):
        with st.spinner("Analyzing issue..."):
            solution = solve_issue(
                selected_issue["title"],
                selected_issue.get("body", "")
            )

        st.subheader("AI Solution")
        st.markdown(solution)

        st.download_button(
            "Download Solution",
            data=solution,
            file_name=f"issue_{selected_issue['number']}_solution.txt",
            mime="text/plain"
        )
