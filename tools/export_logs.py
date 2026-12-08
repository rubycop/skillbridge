"""Copy this project's Claude Code and Codex session logs into the repo, with personal data removed.

Run from the repo root: `uv run python tools/export_logs.py`. Writes `.claude/logs/` and
`.codex/logs/`.

Keeps only the conversation (user, assistant and system messages, tool calls and results) and
drops bookkeeping records (API request dumps, account records, file-history snapshots, token
counts, encrypted reasoning, inline images).
Every identifier is found at run time, so none of them is written into this script:
the home folder and user name, the git email, and account / organization ids from the logs.
"""

import json
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

KEEP_TYPES = {"user", "assistant", "system"}
KEEP_FIELDS = {"type", "uuid", "parentUuid", "timestamp", "isSidechain", "message", "agentId"}
ID_FIELDS = ("accountUuid", "organizationUuid", "userID", "accountSlug")
OUT = Path(".claude/logs")

CODEX_ITEMS = {
    "message",
    "function_call",
    "function_call_output",
    "custom_tool_call",
    "custom_tool_call_output",
}
CODEX_META = ("id", "timestamp", "cwd", "cli_version", "originator")
CODEX_ID_FIELDS = ("creator_user_id", "creator_account_id")
CODEX_OUT = Path(".codex/logs")


def project_log_dir() -> Path:
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(Path.cwd()))
    return next(
        d
        for d in (Path.home() / ".claude" / "projects").iterdir()
        if d.name.lower() == slug.lower()
    )


def account_ids(lines: Iterable[str], fields: Iterable[str] = ID_FIELDS) -> set[str]:
    fields = tuple(fields)
    found = set()
    for line in lines:
        for field in fields:
            found.update(re.findall(rf'"{field}"\s*:\s*"([^"]+)"', line))
    return found


def git_email() -> str:
    result = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True)
    return result.stdout.strip()


def scrubber(ids: set[str]):
    home = Path.home()
    user = home.name
    email = git_email()
    words = [w for w in [email, *ids, *(i[:8] for i in ids)] if w]  # ids also as short prefixes
    if email:
        local = email.split("@")[0]
        # the local part (as an account slug too) and each name in it
        words += [
            local,
            local.replace(".", "-"),
            *(p for p in re.split(r"[.\-_]", local) if len(p) >= 4),
        ]
    patterns = [re.escape(w) for w in sorted(words, key=len, reverse=True)]
    # The home folder in any spelling: C:\Users\x, C:/Users/x, /c/Users/x, JSON-escaped, c--Users-x.
    sep = r"(?:\\\\|\\|/|--|-)"
    patterns.append(
        rf"(?:[A-Za-z]:|/[A-Za-z])?{sep}?{re.escape(home.parent.name)}{sep}{re.escape(user)}"
    )
    patterns.append(rf"\b{re.escape(user)}\b")
    # Anything shaped like a token, even a docs example, so no real-looking key is published.
    patterns.append(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|sk-[\w-]{20,})")
    pattern = re.compile("|".join(patterns), re.IGNORECASE)

    def scrub(text: str) -> str:
        return pattern.sub(
            lambda m: "~" if home.parent.name.lower() in m[0].lower() else "[redacted]", text
        )

    return scrub


def clean(line: str, scrub) -> str | None:
    record = json.loads(line)
    if record.get("type") not in KEEP_TYPES:
        return None
    kept = {k: v for k, v in record.items() if k in KEEP_FIELDS}
    return scrub(json.dumps(kept, ensure_ascii=False))


def codex_sessions() -> dict[Path, list[str]]:
    """Codex rollouts whose working folder was this repo (or a scratch copy of it)."""
    root = Path.home() / ".codex" / "sessions"
    name = Path.cwd().name
    sessions = {}
    for file in sorted(root.rglob("*.jsonl")) if root.is_dir() else []:
        lines = file.read_text(encoding="utf-8").splitlines()
        cwd = json.loads(lines[0]).get("payload", {}).get("cwd", "") if lines else ""
        if name in cwd or "func-wt" in cwd:  # func-wt: the parallel work copy of this repo
            sessions[file] = lines
    return sessions


INLINE_IMAGE = re.compile(r"data:image/[a-z+]+;base64,[A-Za-z0-9+/=]+")


def clean_codex(line: str, scrub) -> str | None:
    record = json.loads(line)
    payload = record.get("payload", {})
    match record.get("type"), payload.get("type"):
        case "session_meta", _:
            kept = {k: payload[k] for k in CODEX_META if k in payload}
        case "response_item", kind if kind in CODEX_ITEMS:
            kept = payload
        case _:
            return None
    out = {"timestamp": record.get("timestamp"), "type": record["type"], "payload": kept}
    return scrub(INLINE_IMAGE.sub("[image removed]", json.dumps(out, ensure_ascii=False)))


def export(texts: dict[Path, list[str]], target_of, clean_line, scrub) -> None:
    for file, lines in texts.items():
        target = target_of(file)
        target.parent.mkdir(parents=True, exist_ok=True)
        records = [c for line in lines if line.strip() and (c := clean_line(line, scrub))]
        target.write_text("\n".join(records) + "\n", encoding="utf-8")
        print(f"{target}: {len(records)} records")


def main() -> None:
    src = project_log_dir()
    claude = {f: f.read_text(encoding="utf-8").splitlines() for f in sorted(src.rglob("*.jsonl"))}
    codex = codex_sessions()
    every_line = [line for texts in (claude, codex) for lines in texts.values() for line in lines]
    scrub = scrubber(account_ids(every_line, ID_FIELDS + CODEX_ID_FIELDS))
    export(claude, lambda f: OUT / f.relative_to(src), clean, scrub)
    export(codex, lambda f: CODEX_OUT / f.name, clean_codex, scrub)


if __name__ == "__main__":
    main()
