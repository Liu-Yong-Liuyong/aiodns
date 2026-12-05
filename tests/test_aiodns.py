#!/usr/bin/env python

import asyncio
import gc
import ipaddress
import logging
import socket
import sys
import time
import unittest
import unittest.mock
import warnings
from typing import Any, Callable, cast
from unittest.mock import Mock, patch

import pycares
import pytest

import aiodns
from aiodns.compat import (
    AresHostResult,
    AresQueryAAAAResult,
    AresQueryAResult,
    AresQueryCNAMEResult,
    AresQueryMXResult,
    AresQueryNAPTRResult,
    AresQueryNSResult,
    AresQueryPTRResult,
    AresQuerySOAResult,
    AresQuerySRVResult,
    AresQueryTXTResult,
)

try:
    if sys.platform == 'win32':
        import winloop as uvloop

        skip_uvloop = False
    else:
        import uvloop

        skip_uvloop = False
except ModuleNotFoundError:
    skip_uvloop = True

# Skip uvloop tests on Python 3.14+ due to EventLoopPolicy deprecation
if sys.version_info >= (3, 14):
    skip_uvloop = True


class DNSTest(unittest.TestCase):
    def setUp(self) -> None:
        if sys.platform == 'win32':
            if sys.version_info >= (3, 14):
                # Policy deprecated in 3.14, create SelectorEventLoop directly
                self.loop = asyncio.SelectorEventLoop()
            else:
                asyncio.set_event_loop_policy(
                    asyncio.WindowsSelectorEventLoopPolicy()
                )
                self.loop = asyncio.new_event_loop()
        else:
            self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(loop=self.loop, timeout=5.0)
        self.resolver.nameservers = ['8.8.8.8']

    def tearDown(self) -> None:
        self.loop.run_until_complete(self.resolver.close())
        self.resolver = None  # type: ignore[assignment]

    def test_query_a(self) -> None:
        f = self.resolver.query('google.com', 'A')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryAResult)

    def test_query_async_await(self) -> None:
        async def f() -> list[AresQueryAResult]:
            return await self.resolver.query('google.com', 'A')

        result = self.loop.run_until_complete(f())
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryAResult)

    def test_query_a_bad(self) -> None:
        f = self.resolver.query('hgf8g2od29hdohid.com', 'A')
        try:
            self.loop.run_until_complete(f)
        except aiodns.error.DNSError as e:
            self.assertEqual(e.args[0], aiodns.error.ARES_ENOTFOUND)

    def test_query_aaaa(self) -> None:
        f = self.resolver.query('ipv6.google.com', 'AAAA')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryAAAAResult)

    def test_query_cname(self) -> None:
        f = self.resolver.query('www.amazon.com', 'CNAME')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, AresQueryCNAMEResult)

    def test_query_mx(self) -> None:
        f = self.resolver.query('google.com', 'MX')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryMXResult)

    def test_query_ns(self) -> None:
        f = self.resolver.query('google.com', 'NS')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryNSResult)

    @unittest.skipIf(
        sys.platform == 'darwin', 'skipped on Darwin as it is flakey on CI'
    )
    def test_query_txt(self) -> None:
        f = self.resolver.query('google.com', 'TXT')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryTXTResult)

    def test_query_soa(self) -> None:
        f = self.resolver.query('google.com', 'SOA')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, AresQuerySOAResult)

    def test_query_srv(self) -> None:
        f = self.resolver.query('_xmpp-server._tcp.jabber.org', 'SRV')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQuerySRVResult)

    def test_query_naptr(self) -> None:
        f = self.resolver.query('sip2sip.info', 'NAPTR')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], AresQueryNAPTRResult)

    def test_query_ptr(self) -> None:
        ip = '172.253.122.26'
        f = self.resolver.query(
            ipaddress.ip_address(ip).reverse_pointer, 'PTR'
        )
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, AresQueryPTRResult)

    def test_query_bad_type(self) -> None:
        self.assertRaises(ValueError, self.resolver.query, 'google.com', 'XXX')

    def test_query_bad_class(self) -> None:
        self.assertRaises(
            ValueError, self.resolver.query, 'google.com', 'A', 'INVALIDCLASS'
        )

    def test_query_cancel(self) -> None:
        f = self.resolver.query('google.com', 'A')
        self.resolver.cancel()
        try:
            self.loop.run_until_complete(f)
        except aiodns.error.DNSError as e:
            self.assertEqual(e.args[0], aiodns.error.ARES_ECANCELLED)

    def test_future_cancel(self) -> None:
        f = self.resolver.query('google.com', 'A')
        f.cancel()

        async def coro() -> None:
            await asyncio.sleep(0.1)
            await f

        try:
            self.loop.run_until_complete(coro())
        except asyncio.CancelledError as e:
            self.assertTrue(e)

    def test_query_twice(self) -> None:
        async def coro(self: DNSTest) -> None:
            for _ in range(2):
                result = await self.resolver.query('gmail.com', 'MX')
                self.assertTrue(result)

        self.loop.run_until_complete(coro(self))

    def test_gethostbyname(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            f = self.resolver.gethostbyname('google.com', socket.AF_INET)
            result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertIsInstance(result, AresHostResult)
        self.assertGreater(len(result.addresses), 0)

    def test_getaddrinfo_address_family_0(self) -> None:
        f = self.resolver.getaddrinfo('google.com')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertTrue(len(result.nodes) > 1)

    def test_getaddrinfo_address_family_af_inet(self) -> None:
        f = self.resolver.getaddrinfo('google.com', socket.AF_INET)
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertTrue(
            all(node.family == socket.AF_INET for node in result.nodes)
        )

    def test_getaddrinfo_address_family_af_inet6(self) -> None:
        f = self.resolver.getaddrinfo('google.com', socket.AF_INET6)
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertTrue(
            all(node.family == socket.AF_INET6 for node in result.nodes)
        )

    def test_getnameinfo_ipv4(self) -> None:
        f = self.resolver.getnameinfo(('127.0.0.1', 0))
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertTrue(result.node)

    def test_getnameinfo_ipv6(self) -> None:
        f = self.resolver.getnameinfo(('::1', 0, 0, 0))
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertTrue(result.node)

    @unittest.skipIf(sys.platform == 'win32', 'skipped on Windows')
    def test_gethostbyaddr(self) -> None:
        f = self.resolver.gethostbyaddr('127.0.0.1')
        result = self.loop.run_until_complete(f)
        self.assertTrue(result)

    def test_gethostbyname_ipv6(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            f = self.resolver.gethostbyname('ipv6.google.com', socket.AF_INET6)
            result = self.loop.run_until_complete(f)
        self.assertTrue(result)
        self.assertGreater(len(result.addresses), 0)

    def test_gethostbyname_bad_family(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            f = self.resolver.gethostbyname('ipv6.google.com', -1)  # type: ignore[arg-type]
            with self.assertRaises(aiodns.error.DNSError):
                self.loop.run_until_complete(f)


#    def test_query_bad_chars(self) -> None:
#        f = self.resolver.query('xn--cardeosapeluqueros-r0b.com', 'MX')
#        result = self.loop.run_until_complete(f)
#        self.assertTrue(result)


class TestQueryTxtChaos(DNSTest):
    """Test DNS queries with CHAOS class."""

    def setUp(self) -> None:
        if sys.platform == 'win32':
            if sys.version_info >= (3, 14):
                self.loop = asyncio.SelectorEventLoop()
            else:
                asyncio.set_event_loop_policy(
                    asyncio.WindowsSelectorEventLoopPolicy()
                )
                self.loop = asyncio.new_event_loop()
        else:
            self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(loop=self.loop)
        self.resolver.nameservers = ['1.1.1.1']

    def test_query_txt_chaos(self) -> None:
        f = self.resolver.query('id.server', 'TXT', 'CHAOS')
        # CHAOS queries may be refused by some servers
        try:
            result = self.loop.run_until_complete(f)
            self.assertTrue(result)
        except aiodns.error.DNSError:
            # CHAOS queries are often refused, that's ok
            pass


class TestQueryTimeout(unittest.TestCase):
    """Test DNS queries with timeout configuration."""

    def setUp(self) -> None:
        if sys.platform == 'win32':
            if sys.version_info >= (3, 14):
                self.loop = asyncio.SelectorEventLoop()
            else:
                asyncio.set_event_loop_policy(
                    asyncio.WindowsSelectorEventLoopPolicy()
                )
                self.loop = asyncio.new_event_loop()
        else:
            self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(
            timeout=0.1, tries=1, loop=self.loop
        )
        self.resolver.nameservers = ['1.2.3.4']

    def tearDown(self) -> None:
        self.loop.run_until_complete(self.resolver.close())
        self.resolver = None  # type: ignore[assignment]

    def test_query_timeout(self) -> None:
        f = self.resolver.query('google.com', 'A')
        started = time.monotonic()
        try:
            self.loop.run_until_complete(f)
        except aiodns.error.DNSError as e:
            self.assertEqual(e.args[0], aiodns.error.ARES_ETIMEOUT)
        # Ensure timeout really cuts time deadline.
        # Limit duration to one second
        self.assertLess(time.monotonic() - started, 1)


@unittest.skipIf(skip_uvloop, 'uvloop/winloop unavailable or Python 3.14+')
class TestUV_DNS(DNSTest):
    def setUp(self) -> None:
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(loop=self.loop, timeout=5.0)
        self.resolver.nameservers = ['8.8.8.8']


@unittest.skipIf(skip_uvloop, 'uvloop/winloop unavailable or Python 3.14+')
class TestUV_QueryTxtChaos(TestQueryTxtChaos):
    """Test DNS queries with CHAOS class using uvloop."""

    def setUp(self) -> None:
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(loop=self.loop)
        self.resolver.nameservers = ['1.1.1.1']


@unittest.skipIf(skip_uvloop, 'uvloop/winloop unavailable or Python 3.14+')
class TestUV_QueryTimeout(TestQueryTimeout):
    """Test DNS queries with timeout configuration using uvloop."""

    def setUp(self) -> None:
        asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
        self.loop = asyncio.new_event_loop()
        self.addCleanup(self.loop.close)
        self.resolver = aiodns.DNSResolver(
            timeout=0.1, tries=1, loop=self.loop
        )
        self.resolver.nameservers = ['1.2.3.4']


@unittest.skipIf(sys.platform != 'win32', 'Only run on Windows')
def test_win32_inapproperate_event_loop() -> None:
    """Test DNSResolver with Windows with inapproperate eventloop.

    With pycares 5, event_thread is used by default. The SelectorEventLoop
    check only triggers when event_thread creation fails and we fall back
    to sock_state_cb mode.
    """
    # Create a ProactorEventLoop to trigger the error
    mock_loop = unittest.mock.MagicMock(spec=asyncio.AbstractEventLoop)
    mock_loop.__class__ = asyncio.ProactorEventLoop  # type: ignore[attr-defined]

    # Mock channel creation to fail on first call (event_thread),
    # triggering the fallback path where SelectorEventLoop is required
    mock_channel = unittest.mock.MagicMock()

    with (
        pytest.raises(
            RuntimeError,
            match=r'ProactorEventLoop will not work with aiodns on Windows'
            r' without event threads.',
        ),
        unittest.mock.patch('sys.platform', 'win32'),
        unittest.mock.patch(
            'aiodns.pycares.Channel',
            side_effect=[
                pycares.AresError(1, 'mock error'),  # First call fails
                mock_channel,  # Second call would succeed
            ],
        ),
    ):
        aiodns.DNSResolver(loop=mock_loop, timeout=5.0)


@pytest.mark.parametrize(
    ('platform', 'expected_msg_parts', 'unexpected_msg_parts'),
    [
        (
            'linux',
            [
                'automatic monitoring of',
                'resolver configuration changes',
                'system ran out of inotify watches',
                'Falling back to socket state callback',
                'Consider increasing the system inotify watch limit',
            ],
            [],
        ),
        (
            'darwin',
            [
                'automatic monitoring',
                'resolver configuration changes',
                'Falling back to socket state callback',
            ],
            [
                'system ran out of inotify watches',
                'Consider increasing the system inotify watch limit',
            ],
        ),
        (
            'win32',
            [
                'automatic monitoring',
                'resolver configuration changes',
                'Falling back to socket state callback',
            ],
            [
                'system ran out of inotify watches',
                'Consider increasing the system inotify watch limit',
            ],
        ),
    ],
)
async def test_make_channel_ares_error(
    platform: str,
    expected_msg_parts: list[str],
    unexpected_msg_parts: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test exception handling in _make_channel on different platforms."""
    # Set log level to capture warnings
    caplog.set_level(logging.WARNING)

    # Create a mock loop that is a SelectorEventLoop to
    # avoid Windows-specific errors
    mock_loop = unittest.mock.MagicMock(spec=asyncio.SelectorEventLoop)
    mock_channel = unittest.mock.MagicMock()

    with (
        unittest.mock.patch('sys.platform', platform),
        # Configure first Channel call to raise AresError,
        # second call to return our mock
        unittest.mock.patch(
            'aiodns.pycares.Channel',
            side_effect=[
                pycares.AresError('Mock error'),
                mock_channel,
            ],
        ),
        # Also patch asyncio.get_event_loop to return our mock loop
        unittest.mock.patch('asyncio.get_event_loop', return_value=mock_loop),
    ):
        # Create resolver which will call _make_channel
        resolver = aiodns.DNSResolver(loop=mock_loop)

        # Check that event_thread is False due to fallback
        assert resolver._event_thread is False

        # Check expected message parts in the captured log
        for part in expected_msg_parts:
            assert part in caplog.text

        # Check unexpected message parts aren't in the captured log
        for part in unexpected_msg_parts:
            assert part not in caplog.text

        # Manually set _closed to True to prevent cleanup logic from
        # running during the test.
        resolver._closed = True


@pytest.mark.asyncio
async def test_close_resolver() -> None:
    """Test that DNSResolver.close() properly shuts down the resolver."""
    # Use a non-routable IP to ensure the query doesn't complete before close
    resolver = aiodns.DNSResolver()
    resolver.nameservers = ['192.0.2.1']  # TEST-NET-1, non-routable

    # Create a query to ensure resolver is active
    query_future = resolver.query('google.com', 'A')

    # Close the resolver
    await resolver.close()

    # Verify resolver is marked as closed
    assert resolver._closed

    # Verify timers are cancelled
    assert resolver._timer is None

    # Verify file descriptors are cleared
    assert len(resolver._read_fds) == 0
    assert len(resolver._write_fds) == 0

    # The query should fail with cancellation
    with pytest.raises(aiodns.error.DNSError) as exc_info:
        await query_future
    assert exc_info.value.args[0] == aiodns.error.ARES_ECANCELLED


@pytest.mark.asyncio
async def test_close_resolver_multiple_times() -> None:
    """Test that close() is idempotent and safe to call multiple times."""
    resolver = aiodns.DNSResolver()

    # Close multiple times
    await resolver.close()
    await resolver.close()
    await resolver.close()

    # All closes should succeed without error
    assert resolver._closed


def test_del_with_no_running_loop() -> None:
    """Test __del__ when there's no running event loop."""
    loop = asyncio.new_event_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    # Track if cleanup was called via channel.close
    cleanup_called = False
    original_close = resolver._channel.close

    def mock_close() -> None:
        nonlocal cleanup_called
        cleanup_called = True
        original_close()

    resolver._channel.close = mock_close  # type: ignore[method-assign]
    loop.close()

    # Delete the resolver without closing it
    del resolver
    gc.collect()

    # Should have called cleanup
    assert cleanup_called


def test_del_with_stopped_event_loop() -> None:
    """Test __del__ when event loop is not running."""
    # Create a new event loop
    loop = asyncio.new_event_loop()

    # Create resolver with this loop
    resolver = aiodns.DNSResolver(loop=loop)

    # Track if cleanup was called via channel.close
    cleanup_called = False
    original_close = resolver._channel.close

    def mock_close() -> None:
        nonlocal cleanup_called
        cleanup_called = True
        original_close()

    resolver._channel.close = mock_close  # type: ignore[method-assign]

    # Close the loop so it's not running
    loop.close()

    # Delete resolver when its loop is not running
    del resolver
    gc.collect()

    # Should have called cleanup
    assert cleanup_called


@pytest.mark.asyncio
async def test_del_with_running_event_loop() -> None:
    """Test __del__ when event loop is running performs cleanup."""
    resolver = aiodns.DNSResolver()

    # Mark that cleanup was called by checking if channel.close was called
    original_close = resolver._channel.close
    cleanup_called = False

    def mock_close() -> None:
        nonlocal cleanup_called
        cleanup_called = True
        original_close()

    resolver._channel.close = mock_close  # type: ignore[method-assign]

    # Delete resolver while loop is running
    del resolver
    gc.collect()

    # Verify cleanup was called
    assert cleanup_called


@pytest.mark.asyncio
async def test_cleanup_method() -> None:
    """Test that _cleanup() properly cleans up resources."""
    resolver = aiodns.DNSResolver()

    # Mock file descriptors and timer
    resolver._read_fds.add(1)
    resolver._read_fds.add(2)
    resolver._write_fds.add(3)
    resolver._write_fds.add(4)

    # Mock timer
    mock_timer = unittest.mock.MagicMock()
    resolver._timer = mock_timer

    # Mock loop methods
    resolver.loop.remove_reader = unittest.mock.MagicMock()  # type: ignore[method-assign]
    resolver.loop.remove_writer = unittest.mock.MagicMock()  # type: ignore[method-assign]

    # Call cleanup
    resolver._cleanup()

    # Verify timer was cancelled
    mock_timer.cancel.assert_called_once()
    assert resolver._timer is None

    # Verify file descriptors were removed
    resolver.loop.remove_reader.assert_any_call(1)  # type: ignore[unreachable]
    resolver.loop.remove_reader.assert_any_call(2)
    resolver.loop.remove_writer.assert_any_call(3)
    resolver.loop.remove_writer.assert_any_call(4)

    # Verify sets are cleared
    assert len(resolver._read_fds) == 0
    assert len(resolver._write_fds) == 0


@pytest.mark.asyncio
async def test_context_manager() -> None:
    """Test DNSResolver as async context manager."""
    resolver_closed = False

    # Create resolver and use as context manager
    async with aiodns.DNSResolver() as resolver:
        # Check resolver is not closed
        assert not resolver._closed

        # Mock the close method to track if it's called
        original_close = resolver.close

        async def mock_close() -> None:
            nonlocal resolver_closed
            resolver_closed = True
            await original_close()

        resolver.close = mock_close  # type: ignore[method-assign]

        # Resolver should be usable within context
        assert isinstance(resolver, aiodns.DNSResolver)

    # After exiting context, close should have been called
    assert resolver_closed


@pytest.mark.asyncio
async def test_context_manager_with_exception() -> None:
    """Test DNSResolver context manager handles exceptions properly."""
    resolver_closed = False

    try:
        async with aiodns.DNSResolver() as resolver:
            # Mock the close method to track if it's called
            original_close = resolver.close

            async def mock_close() -> None:
                nonlocal resolver_closed
                resolver_closed = True
                await original_close()

            resolver.close = mock_close  # type: ignore[method-assign]

            # Raise an exception within the context
            raise ValueError('Test exception')
    except ValueError:
        pass  # Expected

    # Close should still be called even with exception
    assert resolver_closed


@pytest.mark.asyncio
async def test_context_manager_close_idempotent() -> None:
    """Test that close() can be called multiple times safely."""
    close_count = 0

    async with aiodns.DNSResolver() as resolver:
        original_close = resolver.close

        async def mock_close() -> None:
            nonlocal close_count
            close_count += 1
            await original_close()

        resolver.close = mock_close  # type: ignore[method-assign]

        # Manually close resolver within context
        await resolver.close()
        assert close_count == 1

    # Context manager should call close again, but it should be idempotent
    assert close_count == 2


@pytest.mark.asyncio
async def test_temporary_resolver_not_garbage_collected() -> None:
    """Test temporary resolver is not garbage collected before query completes.

    Regression test for https://github.com/aio-libs/aiodns/issues/209

    When calling query() on a temporary resolver (not stored in a variable),
    the resolver should not be garbage collected before the query completes.
    Previously, the callback was a @staticmethod which didn't hold a reference
    to self, causing the resolver to be garbage collected and the query
    cancelled.
    """
    # Force garbage collection to ensure any weak references are cleared
    gc.collect()

    # This pattern previously failed with DNSError(24, 'DNS query cancelled')
    # because the resolver was garbage collected before the query completed
    result = await aiodns.DNSResolver(nameservers=['8.8.8.8']).query(
        'google.com', 'A'
    )

    # Query should succeed
    assert result
    assert len(result) > 0
    assert isinstance(result[0], AresQueryAResult)


def test_sock_state_cb_fallback_with_real_query() -> None:
    """Test that sock_state_cb fallback path works for actual DNS queries.

    This test forces the event_thread channel creation to fail, triggering
    the sock_state_cb fallback, then performs a real DNS query to verify
    the fallback path works correctly.
    """
    loop = asyncio.SelectorEventLoop()
    original_channel = pycares.Channel
    call_count = 0

    def patched_channel(*args: Any, **kwargs: Any) -> pycares.Channel:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call (event_thread) fails
            raise pycares.AresError(1, 'Simulated failure')
        # Second call (sock_state_cb) succeeds with real channel
        return original_channel(*args, **kwargs)

    async def run_test() -> None:
        with unittest.mock.patch(
            'aiodns.pycares.Channel', side_effect=patched_channel
        ):
            resolver = aiodns.DNSResolver(loop=loop, timeout=5.0)
            resolver.nameservers = ['8.8.8.8']

            # Verify we're using the fallback path
            assert resolver._event_thread is False

            # Perform a real DNS query through the sock_state_cb path
            result = await resolver.query('google.com', 'A')

            # Query should succeed
            assert result
            assert len(result) > 0
            assert isinstance(result[0], AresQueryAResult)

            await resolver.close()

    try:
        loop.run_until_complete(run_test())
    finally:
        loop.close()


@pytest.mark.asyncio
async def test_gethostbyname_cancelled_future() -> None:
    """Test _gethostbyname_callback handles cancelled future."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['192.0.2.1']  # Non-routable

    # Start a query
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        fut = resolver.gethostbyname('example.com', socket.AF_INET)

    # Cancel the future
    fut.cancel()

    # Manually invoke the callback with a cancelled future
    # This should not raise and should return early
    resolver._gethostbyname_callback(fut, 'example.com', None, None)

    await resolver.close()


@pytest.mark.asyncio
async def test_gethostbyname_callback_done_future() -> None:
    """Test _gethostbyname_callback ignores further callbacks once the
    future is done."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    loop = asyncio.get_event_loop()

    node = unittest.mock.MagicMock()
    node.addr = (b'192.0.2.1', 0)
    addrinfo = unittest.mock.MagicMock(spec=pycares.AddrInfoResult)
    addrinfo.nodes = [node]
    addrinfo.cnames = []

    # First callback succeeds; a later error must not overwrite the result
    fut: asyncio.Future[AresHostResult] = loop.create_future()
    resolver._gethostbyname_callback(fut, 'example.com', addrinfo, None)
    resolver._gethostbyname_callback(
        fut, 'example.com', None, pycares.errno.ARES_ENOTFOUND
    )
    assert fut.result() == AresHostResult(
        name='example.com', aliases=[], addresses=['192.0.2.1']
    )

    # First callback fails; a later result must not replace the error
    err_fut: asyncio.Future[AresHostResult] = loop.create_future()
    resolver._gethostbyname_callback(
        err_fut, 'example.com', None, pycares.errno.ARES_ENOTFOUND
    )
    resolver._gethostbyname_callback(err_fut, 'example.com', addrinfo, None)
    with pytest.raises(aiodns.error.DNSError) as exc_info:
        err_fut.result()
    assert exc_info.value.args[0] == pycares.errno.ARES_ENOTFOUND

    await resolver.close()


def test_gethostbyname_with_sock_state_cb_fallback() -> None:
    """Test gethostbyname works with sock_state_cb fallback path."""
    loop = asyncio.SelectorEventLoop()
    original_channel = pycares.Channel
    call_count = 0

    def patched_channel(*args: Any, **kwargs: Any) -> pycares.Channel:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call (event_thread) fails
            raise pycares.AresError(1, 'Simulated failure')
        # Second call (sock_state_cb) succeeds with real channel
        return original_channel(*args, **kwargs)

    async def run_test() -> None:
        with unittest.mock.patch(
            'aiodns.pycares.Channel', side_effect=patched_channel
        ):
            resolver = aiodns.DNSResolver(loop=loop, timeout=5.0)
            resolver.nameservers = ['8.8.8.8']

            # Verify we're using the fallback path
            assert resolver._event_thread is False

            # Perform gethostbyname through the sock_state_cb path
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', DeprecationWarning)
                result = await resolver.gethostbyname(
                    'google.com', socket.AF_INET
                )

            # Query should succeed
            assert isinstance(result, AresHostResult)
            assert len(result.addresses) > 0

            await resolver.close()

    try:
        loop.run_until_complete(run_test())
    finally:
        loop.close()


def test_sock_state_cb_wrapper_with_dead_weak_ref() -> None:
    """Test sock_state_cb_wrapper handles dead weak reference.

    When the resolver is garbage collected but the callback is still
    referenced by pycares, calling the callback should not raise an error.
    The weak reference will return None and the callback should exit early.
    """
    call_count = 0
    captured_callback: Any = None

    def patched_channel(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count, captured_callback
        call_count += 1
        if call_count == 1:
            # First call (event_thread) fails
            raise pycares.AresError(1, 'Simulated failure')
        # Second call - capture the sock_state_cb and return a mock
        captured_callback = kwargs.get('sock_state_cb')
        return unittest.mock.MagicMock()

    # Use a mock loop to avoid any real socket operations
    mock_loop = unittest.mock.MagicMock(spec=asyncio.SelectorEventLoop)

    # Create a mock weak ref that returns None (simulating dead resolver)
    mock_dead_weak_ref = unittest.mock.MagicMock(return_value=None)

    with unittest.mock.patch(
        'aiodns.pycares.Channel', side_effect=patched_channel
    ):
        with unittest.mock.patch(
            'aiodns.weakref.ref', return_value=mock_dead_weak_ref
        ):
            resolver = aiodns.DNSResolver(loop=mock_loop, timeout=5.0)

            # Verify we captured the callback and are using fallback path
            assert resolver._event_thread is False
            assert captured_callback is not None

            # Mark as closed to prevent cleanup issues
            resolver._closed = True

    # Call the captured callback - should not raise since weak ref returns None
    # This exercises the "if this is not None:" branch when this IS None
    captured_callback(5, True, False)


def test_nameservers_property_getter() -> None:
    """Test that nameservers property getter returns channel servers."""
    loop = asyncio.new_event_loop()
    resolver = aiodns.DNSResolver(loop=loop, timeout=5.0)

    # Get nameservers through the property (covers _channel.servers getter)
    servers = resolver.nameservers

    # Should return a sequence (might be empty or have system defaults)
    assert isinstance(servers, (list, tuple))

    resolver._closed = True
    loop.close()


def test_nameservers_strips_port() -> None:
    """Test that nameservers getter strips port suffix."""
    loop = asyncio.new_event_loop()
    resolver = aiodns.DNSResolver(loop=loop, timeout=5.0)

    # Set nameservers - pycares 5.x will store them with :53 suffix
    resolver.nameservers = ['8.8.8.8', '8.8.4.4']

    # Getter should return without port suffix for backward compatibility
    servers = resolver.nameservers
    assert servers == ['8.8.8.8', '8.8.4.4']

    # Verify no port suffix in any server
    for server in servers:
        assert ':' not in server

    resolver._closed = True
    loop.close()


@pytest.mark.asyncio
async def test_query_dns() -> None:
    """Test query_dns returns native pycares DNSResult."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    result = await resolver.query_dns('google.com', 'A')

    # Should return pycares.DNSResult
    assert isinstance(result, pycares.DNSResult)
    assert hasattr(result, 'answer')
    assert hasattr(result, 'authority')
    assert hasattr(result, 'additional')

    # Answer should contain DNSRecord objects
    assert len(result.answer) > 0
    record = result.answer[0]
    assert hasattr(record, 'type')
    assert hasattr(record, 'ttl')
    assert hasattr(record, 'data')
    assert record.type == pycares.QUERY_TYPE_A

    await resolver.close()


@pytest.mark.asyncio
async def test_query_deprecation_warning() -> None:
    """Test that query() emits deprecation warning."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        await resolver.query('google.com', 'A')

        assert len(w) == 1
        assert issubclass(w[0].category, DeprecationWarning)
        assert 'query() is deprecated' in str(w[0].message)

    await resolver.close()


@pytest.mark.asyncio
async def test_gethostbyname_deprecation_warning() -> None:
    """Test that gethostbyname() emits deprecation warning."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        await resolver.gethostbyname('google.com', socket.AF_INET)

        assert len(w) == 1
        assert issubclass(w[0].category, DeprecationWarning)
        assert 'gethostbyname() is deprecated' in str(w[0].message)

    await resolver.close()


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == 'win32', reason='CHAOS class unreliable')
async def test_query_dns_with_qclass() -> None:
    """Test query_dns with qclass parameter."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['1.1.1.1']

    # CHAOS class queries may be refused by some servers
    try:
        result = await resolver.query_dns('id.server', 'TXT', 'CHAOS')
        assert isinstance(result, pycares.DNSResult)
        assert len(result.answer) > 0
    except aiodns.error.DNSError:
        # CHAOS queries are often refused, that's ok
        pass

    await resolver.close()


@pytest.mark.asyncio
@pytest.mark.skipif(
    sys.platform == 'darwin', reason='skipped on Darwin as it is flakey on CI'
)
async def test_compat_txt_returns_str() -> None:
    """Test deprecated query() TXT returns str for ASCII text."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        result = await resolver.query('google.com', 'TXT')

    assert len(result) > 0
    # pycares 4.x returned str for ASCII TXT records
    assert isinstance(result[0].text, str)

    await resolver.close()


@pytest.mark.asyncio
async def test_compat_naptr_returns_str() -> None:
    """Test deprecated query() NAPTR returns str fields."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        result = await resolver.query('sip2sip.info', 'NAPTR')

    assert len(result) > 0
    # pycares 4.x returned str for these fields
    assert isinstance(result[0].flags, str)
    assert isinstance(result[0].service, str)
    assert isinstance(result[0].regex, str)

    await resolver.close()


@pytest.mark.asyncio
async def test_compat_caa_returns_str() -> None:
    """Test deprecated query() CAA returns str fields."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    resolver.nameservers = ['8.8.8.8']

    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        try:
            result = await resolver.query('google.com', 'CAA')
        except aiodns.error.DNSError:
            # CAA may not exist, skip test
            await resolver.close()
            return

    if len(result) > 0:
        # pycares 4.x returned str for these fields
        assert isinstance(result[0].property, str)
        assert isinstance(result[0].value, str)

    await resolver.close()


def test_getaddrinfo_with_sock_state_cb_fallback() -> None:
    """Test getaddrinfo with sock_state_cb fallback.

    This covers the non-event_thread callback path in _get_future_callback.
    """
    loop = asyncio.SelectorEventLoop()
    original_channel = pycares.Channel
    call_count = 0

    def patched_channel(*args: Any, **kwargs: Any) -> pycares.Channel:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call (event_thread) fails
            raise pycares.AresError(1, 'Simulated failure')
        # Second call (sock_state_cb) succeeds with real channel
        return original_channel(*args, **kwargs)

    async def run_test() -> None:
        with unittest.mock.patch(
            'aiodns.pycares.Channel', side_effect=patched_channel
        ):
            resolver = aiodns.DNSResolver(loop=loop, timeout=5.0)
            resolver.nameservers = ['8.8.8.8']

            # Verify we're using the fallback path
            assert resolver._event_thread is False

            # Call getaddrinfo - this uses _get_future_callback
            # which exercises line 190 (non-event_thread cb path)
            result = await resolver.getaddrinfo(
                'google.com', family=socket.AF_INET
            )

            # Query should succeed
            assert result is not None
            assert result.nodes

            await resolver.close()

    try:
        loop.run_until_complete(run_test())
    finally:
        loop.close()


def test_sock_state_cb_and_timer_cb() -> None:
    """Test _sock_state_cb and _timer_cb with real file descriptors."""
    loop = asyncio.SelectorEventLoop()
    original_channel = pycares.Channel
    call_count = 0

    def patched_channel(*args: Any, **kwargs: Any) -> pycares.Channel:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise pycares.AresError(1, 'Simulated failure')
        return original_channel(*args, **kwargs)

    # Create real socket pairs for testing
    sock1, sock2 = socket.socketpair()
    sock3, sock4 = socket.socketpair()
    fd1 = sock1.fileno()
    fd2 = sock3.fileno()

    try:
        with unittest.mock.patch(
            'aiodns.pycares.Channel', side_effect=patched_channel
        ):
            resolver = aiodns.DNSResolver(loop=loop, timeout=0)
            assert resolver._event_thread is False

            # Test writable only (readable=False, writable=True)
            resolver._sock_state_cb(fd1, False, True)
            assert fd1 in resolver._write_fds
            assert fd1 not in resolver._read_fds
            assert resolver._timer is not None

            # Test _timer_cb with active fds - should restart timer
            resolver._timer_cb()
            assert resolver._timer is not None

            # Test socket close for write fd
            resolver._sock_state_cb(fd1, False, False)
            assert fd1 not in resolver._write_fds

            # Test readable and writable together
            resolver._sock_state_cb(fd2, True, True)
            assert fd2 in resolver._read_fds
            assert fd2 in resolver._write_fds

            # Test socket close for both
            resolver._sock_state_cb(fd2, False, False)
            assert fd2 not in resolver._read_fds
            assert fd2 not in resolver._write_fds

            # Timer should be cancelled when no fds left
            assert resolver._timer is None

            # Test _timer_cb without active fds - should clear timer
            resolver._timer = loop.call_later(1, lambda: None)  # type: ignore[unreachable]
            resolver._timer_cb()
            assert resolver._timer is None

            resolver._closed = True
    finally:
        sock1.close()
        sock2.close()
        sock3.close()
        sock4.close()
        loop.close()


@pytest.mark.asyncio
async def test_callback_cancelled_future() -> None:
    """Test _callback handles cancelled future."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[str] = asyncio.get_event_loop().create_future()
    fut.cancel()

    # Directly call _callback with cancelled future - should return early
    resolver._callback(fut, 'result', None)

    # Also test with errorno - should still return early
    # Pass empty string as result (ignored when errorno is set)
    resolver._callback(fut, '', 1)

    resolver._closed = True


@pytest.mark.asyncio
async def test_callback_error() -> None:
    """Test _callback handles error."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[str] = asyncio.get_event_loop().create_future()

    # Call _callback with an error
    # Pass empty string as result (ignored when errorno is set)
    resolver._callback(fut, '', pycares.errno.ARES_ENOTFOUND)

    # Future should have exception set
    with pytest.raises(aiodns.error.DNSError):
        fut.result()

    resolver._closed = True


@pytest.mark.asyncio
async def test_callback_done_future() -> None:
    """Test _callback ignores further callbacks once the future is done."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    loop = asyncio.get_event_loop()

    # First callback succeeds; a second result or an error must not
    # overwrite it (set_result() on a done future would raise
    # InvalidStateError)
    fut: asyncio.Future[str] = loop.create_future()
    resolver._callback(fut, 'first', None)
    resolver._callback(fut, 'second', None)
    resolver._callback(fut, '', pycares.errno.ARES_ENOTFOUND)
    assert fut.result() == 'first'

    # First callback fails; a later result must not replace the error
    err_fut: asyncio.Future[str] = loop.create_future()
    resolver._callback(err_fut, '', pycares.errno.ARES_ENOTFOUND)
    resolver._callback(err_fut, 'second', None)
    with pytest.raises(aiodns.error.DNSError) as exc_info:
        err_fut.result()
    assert exc_info.value.args[0] == pycares.errno.ARES_ENOTFOUND

    resolver._closed = True


@pytest.mark.asyncio
async def test_query_callback_cancelled_future() -> None:
    """Test _query_callback handles cancelled future."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[Any] = asyncio.get_event_loop().create_future()
    fut.cancel()

    # Directly call _query_callback with cancelled future - should return early
    # Cast None to DNSResult since the result is not used when cancelled
    resolver._query_callback(
        fut, pycares.QUERY_TYPE_A, cast(pycares.DNSResult, None), None
    )

    resolver._closed = True


@pytest.mark.asyncio
async def test_query_callback_error() -> None:
    """Test _query_callback handles error."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[Any] = asyncio.get_event_loop().create_future()

    # Call _query_callback with an error
    # Cast None to DNSResult since the result is not used when errorno is set
    resolver._query_callback(
        fut,
        pycares.QUERY_TYPE_A,
        cast(pycares.DNSResult, None),
        pycares.errno.ARES_ENOTFOUND,
    )

    # Future should have exception set
    with pytest.raises(aiodns.error.DNSError):
        fut.result()

    resolver._closed = True


@pytest.mark.asyncio
async def test_query_callback_empty_result_raises_enodata() -> None:
    """convert_result raising must route through fut.set_exception."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[Any] = asyncio.get_event_loop().create_future()

    empty = unittest.mock.MagicMock(spec=pycares.DNSResult)
    empty.answer = []

    resolver._query_callback(fut, pycares.QUERY_TYPE_PTR, empty, None)

    with pytest.raises(aiodns.error.DNSError) as exc_info:
        fut.result()
    assert exc_info.value.args[0] == pycares.errno.ARES_ENODATA

    resolver._closed = True


@pytest.mark.asyncio
async def test_query_callback_done_future() -> None:
    """Test _query_callback ignores further callbacks once the future is
    done."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    loop = asyncio.get_event_loop()

    record = unittest.mock.MagicMock()
    record.type = pycares.QUERY_TYPE_A
    record.ttl = 300
    record.data.addr = '192.0.2.1'
    dns_result = unittest.mock.MagicMock(spec=pycares.DNSResult)
    dns_result.answer = [record]

    # First callback succeeds; a later error must not overwrite the result
    fut: asyncio.Future[Any] = loop.create_future()
    resolver._query_callback(fut, pycares.QUERY_TYPE_A, dns_result, None)
    resolver._query_callback(
        fut,
        pycares.QUERY_TYPE_A,
        cast(pycares.DNSResult, None),
        pycares.errno.ARES_ENOTFOUND,
    )
    assert fut.result() == [AresQueryAResult(host='192.0.2.1', ttl=300)]

    # First callback fails; a later result must not replace the error
    err_fut: asyncio.Future[Any] = loop.create_future()
    resolver._query_callback(
        err_fut,
        pycares.QUERY_TYPE_A,
        cast(pycares.DNSResult, None),
        pycares.errno.ARES_ENOTFOUND,
    )
    resolver._query_callback(err_fut, pycares.QUERY_TYPE_A, dns_result, None)
    with pytest.raises(aiodns.error.DNSError) as exc_info:
        err_fut.result()
    assert exc_info.value.args[0] == pycares.errno.ARES_ENOTFOUND

    resolver._closed = True


async def _assert_malformed_name_routes_through_future(
    fut: asyncio.Future[Any],
) -> None:
    assert isinstance(fut, asyncio.Future)
    with pytest.raises(aiodns.error.DNSError) as exc_info:
        await fut
    assert exc_info.value.args[0] == aiodns.error.ARES_EBADNAME


@pytest.mark.asyncio
async def test_query_dns_malformed_name_routes_through_future() -> None:
    """Synchronous pycares.AresError must be routed through the future.

    Regression test for https://github.com/aio-libs/aiodns/issues/231:
    previously a malformed name raised AresError synchronously, leaving
    the internally-created future orphaned with an unretrieved exception.
    """
    async with aiodns.DNSResolver() as resolver:
        await _assert_malformed_name_routes_through_future(
            resolver.query_dns('example test.com', 'A')
        )


@pytest.mark.asyncio
async def test_query_malformed_name_routes_through_future() -> None:
    """Same as above for the deprecated query() entry point."""
    async with aiodns.DNSResolver() as resolver:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            fut = resolver.query('example test.com', 'A')
        await _assert_malformed_name_routes_through_future(fut)


def _call_resolver_entry_point(
    resolver: aiodns.DNSResolver, channel_method: str
) -> asyncio.Future[Any]:
    if channel_method == 'getaddrinfo':
        return resolver.getaddrinfo('host')
    if channel_method == 'getnameinfo':
        return resolver.getnameinfo(('127.0.0.1', 0))
    assert channel_method == 'gethostbyaddr'
    return resolver.gethostbyaddr('127.0.0.1')


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'channel_method', ['getaddrinfo', 'getnameinfo', 'gethostbyaddr']
)
async def test_wrapped_entry_points_route_sync_ares_error(
    channel_method: str,
) -> None:
    """Each wrapper routes a synchronous AresError to the returned future.

    pycares does not currently validate inputs to these entry points
    synchronously, so we inject an AresError via mock to prove the
    wrapper is wired up and would not regress to a sync raise.
    """
    async with aiodns.DNSResolver() as resolver:
        exc = pycares.AresError(
            aiodns.error.ARES_EBADNAME, 'Misformatted domain name'
        )
        with unittest.mock.patch.object(
            resolver._channel, channel_method, side_effect=exc
        ):
            fut = _call_resolver_entry_point(resolver, channel_method)
        await _assert_malformed_name_routes_through_future(fut)


@pytest.mark.asyncio
async def test_capture_ares_error_leaves_done_future_untouched() -> None:
    """When the callback already finished the future, the captured
    AresError must be discarded; reaching the body of the context
    manager would call set_exception() on a done future and raise
    InvalidStateError, so passing through cleanly is the assertion."""
    async with aiodns.DNSResolver() as resolver:
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        fut.set_result(None)
        with resolver._capture_ares_error(fut):
            raise pycares.AresError(
                aiodns.error.ARES_EBADNAME, 'Misformatted domain name'
            )


@pytest.mark.asyncio
async def test_concurrent_queries_out_of_order() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            # A -> B -> C 提交
            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'A')
            future_c = resolver.query_dns('c.example', 'A')

            assert len(callbacks) == 3
            assert not future_a.done()
            assert not future_b.done()
            assert not future_c.done()

            result_a = Mock(name='result_a')
            result_b = Mock(name='result_b')
            result_c = Mock(name='result_c')

            # C 最先完成
            callbacks['c.example'](result_c, None)
            await asyncio.sleep(0)

            assert future_c.done()
            assert not future_a.done()
            assert not future_b.done()

            # 接著 A、B 完成
            callbacks['a.example'](result_a, None)
            callbacks['b.example'](result_b, None)

            results = await asyncio.gather(future_a, future_b, future_c)

            assert results[0] is result_a
            assert results[1] is result_b
            assert results[2] is result_c

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_concurrent_queries_mixed_results() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'A')
            future_c = resolver.query_dns('c.example', 'A')

            # All queries should initially remain pending
            assert len(callbacks) == 3
            assert not future_a.done()
            assert not future_b.done()
            assert not future_c.done()

            result_a = Mock(name='result_a')
            result_c = Mock(name='result_c')

            callbacks['c.example'](result_c, None)
            await asyncio.sleep(0)

            assert future_c.done()
            assert not future_a.done()
            assert not future_b.done()

            # Callback B: DNS error
            callbacks['b.example'](None, aiodns.error.ARES_ENOTFOUND)
            await asyncio.sleep(0)

            assert future_b.done()
            error = future_b.exception()
            assert isinstance(error, aiodns.error.DNSError)
            assert error.args[0] == aiodns.error.ARES_ENOTFOUND

            assert not future_a.done()
            assert future_c.done()
            assert not future_c.cancelled()

            # Callback A: success
            callbacks['a.example'](result_a, None)

            # Collect both successful results and exceptions
            results = await asyncio.gather(
                future_a, future_b, future_c, return_exceptions=True
            )

            assert results[0] is result_a
            assert isinstance(results[1], aiodns.error.DNSError)
            assert results[1].args[0] == aiodns.error.ARES_ENOTFOUND
            assert results[2] is result_c

            assert all(fut.done() for fut in (future_a, future_b, future_c))

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_concurrent_queries_mixed_types() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}
    query_types = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback
        query_types[host] = qtype

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            # Submit queries with different DNS record types
            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'AAAA')
            future_c = resolver.query_dns('c.example', 'TXT')

            # Verify all three queries are pending
            assert len(callbacks) == 3
            assert not future_a.done()
            assert not future_b.done()
            assert not future_c.done()

            # Verify query type mapping
            assert query_types['a.example'] == pycares.QUERY_TYPE_A
            assert query_types['b.example'] == pycares.QUERY_TYPE_AAAA
            assert query_types['c.example'] == pycares.QUERY_TYPE_TXT

            # Simulated results for different record types
            result_a = Mock(name='result_a')
            result_b = Mock(name='result_aaaa')
            result_c = Mock(name='result_txt')

            # Complete callbacks out of order: C -> A -> B
            callbacks['c.example'](result_c, None)
            await asyncio.sleep(0)

            assert future_c.done()
            assert not future_a.done()
            assert not future_b.done()

            callbacks['a.example'](result_a, None)
            await asyncio.sleep(0)

            assert future_a.done()
            assert not future_b.done()

            callbacks['b.example'](result_b, None)

            # Collect results in original submission order
            results = await asyncio.gather(future_a, future_b, future_c)

            assert results[0] is result_a
            assert results[1] is result_b
            assert results[2] is result_c

    finally:
        await resolver.close()


##11/27 added
@pytest.mark.asyncio
async def test_concurrent_queries_error_details() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks: dict[str, Callable[..., None]] = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'A')
            future_c = resolver.query_dns('c.example', 'A')

            assert not future_a.done()
            assert not future_b.done()
            assert not future_c.done()

            result_a = Mock(name='result_a')
            result_c = Mock(name='result_c')

            error_code = aiodns.error.ARES_ENOTFOUND
            expected_message = pycares.errno.strerror(error_code)

            # Complete queries in a different order.
            callbacks['c.example'](result_c, None)
            callbacks['b.example'](None, error_code)
            callbacks['a.example'](result_a, None)

            await asyncio.sleep(0)

            results = await asyncio.gather(
                future_a,
                future_b,
                future_c,
                return_exceptions=True,
            )

            assert results[0] is result_a
            assert results[2] is result_c

            dns_error = results[1]
            assert isinstance(dns_error, aiodns.error.DNSError)

            # Verify the complete DNS error information.
            assert dns_error.args == (
                error_code,
                expected_message,
            )

            assert all(
                future.done() for future in (future_a, future_b, future_c)
            )

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_concurrent_queries_mixed_classes() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks: dict[str, Callable[..., None]] = {}
    query_params: dict[str, tuple[int, int | None]] = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback
        query_params[host] = (qtype, kwargs.get('query_class'))

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query_dns('a.example', 'A', 'IN')
            future_b = resolver.query_dns('b.example', 'TXT', 'CHAOS')

            # Both queries should remain pending.
            assert not future_a.done()
            assert not future_b.done()

            # Verify that each query preserves its own type and class.
            assert query_params['a.example'] == (
                pycares.QUERY_TYPE_A,
                pycares.QUERY_CLASS_IN,
            )
            assert query_params['b.example'] == (
                pycares.QUERY_TYPE_TXT,
                pycares.QUERY_CLASS_CHAOS,
            )

            result_a = Mock(name='result_a')
            result_b = Mock(name='result_b')

            # Complete queries in reverse order.
            callbacks['b.example'](result_b, None)
            callbacks['a.example'](result_a, None)

            await asyncio.sleep(0)

            results = await asyncio.gather(future_a, future_b)

            # Verify Future-Result association.
            assert results[0] is result_a
            assert results[1] is result_b

    finally:
        await resolver.close()


##11/30 added for get_future_callback() enhancement
@pytest.mark.asyncio
async def test_concurrent_queries_future_callback_binding() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    try:
        resolver._event_thread = False

        future: asyncio.Future[Any]
        callback: Callable[..., None]

        future, callback = resolver._get_future_callback()

        result = Mock(name='dns_result')

        # Simulate a successful DNS callback.
        callback(result, None)

        # Verify that the callback completes its associated Future.
        assert future.done()
        assert future.result() is result

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_concurrent_queries_event_thread_scheduling() -> None:
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    try:
        # Exercise the event-thread callback path.
        resolver._event_thread = True

        # Create two independent Future-Callback pairs.
        future_a: asyncio.Future[Any]
        future_b: asyncio.Future[Any]
        callback_a: Callable[..., None]
        callback_b: Callable[..., None]

        future_a, callback_a = resolver._get_future_callback()
        future_b, callback_b = resolver._get_future_callback()

        result_a = Mock(name='result_a')
        result_b = Mock(name='result_b')

        assert future_a is not future_b
        assert not future_a.done()
        assert not future_b.done()

        # Schedule callbacks in reverse order.
        callback_b(result_b, None)
        callback_a(result_a, None)

        # Callbacks should be scheduled, not executed immediately.
        assert not future_a.done()
        assert not future_b.done()

        # Allow the event loop to execute scheduled callbacks.
        await asyncio.sleep(0)

        # Verify both futures completed with their own results.
        assert future_a.done()
        assert future_b.done()
        assert future_a.result() is result_a
        assert future_b.result() is result_b

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_resolver_cancel_pending_queries() -> None:
    """resolver.cancel() fails every pending query with ARES_ECANCELLED.

    Unlike test_query_cancel this does not depend on the network, and it
    also checks that the resolver can still be used after cancel().
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    def fake_cancel() -> None:
        # Like c-ares: every pending query gets ARES_ECANCELLED
        pending = list(callbacks.values())
        callbacks.clear()
        for callback in pending:
            callback(None, aiodns.error.ARES_ECANCELLED)

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query
            channel.cancel.side_effect = fake_cancel

            futures = [
                resolver.query_dns(f'{name}.example', 'A')
                for name in ('a', 'b', 'c')
            ]

            resolver.cancel()
            channel.cancel.assert_called_once_with()

            results = await asyncio.gather(*futures, return_exceptions=True)
            for result in results:
                assert isinstance(result, aiodns.error.DNSError)
                assert result.args[0] == aiodns.error.ARES_ECANCELLED

            # The resolver still works after cancel()
            future_d = resolver.query_dns('d.example', 'A')
            result_d = Mock(name='result_d')
            callbacks['d.example'](result_d, None)
            assert await future_d is result_d

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_cancel_between_callback_scheduling_and_execution() -> None:
    """Cancellation wins over a callback that is scheduled but not run yet.

    In event thread mode pycares delivers the reply through
    loop.call_soon_threadsafe, so the future can be cancelled after the
    callback was scheduled and before the event loop runs it.
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)
    # The race only exists when callbacks are scheduled on the loop
    resolver._event_thread = True

    callbacks = {}
    loop_errors: list[dict[str, object]] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'A')

            # Both replies arrive, but the callbacks are only scheduled
            callbacks['a.example'](Mock(name='result_a'), None)
            callbacks['b.example'](None, aiodns.error.ARES_ENOTFOUND)
            assert not future_a.done()
            assert not future_b.done()

            # Cancel both futures before the event loop runs the callbacks
            assert future_a.cancel()
            assert future_b.cancel()
            await asyncio.sleep(0)

            assert future_a.cancelled()
            assert future_b.cancelled()
            # An InvalidStateError raised inside a scheduled callback is
            # only reported to the loop exception handler
            assert loop_errors == []

    finally:
        loop.set_exception_handler(None)
        await resolver.close()


@pytest.mark.asyncio
async def test_partial_future_cancellation() -> None:
    """Cancelling one pending query does not affect the others.

    The reply for the cancelled query arrives last and must be ignored.
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}
    loop_errors: list[dict[str, object]] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query_dns('a.example', 'A')
            future_b = resolver.query_dns('b.example', 'A')
            future_c = resolver.query_dns('c.example', 'A')

            # Cancel B while all three queries are pending
            assert future_b.cancel()
            assert not future_a.done()
            assert not future_c.done()

            result_a = Mock(name='result_a')
            result_b = Mock(name='result_b')
            result_c = Mock(name='result_c')

            # Replies arrive out of order: C -> A -> B (late)
            callbacks['c.example'](result_c, None)
            callbacks['a.example'](result_a, None)
            callbacks['b.example'](result_b, None)

            results = await asyncio.gather(
                future_a, future_b, future_c, return_exceptions=True
            )
            await asyncio.sleep(0)

            assert results[0] is result_a
            assert isinstance(results[1], asyncio.CancelledError)
            assert results[2] is result_c
            assert future_b.cancelled()
            assert loop_errors == []

    finally:
        loop.set_exception_handler(None)
        await resolver.close()


@pytest.mark.asyncio
async def test_sync_ares_error_after_scheduled_callback() -> None:
    """The same error arrives through the callback and as a raised error.

    In event thread mode the callback is only scheduled, so
    _capture_ares_error sets the exception first and the scheduled
    callback must then leave the done future alone.
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)
    # The callback has to be scheduled for this ordering to happen
    resolver._event_thread = True

    loop_errors: list[dict[str, object]] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callback(None, aiodns.error.ARES_EBADNAME)
        raise pycares.AresError(
            aiodns.error.ARES_EBADNAME, 'Misformatted domain name'
        )

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future = resolver.query_dns('example test.com', 'A')
            # Already set by _capture_ares_error
            assert future.done()

            # Run the scheduled callback for the same error
            await asyncio.sleep(0)

            with pytest.raises(aiodns.error.DNSError) as exc_info:
                await future
            assert exc_info.value.args[0] == aiodns.error.ARES_EBADNAME
            assert loop_errors == []

    finally:
        loop.set_exception_handler(None)
        await resolver.close()


@pytest.mark.asyncio
async def test_wait_for_timeout_then_late_reply() -> None:
    """asyncio.wait_for() cancels the future on timeout, not the query.

    The query stays pending in the channel and its late reply is ignored.
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)

    callbacks = {}
    loop_errors: list[dict[str, object]] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future = resolver.query_dns('slow.example', 'A')

            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(future, timeout=0.01)
            assert future.cancelled()
            # Cancelling the future does not cancel the query in c-ares
            channel.cancel.assert_not_called()

            # The reply arrives after the timeout
            callbacks['slow.example'](Mock(name='late_result'), None)
            await asyncio.sleep(0)

            assert future.cancelled()
            assert loop_errors == []

    finally:
        loop.set_exception_handler(None)
        await resolver.close()


@pytest.mark.asyncio
async def test_query_callback_error_details() -> None:
    """_query_callback keeps both the DNS error code and its message."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[Any] = asyncio.get_event_loop().create_future()

    resolver._query_callback(
        fut,
        pycares.QUERY_TYPE_A,
        cast(pycares.DNSResult, None),
        pycares.errno.ARES_ENOTFOUND,
    )

    error = fut.exception()
    assert isinstance(error, aiodns.error.DNSError)
    assert error.args == (
        pycares.errno.ARES_ENOTFOUND,
        pycares.errno.strerror(pycares.errno.ARES_ENOTFOUND),
    )

    resolver._closed = True


@pytest.mark.asyncio
async def test_gethostbyname_callback_error_details() -> None:
    """_gethostbyname_callback keeps both the DNS error code and its
    message."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    fut: asyncio.Future[AresHostResult] = (
        asyncio.get_event_loop().create_future()
    )

    resolver._gethostbyname_callback(
        fut, 'example.com', None, pycares.errno.ARES_ENOTFOUND
    )

    error = fut.exception()
    assert isinstance(error, aiodns.error.DNSError)
    assert error.args == (
        pycares.errno.ARES_ENOTFOUND,
        pycares.errno.strerror(pycares.errno.ARES_ENOTFOUND),
    )

    await resolver.close()


@pytest.mark.asyncio
async def test_gethostbyname_callback_uses_first_cname() -> None:
    """The canonical name comes from the first CNAME, otherwise the host."""
    resolver = aiodns.DNSResolver(timeout=5.0)
    loop = asyncio.get_event_loop()

    node = unittest.mock.MagicMock()
    node.addr = (b'192.0.2.1', 0)
    first = unittest.mock.MagicMock()
    first.name = 'first.example'
    second = unittest.mock.MagicMock()
    second.name = 'second.example'

    # Two CNAMEs: the first one is the canonical name
    with_cnames = unittest.mock.MagicMock(spec=pycares.AddrInfoResult)
    with_cnames.nodes = [node]
    with_cnames.cnames = [first, second]
    fut: asyncio.Future[AresHostResult] = loop.create_future()
    resolver._gethostbyname_callback(fut, 'alias.example', with_cnames, None)
    assert fut.result() == AresHostResult(
        name='first.example', aliases=[], addresses=['192.0.2.1']
    )

    # No CNAME: fall back to the queried host
    without_cnames = unittest.mock.MagicMock(spec=pycares.AddrInfoResult)
    without_cnames.nodes = [node]
    without_cnames.cnames = []
    fut2: asyncio.Future[AresHostResult] = loop.create_future()
    resolver._gethostbyname_callback(
        fut2, 'alias.example', without_cnames, None
    )
    assert fut2.result() == AresHostResult(
        name='alias.example', aliases=[], addresses=['192.0.2.1']
    )

    await resolver.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'event_thread', [True, False], ids=['event_thread', 'sock_state_cb']
)
async def test_query_future_callback_binding(event_thread: bool) -> None:
    """query() binds each callback to its own future and query type.

    Covers both paths of _get_query_future_callback(): the callback is
    scheduled with loop.call_soon_threadsafe (event thread mode) or
    called directly (sock_state_cb fallback mode).
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)
    resolver._event_thread = event_thread

    callbacks = {}

    def fake_query(
        host: str,
        qtype: int,
        *,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    record = Mock()
    record.type = pycares.QUERY_TYPE_A
    record.ttl = 300
    record.data.addr = '192.0.2.2'
    dns_result = Mock(spec=pycares.DNSResult)
    dns_result.answer = [record]

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.query.side_effect = fake_query

            future_a = resolver.query('a.example', 'A')
            future_b = resolver.query('b.example', 'A')

            # B succeeds first, then A fails
            callbacks['b.example'](dns_result, None)
            callbacks['a.example'](None, aiodns.error.ARES_ENOTFOUND)
            # Event thread mode only schedules the callbacks
            assert future_b.done() is not event_thread
            # Bounded wait: a broken binding must fail here, not hang
            await asyncio.sleep(0)

            assert future_b.done()
            assert future_b.result() == [
                AresQueryAResult(host='192.0.2.2', ttl=300)
            ]
            assert future_a.done()
            error = future_a.exception()
            assert isinstance(error, aiodns.error.DNSError)
            assert error.args[0] == aiodns.error.ARES_ENOTFOUND

    finally:
        await resolver.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'event_thread', [True, False], ids=['event_thread', 'sock_state_cb']
)
async def test_gethostbyname_future_callback_binding(
    event_thread: bool,
) -> None:
    """gethostbyname() binds each callback to its own future and host.

    Also checks the deprecation warning and that the address family is
    passed to the channel.
    """
    loop = asyncio.get_running_loop()
    resolver = aiodns.DNSResolver(loop=loop)
    resolver._event_thread = event_thread

    callbacks = {}

    def fake_getaddrinfo(
        host: str,
        port: int | None,
        *,
        family: socket.AddressFamily,
        callback: Callable[..., None],
        **kwargs: Any,
    ) -> None:
        callbacks[host] = callback

    node = Mock()
    node.addr = (b'2001:db8::1', 0)
    addrinfo = Mock(spec=pycares.AddrInfoResult)
    addrinfo.nodes = [node]
    addrinfo.cnames = []

    try:
        with patch.object(resolver, '_channel') as channel:
            channel.getaddrinfo.side_effect = fake_getaddrinfo

            with pytest.warns(
                DeprecationWarning,
                match=r'^gethostbyname\(\) is deprecated, '
                r'use getaddrinfo\(\) instead$',
            ) as record:
                future_a = resolver.gethostbyname('a.example', socket.AF_INET)
                future_b = resolver.gethostbyname('b.example', socket.AF_INET6)

            assert len(record) == 2
            channel.getaddrinfo.assert_any_call(
                'a.example',
                None,
                family=socket.AF_INET,
                callback=unittest.mock.ANY,
            )
            channel.getaddrinfo.assert_any_call(
                'b.example',
                None,
                family=socket.AF_INET6,
                callback=unittest.mock.ANY,
            )

            # B succeeds first, then A fails
            callbacks['b.example'](addrinfo, None)
            callbacks['a.example'](None, aiodns.error.ARES_ENOTFOUND)
            # Event thread mode only schedules the callbacks
            assert future_b.done() is not event_thread
            # Bounded wait: a broken binding must fail here, not hang
            await asyncio.sleep(0)

            assert future_b.done()
            assert future_b.result() == AresHostResult(
                name='b.example', aliases=[], addresses=['2001:db8::1']
            )
            assert future_a.done()
            error = future_a.exception()
            assert isinstance(error, aiodns.error.DNSError)
            assert error.args[0] == aiodns.error.ARES_ENOTFOUND

    finally:
        await resolver.close()


@pytest.mark.asyncio
async def test_gethostbyname_routes_sync_ares_error() -> None:
    """gethostbyname() routes a synchronous AresError to its future.

    Same check as test_wrapped_entry_points_route_sync_ares_error, which
    does not cover the deprecated gethostbyname() entry point.
    """
    async with aiodns.DNSResolver() as resolver:
        exc = pycares.AresError(
            aiodns.error.ARES_EBADNAME, 'Misformatted domain name'
        )
        with unittest.mock.patch.object(
            resolver._channel, 'getaddrinfo', side_effect=exc
        ):
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', DeprecationWarning)
                fut = resolver.gethostbyname('host', socket.AF_INET)
        await _assert_malformed_name_routes_through_future(fut)


if __name__ == '__main__':  # pragma: no cover
    unittest.main(verbosity=2)
