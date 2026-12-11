"""Read bounded diagnostic excerpts without extracting archives."""
import io
import json
import re
import tarfile
from pathlib import Path

MARKER = re.compile(
    r"v\.?34:|v\.?90[a-d]?:|v\.?92[a-d]?:|ec:|lapm:|clear:|v110:|"
    r"no carrier|failed|timeout|retrain|fallback|disconnect|cleardown|"
    r"CONNECT [0-9]|SIP/2\.0 [45][0-9][0-9]",
    re.I,
)

def inspect_archive(source, label, depth=0):
    if depth > 4:
        raise RuntimeError("Unexpected archive nesting")
    with tarfile.open(fileobj=source, mode="r:*") as archive:
        for member in archive:
            if not member.isfile():
                continue
            name = Path(member.name).name
            if member.size > 64 * 1024 * 1024:
                continue
            if name.endswith(".tgz"):
                inspect_archive(io.BytesIO(archive.extractfile(member).read()), label + "/" + name, depth+1)
            elif name == "result.json":
                result = json.load(archive.extractfile(member))
                fields = ("success", "connected", "connect", "error", "data_success",
                          "hangup_confirmed", "v92_training_verified",
                          "v92_training_error", "error_control_verified")
                print(label, member.name, json.dumps({k: result[k] for k in fields if k in result}))
            elif name in ("caller.log", "server.log", "reference-peer.log"):
                lines = archive.extractfile(member).read().decode("utf-8", "replace").splitlines()
                selected = [line[:240] for line in lines if MARKER.search(line)]
                print(f"--- {label}/{member.name}: {len(selected)} matching lines ---")
                for line in selected[-50:]:
                    print(line)

for variant in ("reference", "candidate"):
    root = Path(variant) / "artifacts"
    print("===== " + variant + " =====")
    for name in ("dmodem-revision.txt", "build-options.txt", "comparison.tsv"):
        path = root / name
        if path.is_file():
            print(path.read_text())
    for path in sorted(root.rglob("*.tgz")):
        with path.open("rb") as stream:
            inspect_archive(stream, str(path))
