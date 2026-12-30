# news_bot/core/config.py

import os
from dotenv import load_dotenv
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOTENV_PATH = os.path.join(PROJECT_ROOT, '.env')
load_dotenv(DOTENV_PATH)


# OpenRouter API Configuration
# Get your API key from https://openrouter.ai/keys
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# Clean up API key if it was pasted with quotes
if OPENROUTER_API_KEY:
    OPENROUTER_API_KEY = OPENROUTER_API_KEY.strip().strip('"').strip("'")

if not OPENROUTER_API_KEY:
    print("WARNING: OPENROUTER_API_KEY is not set in environment variables!")
else:
    print(f"DEBUG: OPENROUTER_API_KEY loaded (length: {len(OPENROUTER_API_KEY)})")

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Legacy Gemini API Key (deprecated, kept for backward compatibility)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY") # For PSE and Search
CUSTOM_SEARCH_ENGINE_ID = os.getenv("CUSTOM_SEARCH_ENGINE_ID")

# News search used by holiday mode (https://geekflare.com/api/). Without it, holiday mode only
# chooses from the school's own sources.
GEEKFLARE_API_KEY = (os.getenv("GEEKFLARE_API_KEY") or "").strip().strip("\"'")
PERPLEXITY_API_KEY = os.getenv("PERPLEXITY_API_KEY")

# Unified OpenRouter model settings.
# The rest of the codebase should only read these stable names, so future model
# swaps only require changes in config/env rather than across call sites.
def _get_first_env(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


_MODEL_ENV_NAMES = (
    "OPENROUTER_MODEL",
    "OPUS_MODEL",
    "OPUS_PRO_MODEL",
    "GEMINI_PRO_MODEL",
    "OPUS_SUMMARY_MODEL",
    "GEMINI_SUMMARY_MODEL",
    "OPUS_FLASH_MODEL",
    "GEMINI_FLASH_MODEL",
)
OPENROUTER_MODEL = _get_first_env(*_MODEL_ENV_NAMES, default="anthropic/claude-4.6-opus")
# Which variable picked the model, so a leftover legacy variable on a deployment
# (older docs told people to set GEMINI_*_MODEL) is visible in the startup log.
OPENROUTER_MODEL_SOURCE = next((name for name in _MODEL_ENV_NAMES if os.getenv(name)), "default in config.py")
OPENROUTER_MODEL_CONTEXT_LIMIT_CHARS = int(
    _get_first_env(
        "OPENROUTER_MODEL_CONTEXT_LIMIT_CHARS",
        "OPUS_MODEL_CONTEXT_LIMIT_CHARS",
        "OPUS_PRO_MODEL_CONTEXT_LIMIT_CHARS",
        "GEMINI_PRO_MODEL_CONTEXT_LIMIT_CHARS",
        "OPUS_SUMMARY_MODEL_CONTEXT_LIMIT_CHARS",
        "GEMINI_SUMMARY_MODEL_CONTEXT_LIMIT_CHARS",
        "OPUS_FLASH_MODEL_CONTEXT_LIMIT_CHARS",
        "GEMINI_FLASH_MODEL_CONTEXT_LIMIT_CHARS",
        default="2000000",
    )
)

# Without an explicit cap, OpenRouter reserves the model's whole output window
# (65,536 tokens for Opus, ~940k for Gemini 4 Neon) against the balance and refuses
# every request with a 402 once the balance can't cover that, although our replies
# are a few hundred tokens. Gemini 4 Neon's reasoning tokens also count against this cap.
OPENROUTER_MAX_TOKENS = int(os.getenv("OPENROUTER_MAX_TOKENS", "8192"))

# Sent as OpenRouter's reasoning.effort when set; empty (the default) omits it, so
# Opus answers directly the way it always has. Set OPENROUTER_REASONING_EFFORT=low
# when running google/gemini-4-neon: at its default depth Neon spent the whole
# max_tokens budget reasoning on summaries and translations before writing any text
# (finish_reason=length, empty content), and 8 of 11 articles in a run were dropped.
# Effort is the only lever that works on Neon: it refuses to turn reasoning off
# ("Reasoning is mandatory") and ignored a reasoning token budget (1024 → 5,301 tokens).
OPENROUTER_REASONING_EFFORT = os.getenv("OPENROUTER_REASONING_EFFORT", "").strip().lower()

# A reply still cut off at OPENROUTER_MAX_TOKENS (empty, or truncated mid-text) is
# requested once more with this larger cap instead of dropping the article. A value
# not above OPENROUTER_MAX_TOKENS turns the retry off.
OPENROUTER_RETRY_MAX_TOKENS = int(os.getenv("OPENROUTER_RETRY_MAX_TOKENS", str(OPENROUTER_MAX_TOKENS * 2)))

# The digest is published for a mainland Chinese audience, so verification also asks
# the model whether an article centres on one of these topics and drops it if so.
# Override with SENSITIVE_TOPICS (semicolon-separated); SENSITIVE_TOPIC_FILTER=0 turns it off.
SENSITIVE_TOPIC_FILTER_ENABLED = os.getenv("SENSITIVE_TOPIC_FILTER", "1").lower() not in {"0", "false", "no"}
SENSITIVE_TOPICS = [
    topic.strip()
    for topic in os.getenv(
        "SENSITIVE_TOPICS",
        "Tibet politics, the Dalai Lama, or the Tibetan exile community;"
        "Xinjiang or Uyghurs;"
        "Taiwan's political status or Taiwan independence;"
        "Hong Kong protests or the Hong Kong democracy movement;"
        "the 1989 Tiananmen Square protests;"
        "Falun Gong;"
        "criticism of the Chinese Communist Party or Chinese state leaders",
    ).split(";")
    if topic.strip()
]

OPENROUTER_IMAGE_FILTER_MODEL = _get_first_env(
    "OPENROUTER_IMAGE_FILTER_MODEL",
    "OPENROUTER_MODEL",
    default=OPENROUTER_MODEL,
)
IMAGE_FILTER_OCR_CHAR_THRESHOLD = int(os.getenv("IMAGE_FILTER_OCR_CHAR_THRESHOLD", "200"))
IMAGE_FILTER_LINE_THRESHOLD = int(os.getenv("IMAGE_FILTER_LINE_THRESHOLD", "8"))
IMAGE_FILTER_PARAGRAPH_THRESHOLD = int(os.getenv("IMAGE_FILTER_PARAGRAPH_THRESHOLD", "3"))
IMAGE_FILTER_TEXT_COVERAGE_THRESHOLD = float(os.getenv("IMAGE_FILTER_TEXT_COVERAGE_THRESHOLD", "0.35"))
IMAGE_FILTER_MIN_CHARS_FOR_COVERAGE = int(os.getenv("IMAGE_FILTER_MIN_CHARS_FOR_COVERAGE", "80"))

# Perplexity API Configuration (Optional -- This logic has been abandoned. Perplexity is a piece of shit. Google is not going to be replaced by Perplexity.) 
PERPLEXITY_API_URL = "https://api.perplexity.ai/chat/completions"
PERPLEXITY_SEARCH_MODEL = os.getenv("PERPLEXITY_SEARCH_MODEL", "sonar-pro") 

# Google OAuth Credentials for Docs API (Desktop App Flow)
# Path to the credentials.json file downloaded from Google Cloud Console
OAUTH_CREDENTIALS_FILE = os.path.join(PROJECT_ROOT, os.getenv("OAUTH_CREDENTIALS_FILENAME", "credentials.json"))
# Path to store the token.pickle file after successful authorization
OAUTH_TOKEN_PICKLE_FILE = os.path.join(PROJECT_ROOT, os.getenv("OAUTH_TOKEN_FILENAME", "token.pickle"))
GOOGLE_DOCS_SCOPES = [
    'https://www.googleapis.com/auth/documents',  # Scope for creating/editing docs
    'https://www.googleapis.com/auth/drive.file'  # Scope for managing file permissions (sharing)
]
TARGET_GOOGLE_DOC_ID = os.getenv("TARGET_GOOGLE_DOC_ID", None)

# Gmail API Credentials
GMAIL_SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
OAUTH_TOKEN_PICKLE_FILE_GMAIL = os.path.join(PROJECT_ROOT, os.getenv("OAUTH_TOKEN_FILENAME_GMAIL", "gmail_token.pickle"))


# Legacy config
TARGET_NEWS_SOURCES_DOMAINS = [
    "nyunews.com", 
    "www.nyu.edu/news"
]
CATEGORY_PAGES_TO_SCAN = [
    "https://nyunews.com/category/news/"
]
# Archive URL patterns for date-specific searches
# Use {year}, {month}, {day} as placeholders
# Note: These patterns should be adjusted based on the actual archive structure of the target sites
ARCHIVE_URL_PATTERNS = [
    # WSN might use patterns like: /2025/02/ for February 2025 archives
    "https://nyunews.com/{year}/{month:02d}/",
    # NYU news might have monthly archive pages
    "https://www.nyu.edu/about/news-publications/news/{year}/{month:02d}.html",
    # Alternative patterns to try
    "https://nyunews.com/news/{year}/{month:02d}/",
]

# =============================================================================
# DATE RANGE CONFIGURATION FOR NEWS COLLECTION
# =============================================================================
# NEWS_START_DATE: Specify the starting date for news collection
# - Format: "YYYY-MM-DD" (e.g., "2024-07-25")
# - If not set or None, defaults to (current date - RECENCY_THRESHOLD_DAYS)
# - The program will collect news from this date + RECENCY_THRESHOLD_DAYS forward
# 
# RECENCY_THRESHOLD_DAYS: Number of days to collect news from the start date
# - Default: 7 (one week)
# - Example: If NEWS_START_DATE="2024-07-25" and RECENCY_THRESHOLD_DAYS=7,
#           the program will collect news from July 25-31, 2024
# =============================================================================

# Parse NEWS_START_DATE from environment or use None for automatic calculation
NEWS_START_DATE_STR = os.getenv("NEWS_START_DATE", None)
if NEWS_START_DATE_STR:
    try:
        NEWS_START_DATE = datetime.strptime(NEWS_START_DATE_STR, "%Y-%m-%d").date()
        print(f"Using custom news start date: {NEWS_START_DATE}")
    except ValueError:
        print(f"Warning: Invalid NEWS_START_DATE format '{NEWS_START_DATE_STR}'. Expected YYYY-MM-DD. Using default.")
        NEWS_START_DATE = None
else:
    NEWS_START_DATE = None

# Number of days to collect news (from start date forward)
RECENCY_THRESHOLD_DAYS = int(os.getenv("RECENCY_THRESHOLD_DAYS", "7"))  # Default to 7 days (one week)
RECENCY_TIMEDELTA = timedelta(days=RECENCY_THRESHOLD_DAYS)

# "Today" is New York's date, not the server's: Railway runs on UTC, where the next day starts
# in the New York evening and would push the oldest day out of the range.
NEWS_TIMEZONE = ZoneInfo("America/New_York")

def today() -> date:
    return datetime.now(NEWS_TIMEZONE).date()

# Calculate effective date range for news collection
def get_news_date_range():
    """
    Returns a tuple of (start_date, end_date) for news collection.
    If NEWS_START_DATE is set, uses it as the start date.
    Otherwise, uses (today - RECENCY_THRESHOLD_DAYS + 1) as start date.
    """
    if NEWS_START_DATE:
        # User specified a custom start date
        start_date = NEWS_START_DATE
        end_date = start_date + timedelta(days=RECENCY_THRESHOLD_DAYS - 1)
    else:
        # Default behavior: collect news from the past RECENCY_THRESHOLD_DAYS
        end_date = today()
        start_date = end_date - timedelta(days=RECENCY_THRESHOLD_DAYS - 1)
    
    return start_date, end_date

# Article Processing Configuration
URL_FETCH_TIMEOUT = int(os.getenv("URL_FETCH_TIMEOUT", "20")) # seconds

# Output Configuration
DEFAULT_OUTPUT_DIR = os.getenv("DEFAULT_OUTPUT_DIR", "news_reports")
MAX_FINAL_REPORTS = int(os.getenv("MAX_FINAL_REPORTS", "20"))
HOLIDAY_MAX_ARTICLES = int(os.getenv("HOLIDAY_MAX_ARTICLES", "5"))  # stories per school in holiday mode
MAX_SEARCH_RESULTS_TO_PROCESS = int(os.getenv("MAX_SEARCH_RESULTS_TO_PROCESS", "120"))
MAX_CATEGORY_PAGES_TO_SCAN = int(os.getenv("MAX_CATEGORY_PAGES_TO_SCAN", "20"))

def validate_config():
    """Validates that essential configurations are set."""
    errors = []
    if not OPENROUTER_API_KEY:
        errors.append("OPENROUTER_API_KEY is not set (required for article verification and summarization).")
    # Google PSE is currently disabled in search_client.py, so these are optional
    if not GOOGLE_API_KEY: # For PSE (optional - currently disabled)
        print("Warning: GOOGLE_API_KEY is not set (for Custom Search). Google PSE search is currently disabled, so this is optional.")
    if not CUSTOM_SEARCH_ENGINE_ID: # For PSE (optional - currently disabled)
        print("Warning: CUSTOM_SEARCH_ENGINE_ID (CX ID) is not set (for Custom Search). Google PSE search is currently disabled, so this is optional.")
    
    # Note: Google Docs export has been removed - we only use JSON now

    if errors:
        error_message = "Configuration errors found:\n" + "\n".join(errors) + \
                        f"\nPlease ensure your .env file and credentials files are correctly set up."
        raise ValueError(error_message)
    
    dotenv_status_message = f"successfully from {DOTENV_PATH}" if os.path.exists(DOTENV_PATH) else "from environment variables (or .env not found/readable)"
    print(f"Configuration loaded {dotenv_status_message}.")
    print(f"  OPENROUTER_MODEL: {OPENROUTER_MODEL} (from {OPENROUTER_MODEL_SOURCE})")
    if OPENROUTER_MODEL_SOURCE not in ("OPENROUTER_MODEL", "default in config.py"):
        print(f"  Warning: model set by legacy variable {OPENROUTER_MODEL_SOURCE}; "
              f"remove it or set OPENROUTER_MODEL instead.")
    print(f"  Output directory: {DEFAULT_OUTPUT_DIR}")
    
    # Display date range configuration
    start_date, end_date = get_news_date_range()
    print(f"  News collection date range: {start_date} to {end_date} ({RECENCY_THRESHOLD_DAYS} days)")
    if NEWS_START_DATE:
        print(f"  Using custom start date from configuration")
    else:
        print(f"  Using automatic date range (last {RECENCY_THRESHOLD_DAYS} days)")
    
    # Google Docs export removed - using JSON only

# Only OPENROUTER_API_KEY is required; Google PSE keys are optional since PSE is disabled
# Note: Validation warnings moved to validate_config() to avoid blocking during import
# This allows Railway health checks to respond quickly