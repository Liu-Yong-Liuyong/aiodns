# Cancellation and Callback Mutation Testing Summary

## 1. Objective

Evaluate whether the cancellation and callback tests (PR #9) improve fault
detection in how `DNSResolver` completes a query's future from a pycares
callback, and use the surviving mutants to guide additional tests.

The focus is the legacy entry points `query()` and `gethostbyname()`, whose
callbacks convert results and are scheduled on the event loop. The modern path
(`query_dns()`, `_get_future_callback()`, `_callback()`) is covered by the
concurrent queries summary.

## 2. Mutation Targets

- File: `aiodns/__init__.py`
- Mutation tool: mutmut 3.8.1 (`--max-children 1`)
- Branch: `test/cancellation-mutation`

| Function | Mutants | Role |
|---|---:|---|
| `_query_callback()` | 14 | Completes a `query()` future: converts the result or sets `DNSError` |
| `_gethostbyname_callback()` | 21 | Completes a `gethostbyname()` future: builds `AresHostResult` or sets `DNSError` |
| `_get_query_future_callback()` | 17 | Binds a `query()` callback to its future and query type; schedules it with `call_soon_threadsafe` in event-thread mode |
| `gethostbyname()` | 34 | Emits the deprecation warning, binds its callback, passes the address family and routes synchronous errors |
| **Total** | **86** | |

Functions not included:

| Function | Reason |
|---|---|
| `_callback()`, `_get_future_callback()` | Already covered by the concurrent and lifecycle mutation runs |
| `cancel()` | mutmut generates no mutants for it (also noted in the lifecycle summary) |
| `_capture_ares_error()` | Decorated with `@contextlib.contextmanager`; mutmut skips decorated functions |

`cancel()` and `_capture_ares_error()` are covered by manual mutants instead
(Section 5).

## 3. Test Suites

| Suite | Tests | Config |
|---|---|---|
| Baseline | Original aiodns tests only. All tests added by the team are excluded | `baseline_pyproject.toml` |
| Enhanced v1 | Baseline + the 8 cancellation / callback tests merged in PR #9 | `enhanced_v1_pyproject.toml` |
| Enhanced v2 | Enhanced v1 + 6 mutation-guided tests (Section 4.3) | `enhanced_v2_pyproject.toml` |

All suites exclude `tests/test_resolver_lifecycle.py` and
`tests/test_concurrent_integration.py` with `--ignore`, and
`test_query_a_bad` and the concurrent tests with `-k`. Baseline also excludes
the 8 PR #9 tests with `-k`; Enhanced v1 and v2 remove only that part.

Commands (the same for every suite, after editing `[tool.mutmut]`):

```
rm -rf mutants
mutmut run --max-children 1 "*ǁ_query_callback__mutmut_*" "*ǁ_gethostbyname_callback__mutmut_*" "*ǁ_get_query_future_callback__mutmut_*" "*ǁgethostbyname__mutmut_*"
mutmut results --all true | grep -E 'ǁ(_query_callback|_gethostbyname_callback|_get_query_future_callback|gethostbyname)__mutmut_' > mutation/cancellation/<suite>.txt
```

The mutmut progress bar shows `86/526` because 526 is the number of mutants
in the whole `aiodns` package; only the 86 mutants of the four target
functions are run.

## 4. Results

Each cell: killed / timeout / survived.

| Function | Mutants | Baseline | Enhanced v1 | Enhanced v2 |
|---|---:|---|---|---|
| `_query_callback()` | 14 | 6 / 6 / **2** | 6 / 6 / **2** | 11 / 3 / 0 |
| `_gethostbyname_callback()` | 21 | 3 / 10 / **8** | 8 / 10 / **3** | 12 / 9 / 0 |
| `_get_query_future_callback()` | 17 | 8 / 9 / 0 | 8 / 9 / 0 | 11 / 6 / 0 |
| `gethostbyname()` | 34 | 19 / 9 / **6** | 19 / 9 / **6** | 23 / 9 / **2** |
| **Total** | **86** | **36 / 34 / 16** | **41 / 34 / 11** | **57 / 27 / 2** |

| Metric | Baseline | Enhanced v1 | Enhanced v2 |
|---|---:|---:|---:|
| Confirmed kill rate (killed / total) | 41.9% | 47.7% | 66.3% |
| Detection rate ((killed + timeout) / total) | 81.4% | 87.2% | 97.7% |
| Survived | 16 | 11 | 2 (tool limitation, Section 4.5) |

From Baseline to Enhanced v2 the confirmed kill rate rises by 24.4 percentage
points (+21 killed), and survived mutants fall from 16 to 2.

### 4.1 Baseline → Enhanced v1

The 8 PR #9 tests killed 5 more mutants, all in `_gethostbyname_callback()`:

| Mutant | Mutation | Baseline | v1 |
|---|---|---|---|
| `_gethostbyname_callback__mutmut_3` | error code → `None` | survived | killed |
| `_gethostbyname_callback__mutmut_5` | error code argument removed | survived | killed |
| `_gethostbyname_callback__mutmut_11` | canonical name → `None` | survived | killed |
| `_gethostbyname_callback__mutmut_16` | `AresHostResult(name=None, ...)` | survived | killed |
| `_gethostbyname_callback__mutmut_17` | `AresHostResult(..., aliases=None, ...)` | survived | killed |

All five are caught by `test_gethostbyname_callback_done_future`, which compares
the full `AresHostResult` and the error code of a finished future.

The gain is smaller than the new tests' scope suggests because, with network
access, the original real-DNS tests (for example `test_gethostbyname`) already
kill many callback mutants in Baseline. In an offline run of the same
procedure, Enhanced v1 added 20 kills (mostly in `_gethostbyname_callback()`),
so the PR #9 tests keep that protection in environments without network access,
such as CI runners with restricted DNS.

### 4.2 Survivors and timeouts after Enhanced v1

The 11 survivors and 34 timeouts in v1 fall into the groups below. Each group
points to an assertion the existing tests never made, or to a test that hangs
before it can fail.

| Group | Survived in v1 | Timeout in v1 | What was missing |
|---|---|---|---|
| A. Error message | `_query_callback` 4, 6; `_gethostbyname_callback` 4, 6 (`strerror(errorno)` → `None` or removed) | — | Tests checked only the error code, never the message |
| B. CNAME handling | `_gethostbyname_callback` 12 (always use host) | `_gethostbyname_callback` 13 (always `cnames[0]`), 14 (`cnames[0]` → `cnames[1]`) | No test passed a result with CNAMEs |
| C. `query()` binding and conversion | — | `_get_query_future_callback` 4, 5, 7–10, 13, 16, 17; `_query_callback` 9, 11, 12 (result or query type not passed to `convert_result()`) | No offline test drove the full `query()` path; real queries hang when the binding breaks |
| D. `gethostbyname()` binding | `gethostbyname` 15, 23 (host → `None`), 7 (warning text wrapped in `XX`) | `gethostbyname` 13, 14, 16–19, 22, 25, 26 | Same as C; the concurrent binding tests cover only `query_dns()` |
| E. Synchronous error routing | `gethostbyname` 27 (`_capture_ares_error(None)`) | — | `test_wrapped_entry_points_route_sync_ares_error` covers three entry points but not `gethostbyname()` |
| F. Callback logic already tested by PR #9 | — | `_query_callback` 1, 2, 7; `_gethostbyname_callback` 1, 2, 7, 8, 10, 19, 20, 21 (error branch inverted, exception → `None`, `assert` inverted, wrong address index, `AresHostResult` argument removed) | Nothing missing: the PR #9 tests fail on these, but an original real-DNS test hangs first (Section 4.4) |
| — Tool limitation | `gethostbyname` 6, 9 (`stacklevel`) | — | See Section 4.5 |

### 4.3 Mutation-guided tests: Enhanced v1 → Enhanced v2

| New test | Mutants killed (checked one by one) | What the test asserts |
|---|---|---|
| `test_query_callback_error_details` | `_query_callback` 1, 2, 4, 6, 7 | `exc.args == (ARES_ENOTFOUND, strerror(ARES_ENOTFOUND))` |
| `test_gethostbyname_callback_error_details` | `_gethostbyname_callback` 4, 6 | Same, for `_gethostbyname_callback()` |
| `test_gethostbyname_callback_uses_first_cname` | `_gethostbyname_callback` 12, 14 | With two CNAMEs the canonical name is the first one; with none it is the queried host |
| `test_query_future_callback_binding` (both callback modes) | `_get_query_future_callback` 4–14, 16, 17 | Two `query()` calls completed out of order get their own result / error; in event-thread mode the future is not done until the loop runs |
| `test_gethostbyname_future_callback_binding` (both callback modes) | `gethostbyname` 1, 7, 8, 13–26, 33 | Same binding checks; the full warning text; `family` passed to `getaddrinfo()` |
| `test_gethostbyname_routes_sync_ares_error` | `gethostbyname` 27 | A synchronous `AresError` ends up in the returned future |

Change in this run (Enhanced v1 → v2, +16 killed):

| Change | Mutants |
|---|---|
| survived → killed (9) | `_query_callback` 4, 6; `_gethostbyname_callback` 4, 6, 12; `gethostbyname` 7, 15, 23, 27 |
| timeout → killed (7) | `_query_callback` 9, 11, 12; `_gethostbyname_callback` 13; `_get_query_future_callback` 13, 16, 17 |

The remaining 27 timeouts are covered in Section 4.4.

Design choices:

- **Both callback modes.** The two binding tests are parametrized with
  `_event_thread = True / False`, so both branches of the callback factories
  are checked.
- **No unbounded waits.** The tests wait with `await asyncio.sleep(0)` and then
  assert, so a broken binding fails immediately instead of hanging.
- **Scheduling is asserted.** `assert future_b.done() is not event_thread`
  kills the mutants that remove `call_soon_threadsafe` (`_get_query_future_callback`
  7, `gethostbyname` 16). Without it they behave the same when the callback is
  fired from the loop thread.
- **Full warning text.** The match is anchored (`^...$`); a substring match
  does not kill `gethostbyname` 7, which only adds `XX` around the message.

### 4.4 Timeouts and Targeted Analysis

Enhanced v2 still records 27 timeouts. mutmut runs a mutant's tests with `-x`,
ordered by their duration in the clean run. Original tests such as
`DNSTest::test_query_cancel` are fast in the clean run but wait with
`run_until_complete()` and no time limit; when a mutant breaks the callback the
future never finishes and the run hangs before the new tests get a chance to
fail. Running `test_query_cancel` alone against `_get_query_future_callback`
mutant 4 confirmed it hangs. This is the same effect described in Section 5.1
of the concurrent queries report.

Each of the 27 timeout mutants was then run against the six new tests only
(`MUTANT_UNDER_TEST=<mutant>`), with a 60-second limit. The `-k` filter also
selects two concurrent tests (`test_concurrent_queries_error_details` and
`test_concurrent_queries_future_callback_binding`), but they only exercise
`query_dns()` and cannot reach these mutants, so every failure comes from the
six new tests.

| Result | Count |
|---|---:|
| Killed (at least one new test failed, in 0.1–0.51 s) | **27 / 27** |
| Hung or passed | 0 |

As in the other summaries, these targeted kills are reported separately and
are **not** added to the 57 / 86 confirmed score. Raw output:
`mutation/cancellation/targeted_v2.txt`.

### 4.5 Remaining survivors (tool limitation)

| Mutant | Mutation |
|---|---|
| `gethostbyname__mutmut_6` | `stacklevel=2` removed |
| `gethostbyname__mutmut_9` | `stacklevel=2` → `stacklevel=3` |

`stacklevel` only changes which file and line a warning is reported against.
A test asserting `warning.filename == __file__` passes under plain pytest but
fails under mutmut, because mutmut wraps every function in a trampoline that
adds a stack frame. These two mutants therefore cannot be observed through
mutmut and are left as survivors.

## 5. Manual Mutation

mutmut produces no mutants for `cancel()` or `_capture_ares_error()` and never
changes `fut.done()` into `fut.cancelled()`, so these mutants were applied by
hand, one at a time. These runs used only tests that do not need network access.

| ID | Manual mutation | Original suite | PR #9 tests |
|---|---|---|---|
| M1 | `_callback()`: `if fut.done()` → `if fut.cancelled()` | **missed** | caught |
| M2 | `_callback()`: remove `if fut.done(): return` | caught | caught |
| M3 | `_query_callback()`: `if fut.done()` → `if fut.cancelled()` | **missed** | caught |
| M5 | `_gethostbyname_callback()`: `if fut.done()` → `if fut.cancelled()` | **missed** | caught |
| M7 | `_capture_ares_error()`: remove `if fut.done(): return` | caught | missed † |
| M8 | `cancel()`: `self._channel.cancel()` → `pass` | caught offline only * | caught |
| M10 | `_get_future_callback()`: never use `call_soon_threadsafe` | caught by hanging only | caught |

\* `test_query_cancel` and `test_future_cancel` put their assertion inside
`try/except`, so they pass even if no exception is raised. Offline the query
fails for another reason and the assertion is reached; with working DNS the
query can succeed and M8 goes unnoticed. `test_resolver_cancel_pending_queries`
checks it without network access.

† Already caught by the original `test_capture_ares_error_leaves_done_future_untouched`,
so no PR #9 test targets it.

M1, M3 and M5 are the central finding: the original tests only give callbacks
an already **cancelled** future, where `done()` and `cancelled()` are both
true. Only a future that is already **finished with a result or error** tells
the two guards apart, which is what `test_*_done_future` tests do.

## 6. Observations

1. **Errors inside loop callbacks do not fail a test.** In event-thread mode an
   `InvalidStateError` raised in a scheduled callback is only passed to the
   loop's exception handler. The PR #9 tests collect these and assert the list
   is empty; otherwise the cancellation race tests could not fail.
2. **Network tests mask the offline gap.** With DNS access the original suite
   already kills many callback mutants, but only end-to-end and often only as
   a timeout. The mock-based tests turn the same faults into fast, confirmed
   kills that do not depend on the network.
3. **Unbounded waits turn kills into timeouts.** All 27 v2 timeouts are killed
   by the new tests in isolation; they remain timeouts only because an original
   test hangs first. A time limit on those waits would make the suite's result
   reflect its real fault detection.
4. **Survivors point to missing assertions.** Every v2 test was written for a
   specific group of v1 survivors (error message, CNAME, binding, warning text,
   sync error routing), and each killed exactly that group.
5. **Some mutants cannot be observed by the tool.** The `stacklevel` mutants
   are real behaviour changes, but mutmut's trampoline hides them from any test.
