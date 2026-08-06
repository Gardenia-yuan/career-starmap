import os

import pytest


@pytest.mark.live
def test_live_source_requires_explicit_enable():
    if os.getenv("RUN_LIVE_SOURCE_TESTS", "false").lower() != "true":
        pytest.skip("RUN_LIVE_SOURCE_TESTS is not enabled")
    url = os.getenv("LIVE_PUBLIC_API_URL") or os.getenv("LIVE_PUBLIC_HTML_LIST_URL")
    if not url:
        pytest.skip("no public live URL configured")


@pytest.mark.live
def test_live_boss_requires_explicit_enable():
    if os.getenv("RUN_LIVE_BOSS_TESTS", "false").lower() != "true":
        pytest.skip("RUN_LIVE_BOSS_TESTS is not enabled")
    pytest.skip("configure an authorized public BOSS target before live execution")
