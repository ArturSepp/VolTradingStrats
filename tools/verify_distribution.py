"""Inspect the distribution archives against the reviewed source inventory."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import re
import stat
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
INV = "tools/inventory.json"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]
VERSION = PROJECT["version"]
PACKAGE = "vol_trading_strats"
PREFIX = f"{PACKAGE}-{VERSION}"
INFO = PREFIX + ".dist-info/"
EGG = "src/vol_trading_strats.egg-info/"
GENERATED = {
    EGG + item
    for item in ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "requires.txt", "top_level.txt")
}
GENERATED.update({"PKG-INFO", "setup.cfg"})


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_name(name):
    parts = name.split("/")
    require(
        name
        and "\\" not in name
        and ":" not in name
        and all(x not in ("", ".", "..", ".git", "agents", "__pycache__") for x in parts),
        f"Invalid member name {name!r}",
    )


def read_inventory():
    manifest = ROOT / INV
    items = json.loads(manifest.read_text("utf8"))
    items[INV] = sha(manifest.read_bytes())
    for name, digest in items.items():
        check_name(name)
        path = ROOT / name
        require(
            path.is_file()
            and not path.is_symlink()
            and path.resolve().is_relative_to(ROOT)
            and sha(path.read_bytes()) == digest,
            f"Unreviewed source {name}",
        )
    return items


def content_check(name, data):
    for pattern in (
        b"file:" + b"///",
        b"\\use" + b"rs\\",
        b"/use" + b"rs/",
        b"/ho" + b"me/",
        b"one" + b"drive/",
        b"one" + b"drive\\",
        b"-----begin " + b"private key-----",
        b"qf_" + b"rerun",
        b"ss_tardis_root" + b"=",
        b"git" + "hub.com/sigmastrats/".encode(),
    ):
        require(pattern not in data.lower(), f"Unexpected embedded reference in {name}")


def check_metadata(data):
    meta = BytesParser().parsebytes(data)
    require(
        PROJECT.get("license") == "MIT" and meta.get_all("License-Expression", []) == ["MIT"],
        "Expected one MIT licence expression",
    )
    for k, v in {
        "Name": "vol-trading-strats",
        "Version": VERSION,
        "Requires-Python": ">=3.12",
        "Author-email": "Artur Sepp <artursepp@gmail.com>",
        "Keywords": ",".join(PROJECT["keywords"]),
        "Summary": PROJECT["description"],
    }.items():
        found = meta.get_all(k, [])
        if k == "Requires-Python" and len(found) == 1:
            require(sorted(found[0].split(",")) == sorted(v.split(",")), "Python range")
        else:
            require(found == [v], f"Unexpected metadata {k}")
    require(re.fullmatch(r"\d+\.\d+\.\d+(\.post\d+)?", VERSION), "Expected a public version")
    classifiers = meta.get_all("Classifier", [])
    require(
        sorted(classifiers) == sorted(PROJECT["classifiers"])
        and not any(c.startswith("Private ::") for c in classifiers),
        "Unexpected classifiers",
    )
    urls = [f"{key}, {value}" for key, value in PROJECT["urls"].items()]
    require(sorted(meta.get_all("Project-URL", [])) == sorted(urls), "Unexpected project URLs")
    require(meta.get_all("Provides-Extra", []) == ["docs"], "Unexpected extras")
    require(set(meta.get_all("License-File", [])) == {"LICENSE", "NOTICE"}, "Licence file list")
    require(
        not any(
            k in meta for k in ("License", "Author", "Home-page")
        ),
        "Unapproved licence, contact or URL",
    )

    def normalize(s):
        return s.lower().replace(" ", "").replace("'", '"')

    expected = {normalize(s) for s in PROJECT["dependencies"]}
    expected.update({
        'docutils>=0.23.1;python_version>="3.13"andextra=="docs"',
        'sphinx<10,>=9.2;python_version>="3.13"andextra=="docs"',
    })
    require(
        {normalize(s) for s in meta.get_all("Requires-Dist", [])} == expected,
        "Dependency set mismatch",
    )
    require(
        meta.get_payload(decode=True).decode("utf8").replace("\r\n", "\n").strip()
        == (ROOT / "README.md").read_text("utf8").strip(),
        "Description differs from README",
    )


def match(actual, expected):
    diff = set(actual) ^ set(expected)
    require(not diff, f"Unexpected or missing members {sorted(diff)}")
    for name, b in actual.items():
        content_check(name, b)
        if expected[name] is not None:
            require(sha(b) == expected[name], f"Changed contents {name}")


def check_sdist(path, inventory):
    members = {}
    with tarfile.open(path, "r:gz") as archive:
        for entry in archive:
            check_name(entry.name)
            component = PurePosixPath(entry.name)
            require(component.parts[0] == PREFIX and not entry.linkname, "Wrong sdist root or link")
            if entry.isdir():
                continue
            require(entry.isfile() and entry.size < 10_000_000, "Unsafe source member")
            name = component.relative_to(PREFIX).as_posix()
            require(name not in members, "Duplicate source member")
            members[name] = archive.extractfile(entry).read()
    expected = {name: digest for name, digest in inventory.items() if not name.startswith(".")}
    expected.update(dict.fromkeys(GENERATED))
    match(members, expected)
    for name in ("PKG-INFO", EGG + "PKG-INFO"):
        check_metadata(members[name])
    require(
        members["setup.cfg"].decode().split()
        == ["[egg_info]", "tag_build", "=", "tag_date", "=", "0"],
        "Unexpected build configuration",
    )
    require(
        members[EGG + "top_level.txt"].strip() == b"vol_trading_strats", "Unexpected top-level package"
    )
    sources = set(members[EGG + "SOURCES.txt"].decode().replace("\\", "/").splitlines())
    require(not sources - set(members), "SOURCES lists an unreviewed path")
    return members


def check_wheel(path, inventory):
    members = {}
    with zipfile.ZipFile(path) as archive:
        require(not archive.comment, "Unexpected archive comment")
        for entry in archive.infolist():
            name = entry.filename
            check_name(name)
            require(
                name not in members
                and not entry.comment
                and not stat.S_ISLNK(entry.external_attr >> 16)
                and entry.file_size < 10_000_000,
                "Unexpected wheel entry",
            )
            members[name] = archive.read(entry)
    expected = {
        n.removeprefix("src/"): h
        for n, h in inventory.items()
        if n.startswith("src/vol_trading_strats/") and n.endswith(".py")
    }
    require(len(expected) == 22, "Unexpected package size")
    expected.update({INFO + "licenses/" + n: inventory[n] for n in ["LICENSE", "NOTICE"]})
    expected.update(
        dict.fromkeys([INFO + n for n in ("RECORD", "WHEEL", "METADATA", "top_level.txt")])
    )
    match(members, expected)
    check_metadata(members[INFO + "METADATA"])
    require(members[INFO + "top_level.txt"].strip() == b"vol_trading_strats", "Unexpected wheel imports")
    meta = BytesParser().parsebytes(members[INFO + "WHEEL"])
    require(
        meta.get_all("Tag") == ["py3-none-any"] and meta.get("Root-Is-Purelib") == "true",
        "Unexpected wheel tag",
    )
    rows = list(csv.reader(io.StringIO(members[INFO + "RECORD"].decode())))
    require(
        len(rows) == len(members) and {r[0] for r in rows} == set(members), "Wheel RECORD inventory"
    )
    for name, h, size in rows:
        if name == INFO + "RECORD":
            require(not (h or size), "Invalid self reference")
            continue
        b = members[name]
        expected_hash = base64.urlsafe_b64encode(hashlib.sha256(b).digest()).rstrip(b"=").decode()
        require(
            h == "sha256=" + expected_hash and str(len(b)) == size, f"Bad RECORD hash for {name}"
        )
    return members


def verify_distribution(directory, *, source_only=False):
    inventory = read_inventory()
    source = directory / (PREFIX + ".tar.gz")
    wheel = directory / (PREFIX + "-py3-none-any.whl")
    require(
        {f.name for f in directory.iterdir() if f.name != ".gitignore"}
        == ({source.name} if source_only else {source.name, wheel.name}),
        "Unexpected distribution output",
    )
    result = {}
    for path, check in [(source, check_sdist)] + ([] if source_only else [(wheel, check_wheel)]):
        members = check(path, inventory)
        result[path.name] = {
            "sha256": sha(path.read_bytes()),
            "members": {k: sha(v) for k, v in sorted(members.items())},
        }
        print(path.name, len(members), "members", result[path.name]["sha256"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    parser.add_argument("--source-only", action="store_true")
    parser.add_argument("--record", type=Path)
    opts = parser.parse_args()
    result = verify_distribution(opts.dist, source_only=opts.source_only)
    if opts.record:
        opts.record.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print("Verified distribution contents and metadata.")


if __name__ == "__main__":
    main()
