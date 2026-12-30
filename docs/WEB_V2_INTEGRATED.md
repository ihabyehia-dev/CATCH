# CATCH Web V2 — Source-Integrated Upgrade 0.7.0

## Provenance and intended installation

Built against the user-uploaded `CATCH-FINAL-full-source.zip` (December 29, 2026), with the earlier Web V2 implementation package integrated into a separate working copy. The uploaded PowerShell archive flattened frontend files into archive-root `src/`, `public/`, and `package.json`; these have been mapped back to their correct `frontend/` locations during inspection. **The installation ZIP is an overlay of six complete files**; it does not overwrite engine modules, runtime state, repositories, node_modules, the virtual environment, or Git history.

## Changed files

- `src/catch/web/app.py` — FastAPI version 0.7.0, entire replacement file.
- `frontend/src/App.tsx` — complete dashboard replacement with current styles preserved.
- `tests/test_web_v2_management.py` — 36 backend regression tests.
- `pyproject.toml` — adds optional `web` dependencies and `httpx` to `dev` tools.
- `docs/WEB_V2_INTEGRATED.md` — this release evidence and instructions.
- `scripts/verify-web-v2.ps1` — single-command targeted verification (optionally `-Full`).

## Implemented in the updated Web V2

**Project management:** ZIP uploads, individual Python file uploads, batch uploads of up to 100 files (25 MB combined), safe file tree inspection, project display-name editing, individual file removal and renaming, source replacements, clearing results, and project deletion. Input paths reject traversal, Windows reserved device names and illegal path segments. Source changes are first analyzed in a staged candidate, then swapped with rollback, and invalidate older execution jobs. The project's current `source_sha256` is calculated from actual source file paths and bytes and persists in project metadata; each new job records this source digest. Parallel project creations reserve slots in the project limit before async upload. Active jobs and in-progress source updates block destructive modifications.

**Docker pytest:** genuine pytest execution via CATCH's allowlisted Docker backend; selected pytest node IDs and marker expressions; safe `--` separator before selected paths; rerun failed cases; queued-job cancellation; job history; result filtering and logs. Running-job cancellation is **not** implemented because the existing runtime has no safely exposed cancellation handle.

**Coverage and mutation:** actual CATCH Scope and Mutator engine calls, bounded by Docker resource settings; the dashboard displays only engine-returned line coverage, missing-line counts, and mutation findings. These paths are wired and isolated, but have **not** been verified against live Docker using this integrated source.

**Reports:** real saved JSON, HTML, CSV, and JUnit XML from completed pytest reports; HTML text is escaped and CSV formula-like fields are quoted defensively. Pytest-specific exports reject non-pytest jobs. Coverage/mutation JSON is supported. Historical jobs are listed with source digest when available.

**AI:** optional local Ollama failure explanation (opt-in only). No source files are sent automatically; bounded test failure details **can contain sensitive information**, and explicit user consent is required. Suggestions are unverified and no patches are applied. This is not a full autonomous agent.

## Verification actually performed

- 36 targeted Web V2 management regression tests passed using isolated temporary workspaces and mocked Docker engine calls.
- 107 selected tests passed across Web V2 management, runtime models, configuration, and parser tests.
- Real CATCH Lens FastAPI smoke test: ZIP project created, source SHA-256 recorded, file renamed, and report reloaded successfully.
- Python syntax and package compilation passed.
- The React `App.tsx` parsed and passed a strict TypeScript check **using ambient React/lucide stubs**, not real dependency types.
- **Not verified here:** `npm run build` against real dependencies (package installation timed out or lacked cached packages), real Docker pytest/coverage/mutation under Windows, Ollama, running-job cancellation, browser E2E tests, a full Python regression suite, security audit, or deployment.

Do not claim this is complete production-grade implementation of all seven roadmap phases. The remaining gaps include real browser integration verification, comprehensive tests, reliable active-job cancellation, detailed coverage viewers, PDF reporting, GitHub and CI integration, authentication/authorization, production database/migrations, rate limiting, observability, and a reviewed AI patch/test-generation workflow.

## Installation on the Windows checkout

1. Keep a backup of the original `app.py`, `App.tsx`, and `pyproject.toml` before extracting.
2. Extract the overlay ZIP into `C:\Users\User\CATCH-FINAL` with overwrite allowed **after confirming it is the intended checkout**.
3. Make sure your `.venv` has the backend dependencies. The optional extra is `.[web,dev]` if needed. The frontend already has its `package-lock.json` and should have `node_modules` from earlier successful builds.
4. Run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\verify-web-v2.ps1` from the repository root. It performs targeted Python regression tests and `npm.cmd run build`.
5. Only after the checks pass, restart Uvicorn on `127.0.0.1:8765`; keep Vite on `127.0.0.1:5173`.
6. Use a disposable project to verify real pytest, coverage, mutation, batch file uploads, rename/delete, CSV/XML/HTML reports, and refresh. Test AI only after starting local Ollama and consenting to share relevant failure details.

**Important:** Local Web V2 has no authentication and uses temporary-folder JSON state. Keep Uvicorn and Vite bound to loopback; never expose this development server publicly. The `source_sha256` is a content fingerprint, not a Git commit ID. New schema fields are optional for existing projects; existing project data should remain readable. Do not delete the `%TEMP%\catch-web-v2` workspace unless you intend to remove saved projects and jobs.

## Rollback

Restore the backed-up `src\catch\web\app.py`, `frontend\src\App.tsx`, and `pyproject.toml`, and stop/restart Uvicorn. Keep existing source projects and job data untouched.
