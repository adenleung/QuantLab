from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .data import Bar, validate_bars


class MarketDataError(RuntimeError):
    """Raised when a market data provider cannot fulfill a request."""


class _JsonHttpClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout

    def get_json(self, url: str, timeout: float | None = None) -> dict[str, Any]:
        request = Request(url, headers={"User-Agent": "QuantLab/Phase2"})
        try:
            with urlopen(request, timeout=timeout or self.timeout) as response:
                payload = response.read().decode("utf-8")
        except HTTPError as exc:
            raise MarketDataError(f"HTTP {exc.code} for {url}") from exc
        except URLError as exc:
            raise MarketDataError(f"network error for {url}: {exc.reason}") from exc

        try:
            return json.loads(payload)
        except json.JSONDecodeError as exc:
            raise MarketDataError(f"invalid JSON from {url}") from exc


class MarketDataProvider(ABC):
    def __init__(self, api_key: str | None = None, cache_dir: str | Path | None = None, http_client: _JsonHttpClient | None = None, timeout: float = 10.0, retries: int = 2) -> None:
        self.api_key = api_key or ""
        self.timeout = timeout
        self.retries = retries
        self.cache_dir = Path(cache_dir or ".cache/market-data")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.http_client = http_client or _JsonHttpClient(timeout=timeout)

    @abstractmethod
    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        raise NotImplementedError

    def get_daily_bars(self, symbols: list[str] | tuple[str, ...] | str, adjusted: bool = False) -> dict[str, list[Bar]]:
        if isinstance(symbols, str):
            symbols = [symbols]
        results: dict[str, list[Bar]] = {}
        for symbol in symbols:
            results[symbol] = self._get_symbol_bars(symbol, adjusted=adjusted)
        return results

    def _get_symbol_bars(self, symbol: str, adjusted: bool) -> list[Bar]:
        cache_path = self.cache_dir / f"{symbol}.json"
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                bars = [Bar.from_row(entry) for entry in cached]
                validate_bars(bars)
                return bars
            except (ValueError, OSError, json.JSONDecodeError):
                cache_path.unlink(missing_ok=True)

        for attempt in range(self.retries + 1):
            try:
                payload = self._fetch_payload(symbol, adjusted=adjusted)
                bars = self._parse_payload(payload, symbol=symbol, adjusted=adjusted)
                validate_bars(bars)
                self._write_cache(cache_path, bars)
                return bars
            except MarketDataError as exc:
                if attempt == self.retries:
                    raise MarketDataError(f"{self.__class__.__name__} failed for {symbol}: {exc}") from exc
                time.sleep(0.5 * (attempt + 1))
            except ValueError as exc:
                raise MarketDataError(f"invalid data returned for {symbol}: {exc}") from exc

        raise MarketDataError(f"failed to load {symbol}")

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        raise NotImplementedError

    def _write_cache(self, cache_path: Path, bars: list[Bar]) -> None:
        rows = [bar.to_row() for bar in bars]
        cache_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")


class TwelveDataProvider(MarketDataProvider):
    def __init__(self, api_key: str | None = None, cache_dir: str | Path | None = None, http_client: _JsonHttpClient | None = None, timeout: float = 10.0, retries: int = 2) -> None:
        super().__init__(api_key=api_key, cache_dir=cache_dir, http_client=http_client, timeout=timeout, retries=retries)

    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        if not self.api_key:
            raise MarketDataError("TWELVEDATA_API_KEY is not configured")
        params = {
            "symbol": symbol,
            "interval": "1day",
            "apikey": self.api_key,
            "outputsize": 5000,
            "format": "json",
        }
        if isinstance(self.http_client, _JsonHttpClient):
            url = f"https://api.twelvedata.com/time_series?{urlencode(params)}"
        else:
            url = "https://api.twelvedata.com/time_series"
        return self.http_client.get_json(url, timeout=self.timeout)

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        values = payload.get("values", [])
        if not values:
            raise MarketDataError("no daily values returned")
        bars: list[Bar] = []
        for row in values:
            bars.append(Bar.from_row(self._coerce_row(row, adjusted=adjusted)))
        return bars

    def _coerce_row(self, row: dict[str, Any], adjusted: bool) -> dict[str, Any]:
        if adjusted and any(key in row for key in ("adjusted_open", "adjusted_close", "adjusted_high", "adjusted_low")):
            return {
                "datetime": row.get("datetime"),
                "open": row.get("adjusted_open", row.get("open")),
                "high": row.get("adjusted_high", row.get("high")),
                "low": row.get("adjusted_low", row.get("low")),
                "close": row.get("adjusted_close", row.get("close")),
                "volume": row.get("volume"),
            }
        return {
            "datetime": row.get("datetime"),
            "open": row.get("open"),
            "high": row.get("high"),
            "low": row.get("low"),
            "close": row.get("close"),
            "volume": row.get("volume"),
        }


class AlphaVantageProvider(MarketDataProvider):
    def __init__(self, api_key: str | None = None, cache_dir: str | Path | None = None, http_client: _JsonHttpClient | None = None, timeout: float = 10.0, retries: int = 2) -> None:
        super().__init__(api_key=api_key, cache_dir=cache_dir, http_client=http_client, timeout=timeout, retries=retries)

    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        if not self.api_key:
            raise MarketDataError("ALPHAVANTAGE_API_KEY is not configured")
        params = {
            "function": "TIME_SERIES_DAILY_ADJUSTED" if adjusted else "TIME_SERIES_DAILY",
            "symbol": symbol,
            "apikey": self.api_key,
            "outputsize": "compact",
        }
        if isinstance(self.http_client, _JsonHttpClient):
            url = f"https://www.alphavantage.co/query?{urlencode(params)}"
        else:
            url = "https://www.alphavantage.co/query"
        return self.http_client.get_json(url, timeout=self.timeout)

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        series_key = "Time Series (Daily Adjusted)" if adjusted else "Time Series (Daily)"
        values = payload.get(series_key, {})
        if not values:
            raise MarketDataError("no daily values returned")
        bars: list[Bar] = []
        for timestamp, entry in values.items():
            bars.append(Bar.from_row({
                "datetime": timestamp,
                "open": entry.get("1. open"),
                "high": entry.get("2. high"),
                "low": entry.get("3. low"),
                "close": entry.get("4. close"),
                "volume": entry.get("5. volume"),
            }))
        return bars


def download_daily_bars(
    symbols: list[str] | tuple[str, ...] | str,
    *,
    primary_provider: MarketDataProvider | None = None,
    fallback_provider: MarketDataProvider | None = None,
    cache_dir: str | Path | None = None,
    adjusted: bool = False,
) -> dict[str, list[Bar]]:
    if isinstance(symbols, str):
        symbols = [symbols]
    if primary_provider is None:
        primary_provider = _SyntheticDownloadProvider(cache_dir=cache_dir)
    try:
        result = primary_provider.get_daily_bars(symbols, adjusted=adjusted)
        if not isinstance(result, dict):
            raise MarketDataError("primary provider returned an invalid result")
        return result
    except (MarketDataError, TypeError, AttributeError) as exc:
        if fallback_provider is None:
            raise MarketDataError(f"market data download failed: {exc}") from exc
        return fallback_provider.get_daily_bars(symbols, adjusted=adjusted)


class FinazonProvider(MarketDataProvider):
    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        raise MarketDataError("Finazon provider is not implemented in this educational build")

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        raise MarketDataError("Finazon provider is not implemented in this educational build")


class AlpacaProvider(MarketDataProvider):
    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        raise MarketDataError("Alpaca provider is not implemented in this educational build")

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        raise MarketDataError("Alpaca provider is not implemented in this educational build")


class _SyntheticDownloadProvider(MarketDataProvider):
    def __init__(self, cache_dir: str | Path | None = None) -> None:
        super().__init__(cache_dir=cache_dir, http_client=None)

    def _fetch_payload(self, symbol: str, adjusted: bool) -> dict[str, Any]:
        raise MarketDataError("offline synthetic fallback only")

    def _parse_payload(self, payload: dict[str, Any], *, symbol: str, adjusted: bool) -> list[Bar]:
        raise MarketDataError("offline synthetic fallback only")

    def get_daily_bars(self, symbols: list[str] | tuple[str, ...] | str, adjusted: bool = False) -> dict[str, list[Bar]]:
        from .data import synthetic_bars

        if isinstance(symbols, str):
            symbols = [symbols]
        results: dict[str, list[Bar]] = {}
        for index, symbol in enumerate(symbols):
            bars = synthetic_bars(120 + index * 20, seed=7 + index)
            results[symbol] = bars
        return results
