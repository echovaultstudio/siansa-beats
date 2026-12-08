# Siansa Beats

The companion service of the Siansa app (Python, in `beats/`): beat grids, loudness, sound, genres, listening and
mixes for Navidrome, Emby and Jellyfin. Tests: `beats/tests/` (`python -m pytest beats/tests`), lint: `ruff check beats`.
The app's repository is `echovaultstudio/siansa`; its `CLAUDE.md` holds the shared rules (branches, the running list).

## Pull requests

- Work goes to `dev`: branch from `dev` and open the pull request against `dev` (the owner, 8 Dec 2026: "everything goes
  to dev first so I can test it"). `dev` reaches `main` when the owner says so.
- Describe before and after, and how it was tested. Bump `beats/beats/__init__.py`'s version and add a note to
  `beats/README.md` for anything a user would notice.
- **Read Gitar's review in full before merging, every time** (the owner, 8 Dec 2026: "make it mandatory across both
  repos to fully read these comments"). That is its comment on the pull request (it's updated as commits come) and
  every inline comment it leaves, each one opened, not only the headline. Its check turning green doesn't mean it
  approved: the comment says **Approved**, **Approved with suggestions** or **Changes requested**. Fix each finding on
  the branch, or answer it on the pull request saying why not. Merge only when its comment on the latest commit says
  Approved, or every finding is fixed or answered. A finding in code already merged gets fixed in a new pull request.
- Add every change to the running list, issue 69 in `echovaultstudio/siansa-dev`, under today's date (**Siansa Beats**).
- The repository is public: never commit secrets, tokens or addresses of anyone's servers.
