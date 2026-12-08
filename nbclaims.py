"""Check that the numbers a notebook's prose states actually appear in its code outputs."""

import argparse
import html
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

NUMBER = re.compile(
    r"(?<![\w.])-?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d{1,3})?(?!\d|\.\d)"
)
# A number right after one of these is a label, not a result: "Step 2", "Figure 3", "ResNet-50".
LABEL_BEFORE = re.compile(
    r"(?i)(?:\b(?:step|cell|fig|figure|table|section|sec|part|phase|chapter|appendix"
    r"|eq|equation|line|stage|experiment|version|item)\.?\s*|#\s*|[a-z]-)$"
)
# Ordinals ("2nd"), compound modifiers ("5-fold"), and interval levels ("95% CI") are not results.
LABEL_AFTER = re.compile(r"(?:st|nd|rd|th)\b|-[A-Za-z]|\s?%\s*(?:CI|confidence|credible|prediction)\b")
PERCENT_AFTER = re.compile(r"\s?(?:%|percent\b)")
SUPPORTED, APPROXIMATE, UNSUPPORTED = "SUPPORTED", "APPROXIMATE", "UNSUPPORTED"


def blank(pattern, text, flags=0):
    """Replace matches with spaces, keeping newlines, so offsets and line numbers survive."""
    return re.sub(pattern, lambda m: re.sub(r"[^\n]", " ", m.group()), text, flags=flags)


def clean_markdown(text):
    text = text.replace("\u2212", "-")  # unicode minus sign
    text = blank(r"```.*?```|~~~.*?~~~|<!--.*?-->", text, re.DOTALL)
    text = blank(r"`[^`\n]*`", text)
    text = blank(r"\]\([^)]*\)|https?://\S+|</?[A-Za-z][^>\n]*>", text)
    text = blank(r"\[\^?[\d,\s\-\u2013]+\]", text)  # citations [3], [1, 4], [^2]
    text = blank(r"\d{4}-\d{2}-\d{2}|\b\d{1,2}:\d{2}(?::\d{2})?\b", text)  # dates, times
    return blank(r"(?m)^\s*(?:#+\s*\d+(?:\.\d+)*\.?|\d+[.)])\s", text)  # list and heading numbers


def clean_html(text):
    text = blank(r"<(script|style|pre|code)\b.*?</\1>", text, re.DOTALL | re.IGNORECASE)
    return clean_markdown(html.unescape(text))


def to_decimal(raw):
    return Decimal(raw.replace(",", ""))


def find_claims(text, where):
    """Yield every number in cleaned prose that reads like a stated result."""
    for m in NUMBER.finditer(text):
        before, after = text[max(0, m.start() - 20) : m.start()], text[m.end() :]
        if LABEL_BEFORE.search(before) or LABEL_AFTER.match(after):
            continue
        value = to_decimal(m.group())
        percent = bool(PERCENT_AFTER.match(after))
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        if line_end == -1:
            line_end = len(text)
        lo, hi = max(line_start, m.start() - 35), min(line_end, m.end() + 20)
        words = text[lo:hi].split()
        # Drop words cut in half by the window edges.
        if lo > 0 and not text[lo - 1].isspace():
            words = words[1:]
        if hi < len(text) and not text[hi].isspace():
            words = words[:-1]
        yield {
            **where,
            "line": text.count("\n", 0, m.start()) + 1,
            "text": m.group() + ("%" if percent else ""),
            "context": " ".join(words),
            "value": value,
            "percent": percent,
            # Small integers and years are usually counts or dates; report them only when they match.
            "incidental": not percent
            and "," not in m.group()
            and value == value.to_integral_value()
            and value.as_tuple().exponent >= 0
            and (abs(value) < 10 or 1900 <= value <= 2100),
        }


def output_texts(cell):
    for out in cell.get("outputs", []):
        if out.get("output_type") == "stream":
            yield "".join(out.get("text", ""))
        elif out.get("output_type") in ("execute_result", "display_data"):
            data = out.get("data", {})
            yield "".join(data.get("text/plain", ""))
            if "text/html" in data:  # pandas tables
                page = re.sub(
                    r"<(script|style)\b.*?</\1>",
                    " ",
                    "".join(data["text/html"]),
                    flags=re.DOTALL | re.IGNORECASE,
                )
                yield html.unescape(re.sub(r"<[^>]+>", " ", page))


def output_numbers(cells):
    """Every number in every code cell's outputs, as (cell index, output line, raw text, value)."""
    found = []
    for i, cell in enumerate(cells):
        if cell.get("cell_type") != "code":
            continue
        for text in output_texts(cell):
            for line in text.splitlines():
                for m in NUMBER.finditer(line):
                    found.append((i, " ".join(line.split()), m.group(), to_decimal(m.group())))
    return found


def compare(claim, raw, out):
    """Return (status, note) if this output value backs the claim, else None."""
    c = claim["value"]
    # A claim written as 0.94 covers anything that rounds to it: half a unit in its last place.
    half = Decimal(1).scaleb(c.as_tuple().exponent) / 2
    if out == c:
        return SUPPORTED, None
    if abs(out - c) <= half:
        return APPROXIMATE, f"output {raw} rounds to {claim['text']}"
    if claim["percent"] and abs(out.scaleb(2) - c) <= half:
        return APPROXIMATE, f"output {raw} is a fraction, stated as {claim['text']}"
    return None


def check_claim(claim, outputs, cells):
    position = claim.get("cell", float("inf")) - 1  # write-up claims come after every cell
    best = None
    for i, line, raw, out in outputs:
        result = compare(claim, raw, out)
        if result is None:
            continue
        # Prefer an output that came before the claim, then an exact match, then the earliest cell.
        key = (i > position, result[0] != SUPPORTED, i)
        if best is None or key < best[0]:
            best = (key, result, i, line)
    claim = {k: v for k, v in claim.items() if k != "incidental"}
    claim["value"] = str(claim["value"])
    if best is None:
        return {**claim, "status": UNSUPPORTED, "note": "no code output contains this number", "early": False}
    (early, _, _), (status, note), i, line = best
    if early:
        extra = f"stated before cell {i + 1}, which printed it"
        note = f"{note}; {extra}" if note else extra
    return {
        **claim,
        "status": status,
        "note": note,
        "early": early,
        "match": {"cell": i + 1, "cell_id": cells[i].get("id"), "output": line},
    }


def check(notebook_path, writeup_paths=()):
    try:
        nb = json.loads(Path(notebook_path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{notebook_path}: not valid JSON ({e})") from None
    if not isinstance(nb, dict) or not isinstance(nb.get("cells"), list):
        raise ValueError(f"{notebook_path}: not an nbformat 4 notebook (no 'cells' list)")  # noqa: TRY004
    cells = nb["cells"]
    claims = []
    for i, cell in enumerate(cells):
        if cell.get("cell_type") == "markdown":
            where = {"source": str(notebook_path), "cell": i + 1, "cell_id": cell.get("id")}
            claims += find_claims(clean_markdown("".join(cell.get("source", ""))), where)
    for path in writeup_paths:
        text = Path(path).read_text(encoding="utf-8")
        cleaner = clean_html if Path(path).suffix.lower() in (".html", ".htm") else clean_markdown
        claims += find_claims(cleaner(text), {"source": str(path)})

    outputs = output_numbers(cells)
    results = []
    for claim in claims:
        result = check_claim(claim, outputs, cells)
        if not (claim["incidental"] and result["status"] == UNSUPPORTED):
            results.append(result)
    counts = {s: sum(r["status"] == s for r in results) for s in (SUPPORTED, APPROXIMATE, UNSUPPORTED)}
    counts["early"] = sum(bool(r.get("early")) for r in results)
    warnings = [] if outputs else ["no numbers in any code output; was the notebook executed?"]
    return {"notebook": str(notebook_path), "claims": results, "summary": counts, "warnings": warnings}


def render(report):
    order = {UNSUPPORTED: 0, APPROXIMATE: 1, SUPPORTED: 2}
    lines = [f"nbclaims: {report['notebook']}", ""]
    for r in sorted(report["claims"], key=lambda r: order[r["status"]]):
        where = f"cell {r['cell']}" if "cell" in r else f"{Path(r['source']).name}:{r['line']}"
        lines.append(f'{r["status"]:<12} {where:<10} {r["text"]:<9} "{r["context"]}"')
        if "match" in r:
            lines.append(f"{'':<23} cell {r['match']['cell']} output: {r['match']['output'][:70]}")
        if r.get("note"):
            lines.append(f"{'':<23} {r['note']}")
    s = report["summary"]
    total = s[SUPPORTED] + s[APPROXIMATE] + s[UNSUPPORTED]
    lines += [
        "",
        (
            f"{total} claim{'s' * (total != 1)}: {s[SUPPORTED]} supported, {s[APPROXIMATE]} approximate, "
            f"{s[UNSUPPORTED]} unsupported, {s['early']} stated before their output"
        ),
    ]
    lines += [f"warning: {w}" for w in report["warnings"]]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="nbclaims",
        description="Check that numbers stated in a notebook's markdown appear in its code outputs.",
    )
    parser.add_argument("notebook", help="path to an executed .ipynb file")
    parser.add_argument(
        "--writeup",
        action="append",
        default=[],
        metavar="FILE",
        help="also check a markdown or HTML write-up against the notebook's outputs (repeatable)",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        report = check(args.notebook, args.writeup)
    except (OSError, ValueError) as e:  # ValueError covers bad JSON and undecodable text
        parser.error(str(e))
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if report["summary"][UNSUPPORTED] else 0


if __name__ == "__main__":
    sys.exit(main())
