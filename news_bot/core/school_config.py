SCHOOL_PROFILES = {
  "nyu": {
    "id": 1,
    "school_name": "New York University (NYU)",
    "school_location": "New York",
    "news_search": {"names": ["NYU", "New York University"], "country": "us"},  # holiday mode; first name is searched
    "domains": ["nyunews.com", "www.nyu.edu/news"],                    #  limit discoveries to allowed hostnames.
    "category_pages": ["https://nyunews.com/category/news/"],          #  Seed URLs for listing pages to crawl for article links.
    "archive_patterns": [
      "https://nyunews.com/{year}/{month:02d}/",
      "https://www.nyu.edu/about/news-publications/news/{year}/{month:02d}.html",
      "https://nyunews.com/news/{year}/{month:02d}/",
    ],
    # Official school news pages, used only when nyunews.com yields nothing usable (e.g. when
    # its Cloudflare challenge refuses automated visitors). www.nyu.edu itself is also
    # challenged, but these schools run their own sites.
    #   article_pattern: must match an article's full URL
    #   date: CSS selector for the publication date shown on a card
    #   card: CSS selector for the card; the one closest around a date is used
    #   skip (optional): cards containing this selector are ignored
    #   featured, featured_date (optional): stories pinned to the first page without a date,
    #     and the selector for the date on the story's own page
    "school_news_pages": [
      {"url": "https://engineering.nyu.edu/news",
       "article_pattern": r"https://engineering\.nyu\.edu/news/[^/?]+",
       "card": "div.row",
       "date": ".field--name-created time, .field--name-field-publication-date",
       # Short notes pointing to other outlets' stories, under those outlets' headlines.
       "skip": '.field--name-field-story-type:-soup-contains("Tandon in the Media")'},
      {"url": "https://steinhardt.nyu.edu/news",
       "article_pattern": r"https://steinhardt\.nyu\.edu/news/[^/?]+",
       "card": ".card-refresh__content",
       "date": "time",
       "featured": ".card--featured",
       "featured_date": ".page-header__posted-date"},
      {"url": "https://www.law.nyu.edu/news",
       "article_pattern": r"https://www\.law\.nyu\.edu/news/[^/?]+",
       "card": "article",
       "date": "time"},
      {"url": "https://publichealth.nyu.edu/events-news/news",
       "article_pattern": r"https://publichealth\.nyu\.edu/events-news/news/.+",
       "card": ".card__text",
       "date": ".card__sub .paragraph"},
      # Press releases only: Stern's other sections are mostly media-mention blurbs.
      # Releases from before late 2025 sit directly under /news/.
      {"url": "https://www.stern.nyu.edu/experience-stern/news/press-releases",
       "article_pattern": r"https://www\.stern\.nyu\.edu/experience-stern/news/(?:press-releases/)?[^/?]+",
       "card": ".news-teaser",
       "date": "time"},
    ],
    "validators": [r"/news/\d{4}/\d{2}/\d{2}/"],
    "selectors": {},  # site-specific main content selectors if needed
    "pse_sites": ["nyunews.com", "nyu.edu"],
    "prompt_context": {
      "audience_en": "Chinese international students at New York University (NYU)",
      "audience_zh": "纽约大学（NYU）的中国留学生",
    },
    "relevance_keywords": ["Chinese international students","NYU","New York student life","campus events"]
  },
  "emory": {
    "id": 2,
    "school_name": "Emory University",
    "school_location": "Atlanta",
    "news_search": {"names": ["Emory University", "Emory"], "country": "us"},  # holiday mode; first name is searched
    "domains": ["news.emory.edu", "www.emorywheel.com", "www.atlantamagazine.com", "atlantamagazine.com"],
    "category_pages": [
      # Monthly and root index are handled by emory_crawler; keep for completeness
      "https://news.emory.edu/stories/index.html",
      "https://www.emorywheel.com/category/news",
    ],
    "external_category_pages": [
      "https://www.atlantamagazine.com/newsculture-articles/",
    ],
    "archive_patterns": [
      # Emory monthly index pages
      "https://news.emory.edu/stories/{year}/{month:02d}/",
    ],
    "validators": [
      # Emory story detail URLs under a monthly path
      r"^https?://news\.emory\.edu/stories/\d{4}/\d{2}/[^/]+/story\.html$",
      # Optional: slug-embedded date like _DD-MM-YYYY
      r"_(\d{2})-(\d{2})-(\d{4})/story\.html$"
    ],
    "selectors": {},
    "pse_sites": ["news.emory.edu", "emorywheel.com", "atlantamagazine.com"],
    "prompt_context": {
      "audience_en": "Chinese international students at Emory University",
      "audience_zh": "埃默里大学的中国留学生",
    },
    "relevance_keywords": ["Emory University","Atlanta campus","students","international students","DEI at Emory"]
  },
  "ucd": {
    "id": 3,
    "school_name": "University of California, Davis",
    "school_location": "Davis",
    "news_search": {"names": ["UC Davis", "University of California, Davis"], "country": "us"},  # holiday mode; first name is searched
    "domains": ["www.ucdavis.edu", "ucdavis.edu", "leadership.ucdavis.edu", "theaggie.org"],
    "category_pages": [
      "https://www.ucdavis.edu/news/latest",
    ],
    "external_category_pages": [
      "https://theaggie.org",
      "https://leadership.ucdavis.edu/news",
    ],
    "archive_patterns": [
      # USC monthly index pages
      "https://news.emory.edu/stories/{year}/{month:02d}/",
    ],
    "validators": [r"/\d{4}/\d{2}/\d{2}/", r"/news/"],
    "selectors": {},
    "pse_sites": ["ucdavis.edu", "leadership.ucdavis.edu", "theaggie.org"],
    "prompt_context": {
      "audience_en": "Chinese international students at UC Davis",
      "audience_zh": "加州大学戴维斯分校的中国留学生",
    },
    "relevance_keywords": ["UC Davis","Davis campus","students","international students"]
  },
  "ubc": {
    "id": 4,
    "school_name": "University of British Columbia",
    "school_location": "Vancouver",
    "news_search": {"names": ["University of British Columbia", "UBC"], "country": "ca"},  # holiday mode; first name is searched
    "domains": ["news.ubc.ca", "ubctoday.ubc.ca", "ubyssey.ca"],
    "category_pages": [
      "https://ubctoday.ubc.ca/updates-news-and-stories",
      "https://news.ubc.ca/category/university-news/",
    ],
    "archive_patterns": [
      
      ],
    "validators": [r"/\d{4}/\d{2}/\d{2}/", r"/news/"],
    "selectors": {},
    "pse_sites": ["news.ubc.ca", "ubctoday.ubc.ca", "ubyssey.ca"],
    "prompt_context": {
      "audience_en": "Chinese international students at UBC",
      "audience_zh": "英属哥伦比亚大学的中国留学生",
    },
    "relevance_keywords": ["UBC","Vancouver campus","students","international students"],
    "include_event_announcements": True
  },
  "usc": {
    "id": 5,
    "school_name": "University of Southern California",
    "school_location": "Los Angeles",
    "news_search": {"names": ["University of Southern California", "USC"], "country": "us"},  # holiday mode; first name is searched
    "domains": ["news.usc.edu", "usc.edu", "www.uscannenbergmedia.com", "uscannenbergmedia.com"],
    "category_pages": ["https://www.uscannenbergmedia.com/pf/api/v3/content/fetch/story-feed-query"],
    "archive_patterns": [
      "https://www.uscannenbergmedia.com/allnews/",
    ],
    "validators": [r"/\d{4}/\d{2}/\d{2}/", r"/news/"],
    "selectors": {},
    "pse_sites": ["uscannenbergmedia.com"],
    "prompt_context": {
      "audience_en": "Chinese international students at USC",
      "audience_zh": "南加州大学的中国留学生",
    },
    "relevance_keywords": ["USC","Los Angeles campus","students","international students"]
  },
  "edin": {
    "id": 6,
    "school_name": "University of Edinburgh",
    "school_location": "Edinburgh",
    "news_search": {"names": ["University of Edinburgh", "Edinburgh University"], "country": "gb"},  # holiday mode; first name is searched
    "domains": [
      "www.ed.ac.uk",
      "ed.ac.uk",
      "www.edinburghlive.co.uk",
      "thetab.com",
      "www.expressandstar.com",
      "midlothianview.com",
      "projectscot.com",
    ],
    "category_pages": [
      "https://www.ed.ac.uk/news/latest?search_api_news_fulltext=&field_news_publication_date%5Bmin%5D={start_year}-{start_month:02d}-{start_day:02d}&field_news_publication_date%5Bmax%5D={end_year}-{end_month:02d}-{end_day:02d}",
      "https://thestudentnews.co.uk/category/news/",
    ],
    "external_category_pages": [
      "https://www.edinburghlive.co.uk/news/edinburgh-news/",
      "https://thetab.com/uk/edinburgh",
      "https://www.expressandstar.com/uk-news/",
      "https://www.midlothianview.com/news/",
      "https://projectscot.com",
    ],
    "archive_patterns": [
      ],
    "validators": [r"/\d{4}/\d{2}/\d{2}/", r"/news/"],
    "selectors": {},
    "pse_sites": [
      "ed.ac.uk",
      "edinburghlive.co.uk",
      "thetab.com",
      "expressandstar.com",
      "midlothianview.com",
      "projectscot.com",
    ],
    "prompt_context": {
      "audience_en": "Chinese international students at Edinburgh",
      "audience_zh": "爱丁堡大学的中国留学生",
    },
    "relevance_keywords": ["Edinburgh","Edinburgh campus","students","international students"],
    "include_opinion_blog": True
  }
}