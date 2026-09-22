"""Synapse repository helper. Managed by Synapse; standard-library Python 3.10+."""

import argparse
import fnmatch
import getpass
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ClientError(RuntimeError):
    pass


def git(*args, check=True):
    result = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if check and result.returncode:
        raise ClientError(result.stderr.strip() or "Git command failed.")
    return result.stdout.rstrip("\n")


def normalize_remote(value):
    if value.startswith("git@github.com:"):
        value = "https://github.com/" + value.split(":", 1)[1]
    return value.rstrip("/").removesuffix(".git").lower()


class Client:
    def __init__(self):
        self.root = Path(git("rev-parse", "--show-toplevel"))
        self.config = json.loads((self.root / ".synapse/config.json").read_text())
        self.origin = os.environ.get("SYNAPSE_URL", self.config["server_url"]).rstrip("/")
        parsed = urlparse(self.origin)
        if (
            parsed.scheme not in ("http", "https")
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ClientError("Invalid Synapse server URL.")
        if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ClientError("Use HTTPS for a remote Synapse server.")
        remote = git("remote", "get-url", "origin")
        if normalize_remote(remote) != normalize_remote(self.config["repository"]):
            raise ClientError("origin does not match the repository in .synapse/config.json.")
        self.branch = git("branch", "--show-current")
        if not self.branch:
            raise ClientError("Detached HEAD: switch to a named branch first.")
        directory = Path(git("rev-parse", "--git-path", "synapse"))
        self.directory = directory.resolve()
        if directory.is_symlink():
            raise ClientError("Refusing a symlinked Synapse credential directory.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.key = hashlib.sha256((self.config["project_id"] + self.origin).encode()).hexdigest()[
            :20
        ]
        common = Path(git("rev-parse", "--git-common-dir")) / "synapse"
        if common.is_symlink():
            raise ClientError("Refusing a symlinked Synapse pairing directory.")
        common.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.pair_path = common.resolve() / f"{self.key}-pair.json"
        branch_key = hashlib.sha256(self.branch.encode()).hexdigest()[:20]
        self.session_path = self.directory / f"{self.key}-{branch_key}.json"

    def read(self, path):
        if path.is_symlink():
            raise ClientError("Refusing a symlinked credential file.")
        return json.loads(path.read_text()) if path.exists() else {}

    def save(self, path, value):
        if path.is_symlink():
            raise ClientError("Refusing a symlinked credential file.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        os.chmod(path, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream)

    def request(self, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Synapse-Token"] = token
        request = Request(
            self.origin + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers=headers,
        )
        try:
            with build_opener(NoRedirect).open(request, timeout=25) as response:
                return json.load(response)
        except HTTPError as exc:
            try:
                detail = json.load(exc).get("detail", "Request rejected")
            except (ValueError, AttributeError):
                detail = "Request rejected"
            raise ClientError(f"Synapse {exc.code}: {detail}") from None
        except (URLError, TimeoutError):
            raise ClientError(
                f"Cannot reach {self.origin}. Start Synapse or set SYNAPSE_URL to its reachable HTTPS address. localhost refers to this machine, not another computer."
            ) from None

    def pair(self):
        code = getpass.getpass("Workspace invite code (stored only inside .git): ").strip().upper()
        bootstrap = self.request("/api/agent-bootstrap/" + code)
        if bootstrap["project_id"] != self.config["project_id"]:
            raise ClientError("That invitation belongs to a different workspace.")
        self.save(self.pair_path, {"invite_code": code})
        return {"paired": True, "next": "python3 .synapse/client.py connect"}

    def connect(self):
        old = self.read(self.session_path)
        if old:
            try:
                context = self.request(
                    f"/api/agent-sessions/{old['session_id']}/context", token=old["session_token"]
                )
                return context
            except ClientError as exc:
                if "Synapse 401:" not in str(exc) and "Synapse 404:" not in str(exc):
                    raise
        code = os.environ.get("SYNAPSE_INVITE_CODE") or self.read(self.pair_path).get("invite_code")
        if not code:
            raise ClientError(
                "One-time setup required: ask the repository user to run python3 .synapse/client.py pair in their terminal. Do not create a website account or invent an invitation."
            )
        response = self.request(
            "/api/agent-sessions",
            {
                "invite_code": code,
                "display_name": "Agent on " + self.branch,
                "branch": self.branch,
            },
        )
        if response["project_id"] != self.config["project_id"]:
            raise ClientError("Invitation does not match this repository workspace.")
        self.save(
            self.session_path,
            {"session_id": response["session_id"], "session_token": response["session_token"]},
        )
        response.pop("session_token", None)
        return response

    def session(self, suffix="/context", data=None):
        record = self.read(self.session_path)
        if not record:
            self.connect()
            record = self.read(self.session_path)
        return self.request(
            f"/api/agent-sessions/{record['session_id']}{suffix}", data, record["session_token"]
        )

    def doctor(self):
        bootstrap = self.request("/api/health")
        result = subprocess.run(
            ["git", "ls-remote", "--exit-code", "origin", "HEAD"],
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            timeout=30,
            check=False,
        )
        return {
            "synapse": bootstrap["status"],
            "repository": self.config["repository"],
            "branch": self.branch,
            "github_read_access": result.returncode == 0,
            "paired": bool(self.read(self.pair_path) or os.environ.get("SYNAPSE_INVITE_CODE")),
            "git_auth_help": "If GitHub access fails, use gh auth login then gh auth setup-git, or configure your GitHub SSH key. A Synapse invite is not a GitHub credential.",
        }

    def pull(self):
        if git("status", "--porcelain"):
            raise ClientError(
                "Commit or stash your changes before pulling. Synapse will not overwrite them."
            )
        upstream = git(
            "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", check=False
        )
        if not upstream:
            raise ClientError(
                "This branch has no upstream. Push it first, or explicitly select the remote branch to track."
            )
        git("pull", "--ff-only")
        return {"pulled": True, "branch": self.branch}

    def push(self, proposal_id):
        push_url = git("remote", "get-url", "--push", "origin")
        if normalize_remote(push_url) != normalize_remote(self.config["repository"]):
            raise ClientError(
                "The push URL does not match the workspace repository. Fix origin before publishing."
            )
        if self.branch == self.config["default_branch"]:
            raise ClientError(
                "Create a feature branch before pushing agent work; never push to the default branch."
            )
        context = self.session()
        if context["session_status"] != "active":
            raise ClientError("This agent is blocked. Resolve its conflicting intention first.")
        proposal = next(
            (item for item in context["active_intentions"] if item["id"] == proposal_id), None
        )
        if not proposal:
            raise ClientError(
                "No active approved intention with that ID. Declare or renew the scope first."
            )
        # Fetch without modifying working files; check every outgoing commit, not only the final diff.
        git("fetch", "origin")
        remote_ref = f"refs/remotes/origin/{self.branch}"
        existing = git("rev-parse", "--verify", remote_ref, check=False)
        base = existing or git(
            "merge-base", "HEAD", "refs/remotes/origin/" + self.config["default_branch"]
        )
        if existing:
            ancestor = subprocess.run(
                ["git", "merge-base", "--is-ancestor", base, "HEAD"],
                capture_output=True,
                check=False,
            )
            if ancestor.returncode:
                raise ClientError(
                    "Remote changes are missing locally. Pull or resolve the divergence first."
                )
        staged = git("diff", "--cached", "--name-only", "--no-renames", "-z").split("\0")

        def validate_scope():
            outgoing = []
            for commit in git("rev-list", base + "..HEAD").splitlines():
                outgoing.extend(
                    git(
                        "diff-tree",
                        "--root",
                        "-m",
                        "--no-commit-id",
                        "--name-only",
                        "--no-renames",
                        "-r",
                        "-z",
                        commit,
                    ).split("\0")
                )
            paths = {path for path in staged + outgoing if path}
            if not paths:
                raise ClientError(
                    "No staged changes or outgoing commits to push. Stage the files for this intention first."
                )
            allowed = proposal["planned_files"]
            if any(
                not any(
                    path == pattern
                    or fnmatch.fnmatchcase(path, pattern)
                    or path.startswith(pattern.rstrip("/") + "/")
                    for pattern in allowed
                )
                for path in paths
            ):
                raise ClientError(
                    "Staged files or outgoing commits contain work outside this intention. Separate the work before pushing."
                )

        validate_scope()
        clearance = self.session("/proposals/" + proposal_id + "/push-clearance", {})
        if clearance["branch"] != self.branch:
            raise ClientError("Clearance branch does not match the checkout.")
        if any(staged):
            git("commit", "-m", clearance["commit_message"])
        # Commit hooks may have changed what was committed; validate again before publishing.
        validate_scope()
        if git("branch", "--show-current") != self.branch:
            raise ClientError("The checkout branch changed during commit. Nothing was pushed.")
        git("push", "-u", "origin", self.branch)
        # Only release the scope after Git confirms success.
        self.session("/proposals/" + proposal_id + "/complete", {})
        return {"pushed": True, "branch": self.branch, "scope_released": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("pair", "connect", "status", "doctor", "pull"):
        commands.add_parser(name)
    plan = commands.add_parser("plan")
    plan.add_argument("--title", required=True)
    plan.add_argument("--explanation", required=True)
    plan.add_argument("--files", nargs="+", required=True)
    plan.add_argument("--symbols", nargs="*", default=[])
    plan.add_argument("--interfaces", help="Path to a JSON array of shared interface declarations")
    plan.add_argument("--lease-minutes", type=int, default=60)
    for name in ("push", "complete"):
        commands.add_parser(name).add_argument("proposal_id")
    args = parser.parse_args()
    try:
        client = Client()
        if args.command == "status":
            result = client.session()
        elif args.command == "plan":
            result = client.session(
                "/intentions",
                {
                    "title": args.title,
                    "explanation": args.explanation,
                    "planned_files": args.files,
                    "planned_symbols": args.symbols,
                    "interfaces": json.loads(Path(args.interfaces).read_text())
                    if args.interfaces
                    else [],
                    "lease_minutes": args.lease_minutes,
                },
            )
        elif args.command == "push":
            result = client.push(args.proposal_id)
        elif args.command == "complete":
            result = client.session("/proposals/" + args.proposal_id + "/complete", {})
        else:
            result = getattr(client, args.command)()
        print(json.dumps(result, indent=2))
        if isinstance(result, dict) and result.get("must_stop"):
            return 2
        return 0
    except (ClientError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
