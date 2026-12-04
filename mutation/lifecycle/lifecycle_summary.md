# Resolver Lifecycle Mutation Testing Summary

## 1. Objective

Evaluate whether the resolver lifecycle tests (`tests/test_resolver_lifecycle.py`)
improve fault detection in how `DNSResolver` ends pending queries and releases
its resources (channel, sockets and timer), and use the surviving mutants to
guide additional tests.

## 2. Mutation Targets

- File: `aiodns/__init__.py`
- Mutation tool: mutmut 3.8.1 (`--max-children 1`)
- Branch: `test/lifecycle-mutation`

| Group | Functions | Why |
|---|---|---|
| Closing | `close()`, `_cleanup()`, `__del__()` | Ending the resolver and releasing the channel |
| Future completion | `_callback()` | How a pending query's future is finished, including with `ARES_ECANCELLED` on close |
| Socket and timer bookkeeping | `_sock_state_cb()`, `_start_timer()`, `_timer_cb()` | Registering and removing sockets and running the timer while queries are pending (sock_state_cb fallback mode) |

`cancel()`, `__aenter__()` and `__aexit__()` produced no mutants.

## 3. Test Suites

| Suite | Tests | Config |
|---|---|---|
| Baseline | Original aiodns tests only. All tests added by the team are excluded | `baseline_pyproject.toml` |
| Enhanced v1 | Baseline + the 8 lifecycle tests merged in PR #8 | `enhanced_v1_pyproject.toml` |
| Enhanced v2 | Enhanced v1 + 3 mutation-guided tests (Section 4.3) | `enhanced_v2_pyproject.toml` |

Baseline excludes `tests/test_resolver_lifecycle.py` and
`tests/test_concurrent_integration.py` with `--ignore`, and the tests added to
`tests/test_aiodns.py` with `-k` (same list as the concurrent mutation runs).
Enhanced v1 and v2 remove only the `--ignore` for the lifecycle test file.

Commands (the same for every suite, after editing `[tool.mutmut]`):

```
rm -rf mutants
mutmut run --max-children 1 "*ǁclose__mutmut_*" "*ǁ_cleanup__mutmut_*" "*ǁ__del____mutmut_*" "*ǁ_sock_state_cb__mutmut_*" "*ǁ_start_timer__mutmut_*" "*ǁ_timer_cb__mutmut_*" "*ǁ_callback__mutmut_*"
mutmut results --all true | grep -E 'ǁ(close|_cleanup|__del__|_sock_state_cb|_start_timer|_timer_cb|_callback)__mutmut_' > mutation/lifecycle/<suite>.txt
```

## 4. Results

Each cell: killed / timeout / survived.

| Function | Mutants | Baseline | Enhanced v1 | Enhanced v2 |
|---|---:|---|---|---|
| `close()` | 1 | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 |
| `_cleanup()` | 6 | 6 / 0 / 0 | 6 / 0 / 0 | 6 / 0 / 0 |
| `__del__()` | 6 | 6 / 0 / 0 | 6 / 0 / 0 | 6 / 0 / 0 |
| `_callback()` | 8 | 3 / 1 / **4** | 7 / 1 / **0** | 8 / 0 / 0 |
| `_sock_state_cb()` | 32 | 15 / 9 / **8** | 15 / 9 / **8** | 32 / 0 / **0** |
| `_start_timer()` | 19 | 5 / 0 / **14** | 5 / 0 / **14** | 18 / 0 / **1** |
| `_timer_cb()` | 6 | 6 / 0 / 0 | 6 / 0 / 0 | 6 / 0 / 0 |
| **Total** | **78** | **42 / 10 / 26** | **46 / 10 / 22** | **77 / 0 / 1** |

| Metric | Baseline | Enhanced v1 | Enhanced v2 |
|---|---:|---:|---:|
| Confirmed kill rate (killed / total) | 53.8% | 59.0% | 98.7% |
| Detection rate ((killed + timeout) / total) | 66.7% | 71.8% | 98.7% |
| Survived | 26 | 22 | 1 (equivalent) |

### 4.1 Closing functions

All 13 mutants of `close()`, `_cleanup()` and `__del__()` were already killed by
the original suite. mutmut only changes operators and constants; it never
deletes a statement, so guards such as `if self._closed: return` are never
removed. Section 5 covers these with manual mutants.

### 4.2 `_callback()`: Baseline → Enhanced v1

| Mutant | Mutation | Baseline | v1 |
|---|---|---|---|
| `_callback__mutmut_3` | error code → `None` | survived | killed |
| `_callback__mutmut_4` | error message → `None` | survived | killed |
| `_callback__mutmut_5` | error code argument removed | survived | killed |
| `_callback__mutmut_6` | error message argument removed | survived | killed |

`assert_cancelled_by_resolver()` checks the full exception arguments
`(ARES_ECANCELLED, message)` for every query ended by `close()`.
`_callback__mutmut_4` and `_6` also survived the concurrent tests' enhanced
run, so the two suites complement each other.

### 4.3 Mutation-guided tests: Enhanced v1 → Enhanced v2

Enhanced v1 did not change the socket and timer results because `FakeChannel`
never opens sockets. The 22 survivors in v1 led to three new tests:

| New test | Survivors killed | What the survivors changed |
|---|---|---|
| `test_lifecycle_sockets_registered_with_process_fd` | `_sock_state_cb` 12, 13, 14, 16, 17, 18 | Arguments passed to `loop.add_writer()`. Existing tests only checked that the method was called |
| `test_lifecycle_timer_kept_until_last_socket_closes` | `_sock_state_cb` 27, 28 | The condition for cancelling the timer: closing one socket stopped the timer while another socket was still open |
| `test_lifecycle_timer_interval_is_clamped` | `_start_timer` 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 14, 17 | Range checks on the timer interval. Boundary values: `None`, `-1`, `0`, `0.5`, `1`, `1.5` |

### 4.4 Timeouts

In Baseline and v1, `_sock_state_cb` mutants 1–9 and `_callback__mutmut_1`
ended as timeouts. Mutants 3–9 break the arguments of `loop.add_reader()`, so a
real DNS query in the original tests never receives its reply and the test
hangs until mutmut stops it. A timeout shows the mutant broke the resolver, but
it is slow and is not a confirmed kill.

In v2 all 10 were recorded as killed. The new tests check the
`add_reader()` / `add_writer()` calls directly with mocks, so they fail
immediately instead of waiting for a query that never finishes.

### 4.5 Equivalent mutant

`_start_timer__mutmut_7` changes `timeout > 1` to `timeout >= 1`. The only
input where the two differ is `timeout == 1`, and both versions then use an
interval of 1. The program behaves identically, so no test can kill it.

## 5. Manual Mutation (statement deletion)

mutmut never deletes a statement, so five mutants of the closing logic were
applied by hand, one at a time, and run against the original suite and the
lifecycle tests. These runs used only tests that do not need network access.

| ID | Manual mutation | Original suite | Lifecycle tests |
|---|---|---|---|
| M1 | remove `if fut.done(): return` in `_callback()` | caught | caught |
| M2 | remove `if self._closed: return` in `_cleanup()` | **missed** | caught |
| M3 | `if not self._closed` → `if self._closed` in `close()` | caught | caught |
| M4 | remove `self._channel.close()` in `_cleanup()` | caught | caught |
| M5 | `self._closed = True` → `False` in `_cleanup()` | caught | caught |

M2 is caught only by the lifecycle tests: without the guard, a second
`close()` destroys the channel again.
`test_lifecycle_close_is_idempotent_with_pending_queries` asserts the channel
receives exactly one `cancel` and one `close`.

## 6. Observations

1. **Fake channel must model `cancel()`.** A plain `Mock` channel does nothing
   on `cancel()`, so pending futures would never finish. `FakeChannel.cancel()`
   calls every pending callback with `ARES_ECANCELLED`, matching what the real
   pycares channel does.
2. **Errors inside loop callbacks do not fail a test.** In event-thread mode an
   `InvalidStateError` raised in `_callback()` is only logged by asyncio. The
   `loop_errors` fixture collects these so M1 is caught.
3. **A real-network assertion was flaky.** The first version of
   `test_lifecycle_real_channel_close_ends_pending_queries` required
   `ARES_ECANCELLED` and failed about once in 5,000 runs, because c-ares
   sometimes failed the query from its own thread first. The test now checks
   only what holds either way.
4. **Line coverage is not enough.** In an offline run of the baseline suite
   every line of `_sock_state_cb()` was executed (only some branches were
   missed), yet 8 of its 32 mutants survived and 9 more only timed out,
   because nothing checked the arguments passed to the event loop or the timer
   condition.
5. **Mocked checks beat slow end-to-end failures.** Mutants that broke socket
   registration were only detected as timeouts by the real-query tests; the
   mock-based tests in v2 turn them into fast, confirmed kills.