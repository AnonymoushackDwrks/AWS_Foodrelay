"""FoodRelay CLI Merge-Conflict, Role-Scope, Security & Score Checker.

Run BEFORE merging any teammate's branch into main:
    python tools/merge_check.py --role core
    python tools/merge_check.py --branch origin/feat/p1-ui-v25 --role ui --base main

Exit codes:
    0 -> PASS (safe to merge) or WARN (score >= 70, no hard blockers)
    1 -> BLOCK (merge conflict, syntax error, secret leak, or failing tests)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

# Must stay in sync with RULES.md
ROLE_ALLOWED_PREFIXES: dict[str, list[str]] = {
    "master": ["*"],
    "core": ["relay.py", "protocol_extras.py", "benchmark.py", "tests/test_relay.py", "tests/test_m2_batching.py", "tests/test_phase", "tests/test_benchmark.py"],
    "ui": ["web/", "tests/test_ui"],
    "aws": ["aws_store.py", "lambda_handler.py", "template.yaml", "samconfig.toml", "aws/", "tests/test_aws"],
}

SECRET_PATTERNS = [
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("AWS Temp Key", re.compile(r"\bASIA[0-9A-Z]{16}\b")),
    ("Private Key Block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]


def run_cmd(args: list[str], cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def has_git_commit(ref: str) -> bool:
    res = run_cmd(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"])
    return res.returncode == 0


def check_merge_conflicts(base: str, branch: str) -> tuple[bool, list[str], str]:
    """Dry-run merge conflict check without modifying the working tree."""
    if not has_git_commit(base) or not has_git_commit(branch):
        return True, [], f"Skipped dry-run merge (ref '{base}' or '{branch}' has no commits yet)."
    # Modern git (>=2.38): git merge-tree --write-tree
    res = run_cmd(["git", "merge-tree", "--write-tree", base, branch])
    if res.returncode == 0:
        return True, [], "Zero merge conflicts detected."
    if "unknown option" in res.stderr.lower() or "usage:" in res.stderr.lower():
        return True, [], "git merge-tree --write-tree unavailable; update Git to enable dry-run conflict checks."
    conflicts = [
        line.strip()
        for line in (res.stdout + "\n" + res.stderr).splitlines()
        if "CONFLICT" in line
    ]
    return False, conflicts, f"{len(conflicts) or 1} merge conflict(s) detected between {base} and {branch}."


def get_changed_files(base: str, branch: str | None) -> list[str]:
    if branch and has_git_commit(base) and has_git_commit(branch):
        res = run_cmd(["git", "diff", "--name-only", f"{base}...{branch}"])
        if res.returncode == 0:
            return [ln.strip().replace("\\", "/") for ln in res.stdout.splitlines() if ln.strip()]
    # Fallback: current working tree vs HEAD (or untracked files if no commits yet)
    if has_git_commit("HEAD"):
        res = run_cmd(["git", "diff", "--name-only", "HEAD"])
        tracked = [ln.strip().replace("\\", "/") for ln in res.stdout.splitlines() if ln.strip()]
    else:
        tracked = []
    untracked_res = run_cmd(["git", "ls-files", "--others", "--exclude-standard"])
    untracked = [ln.strip().replace("\\", "/") for ln in untracked_res.stdout.splitlines() if ln.strip()]
    return sorted(set(tracked + untracked))


def check_role_scope(role: str, files: list[str]) -> list[str]:
    allowed = ROLE_ALLOWED_PREFIXES.get(role, ["*"])
    if "*" in allowed:
        return []
    violations: list[str] = []
    for path in files:
        if not any(path == p or path.startswith(p) for p in allowed):
            violations.append(path)
    return violations


def scan_secrets(files: list[str]) -> list[str]:
    hits: list[str] = []
    for rel in files:
        if rel.endswith((".png", ".jpg", ".jpeg", ".zip", ".gif", ".ico")):
            continue
        full = REPO_ROOT / rel
        if not full.is_file():
            continue
        try:
            content = full.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                hits.append(f"{rel}: {label}")
    return hits


def check_python_syntax(files: list[str]) -> list[str]:
    py_files = [f for f in files if f.endswith(".py") and (REPO_ROOT / f).is_file()]
    errors: list[str] = []
    for rel in py_files:
        res = run_cmd([sys.executable, "-m", "py_compile", str(REPO_ROOT / rel)])
        if res.returncode != 0:
            errors.append(f"{rel}: {res.stderr.strip() or res.stdout.strip()}")
    return errors


def run_tests() -> tuple[bool, int, int, str]:
    tests_dir = REPO_ROOT / "tests"
    if not tests_dir.is_dir():
        return True, 0, 0, "No tests/ directory found."
    res = run_cmd([sys.executable, "-m", "unittest", "discover", "-s", str(tests_dir), "-v"])
    output = res.stdout + "\n" + res.stderr
    ran_match = re.search(r"Ran (\d+) tests?", output)
    total = int(ran_match.group(1)) if ran_match else 0
    failed = 0
    m_fail = re.search(r"failures=(\d+)", output)
    m_err = re.search(r"errors=(\d+)", output)
    if m_fail:
        failed += int(m_fail.group(1))
    if m_err:
        failed += int(m_err.group(1))
    passed = max(0, total - failed) if res.returncode == 0 or total > 0 else 0
    return res.returncode == 0, passed, total, output.strip().splitlines()[-1] if output.strip() else ""


def evaluate(base: str, branch: str | None, role: str, skip_tests: bool = False) -> dict[str, Any]:
    score = 100
    blockers: list[str] = []
    warnings: list[str] = []

    target_ref = branch or "HEAD"
    merge_ok, conflicts, merge_msg = check_merge_conflicts(base, target_ref) if branch else (True, [], "Local working-tree mode (no --branch passed).")
    if not merge_ok:
        score -= 40
        blockers.append(merge_msg)
        blockers.extend(conflicts)

    changed_files = get_changed_files(base, branch)
    violations = check_role_scope(role, changed_files)
    if violations:
        penalty = min(20, 5 * len(violations))
        score -= penalty
        warnings.append(f"Role '{role}' modified {len(violations)} out-of-scope file(s): {', '.join(violations)}")

    secret_hits = scan_secrets(changed_files)
    if secret_hits:
        score -= 50
        blockers.append(f"SECRET LEAK DETECTED: {', '.join(secret_hits)}")

    syntax_errors = check_python_syntax(changed_files)
    if syntax_errors:
        score -= 30
        blockers.append(f"Python syntax error(s): {'; '.join(syntax_errors)}")

    if skip_tests:
        tests_ok, passed, total, test_summary = True, 0, 0, "Tests skipped (--skip-tests)."
    else:
        tests_ok, passed, total, test_summary = run_tests()
        if not tests_ok:
            score -= 35
            blockers.append(f"Tests failed ({passed}/{total} passed): {test_summary}")

    score = max(0, score)
    if blockers:
        verdict = "BLOCK - DO NOT MERGE"
    elif score >= 85 and not warnings:
        verdict = "PASS - SAFE TO MERGE"
    else:
        verdict = "WARN - REVIEW BEFORE MERGE"

    return {
        "verdict": verdict,
        "score": score,
        "role": role,
        "base": base,
        "branch": branch or "WORKING_TREE",
        "changed_files": changed_files,
        "merge_message": merge_msg,
        "scope_violations": violations,
        "secret_hits": secret_hits,
        "syntax_errors": syntax_errors,
        "tests_ok": tests_ok,
        "tests_passed": passed,
        "tests_total": total,
        "test_summary": test_summary,
        "blockers": blockers,
        "warnings": warnings,
    }


def infer_role_from_branch(branch: str, title: str = "") -> str:
    text = f"{branch} {title}".lower()
    if "core" in text or "dispatch" in text or "trust" in text:
        return "core"
    if "ui" in text or "map" in text or "chat" in text:
        return "ui"
    if "aws" in text or "dynamo" in text or "sam" in text or "bedrock" in text:
        return "aws"
    return "master"


def find_gh_exe() -> str | None:
    found = shutil.which("gh")
    if found:
        return found
    default_win = Path(r"C:\Program Files\GitHub CLI\gh.exe")
    if default_win.is_file():
        return str(default_win)
    return None


def list_open_prs() -> list[dict[str, Any]]:
    gh = find_gh_exe()
    if not gh:
        return []
    res = run_cmd([gh, "pr", "list", "--state", "open", "--json", "number,title,headRefName,author,isDraft"])
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        data = json.loads(res.stdout)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def print_result(result: dict[str, Any]) -> None:
    print("=" * 68)
    print(f"FoodRelay Merge Check | Role: {result['role']} | Branch: {result['branch']} -> {result['base']}")
    print("=" * 68)
    print(f"Changed files ({len(result['changed_files'])}): {', '.join(result['changed_files'][:12]) or 'none'}")
    if len(result["changed_files"]) > 12:
        print(f"  ... (+{len(result['changed_files']) - 12} more)")
    print(f"Merge check   : {result['merge_message']}")
    print(f"Role scope    : {'OK' if not result['scope_violations'] else 'OUT-OF-SCOPE: ' + ', '.join(result['scope_violations'])}")
    print(f"Secret scan   : {'OK (0 hits)' if not result['secret_hits'] else 'FAIL: ' + ', '.join(result['secret_hits'])}")
    print(f"Syntax check  : {'OK' if not result['syntax_errors'] else 'FAIL'}")
    print(f"Tests         : {result['tests_passed']}/{result['tests_total']} ({result['test_summary']})")
    print("-" * 68)
    print(f"MERGE SCORE   : {result['score']} / 100")
    print(f"VERDICT       : {result['verdict']}")
    if result["blockers"]:
        print("\nBlockers:")
        for b in result["blockers"]:
            print(f"  [BLOCK] {b}")
    if result["warnings"]:
        print("\nWarnings:")
        for w in result["warnings"]:
            print(f"  [WARN]  {w}")
    print("=" * 68)


def main() -> int:
    parser = argparse.ArgumentParser(description="FoodRelay CLI Merge-Conflict, Role-Scope & Score Checker")
    parser.add_argument("--base", default="main", help="Base branch to check against (default: main)")
    parser.add_argument("--branch", default=None, help="Target branch ref (omit to check local working tree)")
    parser.add_argument("--role", choices=sorted(ROLE_ALLOWED_PREFIXES.keys()), default="master", help="Role owning this branch")
    parser.add_argument("--skip-tests", action="store_true", help="Skip unittest execution (faster dry-check)")
    parser.add_argument("--all-prs", action="store_true", help="Fetch and check every open GitHub PR via gh CLI")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if args.all_prs:
        run_cmd(["git", "fetch", "--all", "--prune"])
        prs = list_open_prs()
        if not prs:
            payload = {"prs": [], "message": "No open PRs found on GitHub."}
            if args.json:
                print(json.dumps(payload, indent=2))
            else:
                print("No open PRs found on GitHub.")
            return 0
        results = []
        any_blocked = False
        for pr in prs:
            branch_ref = f"origin/{pr['headRefName']}"
            role = infer_role_from_branch(pr["headRefName"], pr.get("title", ""))
            res = evaluate(base=args.base, branch=branch_ref, role=role, skip_tests=args.skip_tests)
            res["pr_number"] = pr["number"]
            res["pr_title"] = pr["title"]
            results.append(res)
            if res["blockers"]:
                any_blocked = True
        if args.json:
            print(json.dumps({"prs": results}, indent=2))
        else:
            for res in results:
                print(f"\nPR #{res['pr_number']}: {res['pr_title']}")
                print_result(res)
        return 1 if any_blocked else 0

    result = evaluate(base=args.base, branch=args.branch, role=args.role, skip_tests=args.skip_tests)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print_result(result)
    return 1 if result["blockers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
