"""Read-only repository/documentation consistency check; no modem calls."""
import ast
from collections import Counter
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "runners/common"))
from capabilities import PAIR_MODES

def main():
    paths = [ROOT / p for p in subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0") if p]
    texts = {p: p.read_text(encoding="utf-8") for p in paths
             if p.is_file() and (p.suffix in (".py", ".md", ".rs", ".c", ".cpp",
                 ".sh", ".yml", ".toml", ".json") or p.name in ("lab", "build", "archive-bundle"))}
    docs = {p: s for p, s in texts.items() if p.suffix == ".md"}
    errors = []
    for p, s in docs.items():
        for link in re.findall(r"\]\(([^)\s]+)\)", s):
            dest = link.split("#", 1)[0]
            if dest and not re.match(r"^(https?://|mailto:)", dest):
                if not (p.parent / dest).exists():
                    errors.append(f"{p.relative_to(ROOT)}: broken link {link}")
    cap = docs[ROOT / "docs/capabilities.md"]
    pairs = {}
    for c, a, n, modes in re.findall(r"^\| (\w+) \| (\w+) \| (\d+) \| ([^\n]+) \|$", cap, re.M):
        names = re.findall(r"\x60([a-z0-9-]+)\x60", modes)
        if names:
            if len(names) != int(n) or len(set(names)) != len(names):
                errors.append(f"Invalid documented mode count: {c}/{a}")
            pairs[c, a] = set(names)
    if pairs != {k: set(v) for k, v in PAIR_MODES.items()}:
        errors.append("Documented route inventory differs from planner")
    help_text = subprocess.check_output([str(ROOT / "lab"), "help"], cwd=ROOT, text=True)
    commands = set(re.findall(r"\./lab ([a-z][a-z0-9-]*)", help_text))
    for p, s in docs.items():
        if "history" in p.parts:
            continue
        for cmd in re.findall(r"\./lab ([a-z][a-z0-9-]*)", s):
            if cmd not in commands:
                errors.append(f"{p.relative_to(ROOT)}: undocumented dispatcher command {cmd}")
    run_help = subprocess.check_output([sys.executable,
        str(ROOT / "runners/common/orchestrator.py"), "--help"], cwd=ROOT, text=True)
    run_flags = set(re.findall(r"--[a-z][a-z0-9-]*", run_help))
    for p, s in docs.items():
        if "history" in p.parts:
            continue
        for line in s.splitlines():
            if "./lab run " not in line:
                continue
            for flag in re.findall(r"--[a-z][a-z0-9-]*", line.split("./lab run ", 1)[1]):
                if flag not in run_flags:
                    errors.append(f"{p.relative_to(ROOT)}: unknown run flag {flag}")
    source = {p: s for p, s in texts.items() if p.suffix != ".md"}
    tokens = Counter(word for s in source.values() for word in re.findall(r"\b\w+\b", s))
    production_tokens = Counter(word for p, s in source.items()
        if "tests" not in p.parts and p != Path(__file__).resolve()
        for word in re.findall(r"\b\w+\b", s))
    print(f"Audited {len(docs)} Markdown files and {len(source)} tracked source/config files")
    print(f"Planner: {len(PAIR_MODES)} pairs, {sum(map(len, PAIR_MODES.values()))} routes")
    # Candidates only: Python can invoke functions dynamically. Never auto-delete.
    for p, s in source.items():
        if p.suffix != ".py" or "tests" in p.parts:
            continue
        for node in ast.parse(s, filename=str(p)).body:
            if isinstance(node, ast.FunctionDef):
                if tokens[node.name] == 1:
                    print(f"REVIEW single-reference function {p.relative_to(ROOT)}:{node.lineno} {node.name}")
                elif production_tokens[node.name] == 1:
                    print(f"REVIEW test-only function {p.relative_to(ROOT)}:{node.lineno} {node.name}")
        if "runners" in p.parts and tokens[p.stem] == 0:
            print(f"REVIEW module without textual name reference {p.relative_to(ROOT)}")
    # Guard against reintroducing configuration options with no runtime reader.
    example = texts[ROOT / "config/lab.example.toml"]
    for key in ("verify_data", "log_dir", "archive_format", "phone_line", "compress"):
        if re.search(r"^" + key + r"\s*=", example, re.M):
            errors.append("Inactive example setting: " + key)
    if re.search(r"^\[ppp\]", example, re.M):
        errors.append("Inactive global PPP configuration")
    # Report exact configuration key references, excluding the example itself.
    # Some names are shared by unrelated report fields; inspect before removal.
    for key in ("verify_data", "phone_line", "log_dir", "archive_format",
                "pcap_smoke", "ppp", "rtp", "audio", "serial", "compress"):
        matches = [str(p.relative_to(ROOT)) for p, s in source.items()
                   if p.suffix in (".py", ".rs", ".c", ".cpp", ".sh")
                   and p != Path(__file__).resolve()
                   and re.search(r"['\"]" + key + r"['\"]", s)]
        print(f"CONFIG REVIEW {key}: {', '.join(matches) or 'no literal reference'}")
    for p, s in source.items():
        if p.suffix in (".py", ".rs", ".c", ".cpp") and "tests" not in p.parts and p != Path(__file__).resolve():
            for n, line in enumerate(s.splitlines(), 1):
                if re.search(r"\b(experimental|obsolete|deprecated|unused|TODO|FIXME)\b", line, re.I):
                    print(f"REVIEW marker {p.relative_to(ROOT)}:{n}: {line.strip()}")
    for error in sorted(set(errors)):
        print("ERROR", error)
    return int(bool(errors))

if __name__ == "__main__":
    raise SystemExit(main())
