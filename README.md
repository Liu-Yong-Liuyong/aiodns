# Systematic Concurrency and Reliability Testing of aiodns

**Software Testing (NYCU, Fall 2026) · Final Project · Group 13**
**Category 1 — Open Source Testing Contribution**

This repository is a fork of [aio-libs/aiodns](https://github.com/aio-libs/aiodns)
(base commit `13b61a0`, aiodns 4.0.4). We added tests for how `DNSResolver`
handles **several pending queries at once**: out-of-order completion,
cancellation, and closing the resolver while queries are still running.
We measured the improvement with code coverage and **mutation testing**.

The original aiodns documentation is unchanged in [`README.rst`](README.rst).

## Team

| Member | GitHub | Testing direction |
|---|---|---|
| 劉詠 | [@Liu-Yong-Liuyong](https://github.com/Liu-Yong-Liuyong) | Concurrent Queries |
| 李咨蓉 | [@Aster128](https://github.com/Aster128) | Cancellation & Callback |
| 劉昱萱 | [@Liiiu2003](https://github.com/Liiiu2003) | Resolver Lifecycle |

## Scope

- **In scope:** the query-control logic of `DNSResolver` in `aiodns/__init__.py`
  (submitting queries, completing futures, cancellation, closing and resource
  cleanup).
- **Out of scope:** DNS packet parsing, the result-format conversion in
  `aiodns/compat.py`, and DNS servers themselves.

Most new tests replace the pycares channel with a test double (`Mock` or a
hand-written `FakeChannel`), so they need **no network access** and give the
same result on every run.

## What we added

| File | Direction | Added tests |
|---|---|---|
| `tests/test_aiodns.py` | Concurrent Queries | 7 tests named `test_concurrent_queries_*` |
| `tests/test_concurrent_integration.py` | Concurrent Queries | Integration tests on the real pycares channel (marked `integration`, **needs network**) |
| `tests/test_aiodns.py` | Cancellation & Callback | 14 tests (listed in [How to run](#run-one-direction)) |
| `tests/test_resolver_lifecycle.py` | Resolver Lifecycle | 11 tests (26 cases) using `FakeChannel` |

## Installation

Requirements: **Python 3.10 or newer**, Git.

```bash
git clone https://github.com/Liu-Yong-Liuyong/aiodns.git
cd aiodns
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## How to run

`pytest.ini` already adds verbose output and a coverage report to every run.

### Run all tests

```bash
python -m pytest tests/
```

Many of the **original** aiodns tests (79 of 204 cases) query real DNS servers
and fail without network access.

### Run one direction

**Concurrent Queries**

```bash
python -m pytest tests/test_aiodns.py -k test_concurrent_queries
python -m pytest tests/test_concurrent_integration.py      # needs network
```

**Cancellation & Callback**

```bash
python -m pytest tests/test_aiodns.py -k "test_resolver_cancel_pending_queries or test_cancel_between_callback_scheduling_and_execution or test_partial_future_cancellation or test_sync_ares_error_after_scheduled_callback or test_wait_for_timeout_then_late_reply or test_callback_done_future or test_query_callback_done_future or test_gethostbyname_callback_done_future or test_query_callback_error_details or test_gethostbyname_callback_error_details or test_query_future_callback_binding or test_gethostbyname_future_callback_binding or test_gethostbyname_callback_uses_first_cname or test_gethostbyname_routes_sync_ares_error"
```

**Resolver Lifecycle**

```bash
python -m pytest tests/test_resolver_lifecycle.py
```

### Check stability

```bash
pip install pytest-repeat
python -m pytest tests/test_resolver_lifecycle.py --count 100 -q
```

### Reproduce the baseline coverage

The baseline is the original test suite before any of our changes:

```bash
git switch --detach 13b61a0
python -m pytest tests/ -o addopts="" --cov=aiodns --cov-branch --cov-report=term-missing -q
git switch master
```

Result (with network access): **97.8% statement / 93.3% branch coverage**.

## Mutation testing

Tool: **mutmut 3.8.1**. Each member's mutation runs are kept on a separate
branch, with the results, the `pyproject.toml` used for each run, and a summary.

| Direction | Branch | Results and summary |
|---|---|---|
| Concurrent Queries | `test/concurrent-mutation` | `mutation/rerun/`, `mutation/results/*_summary.md`, `commands.txt` |
| Cancellation & Callback | `test/cancellation-mutation` | `mutation/cancellation/`, `cancellation_summary.md` |
| Resolver Lifecycle | `test/lifecycle-mutation` | `mutation/lifecycle/`, `lifecycle_summary.md` |

Each direction was measured three times:

- **Baseline:** original aiodns tests only (all team tests excluded)
- **Enhanced v1:** baseline + the direction's initial tests
- **Enhanced v2:** v1 + mutation-guided tests written for the surviving mutants

### Results (confirmed kill rate = killed / all mutants)

| Direction | Mutants | Baseline | Enhanced v1 | Enhanced v2 |
|---|---:|---:|---:|---:|
| Concurrent Queries | 44 | 63.6% | 68.2% | 77.3% |
| Cancellation & Callback | 86 | 41.9% | 47.7% | 66.3% |
| Resolver Lifecycle | 78 | 53.8% | 59.0% | 98.7% |

`_callback()` is shared by all queries, so it appears in both the Concurrent
and Lifecycle runs. See each summary for timeouts, equivalent mutants and the
mutants killed by each test.

### Re-run a mutation test

```bash
git switch test/lifecycle-mutation        # or another mutation branch
pip install mutmut==3.8.1
rm -rf mutants
mutmut run --max-children 1 "*ǁclose__mutmut_*" "*ǁ_cleanup__mutmut_*" "*ǁ__del____mutmut_*" "*ǁ_sock_state_cb__mutmut_*" "*ǁ_start_timer__mutmut_*" "*ǁ_timer_cb__mutmut_*" "*ǁ_callback__mutmut_*"
mutmut results --all true
```

- The `[tool.mutmut]` section in each branch's `pyproject.toml` selects the
  tests used in that branch's last run. To reproduce another suite, copy the
  saved config (for example `mutation/lifecycle/baseline_pyproject.toml`) over
  `pyproject.toml` first.
- The function patterns for each direction are listed in its summary
  (Concurrent: `commands.txt`).
- Runs that include network-dependent tests need network access.

## Project management

- All changes were merged through pull requests with review:
  #6, #8, #9, #10, #11, #12, #13.
- Tasks were tracked with GitHub Issues.
