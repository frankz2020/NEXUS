# news_bot/utils/openrouter_client.py

import re
import requests
import logging
import time
from ..core import config

# Setup logging
logger = logging.getLogger('openrouter_client')


def _coerce_message_content_to_text(message: dict) -> str:
    """
    Normalize OpenRouter/OpenAI-style message payloads to plain text.
    Some providers return structured content blocks instead of a raw string.
    """
    content = message.get("content", "")
    if isinstance(content, str):
        return content.strip()

    if isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            text_value = block.get("text")
            if isinstance(text_value, str) and text_value.strip():
                parts.append(text_value.strip())
        return "\n".join(parts).strip()

    return ""


def strip_markdown_emphasis(text: str) -> str:
    """Drop the bold markers and backticks models sprinkle into plain-text answers."""
    return text.replace("**", "").replace("`", "").strip()


def is_code_fence(line: str) -> bool:
    return line.strip().startswith("```")


def value_after_label(line: str, label: str) -> str | None:
    """
    If `line` is the `label: value` line the prompt asked for, return value; else None.
    Models format these lines differently ("**Label:** v", "1. Label: v", "## Label: v",
    "Label：v" with a full-width colon), so the match tolerates that dressing while
    still requiring the label at the start of the line.
    """
    match = re.match(
        rf"^\s*(?:#{{1,6}}\s*|[-*•>]\s+|\d+[.)]\s*)?[*_`]*\s*{re.escape(label)}\s*[*_`]*\s*[:：]\s*",
        line,
        re.IGNORECASE,
    )
    if not match:
        return None
    return strip_markdown_emphasis(line[match.end():])


def generate_content_from_messages(messages: list, model: str = None, temperature: float = 0.7) -> str | None:
    """
    Generate content using OpenRouter API with raw chat messages.

    Args:
        messages: OpenAI-compatible chat messages payload
        model: Model name (defaults to OPENROUTER_MODEL from config)
        temperature: Temperature for generation (default 0.7)

    Returns:
        Generated text content or None if error
    """
    if not config.OPENROUTER_API_KEY:
        logger.error("[OPENROUTER] OPENROUTER_API_KEY not configured")
        print("Error: OPENROUTER_API_KEY not configured.")
        return None
    
    if model is None:
        model = config.OPENROUTER_MODEL
    
    logger.info(f"[OPENROUTER] Generating content with model: {model}")
    logger.debug(f"[OPENROUTER] Message count: {len(messages)}")
    logger.debug(f"[OPENROUTER] Temperature: {temperature}")
    
    headers = {
        "Authorization": f"Bearer {config.OPENROUTER_API_KEY[:10]}...",  # Masked for logging
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/your-repo",  # Optional: for OpenRouter tracking
        "X-Title": "NEXUS News Bot"  # Optional: for OpenRouter tracking
    }
    
    # Actual headers with full API key
    actual_headers = {
        "Authorization": f"Bearer {config.OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/your-repo",
        "X-Title": "NEXUS News Bot"
    }
    
    # Log configuration for debugging (masked)
    key_exists = bool(config.OPENROUTER_API_KEY)
    key_len = len(config.OPENROUTER_API_KEY) if key_exists else 0
    key_preview = f"{config.OPENROUTER_API_KEY[:5]}...{config.OPENROUTER_API_KEY[-4:]}" if key_exists and key_len > 10 else "N/A"
    
    logger.debug(f"[OPENROUTER] Config Check - Key exists: {key_exists}, Length: {key_len}, Preview: {key_preview}")
    
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": config.OPENROUTER_MAX_TOKENS,
    }
    if config.OPENROUTER_REASONING_EFFORT:
        payload["reasoning"] = {"effort": config.OPENROUTER_REASONING_EFFORT}

    data = _send_chat_request(payload, actual_headers, timeout=120)
    if data is None:
        return None

    if _finish_reason(data) == "length":
        _log_cut_off(data, payload["max_tokens"])
        if config.OPENROUTER_RETRY_MAX_TOKENS > payload["max_tokens"]:
            logger.warning(f"[OPENROUTER] Retrying once with max_tokens={config.OPENROUTER_RETRY_MAX_TOKENS}")
            # Neon writes ~120 tokens/s, so the larger cap needs a longer wait than 120s.
            retry_data = _send_chat_request(
                {**payload, "max_tokens": config.OPENROUTER_RETRY_MAX_TOKENS}, actual_headers, timeout=240
            )
            if retry_data is not None:
                data = retry_data
                if _finish_reason(data) == "length":
                    _log_cut_off(data, config.OPENROUTER_RETRY_MAX_TOKENS)

    # Extract content from OpenRouter response
    if "choices" in data and len(data["choices"]) > 0:
        choice = data["choices"][0]
        message = choice.get("message", {})
        content = _coerce_message_content_to_text(message)
        logger.info(f"[OPENROUTER] ✅ Content generated: {len(content)} chars")
        logger.debug(f"[OPENROUTER] Response preview: {content[:200]}...")

        if not content:
            refusal = message.get("refusal")
            finish_reason = choice.get("finish_reason")
            if refusal:
                logger.warning(f"[OPENROUTER] Empty text content with refusal: {refusal}")
            if finish_reason:
                logger.warning(f"[OPENROUTER] Empty text content, finish_reason={finish_reason}")

        # Log usage info if available
        if "usage" in data:
            usage = data["usage"]
            logger.debug(f"[OPENROUTER] Tokens - prompt: {usage.get('prompt_tokens', 'N/A')}, completion: {usage.get('completion_tokens', 'N/A')}, total: {usage.get('total_tokens', 'N/A')}")

        return content

    logger.error(f"[OPENROUTER] Unexpected response format: {data}")
    print(f"Error: Unexpected response format from OpenRouter: {data}")
    return None


def _finish_reason(data: dict) -> str | None:
    choices = data.get("choices") or [{}]
    return choices[0].get("finish_reason")


def _log_cut_off(data: dict, max_tokens: int) -> None:
    usage = data.get("usage") or {}
    reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    logger.warning(f"[OPENROUTER] Output hit max_tokens={max_tokens} and was cut off "
                   f"(completion_tokens={usage.get('completion_tokens')}, reasoning_tokens={reasoning_tokens})")


def _send_chat_request(payload: dict, headers: dict, timeout: float) -> dict | None:
    """POST one chat completion and return the parsed reply, or None after logging the failure."""
    start_time = time.time()
    try:
        logger.debug(f"[OPENROUTER] Sending request to {config.OPENROUTER_API_URL}")
        response = requests.post(
            config.OPENROUTER_API_URL,
            headers=headers,
            json=payload,
            timeout=timeout
        )
        elapsed = time.time() - start_time
        logger.info(f"[OPENROUTER] Response received in {elapsed:.2f}s, status: {response.status_code}")

        response.raise_for_status()

        data = response.json()
        if not isinstance(data, dict):
            logger.error(f"[OPENROUTER] Unexpected response format: {data}")
            print(f"Error: Unexpected response format from OpenRouter: {data}")
            return None
        return data

    except requests.exceptions.Timeout as e:
        elapsed = time.time() - start_time
        logger.error(f"[OPENROUTER] Timeout after {elapsed:.2f}s: {e}")
        print(f"Error: OpenRouter API timeout: {e}")
        return None
    except requests.exceptions.RequestException as e:
        elapsed = time.time() - start_time
        logger.error(f"[OPENROUTER] Request error after {elapsed:.2f}s: {e}")
        print(f"Error during OpenRouter API call: {e}")
        if hasattr(e, 'response') and e.response is not None:
            try:
                error_data = e.response.json()
                logger.error(f"[OPENROUTER] Error details: {error_data}")
                print(f"Error details: {error_data}")
            except:
                logger.error(f"[OPENROUTER] Error response text: {e.response.text[:500]}")
                print(f"Error response: {e.response.text}")
        return None
    except Exception as e:
        elapsed = time.time() - start_time
        logger.error(f"[OPENROUTER] Unexpected error after {elapsed:.2f}s: {e}")
        import traceback
        logger.error(f"[OPENROUTER] Traceback: {traceback.format_exc()}")
        print(f"Unexpected error during OpenRouter API call: {e}")
        return None


def generate_content(prompt: str, model: str = None, temperature: float = 0.7) -> str | None:
    """
    Generate content using OpenRouter API.
    
    Args:
        prompt: The prompt text to send to the model
        model: Model name (defaults to OPENROUTER_MODEL from config)
        temperature: Temperature for generation (default 0.7)
    
    Returns:
        Generated text content or None if error
    """
    return generate_content_from_messages(
        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ],
        model=model,
        temperature=temperature,
    )

