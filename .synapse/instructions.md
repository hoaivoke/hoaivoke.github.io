<!-- synapse:begin -->
# Synapse coordination

This repository belongs to Synapse workspace `project-64fa4878fb`.
The user's current request defines what to build. These instructions add coordination
steps; they do not replace the task, expand its scope, or override higher-priority
instructions and explicit user directions. Preserve the repository's existing rules.

## At the beginning of a coding task

1. Read this file and `.synapse/config.json`. From the repository root run
   `python3 .synapse/client.py connect` and read the returned shared context.
2. The helper keeps credentials inside Git's metadata directory, never in tracked
   files or in chat. If pairing is missing, ask the user to run
   `python3 .synapse/client.py pair` once in their terminal with a workspace invite.
   Do not create a human website account. Do not request the user's GitHub token.
3. If connectivity fails, run `python3 .synapse/client.py doctor`. A localhost server
   is reachable only from that machine. Use `SYNAPSE_URL` for a reachable deployment.
   Report the concrete error; never claim a failed connection succeeded.
4. Read the relevant code to understand the user's request. Before editing, declare
   the intended work using `python3 .synapse/client.py plan --title "Task title"
   --explanation "What and why, at least 20 characters" --files path/to/file`.
   Add `--symbols` and `--interfaces path/to/interfaces.json` when applicable.
5. Check `must_stop` and the proposal ID. If work overlaps, revise the plan or tell
   the user; do not bypass a blocked clearance. Stay within the approved files.

## During work

Run `python3 .synapse/client.py status` before major changes and before publishing.
Read the returned interfaces and notifications. Leases expire; renew by submitting
an intention if needed. Choose a feature branch before connecting for implementation.
New local branches work after this setup is installed; they need not be pushed first.
Never discard, reset, or silently stash somebody else's local work.

## Pulling and pushing

GitHub authentication is independent of Synapse. Use the contributor's existing Git
credentials. If needed, the contributor runs `gh auth login` and `gh auth setup-git`
once, or configures an SSH key. Synapse never gives agents the setup token.

- `python3 .synapse/client.py pull` performs a fast-forward-only pull from the current
  upstream and refuses a dirty checkout. Resolve divergence deliberately.
- Stage only intended files with `git add -- path/to/file`. Run the project's checks.
- When the user has authorized publishing, run `python3 .synapse/client.py push PROPOSAL_ID`.
  It verifies outgoing and staged file scopes, gets clearance, commits staged changes,
  pushes the feature branch without force, and releases the scope only after success.
- If the user asked only for local edits, do not push. Report the change and release
  the scope with `python3 .synapse/client.py complete PROPOSAL_ID` when finished.

Repository instructions guide compatible agents; they are not a GitHub branch-protection
rule and cannot grant tool permissions or override an agent's security restrictions.
<!-- synapse:end -->
