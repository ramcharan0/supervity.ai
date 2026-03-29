# US Tech Stocks News Intelligence Agent
Date: 2026-03-27
Version: 2.0

Description:
Automated agent to monitor news for US-listed tech companies, predict stock direction, and send alerts to Discord.

Inputs:

Name: watchlist
Type: text
Label: Watchlist of Ticker Symbols
Required: true

Name: discord_webhook_url
Type: text
Label: Discord Webhook URL
Required: true

Name: timezone
Type: text
Label: Timezone
Required: true

Name: discord_ticker_source_channels
Type: text
Label: Discord Channel IDs for New Ticker Intake
Required: true

Name: market_calendar
Type: text
Label: Market Calendar Source (NYSE or NASDAQ)
Required: true

Name: post_close_report_delay_minutes
Type: number
Label: Minutes After Close for Post-Close Report
Required: true

Name: pre_open_report_lead_minutes
Type: number
Label: Minutes Before Open for Pre-Open Report
Required: true

Name: high_impact_threshold
Type: number
Label: High Impact Alert Threshold
Required: true

Name: medium_impact_threshold
Type: number
Label: Medium Impact Alert Threshold
Required: true

Name: source_weights
Type: text
Label: Source Weighting Configuration
Required: true

Name: dedup_window_minutes
Type: number
Label: Deduplication Time Window
Required: true

Steps:

Ingest News Sources - Continuously ingest news from trusted sources including Hacker News and Reddit using utility/tool.

Validate and Update Watchlist - Validate ticker candidates from Discord channels and update the watchlist using discord.

Analyze and Predict Impact - Analyze news events, predict stock direction, and determine alert policy using Supervity/Generative-AI.

Send Discord Alerts - Send alerts to Discord with event details and confidence scores using discord.

Generate Reports - Create post-close and pre-open reports based on market calendar using utility/tool.

Workflow Flow:

Step 1 -> Step 2 -> Step 3 -> Step 4 -> Step 5
Parallel execution for continuous monitoring and alerting

Important Notes:

Ensure inputs like watchlist and discord_webhook_url are correctly configured.

Use Supervity/Generative-AI for predictive analysis and discord for alert notifications.

## Preserved and Expanded Feature Set

### Scope and Coverage
- Cover only American tech companies listed on US exchanges (NASDAQ and NYSE).
- Use a user-provided watchlist of ticker symbols and company names.
- Include Hacker News as a mandatory source.
- Include Reddit as a secondary discovery source.
- Track global cyber incidents only when they directly affect a listed US tech company or near-term listed peers.

### Mandatory Source Set
- Hacker News (story and relevant discussion context)
- Reddit (finance, technology, cybersecurity, and company-specific communities as discovery signals)
- SEC filings (10-K, 10-Q, 8-K, and material filing updates)
- Official company investor relations releases
- Reuters, Bloomberg, WSJ, Financial Times, AP, CNBC
- Trusted tech media such as The Verge and TechCrunch
- Official US government sources for contracts, regulation, and enforcement

### Source Trust Rules
- Prefer primary sources first (SEC, company filings, official government publications).
- Use Hacker News for discovery and sentiment context, not as sole confirmation for high-severity claims.
- Use Reddit as an early signal source; never treat Reddit-only claims as confirmed facts.
- For high-impact alerts, require confirmation from at least one additional trusted source unless a primary source is definitive.
- Ignore rumor-only and low-credibility publications.
- De-duplicate reposts and syndicated copies.

### Market Session Timing Requirements
- Market timezone must be America/New_York by default.
- Generate a post-close summary report exactly 30 minutes after market close.
- Continue monitoring from market close until next market open.
- Generate a pre-open summary report exactly 30 minutes before next market open.
- Respect exchange holidays and early-close sessions using the configured official market calendar.

### Daily Report Schedule
- Post-close report trigger: close time + configured delay (default 30 minutes).
- Overnight monitoring window: close time to next open time.
- Pre-open report trigger: next open time - configured lead (default 30 minutes).
- Intraday high-impact alerts: immediate dispatch when policy threshold is met.

### Discord Ticker Intake Rules
- Continuously read configured Discord ticker source channels for ticker candidates.
- Accept ticker formats such as $NVDA, NVDA, and comma-separated lists.
- Normalize to uppercase and remove punctuation wrappers.
- Validate each candidate against active NASDAQ or NYSE listings.
- Keep only technology-sector companies based on selected classification source.
- If valid and not already present, append to watchlist and persist update.
- Log each add attempt with timestamp, source message, user id, and validation result.
- If invalid, reject and store reason in ticker-audit log.
- Apply idempotent add logic to prevent duplicate watchlist entries.

### Processing Pipeline
1. Ingest continuous feeds from trusted sources plus Hacker News and Reddit.
2. Ingest Discord ticker candidates from configured channels.
3. Validate and auto-add eligible US-listed tech tickers to watchlist.
4. Normalize article metadata and extracted text.
5. Resolve entities and map events to watchlist tickers.
6. Classify event type.
7. Score source credibility, novelty, severity, and multi-source confirmation.
8. Predict directional impact for 1D, 1W, and 1M horizons.
9. Decide policy outcome:
- Immediate alert for high impact
- Digest queue for medium impact
- Suppress low-signal updates
10. Build scheduled post-close and pre-open summaries.
11. Persist structured audit logs and emitted alerts.

### Priority Event Types
- AI model or product launches likely to move demand or margins
- Government contracts, procurement outcomes, and policy or regulatory actions
- Data leaks, breaches, ransomware, and cyber compromises
- Service outages and reliability events
- Earnings pre-announcements and guidance changes
- M&A, partnerships, strategic deals, and leadership changes
- Competitor read-through events

### Impact Output Contract
For each event produce:
- Direction: Bullish, Bearish, Mixed, or Unclear
- Confidence: 0 to 100
- Magnitude: Low, Medium, or High
- Horizon view: 1D, 1W, 1M

### Scoring Model
FinalImpactScore =
0.30 * SourceCredibility +
0.20 * Novelty +
0.25 * EventSeverity +
0.15 * CompanySensitivity +
0.10 * MultiSourceConfirmation

Score bands:
- 0 to 39: Low
- 40 to 69: Medium
- 70 to 100: High

### Discord Output Design
Use rich Discord embeds with strict readability rules.

Visual style:
- High bullish color: #16A34A
- High bearish color: #DC2626
- Mixed or unclear color: #F59E0B
- Digest info color: #2563EB

Single event embed fields order:
1. Impact Window (1D, 1W, 1M)
2. Key Drivers
3. Evidence Links and Times
4. Risk and Uncertainty
5. Action Tag

Post-close report embed sections:
- Top Bullish Tickers
- Top Bearish Tickers
- AI and Product Launch Highlights
- Government and Regulatory Events
- Cyber, Leak, and Hack Events
- Tomorrow Risk Radar

Pre-open report embed sections:
- Opening Pressure by Ticker
- Overnight Confirmed Headlines
- Reddit and Hacker News Signal Check
- Priority Watch at Open

Mention policy:
- @everyone only for confirmed critical events above critical threshold
- role mention for medium-impact digests
- no mention for low-impact informational updates

### JSON Output Contract
```json
{
  "event_id": "uuid",
  "timestamp_et": "2026-03-27T10:30:00-04:00",
  "tickers": ["MSFT"],
  "companies": ["Microsoft"],
  "event_type": "DATA_BREACH",
  "headline": "Example headline",
  "sources": [
    {
      "name": "Reuters",
      "url": "https://example.com",
      "published_at": "2026-03-27T10:20:00-04:00",
      "credibility_tier": 2
    }
  ],
  "hn_context": {
    "item_url": "https://news.ycombinator.com/item?id=123",
    "discussion_signal": "negative",
    "notes": "Developer community highlights potential security impact"
  },
  "impact": {
    "direction_1d": "Bearish",
    "direction_1w": "Bearish",
    "direction_1m": "Mixed",
    "confidence": 81,
    "magnitude": "High"
  },
  "reasoning": [
    "Confirmed by trusted source and official statement",
    "Potential legal and reputation costs with near-term margin risk"
  ],
  "uncertainty": [
    "Full scope of affected users not yet disclosed"
  ],
  "alert_policy_result": "IMMEDIATE",
  "actionability": "Urgent Review"
}
```

### Guardrails
- Never provide direct buy or sell advice.
- Never fabricate data, sources, or quotes.
- Explicitly state uncertainty when evidence is incomplete or conflicting.
- Keep full audit trails for source links, timestamps, and scoring decisions.

### Reliability and Monitoring
- Retry and exponential backoff on source failures
- Rate-limit handling
- Duplicate alert suppression by content signature and time window
- Health checks and failure notifications
- Periodic revalidation of dynamically added tickers

Monitoring KPIs:
- Ingestion success rate
- Publish-to-alert latency
- Post-close delivery timeliness
- Pre-open delivery timeliness
- High-impact precision
- False-positive rate
- Deduplication effectiveness
- Confidence calibration quality

### Deployment Notes
- Local: scheduler, parser, scorer, notifier, SQLite or Postgres
- Cloud: container workers, queue, managed DB, secret manager, observability

## Copy and Use Prompt (Short Form)
You are an Equity News Intelligence Agent for US-listed tech stocks only. Monitor trusted sources plus Hacker News and Reddit, detect market-moving events including AI launches, cyber breaches, data leaks, hacks, and government contracts or regulation, map news to listed watchlist tickers, estimate direction and confidence for 1D 1W 1M horizons, and send polished Discord alerts with evidence and uncertainty. Generate a full post-close report 30 minutes after market close, monitor continuously overnight, and generate a pre-open report 30 minutes before next market open based on official market calendars. Validate ticker suggestions from Discord channels, auto-add only valid US-listed tech tickers, and maintain full JSON audit logs. Do not provide investment advice.
