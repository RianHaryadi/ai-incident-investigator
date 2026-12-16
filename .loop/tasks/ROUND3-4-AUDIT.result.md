STATUS: done

## CURRENT

- `test-driven-development` loaded first through Hermes Brain MCP.
- Read-only audit; only this artifact written.

`VersionStore.load()` is at `apps/api/app/smoke/probe.py:357-378`.

Current branches:
- Already loaded: immediate return (`:358-360`).
- Missing file: empty state, no warning (`:361-365`). Correct: first run is normal.
- Malformed JSON: catches `ValueError`, empty state, silent (`:366-370`).
- Valid JSON non-dict: explicit dict guard, empty state, silent (`:371-373`).
- Valid dict: filters values to string/int/float and stringifies values (`:374-378`).
- Baseline rewrite and atomic save remain in `set()` / `save()`: `apps/api/app/smoke/probe.py:384-396`.

Nearby module has no logger. Imports are JSON/time/dataclasses/path/httpx/registry: `apps/api/app/smoke/probe.py:22-33`.

Project application convention:
- Modules import `get_logger` from `app.core.logging` and define `logger = get_logger(__name__)`; examples:
  - `apps/api/app/services/detection.py:29-49`
  - `apps/api/app/services/telemetry.py:43`
  - `apps/api/app/services/alerting.py:19-31`
- Warning calls use stable templates and arguments, usually naming safe identifiers/error codes; examples `apps/api/app/services/alerting.py:153-155`, `apps/api/app/services/detection.py:540-543`.
- `app.core.logging` sends configured logs to stdout and includes logger name/request id: `apps/api/app/core/logging.py:16-38`.
- Runner CLI uses concise `print("smoke: ...")` for transport/cycle errors, but `VersionStore` lives in app library code, so application logger is better than direct print.

## DECISION

Use application logging convention in `apps/api/app/smoke/probe.py`:

```python
from app.core.logging import get_logger

logger = get_logger(__name__)
```

Warn once per `VersionStore` instance/load, only for invalid existing content:

1. Malformed JSON:

```python
logger.warning("Smoke version state ignored: invalid JSON")
```

2. Valid JSON non-object:

```python
logger.warning(
    "Smoke version state ignored: expected JSON object, got %s",
    type(decoded).__name__,
)
```

Expected type words from Python JSON decoding:
- list -> `list`
- null -> `NoneType`
- JSON string -> `str`
- number -> `int` or `float`
- boolean -> `bool`

Security/privacy decision:
- Do **not** log path. State path can expose usernames, mount layout, tenant/service naming, or operator-chosen sensitive directory names. Path adds little remediation value because runner configuration already identifies where state is configured.
- Do **not** log raw file text, decoded value, keys, exception message, traceback, or byte count.
- For malformed JSON, do not include exception type/message. Stable category `invalid JSON` is sufficient and avoids parser offsets/content-adjacent data.
- For non-dict JSON, decoded type name is allowed: it is a fixed low-cardinality structural fact and cannot reveal contents.
- Missing file remains silent and normal.
- Valid object remains silent.
- Warning happens before setting `_data = {}` / returning; baseline rewrite behavior remains unchanged.

Why logger rather than `print`:
- Library module already belongs to `app.*`; logger matches production service style, is capturable via `caplog`, respects configured log level/format, and avoids mixing state warnings with deterministic no-ingest result stdout.
- Direct print could contaminate CLI output that promises one stable line per check.

## TEST MAP

Owned implementation likely needs only:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`

Use `caplog`, not `capsys`, for logger behavior. The brief requests capsys tests, but project convention is logging and pytest captures logger records through `caplog`; `capsys` would depend on whether global logging was configured before test and is less stable. Add one optional assertion that deterministic CLI stdout remains unaffected in runner tests only if required; no runner change needed.

Exact TDD tests in `apps/api/tests/test_smoke_probe.py`:

1. RED malformed JSON warning:

```python
def test_version_store_warns_when_malformed_json_is_ignored(tmp_path, caplog):
    path = tmp_path / "private-name.json"
    path.write_text("{secret malformed", encoding="utf-8")
    store = VersionStore(path)

    with caplog.at_level(logging.WARNING, logger="app.smoke.probe"):
        assert store.get(make_service(), make_check()) is None

    assert caplog.messages == ["Smoke version state ignored: invalid JSON"]
    assert "private-name" not in caplog.text
    assert "secret" not in caplog.text
```

2. Parameterized valid non-dict warning and baseline rewrite:

```python
@pytest.mark.parametrize(
    ("raw", "type_name"),
    [("[]", "list"), ("null", "NoneType"), ('"secret"', "str"), ("42", "int"), ("true", "bool")],
)
def test_version_store_warns_when_non_object_state_is_ignored(...):
    ...
    with caplog.at_level(...):
        assert store.get(service, check) is None
        store.set(service, check, "2.0.0")
    assert caplog.messages == [
        f"Smoke version state ignored: expected JSON object, got {type_name}"
    ]
    assert raw content/path sentinel not in caplog.text
    assert json.loads(path.read_text()) == {"demo-svc|prod|health": "2.0.0"}
```

Important: `get()` marks store loaded; subsequent `set()` must not log again. Assert exactly one warning.

3. Missing file silent:

```python
with caplog.at_level(...):
    assert VersionStore(missing).get(...) is None
assert caplog.records == []
```

4. Valid object silent:
- prewrite `{"demo-svc|prod|health":"1.0.0"}`;
- assert returned version;
- assert no warning.

5. Existing corrupt/non-object baseline and atomic-save tests stay unchanged/green.

If `capsys` is mandated literally despite logger decision, add one integration-level test after `configure_logging` is called, but this risks global handler state and duplicate output. Recommended acceptance is `caplog` for exact warning records plus existing CLI tests proving stdout format. Do not switch library warning to print merely to use capsys.

Focused RED/GREEN command:

```bash
pytest tests/test_smoke_probe.py -q
```

RED should fail because `caplog.messages` is empty, not because state parsing/baseline behavior fails.

## FILES

Minimum future implementation scope:
- `apps/api/app/smoke/probe.py`
- `apps/api/tests/test_smoke_probe.py`

No changes needed:
- `scripts/run_smoke.py`
- `apps/api/tests/test_smoke_runner.py`
- settings, registry, Compose, API, DB.

## RISKS

- Adding raw path or exception message can leak operator filesystem layout or fragments/offsets related to malformed state; avoid both.
- Logging decoded value or raw content is forbidden: version values and keys may encode deploy/service information.
- Logger warning can appear in standard production logs; stable low-cardinality messages prevent noisy/high-cardinality logging.
- `_loaded=True` is set before parsing, so warning naturally emits at most once per instance. Preserve this.
- Repeated process restarts with persistently invalid state will warn once each process/run until baseline rewrite occurs; expected and useful.
- Do not warn on missing file: first observation/bootstrap is normal.
- Do not quarantine/delete invalid file before baseline; current empty-state then atomic overwrite is minimal and already tested.
