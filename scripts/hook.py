#!/usr/bin/env python3
"""A git post-commit hook that keeps a map's traces pointing at the right lines. Free: no LLM, posts nothing.

Usage: python hook.py install   --repo <repo> --flows <flows> [--pre-push [--base origin/main]]
       python hook.py uninstall --repo <repo> [--pre-push]
       python hook.py status    --repo <repo> [--pre-push]

--pre-push installs the same-PR rule's check instead (check_traces.py): a push stops when a trace the branch touches
has a broken, unsaved or unreread changed step.

After each commit the hook runs, in the background so the commit isn't held up:
  repoint.py --write   moved steps follow their lines (and keep their reviews); stale.json lists what's left
  verify.py all        the full check, saved to <flows>/verify.log
It never starts a tracer, a reviewer or any paid run: what needs one is listed in <flows>/stale.json for a person
(or `atlas_query.py`) to read.

The hook goes where git looks for hooks (core.hooksPath if the repo sets one, else .git/hooks), as a marked block
added to any post-commit hook already there (graphify's, say), and comes out cleanly with `uninstall`. If that hooks
folder is tracked, the new file is listed in .git/info/exclude so nothing shows up to commit.
ATLAS_HOOK_WAIT=1 runs it in the foreground (tests use this).
"""
from __future__ import annotations

import argparse
import pathlib
import shlex
import stat
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
BEGIN, END = "# >>> atlas-flows: keep traces on their lines (hook.py)", "# <<< atlas-flows"


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout.strip()


def hook_file(repo: pathlib.Path, name: str = "post-commit") -> pathlib.Path:
    custom = git(repo, "config", "core.hooksPath")
    if custom:
        folder = pathlib.Path(custom).expanduser()
        return (folder if folder.is_absolute() else repo / folder) / name
    return pathlib.Path(git(repo, "rev-parse", "--absolute-git-dir")) / "hooks" / name


def push_block(repo: pathlib.Path, flows: pathlib.Path, base: str) -> str:
    py, q = shlex.quote(sys.executable), shlex.quote
    check = f"{py} {q(str(HERE / 'check_traces.py'))} --flows {q(str(flows))} --repo {q(str(repo))} --base \"${{ATLAS_BASE:-{base}}}\""
    return "\n".join([
        BEGIN,
        f'{check} || {{ echo "atlas-flows: fix the traces above before pushing (git push --no-verify skips this)" >&2; exit 1; }}',
        END, ""])


def block(repo: pathlib.Path, flows: pathlib.Path) -> str:
    py, q = shlex.quote(sys.executable), shlex.quote
    run = (f"{py} {q(str(HERE / 'repoint.py'))} --flows {q(str(flows))} --repo {q(str(repo))} --write > {q(str(flows / 'repoint.log'))} 2>&1; "
           f"{py} {q(str(HERE / 'verify.py'))} --flows {q(str(flows))} --repo {q(str(repo))} all > {q(str(flows / 'verify.log'))} 2>&1")
    return "\n".join([
        BEGIN,
        f'if [ "${{ATLAS_HOOK_WAIT:-}}" = 1 ]; then ( {run} ); else ( {run} ) > /dev/null 2>&1 & fi',
        END, ""])


def strip(text: str) -> str:
    out, inside = [], False
    for line in text.split("\n"):
        if line == BEGIN:
            inside = True
        elif line == END:
            inside = False
        elif not inside:
            out.append(line)
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["install", "uninstall", "status"])
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--flows", type=pathlib.Path)
    ap.add_argument("--pre-push", action="store_true",
                    help="the same-PR rule instead: a pre-push hook that runs check_traces.py and stops the push when a "
                         "trace the branch touches has a step to fix")
    ap.add_argument("--base", default="origin/main", help="--pre-push: what the branch is compared with")
    args = ap.parse_args()
    repo = args.repo.resolve()
    path = hook_file(repo, "pre-push" if args.pre_push else "post-commit")
    text = path.read_text() if path.exists() else ""
    if args.action == "status":
        print(f"{path}: {'installed' if BEGIN in text else 'not installed'}")
        return
    rest = strip(text)
    if args.action == "uninstall":
        if rest.strip() in ("", "#!/bin/sh"):
            path.unlink(missing_ok=True)
        else:
            path.write_text(rest)
        print(f"removed from {path}")
        return
    if not args.flows or not (args.flows / "groups.json").exists():
        sys.exit("install needs --flows <the map's flows folder> (it has groups.json)")
    new_file = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = rest if rest.strip() else "#!/bin/sh\n"
    new_block = push_block(repo, args.flows.resolve(), args.base) if args.pre_push else block(repo, args.flows.resolve())
    path.write_text(body.rstrip("\n") + "\n" + new_block)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    try:
        rel = path.resolve().relative_to(repo)
    except ValueError:
        rel = None
    inside = rel is not None and ".git" not in rel.parts
    if new_file and inside:
        exclude = pathlib.Path(git(repo, "rev-parse", "--absolute-git-dir")) / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        entry = "/" + str(rel)
        if entry not in (exclude.read_text().split("\n") if exclude.exists() else []):
            with exclude.open("a") as f:
                f.write(entry + "\n")
    if args.pre_push:
        print(f"installed in {path}: each push runs check_traces.py against {args.base} and stops when a touched trace "
              f"has a step to fix; nothing paid, nothing posted")
    else:
        print(f"installed in {path}: after each commit, repoint.py --write and verify.py run in the background "
              f"(logs and stale.json in {args.flows.resolve()}); nothing paid, nothing posted")


if __name__ == "__main__":
    main()
