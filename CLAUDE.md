# Siansa Beats

The companion service of the Siansa app. The app's repository is `echovaultstudio/siansa`; its `CLAUDE.md` holds the
shared rules (branches, the running list). Three parts, each with its own tests and version:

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
  owner said / asked / wants" with a date, in code, comments, tests, commit messages, the README, docs, issues, pull
  requests or the running list. Say what the code does and why, in your own words; point to an issue or pull request
  number when the reason needs a source. The app's `CLAUDE.md` gets the same rule (echovaultstudio/siansa#1740).
- Work goes to `dev`: branch from `dev` and open the pull request against `dev`, so the owner can test it first. `dev`
  reaches `main` when the owner says so. The one standing exception is the screens update, started by the owner from
  siansa-dev: its pull request brings the README's pictures (`docs/screenshots/`, taken from the demo by siansa-dev's
  `deploy/beats-readme-shots.py`) and the READMEs' words up to date on `main`, and changes nothing under `beats/beats/`.
- Describe before and after, and how it was tested. Bump the version of the part you changed and add a note to its
  README for anything a user would notice.
- **Read Gitar's review in full before merging, every time.** That is its comment on the pull request (it's updated as commits come) and
  every inline comment it leaves, each one opened, not only the headline. Its check turning green doesn't mean it
  approved: the comment says **Approved**, **Approved with suggestions** or **Changes requested**. Fix each finding on
  the branch, or answer it on the pull request saying why not. A pull request is ready to merge (by the owner, or by
  you where the owner lets you) only when its comment on the latest commit says **Approved**, or every finding is
  fixed or answered, those under **Approved with suggestions** included. A finding in code already merged gets fixed
  in a new pull request.
- Add every change to the running list, issue 69 in `echovaultstudio/siansa-dev`, under today's date (**Siansa Beats**).
- The repository is public: never commit secrets, tokens or addresses of anyone's servers.
