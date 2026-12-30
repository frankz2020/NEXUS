# news_bot/discovery/search_client.py

import os
import logging
import time
from datetime import date, timedelta, datetime
from googleapiclient.discovery import build # For Google Custom Search API
from ..core import config
from ..processing import article_handler

from .date_extractor import extract_date_from_url
from .holiday_search import find_holiday_stories
from .sources.nyu_scrawler import (
    nyu_scan_archive_pages_for_date_range,
    nyu_scan_category_pages_for_links,
    nyu_scan_school_news_pages_for_date_range,
)
from .sources.emory_scrawler import emory_scan_archive_pages_for_date_range
from .sources.ucd_scrawler import ucd_scan_category_pages_for_links
from .sources.ubc_scrawler import ubc_scan_archive_pages_for_date_range
from .sources.usc_scrawler import usc_scan_archive_pages_for_date_range
from .sources.edin_scrawler import edin_scan_category_pages_for_date_range

# Setup logging
logger = logging.getLogger('search_client')

def find_articles_with_google_pse(school: dict[str, str]) -> list[dict[str, str]]:
    """
    Queries the Google Programmable Search Engine (PSE) to find news articles.
    Uses the configured date range from config.get_news_date_range().
    """
    if not config.GOOGLE_API_KEY or not config.CUSTOM_SEARCH_ENGINE_ID:
        print("Info: Google PSE not configured (API Key or CX ID missing). Skipping PSE search.")
        return []

    query = " OR ".join([f'"{keyword.strip()}"' for keyword in school['relevance_keywords'] if keyword.strip()])
    found_articles_from_pse = []
    try:
        service = build("customsearch", "v1", developerKey=config.GOOGLE_API_KEY)
        print(f"\n--- Querying Google PSE (Engine ID: {config.CUSTOM_SEARCH_ENGINE_ID}) ---")
        print(f"PSE Query: {query}")
        
        # Use the configured date range
        start_date, end_date = config.get_news_date_range()
        
        # Try multiple search strategies for better date-specific results
        search_strategies = [
            # Strategy 1: Use dateRestrict parameter (searches within last N days)
            {"use_date_restrict": True},
            # Strategy 2: Add date to query
            {"add_date_to_query": True},
            # Strategy 3: Use sort parameter
            {"use_sort": True}
        ]
        
        for strategy in search_strategies:
            if len(found_articles_from_pse) >= config.MAX_SEARCH_RESULTS_TO_PROCESS:
                break
                
            search_params = {
                "q": query,
                "cx": config.CUSTOM_SEARCH_ENGINE_ID,
                "num": min(10, config.MAX_SEARCH_RESULTS_TO_PROCESS - len(found_articles_from_pse))
            }
            
            if strategy.get("add_date_to_query"):
                # Add date range to query
                date_query = f"{query} after:{start_date.strftime('%Y-%m-%d')} before:{end_date.strftime('%Y-%m-%d')}"
                search_params["q"] = date_query
                print(f"PSE Strategy: Adding date range to query")
            elif strategy.get("use_sort"):
                # Use sort parameter
                start_date_str = start_date.strftime("%Y%m%d")
                end_date_str = end_date.strftime("%Y%m%d")
                search_params["sort"] = f"date:r:{start_date_str}:{end_date_str}"
                print(f"PSE Strategy: Using sort parameter for {start_date} to {end_date}")
            
            try:
                res = service.cse().list(**search_params).execute()
                
                if 'items' in res:
                    for item in res['items']:
                        title = item.get('title', 'N/A')
                        url = item.get('link')
                        snippet = item.get('snippet', '')
                        
                        # Skip if already found
                        if any(a['url'] == url for a in found_articles_from_pse):
                            continue
                            
                        if not url or not url.startswith("http"):
                            continue
                        
                        # Domain check
                        if not any(domain in url for domain in school['domains']):
                            continue
                        
                        # Try to extract date from URL for filtering
                        url_date = extract_date_from_url(url)
                        if url_date:
                            try:
                                article_date = datetime.strptime(url_date, "%Y-%m-%d").date()
                                if article_date < start_date or article_date > end_date:
                                    print(f"  PSE result outside date range: {url_date} - {title[:50]}...")
                                    continue
                            except ValueError:
                                pass
                        
                        found_articles_from_pse.append({
                            "title": title, 
                            "url": url, 
                            "snippet": snippet,
                            "url_date": url_date
                        })
                    
                    print(f"  Strategy yielded {len(res.get('items', []))} results, {len(found_articles_from_pse)} within date range")
                else:
                    print(f"  Strategy yielded no results")
                    
            except Exception as e:
                print(f"  Strategy failed: {e}")
                continue
        
        print(f"Retrieved {len(found_articles_from_pse)} articles from Google PSE after all strategies.")
        
    except Exception as e:
        print(f"An error occurred while querying Google PSE: {e}")
    
    return found_articles_from_pse

def _nyunews_fetch_error(articles: list[dict[str, str]]) -> str | None:
    """
    Returns None once an article's text can be read, otherwise a short reason such as "HTTP 403".

    A page that loads without a story (e.g. a photo post) says nothing about the rest, so keep
    trying; only failed requests count towards giving up. Each result is kept on the article
    for this run, so nothing is downloaded twice.
    """
    reason = "no readable article text"
    failed_requests = 0
    for article in articles[:10]:
        url = article["url"]
        article["_prefetched_text"] = ""
        try:
            text = article_handler.fetch_and_extract_text(url, raise_on_failure=True)
            if text:
                article["_prefetched_text"] = text
                return None
        except Exception as e:
            status_code = getattr(getattr(e, "response", None), "status_code", None)
            reason = f"HTTP {status_code}" if status_code else type(e).__name__
            logger.warning(f"[DISCOVERY] Could not read {url}: {e}")
            failed_requests += 1
            if status_code == 429 or failed_requests == 3:
                break
    return reason


def find_relevant_articles(
    school: dict[str, str],
    notices: list[str] | None = None,
    holiday_mode: bool = False,
) -> list[dict[str, str]]:
    """
    Main discovery function. Combines results from archive pages, category scans, and Google PSE.
    Filters articles to match the configured date range.
    Messages the user should see about this run's sources are appended to `notices`.
    In holiday mode, returns a few stories chosen from these sources and a news search instead.
    """
    logger.info("=" * 60)
    logger.info(f"[DISCOVERY] Starting article discovery for: {school.get('school_name', 'Unknown')}")
    logger.info("=" * 60)
    
    all_discovered_articles = []
    processed_urls = set()
    
    # Get configured date range for filtering
    start_date, end_date = config.get_news_date_range()
    logger.info(f"[DISCOVERY] Date range: {start_date} to {end_date}")
    logger.info(f"[DISCOVERY] School ID: {school.get('id')}")
    print(f"\nSearching for articles from {start_date} to {end_date}")

    # First, try archive pages for specific dates (most targeted approach)
    logger.info(f"[DISCOVERY] Scanning archives for school ID: {school['id']}")
    archive_start = time.time()
    
    if school['id'] == 1:
        logger.info("[DISCOVERY] Using NYU archive scanner")
        articles_from_archives = nyu_scan_archive_pages_for_date_range()
    elif school['id'] == 2:
        logger.info("[DISCOVERY] Using Emory archive scanner")
        articles_from_archives = emory_scan_archive_pages_for_date_range()
    elif school['id'] == 3:
        logger.info("[DISCOVERY] Using UCD category scanner")
        articles_from_archives = ucd_scan_category_pages_for_links()
    elif school['id'] == 4:
        logger.info("[DISCOVERY] Using UBC archive scanner")
        articles_from_archives = ubc_scan_archive_pages_for_date_range()
    elif school['id'] == 5:
        logger.info("[DISCOVERY] Using USC archive scanner")
        articles_from_archives = usc_scan_archive_pages_for_date_range()
    elif school['id'] == 6:
        logger.info("[DISCOVERY] Using Edinburgh category scanner")
        articles_from_archives = edin_scan_category_pages_for_date_range()
    else:
        logger.warning(f"[DISCOVERY] No scanner configured for school ID: {school['id']}")
        articles_from_archives = []
    
    archive_elapsed = time.time() - archive_start
    logger.info(f"[DISCOVERY] Archive scan completed in {archive_elapsed:.2f}s, found {len(articles_from_archives)} articles")
    
    for article in articles_from_archives:
        if article["url"] not in processed_urls:
            article["source_method"] = "archive_scan"
            all_discovered_articles.append(article)
            processed_urls.add(article["url"])
    
    # Report the actual category request, without launching another browser to repeat it.
    category_errors = []
    if school['id'] == 1 and len(all_discovered_articles) < config.MAX_SEARCH_RESULTS_TO_PROCESS:
        print(f"Found {len(all_discovered_articles)} articles from archives, scanning category pages for more...")
        articles_from_categories = nyu_scan_category_pages_for_links(category_errors)
        for article in articles_from_categories:
            if article["url"] not in processed_urls:
                article["source_method"] = "category_scan"
                
                # Additional date filtering if date was extracted
                if article.get("url_date"):
                    try:
                        article_date = datetime.strptime(article["url_date"], "%Y-%m-%d").date()
                        if article_date >= start_date and article_date <= end_date:
                            all_discovered_articles.append(article)
                            processed_urls.add(article["url"])
                        else:
                            # Don't print for every article, just count
                            pass
                    except ValueError:
                        # If date parsing fails, include the article for further verification
                        all_discovered_articles.append(article)
                        processed_urls.add(article["url"])
                else:
                    # No date in URL, include for further verification if not doing historical search
                    if not config.NEWS_START_DATE:
                        all_discovered_articles.append(article)
                        processed_urls.add(article["url"])
    
    # nyunews.com is NYU's only student-news source, so when it yields nothing usable fall back
    # to the schools' own news pages rather than publishing an empty week. Links without a valid
    # date (e.g. /news/2026/20/26/) don't prevent the fallback, but they are still verified.
    if school['id'] == 1:
        dated_articles = sorted(
            (article for article in all_discovered_articles if article.get("url_date")),
            key=lambda article: article["url_date"],
        )[:config.MAX_SEARCH_RESULTS_TO_PROCESS]
        nyunews_error = _nyunews_fetch_error(dated_articles) if dated_articles else next(iter(category_errors), None)
        if nyunews_error or not dated_articles:
            logger.warning(f"[DISCOVERY] Falling back to NYU school news pages (nyunews.com: {nyunews_error or 'no dated articles'})")
            incomplete_sites = []
            school_articles = nyu_scan_school_news_pages_for_date_range(incomplete_sites)

            # Don't requeue failed probes. Without dated articles nothing was probed, and what is
            # left are undated links, whose date verification reads from the article text.
            undated_articles = [] if dated_articles else all_discovered_articles
            all_discovered_articles = list(undated_articles)
            processed_urls = {article["url"] for article in undated_articles}
            school_count = 0
            for article in school_articles:
                if article["url"] not in processed_urls:
                    article["source_method"] = "school_news_scan"
                    all_discovered_articles.append(article)
                    processed_urls.add(article["url"])
                    school_count += 1

            if nyunews_error and undated_articles:
                nyunews_status = f"Part of the nyunews.com article list could not be read ({nyunews_error})"
            elif nyunews_error:
                nyunews_status = f"nyunews.com could not be read ({nyunews_error})"
            else:
                nyunews_status = "nyunews.com had no dated articles in this date range"
            if school_articles:
                notice = f"{nyunews_status}. Using NYU school websites ({school_count} candidates)."
            elif incomplete_sites:
                notice = f"{nyunews_status}. No stories could be collected from NYU school websites either."
            else:
                notice = f"{nyunews_status}. No dated stories found on NYU school websites."
            if incomplete_sites:
                notice += f" Could not fully read: {', '.join(incomplete_sites)}."
            if undated_articles:
                notice += f" Also checking nyunews.com links without a valid date: {len(undated_articles)}."
        elif category_errors:
            notice = f"Part of the nyunews.com article list could not be read ({category_errors[0]}). Some stories may be missing."
        else:
            notice = None
        if notice:
            print(f"Notice: {notice}")
            if notices is not None:
                notices.append(notice)

    # Finally, try Google PSE if we still need more articles
    # if len(all_discovered_articles) < config.MAX_SEARCH_RESULTS_TO_PROCESS:
    #     print(f"Found {len(all_discovered_articles)} articles so far, trying Google PSE for more...")
    #     articles_from_pse = find_articles_with_google_pse(school)
    #     for article in articles_from_pse:
    #         if article["url"] not in processed_urls:
    #             article["source_method"] = "google_pse"
    #             all_discovered_articles.append(article)
    #             processed_urls.add(article["url"])

    archive_count = len([a for a in all_discovered_articles if a.get('source_method') == 'archive_scan'])
    category_count = len([a for a in all_discovered_articles if a.get('source_method') == 'category_scan'])
    school_news_count = len([a for a in all_discovered_articles if a.get('source_method') == 'school_news_scan'])
    pse_count = len([a for a in all_discovered_articles if a.get('source_method') == 'google_pse'])
    
    logger.info(f"[DISCOVERY] Total unique articles discovered: {len(all_discovered_articles)}")
    logger.info(f"[DISCOVERY]   - From archives: {archive_count}")
    logger.info(f"[DISCOVERY]   - From categories: {category_count}")
    logger.info(f"[DISCOVERY]   - From NYU school news pages: {school_news_count}")
    logger.info(f"[DISCOVERY]   - From Google PSE: {pse_count}")
    
    print(f"\nTotal unique articles discovered from all sources: {len(all_discovered_articles)}")
    print(f"  - From archives: {archive_count}")
    print(f"  - From categories: {category_count}")
    print(f"  - From Google PSE: {pse_count}")
    
    # Prioritize articles with dates in the target range
    def sort_key(article):
        if article.get("url_date"):
            try:
                article_date = datetime.strptime(article["url_date"], "%Y-%m-%d").date()
                if start_date <= article_date <= end_date:
                    return (0, article_date)  # Priority 0 for in-range dates
                else:
                    return (2, abs((article_date - start_date).days))  # Priority 2, sorted by distance from range
            except ValueError:
                pass
        return (1, 999)  # Priority 1 for no date
    
    all_discovered_articles.sort(key=sort_key)
    
    # Verification doesn't check these dates again. Undated articles and estimated dates still need it.
    for article in all_discovered_articles:
        article["date_confirmed"] = sort_key(article)[0] == 0 and not article.get("date_is_estimate")

    if holiday_mode:
        # Only stories whose date is already certain; everything the search adds is checked too.
        dated_articles = [article for article in all_discovered_articles if article["date_confirmed"]]
        all_discovered_articles = find_holiday_stories(school, dated_articles, notices)

    # Show what we're returning
    limited_articles = all_discovered_articles[:config.MAX_SEARCH_RESULTS_TO_PROCESS]
    
    logger.info(f"[DISCOVERY] Returning top {len(limited_articles)} articles (max: {config.MAX_SEARCH_RESULTS_TO_PROCESS})")
    print(f"\nReturning top {len(limited_articles)} articles for processing:")
    
    for i, article in enumerate(limited_articles[:5]):  # Show first 5
        date_str = article.get('url_date', 'no date')
        logger.debug(f"[DISCOVERY] Article {i+1}: [{date_str}] {article['title'][:50]}... URL: {article['url'][:60]}...")
        print(f"  {i+1}. [{date_str}] {article['title'][:50]}...")
    if len(limited_articles) > 5:
        print(f"  ... and {len(limited_articles) - 5} more")
        logger.debug(f"[DISCOVERY] ... and {len(limited_articles) - 5} more articles")
    
    logger.info("=" * 60)
    logger.info("[DISCOVERY] Article discovery complete")
    logger.info("=" * 60)
    
    return limited_articles

if __name__ == '__main__':
    print("Testing Discovery Module (Category Scan + Google PSE)...")
    import sys
    # Ensure the project root is in sys.path for relative imports when run directly
    PROJECT_ROOT_FOR_TEST = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if PROJECT_ROOT_FOR_TEST not in sys.path:
         sys.path.insert(0, PROJECT_ROOT_FOR_TEST)
    
    from news_bot.core import config 
    config.validate_config() 

    articles = find_relevant_articles()
    if articles:
        print("\nCombined Discovered Articles:")
        for i, article in enumerate(articles):
            print(f"{i+1}. Title: {article.get('title', 'N/A')} (From: {article.get('source_method', 'Unknown')})\n   URL: {article['url']}")
            if 'snippet' in article and article['snippet'] != article.get('title'): # Avoid printing title as snippet if they are same
                 print(f"   Snippet: {article['snippet'][:100]}...")
    else:
        print("No articles found from any source or an error occurred.")
