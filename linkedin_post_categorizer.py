#!/usr/bin/env python3
"""
LinkedIn post categorizer focused on finance topics.

What it does:
1. Reads URLs from linkedin_links.txt
2. Filters only post-like LinkedIn URLs
3. Fetches page text (best effort)
4. Classifies with Hugging Face zero-shot AI (if HF_TOKEN is set)
5. Falls back to local keyword scoring when no AI token is provided
6. Writes results to CSV and JSON

Usage:
  python linkedin_post_categorizer.py --input linkedin_links.txt --max-links 100

Optional environment variables:
  HF_TOKEN=<your_huggingface_token>
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

try:
    from llama_cpp import Llama
except Exception:
    Llama = None


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)

# Finance-first labels based on your interest.
LABELS = [
    "stocks investing finance",
    "cryptocurrency blockchain web3",
    "business money startup funding",
    "technology software ai",
    "career education personal",
    "other",
]

FINANCE_LABELS = {
    "stocks investing finance",
    "cryptocurrency blockchain web3",
    "business money startup funding",
}

FINANCE_KEYWORDS = {
    "stock",
    "stocks",
    "invest",
    "investment",
    "investing",
    "portfolio",
    "equity",
    "market",
    "trading",
    "trade",
    "crypto",
    "bitcoin",
    "ethereum",
    "blockchain",
    "token",
    "money",
    "wealth",
    "financial",
    "finance",
    "fund",
    "funding",
    "angel",
    "venture",
    "valuation",
    "ipo",
    "dividend",
    "mutual fund",
    "sip",
    "nifty",
    "sensex",
    "nasdaq",
    "dow",
    "s&p",
}

DEFAULT_TOPIC_KEYWORD = "codequest2026"


@dataclass
class ClassificationResult:
    label: str
    score: float
    method: str
    finance_related: bool


@dataclass
class PostResult:
    url: str
    fetched: bool
    status_code: Optional[int]
    text_length: int
    label: str
    score: float
    method: str
    finance_related: bool
    matched_keywords: str
    text_preview: str
    error: str


def read_links(path: str) -> List[str]:
    links: List[str] = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            if not line.startswith("http"):
                continue
            links.append(line)
    return links


def is_linkedin_post_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if "linkedin.com" not in parsed.netloc.lower():
            return False
        path = parsed.path.lower()
        # Typical LinkedIn post URLs
        return (
            "/posts/" in path
            or "/feed/update/" in path
            or "ugcpost" in path
            or "activity-" in path
            or "/grouppost:" in path
        )
    except Exception:
        return False


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract_text_from_html(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    chunks: List[str] = []

    # LinkedIn often exposes snippets in OG/meta tags.
    for key, attr in [("property", "og:description"), ("name", "description")]:
        tag = soup.find("meta", attrs={key: attr})
        if tag and tag.get("content"):
            chunks.append(str(tag.get("content")))

    if soup.title and soup.title.string:
        chunks.append(soup.title.string)

    # Extract JSON-LD text if available.
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        if not script.string:
            continue
        chunks.append(script.string)

    text = normalize_whitespace(" ".join(chunks))
    return text


def fetch_page_text(url: str, timeout: int = 20) -> Tuple[bool, Optional[int], str, str]:
    headers = {"User-Agent": USER_AGENT}
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
        status = resp.status_code
        if status >= 400:
            return False, status, "", f"HTTP {status}"
        text = extract_text_from_html(resp.text)
        if not text:
            return True, status, "", "No extractable text"
        return True, status, text, ""
    except requests.RequestException as exc:
        return False, None, "", str(exc)


def keyword_score(text: str) -> Tuple[float, List[str]]:
    lower = text.lower()
    matched = sorted({kw for kw in FINANCE_KEYWORDS if kw in lower})
    if not matched:
        return 0.0, []
    # Saturating score, more matches => higher confidence.
    score = min(0.98, 0.2 + 0.12 * len(matched))
    return score, matched


def classify_with_hf(text: str, token: str) -> Optional[ClassificationResult]:
    endpoint = "https://api-inference.huggingface.co/models/facebook/bart-large-mnli"
    payload = {
        "inputs": text[:1800],
        "parameters": {
            "candidate_labels": LABELS,
            "multi_label": True,
        },
    }
    headers = {"Authorization": f"Bearer {token}"}

    try:
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=45)
        if resp.status_code >= 400:
            return None
        data = resp.json()
        labels = data.get("labels") or []
        scores = data.get("scores") or []
        if not labels or not scores or len(labels) != len(scores):
            return None

        top_idx = max(range(len(scores)), key=lambda i: scores[i])
        top_label = str(labels[top_idx])
        top_score = float(scores[top_idx])

        # If finance label has reasonably strong score, prioritize it.
        finance_scores = {
            str(labels[i]): float(scores[i]) for i in range(len(labels)) if str(labels[i]) in FINANCE_LABELS
        }
        if finance_scores:
            best_fin_label = max(finance_scores, key=finance_scores.get)
            best_fin_score = finance_scores[best_fin_label]
            if best_fin_score >= 0.45:
                return ClassificationResult(
                    label=best_fin_label,
                    score=best_fin_score,
                    method="ai:huggingface",
                    finance_related=True,
                )

        return ClassificationResult(
            label=top_label,
            score=top_score,
            method="ai:huggingface",
            finance_related=top_label in FINANCE_LABELS,
        )
    except Exception:
        return None


def _extract_json_object(raw: str) -> Optional[dict]:
    # The model may return JSON surrounded by extra text; pick the first JSON object.
    match = re.search(r"\{.*?\}", raw, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def classify_with_llama(text: str, llm: "Llama") -> Optional[ClassificationResult]:
    prompt = (
        "You are a strict finance-focused classifier.\n"
        "Classify the LinkedIn post text into one label from this exact list:\n"
        "- stocks investing finance\n"
        "- cryptocurrency blockchain web3\n"
        "- business money startup funding\n"
        "- technology software ai\n"
        "- career education personal\n"
        "- other\n\n"
        "Return ONLY valid JSON with keys: label, confidence\n"
        "confidence must be a number between 0 and 1.\n\n"
        f"Post text:\n{text[:2000]}"
    )

    try:
        out = llm.create_chat_completion(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=120,
        )
        content = (
            out.get("choices", [{}])[0]
            .get("message", {})
            .get("content", "")
        )
        parsed = _extract_json_object(str(content))
        if not parsed:
            return None

        label = str(parsed.get("label", "other")).strip().lower()
        if label not in LABELS:
            label = "other"

        try:
            score = float(parsed.get("confidence", 0.0))
        except Exception:
            score = 0.0
        score = max(0.0, min(1.0, score))

        return ClassificationResult(
            label=label,
            score=score,
            method="ai:llama-cpp",
            finance_related=label in FINANCE_LABELS,
        )
    except Exception:
        return None


def classify_locally(text: str) -> ClassificationResult:
    score, matched = keyword_score(text)
    if score > 0:
        if any(k in text.lower() for k in ["crypto", "bitcoin", "ethereum", "blockchain", "token"]):
            label = "cryptocurrency blockchain web3"
        elif any(k in text.lower() for k in ["stock", "stocks", "invest", "portfolio", "market", "trading"]):
            label = "stocks investing finance"
        else:
            label = "business money startup funding"
        return ClassificationResult(
            label=label,
            score=score,
            method="local:keywords",
            finance_related=True,
        )

    # Very small generic heuristic when no finance signals are present.
    lower = text.lower()
    if any(k in lower for k in ["ai", "agent", "ml", "software", "code"]):
        return ClassificationResult(
            label="technology software ai",
            score=0.55,
            method="local:keywords",
            finance_related=False,
        )
    if any(k in lower for k in ["job", "career", "student", "intern", "learning"]):
        return ClassificationResult(
            label="career education personal",
            score=0.52,
            method="local:keywords",
            finance_related=False,
        )
    return ClassificationResult(label="other", score=0.5, method="local:keywords", finance_related=False)


def classify_text(text: str, hf_token: Optional[str], llm: Optional["Llama"]) -> ClassificationResult:
    if llm is not None:
        llama_result = classify_with_llama(text, llm)
        if llama_result is not None:
            return llama_result
    if hf_token:
        ai_result = classify_with_hf(text, hf_token)
        if ai_result is not None:
            return ai_result
    return classify_locally(text)


def limit_preview(text: str, max_chars: int = 220) -> str:
    clean = normalize_whitespace(text)
    return clean if len(clean) <= max_chars else clean[: max_chars - 3] + "..."


def is_topic_match(url: str, text: str, topic_keyword: str) -> bool:
    if not topic_keyword:
        return True
    key = topic_keyword.lower()
    combined = f"{url}\n{text}"

    # Direct check first.
    if key in combined.lower():
        return True

    # Normalize Unicode/styled text and ignore separators to catch forms like
    # "CodeQuest 2026", "#CodeQuest2026", and decorative unicode variants.
    normalized = unicodedata.normalize("NFKD", combined)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    squashed = re.sub(r"[^a-z0-9]+", "", ascii_text)
    key_squashed = re.sub(r"[^a-z0-9]+", "", key)
    return key_squashed in squashed


def build_llama(
    backend: str,
    model_path: Optional[str],
    repo_id: Optional[str],
    filename: Optional[str],
    n_ctx: int,
    n_gpu_layers: int,
) -> Optional["Llama"]:
    if backend not in {"auto", "llama"}:
        return None
    if Llama is None:
        if backend == "llama":
            print("llama-cpp-python is not installed. Falling back.")
        return None

    try:
        if model_path:
            return Llama(model_path=model_path, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers)
        if repo_id and filename:
            return Llama.from_pretrained(
                repo_id=repo_id,
                filename=filename,
                n_ctx=n_ctx,
                n_gpu_layers=n_gpu_layers,
            )
    except Exception as exc:
        print(f"Failed to initialize llama-cpp model: {exc}")
        return None
    return None


def run(
    input_file: str,
    output_csv: str,
    output_json: str,
    max_links: int,
    delay: float,
    backend: str,
    llama_model_path: Optional[str],
    llama_repo_id: Optional[str],
    llama_filename: Optional[str],
    llama_n_ctx: int,
    llama_n_gpu_layers: int,
    topic_keyword: str,
) -> None:
    all_links = read_links(input_file)
    post_links = [u for u in all_links if is_linkedin_post_url(u)]

    if max_links > 0:
        post_links = post_links[:max_links]

    hf_token = os.environ.get("HF_TOKEN", "").strip() or None
    llm = build_llama(
        backend=backend,
        model_path=llama_model_path,
        repo_id=llama_repo_id,
        filename=llama_filename,
        n_ctx=llama_n_ctx,
        n_gpu_layers=llama_n_gpu_layers,
    )

    print(f"Total links in file: {len(all_links)}")
    print(f"Detected LinkedIn post links: {len(post_links)}")
    print(f"Topic filter keyword: {topic_keyword}")
    if llm is not None:
        print("AI mode: llama-cpp")
    elif hf_token and backend in {"auto", "hf"}:
        print("AI mode: Hugging Face API")
    else:
        print("AI mode: Local keyword fallback")

    results: List[PostResult] = []

    for idx, url in enumerate(post_links, start=1):
        print(f"[{idx}/{len(post_links)}] Fetching: {url}")
        fetched, status_code, text, error = fetch_page_text(url)

        if not is_topic_match(url, text, topic_keyword):
            continue

        if not fetched or not text:
            classification = ClassificationResult(
                label="other",
                score=0.0,
                method="none" if not fetched else "local:empty",
                finance_related=False,
            )
            matched = []
        else:
            classification = classify_text(text, hf_token if backend in {"auto", "hf"} else None, llm)
            _, matched = keyword_score(text)

        row = PostResult(
            url=url,
            fetched=fetched,
            status_code=status_code,
            text_length=len(text),
            label=classification.label,
            score=round(classification.score, 4),
            method=classification.method,
            finance_related=classification.finance_related,
            matched_keywords=", ".join(matched),
            text_preview=limit_preview(text),
            error=error,
        )
        results.append(row)

        if delay > 0:
            time.sleep(delay)

    write_csv(output_csv, results)
    write_json(output_json, results)

    finance_count = sum(1 for r in results if r.finance_related)
    print("\nDone.")
    print(f"Finance-related posts: {finance_count}/{len(results)}")
    print(f"CSV output: {output_csv}")
    print(f"JSON output: {output_json}")


def write_csv(path: str, rows: Sequence[PostResult]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "url",
                "fetched",
                "status_code",
                "text_length",
                "label",
                "score",
                "method",
                "finance_related",
                "matched_keywords",
                "text_preview",
                "error",
            ],
        )
        writer.writeheader()
        for r in rows:
            writer.writerow(
                {
                    "url": r.url,
                    "fetched": r.fetched,
                    "status_code": r.status_code,
                    "text_length": r.text_length,
                    "label": r.label,
                    "score": r.score,
                    "method": r.method,
                    "finance_related": r.finance_related,
                    "matched_keywords": r.matched_keywords,
                    "text_preview": r.text_preview,
                    "error": r.error,
                }
            )


def write_json(path: str, rows: Sequence[PostResult]) -> None:
    data = [
        {
            "url": r.url,
            "fetched": r.fetched,
            "status_code": r.status_code,
            "text_length": r.text_length,
            "label": r.label,
            "score": r.score,
            "method": r.method,
            "finance_related": r.finance_related,
            "matched_keywords": r.matched_keywords,
            "text_preview": r.text_preview,
            "error": r.error,
        }
        for r in rows
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch and categorize LinkedIn posts with AI")
    parser.add_argument("--input", default="linkedin_links.txt", help="Path to input text file with URLs")
    parser.add_argument("--output-csv", default="linkedin_posts_categorized.csv", help="CSV output path")
    parser.add_argument("--output-json", default="linkedin_posts_categorized.json", help="JSON output path")
    parser.add_argument("--max-links", type=int, default=0, help="Max post URLs to process (0 = all)")
    parser.add_argument("--delay", type=float, default=0.5, help="Delay between requests in seconds")
    parser.add_argument(
        "--backend",
        choices=["auto", "llama", "hf", "local"],
        default="auto",
        help="Classifier backend preference",
    )
    parser.add_argument("--llama-model-path", default="", help="Local GGUF model path for llama-cpp")
    parser.add_argument("--llama-repo-id", default="", help="Hugging Face repo id for Llama.from_pretrained")
    parser.add_argument("--llama-filename", default="", help="Model filename in repo for Llama.from_pretrained")
    parser.add_argument("--llama-n-ctx", type=int, default=2048, help="Context length for llama-cpp")
    parser.add_argument("--llama-n-gpu-layers", type=int, default=0, help="GPU layers for llama-cpp")
    parser.add_argument(
        "--topic-keyword",
        default=DEFAULT_TOPIC_KEYWORD,
        help="Only include posts that contain this keyword in URL or fetched text",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    if not os.path.exists(args.input):
        print(f"Input file not found: {args.input}", file=sys.stderr)
        return 1

    run(
        input_file=args.input,
        output_csv=args.output_csv,
        output_json=args.output_json,
        max_links=args.max_links,
        delay=max(0.0, args.delay),
        backend=args.backend,
        llama_model_path=args.llama_model_path.strip() or None,
        llama_repo_id=args.llama_repo_id.strip() or None,
        llama_filename=args.llama_filename.strip() or None,
        llama_n_ctx=max(512, args.llama_n_ctx),
        llama_n_gpu_layers=max(0, args.llama_n_gpu_layers),
        topic_keyword=args.topic_keyword.strip().lower(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
