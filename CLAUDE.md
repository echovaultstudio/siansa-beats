# Siansa Beats

The companion service of the Siansa app. The app's repository is `echovaultstudio/siansa`; its `CLAUDE.md` holds the
shared rules (branches). Three parts, each with its own tests and version:

- `beats/` (the Python service): each test file runs on its own, `cd beats && python3 -P tests/test_<name>.py`.
  `cd beats && python3 -P tests/run_all.py` runs every `tests/test_*.py` (add `--coverage` to measure which code they
  reach), and CI runs it that way, so a new test file runs in CI without being listed anywhere. Version in
  `beats/beats/__init__.py`, notes in `beats/README.md`.
- `plugins/SiansaAnalysis/` (the plugin for AudioMuse-AI): `cd plugins/SiansaAnalysis && python3 -m unittest discover
  -s tests`. Version in `plugin.json` (newest first) and `siansa_analysis/web.py`'s `VERSION`, kept equal.
- `navidrome-plugin/` (Go): `go test ./...` in that folder.

Lint for all the Python: `ruff check .`

The web pages (`beats/beats/static/`) follow the design set shared with the app, `docs/design-set.md` in
`echovaultstudio/siansa`: its corners, icon sizes, text styles, spacing and colour jobs, in the web values it gives.

## Pull requests

- **Never write the owner's words into either repository.** No quotes of what the owner said or asked, and no "the
  owner said / asked / wants" with a date, in code, comments, tests, commit messages, the README, docs, issues or pull
  requests. Say what the code does and why, in your own words; point to an issue or pull request
  number when the reason needs a source. The app's `CLAUDE.md` gets the same rule (echovaultstudio/siansa#1740).
- Work goes to `dev`: branch from `dev` and open the pull request against `dev`, so the owner can test it first. `dev`
  reaches `main` when the owner says so. The one standing exception is the screens update, started by the owner from
  siansa-dev: its pull request brings the README's pictures (`docs/screenshots/`, taken from the demo by siansa-dev's
  `deploy/beats-readme-shots.py`) and the READMEs' words up to date on `main`, and changes nothing under `beats/beats/`.
- Describe before and after, and how it was tested. Bump the version of the part you changed and add a note to its
  README for anything a user would notice. A note says the finished result, not the steps on the way: a change to
  something no release has yet edits that thing's note, and undoing it takes the note out.
- **Read every AI review in full before merging, every time, whichever bot wrote it.** The review bots change from time
  to time; this rule doesn't. Look at the pull request itself for who reviewed it (its reviews, inline comments,
  conversation comments and checks), not at a name in this file, and when several bots are installed, read them all.
  Read each summary and every inline comment, each one opened, not only the headline, nitpicks and suggestions
  included. A green check or a high score doesn't mean it approved. Fix each finding on the branch, or answer it on the
  pull request saying why not; never resolve or dismiss a finding without a fix or an answer.
- **Only the latest commit counts.** A fix can bring a new problem, so after each push of fixes, wait for the review of
  that new commit and deal with it the same way. A bot that reviews each push by itself needs no asking: Mira rewrites
  its one walkthrough comment for the new commit within a few minutes, and that is its review. Don't ask by command
  after a push as a matter of course: it spends the bot's quota on a second review of the same commit. Only when a bot's
  review still hasn't caught up with the latest commit some ten minutes after the push, ask an installed one, once per
  commit, with the command its own comment or its documentation gives (Mira `@siansa-review review`, Cubic
  `@cubic-dev-ai review`, CodeRabbit `@coderabbitai review`). A review that was skipped, failed or stopped at the bot's
  limit is no review: ask another installed bot, else leave the pull request open and tell the owner. A merge of `dev`
  into the branch that needed no change by hand needs no new review. A pull request is ready to merge (by the owner, or
  by you where the owner lets you) only when the latest commit's reviews have no open findings: each one fixed or
  answered. Findings dealt with on an older commit don't make a newer one clean. A finding in code already merged gets
  fixed in a new pull request.
- **At most three review rounds for small findings.** When, after three rounds of fixes, the bots still find only
  nitpicks (wording, style, naming, small refactors), stop: list what's left in the pull request comment and leave
  the call to the owner. Bugs, security findings and failed checks are never left this way: they always get fixed.
- The repository is public: never commit secrets, tokens or addresses of anyone's servers.
