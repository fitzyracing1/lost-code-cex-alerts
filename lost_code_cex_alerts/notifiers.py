"""Notification emitters: alerts.json, RSS 2.0 feed.xml, Markdown digest.md, webhook payloads.

Everything is written to local files. Webhook payloads are only formatted (generic JSON,
Discord-style embeds, Slack-style blocks); nothing is sent unless a caller explicitly
asks to POST to a URL.
"""
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import format_datetime, parsedate_to_datetime
from datetime import datetime, timezone
from xml.dom import minidom

from .detector import SEVERITIES, SEVERITY_RANK, sort_alerts

DISCLAIMER = ("Informational only: factual observations of public GitHub repositories. "
              "Not financial or trading advice.")


def _iso_to_dt(s):
    if not s:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_alert_log(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("alerts", []) if isinstance(data, dict) else list(data)


def merge_alerts(existing, new):
    seen = {a["id"] for a in existing}
    out = list(existing)
    for a in new:
        d = a.to_dict() if hasattr(a, "to_dict") else dict(a)
        if d["id"] not in seen:
            out.append(d)
            seen.add(d["id"])
    return out


def write_alerts_json(path, alerts, generated_at, meta=None):
    counts = {s: sum(1 for a in alerts if a["severity"] == s) for s in SEVERITIES}
    doc = {"generated_at": generated_at, "disclaimer": DISCLAIMER, "count": len(alerts),
           "by_severity": counts}
    doc.update(meta or {})
    doc["alerts"] = list(alerts)
    _write(path, json.dumps(doc, indent=2, sort_keys=False) + "\n")
    return doc


def primary_link(a):
    links = a.get("links") or {}
    for k in ("compare", "commit", "release", "previous_commit", "branches", "repo"):
        if links.get(k):
            return links[k]
    return "https://github.com/%s" % a["repo"]


def build_rss(alerts, generated_at, title="lost-code-cex-alerts", link="https://github.com/fitzyracing1/lost-code-cex-alerts",
              description=None):
    rss = ET.Element("rss", {"version": "2.0"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = title
    ET.SubElement(ch, "link").text = link
    ET.SubElement(ch, "description").text = description or (
        "Public informational alerts about lost code and codebase changes in GitHub repositories "
        "of CEX-listed tokens. " + DISCLAIMER)
    ET.SubElement(ch, "language").text = "en-us"
    ET.SubElement(ch, "lastBuildDate").text = format_datetime(_iso_to_dt(generated_at), usegmt=True)
    ET.SubElement(ch, "generator").text = "lost-code-cex-alerts"
    ordered = sorted(alerts, key=lambda a: (_iso_to_dt(a.get("observed_at")), -SEVERITY_RANK.get(a["severity"], 9)),
                     reverse=True)
    for a in ordered:
        item = ET.SubElement(ch, "item")
        ET.SubElement(item, "title").text = "[%s] %s" % (a["severity"], a["title"])
        ET.SubElement(item, "link").text = primary_link(a)
        desc = "%s Token: %s (%s). Repository: %s. Listed on: %s." % (
            a["summary"], a["symbol"], a["token_name"], a["repo"], ", ".join(a.get("cexs") or []) or "n/a")
        extra = ["%s: %s" % (k, v) for k, v in sorted((a.get("links") or {}).items())]
        if extra:
            desc += " Links: " + " | ".join(extra)
        ET.SubElement(item, "description").text = desc
        g = ET.SubElement(item, "guid", {"isPermaLink": "false"})
        g.text = "lost-code-cex-alerts:%s" % a["id"]
        ET.SubElement(item, "pubDate").text = format_datetime(_iso_to_dt(a.get("observed_at")), usegmt=True)
        ET.SubElement(item, "category").text = a["event_type"]
        ET.SubElement(item, "category").text = "severity:%s" % a["severity"]
        ET.SubElement(item, "category").text = "token:%s" % a["symbol"]
        for c in a.get("cexs") or []:
            ET.SubElement(item, "category").text = "cex:%s" % c
    rough = ET.tostring(rss, encoding="utf-8")
    pretty = minidom.parseString(rough).toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")
    return pretty


def write_feed(path, alerts, generated_at, **kw):
    text = build_rss(alerts, generated_at, **kw)
    _write(path, text)
    return text


def validate_rss(path_or_text, is_text=False):
    """Parse RSS and check required elements. Returns (ok, message, item_count)."""
    try:
        if is_text:
            raw = path_or_text
        else:
            with open(path_or_text, "rb") as fh:
                raw = fh.read()
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        return False, "XML parse error: %s" % exc, 0
    if root.tag != "rss" or root.get("version") != "2.0":
        return False, "root is not <rss version=\"2.0\">", 0
    ch = root.find("channel")
    if ch is None:
        return False, "missing channel", 0
    for req in ("title", "link", "description"):
        if ch.find(req) is None:
            return False, "channel missing %s" % req, 0
    items = ch.findall("item")
    for it in items:
        for req in ("title", "link", "guid", "pubDate"):
            el = it.find(req)
            if el is None or not (el.text or "").strip():
                return False, "item missing %s" % req, len(items)
        try:
            parsedate_to_datetime(it.find("pubDate").text)
        except (TypeError, ValueError):
            return False, "bad pubDate", len(items)
    return True, "valid RSS 2.0", len(items)


def _md(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


def build_digest(alerts, generated_at, heading="lost-code-cex-alerts digest", notes=None):
    lines = ["# %s" % heading, "", "Generated: %s" % generated_at, "", "> %s" % DISCLAIMER, ""]
    counts = {s: sum(1 for a in alerts if a["severity"] == s) for s in SEVERITIES}
    lines.append("Alerts: %d (%s)" % (len(alerts), ", ".join("%s %d" % (s, counts[s]) for s in SEVERITIES)))
    lines.append("")
    for n in notes or []:
        lines.append("- %s" % n)
    if notes:
        lines.append("")
    if not alerts:
        lines.append("No alerts.")
        lines.append("")
    for sev in SEVERITIES:
        group = [a for a in sort_alerts(alerts) if a["severity"] == sev]
        if not group:
            continue
        lines.append("## %s (%d)" % (sev, len(group)))
        lines.append("")
        for a in group:
            lines.append("### %s - %s (%s)" % (a["event_type"], a["symbol"], a["repo"]))
            lines.append("")
            lines.append("- Token: %s (%s)" % (a["symbol"], a["token_name"]))
            lines.append("- Listed on: %s" % (", ".join(a.get("cexs") or []) or "n/a"))
            lines.append("- Repository: [%s](%s)" % (a["repo"], (a.get("links") or {}).get("repo", "https://github.com/%s" % a["repo"])))
            lines.append("- Observed: %s" % a.get("observed_at", ""))
            lines.append("- What happened: %s" % _md(a["summary"]))
            links = ["[%s](%s)" % (k, v) for k, v in sorted((a.get("links") or {}).items()) if k != "repo"]
            if links:
                lines.append("- Links: %s" % ", ".join(links))
            lines.append("- Alert id: `%s`" % a["id"])
            lines.append("")
    return "\n".join(lines)


def write_digest(path, alerts, generated_at, **kw):
    text = build_digest(alerts, generated_at, **kw)
    _write(path, text)
    return text


def webhook_generic(alerts, generated_at):
    return {"source": "lost-code-cex-alerts", "generated_at": generated_at, "disclaimer": DISCLAIMER,
            "count": len(alerts), "alerts": list(alerts)}


_DISCORD_COLORS = {"CRITICAL": 0xB00020, "HIGH": 0xE65100, "MEDIUM": 0xF9A825, "INFO": 0x1565C0}


def webhook_discord(alerts, generated_at):
    embeds = []
    for a in sort_alerts(alerts)[:10]:
        embeds.append({
            "title": ("[%s] %s" % (a["severity"], a["title"]))[:256],
            "description": a["summary"][:4000],
            "url": primary_link(a),
            "color": _DISCORD_COLORS.get(a["severity"], 0x1565C0),
            "timestamp": a.get("observed_at") or generated_at,
            "fields": [
                {"name": "Token", "value": "%s (%s)" % (a["symbol"], a["token_name"]), "inline": True},
                {"name": "Listed on", "value": (", ".join(a.get("cexs") or []) or "n/a")[:1024], "inline": True},
                {"name": "Repository", "value": a["repo"], "inline": True},
            ],
            "footer": {"text": DISCLAIMER[:2048]},
        })
    return {"username": "lost-code-cex-alerts", "content": "%d alert(s)" % len(alerts), "embeds": embeds}


def webhook_slack(alerts, generated_at):
    blocks = [{"type": "header", "text": {"type": "plain_text", "text": "lost-code-cex-alerts: %d alert(s)" % len(alerts)}}]
    for a in sort_alerts(alerts)[:20]:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": (
            "*[%s] %s*\n%s\nToken: %s | Listed on: %s | Repo: <%s|%s> | <%s|details>" % (
                a["severity"], a["title"], a["summary"], a["symbol"], ", ".join(a.get("cexs") or []) or "n/a",
                (a.get("links") or {}).get("repo", ""), a["repo"], primary_link(a)))[:3000]}})
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": DISCLAIMER}]})
    return {"text": "lost-code-cex-alerts: %d alert(s)" % len(alerts), "blocks": blocks}


WEBHOOK_FORMATS = {"generic": webhook_generic, "discord": webhook_discord, "slack": webhook_slack}


def post_webhook(url, payload, timeout=15):
    """POST a JSON payload. Only call this when the user explicitly passed a webhook URL."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "lost-code-cex-alerts"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status
