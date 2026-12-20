# RCA — Deploy failed at `deploy_k8s` (CrashLoopBackOff on backend boot)

## Deployment
- deployment: clinic-dashboard-83 (`8c57357d-...`)
- failed run: `1530c3d6-4cc7-4cdf-8ac9-bd8aeb050b3f` (redeploy, tier_0, FARM template, Cloudflare frontend)
- Also failed identically on runs `3c2ed047-...` and `6abab9e2-...` — same error, three times in a row.
- Last healthy/active run still serving: `8252dd63-...`.

## Symptom
Backend crashes on startup → nginx can't reach `127.0.0.1:8001` (`connect() failed (111: Connection refused)`) → "Backend died, shutting down nginx" → pod never becomes ready → `CrashLoopBackOff (early), restarts=3, lastExit=1/Error`. The deploy step waits for readiness, which never comes, so the run fails at `deploy_k8s`. Nothing was promoted; the old version is still live.

## Root cause (CONFIRMED via eph-pod source inspection)
`NameError: name 'os' is not defined` at **`/app/backend/routes/platform_ops.py` line 37**:

```python
APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://hedesk.help").rstrip("/")
```

`platform_ops.py` uses `os` at module import time but **never imports `os`**. Its imports (lines 16–35) are:
`from core import *`, then explicit imports of datetime, fastapi, typing, pydantic, html, uuid, asyncio, jwt — no `import os`.

The `from core import *` does NOT supply `os`: `core.py` imports `os` (line 7) but defines an explicit `__all__` (line 1031) that does **not** include `os`, so the star-import never binds `os` into `platform_ops`'s namespace (verified: "os NOT in __all__").

This module is imported during app startup (`server.py` line 26 → `from routes import (...)`), so the import error kills the backend process immediately on boot — hence the crash loop.

Verified in the eph sandbox: the file parses fine (valid syntax), `core.py` has an explicit `__all__` excluding `os`. The failure is deterministic and purely source-level — not a secret, tier, manifest, or infra issue. (Note: `APP_BASE_URL` secret being set or not is irrelevant; the `os` NameError fires before the default is even evaluated.)

## Fix (Code — E1 to apply in source)
Add `import os` to the top of `/app/backend/routes/platform_ops.py` (with the other stdlib imports, e.g. alongside `import uuid` / `import asyncio`). Optionally, confirm no other module relies on `os` leaking through `from core import *`.

After the source fix, redeploy — a new build is required (the fix must be baked into a new image).
