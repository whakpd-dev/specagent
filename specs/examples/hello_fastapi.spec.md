# Hello FastAPI

## Intent
Create a minimal FastAPI app with a `/health` endpoint that returns `{"status": "ok"}`, plus a pytest smoke test.

## Acceptance Criteria
- [ ] `app.py` defines a FastAPI app with `GET /health` returning `{"status": "ok"}` and status 200.
- [ ] `test_app.py` uses `fastapi.testclient.TestClient` and asserts the above.
- [ ] `requirements.txt` pins `fastapi` and `pytest` (and `httpx` if needed by TestClient).
- [ ] `pytest -q` passes.

## Constraints
- language: python >= 3.10
- no network writes

## Tools
shell_exec, fs_write, fs_read

## Skills
codegen

## Artifacts
- app.py
- test_app.py
- requirements.txt
