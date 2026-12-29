"""Offline source, navigation and synthetic paper checks for the T1 workflow."""
import ast
import json
import re
import subprocess
import sys
import tempfile
import tomllib
import warnings
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parents[1]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def source():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))
    policy = json.loads((ROOT / ".github/stack-policy.json").read_text(encoding="utf8"))
    bans = set(policy["forbidden"])
    lint = cfg["tool"]["ruff"]["lint"]["flake8-tidy-imports"]["banned-api"]
    check(bans == set(lint) and "stochvolmodels" in bans, "Ruff/stack boundary")
    allowed = {"option_chain_analytics", "qis", "vanilla_option_pricers"}
    check(set(policy["core"]) == allowed and not policy["optional"], "stack changed")
    direct = {re.split(r"[<>=!~; \[]", d)[0].replace("-", "_") for d in cfg["project"]["dependencies"]}
    check(allowed <= direct and not direct & bans, "undeclared or forbidden dependency")
    seen = set()
    files = []
    for folder in ("src", "examples", "tests", "papers", "tools", "docs", ".github"):
        files.extend((ROOT / folder).rglob("*.py"))
    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        for path in files:
            data = path.read_bytes()
            compile(data, str(path), "exec", dont_inherit=True)
            if not path.is_relative_to(ROOT / "src"):
                continue
            for node in ast.walk(ast.parse(data, str(path))):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    top = name.partition(".")[0]
                    check(top not in bans | {"tests", "examples", "papers", "local_path"}, f"{path} imports {name}")
                    seen.add(top)
    check(allowed <= seen, "unused stack edge")
    print(f"Fresh compile of {len(files)} files passed. SyntaxWarning is fatal. All stack edges verified.")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.targets, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src") and v:
                self.targets.append(v)
            if k == "id" or (k == "name" and tag == "a"):
                self.ids.add(v)


def links(html):
    html = html.resolve()
    check((html / "index.html").is_file(), "missing HTML")
    parsed = {}
    for f in html.rglob("*.html"):
        parsed[f] = Links()
        parsed[f].feed(f.read_text(encoding="utf8"))
    count = 0
    pairs = [(f, url) for f, info in parsed.items() for url in info.targets]
    for f in [*ROOT.glob("*.md"), ROOT / "examples/README.md", *(ROOT / "papers").rglob("*.md")]:
        pairs += [(f, u) for u in re.findall(r"\]\(([^)]+)\)", f.read_text(encoding="utf8"))]
    for file, raw in pairs:
        u = urlsplit(raw)
        if u.scheme in ("https", "mailto"):
            continue
        check(not u.netloc and not u.scheme, raw)
        target = (file.parent / unquote(u.path)).resolve() if u.path else file
        allowed = html if file.is_relative_to(html) else ROOT
        check(target.is_relative_to(allowed) and target.exists(), f"{file} missing {raw}")
        if u.fragment and target in parsed:
            check(unquote(u.fragment) in parsed[target].ids, f"{file} missing {raw}")
        count += 1
    print(f"Verified {count} local references across {len(parsed)} HTML files and Markdown.")


def paper():
    with tempfile.TemporaryDirectory() as d:
        for args, expected in [
            (["--fixture"], "Balanced 10081 hours and 60 rolls"),
            (["--reference", "--output", d], "18 cells match"),
            (["--exhibit", "figure-1", "--output", str(Path(d) / "deltas")], "figure-1 | Model"),
            (["--exhibit", "figure-2", "--output", str(Path(d) / "pnl")], "figure-2 | Model"),
        ]:
            out = subprocess.check_output(
                [sys.executable, "-B", "-m", "papers.crypto_options_qf_2024.replication.run", *args],
                cwd=ROOT, text=True)
            check(expected in out, out)
            print(expected)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["source"]:
            source()
        case ["links", html]:
            links(Path(html))
        case ["paper"]:
            paper()
        case _:
            raise SystemExit("Expected source, links HTML_DIRECTORY or paper")
