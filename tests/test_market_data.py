from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from quantlab.data import Bar, validate_bars
from quantlab.providers import AlphaVantageProvider, MarketDataError, TwelveDataProvider, download_daily_bars


class FakeHTTPClient:
    def __init__(self, payloads: dict[str, dict] | None = None) -> None:
        self.payloads = payloads or {}
        self.calls: list[tuple[str, str]] = []

    def get_json(self, url: str, timeout: float) -> dict:
        self.calls.append((url, "json"))
        if url in self.payloads:
            return self.payloads[url]
        raise MarketDataError(f"unexpected url: {url}")


class MarketDataProviderTests(unittest.TestCase):
    def test_twelve_data_caches_and_returns_bars(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            client = FakeHTTPClient({
                "https://api.twelvedata.com/time_series": {
                    "meta": {"symbol": "AAPL"},
                    "values": [
                        {"datetime": "2024-01-02", "open": "10", "high": "11", "low": "9.5", "close": "10.5", "volume": "1000"},
                        {"datetime": "2024-01-03", "open": "10.5", "high": "11.5", "low": "10", "close": "11", "volume": "1200"},
                    ],
                }
            })
            provider = TwelveDataProvider(api_key="test-key", cache_dir=Path(tmpdir), http_client=client)
            bars = provider.get_daily_bars(["AAPL"], adjusted=True)

            self.assertEqual(len(bars["AAPL"]), 2)
            self.assertIsInstance(bars["AAPL"][0], Bar)
            self.assertEqual(len(client.calls), 1)

            cached_again = provider.get_daily_bars(["AAPL"], adjusted=True)
            self.assertEqual(len(cached_again["AAPL"]), 2)
            self.assertEqual(len(client.calls), 1)

    def test_fallback_provider_is_used_when_primary_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            primary = Mock(side_effect=MarketDataError("rate limited"))
            fallback = AlphaVantageProvider(api_key="test-key", cache_dir=Path(tmpdir), http_client=FakeHTTPClient({
                "https://www.alphavantage.co/query": {
                    "Time Series (Daily)": {
                        "2024-01-02": {"1. open": "10", "2. high": "11", "3. low": "9.5", "4. close": "10.5", "5. volume": "1000"},
                        "2024-01-03": {"1. open": "10.5", "2. high": "11.5", "3. low": "10", "4. close": "11", "5. volume": "1200"},
                    }
                }
            }))
            result = download_daily_bars(
                symbols=["AAPL"],
                primary_provider=primary,
                fallback_provider=fallback,
                cache_dir=Path(tmpdir),
            )

            self.assertEqual(len(result["AAPL"]), 2)
            self.assertEqual(result["AAPL"][0].close, 10.5)

    def test_validation_rejects_duplicate_or_invalid_data(self) -> None:
        bars = [
            Bar.from_row({"datetime": "2024-01-02", "open": 10, "high": 11, "low": 9.5, "close": 10.5, "volume": 1000}),
            Bar.from_row({"datetime": "2024-01-02", "open": 10, "high": 11, "low": 9.5, "close": 10.5, "volume": 1000}),
        ]
        with self.assertRaises(ValueError):
            validate_bars(bars)


if __name__ == "__main__":
    unittest.main()
