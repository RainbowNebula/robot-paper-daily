#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
arXiv 机器人领域论文汇总 - HTML 生成器
优化版：标题无虚线，总结列更大，只用 icon
"""

import json
import re
import sys
import argparse
import logging
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from urllib.parse import quote

# -------------------------- 日志配置 --------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler()]
)
# -------------------------- 默认配置 --------------------------
DEFAULT_JSON_PATH = "arxiv_cs_ro_papers_final.json"
DEFAULT_TEMPLATE_PATH = "template.html"
DEFAULT_OUTPUT_PATH = "index.html"
DEFAULT_RECENT_DAYS = 5

# -------------------------- 评分解析修复 --------------------------
# 兼容：
# 分数：5分
# 分数： 5分
# 分数: 5分
# 【相关性】分数： 5分
# 评分：5
# 相关性评分：5/5
LLM_SCORE_PATTERN = re.compile(
    r"(?:【?\s*相关性\s*】?\s*)?"
    r"(?:相关性\s*)?(?:评分|分数)"
    r"\s*[：:]\s*\**\s*([1-5])\s*\**\s*(?:分|/5)?",
    re.IGNORECASE,
)

# -------------------------- 工具函数 --------------------------

def html_escape(text: str, preserve_newlines: bool = False) -> str:
    """转义 HTML 特殊字符"""
    if not text:
        return ""
    text = str(text)
    text = (text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;")
                .replace("'", "&#39;"))
    if not preserve_newlines:
        text = text.replace("\n", " ")
    return text

def extract_arxiv_id(url: str) -> str:
    """从 arXiv 链接中提取论文 ID"""
    if not url:
        return ""
    patterns = [
        r'arxiv\.org/abs/([\w\.]+)',
        r'arxiv\.org/pdf/([\w\.]+)',
    ]
    for pattern in patterns:
        match = re.search(pattern, url, re.IGNORECASE)
        if match:
            return match.group(1).replace(".pdf", "")
    return ""

def get_first_author(authors_str: str) -> str:
    """提取第一作者姓名"""
    if not authors_str:
        return "未知作者"
    first = authors_str.split(",")[0].strip()
    if "et al" in authors_str.lower():
        return first
    if ";" in authors_str:
        first = authors_str.split(";")[0].strip().split(",")[0].strip()
    return first if first else "未知作者"

def get_recent_dates(limit: int = 5) -> List[str]:
    """获取最近 N 天的日期列表"""
    dates = []
    for i in range(limit):
        date = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        dates.append(date)
    return dates

def get_recent_data_dates(date_papers: Dict, limit: int = 5) -> List[str]:
    """获取 JSON 中最近 N 个实际有论文数据的日期"""
    dates = [
        date for date, papers in date_papers.items()
        if papers and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date)
    ]
    dates.sort(reverse=True)
    return dates[:limit]

def parse_score_from_summary(summary: str) -> int:
    """当历史 llm_score 无效时，从 llm_summary 中重新解析评分"""
    if not summary:
        return 0

    match = LLM_SCORE_PATTERN.search(str(summary))
    if not match:
        return 0

    try:
        score = int(match.group(1))
    except (TypeError, ValueError):
        return 0

    return score if 1 <= score <= 5 else 0

def get_effective_score(paper: Dict) -> int:
    """优先使用 llm_score；无效时从 llm_summary 回退解析"""
    score = paper.get("llm_score", 0)

    try:
        score = int(score)
    except (TypeError, ValueError):
        score = 0

    if 1 <= score <= 5:
        return score

    return parse_score_from_summary(paper.get("llm_summary", ""))

def generate_stars_html(score: int) -> str:
    """生成星星评分 HTML"""
    if not isinstance(score, int) or not (1 <= score <= 5):
        return '<span class="stars">-</span>'
    filled = "★" * score
    empty = "☆" * (5 - score)
    return f'<span class="stars" title="相关性评分：{score}/5">{filled}{empty}</span>'

# 🔧 修改 生成论文行：标题无虚线，总结列只用 icon
def generate_trend_chart(date_papers: Dict, days: int = 30) -> str:
    """生成最近一个月每日发文数量的宽幅条形趋势图（内联 SVG，无外部依赖）"""
    valid = sorted(
        d for d in date_papers
        if date_papers[d] and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)
    )
    if not valid:
        return ""

    end = datetime.strptime(valid[-1], "%Y-%m-%d")
    start = end - timedelta(days=days - 1)
    counts = []
    for i in range(days):
        day = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        counts.append((day, len(date_papers.get(day, []))))

    max_count = max(c for _, c in counts) or 1
    W, H = 1200, 250
    pad_l, pad_r, pad_t, pad_b = 46, 16, 42, 46
    plot_w = W - pad_l - pad_r
    plot_h = H - pad_t - pad_b
    n = len(counts)
    slot = plot_w / n
    bar_w = slot * 0.62

    parts = [
        f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="最近一个月每日发文数量趋势图" style="display:block">',
        f'<text x="{pad_l}" y="24" font-size="15" font-weight="bold" fill="#333">'
        f'📈 最近一个月 arXiv cs.RO 每日发文数量（{start.strftime("%Y-%m-%d")} ~ {end.strftime("%Y-%m-%d")}）</text>',
    ]

    for g in range(5):
        gy = pad_t + plot_h - plot_h * g / 4
        gv = round(max_count * g / 4)
        parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{W - pad_r}" y2="{gy:.1f}" '
            f'stroke="#e8e8e8" stroke-width="1"/>'
            f'<text x="{pad_l - 6}" y="{gy + 4:.1f}" font-size="10" fill="#999" '
            f'text-anchor="end">{gv}</text>'
        )

    latest_day = valid[-1]
    for i, (day, c) in enumerate(counts):
        cx = pad_l + i * slot + slot / 2
        if c > 0:
            bh = plot_h * c / max_count
            by = pad_t + plot_h - bh
            color = "#ff7043" if day == latest_day else "#4a6cf7"
            parts.append(
                f'<rect x="{cx - bar_w / 2:.1f}" y="{by:.1f}" width="{bar_w:.1f}" '
                f'height="{bh:.1f}" rx="2" fill="{color}">'
                f'<title>{day}：{c} 篇</title></rect>'
                f'<text x="{cx:.1f}" y="{by - 5:.1f}" font-size="10" fill="#555" '
                f'text-anchor="middle">{c}</text>'
            )
        label_color = "#ff7043" if day == latest_day else "#999"
        parts.append(
            f'<text x="{cx:.1f}" y="{pad_t + plot_h + 18}" font-size="9.5" '
            f'fill="{label_color}" text-anchor="middle">{day[5:]}</text>'
        )

    parts.append("</svg>")
    return (
        '<div class="trend-chart" style="background:#fff;border-radius:12px;'
        'padding:14px 16px;margin:0 0 18px;box-shadow:0 2px 8px rgba(0,0,0,0.06)">'
        + "".join(parts)
        + "</div>"
    )


def generate_paper_row(paper: Dict) -> str:
    """生成单篇论文的表格行 HTML"""
    title = html_escape(paper.get("title", "未知标题"))
    authors = paper.get("authors", "未知作者")
    first_author = html_escape(get_first_author(authors))
    comment = html_escape(paper.get("comment", ""))
    pdf_link = paper.get("pdf_link", "")
    code = paper.get("code", "")
    abs_link = paper.get("arxiv_abs_link", "")
    llm_summary = paper.get("llm_summary", "")

    # 修复：历史数据里 llm_score=0 时，从 summary 回退解析
    llm_score = get_effective_score(paper)

    llm_error = paper.get("llm_error", "")

    # 🔹 准备悬浮总结（用于 title 属性）
    summary_for_tooltip = ""
    if llm_summary and llm_summary != "大模型总结失败" and llm_summary.strip():
        clean_summary = re.sub(r'<[^>]+>', '', llm_summary)
        clean_summary = clean_summary.replace('"', "'").replace('\n', ' ')
        summary_for_tooltip = clean_summary[:200] + "..." if len(clean_summary) > 200 else clean_summary

    # 🔹 标题 HTML（无虚线，正常显示）
    if summary_for_tooltip:
        title_html = f'<span class="title-with-tooltip" title="{html_escape(summary_for_tooltip)}">{title}</span>'
    else:
        title_html = f'<span>{title}</span>'

    # 🔹 资源列：PDF + Code + Comment（带文字）
    resource_parts = []

    if pdf_link:
        resource_parts.append(
            f'<a class="resource-tag pdf" href="{html_escape(pdf_link)}" target="_blank" rel="noopener">📄 PDF</a>'
        )
        arxiv_number = pdf_link.split("/")[-1]
        alpha_link = f"https://www.alphaxiv.org/zh/overview/{arxiv_number}" # 2603.24844
        resource_parts.append(
            f'<a class="resource-tag alphaxiv" href="{html_escape(alpha_link)}" target="_blank" rel="noopener">🧠 AlphaXiv</a>'
        )

    if code and code.strip():
        code_list = [c.strip() for c in code.split(",") if c.strip()]
        for i, c in enumerate(code_list):
            resource_parts.append(
                f'<a class="resource-tag code" href="{html_escape(c)}" target="_blank" rel="noopener">🔗 Code{i+1}</a>'
            )

    if comment and comment != "":
        resource_parts.append(
            f'<details class="resource-comment">'
            f'<summary>📝 备注</summary>'
            f'<small>{comment}</small>'
            f'</details>'
        )

    resource_html = "<br>".join(resource_parts) if resource_parts else '<span style="color:#6c757d">-</span>'

    # 🔹 评分
    stars_html = generate_stars_html(llm_score)

    # 🔹 LLM 总结列（只用 icon📋）
    if llm_error and llm_error.strip():
        summary_content = f'{html_escape(llm_summary)}<br><small style="color:#dc3545">⚠️ {html_escape(llm_error)}</small>'
    elif llm_summary and llm_summary != "大模型总结失败" and llm_summary.strip():
        summary_content = html_escape(llm_summary, preserve_newlines=True)
    else:
        summary_content = "暂无总结"

    if summary_content and summary_content != "暂无总结":
        # 🔹 只用 icon，无文字
        summary_html = f'<details class="summary-details" title="点击查看详情"><summary>📋</summary><small>{summary_content}</small></details>'
    else:
        summary_html = '<span style="color:#6c757d;font-size:0.85rem">-</span>'

    # 🔹 表格行：5 列
    return f'''<tr>
        <td class="title-cell">{title_html}</td>
        <td class="author-cell">{first_author}</td>
        <td class="resource-cell">{resource_html}</td>
        <td class="score-cell" style="text-align:center">{stars_html}</td>
        <td class="summary-cell">{summary_html}</td>
    </tr>'''

def generate_date_section(date: str, papers: List[Dict], is_latest: bool, anchor_id: str) -> str:
    """生成单个日期区块的 HTML"""
    paper_count = len(papers)
    date_display = f"{date}（{paper_count}篇论文）"

    # 修复：排序也使用回退后的有效评分
    sorted_papers = sorted(papers, key=get_effective_score, reverse=True)

    # 🔹 表格头：5 列
    table_header = '''<table>
        <!-- 添加 colgroup 明确指定每列宽度 -->
        <colgroup>
            <col style="width: 25%">  <!-- Title -->
            <col style="width: 15%">   <!-- Authors -->
            <col style="width: 10%">   <!-- Resources -->
            <col style="width: 10%">   <!-- Relevance -->
            <col style="width: 40%">  <!-- Summary -->
        </colgroup>
        <thead>
            <tr>
                <th>标题</th>
                <th>作者</th>
                <th>资源</th>
                <th>相关性</th>
                <th>总结</th>
            </tr>
        </thead>
        <tbody>'''
    table_rows = "\n".join(generate_paper_row(p) for p in sorted_papers)
    table_footer = "</tbody></table>"

    if is_latest:
        content_style = "display: block;"
        arrow = "▼"
    else:
        content_style = "display: none;"
        arrow = "▶"

    return f'''<div class="date-section" id="{anchor_id}">
    <div class="date-header">
        <span>{date_display}</span>
        <span class="arrow">{arrow}</span>
    </div>
    <div class="date-content" style="{content_style}">
        {table_header}
        {table_rows}
        {table_footer}
    </div>
</div>'''

def generate_nav_links(valid_dates: List[str], date_papers: Dict) -> str:
    """生成顶部日期导航链接 HTML"""
    links = []
    for date in valid_dates:
        count = len(date_papers.get(date, []))
        display = f"{date}（{count}篇）"
        anchor_id = f"date-{date.replace('-', '')}"
        links.append(f'<a href="#{anchor_id}">{display}</a>')
    return " | ".join(links)

def json_to_html(json_path: str, output_path: str, template_path: str) -> bool:
    """主函数：读取 JSON，填充模板，生成 HTML"""

    # 1. 读取 JSON 数据
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            date_papers = json.load(f)
        if not date_papers:
            logging.error("JSON 文件中无论文数据")
            return False
        logging.info(f"✓ 已加载 {len(date_papers)} 个日期的数据")
    except FileNotFoundError:
        logging.error(f"JSON 文件不存在：{json_path}")
        return False
    except json.JSONDecodeError as e:
        logging.error(f"JSON 解析失败：{e}")
        return False
    except Exception as e:
        logging.error(f"读取 JSON 失败：{e}")
        return False

    # 2. 读取 HTML 模板
    try:
        with open(template_path, "r", encoding="utf-8") as f:
            template = f.read()
        logging.info(f"✓ 已加载模板：{template_path}")
    except Exception as e:
        logging.error(f"读取模板失败：{e}")
        return False

    # 3. 筛选最近几天有数据的日期
    # 修复：按 JSON 中实际有数据的日期取最近 5 个，避免周末少显示
    valid_dates = get_recent_data_dates(date_papers, DEFAULT_RECENT_DAYS)

    if not valid_dates:
        logging.warning(f"⚠️ 最近 {DEFAULT_RECENT_DAYS} 个数据日期内无有效论文数据")
        valid_dates = []

    latest_date = valid_dates[0] if valid_dates else None
    total_papers = sum(len(date_papers[d]) for d in valid_dates)

    logging.info(f"✓ 将生成包含 {total_papers} 篇论文的 HTML 页面（最近{len(valid_dates)}个数据日期）")

    # 4. 生成日期导航
    nav_links_html = generate_nav_links(valid_dates, date_papers) if valid_dates else "<span style='color:#6c757d'>暂无数据</span>"

    # 5. 生成各日期区块
    date_sections_html = []
    for date in valid_dates:
        anchor_id = f"date-{date.replace('-', '')}"
        is_latest = (date == latest_date)
        section_html = generate_date_section(date, date_papers[date], is_latest, anchor_id)
        date_sections_html.append(section_html)

    # 6. 准备替换字典
    replacements = {
        "total_papers": str(total_papers),
        "nav_links": nav_links_html,
        "trend_chart": generate_trend_chart(date_papers),
        "date_sections": "\n".join(date_sections_html),
        "latest_anchor_id": f"date-{latest_date.replace('-', '')}" if latest_date else ""
    }

    # 使用 replace() 避免 CSS 花括号冲突
    try:
        html_content = template
        for key, value in replacements.items():
            placeholder = "{" + key + "}"
            html_content = html_content.replace(placeholder, str(value))
        logging.info("✓ 模板变量替换完成")
    except Exception as e:
        logging.error(f"模板替换失败：{e}")
        return False

    # 7. 保存 HTML 文件
    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        logging.info(f"✓ HTML 页面已生成：{output_path}")
        return True
    except Exception as e:
        logging.error(f"保存 HTML 失败：{e}")
        return False

# -------------------------- 命令行入口 --------------------------
def main():
    parser = argparse.ArgumentParser(
        description="arXiv 机器人论文汇总 - HTML 生成器",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument("--json", default=DEFAULT_JSON_PATH,
                        help=f"JSON 数据文件路径 (默认：{DEFAULT_JSON_PATH})")
    parser.add_argument("--template", default=DEFAULT_TEMPLATE_PATH,
                        help=f"HTML 模板文件路径 (默认：{DEFAULT_TEMPLATE_PATH})")
    parser.add_argument("--output", default=DEFAULT_OUTPUT_PATH,
                        help=f"输出 HTML 文件路径 (默认：{DEFAULT_OUTPUT_PATH})")

    args = parser.parse_args()
    logging.info("🚀 开始生成 HTML 页面...")
    logging.info(f"   数据源：{args.json}")
    logging.info(f"   模板：{args.template}")
    logging.info(f"   输出：{args.output}")

    success = json_to_html(args.json, args.output, args.template)

    if success:
        abs_path = os.path.abspath(args.output)
        logging.info(f"✨ 生成成功！请用浏览器打开：file:///{abs_path}")
        return 0
    else:
        logging.error("❌ 生成失败，请检查日志")
        return 1


if __name__ == "__main__":
    sys.exit(main())
