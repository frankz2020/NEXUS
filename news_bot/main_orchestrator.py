# news_bot/main_orchestrator.py

from datetime import datetime, date, timedelta
from typing import Callable, Optional, Tuple, List, Dict

from .core import config, school_config
from .discovery import search_client
from .processing import article_handler
from .generation import summarizer
from .utils import file_manager, prompt_logger
from .localization import translator


def run_news_bot_for_school(
    school_profile: dict,
    progress_callback: Optional[Callable[[int, str], None]] = None,
    notices: Optional[List[str]] = None,
    holiday_mode: bool = False
) -> Tuple[Optional[str], List[Dict]]:
    """
    Web-callable version of news bot that accepts school as parameter.
    
    Args:
        school_profile: School configuration dict from school_config.SCHOOL_PROFILES
        progress_callback: Optional callback function(progress_pct, message) for UI updates
        notices: Optional list that receives messages the user should see about this run's sources
        holiday_mode: Collect only a few stories closely tied to the school, also using a news search
    
    Returns:
        Tuple of (output_filepath, reports_list)
    """
    def update_progress(pct: int, msg: str):
        if progress_callback:
            progress_callback(pct, msg)
        print(f"[{pct}%] {msg}")
    
    run_start_time = datetime.now()
    update_progress(0, f"Starting news collection for {school_profile.get('school_name', 'Unknown')}")
    
    # Initialize prompt logging
    prompt_log_file = prompt_logger.initialize_prompt_log()
    
    try:
        config.validate_config()
    except ValueError as e_config:
        update_progress(0, f"Configuration Error: {e_config}")
        if notices is not None:
            notices.append("Configuration check failed. Check the server configuration before retrying.")
        return None, []
    
    # Get date range
    start_date, end_date = config.get_news_date_range()
    update_progress(5, f"Date range: {start_date} to {end_date}")
    
    # Step 1: Discover articles
    update_progress(10, "Discovering articles...")
    discovered_articles = search_client.find_relevant_articles(school_profile, notices, holiday_mode)
    
    if not discovered_articles:
        update_progress(100, "No articles discovered")
        return None, []
    
    update_progress(15, f"Found {len(discovered_articles)} potential articles")
    
    final_news_reports = []
    processed_urls = set()
    total_articles = len(discovered_articles)
    readable_count = 0
    suitable_count = 0
    tried_count = 0
    
    # Steps 2-4: Process each article
    for i, article_info in enumerate(discovered_articles):
        if len(final_news_reports) >= config.MAX_FINAL_REPORTS:
            update_progress(85, f"Reached max reports ({config.MAX_FINAL_REPORTS})")
            break
        # Holiday mode adds research and sports only to reach a minimum, plus spares.
        if len(final_news_reports) >= article_info.get("needed_below", config.MAX_FINAL_REPORTS):
            break
        tried_count += 1
        
        # Calculate progress: 15-85% for processing articles
        progress_pct = 15 + int((i / total_articles) * 70)
        
        original_title = article_info.get("title", "N/A")
        article_url = article_info.get("url")
        source_method = article_info.get("source_method", "Unknown")
        article_date = article_info.get("url_date", "N/A")
        
        update_progress(progress_pct, f"Processing {i+1}/{total_articles}: {original_title[:50]}...")
        
        if not article_url or not article_url.startswith("http"):
            continue
        
        if article_url in processed_urls:
            continue
        processed_urls.add(article_url)
        
        # Step 2a: Fetch and extract text
        article_text = article_handler.read_discovered_article(article_info)
        if not article_text:
            continue
        readable_count += 1
        
        # Step 2b: Verify article
        verification_results = article_handler.verify_discovered_article(school_profile, article_info, article_text)
        if not verification_results:
            continue
        
        # Check date range
        is_within_date_range = verification_results.get("is_within_range", False)
        if not is_within_date_range:
            is_within_date_range = "Within range" in verification_results.get("is_recent", "") or "Recent" in verification_results.get("is_recent", "")
        
        # Check article suitability
        # Official school pages publish their news as announcements, so accept those too. In holiday
        # mode every story was already chosen for students, who may want events as well.
        allow_events = (
            holiday_mode
            or bool(school_profile.get("include_event_announcements"))
            or source_method == "school_news_scan"
        )
        article_type = verification_results.get("article_type_assessment")
        allow_opinion = bool(school_profile.get("include_opinion_blog"))
        is_suitable_for_summary = (
            is_within_date_range and
            verification_results.get("is_relevant") == "Relevant" and
            (
                article_type == "News article" or
                (allow_events and article_type == "Event/Announcement") or
                (allow_opinion and article_type == "Opinion/Blog")
            )
        )
        
        if not is_suitable_for_summary:
            continue
        suitable_count += 1
        
        # Step 3: Generate English summary
        english_summary = summarizer.generate_summary_with_gemini(
            school_profile, article_text, article_url, original_title
        )
        if not summarizer.is_summary_usable(english_summary):
            continue
        
        # Step 4: Translate to Chinese
        english_report_data_for_translation = {
            "summary": english_summary,
            "source_url": article_url,
            "reported_publication_date": verification_results.get("publication_date_str", "N/A"),
            "original_title": original_title
        }
        translation_output = translator.translate_and_restyle_to_chinese(english_report_data_for_translation)
        if not translator.is_translation_usable(translation_output):
            print(f"  Skipping: Chinese translation unusable (no valid title) for {article_url}")
            continue
        
        chinese_title = "中文标题失败"
        refined_chinese_report = "翻译失败"
        
        if translation_output:
            chinese_title = translation_output.get("chinese_title", chinese_title)
            refined_chinese_report = translation_output.get("refined_chinese_news_report", refined_chinese_report)
        
        final_news_reports.append({
            "news_id": len(final_news_reports) + 1,
            "original_title": original_title,
            "source_url": article_url,
            "source_method": source_method,
            "reported_publication_date": verification_results.get("publication_date_str", "N/A"),
            "verification_details": verification_results,
            "english_summary": english_summary,
            "chinese_title": chinese_title,
            "refined_chinese_news_report": refined_chinese_report,
            "processing_timestamp": datetime.now().isoformat()
        })
    
    dropped_count = tried_count - len(final_news_reports)
    if holiday_mode and dropped_count and notices is not None:
        notices.append(f"{dropped_count} of the {tried_count} stories tried were dropped by the later checks "
                       "(type, sensitive topics, summary or translation).")

    # Step 5: Save reports
    update_progress(90, "Saving reports to JSON...")
    saved_filepath = None
    if final_news_reports:
        output_filename_base = f"weekly_student_news_report_{start_date}_{end_date}"
        saved_filepath = file_manager.save_data_to_json(final_news_reports, output_filename_base)
        update_progress(95, f"Saved {len(final_news_reports)} reports")
    else:
        update_progress(95, "No reports generated")
        if notices is not None and school_profile.get("id") == 1:
            if not readable_count:
                notices.append(f"Could not extract article text from any of the {total_articles} candidates.")
            elif not suitable_count:
                notices.append(f"Read {readable_count} articles. None passed verification and filtering.")
            else:
                notices.append(f"{suitable_count} articles passed verification. Summary or translation failed.")
    
    run_end_time = datetime.now()
    update_progress(100, f"Completed in {run_end_time - run_start_time}")
    
    return saved_filepath, final_news_reports


def run_news_bot():
    """
    Main function to run the news bot workflow:
    1. Discover articles.
    2. For each article: fetch, verify.
    3. If verified, generate detailed English summary.
    4. Translate to Chinese (title, report) and then refine Chinese report.
    5. Save compiled reports to JSON.
    """
    run_start_time = datetime.now()
    print("===========================================")
    print("=== Project NEXUS - Student News Bot - Starting Run ===")
    print(f"=== Run timestamp: {run_start_time.isoformat()} ===")
    print("===========================================")
    
    # Initialize prompt logging
    prompt_log_file = prompt_logger.initialize_prompt_log()
    print(f"=== Prompt logging enabled: {prompt_log_file} ===")

    try:
        config.validate_config()
    except ValueError as e_config:
        print(f"CRITICAL Configuration Error: {e_config}")
        print("Bot run aborted.")
        return
    
    # Pick school to collect news from
    print(f"=== Please pick a school to collect news from: ===")
    schools_dict = school_config.SCHOOL_PROFILES
    for school, info in schools_dict.items():
        print(f"  {info['id']}: {info['school_name']}")
    choosen_school_id = int(input("Please enter the ID of the school you want to collect news from: "))
    choosen_school = list(schools_dict.values())[choosen_school_id - 1]   

    # Get and display the configured date range
    start_date, end_date = config.get_news_date_range()
    print(f"\n=== Collecting news from: {start_date} to {end_date} ===")
    if config.NEWS_START_DATE:
        print(f"=== Using custom start date from configuration ===")
    else:
        print(f"=== Using automatic date range (last {config.RECENCY_THRESHOLD_DAYS} days) ===")

    print("\n--- Step 1: Discovering Articles ---")
    discovered_articles = search_client.find_relevant_articles(choosen_school)

    if not discovered_articles:
        print("Info: No articles discovered from any source. Exiting.")
        print("=====================================")
        print(f"=== News Bot - Run Finished at {datetime.now().isoformat()} ===")
        print("=====================================")
        return

    print(f"Info: Discovered {len(discovered_articles)} potential articles overall.")

    final_news_reports = []
    processed_urls = set()
    articles_processed_count = 0

    print("\n--- Steps 2-4: Processing, Summarizing, Translating, and Refining Articles ---")
    for i, article_info in enumerate(discovered_articles):
        if len(final_news_reports) >= config.MAX_FINAL_REPORTS:
            print(f"Info: Reached maximum number of final reports ({config.MAX_FINAL_REPORTS}). Stopping further processing.")
            break

        articles_processed_count += 1
        original_title = article_info.get("title", "N/A")
        article_url = article_info.get("url")
        source_method = article_info.get("source_method", "Unknown")
        article_date = article_info.get("url_date", "N/A")

        print(f"\nProcessing article {articles_processed_count}/{len(discovered_articles)} (Source: {source_method}): '{original_title[:70]}...' ({article_url[:100]}...)")

        if not article_url or not article_url.startswith("http"):
            print(f"  Skipping: Invalid or missing URL ({article_url}).")
            continue
        
        if article_url in processed_urls:
            print(f"  Skipping: Already processed URL ({article_url[:100]}...).")
            continue
        processed_urls.add(article_url)

        # Step 2a: Fetch and extract text
        article_text = article_handler.read_discovered_article(article_info)
        if not article_text:
            print(f"  Skipping: Failed to fetch or extract text.")
            continue

        # Step 2b: Verify article
        verification_results = article_handler.verify_discovered_article(choosen_school, article_info, article_text)
        if not verification_results:
            print(f"  Skipping: Failed to get verification results.")
            continue
        
        print(f"  Verification: Date='{verification_results.get('publication_date_str')}', Status='{verification_results.get('is_recent')}', Rel='{verification_results.get('is_relevant')}', Type='{verification_results.get('article_type_assessment')}'")

        # Use the explicit is_within_range flag if available, otherwise check for "Within range" in status
        is_within_date_range = verification_results.get("is_within_range", False)
        if not is_within_date_range:
            # Fallback for compatibility
            is_within_date_range = "Within range" in verification_results.get("is_recent", "") or "Recent" in verification_results.get("is_recent", "")
        
        # Check if the article is suitable for summary
        # If the school allows event announcements like in UBC, then the article type can be Event/Announcement
        # Otherwise, the article type can only be News article
        # Official school pages publish their news as announcements, so accept those too.
        allow_events = bool(choosen_school.get("include_event_announcements")) or source_method == "school_news_scan"
        article_type = verification_results.get("article_type_assessment")
        allow_opinion = bool(choosen_school.get("include_opinion_blog"))
        is_suitable_for_summary = (
            is_within_date_range and
            verification_results.get("is_relevant") == "Relevant" and
            (
                article_type == "News article" or
                (allow_events and article_type == "Event/Announcement") or
                (allow_opinion and article_type == "Opinion/Blog")
            )
        )

        if not is_suitable_for_summary:
            print(f"  Skipping: Article not suitable for summary (Within Range: {is_within_date_range}, Rel: {verification_results.get('is_relevant')}, Type: {verification_results.get('article_type_assessment')}).")
            continue
        
        print(f"  Info: Article verified. Proceeding to English summarization.")

        # Step 3: Generate English summary
        english_summary = summarizer.generate_summary_with_gemini(choosen_school, article_text, article_url, original_title)
        if not summarizer.is_summary_usable(english_summary):
            print(f"  Skipping: Failed to generate English summary or summary invalid.")
            continue
        print(f"  Info: Successfully generated English summary.")

        # Step 4: Translate and Restyle to Chinese
        english_report_data_for_translation = {
            "summary": english_summary,
            "source_url": article_url,
            "reported_publication_date": verification_results.get("publication_date_str", "N/A"),
            "original_title": original_title
        }
        translation_output = translator.translate_and_restyle_to_chinese(english_report_data_for_translation)
        if not translator.is_translation_usable(translation_output):
            print(f"  Skipping: Chinese translation unusable (no valid title) for {article_url}")
            continue
        
        chinese_title = "中文标题失败"
        refined_chinese_report = "翻译失败"

        if translation_output:
            chinese_title = translation_output.get("chinese_title", chinese_title)
            refined_chinese_report = translation_output.get("refined_chinese_news_report", refined_chinese_report)
            
            log_msg = "  Info: Chinese translation processed."
            if "失败" in chinese_title or "failed" in chinese_title.lower(): log_msg += " Title gen issue."
            if "失败" in refined_chinese_report or "failed" in refined_chinese_report.lower(): log_msg += " Translation issue."
            print(log_msg)
        else:
            print(f"  Warning: Failed to get response from Chinese translation module.")

        final_news_reports.append({
            "news_id": len(final_news_reports) + 1,
            "original_title": original_title,
            "source_url": article_url,
            "source_method": source_method,
            "reported_publication_date": verification_results.get("publication_date_str", "N/A"),
            "verification_details": verification_results, 
            "english_summary": english_summary,
            "chinese_title": chinese_title, 
            "refined_chinese_news_report": refined_chinese_report,
            "processing_timestamp": datetime.now().isoformat()
        })

    # Step 5: Save the compiled news reports
    print("\n--- Step 5: Saving News Reports ---")
    if final_news_reports:
        # Include date range in filename for clarity
        output_filename_base = f"weekly_student_news_report_{start_date}_{end_date}"
        saved_filepath = file_manager.save_data_to_json(final_news_reports, output_filename_base)
        if saved_filepath:
            print(f"Successfully saved {len(final_news_reports)} news reports to {saved_filepath}")
        else:
            print("Error: Failed to save the news reports.")
    else:
        print("Info: No news reports were generated to save.")

    run_end_time = datetime.now()
    print("=====================================")
    print(f"=== Project NEXUS - Run Finished at {run_end_time.isoformat()} ===")
    print(f"=== Total Run Duration: {run_end_time - run_start_time} ===")
    print(f"=== Date Range Processed: {start_date} to {end_date} ===")
    print("=====================================")
    
    # Write footer to prompt log
    prompt_log_file = prompt_logger.get_prompt_log_file()
    if prompt_log_file:
        try:
            with open(prompt_log_file, 'a', encoding='utf-8') as f:
                f.write("\n" + "=" * 80 + "\n")
                f.write(f"Run completed: {run_end_time.isoformat()}\n")
                f.write(f"Total Run Duration: {run_end_time - run_start_time}\n")
                f.write(f"Date Range Processed: {start_date} to {end_date}\n")
                f.write(f"Total Prompts Logged: {prompt_logger.get_prompt_count()}\n")
                f.write(f"Total Articles Processed: {len(final_news_reports)}\n")
                f.write("=" * 80 + "\n")
            print(f"=== Prompt log saved: {prompt_log_file} ===")
        except Exception as e:
            print(f"Warning: Failed to write footer to prompt log: {e}")

if __name__ == '__main__':
    run_news_bot()
