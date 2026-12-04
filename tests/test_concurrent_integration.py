import asyncio

import pycares
import pytest

import aiodns


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize('num_queries', [1, 2, 3, 10, 30])
async def test_concurrent_dns_queries_integration(
    num_queries: int,
) -> None:
    """Verify concurrent DNS queries using a real pycares channel."""
    resolver = aiodns.DNSResolver(timeout=5.0)

    hosts = [
        'example.com',
        'example.org',
        'example.net',
    ]

    futures = []

    try:
        # Submit all queries before awaiting their results.
        for i in range(num_queries):
            host = hosts[i % len(hosts)]
            future = resolver.query_dns(host, 'A')
            futures.append(future)

        # Verify that each query has an independent Future.
        assert len(futures) == num_queries
        assert len({id(f) for f in futures}) == num_queries

        # Wait for all queries with a bounded timeout.
        results = await asyncio.wait_for(
            asyncio.gather(*futures),
            timeout=20.0,
        )

        # Verify all queries completed successfully.
        assert len(results) == num_queries

        for result in results:
            assert isinstance(result, pycares.DNSResult)
            assert result.answer

        assert all(f.done() for f in futures)

    finally:
        # Cancel pending requests if the batch times out.
        for future in futures:
            if not future.done():
                future.cancel()

        await resolver.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_empty_concurrent_query_batch() -> None:
    futures: list[asyncio.Future[pycares.DNSResult]] = []

    results = await asyncio.gather(*futures)

    assert results == []
