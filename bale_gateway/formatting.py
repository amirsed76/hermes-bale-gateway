"""Convert Telegram wire formatting to readable Bale text, preserving code data.

Bale does not document parse_mode. Decode at the API boundary, including calls
made by inherited approval, picker, streaming and notification implementations.
Input without an explicit parse_mode is already plain and is left untouched.
"""
from html.parser import HTMLParser
import re


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag == "a":
            self.links.append((dict(attrs).get("href", ""), len(self.parts)))

    def handle_endtag(self, tag):
        if tag == "a" and self.links:
            href, start = self.links.pop()
            label = "".join(self.parts[start:])
            if href.startswith(("https://", "http://")) and label != href:
                self.parts.append(f" ({href})")

    def handle_data(self, data):
        self.parts.append(data)


def _link_at(text, start):
    """Read an MDV2 link, respecting escaped brackets/parentheses."""
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "]" and text[i:i + 2] == "](" :
            j, depth = i + 2, 1
            while j < len(text):
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "(": depth += 1
                if text[j] == ")": depth -= 1
                if depth == 0:
                    label = markdown_v2_to_text(text[start + 1:i])
                    url = re.sub(r"\\([\\)])", r"\1", text[i + 2:j])
                    suffix = f" ({url})" if url.startswith(("https://", "http://")) and url != label else ""
                    return label + suffix, j + 1
                j += 1
            break
        i += 1
    return None


def markdown_v2_to_text(text):
    out, i = [], 0
    while i < len(text):
        char = text[i]
        if char == "\\" and i + 1 < len(text):
            # Telegram permits escaping ASCII 1..126. Ordinary escapes have
            # already been doubled by format_message; consume exactly one layer.
            if 1 <= ord(text[i + 1]) <= 126:
                out.append(text[i + 1]); i += 2; continue
        if char == "`":
            fence = "```" if text.startswith("```", i) else "`"
            i += len(fence)
            if fence == "```":
                newline = text.find("\n", i)
                if newline >= 0: i = newline + 1
            while i < len(text) and not text.startswith(fence, i):
                if text[i] == "\\" and i + 1 < len(text) and text[i + 1] in "\\`":
                    out.append(text[i + 1]); i += 2
                else:
                    out.append(text[i]); i += 1
            if text.startswith(fence, i): i += len(fence)
            continue
        if char == "[":
            link = _link_at(text, i)
            if link:
                rendered, i = link; out.append(rendered); continue
        if char in "*_~" or text.startswith("||", i):
            i += 2 if text.startswith("||", i) else 1
            continue
        if char == ">" and (i == 0 or text[i - 1] == "\n"):
            i += 1
            if i < len(text) and text[i] == " ": i += 1
            continue
        out.append(char); i += 1
    return "".join(out)


def render_text(text, parse_mode=None):
    mode = str(parse_mode or "").lower()
    if mode == "markdownv2":
        return markdown_v2_to_text(text)
    if mode == "html":
        parser = _HTMLText()
        parser.feed(text)
        parser.close()
        return "".join(parser.parts)
    if mode:
        raise ValueError(f"Unsupported outgoing parse mode: {mode}")
    return text
