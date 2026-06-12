"""Instrument classification service.

Classifies securities into allowed or prohibited categories based on
instrument type, market cap thresholds, underlying assets, and keywords.

Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 1.5
"""

import re
from typing import Optional

from src.models.instrument import (
    ClassificationResult,
    InstrumentInfo,
    ProhibitedType,
    SecurityCategory,
)

# Market cap thresholds for large-cap classification
US_LARGE_CAP_THRESHOLD_USD: float = 10_000_000_000  # $10 billion
UK_LARGE_CAP_THRESHOLD_GBP: float = 10_000_000_000  # £10 billion

# Keywords that indicate prohibited instrument types
_PROHIBITED_KEYWORDS: dict[ProhibitedType, list[str]] = {
    ProhibitedType.CRYPTOCURRENCY: [
        "crypto",
        "bitcoin",
        "ethereum",
        "blockchain",
        "defi",
        "nft",
        "altcoin",
        "dogecoin",
        "solana",
        "cardano",
        "ripple",
        "litecoin",
    ],
    ProhibitedType.LEVERAGE: [
        "leveraged",
        "2x",
        "3x",
        "-2x",
        "-3x",
        "ultra",
        "ultrapro",
    ],
    ProhibitedType.LEVERAGED_ETF: [
        "leveraged etf",
        "inverse etf",
        "2x etf",
        "3x etf",
        "daily bull",
        "daily bear",
    ],
    ProhibitedType.OPTIONS: [
        "option",
        "options",
        "call option",
        "put option",
        "warrant",
    ],
    ProhibitedType.CFD: [
        "cfd",
        "contract for difference",
        "spread bet",
        "spread betting",
    ],
    ProhibitedType.FUTURES: [
        "futures",
        "future contract",
        "commodity future",
    ],
    ProhibitedType.SHORT_SELLING: [
        "short",
        "inverse",
        "bear",
    ],
    ProhibitedType.MARGIN: [
        "margin",
        "margin trading",
    ],
}

# ETF tickers commonly known as broad market ETFs
_BROAD_MARKET_ETF_TICKERS: set[str] = {
    "VWRL.L",
    "VWRP.L",
    "VUSA.L",
    "VUAG.L",
    "VUKE.L",
    "VMID.L",
    "ISF.L",
    "SWDA.L",
    "IWDG.L",
    "VDEV.L",
    "VFEM.L",
    "VERX.L",
    "VJPN.L",
    "VAPX.L",
    "CSP1.L",
    "CSPX.L",
    "SPY",
    "VOO",
    "VTI",
    "QQQ",
    "IVV",
    "VEA",
    "VWO",
    "IEMG",
    "VT",
    "SCHB",
    "ITOT",
}

# Keywords that indicate broad market ETFs
_BROAD_MARKET_ETF_KEYWORDS: list[str] = [
    "s&p 500",
    "sp500",
    "ftse 100",
    "ftse 250",
    "ftse all",
    "msci world",
    "msci acwi",
    "total stock market",
    "total market",
    "all world",
    "global equity",
    "world index",
    "developed markets",
    "emerging markets",
    "nasdaq 100",
    "russell 2000",
]


class InstrumentClassifier:
    """Classifies securities into allowed or prohibited categories.

    Allowed categories:
    - BROAD_MARKET_ETF: Broad market index-tracking ETFs
    - LARGE_CAP_US: US stocks with market cap >= $10B USD
    - LARGE_CAP_UK: UK stocks with market cap >= £10B GBP
    - HIGH_QUALITY_GROWTH: High revenue growth + ROE stocks
    - DIVIDEND: Dividend-paying stocks
    - CASH: Cash or money market instruments

    Prohibited types:
    - MARGIN, LEVERAGE, OPTIONS, CFD, FUTURES, SHORT_SELLING,
      CRYPTOCURRENCY, PENNY_STOCK, ILLIQUID, LEVERAGED_ETF
    """

    def classify(self, instrument: InstrumentInfo) -> ClassificationResult:
        """Classify a security into an allowed or prohibited category.

        Args:
            instrument: Information about the instrument to classify.

        Returns:
            ClassificationResult with the category or prohibition reason.
        """
        # Step 1: Check for prohibited instrument types first
        prohibited_result = self._check_prohibited(instrument)
        if prohibited_result is not None:
            return prohibited_result

        # Step 2: Check for allowed categories
        allowed_result = self._check_allowed(instrument)
        if allowed_result is not None:
            return allowed_result

        # Step 3: Unclassifiable - treat as prohibited per Requirement 7.5
        return ClassificationResult(
            ticker=instrument.ticker,
            is_allowed=False,
            category=None,
            prohibited_type=None,
            reason=(
                f"Security '{instrument.ticker}' cannot be classified into any "
                f"permitted investment category. Only broad market ETFs, large-cap "
                f"stocks (US/UK), high-quality growth stocks, dividend stocks, and "
                f"cash are allowed."
            ),
        )

    def _check_prohibited(
        self, instrument: InstrumentInfo
    ) -> Optional[ClassificationResult]:
        """Check if instrument is a prohibited type.

        Detects prohibited instruments regardless of wrapper type
        (Requirement 7.4).
        """
        # Check explicit leveraged flag
        if instrument.is_leveraged:
            prohibited_type = (
                ProhibitedType.LEVERAGED_ETF
                if self._is_etf(instrument)
                else ProhibitedType.LEVERAGE
            )
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=False,
                prohibited_type=prohibited_type,
                reason=(
                    f"'{instrument.ticker}' is a {prohibited_type.value.lower().replace('_', ' ')} "
                    f"instrument, which is not permitted."
                ),
            )

        # Check instrument type directly
        if instrument.instrument_type:
            type_lower = instrument.instrument_type.lower()
            type_mapping: dict[str, ProhibitedType] = {
                "option": ProhibitedType.OPTIONS,
                "cfd": ProhibitedType.CFD,
                "future": ProhibitedType.FUTURES,
                "futures": ProhibitedType.FUTURES,
                "crypto": ProhibitedType.CRYPTOCURRENCY,
                "cryptocurrency": ProhibitedType.CRYPTOCURRENCY,
                "margin": ProhibitedType.MARGIN,
                "warrant": ProhibitedType.OPTIONS,
            }
            for key, prohibited_type in type_mapping.items():
                if key in type_lower:
                    return ClassificationResult(
                        ticker=instrument.ticker,
                        is_allowed=False,
                        prohibited_type=prohibited_type,
                        reason=(
                            f"'{instrument.ticker}' is classified as "
                            f"'{instrument.instrument_type}', which is a "
                            f"{prohibited_type.value.lower().replace('_', ' ')} "
                            f"instrument and is not permitted."
                        ),
                    )

        # Check underlying assets for prohibited types (Requirement 7.4)
        for underlying in instrument.underlying_assets:
            underlying_lower = underlying.lower()
            for prohibited_type, keywords in _PROHIBITED_KEYWORDS.items():
                for keyword in keywords:
                    if keyword in underlying_lower:
                        return ClassificationResult(
                            ticker=instrument.ticker,
                            is_allowed=False,
                            prohibited_type=prohibited_type,
                            reason=(
                                f"'{instrument.ticker}' has a prohibited underlying "
                                f"asset or strategy: '{underlying}' indicates "
                                f"{prohibited_type.value.lower().replace('_', ' ')}."
                            ),
                        )

        # Check name/description for prohibited keywords
        searchable_text = self._get_searchable_text(instrument)
        if searchable_text:
            for prohibited_type, keywords in _PROHIBITED_KEYWORDS.items():
                for keyword in keywords:
                    if self._keyword_match(keyword, searchable_text):
                        # "short" and "bear" and "inverse" need extra care
                        # to avoid false positives
                        if keyword in ("short", "bear", "inverse"):
                            if not self._is_short_selling_indicator(
                                keyword, searchable_text
                            ):
                                continue
                        return ClassificationResult(
                            ticker=instrument.ticker,
                            is_allowed=False,
                            prohibited_type=prohibited_type,
                            reason=(
                                f"'{instrument.ticker}' contains prohibited "
                                f"keyword '{keyword}' indicating "
                                f"{prohibited_type.value.lower().replace('_', ' ')}."
                            ),
                        )

        # Check for penny stock (market cap < threshold and very low)
        if self._is_penny_stock(instrument):
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=False,
                prohibited_type=ProhibitedType.PENNY_STOCK,
                reason=(
                    f"'{instrument.ticker}' is classified as a penny stock "
                    f"due to very low market capitalisation."
                ),
            )

        return None

    def _check_allowed(
        self, instrument: InstrumentInfo
    ) -> Optional[ClassificationResult]:
        """Check if instrument falls into an allowed category."""
        # Check for cash
        if self._is_cash(instrument):
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.CASH,
                reason=f"'{instrument.ticker}' is classified as a cash instrument.",
            )

        # Check for broad market ETF
        if self._is_broad_market_etf(instrument):
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.BROAD_MARKET_ETF,
                reason=(
                    f"'{instrument.ticker}' is classified as a broad market ETF."
                ),
            )

        # Check for large-cap stocks (requires market cap data)
        large_cap_result = self._check_large_cap(instrument)
        if large_cap_result is not None:
            return large_cap_result

        # Check for high-quality growth
        if self._is_high_quality_growth(instrument):
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.HIGH_QUALITY_GROWTH,
                reason=(
                    f"'{instrument.ticker}' is classified as a high-quality "
                    f"growth stock."
                ),
            )

        # Check for dividend stock
        if self._is_dividend_stock(instrument):
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.DIVIDEND,
                reason=f"'{instrument.ticker}' is classified as a dividend stock.",
            )

        return None

    def _is_etf(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument is an ETF."""
        if instrument.instrument_type:
            return "etf" in instrument.instrument_type.lower()
        # Check name for ETF indicators
        if instrument.name:
            name_lower = instrument.name.lower()
            return any(
                kw in name_lower for kw in ["etf", "fund", "tracker", "ishares", "vanguard"]
            )
        return False

    def _is_cash(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument is a cash or money market instrument."""
        if instrument.ticker.upper() in ("CASH", "GBP", "USD", "EUR"):
            return True
        if instrument.instrument_type and "cash" in instrument.instrument_type.lower():
            return True
        if instrument.name:
            name_lower = instrument.name.lower()
            return any(
                kw in name_lower
                for kw in ["money market", "cash fund", "liquidity fund"]
            )
        return False

    def _is_broad_market_etf(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument is a broad market ETF."""
        # Check known tickers
        if instrument.ticker.upper() in _BROAD_MARKET_ETF_TICKERS:
            return True

        # Must be an ETF to qualify
        if not self._is_etf(instrument):
            return False

        # Check name/description for broad market keywords
        searchable_text = self._get_searchable_text(instrument)
        if searchable_text:
            for keyword in _BROAD_MARKET_ETF_KEYWORDS:
                if keyword in searchable_text:
                    return True

        return False

    def _check_large_cap(
        self, instrument: InstrumentInfo
    ) -> Optional[ClassificationResult]:
        """Check if instrument qualifies as large-cap US or UK."""
        if instrument.market_cap is None or instrument.market_cap_currency is None:
            return None

        currency = instrument.market_cap_currency.upper()

        # US large-cap: market cap >= $10B USD
        if currency == "USD" and instrument.market_cap >= US_LARGE_CAP_THRESHOLD_USD:
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.LARGE_CAP_US,
                reason=(
                    f"'{instrument.ticker}' is a US large-cap stock with market "
                    f"cap ${instrument.market_cap / 1e9:.1f}B USD "
                    f"(threshold: $10B)."
                ),
            )

        # UK large-cap: market cap >= £10B GBP
        if currency == "GBP" and instrument.market_cap >= UK_LARGE_CAP_THRESHOLD_GBP:
            return ClassificationResult(
                ticker=instrument.ticker,
                is_allowed=True,
                category=SecurityCategory.LARGE_CAP_UK,
                reason=(
                    f"'{instrument.ticker}' is a UK large-cap stock with market "
                    f"cap £{instrument.market_cap / 1e9:.1f}B GBP "
                    f"(threshold: £10B)."
                ),
            )

        return None

    def _is_high_quality_growth(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument qualifies as high-quality growth.

        A stock is high-quality growth if it has strong revenue growth
        and high return on equity.
        """
        if instrument.revenue_growth_3y is None or instrument.return_on_equity is None:
            return False

        # Revenue growth > 15% and ROE > 15%
        return (
            instrument.revenue_growth_3y > 0.15
            and instrument.return_on_equity > 0.15
        )

    def _is_dividend_stock(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument is a dividend stock.

        A stock is classified as a dividend stock if it has a meaningful
        dividend yield.
        """
        if instrument.dividend_yield is None:
            return False

        # Dividend yield > 2%
        return instrument.dividend_yield > 0.02

    def _is_penny_stock(self, instrument: InstrumentInfo) -> bool:
        """Check if instrument is a penny stock.

        Penny stocks have very low market cap (< $300M USD or £300M GBP).
        """
        if instrument.market_cap is None or instrument.market_cap_currency is None:
            return False

        currency = instrument.market_cap_currency.upper()
        penny_threshold = 300_000_000  # $300M / £300M

        if currency in ("USD", "GBP"):
            return instrument.market_cap < penny_threshold

        return False

    def _get_searchable_text(self, instrument: InstrumentInfo) -> str:
        """Get combined searchable text from instrument name and description."""
        parts: list[str] = []
        if instrument.name:
            parts.append(instrument.name.lower())
        if instrument.description:
            parts.append(instrument.description.lower())
        return " ".join(parts)

    def _keyword_match(self, keyword: str, text: str) -> bool:
        """Check if a keyword matches in the text.

        Uses word boundary matching for short keywords to avoid false
        positives (e.g., 'short' in 'shortage').
        """
        if len(keyword) <= 5:
            # Use word boundary for short keywords
            pattern = r"\b" + re.escape(keyword) + r"\b"
            return bool(re.search(pattern, text))
        return keyword in text

    def _is_short_selling_indicator(self, keyword: str, text: str) -> bool:
        """Check if short/bear/inverse keyword genuinely indicates short selling.

        Avoids false positives like 'short-term' or 'bearish outlook'.
        """
        if keyword == "short":
            # "short" alone is too ambiguous; look for stronger patterns
            short_patterns = [
                r"\bshort\s+sell",
                r"\bshort\s+position",
                r"\bshort\s+exposure",
                r"\bshort\b.*\betf\b",
                r"\binverse\b.*\bshort\b",
            ]
            return any(re.search(p, text) for p in short_patterns)
        elif keyword == "bear":
            bear_patterns = [
                r"\bbear\b.*\betf\b",
                r"\bbear\b.*\bfund\b",
                r"\bdaily\s+bear\b",
            ]
            return any(re.search(p, text) for p in bear_patterns)
        elif keyword == "inverse":
            inverse_patterns = [
                r"\binverse\b.*\betf\b",
                r"\binverse\b.*\bfund\b",
                r"\binverse\b.*\bindex\b",
            ]
            return any(re.search(p, text) for p in inverse_patterns)
        return True
