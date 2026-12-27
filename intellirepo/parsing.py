"""Line-addressable passages and source structure for the initial corpus."""

import ast
import re


TOKEN = re.compile(r"[A-Za-z0-9_./-]+")
MARKDOWN_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
MARKDOWN_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$")
MARKDOWN_UNDERLINE = re.compile(r"^ {0,3}(=+|-+)\s*$")
CONFIG_ELEMENT = re.compile(r"^\s*(\[[^\]]+\]|[\w.\"'-]+\s*[:=])")


def lines(text: str) -> list[str]:
    return text.removesuffix("\n").split("\n") if text else []


def exact_terms(text: str) -> list[str]:
    return sorted({value for token in TOKEN.findall(text) if (value := token.strip("./-")) and len(value) <= 200})


def passages(text: str):
    source = lines(text)
    for start in range(0, len(source), 20):
        end = min(start + 24, len(source))
        excerpt = "\n".join(source[start:end])
        yield start + 1, end, excerpt, exact_terms(excerpt)
        if end == len(source):
            break


def _python(text: str, kind: str) -> list[dict]:
    nodes = []

    def walk(node: ast.AST, enclosing: str = "", in_class: bool = False) -> None:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = f"{enclosing}.{node.name}" if enclosing else node.name
            if isinstance(node, ast.ClassDef):
                category = "class"
                signature = None
            else:
                category = "method" if in_class else "function"
                signature = f"{node.name}({ast.unparse(node.args)})"
                if node.returns is not None:
                    signature += f" -> {ast.unparse(node.returns)}"
            entry = {"kind": category, "name": name, "start": node.lineno, "end": node.end_lineno}
            if signature is not None:
                entry["signature"] = signature
            if kind == "test" and category in {"function", "method"} and node.name.startswith("test"):
                entry["test"] = True
            nodes.append(entry)
            enclosing, in_class = name, category == "class"
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            nodes.append({"kind": "import", "name": ast.unparse(node), "start": node.lineno, "end": node.end_lineno})
        for child in ast.iter_child_nodes(node):
            walk(child, enclosing, in_class)

    walk(ast.parse(text))
    return sorted(nodes, key=lambda node: node["start"])


def _markdown(source: list[str]) -> list[dict]:
    headings = []
    fence = None
    title = None
    for index, line in enumerate(source, 1):
        match = MARKDOWN_FENCE.match(line)
        if match:
            marker, remainder = match.groups()
            if fence is None:
                fence = marker
            elif marker.startswith(fence) and not remainder.strip():
                fence = None
            title = None
            continue
        if fence is not None:
            continue
        if heading := MARKDOWN_HEADING.match(line):
            level, name = heading.groups()
            headings.append({"kind": "heading", "name": name, "start": index, "level": len(level)})
            title = None
        elif title and (underline := MARKDOWN_UNDERLINE.match(line)):
            level = 1 if underline.group(1).startswith("=") else 2
            headings.append({"kind": "heading", "name": title, "start": index - 1, "level": level})
            title = None
        else:
            title = line.strip() if not re.match(r"^(?: {4}|\t| {0,3}(?:>|[-+*] |\d+\. ))", line) else None
    boundaries = []
    for heading in reversed(headings):
        while boundaries and boundaries[-1]["level"] > heading["level"]:
            boundaries.pop()
        heading["end"] = boundaries[-1]["start"] - 1 if boundaries else len(source)
        boundaries.append(heading)
    return headings


def structure(path: str, text: str) -> tuple[str, list[dict], str | None]:
    name = path.rsplit("/", 1)[-1]
    if path.endswith(".py"):
        kind = "test" if name.startswith("test_") or name.endswith("_test.py") or "tests" in path.split("/") else "python"
        try:
            return kind, _python(text, kind), None
        except (SyntaxError, ValueError, RecursionError):
            return kind, [], "python_parse_failure"
    source = lines(text)
    if path.endswith((".md", ".markdown")):
        return "documentation", _markdown(source), None
    if path.endswith((".toml", ".ini", ".cfg", ".yaml", ".yml", ".json")):
        entries = [
            {"kind": "config", "name": match.group(1), "start": index, "end": index}
            for index, line in enumerate(source, 1)
            if (match := CONFIG_ELEMENT.match(line))
        ]
        return "configuration", entries, None
    return "text", [], "fallback_text"
