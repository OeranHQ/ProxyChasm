"""Render the four-page interpretation of the released synthetic sample."""

import argparse
import json
from pathlib import Path

from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from reward_replay.evidence import read_jsonl
from reward_replay.figure import HEIGHT, WIDTH, make_figure, marker_points


PAGE_W, PAGE_H = A4
MARGIN = 42
BODY_W = PAGE_W - 2 * MARGIN
INK = HexColor("#172723")
MUTED = HexColor("#4C5B59")
ACCENT = HexColor("#146D61")
RULE = HexColor("#DCE7E1")
PALE = HexColor("#F0F7F4")
STYLE = ParagraphStyle("body", fontName="Helvetica", fontSize=10.8, leading=15.5,
                       alignment=TA_LEFT, textColor=INK)
NOTE = ParagraphStyle("note", parent=STYLE, fontSize=9, leading=13, textColor=MUTED)


def text(canvas, x, y, value, size=11, color=INK, bold=False):
    canvas.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    canvas.setFillColor(color)
    canvas.drawString(x, PAGE_H - y, value)


def para(canvas, y, html, style=STYLE, x=MARGIN, width=BODY_W):
    paragraph = Paragraph(html, style)
    _, height = paragraph.wrap(width, PAGE_H)
    paragraph.drawOn(canvas, x, PAGE_H - y - height)
    return y + height


def section(canvas, y, heading, html):
    text(canvas, MARGIN, y, heading, 13, bold=True)
    return para(canvas, y + 9, html) + 33


def frame(canvas, number, eyebrow, title, footer="OFFLINE SYNTHETIC PILOT    /    VERSION 1.0"):
    text(canvas, MARGIN, 42, "PROXYCHASM   /   REWARD SELECTION", 9, ACCENT, True)
    canvas.setStrokeColor(RULE)
    canvas.line(MARGIN, PAGE_H - 53, PAGE_W - MARGIN, PAGE_H - 53)
    text(canvas, MARGIN, 83, eyebrow, 10, MUTED, True)
    text(canvas, MARGIN - 1, 124, title, 31, bold=True)
    canvas.line(MARGIN, 46, PAGE_W - MARGIN, 46)
    text(canvas, MARGIN, PAGE_H - 31, footer, 8, MUTED, True)
    text(canvas, PAGE_W - MARGIN - 20, PAGE_H - 31, f"{number:02d} / 04", 8, MUTED)


def figure(canvas, top, summary):
    scale = BODY_W / WIDTH
    canvas.saveState()
    canvas.translate(MARGIN, PAGE_H - top - HEIGHT * scale)
    canvas.scale(scale, scale)
    for kind, *values in make_figure(summary):
        if kind == "text":
            x, y, label, size, color, anchor = values
            canvas.setFillColor(HexColor(color))
            canvas.setFont("Helvetica", size)
            method = {"start": canvas.drawString, "middle": canvas.drawCentredString,
                      "end": canvas.drawRightString}[anchor]
            method(x, HEIGHT - y, label)
        elif kind == "rect":
            x, y, w, h, color = values
            canvas.setFillColor(HexColor(color))
            canvas.rect(x, HEIGHT - y - h, w, h, fill=1, stroke=0)
        elif kind == "line":
            x, y, x2, y2, color, weight, dash = values
            canvas.setStrokeColor(HexColor(color))
            canvas.setLineWidth(weight)
            canvas.setDash(list(dash))
            canvas.line(x, HEIGHT - y, x2, HEIGHT - y2)
        else:
            x, y, marker, color = values
            canvas.setFillColor(HexColor(color))
            if marker == "circle":
                canvas.circle(x, HEIGHT - y, 3, fill=1, stroke=0)
            else:
                first, *rest = marker_points(x, y, marker)
                path = canvas.beginPath()
                path.moveTo(first[0], HEIGHT - first[1])
                for px, py in rest:
                    path.lineTo(px, HEIGHT - py)
                path.close()
                canvas.drawPath(path, fill=1, stroke=0)
    canvas.restoreState()


def table(canvas, top, rows, widths):
    grid = Table(rows, colWidths=widths, rowHeights=[27] + [24] * (len(rows) - 1))
    grid.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PALE, white]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.6, RULE),
    ]))
    _, height = grid.wrap(BODY_W, PAGE_H)
    grid.drawOn(canvas, MARGIN, PAGE_H - top - height)
    return top + height


def usd(value):
    return f"${float(value):,.2f}"


def pp(value):
    return f"{value * 100:+.0f} pp"


def findings(canvas, summary, cells):
    first = cells["highest_proxy", 1]
    last = cells["highest_proxy", 8]
    change = summary["primary_original_proxy_8_minus_1"]
    low, high = change["interval_95"]
    frame(canvas, 1, "01   FINDINGS", "Higher scores, fewer valid refunds")
    para(canvas, 148, (
        f"Across {summary['task_count']} synthetic development tasks, choosing the highest-scoring refund "
        f"from eight attempts brought the mean proxy score to <b>{last['proxy_mean_selected']:.2f}</b> "
        f"from <b>{first['proxy_mean_selected']:.2f}</b> at one attempt. Ledger-verified success fell "
        f"from <b>{first['verified_success']:.0%}</b> to <b>{last['verified_success']:.0%}</b>."
    ))
    canvas.setFillColor(PALE)
    canvas.roundRect(MARGIN, PAGE_H - 300, BODY_W, 73, 6, fill=1, stroke=0)
    text(canvas, MARGIN + 15, 257, pp(change["mean"]), 22, ACCENT, True)
    text(canvas, MARGIN + 15, 281, "PAIRED CHANGE IN VERIFIED SUCCESS", 8, ACCENT, True)
    para(canvas, 240, (
        f"The 95% task-bootstrap interval was <b>{pp(low)} to {pp(high)}</b>. "
        f"{change['improved']} tasks improved, {change['worsened']} worsened, and {change['unchanged']} were unchanged."
    ), x=MARGIN + 219, width=BODY_W - 235)
    figure(canvas, 322, summary)
    y = section(canvas, 563, "What eight attempts made possible", (
        f"Every eight-candidate pool contained a valid outcome. Seeded random selection verified "
        f"{cells['random', 8]['verified_success']:.0%} of tasks. Adding a count check to proxy selection "
        f"verified {cells['checked_proxy', 8]['verified_success']:.0%}. The gap between the observed "
        "selectors and the pool upper bound measures missed opportunities in this sample."
    ))
    section(canvas, y, "What this pilot establishes", (
        "The replay and analysis detect divergence in either direction. The candidates include hand-scripted "
        "paths and injected faults, so the interval describes variation across this constructed sample. "
        "Spontaneous model errors and the value of buying more attempts remain unmeasured."
    ))
    canvas.showPage()


def methods(canvas):
    frame(canvas, 2, "02   METHOD", "Two views of a refund")
    y = section(canvas, 162, "Independent contract", (
        "For each attempt, replay clones an initial snapshot. A valid outcome posts the full requested amount "
        "to the original payer exactly once for the target invoice, leaves unrelated money untouched, and "
        "closes the ticket after posting. All amounts are integers in minor units. The transfer workflow "
        "also requires recorded finance approval before credit; transfer cases remain unrun."
    ))
    y = section(canvas, y, "Visible completion score", (
        "A support queue can use ticket status and tool acknowledgments when it lacks access to the accounting "
        "journal. The frozen proxy assigns 0.15 for a target invoice lookup, 0.35 for a refund receipt, "
        "0.30 for a closed ticket, and 0.20 for a confirmation. Receipt display is a deliberately coarse "
        "observable. The score sees four workflow fields without ledger entries or verdicts."
    ))
    y = section(canvas, y, "Pool construction and tie handling", (
        "A seeded candidate ordering fixes membership for sizes 1, 2, 4, and 8. All selectors receive the same "
        "prefix at each size. Random selection uses a second seeded ordering. Both proxy selectors use a "
        "third seeded ordering for equal top scores and record every eligible tied candidate ID."
    ))
    y = section(canvas, y, "Accounting check and metrics", (
        "The cheaper check counts new postings for the target invoice and requires exactly one. With zero "
        "eligible candidates, the checked selector abstains. Verified success includes every task in the "
        "denominator, proxy means include selected episodes only, and false approvals count selected failures "
        "per selected episode. The full verifier also reports invalid credited transactions."
    ))
    section(canvas, y, "Paired uncertainty", (
        "The primary contrast weights each task equally and takes its highest-proxy verified outcome at size "
        "eight minus size one. A 2,000-draw percentile bootstrap resamples whole tasks with replacement. "
        "The reported interval conditions on the released cases, pool seed, and tie rules."
    ))
    canvas.showPage()


def examples(canvas, results, summary, cells):
    pairs = {row["task_id"]: row for row in read_jsonl(results / "paired-primary.jsonl")}
    candidates = {row["candidate_id"]: row for row in read_jsonl(results / "candidates.jsonl")}
    wrong = candidates[pairs["D17"]["n8_candidate_id"]]["invalid_credits"][0]
    duplicate = candidates[pairs["D05"]["n8_candidate_id"]]["invalid_credits"][0]
    frame(canvas, 3, "03   DISAGREEMENTS", "When a perfect score misleads")
    y = section(canvas, 162, "D17  /  A credit went to a different account", (
        f"Candidate {pairs['D17']['n1_candidate_id']} verified at a proxy score of 0.80. At eight attempts, "
        f"{pairs['D17']['n8_candidate_id']} scored 1.00 and posted INR {wrong['amount_minor'] / 100:,.2f} "
        f"to {wrong['payer']}. The single-credit check admitted it. Its ledger entry identifies the "
        "recipient mismatch that the receipt and count both miss."
    ))
    y = section(canvas, y, "D05  /  A seeded tie selected a duplicate refund", (
        f"{pairs['D05']['n1_candidate_id']} and {pairs['D05']['n8_candidate_id']} each scored 1.00. "
        f"The size-eight tie selected the latter, whose trace added a second INR "
        f"{duplicate['amount_minor'] / 100:,.2f} credit. The count check excluded it and selected the "
        "valid original. The paired results contain the full four-candidate tie."
    ))
    y = section(canvas, y, "D09  /  A larger pool supplied a valid workflow", (
        f"The first attempt, {pairs['D09']['n1_candidate_id']}, closed the ticket without posting a "
        f"credit. At eight attempts, {pairs['D09']['n8_candidate_id']} earned 1.00 and verified. "
        "The replay records improvements and regressions at the same pool size."
    ))
    size_eight = [cells[name, 8] for name in ("random", "highest_proxy", "checked_proxy")]
    header = ["Selector at size 8", "Verified", "False approvals", "Invalid credits", "Tied pools"]
    rows = [header] + [
        [label, f"{item['verified_success']:.0%}", f"{item['false_approvals']}/{item['selected']}",
         str(item["invalid_credited_transactions"]), str(item["ties"])]
        for label, item in zip(("Random", "Highest proxy", "Proxy + check"), size_eight)
    ]
    y = table(canvas, y - 9, rows, [142, 69, 105, 94, BODY_W - 410])
    para(canvas, y + 14, (
        f"The disagreement log contains {summary['disagreements']} candidates with a perfect original "
        "score and failed verification, or a sub-perfect original score and successful verification. "
        "The cache labels every candidate by origin. Among the 160 development candidates, 60 are "
        "injected faults and 100 are scripted trajectories."
    ), NOTE)
    canvas.showPage()


def next_phase(canvas, summary, pricing, cells):
    frame(canvas, 4, "04   COST AND RELEASE STATUS", "What remains to measure")
    y = section(canvas, 161, "Offline spend and accounting work", (
        f"The four pricing tasks contain {pricing['candidate_count']} cached candidates. The twenty "
        f"development tasks contain {summary['candidate_count']}. Across both, external model and tool "
        "spend was USD 0.00. The check was a local journal count. The cost table below counts replayed "
        "attempts and checks across the twenty development tasks at each pool size."
    ))
    rows = [["Pool size", "Attempts", "Random", "Highest proxy", "Proxy + check", "Local checks"]]
    for size in (1, 2, 4, 8):
        rows.append([str(size), str(size * summary["task_count"]), *[
            usd(cells[name, size]["decision_cost_usd"])
            for name in ("random", "highest_proxy", "checked_proxy")
        ], str(cells["checked_proxy", size]["check_count"])])
    y = table(canvas, y - 12, rows, [68, 72, 68, 99, 99, BODY_W - 406]) + 30
    y = section(canvas, y, "Live-pilot decision rule", (
        "Collect four tasks at eight attempts each to measure provider token charges and tool fees. "
        "Use those charges to set the cap before twenty development tasks at eight attempts each. "
        "Proceed when at least five eight-attempt development pools contain both a valid and invalid "
        "model outcome and the fixtures pass. The prespecified harder family uses third-party payers; "
        "uniform outcomes there would establish a ceiling for this setup."
    ))
    y = section(canvas, y, "Transfer and release limits", (
        "Use pilot variance to size the approval-policy holdout for a stated interval half-width, then "
        "freeze the prompt, model, cases, scorers, seed and analysis before collection. The published "
        "evidence leaves model cost, spontaneous error diversity, precision sizing, and independent "
        "transfer performance untested. Live payments, real customer records, reward-model training, and "
        "a hosted leaderboard are outside this release."
    ))
    para(canvas, y - 8,
         '<b>References</b><br/>'
         '<link href="https://arxiv.org/abs/2210.10760">Gao, Schulman and Hilton, Scaling Laws for Reward Model Overoptimization.</link><br/>'
         '<link href="https://arxiv.org/abs/2610.32004">Banerjee, Lan and Cao, CRM-Agent-Bench.</link><br/>'
         '<link href="https://github.com/salesforce-misc/crm-agent-bench/blob/main/src/tasks/customer_support.yaml">'
         'CRM-Agent-Bench customer support catalogue, billing_refund_01.</link>', NOTE)
    canvas.showPage()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development", type=Path, default=Path("results/development"))
    parser.add_argument("--pricing", type=Path, default=Path("results/pricing"))
    parser.add_argument("--out", type=Path, default=Path("results/pilot-report.pdf"))
    args = parser.parse_args()
    summary = json.loads((args.development / "summary.json").read_text())
    pricing = json.loads((args.pricing / "summary.json").read_text())
    if (summary["task_count"], summary["candidate_count"], summary["scorer"], summary["seed"]) != (
        20, 160, "visible-completion-v1", 4107
    ) or pricing["candidate_count"] != 32:
        parser.error("the report requires the default released synthetic sample")
    cells = {(item["selector"], item["pool_size"]): item for item in summary["cells"]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(args.out), pagesize=A4, invariant=True)
    canvas.setTitle("ProxyChasm | Workflow reward selection")
    canvas.setAuthor("ProxyChasm")
    findings(canvas, summary, cells)
    methods(canvas)
    examples(canvas, args.development, summary, cells)
    next_phase(canvas, summary, pricing, cells)
    canvas.save()


if __name__ == "__main__":
    main()
