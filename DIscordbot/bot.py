import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import List, Optional, Set

import aiohttp
import discord
from dotenv import load_dotenv


load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("discord_ticker_bot")


TICKER_DOLLAR_PATTERN = re.compile(r"\$([A-Za-z]{1,5})\b")
TICKER_UPPER_PATTERN = re.compile(r"\b([A-Z]{1,5})\b")
COMPANY_PHRASE_PATTERN = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\b")
WORD_PATTERN = re.compile(r"[A-Za-z][A-Za-z.&-]*")
PLACEHOLDER_TOKEN_PATTERN = re.compile(r"\$\{[^{}]+\}")
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

COMMON_NON_TICKER_WORDS = {
    "A",
    "AN",
    "AND",
    "ARE",
    "AS",
    "AT",
    "BE",
    "BUY",
    "FOR",
    "FROM",
    "HOLD",
    "I",
    "IN",
    "IS",
    "IT",
    "OF",
    "ON",
    "OR",
    "SELL",
    "THE",
    "THIS",
    "TO",
    "WE",
    "WITH",
}

COMMON_NON_COMPANY_WORDS = COMMON_NON_TICKER_WORDS | {
    "ABOUT",
    "ANALYZE",
    "ANALYSIS",
    "CAN",
    "CHART",
    "CHECK",
    "COMPANY",
    "DO",
    "FOR",
    "GIVE",
    "INFO",
    "LOOK",
    "ME",
    "NAME",
    "NEED",
    "ON",
    "OUTLOOK",
    "PLEASE",
    "REQ",
    "REQUEST",
    "SHOW",
    "STOCK",
    "SYMBOL",
    "TELL",
    "TICKER",
    "VIEW",
    "WHAT",
}

SUPPORTED_QUOTE_TYPES = {"EQUITY", "ETF", "MUTUALFUND", "INDEX"}
INDIAN_SYMBOL_SUFFIXES = (".NS", ".BO")
INDIAN_EXCHANGE_HINTS = ("nse", "bse", "india", "bombay")


@dataclass
class ExtractionResult:
    tickers: List[str]
    company_names: List[str]


@dataclass
class ListedEntity:
    ticker: str
    company_name: str
    exchange: str
    source_query: str


@dataclass
class ValidationResult:
    listed_entities: List[ListedEntity]
    unmatched_tickers: List[str]
    unmatched_company_names: List[str]


class MarketLookup:
    def __init__(self, timeout_seconds: int = 8) -> None:
        self.timeout_seconds = timeout_seconds
        self._session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        timeout = aiohttp.ClientTimeout(total=self.timeout_seconds)
        headers = {"User-Agent": "Mozilla/5.0 DiscordTickerBot/1.0"}
        self._session = aiohttp.ClientSession(timeout=timeout, headers=headers)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    @staticmethod
    def _is_supported_listing(quote: dict) -> bool:
        quote_type = str(quote.get("quoteType", "")).upper()
        if quote_type not in SUPPORTED_QUOTE_TYPES:
            return False
        exchange = quote.get("exchange") or quote.get("exchDisp") or quote.get("fullExchangeName")
        return bool(exchange)

    @staticmethod
    def _is_indian_listing(quote: dict) -> bool:
        symbol = str(quote.get("symbol", "")).upper()
        if any(symbol.endswith(suffix) for suffix in INDIAN_SYMBOL_SUFFIXES):
            return True

        exchange = " ".join(
            [
                str(quote.get("exchange", "")),
                str(quote.get("exchDisp", "")),
                str(quote.get("fullExchangeName", "")),
            ]
        ).lower()
        return any(hint in exchange for hint in INDIAN_EXCHANGE_HINTS)

    @staticmethod
    def _score_ticker_quote(quote: dict, normalized_query: str) -> int:
        symbol = str(quote.get("symbol", "")).upper()
        score = 0

        if symbol in {f"{normalized_query}.NS", f"{normalized_query}.BO"}:
            score += 300
        if symbol == normalized_query:
            score += 250
        if symbol.startswith(f"{normalized_query}."):
            score += 100
        if MarketLookup._is_indian_listing(quote):
            score += 30

        return score

    @staticmethod
    def _score_company_quote(quote: dict, normalized_query: str) -> int:
        symbol = str(quote.get("symbol", "")).upper()
        short_name = str(quote.get("shortname", "") or "")
        long_name = str(quote.get("longname", "") or "")
        combined_name = f"{short_name} {long_name}".upper()

        score = 0
        if normalized_query and symbol == normalized_query:
            score += 200
        if normalized_query and symbol in {f"{normalized_query}.NS", f"{normalized_query}.BO"}:
            score += 260
        if normalized_query and normalized_query in combined_name:
            score += 120
        if normalized_query and symbol.startswith(normalized_query):
            score += 80
        if MarketLookup._is_indian_listing(quote):
            score += 40

        return score

    @staticmethod
    def _to_listed_entity(quote: dict, source_query: str) -> ListedEntity:
        return ListedEntity(
            ticker=str(quote.get("symbol", "")).upper(),
            company_name=str(quote.get("shortname") or quote.get("longname") or quote.get("symbol") or ""),
            exchange=str(quote.get("exchDisp") or quote.get("fullExchangeName") or quote.get("exchange") or ""),
            source_query=source_query,
        )

    async def _search_quotes(self, query: str) -> List[dict]:
        if not self._session:
            raise RuntimeError("Market lookup session is not initialized.")

        url = "https://query2.finance.yahoo.com/v1/finance/search"
        params = {"q": query, "quotesCount": 10, "newsCount": 0}
        async with self._session.get(url, params=params) as response:
            response.raise_for_status()
            data = await response.json(content_type=None)
            quotes = data.get("quotes", [])
            if isinstance(quotes, list):
                return quotes
            return []

    async def find_by_ticker(self, ticker: str) -> Optional[ListedEntity]:
        normalized = ticker.strip().upper()
        if not normalized:
            return None

        quotes = await self._search_quotes(normalized)
        candidates = [quote for quote in quotes if self._is_supported_listing(quote)]
        if not candidates:
            return None

        best_quote = max(candidates, key=lambda quote: self._score_ticker_quote(quote, normalized))
        if self._score_ticker_quote(best_quote, normalized) <= 0:
            return None
        return self._to_listed_entity(best_quote, normalized)

    async def find_by_company_name(self, query: str) -> Optional[ListedEntity]:
        normalized = query.strip()
        if not normalized:
            return None

        quotes = await self._search_quotes(normalized)
        candidates = [quote for quote in quotes if self._is_supported_listing(quote)]
        if not candidates:
            return None

        normalized_upper = normalized.upper()
        best_quote = max(candidates, key=lambda quote: self._score_company_quote(quote, normalized_upper))
        if self._score_company_quote(best_quote, normalized_upper) <= 0:
            return None
        return self._to_listed_entity(best_quote, normalized)


class N8nNotifier:
    def __init__(
        self,
        webhook_url: str,
        api_key: str = "",
        timeout_seconds: int = 10,
        auth_bearer_token: str = "",
        x_source: str = "",
        workflow_id: str = "",
        request_mode: str = "json",
        workflow_payload_field: str = "",
    ) -> None:
        self.webhook_url = webhook_url
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.auth_bearer_token = auth_bearer_token
        self.x_source = x_source
        self.workflow_id = workflow_id
        self.request_mode = request_mode.strip().lower() if request_mode else "json"
        self.workflow_payload_field = workflow_payload_field.strip()
        self._session: aiohttp.ClientSession | None = None

    async def start(self) -> None:
        timeout = aiohttp.ClientTimeout(total=self.timeout_seconds)
        self._session = aiohttp.ClientSession(timeout=timeout)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def notify(self, payload: dict) -> None:
        if not self._session:
            raise RuntimeError("HTTP session is not initialized.")

        is_stream_endpoint = "/execute/stream" in self.webhook_url

        if self.request_mode == "multipart":
            headers: dict[str, str] = {}
            if self.auth_bearer_token:
                headers["Authorization"] = f"Bearer {self.auth_bearer_token}"
            if self.x_source:
                headers["x-source"] = self.x_source
            if self.api_key:
                headers["x-api-key"] = self.api_key

            form_data = aiohttp.FormData()
            if self.workflow_id:
                form_data.add_field("workflowId", self.workflow_id)

            workflow_inputs = payload.get("workflow_inputs", {})
            if isinstance(workflow_inputs, dict):
                for key, value in workflow_inputs.items():
                    field_name = f"inputs[{key}]"
                    if isinstance(value, (dict, list)):
                        form_data.add_field(field_name, json.dumps(value), content_type="application/json")
                    elif value is None:
                        form_data.add_field(field_name, "")
                    else:
                        form_data.add_field(field_name, str(value))

            if self.workflow_payload_field:
                form_data.add_field(self.workflow_payload_field, json.dumps(payload), content_type="application/json")

            async with self._session.post(self.webhook_url, data=form_data, headers=headers) as response:
                if response.status >= 400:
                    response_text = await response.text()
                    raise RuntimeError(
                        f"workflow webhook failed with status {response.status}: {response_text[:500]}"
                    )
                if is_stream_endpoint:
                    # Streaming endpoints may keep the connection open; status code is enough for trigger acknowledgment.
                    return
            return

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key

        async with self._session.post(self.webhook_url, data=json.dumps(payload), headers=headers) as response:
            response_text = await response.text()
            if response.status >= 400:
                raise RuntimeError(
                    f"workflow webhook failed with status {response.status}: {response_text[:500]}"
                )


class StockRequestBot(discord.Client):
    def __init__(
        self,
        notifier: Optional[N8nNotifier],
        market_lookup: MarketLookup,
        watch_channel_name: str,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.notifier = notifier
        self.market_lookup = market_lookup
        self.watch_channel_name = self._normalize_channel_name(watch_channel_name)

    @staticmethod
    def _normalize_channel_name(name: str) -> str:
        return name.strip().lower().replace("_", "-").replace(" ", "-")

    def _should_process_channel(self, channel_name: str) -> bool:
        return self._normalize_channel_name(channel_name) == self.watch_channel_name

    async def _safe_reply(self, message: discord.Message, text: str) -> None:
        try:
            await message.reply(text, mention_author=False)
        except discord.Forbidden:
            logger.error(
                "Cannot send reply in channel=%s (missing Send Messages/Read Message History permission)",
                getattr(message.channel, "name", "unknown"),
            )
        except Exception as exc:
            logger.exception("Unexpected reply failure for message %s: %s", message.id, exc)

    async def _safe_react(self, message: discord.Message, emoji: str) -> None:
        try:
            await message.add_reaction(emoji)
        except discord.Forbidden:
            logger.warning(
                "Cannot add reaction in channel=%s (missing Add Reactions permission)",
                getattr(message.channel, "name", "unknown"),
            )
        except Exception as exc:
            logger.exception("Unexpected reaction failure for message %s: %s", message.id, exc)

    def _extract_entities(self, content: str) -> ExtractionResult:
        tickers: Set[str] = set()
        company_names: Set[str] = set()

        for match in TICKER_DOLLAR_PATTERN.findall(content):
            ticker = match.upper()
            if ticker not in COMMON_NON_TICKER_WORDS:
                tickers.add(ticker)

        # Fallback for bare uppercase tickers like TSLA, AAPL.
        for token in TICKER_UPPER_PATTERN.findall(content):
            if token in COMMON_NON_TICKER_WORDS:
                continue
            if 1 <= len(token) <= 5:
                tickers.add(token)

        # Support lowercase ticker inputs like "aapl" or "msft".
        for token in WORD_PATTERN.findall(content):
            if not token.isalpha() or not token.islower():
                continue
            uppercase = token.upper()
            if uppercase in COMMON_NON_TICKER_WORDS or uppercase in COMMON_NON_COMPANY_WORDS:
                continue
            if 1 <= len(token) <= 5:
                tickers.add(uppercase)

        # Capture likely company phrases like "Apple" or "Microsoft Corp".
        for phrase in COMPANY_PHRASE_PATTERN.findall(content):
            cleaned = phrase.strip()
            if len(cleaned) >= 3 and cleaned.lower() not in {"request ticker"}:
                company_names.add(cleaned)

        return ExtractionResult(tickers=sorted(tickers), company_names=sorted(company_names))

    def _extract_company_query_fallback(self, content: str) -> str:
        tokens = WORD_PATTERN.findall(content)
        cleaned_tokens: List[str] = []
        for token in tokens:
            uppercase = token.upper()
            if uppercase in COMMON_NON_COMPANY_WORDS:
                continue
            if uppercase in COMMON_NON_TICKER_WORDS:
                continue
            if token.isupper() and 1 <= len(token) <= 5:
                # Likely a ticker token; keep ticker matching separate.
                continue
            cleaned_tokens.append(token)

        if not cleaned_tokens:
            return ""
        return " ".join(cleaned_tokens[:5])

    def _extract_placeholder_company_identifier(self, content: str) -> str:
        tokens = PLACEHOLDER_TOKEN_PATTERN.findall(content)
        if not tokens:
            return ""

        # Only accept messages that contain placeholder tokens and commas/spaces.
        remainder = PLACEHOLDER_TOKEN_PATTERN.sub("", content)
        if remainder.replace(",", "").strip():
            return ""

        normalized_tokens: List[str] = []
        for token in tokens:
            inner = token[2:-1].strip()
            if not inner:
                return ""
            normalized_tokens.append("${" + inner + "}")

        return ",".join(normalized_tokens)

    def _extract_optional_email_address(self, content: str) -> Optional[str]:
        match = EMAIL_PATTERN.search(content)
        if not match:
            return None
        return match.group(0)

    async def _validate_listed_entities(self, content: str, extraction: ExtractionResult) -> ValidationResult:
        listed_by_ticker: dict[str, ListedEntity] = {}
        unmatched_tickers: Set[str] = set(extraction.tickers)

        for ticker in extraction.tickers:
            try:
                match = await self.market_lookup.find_by_ticker(ticker)
            except Exception as exc:
                logger.warning("Ticker validation failed for %s: %s", ticker, exc)
                continue
            if match:
                listed_by_ticker[match.ticker] = match
                unmatched_tickers.discard(ticker)

        company_queries: List[str] = list(extraction.company_names)
        fallback_query = self._extract_company_query_fallback(content)
        if fallback_query and fallback_query not in company_queries:
            company_queries.append(fallback_query)

        unmatched_company_names: Set[str] = set(company_queries)
        for company_name in company_queries:
            try:
                match = await self.market_lookup.find_by_company_name(company_name)
            except Exception as exc:
                logger.warning("Company validation failed for %s: %s", company_name, exc)
                continue
            if match:
                listed_by_ticker[match.ticker] = match
                unmatched_company_names.discard(company_name)

        return ValidationResult(
            listed_entities=sorted(listed_by_ticker.values(), key=lambda item: item.ticker),
            unmatched_tickers=sorted(unmatched_tickers),
            unmatched_company_names=sorted(unmatched_company_names),
        )

    @staticmethod
    def _build_response_message(validation: ValidationResult, workflow_status: str) -> str:
        listed_lines = [
            f"- {item.ticker} | {item.company_name} | {item.exchange}"
            for item in validation.listed_entities
        ]
        listed_text = "\n".join(listed_lines) if listed_lines else "None"

        unmatched_parts: List[str] = []
        if validation.unmatched_tickers:
            unmatched_parts.append("Tickers: " + ", ".join(validation.unmatched_tickers))
        if validation.unmatched_company_names:
            unmatched_parts.append("Company names: " + ", ".join(validation.unmatched_company_names))
        unmatched_text = " | ".join(unmatched_parts) if unmatched_parts else "None"

        return (
            "Ticker request received.\n"
            f"Listed matches:\n{listed_text}\n"
            f"Unmatched input: {unmatched_text}\n"
            f"Workflow: {workflow_status}"
        )

    async def on_ready(self) -> None:
        logger.info("Logged in as %s (%s)", self.user, self.user.id if self.user else "unknown")
        logger.info("Monitoring channel name: %s", self.watch_channel_name)

    async def on_message(self, message: discord.Message) -> None:
        try:
            if message.author.bot:
                return

            if not message.guild:
                return

            channel_name = getattr(message.channel, "name", "")
            if not channel_name or not self._should_process_channel(channel_name):
                return

            if not message.content.strip():
                logger.warning(
                    "Received empty message content in watched channel. Enable Message Content Intent in Discord Developer Portal."
                )
                await self._safe_reply(
                    message,
                    "I cannot read message text. Enable Message Content Intent for this bot in the Discord Developer Portal.",
                )
                return

            email_address = self._extract_optional_email_address(message.content)
            placeholder_company_identifier = self._extract_placeholder_company_identifier(message.content)
            if placeholder_company_identifier:
                extraction = ExtractionResult(tickers=[], company_names=[])
                validation = ValidationResult(
                    listed_entities=[],
                    unmatched_tickers=[],
                    unmatched_company_names=[],
                )

                payload = {
                    "event": "stock_ticker_request",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "guild_id": str(message.guild.id),
                    "guild_name": message.guild.name,
                    "channel_id": str(message.channel.id),
                    "channel_name": channel_name,
                    "message_id": str(message.id),
                    "author_id": str(message.author.id),
                    "author_name": str(message.author),
                    "content": message.content,
                    "workflow_inputs": {
                        "company_identifier": placeholder_company_identifier,
                        "email_address": email_address,
                        "message": message.content,
                        "channel_name": channel_name,
                        "author_name": str(message.author),
                        "author_id": str(message.author.id),
                        "guild_name": message.guild.name,
                    },
                    "entities": {
                        "input": asdict(extraction),
                        "validated": asdict(validation),
                    },
                }

                if not self.notifier:
                    logger.info(
                        "Parsed placeholder request without webhook message=%s channel=%s company_identifier=%s email=%s",
                        message.id,
                        channel_name,
                        placeholder_company_identifier,
                        email_address or "none",
                    )
                    await self._safe_reply(
                        message,
                        (
                            f"Placeholder request received: {placeholder_company_identifier}\n"
                            f"Email: {email_address or 'Not provided'}\n"
                            "Workflow: Webhook not configured"
                        ),
                    )
                    await self._safe_react(message, "👀")
                    return

                try:
                    await self.notifier.notify(payload)
                    logger.info(
                        "Forwarded placeholder request message=%s channel=%s company_identifier=%s email=%s",
                        message.id,
                        channel_name,
                        placeholder_company_identifier,
                        email_address or "none",
                    )
                    await self._safe_reply(
                        message,
                        (
                            f"Placeholder request received: {placeholder_company_identifier}\n"
                            f"Email: {email_address or 'Not provided'}\n"
                            "Workflow: Sent to workflow API"
                        ),
                    )
                    await self._safe_react(message, "✅")
                except Exception as exc:
                    logger.exception("Failed forwarding placeholder message %s: %s", message.id, exc)
                    await self._safe_reply(
                        message,
                        (
                            f"Placeholder request received: {placeholder_company_identifier}\n"
                            f"Email: {email_address or 'Not provided'}\n"
                            "Workflow: Failed to send to workflow API"
                        ),
                    )
                    await self._safe_react(message, "❌")
                return

            extraction = self._extract_entities(message.content)
            validation = await self._validate_listed_entities(message.content, extraction)

            if not validation.listed_entities:
                await self._safe_reply(
                    message,
                    "I could not find a stock-market listed company from that request. Try examples like AAPL or Oracle.",
                )
                await self._safe_react(message, "⚠️")
                return

            payload = {
                "event": "stock_ticker_request",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "guild_id": str(message.guild.id),
                "guild_name": message.guild.name,
                "channel_id": str(message.channel.id),
                "channel_name": channel_name,
                "message_id": str(message.id),
                "author_id": str(message.author.id),
                "author_name": str(message.author),
                "content": message.content,
                "workflow_inputs": {
                    "company_identifier": ", ".join([item.ticker for item in validation.listed_entities]),
                    "email_address": email_address,
                    "message": message.content,
                    "ticker_list": ", ".join([item.ticker for item in validation.listed_entities]),
                    "tickers": [item.ticker for item in validation.listed_entities],
                    "company_names": [item.company_name for item in validation.listed_entities],
                    "channel_name": channel_name,
                    "author_name": str(message.author),
                    "author_id": str(message.author.id),
                    "guild_name": message.guild.name,
                },
                "entities": {
                    "input": asdict(extraction),
                    "validated": asdict(validation),
                },
            }

            if not self.notifier:
                logger.info(
                    "Parsed request without webhook message=%s channel=%s tickers=%s companies=%s email=%s",
                    message.id,
                    channel_name,
                    [item.ticker for item in validation.listed_entities],
                    [item.company_name for item in validation.listed_entities],
                    email_address or "none",
                )
                await self._safe_reply(
                    message,
                    self._build_response_message(validation, "Webhook not configured"),
                )
                await self._safe_react(message, "👀")
                return

            try:
                await self.notifier.notify(payload)
                logger.info(
                    "Forwarded request message=%s channel=%s tickers=%s companies=%s email=%s",
                    message.id,
                    channel_name,
                    [item.ticker for item in validation.listed_entities],
                    [item.company_name for item in validation.listed_entities],
                    email_address or "none",
                )
                await self._safe_reply(
                    message,
                    self._build_response_message(validation, "Sent to workflow API"),
                )
                await self._safe_react(message, "✅")
            except Exception as exc:
                logger.exception("Failed forwarding message %s: %s", message.id, exc)
                await self._safe_reply(
                    message,
                    self._build_response_message(validation, "Failed to send to workflow API"),
                )
                await self._safe_react(message, "❌")
        except Exception as exc:
            logger.exception("Unhandled on_message failure for message %s: %s", message.id, exc)


async def main() -> None:
    discord_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    webhook_url = os.getenv("WORKFLOW_WEBHOOK_URL", "").strip() or os.getenv("N8N_WEBHOOK_URL", "").strip()
    watch_channel_name = os.getenv("WATCH_CHANNEL_NAME", "ticker-req").strip()
    webhook_api_key = os.getenv("WORKFLOW_API_KEY", "").strip() or os.getenv("N8N_API_KEY", "").strip()
    auth_bearer_token = os.getenv("WORKFLOW_AUTH_BEARER_TOKEN", "").strip()
    x_source = os.getenv("WORKFLOW_X_SOURCE", "").strip()
    workflow_id = os.getenv("WORKFLOW_ID", "").strip()
    request_mode = os.getenv("WORKFLOW_REQUEST_MODE", "json").strip().lower()
    workflow_payload_field = os.getenv("WORKFLOW_PAYLOAD_FIELD", "").strip()

    if not discord_token:
        raise RuntimeError("Missing DISCORD_BOT_TOKEN in environment variables.")

    notifier: Optional[N8nNotifier] = None
    market_lookup = MarketLookup(timeout_seconds=8)
    await market_lookup.start()

    if webhook_url:
        if request_mode == "multipart" and (not auth_bearer_token or not workflow_id):
            logger.warning(
                "Multipart workflow mode requires WORKFLOW_AUTH_BEARER_TOKEN and WORKFLOW_ID; forwarding disabled until set."
            )
        else:
            notifier = N8nNotifier(
                webhook_url=webhook_url,
                api_key=webhook_api_key,
                auth_bearer_token=auth_bearer_token,
                x_source=x_source,
                workflow_id=workflow_id,
                request_mode=request_mode,
                workflow_payload_field=workflow_payload_field,
            )
            await notifier.start()
    else:
        logger.warning("WORKFLOW_WEBHOOK_URL not set; bot will parse messages but not forward to workflow.")

    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    intents.messages = True

    bot = StockRequestBot(
        notifier=notifier,
        market_lookup=market_lookup,
        watch_channel_name=watch_channel_name,
        intents=intents,
    )

    try:
        await bot.start(discord_token)
    finally:
        if notifier:
            await notifier.close()
        await market_lookup.close()
        await bot.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
