# news_bot/generation/summarizer.py

import logging
import re
import time
from ..core import config
from ..utils import prompt_logger, openrouter_client

# Setup logging
logger = logging.getLogger('summarizer')

SUMMARY_ERROR_PREFIXES = ("Summarization failed", "Summarization skipped")

# The prompt ends with "Detailed News Summary (...):", which some models echo back
# (sometimes bold or as a heading) before the summary itself.
_ECHOED_SUMMARY_LABEL = re.compile(
    r"^\s*(?:#{1,6}\s*)?[*_]*\s*(?:Detailed\s+)?(?:News\s+)?Summary\b[^:\n]{0,80}:[*_]*\s*",
    re.IGNORECASE,
)


def is_summary_usable(summary: str | None) -> bool:
    """
    True unless the summarizer returned nothing or one of its own error/skip messages.
    Matches only the prefixes this module emits, so real summaries mentioning
    "failed" or "skipped" (e.g. "the bill failed to pass") are kept.
    """
    return bool(summary and summary.strip()) and not summary.strip().startswith(SUMMARY_ERROR_PREFIXES)


def generate_summary_with_gemini(school: dict[str, str], article_text: str, article_url: str, article_title: str = "") -> str | None:
    """
    Generates a professional English news summary using Gemini 2.5 Pro.
    Emphasizes accuracy and factuality - only includes information present in the article.
    """
    logger.info(f"[SUMMARIZE] Starting summarization for: {article_url[:80]}...")
    logger.debug(f"[SUMMARIZE] Article text length: {len(article_text) if article_text else 0}")
    logger.debug(f"[SUMMARIZE] Article title: {article_title[:50] if article_title else 'N/A'}...")
    
    if not config.OPENROUTER_API_KEY:
        logger.error("[SUMMARIZE] OPENROUTER_API_KEY not configured")
        print("Error: OPENROUTER_API_KEY not configured for summarization.")
        return None
    if not article_text or not article_text.strip():
        logger.warning(f"[SUMMARIZE] Empty article text for {article_url}")
        print(f"Info: Skipping summarization for {article_url} due to empty article text.")
        return "Summarization skipped: Article text was empty."

    logger.info(f"[SUMMARIZE] Using model: {config.OPENROUTER_MODEL}")
    print(f"Generating English summary with OpenRouter ({config.OPENROUTER_MODEL}) for: {article_url[:100]}...")

    title_context = f"The original article title is: '{article_title}'. " if article_title and article_title != "N/A" else ""

    context_char_limit = getattr(config, 'OPENROUTER_MODEL_CONTEXT_LIMIT_CHARS', 2000000)
    article_text_limit = min(len(article_text), context_char_limit // 2)  # Use half for safety

    # Get school-specific context from the school profile
    school_name = school.get('school_name', 'the university')
    school_location = school.get('school_location', 'the local area')
    audience_en = school.get('prompt_context', {}).get('audience_en', f'Chinese international students at {school_name}')
    
    prompt = f"""You are a professional English-language news writer. Your task is to create a detailed yet concise news summary based on the provided article text.

## Role
You are a professional English-language news writer specializing in accurate, factual reporting.

## Task
Create a detailed yet concise news summary (approximately 5-7 sentences, or 100-180 words) based on the provided article text.
The summary is for {audience_en}.

## Requirements

### Accuracy & Factuality (Highest Priority)
- Include ONLY information explicitly stated in the article text
- Do NOT infer, guess, or add information not present in the article
- Do NOT include personal opinions, interpretations, or conclusions not in the original text
- Verify all dates, names, and numbers against the article text
- If information is unclear or missing, do not fill in gaps with assumptions

### Quotes & Voices (Important)
- You MUST include 1 or 2 direct quotes from key figures (e.g., Presidents, Researchers, Students) if present in the text.
- Quotes add authority and natural tone. Do not summarize everything into indirect speech.
- Format: "The quote content," said [Name/Role].

### （new）Strict Content Boundaries (Mandatory)

- The summary must be a neutral restatement of facts explicitly reported in the article.
- Do NOT add interpretive, evaluative, or concluding statements that are not directly stated in the source.
- Do NOT include phrases that imply significance, impact, value, or meaning beyond what the article explicitly reports.
  - Examples of prohibited phrasing include (but are not limited to):
    - “This highlights…”
    - “This reflects…”
    - “This demonstrates…”
    - “This shows the importance of…”
    - “This marks a milestone…”
- If the article does not explicitly frame the event as significant, impactful, or symbolic, the summary must not do so either.

### Audience Neutrality Requirement (Critical)

- Although the topic selection may be relevant to international or Chinese students, the summary itself must remain audience-neutral.
- Do NOT explicitly mention or refer to:
  - international students
  - Chinese students
  - overseas students
  - visa holders
  - “for students from China” or similar audience-specific phrasing
- Do NOT frame any event, policy, or decision in terms of its impact on a specific student group unless such wording appears verbatim in the article.
- The summary should read as a standard university news report, not as targeted or advisory content for any specific audience.

### Content Requirements
Focus on key information most relevant to {audience_en}, especially concerning:
- Their studies, work, daily life, or immigration/visa policies
- Events or policies in {school_location} or the U.S.

Key points to cover, ensuring important details are retained:
- What happened (core event/announcement)?
- Who said what? (Include direct quotes from key decision-makers or witnesses)
- When and where did it happen (specific dates, locations)?
- Who was involved (key individuals, groups, departments)?
- Main consequences, implications, or direct impacts for {audience_en}
- Include crucial numbers, statistics, or significant outcomes



### Style Requirements
- Maintain a factual and objective tone
- Use clear, professional language
- Provide the summary directly, without introductory phrases like 'This article is about...'
- Write in complete sentences with proper grammar

### Missing Content Check (Mandatory)
- If the article text does NOT contain the actual news story (for example it only contains navigation menus, tags, comment-section guidelines, subscription/paywall prompts, cookie notices, or a headline with no body), do NOT write a summary.
- In that case output exactly `CONTENT_UNAVAILABLE` and nothing else.

### Format Requirements
- Length: 5-7 sentences, or 100-180 words
- Structure: Coherent narrative flow, not bullet points

## Input Data

{title_context}The article URL is: {article_url} (for your reference).

--- Full Article Text (first {article_text_limit} characters) ---
{article_text[:article_text_limit]}
--- End of Article Text ---

## Output

Detailed News Summary (5-7 sentences, 100-180 words, for {audience_en}):
""" 

    try:
        logger.info(f"[SUMMARIZE] Sending request to OpenRouter API...")
        print(f"Sending summarization request to OpenRouter API ({config.OPENROUTER_MODEL})...")
        
        # Log the prompt
        prompt_logger.log_prompt(
            "generate_summary_with_gemini",
            prompt,
            context={
                "article_url": article_url,
                "article_title": article_title,
                "school": school.get('school_name', 'Unknown'),
                "article_text_length": len(article_text)
            }
        )
        
        start_time = time.time()
        summary_text = openrouter_client.generate_content(
            prompt=prompt,
            model=config.OPENROUTER_MODEL,
            temperature=0.7
        )
        elapsed = time.time() - start_time

        if not summary_text:
            logger.warning(f"[SUMMARIZE] Empty summary received (took {elapsed:.2f}s)")
            print(f"Warning: Empty summary received from OpenRouter for {article_url}. Text length: {len(article_text)} chars.")
            return "Summarization failed: AI returned empty response."

        if "CONTENT_UNAVAILABLE" in summary_text[:200].upper():
            logger.warning(f"[SUMMARIZE] Article content unavailable (extraction returned no real story) for {article_url}")
            print(f"Warning: Article body was not extracted for {article_url}; skipping.")
            return "Summarization skipped: article content unavailable (failed to extract article body)."

        summary_text = openrouter_client.strip_markdown_emphasis(_ECHOED_SUMMARY_LABEL.sub("", summary_text, count=1))
        if not summary_text:
            return "Summarization failed: AI returned empty response."

        logger.info(f"[SUMMARIZE] ✅ Summary generated: {len(summary_text)} chars (took {elapsed:.2f}s)")
        logger.debug(f"[SUMMARIZE] Summary preview: {summary_text[:150]}...")
        print(f"Successfully generated English summary for {article_url[:100]}...")
        return summary_text

    except Exception as e:
        logger.error(f"[SUMMARIZE] Error during API call: {e}")
        import traceback
        logger.error(f"[SUMMARIZE] Traceback: {traceback.format_exc()}")
        print(f"Error during OpenRouter API call for summarization of {article_url}: {e}")
        return None

if __name__ == '__main__':
    print("Testing Summarizer Module...")
    import sys
    import os
    PROJECT_ROOT_FOR_TEST = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if PROJECT_ROOT_FOR_TEST not in sys.path:
         sys.path.insert(0, PROJECT_ROOT_FOR_TEST)
    
    from news_bot.core import config
    config.validate_config()
    if not hasattr(config, 'OPENROUTER_MODEL_CONTEXT_LIMIT_CHARS'):
        config.OPENROUTER_MODEL_CONTEXT_LIMIT_CHARS = 2000000

    sample_article_text = ("""
    New York University today announced a new initiative to support international students 
    facing challenges with the recent changes in U.S. visa application processes. The initiative, 
    detailed on the NYU Office of Global Services website, includes dedicated workshops, extended 
    advising hours, and a new online portal for document submission. This comes after several 
    students, particularly from China, reported increased scrutiny and delays. University President 
    Linda G. Mills stated, "NYU is committed to its global community, and we will provide all 
    necessary resources to help our international students navigate these complexities." The changes 
    are expected to benefit hundreds of students preparing for the upcoming academic year. The announcement 
    was made on May 21, 2024, and details are also available on the main NYU news page.
    """)
    sample_article_url = "https://www.nyu.edu/news/2024/05/21/visa-support-initiative.html"
    sample_article_title = "NYU Launches New Visa Support Initiative for International Students"

    print(f"\n--- Test Summarization for: {sample_article_url} ---")
    summary = generate_summary_with_gemini(sample_article_text, sample_article_url, sample_article_title)

    if summary:
        print("\nGenerated Summary:")
        print(summary)
    else:
        print("\nFailed to generate summary.") 