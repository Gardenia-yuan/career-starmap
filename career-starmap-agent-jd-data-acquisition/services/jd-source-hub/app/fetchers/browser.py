import asyncio

from app.adapters.base import FetchRequest, FetchResult
from app.domain.errors import AccessDeniedError, AuthenticationRequiredError, CaptchaDetectedError
from app.fetchers.base import Fetcher


class BrowserFetcher(Fetcher):
    def __init__(
        self, timeout_ms: int = 30_000, max_concurrency: int = 2, headless: bool = True
    ) -> None:
        self.timeout_ms, self.headless = timeout_ms, headless
        self._semaphore = asyncio.Semaphore(min(max_concurrency, 2))

    async def fetch(self, request: FetchRequest) -> FetchResult:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError("install the browser dependency group and Chromium") from exc
        async with self._semaphore, async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=self.headless)
            context = await browser.new_context(user_agent=request.headers.get("User-Agent"))
            page = await context.new_page()
            try:
                response = await page.goto(
                    request.url, wait_until="domcontentloaded", timeout=self.timeout_ms
                )
                selector = request.metadata.get("wait_for_selector")
                if selector:
                    await page.wait_for_selector(selector, timeout=self.timeout_ms)
                html = await page.content()
                lowered = html.lower()
                if any(token in lowered for token in ("captcha", "验证码", "人机验证")):
                    raise CaptchaDetectedError("captcha page detected")
                if any(token in lowered for token in ("sign in", "请登录", "登录后")):
                    raise AuthenticationRequiredError("login page detected")
                if any(token in lowered for token in ("access denied", "访问异常", "forbidden")):
                    raise AccessDeniedError("access denied page detected")
                return FetchResult(
                    target=request.url,
                    status_code=response.status if response else None,
                    content_type="text/html; charset=utf-8",
                    body=html.encode(),
                    final_url=page.url,
                    metadata={
                        **request.metadata,
                        "json_ld": await page.locator(
                            'script[type="application/ld+json"]'
                        ).all_text_contents(),
                    },
                )
            finally:
                await context.close()
                await browser.close()
