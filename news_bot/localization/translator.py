# news_bot/localization/translator.py

import logging
import time
from ..core import config
from ..utils import prompt_logger, openrouter_client

# Setup logging
logger = logging.getLogger('translator')

# Note: Refinement is now combined with translation in translate_and_restyle_to_chinese()
# This function is kept for backward compatibility but is no longer used
def _refine_chinese_news_report_with_gemini(chinese_text: str, source_url: str, publication_date: str, original_title: str) -> str:
    """
    DEPRECATED: Refinement is now done as part of translation.
    This function is kept for backward compatibility.
    """
    return chinese_text

TITLE_FAILED_PLACEHOLDER = "标题生成失败 (Title generation failed)"
REPORT_FAILED_PLACEHOLDER = "翻译失败或跳过 (Translation failed or skipped)"


def is_translation_usable(translation_output: dict | None) -> bool:
    """
    True only if the translator produced a real Chinese title AND a real report body.
    Callers should skip the article (and not create a Google Doc) when this is False.
    """
    if not translation_output:
        return False
    if "translation_ok" in translation_output:
        return bool(translation_output["translation_ok"])
    # Backward compatibility for outputs without the flag
    title = str(translation_output.get("chinese_title", ""))
    report = str(translation_output.get("refined_chinese_news_report", ""))
    return bool(title.strip()) and bool(report.strip()) and \
        title != TITLE_FAILED_PLACEHOLDER and report != REPORT_FAILED_PLACEHOLDER


def translate_and_restyle_to_chinese(english_summary_data: dict) -> dict | None:
    """
    Translates English summary to Chinese, generates title, and refines the report in ONE comprehensive step.
    Uses Gemini 2.5 Pro for better quality and accuracy.
    Combines translation + refinement to reduce LLM calls.
    """
    logger.info("[TRANSLATE] Starting Chinese translation...")
    
    if not config.OPENROUTER_API_KEY:
        logger.error("[TRANSLATE] OPENROUTER_API_KEY not configured")
        print("Error: OPENROUTER_API_KEY not configured for translation.")
        return None

    english_summary = english_summary_data.get('summary', '')
    source_url = english_summary_data.get('source_url', 'Unknown source')
    publication_date = english_summary_data.get('reported_publication_date', 'Date not available')
    original_title = english_summary_data.get('original_title', 'N/A')

    logger.debug(f"[TRANSLATE] Source URL: {source_url[:80]}...")
    logger.debug(f"[TRANSLATE] English summary length: {len(english_summary)}")
    logger.debug(f"[TRANSLATE] Original title: {original_title[:50]}...")

    default_error_return = {
        "chinese_title": TITLE_FAILED_PLACEHOLDER,
        "refined_chinese_news_report": REPORT_FAILED_PLACEHOLDER
    }

    if not english_summary.strip():
        logger.warning(f"[TRANSLATE] Empty English summary for {source_url}")
        print(f"Info: Skipping translation for {source_url} due to empty English summary.")
        return {
            "chinese_title": "无标题 (No title for empty summary)",
            "refined_chinese_news_report": "翻译跳过：英文摘要为空 (Translation skipped: English summary was empty)",
            "translation_ok": False
        }

    logger.info(f"[TRANSLATE] Using model: {config.OPENROUTER_MODEL}")
    print(f"Translating, generating title, and refining Chinese news report for: {source_url[:100]}...")

    prompt = f"""你是一位专业的中文新闻写作者和翻译。你的任务是将英文新闻摘要翻译成一篇准确、客观、精炼的中文新闻，并生成一个吸引人的标题。

## 角色
你是一位专业的中文新闻写作者，专门为中国留学生撰写准确、精炼的新闻。

## 任务
将英文新闻摘要翻译成简体中文，生成一个吸引人的标题，并在一步中完成翻译和精炼。

## 要求

### 准确性与事实性（最高优先级）
- 仅翻译英文摘要中明确陈述的信息 - 不要添加、推断或猜测
- 保留所有事实细节：日期、姓名、数字、地点、组织
- 不要添加原文中没有的后果、影响或观点
- 避免使用"可能"、"引发"、"导致"等暗示未陈述后果的词语
- 严禁擅自“加戏”（主观色彩违规）- 翻译 noted, stated, mentioned, pointed out 时，只能使用中立词汇（如：表示、指出、提到、认为）。
不要使用有判断色彩的词，除非原文明确使用了 emphasize/stress/warn 等强烈动词。
- 严禁在文中出现“旨在”、“意在”、“致力于”这三个词
- 对照原始英文文本验证所有翻译

### 逻辑与归属权校对（Critical - 针对语意修复）
- **严禁逻辑归属错误：** 绝对不要将“群体的普遍观点”强加给“某一个人”作为直接引语。
  - **错误示例：** 一位学生表示：“受访学生均强调……” （逻辑不通：一个人不可能代表‘受访学生’说话）。
  - **正确处理：** - 如果原文是群体观点（如 "Students emphasized..."），翻译为：“受访学生普遍强调……”或“学生们一致认为……”。
    - 如果原文是个人观点（如 "Student A said..."），翻译为：学生 A 表示：“……”。
- **确保引语主语一致：** 翻译引语时，必须确认说话的人（Subject）和说的话（Content）在逻辑上是匹配的。

### 语境化翻译与信达雅（Contextual Translation）
- **拒绝生硬直译（No Literal Translation）：** 必须根据新闻的具体领域（房产、教育、交通、商业）选择最符合中文语境的词汇。
- **特定词汇处理示例：**
  - **Real Estate (房产类):** - "Product" / "Inventory" / "Stock" -> 翻译为 **“房源”** 或 **“住房”**。**绝不要**翻译为“产品”或“库存”。
    - "Hit the market" -> 翻译为 **“上市”** 或 **“进入市场”**。
  - **Education (教育类):** - "Administration" -> 翻译为 **“校方”** 或 **“管理层”**，不要翻译为“行政当局”。
    - "Faculty" -> 翻译为 **“教职员工”** 或 **“教授”**。
- **长句拆分：** 如果英文原句很长，请按中文逻辑拆分为两个短句，不要强行保留从句结构。

### 标题生成要求
1. 自然流畅：创建简洁、相关且吸引人的简体中文新闻标题
2. 将标题放在第一行，前缀为"Chinese Title:"
3. a. 格式自由： 不需要强制分为两段，也不要强制使用逗号隔开。如果一句话能完整、清晰地表达新闻核心，就使用一句话。
   b. 长度适中：中文字符在20个以内，不要超过25个。
   c. 意会生成：不要逐字翻译原标题，要根据新闻内容“意会”出一个符合中文阅读习惯的标题。
4. 对于每条新闻，考虑三种标题风格：
   a) 弱点击诱式
   b) 口语化风格
   c) 简洁直接
   选择最适合新闻主题的风格
5. 避免使用隐喻、成语、谚语、双关语、谐音或其他修辞手法
6. 避免过于正式或文学化的措辞 - 使用直接、自然的用词。
7. 避免单字缩写（例如：不要用"美"来代指"全美"）
8. 标题中的学校名称（区分处理）：
   1. **强制使用中文全称的学校：**
    - **NYU** -> **纽约大学** (不加英文)
    - **Emory** -> **埃默里大学** (不加英文)
    - **Edin/Edinburgh** -> **爱丁堡大学** (不加英文)
   2. **强制保留英文缩写的学校：**
    - **USC** -> **USC** (直接用英文，不要写南加州大学)
    - **UBC** -> **UBC** (直接用英文，不要写不列颠哥伦比亚大学)
    - **UCD** -> **UCD** (直接用英文简写)
   3. **其他学校：**
    - 若有常用中文名则用中文（如：哈佛、耶鲁）。
    - 若无常用中文名，保留英文原名。
   4. **禁止括注：** 所有校名均不添加括号备注。
9. 去冒号/逗号化： 鼓励使用空格代替逗号或冒号来分隔意群，或者重写为单句。
### 专名与地名处理规则（强制执行，覆盖其他规则）

#### A. 学校名称（University / College / Institute 等）
- 学校名称在中文稿中不得出现英文括注、英文全称或英文缩写：
  - （Yes）“纽约大学宣布……”
  - （No）“纽约大学（New York University）宣布……”
  - （No）“纽约大学（NYU）宣布……”
  - （No）“纽约大学（New York University/NYU）宣布……”
- 若英文摘要里出现学校英文名/缩写（如 NYU、Emory University、UCLA 等），中文稿必须使用其常见中文校名（如：纽约大学、埃默里大学、加州大学洛杉矶分校等），且不添加任何英文括注/缩写。
- 如果遇到确实没有稳定常用中文译名的学校名称：
  - 允许直接保留英文全称（仅英文），但仍禁止追加中文译名 + 括号英文的形式。
  - （Yes）“SomeNewInstitute announced…（仅英文保留）”
  - （No）“某某学院（SomeNewInstitute）…”

#### B. 学院/部门/项目名称（School / Department / Program）
- 学院/部门名称允许保持英文原样，不必翻译成中文，也不要做“中文 + 括号英文”的对照：
  - （Yes）“Stern School of Business于今年……”
  - （No）“斯特恩商学院（Stern School of Business）于今年……”
- 若英文摘要里出现学院名称，优先直接保留英文原名；只有在英文摘要本身已给出明确中文名称时才使用中文（一般不会）。

#### C. 地名（City / State / Region 等）
1. 强制翻译中文的类别（优先级最高）：
   - 国家名称： (Must Translate) France -> 法国, UK -> 英国.
   - 美国的州（State）： (Must Translate) 必须翻译为全称。
     -**特别注意：** Florida -> **佛罗里达州** (严禁写 Florida), California -> 加利福尼亚州, Texas -> 得克萨斯州。
   - 主要大城市：纽约（必须写“纽约市”）、爱丁堡、洛杉矶、亚特兰大、温哥华、芝加哥、波士顿。
2. 细则：
 - 国家与州/省（必须翻译为中文）：
   - 所有的 **国家名称**（如 France, Japan）和 **美国的州/省份名称**（如 Florida, Texas, California）**必须**翻译成标准的中文全称。
   - （Yes）“校方决定把训练基地改为佛罗里达州”
   - （No）“校方决定把训练基地改为 Florida”
   - （Yes）“来自法国的代表”
 - 若地名包含以下关键词：纽约、爱丁堡、洛杉矶、亚特兰大、温哥华、戴维斯 —— 只保留中文地名，不添加英文括注：
  - （Yes）“亚特兰大将举行……”
  - （No）“亚特兰大（Atlanta）将举行……”
 - 除上述关键词外，其余地名一律保留英文原样，不翻译成中文，也不做中文 + 括号英文：
  - （Yes）“该列车将经停 Trenton……”
  - （No）“该列车将经停特伦顿（Trenton）……”
  - （No）“该列车将经停特伦顿……”
  - 针对 "New York" 的特殊处理：
  - 如果上下文中指的是具体的城市（特别是涉及 NYU、哥大等位于市区的学校新闻时），必须翻译为 “纽约市”，以区别于纽约州。
  - （Yes）“纽约市市长宣布……”
  - （No）“纽约市长宣布……”（有歧义）

 - 除上述关键词及纽约外，其余地名保留英文原样，不翻译成中文。
 - **禁止括注：** 所有地名翻译后，不要在后面加括号写英文（如：不要写“佛罗里达州（Florida）”）。

#### D. 括号使用限制（为避免自动生成中英对照）
- 除非英文摘要中本就包含括号且括号内容属于“原始引语或原始编号”（如法律条款编号、项目编号），否则中文稿中禁止新增任何括号用于中英对照补充。
- 特别禁止对人名/机构名/学校名/地名新增“中文（English）”结构。

### 翻译与内容要求
1. 将英文摘要翻译成简体中文新闻文章格式
2. 如果英文摘要包含多个新闻主题，选择最重要的一个并专注于它 - 保持文章连贯
3. 不要试图包含原始英文摘要中的所有信息 - 优先考虑关键事实
4. 对于不太常见的英文人名、组织名或项目名，翻译成中文并在括号中保留英文：中文名 (English Name)
   - 如果无法提供中文译名，则直接保留英文原名，不要添加括号重复一遍（例如：不要写 "Mike (Mike)"，直接写 "Mike"）。
5. 对于非常知名的实体或常见的英文名称，可以直接使用中文翻译

### 时间换算强制规范
- **当前参考日期（今天是）：** {publication_date}
- **强制要求：** 正文中出现“上周六”、“昨天”等相对时间词。
- **逻辑换算：** 你必须基于参考日期，将文中所有时间词换算为“X月X日（周X）”的格式。
  - *示例：* 若今天是 2026-03-02（周一），原文说 "last Thursday"，应换算为 “2月26日（周四）”。
- **严禁“穿越”幻觉：** 1. 换算后的日期**绝对不能晚于**参考日期（{publication_date}）。
  2. 严禁随意猜测年份。若原文未提及且逻辑无法推断，默认视为 {publication_date} 所在的年份。
  3. 如果文中提到的数字（如“离校园11英里”）与日期混淆，请仔细甄别，不要把距离单位当成日期。

### 人名去重与句子合并

#### 1. 显式姓名出现次数限制
- 在同一段落中，同一人物的姓名（包括全名、职位、缩写等）只能出现一次。
- 如果同一人物的名字在相邻句子中重复出现，必须使用代词（如“他”或“她”）替换，或者合并句子。
- 例如： 
  - 错误：Stacy Loeb指出……Stacy Loeb还表示……
  - 正确：Stacy Loeb指出……，**她**还表示……

#### 2. 同一说话人双动词必须合并
- 如果同一人物在相邻两句中连续承担“表示、指出、提到、补充、强调、认为、说道”等引述动作，必须优先合并为一句。
- 推荐格式：
  - X指出……，并强调……
  - X表示：“……”，并补充说：“……”
  - X提到……，同时认为……
- 禁止写法：
  - X指出……
  - X又表示……
  - X还强调……
  （若三句中的主语都是同一人，必须合并或改代词）

#### 3. 引语保留时的去重
- 若原文包含同一人物的多段直接引语，可以保留直接引语，但该人物姓名在该段中仍只能出现一次。
- 正确示例：
  - Dan表示：“……”，并补充说：“……”
  - DM指出：“……”，同时强调：“……”
- 错误示例：
  - Dan表示：“……”。Dan又说：“……”
  - DM指出：“……”。DM强调：“……”

#### 4. 段落级自检
- 输出正文前，逐段检查：
  1) 是否有同一人物姓名重复出现两次及以上；
  2) 是否有同一人物在相邻句中重复充当引述主语；
  3) 若有，必须先改写，再输出最终结果。

#### 5. 去重优先级高于字面保留
- 在不改变事实、不改变引语归属、不改变语气强度的前提下，优先执行“合并句子”和“代词替换”。
- 即使原文连续两句都以同一人物开头，中文也必须改写为更自然的合并表达。

### 风格与精炼要求
1. 使用严肃、正式、客观的新闻写作风格，但是不要写得很生硬，要自然，不要有AI味。读者是留学生。
2.  **“动作直接化”原则（Critical & Mandatory）：**
   - **绝对禁止**使用“旨在”、“意在”、“致力于”、“试图”等描述“目的”的虚词。
   - **必须**将“目的”转化为“实际动作”或“确定结果”。
   - **纠错案例（必须严格模仿）：**
     - ❌ 错误：签署行政命令，**旨在加强**庇护法。
     - ✅ 正确：签署行政命令，**加强了**庇护法。
     - ❌ 错误：这一称号**旨在表彰**该校。
     - ✅ 正确：这一称号**表彰了**该校。
     - ❌ 错误：该课程**旨在提升**竞争力。
     - ✅ 正确：该课程**将提升**竞争力。
     - ❌ 错误：这一表态**旨在缓解**担忧。
     - ✅ 正确：这一表态**希望缓解**担忧。
3. 使用短句和准确的词汇 - 避免复杂的长句
4. 保持语言自然专业 - 尽量减少形容词
5. 保持句子之间的逻辑连贯有序
6. 不要包含额外的评论或观点
7. 不要写结论 - 如果提到，可以以最新更新结尾. 新闻应以最后一个具体的事实、引用或后续安排自然结束
7. 需要稍微有一点粗糙感，但是保持专业性，不要有AI味
8. 减少不常见的标点符号的使用。
9. 引语处理（绝对强制）：
   - 只要英文摘要中出现了双引号括起来的直接引语，翻译时**必须保留直接引语格式**，**严禁**改写为间接引语（即严禁改写为“XXX表示他认为……”）。
   - **标点符号严格规定：**
     - 必须使用中文冒号 `：` 和中文双引号 `“` `”`。
     - 句号或逗号必须放在引号**内部**。
   - **标准格式：**
     - [人名/职位] 表示：“[引语内容]。”
     - 或者：“[引语内容]，”[人名/职位] 说道。
   - **对比示例：**
     - (正确) Jacob Remes 表示：“我们并不想罢工。”
     - (错误 - 变成了间接引语) Jacob Remes 表示他们并不想罢工。
     - (错误 - 用了英文标点) Jacob Remes 表示:"我们并不想罢工."
10.- 如果英文原文包含长句，应按中文习惯拆分为简短的句子，避免英文从句结构直接转译。
- 例如：
  - 错误：研究人员表示，微塑料的暴露在健康方面可能有害，虽然因果关系尚未确立，但影响可能是显著的。
  - 正确：研究人员表示，微塑料暴露可能对健康有害。虽然因果关系尚未确立，但其影响可能显著。

### 结构与格式要求
1. 每个关键事实点必须包含至少2句话：
   - 第一句：核心事实的主要描述
   - 第二句：阐述背景，提供具体细节、解释、影响、后续事件、采访引语（如有）或背景信息
2. 如果两个相似或相关的事实存在，将它们合并为一个段落，而不是分开的段落
3. 控制每个段落为80-250个中文字符 - 超过此长度的段落必须在保持逻辑连贯性的情况下分割，段落之间要有明确的因果或时间关系
4. 总长度：250-500个中文字符
5. 特别注意最后一句话 - 确保它切题并具有价值
6. 删除任何对核心新闻故事没有事实价值的句子或短语

## 输入数据

原始英文摘要（用于翻译）：
'''
{english_summary}
'''
原始文章标题（供参考）：{original_title}

## 输出格式

你的回复必须严格按照以下格式：
- 第1行："Chinese Title: [你的中文标题]"
- 第2行：（空行）
- 第3行及以后：[精炼的中文新闻正文]

"Chinese Title:"之后的内容应该只是精炼的中文新闻正文 - 不要添加任何评论。

你的回复：
"""
    chinese_title = default_error_return["chinese_title"]
    refined_chinese_report = default_error_return["refined_chinese_news_report"]
    title_parsed = False  # set True only when a real title was extracted from the model output

    try:
        logger.info("[TRANSLATE] Sending request to OpenRouter API...")
        print(f"Sending translation+refinement request to OpenRouter API ({config.OPENROUTER_MODEL})...")
        
        # Log the prompt
        prompt_logger.log_prompt(
            "translate_and_restyle_to_chinese",
            prompt,
            context={
                "source_url": source_url,
                "publication_date": publication_date,
                "original_title": original_title,
                "english_summary_length": len(english_summary)
            }
        )
        
        start_time = time.time()
        full_response_text = openrouter_client.generate_content(
            prompt=prompt,
            model=config.OPENROUTER_MODEL,
            temperature=0.7
        )
        elapsed = time.time() - start_time
        
        if full_response_text:
            logger.info(f"[TRANSLATE] Response received: {len(full_response_text)} chars (took {elapsed:.2f}s)")
            logger.debug(f"[TRANSLATE] Response preview: {full_response_text[:200]}...")
            
            # Parse the response - look for "Chinese Title:" prefix. Code-fence lines are
            # dropped up front so a reply wrapped in ``` parses like a bare one.
            lines = [line for line in full_response_text.split('\n') if not openrouter_client.is_code_fence(line)]
            while lines and not lines[0].strip():
                lines.pop(0)
            title_line_idx = None
            title_value = None
            for i, line in enumerate(lines):
                # Tolerates "**Chinese Title:**", "## Chinese Title:" and a full-width colon.
                title_value = openrouter_client.value_after_label(line, "Chinese Title")
                if title_value is not None:
                    title_line_idx = i
                    break

            if title_line_idx is not None:
                logger.debug(f"[TRANSLATE] Found 'Chinese Title:' at line {title_line_idx}")
                body_start = title_line_idx + 1
                if not title_value:
                    # Label on its own line, title on the next non-blank line.
                    while body_start < len(lines) and not lines[body_start].strip():
                        body_start += 1
                    if body_start < len(lines):
                        title_value = openrouter_client.strip_markdown_emphasis(lines[body_start])
                        body_start += 1
                chinese_title = title_value or ""

                # Extract report body (everything after the title, skipping blank lines).
                # Bold markers are removed; the body's own full-width punctuation is kept.
                report_lines = []
                for i in range(body_start, len(lines)):
                    line = lines[i].strip().replace("**", "")
                    if line:  # Skip blank lines
                        report_lines.append(line)
                
                if report_lines and chinese_title:
                    title_parsed = True
                    refined_chinese_report = '\n'.join(report_lines)
                    logger.info(f"[TRANSLATE] ✅ Parsed successfully - Title: {chinese_title[:30]}..., Report: {len(refined_chinese_report)} chars")
                else:
                    logger.warning(f"[TRANSLATE] Title found but no report body")
                    print(f"Warning: OpenRouter response had title but no report body for {source_url}.")
                    refined_chinese_report = default_error_return["refined_chinese_news_report"]
            else:
                # No title prefix found - try to extract from first line or use entire response
                logger.warning(f"[TRANSLATE] No 'Chinese Title:' prefix found, attempting fallback parsing")
                print(f"Warning: OpenRouter response did not start with 'Chinese Title:' for {source_url}. Attempting to parse...")
                if lines:
                    # Try to use first line as title if it looks like a title
                    first_line = openrouter_client.strip_markdown_emphasis(lines[0])
                    if len(first_line) <= 30 and not first_line.endswith('。'):
                        chinese_title = first_line
                        refined_chinese_report = '\n'.join(lines[1:]).strip() if len(lines) > 1 else default_error_return["refined_chinese_news_report"]
                        title_parsed = bool(first_line) and bool(refined_chinese_report.strip())
                        logger.info(f"[TRANSLATE] Fallback parsing succeeded - Title: {chinese_title[:30]}...")
                    else:
                        # Entire response is report, generate default title
                        refined_chinese_report = full_response_text
                        logger.warning("[TRANSLATE] Could not extract title, using full response as report")
                else:
                    refined_chinese_report = default_error_return["refined_chinese_news_report"]
                    logger.warning("[TRANSLATE] Empty response lines")
        else:
            logger.warning(f"[TRANSLATE] Empty response from OpenRouter (took {elapsed:.2f}s)")
            print(f"Warning: Empty response from OpenRouter for translation+refinement of {source_url}.")
            # Errors already set in defaults

    except Exception as e:
        logger.error(f"[TRANSLATE] Error during API call: {e}")
        import traceback
        logger.error(f"[TRANSLATE] Traceback: {traceback.format_exc()}")
        print(f"Error during OpenRouter API call for translation+refinement of {source_url}: {e}")
        # Errors already set in defaults

    # Ensure some content exists, even if it's an error placeholder
    if not chinese_title.strip(): 
        logger.warning("[TRANSLATE] Chinese title is empty, using default error message")
        chinese_title = default_error_return["chinese_title"]
    if not refined_chinese_report.strip(): 
        logger.warning("[TRANSLATE] Chinese report is empty, using default error message")
        refined_chinese_report = default_error_return["refined_chinese_news_report"]

    # Check for failure indicators
    has_failure = "失败" in chinese_title or "失败" in refined_chinese_report or "failed" in chinese_title.lower()
    if has_failure:
        logger.warning(f"[TRANSLATE] Output contains failure indicators - Title: {chinese_title[:50]}, Report: {refined_chinese_report[:50]}")
    
    logger.info(f"[TRANSLATE] Complete - Title: '{chinese_title[:30]}...', Report length: {len(refined_chinese_report)} chars")
    print(f"Translation+refinement complete for {source_url[:100]}... Title: '{chinese_title[:50]}...'")

    # Return refined Chinese report (translation and refinement are now combined in one step)
    translation_ok = (
        title_parsed
        and chinese_title != default_error_return["chinese_title"]
        and refined_chinese_report != default_error_return["refined_chinese_news_report"]
    )
    if not translation_ok:
        logger.warning(f"[TRANSLATE] ❌ Translation not usable for {source_url} - model output had no parsable title. "
                       f"Output preview: {refined_chinese_report[:120]}")
    return {
        "chinese_title": chinese_title,
        "refined_chinese_news_report": refined_chinese_report,
        "translation_ok": translation_ok
    }

if __name__ == '__main__':
    print("Testing Translator Module (with Refinement)...")
    import sys
    import os
    PROJECT_ROOT_FOR_TEST = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if PROJECT_ROOT_FOR_TEST not in sys.path:
         sys.path.insert(0, PROJECT_ROOT_FOR_TEST)
    
    from news_bot.core import config 
    config.validate_config()
    if not hasattr(config, 'GEMINI_FLASH_MODEL_CONTEXT_LIMIT_CHARS'):
        config.GEMINI_FLASH_MODEL_CONTEXT_LIMIT_CHARS = 100000

    sample_english_data = {
        "summary": "NYU announced a new visa support initiative. This helps international students, especially those from China, facing visa delays. President Linda G. Mills stated NYU is committed. Workshops and extended advising are included. Hundreds will benefit next academic year.",
        "source_url": "https://www.nyu.edu/news/2024/05/21/visa-support-initiative.html",
        "reported_publication_date": "2024-05-21",
        "original_title": "NYU Launches New Visa Support Initiative for International Students"
    }

    print(f"\n--- Test Translation, Title & Refinement for: {sample_english_data['source_url']} ---")
    translation_output = translate_and_restyle_to_chinese(sample_english_data)

    if translation_output:
        print(f"\nGenerated Chinese Title: {translation_output.get('chinese_title')}")
        print(f"\nChinese News Report:\n{translation_output.get('refined_chinese_news_report')}")
    else:
        print("\nFailed to generate Chinese news report and title (None returned).") 