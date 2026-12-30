# CATCH Web V2 — Visible Failure Logs + Explain Error & Suggest Fix

This is a minimal three-file replacement patch based on the CATCH AI GPT-OSS integration shared earlier in this conversation. It does not contain CATCH's entire source code.

## Install on Windows (one PowerShell line)

```powershell
cd C:\Users\User\CATCH-FINAL; Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\CATCH-Web-V2-Failure-Logs-AI-Fix.zip" -DestinationPath . -Force
```

Run the command **after downloading this ZIP to Downloads**, from PowerShell. Back up your current source if you have made local changes since applying the earlier GPT-OSS integration. Unzip into your project ROOT (not inside `src`, `frontend`, or another directory).

Restart your CATCH FastAPI backend and Vite frontend after installation. Reload http://127.0.0.1:5173. The local backend should use `.venv\Scripts\python.exe -m uvicorn catch.web.app:app --host 127.0.0.1 --port 8765`. Start Vite from `frontend` with `npm run dev`. Make sure Ollama serves `gpt-oss:20b` at 127.0.0.1:11434.

## What changes

- Failed pytest cases are shown directly, with test name, file, line and assertion / traceback when available.
- Full captured execution logs appear visibly under the failures, with **Copy Logs**.
- Every failed pytest case gets **Explain Error & Suggest Fix**. The button sends the selected current project's pytest run ID to the *existing* GPT-OSS chat endpoint.
- The backend loads matching failure details and limited, read-only Python source excerpts from that same project. It checks the stored source revision to reject stale runs. Chat follow-ups reuse the same context. The user's source files are **never modified**.
- Non-AI logs and testing stay usable if Ollama is off. Successfully executed jobs still have expandable logs. The existing legacy opt-in structured AI explanation remains available under detailed results.

## Files replaced

- `src/catch/web/app.py`
- `frontend/src/App.tsx`
- `frontend/src/App.css`

## Verification performed in this environment

- Python syntax compilation: **passed**.
- Context retrieval: **passed**, checked correct failure, code excerpt, stale revision rejection, wrong failure rejection.
- Local GPT-OSS API request payload: **passed with mocked Ollama**, not a live model execution.
- Existing `tests/test_web_v2_management.py`: **36 passed**, 2 warnings.
- React TSX syntax transpilation: **passed**, 0 syntax errors.
- Full Vite + TypeScript production build: **not verified**. npm couldn't restore all dependencies in this isolated container. Run `npm run build` locally in `frontend` after installation.
- End-to-end live-browser and actual Ollama inference: **not performed** in this environment.

## Troubleshooting

If the AI button is disabled, check CATCH AI's status in the assistant section. Ollama must be running and contain `gpt-oss:20b`. The logs remain visible regardless of AI status.

If the AI reports that the test run is stale, re-run analysis to generate new results. If `http://127.0.0.1:8765/api/ai/status` returns 404, restart your backend from the correct source repository and project virtual environment.

No new package dependencies were introduced.
