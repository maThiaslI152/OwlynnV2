import pytest

from src.tools.web_tools import (
    SearchAttempt,
    _html_static_fallback_text,
    _structured_search_failure,
    detect_bot_block,
    fetch_webpage,
    unwrap_redirect_search_url,
    web_search,
)


def test_unwrap_ddg_redirect_url():
    u = "https://duckduckgo.com/l/?uddg=https%3A%2F%2Ftheaitrack.com%2Fa&rut=abc"
    assert unwrap_redirect_search_url(u) == "https://theaitrack.com/a"
    assert (
        unwrap_redirect_search_url("https://example.com/x") == "https://example.com/x"
    )


def test_html_static_fallback_text():
    html = (
        "<html><head><title>My Title</title>"
        '<meta name="description" content="Hello world"/>'
        '</head><body><div id="root"></div></body></html>'
    )
    fb = _html_static_fallback_text(html)
    assert "My Title" in fb
    assert "Hello world" in fb


def test_detect_bot_block_markers():
    html = "<html><body>One last step <script src='https://challenges.cloudflare.com'></script></body></html>"
    assert detect_bot_block(html) is True
    assert detect_bot_block("<html><body>Normal content</body></html>") is False


def test_structured_search_failure_format():
    out = _structured_search_failure(
        "deepseek r2",
        [
            SearchAttempt("tier1", "brave_api", "unavailable_key", "missing key"),
            SearchAttempt(
                "tier1",
                "curl_cffi",
                "blocked_by_captcha",
                "Cloudflare Turnstile challenge detected",
            ),
        ],
    )
    assert "[web_search] Unable to retrieve online results" in out
    assert "tier1 / brave_api" in out
    assert "tier1 / curl_cffi" in out


@pytest.mark.network
@pytest.mark.asyncio
async def test_web_search():
    # Invoke using tool.ainvoke
    results = await web_search.ainvoke(
        {"query": "python programming", "backend": "auto"}
    )
    assert "🔍" in results or "[web_search]" in results


@pytest.mark.skip(reason="Blocked by Google CAPTCHA/Bot detection")
@pytest.mark.network
@pytest.mark.asyncio
async def test_web_search_google():
    results = await web_search.ainvoke(
        {"query": "python programming", "backend": "google"}
    )
    assert "🔍" in results
    assert "Backend: google" in results


@pytest.mark.network
@pytest.mark.asyncio
async def test_fetch_webpage():
    results = await fetch_webpage.ainvoke({"url": "https://example.com"})
    assert "📄 Content from" in results
    assert "Example Domain" in results


@pytest.mark.asyncio
async def test_web_search_cache():
    from src.tools.web_retrieval import cache_search_hits, clear_web_search_cache

    await clear_web_search_cache()
    mock_hits = [
        {"title": "Test Result", "href": "https://example.com", "body": "Mock content"}
    ]
    await cache_search_hits("my test query", False, mock_hits)

    res = await web_search.ainvoke({"query": "my test query"})
    assert "via Cache (instant)" in res
    assert "Test Result" in res
    await clear_web_search_cache()


@pytest.mark.asyncio
async def test_rerank_skip_identical_query():
    from unittest.mock import AsyncMock, patch

    from src.tools.web_tools import _maybe_rerank_search_hits

    hits = [{"title": "A", "href": "https://a.com", "body": "B"}]
    with patch(
        "src.tools.web_retrieval.rerank_search_hits", new_callable=AsyncMock
    ) as mock_rerank:
        out = await _maybe_rerank_search_hits(
            "gdp of japan", hits, query="gdp of japan"
        )
        assert out == hits
        mock_rerank.assert_not_called()
