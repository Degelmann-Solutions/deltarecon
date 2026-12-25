# Agent Instructions

DeltaRecon is an open-source project. Contributors and agents read and write English.

## Language of generated artifacts

- Write every artifact in English: specs, briefs, PRDs, architecture documents, epics and stories, sprint status, build records, reviews, retrospectives, research summaries, documentation (with the exception below), code, comments, docstrings, and commit messages.
- This applies to all planning artifacts and to the working tree. The one exception is the user documentation under `docs/`: everything a reader sees or hears on its pages, including headings, labels, figure text, text alternatives, descriptions and shown program output, is written in German and in English. Code, comments, and configuration under `docs/` stay English; the file name of a page, which is its address, may be German for a German page.
- The conversation with the user may be in German. The language of the conversation never changes the language of the artifacts.
- Source material under `.input/` is partly German and is not part of the public repository. Summarize it in English and do not copy it verbatim.

## Pitfalls

- Steps that act outside the working tree (renaming or creating a repository, pushing, changing visibility, publishing a package) run only in the main session and only after the maintainer says go. A delegated agent never runs them.
- The go for a pull request covers the repairs that its checks need. The session that opened it waits until the checks on GitHub have finished, repairs the cause of a failure, and pushes the repair without asking again, until every check is green. It never merges. It stops and asks the maintainer when a check would turn green only by skipping a test, by changing a pinned value, or by changing a file under `oracle/`, or when two repairs of the same cause have failed. `gh pr checks <number> --watch` waits for the checks; a cloud session cannot run it and reads `gh api "repos/{owner}/{repo}/commits/<sha>/check-runs"`.
- Do not run the full test suite twice on the same commit. GitHub runs it on every push to a branch with a pull request, so the session runs only the tests that the change can affect. A branch without a pull request gets no run on GitHub: there the session runs the full suite once, on the last commit, also after an amend, a rebase, or a squash.
- A pinned expected value (a result hash, an example digest) is never overwritten to make a test pass. A test fails when the pin and the present value differ outside the commit that intends the change.
- The contract pack under `contracts/` is public. Every change to it bumps the contract version; version 1.0 is not amended in place.
- Before a change to the contract pack is merged, a review checks its text against the code: every new rule, member and diagnostic code matches the code that writes or reads it, or the text says that no command of the tool applies it; every new document type and profile has an example. A text fix after the merge costs a contract version.
- When contract text, README, or a comment describes behaviour, change it in the same commit as the code and check it against the code.
- Actuarial semantics (time basis and period origin, quantity names, cost categories, which benefits are fixed by contract) are confirmed with the maintainer before the build, not inferred.
- Before adding a helper, search the package for one that already does it. Copying recorded files, assembling run records, and building compare requests are common candidates.
- A long check (a reference walk, the export-equals-modelx guard, a measurement) names in the plan the commit it ran on. When a later amend touches the checked path, run the check again or record in the plan why not.
- A check that an epic or a ticket requires before a merge records its commit, command, and outcome as a line of text in the epic file or the plan. A Supermemory entry alone is not that record.
- Files under `oracle/` (requests, `SHA256SUMS`, a `REPRODUCTIONS.md` row) are committed only when a run renews the oracle or is required as a new reference reproduction. A run that confirms unchanged values changes nothing there. Walk folders and run outputs are never committed.
- When an epic is sliced, every gate in its notes (such as a check before the merge) and every deferral dated to a gate gets a ticket that owns it. When a decision supersedes another, change the description and the affected entries in the same edit, not only the notes.
- When a plan is closed, each of its `deferred:` entries moves to `deferred-work.md`.
- A commit made after a story's review, a fix from its walkthrough included, gets its own review before the merge.
- A package check looks at the archive's content (no path of the build machine, no `.git/logs`) and runs as a user would: from a folder that is not a checkout, with the user's environment.
- A release is built on GitHub, not by hand. The pull request whose merge is to be released raises the version in `pyproject.toml`, `uv.lock` and `README.md`. After the merge `.github/workflows/release.yml` builds both packages from that commit, checks them on Linux and on Windows, puts them into a draft release, and says so in a comment on the pull request. Publishing the draft creates the tag and is the maintainer's step.
- After publishing a release, fetch its files with `gh release download v<version> --dir dist/release-v<version>` and add its `CHANGELOG.md` entry in the first commit after the publication, as part of the publish story: the commit, the `delib-history` commit and the archive SHA-256 from `dist/release-v<version>/`, the date from the publish record.
- A new release renews the user documentation: update `docs/src/release.json`, tagged code excerpts and shown program output from the new archives. Run separately in `docs/`: `npm run check` (including tag-faithful excerpts), `npm run check:first-run` (checkout adapter commands), and `npm run check:release -- --search <released demo search folder>` (released-package commands and captures). Record the checked full commit, release tag, both archive names and SHA-256 values from `dist/release-v<version>/SHA256SUMS`, each command and its outcome in the release plan. Build from that checked state and publish again with the website after the owner says go.
