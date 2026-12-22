#!/usr/bin/env python3
"""Verify BibTeX entries against CrossRef so citations cannot drift from reality.

The failure this targets is not a malformed file — it is a citation that looks
authoritative and is wrong: a DOI copied from the wrong line of a reference list,
a year silently off by one, a title belonging to a different paper. Those survive
every formatter and every human proofread, and they propagate, because the next
author trusts the reference list they were inherited from.

Two layers, deliberately separated:

- Structural checks run offline and always: duplicate keys, and entries missing
  the author/title/year needed to identify a work at all.
- Metadata verification runs with `--online` and only for entries that already
  carry a DOI. It asks CrossRef what that DOI actually points to and compares the
  title, year, and first author against what the entry claims.

Entries without a DOI are reported but never fail the run by default: in a real
economics bibliography the large majority have none, so demanding one would make
the check unusable. Pass `--require-doi` where a bibliography is curated enough
to hold that line.

Network trouble is a warning, never an error — a flaky runner must not be able to
manufacture a citation failure, and only a definite contradiction should.
"""

import argparse
import contextlib
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from types import MappingProxyType
from typing import Any

CROSSREF = "https://api.crossref.org/works/"
HTTP_NOT_FOUND = 404
"""CrossRef's answer for a DOI it has never registered."""

TITLE_SIMILARITY_FLOOR = 0.75
"""Below this ratio a DOI's title is treated as a different work."""

YEAR_SLACK = 1
"""Online-first and print years legitimately differ by one."""

REVISED_PREPRINT_DOI = "10.2139/ssrn."
"""SSRN keeps one DOI across revisions and CrossRef dates it at first posting.

A later year on such an entry cites a revision, not a different work; an earlier
year still contradicts the record.
"""

PLAIN_LETTERS = str.maketrans({"ø": "o", "ł": "l", "æ": "ae", "œ": "oe"})
"""Letters that Unicode does not decompose into a plain letter and an accent."""

IDENTIFYING_FIELDS = ("title", "year")
ALIASES = MappingProxyType(
    {
        "year": ("year", "date"),
        "journal": ("journal", "journaltitle"),
        "author": ("author", "editor"),
    }
)
"""biblatex spellings that satisfy the same requirement as the BibTeX original.

`date` outnumbers `year` by roughly seven to one in a Zotero-exported library, so
treating them as distinct fields would bury real findings under false ones.
"""

VENUE_BY_TYPE = MappingProxyType(
    {
        "article": "journal",
        "incollection": "booktitle",
        "inproceedings": "booktitle",
        "techreport": "institution",
        "phdthesis": "school",
        "mastersthesis": "school",
        "book": "publisher",
    }
)
SKIPPED_TYPES = frozenset({"comment", "string", "preamble"})

type Record = dict[str, Any]  # noqa: IMM001, PAN002 - what `json` reads and writes
"""CrossRef's metadata for one DOI."""


@dataclass(frozen=True)
class Entry:
    """One parsed BibTeX record."""

    key: str
    """Citation key, as written."""
    entry_type: str
    """Lowercased entry type, e.g. `article`."""
    fields: MappingProxyType[str, str]
    """Lowercased field name to raw value."""
    path: Path
    """File the entry was read from."""
    line: int
    """1-indexed line where the entry starts."""


@dataclass(frozen=True)
class Problem:
    """One finding."""

    message: str
    is_error: bool = True
    """Whether it fails the run; the others are warnings."""


def _error(entry: Entry, message: str) -> Problem:
    """Return a finding that must fail the run."""
    return Problem(f"{entry.path}:{entry.line}: [{entry.key}] {message}")


def _warning(entry: Entry, message: str) -> Problem:
    """Return a finding worth reporting that must not fail the run."""
    text = f"{entry.path}:{entry.line}: [{entry.key}] {message}"
    return Problem(text, is_error=False)


def parse_bibtex(text: str, path: Path) -> Iterator[Entry | Problem]:
    """Parse `text` into entries, tracking brace depth so nested values survive.

    An entry that is never closed, and content without any entry, is an error:
    skipping it would pass a file that was not checked.
    """
    matches = tuple(re.finditer(r"@(\w+)\s*\{", text))
    if text.strip() and not matches:
        yield Problem(f"{path}: has content but no BibTeX entry")
    for match in matches:
        entry_type = match.group(1).lower()
        if entry_type in SKIPPED_TYPES:
            continue
        line = text.count("\n", 0, match.start()) + 1
        body = _read_balanced(text, match.end() - 1)
        if body is None:
            key = text[match.end() :].partition(",")[0].strip()
            yield Problem(f"{path}:{line}: [{key}] entry is never closed")
            continue
        key, _, rest = body.partition(",")
        yield Entry(
            key=key.strip(),
            entry_type=entry_type,
            fields=_parse_fields(rest),
            path=path,
            line=line,
        )


def _read_balanced(text: str, start: int) -> str | None:
    """Return the text inside the braces opening at `start`, or None if unclosed."""
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : index]
    return None


def _parse_fields(text: str) -> MappingProxyType[str, str]:
    """Split an entry body into a mapping of lowercased field names to values."""
    fields: dict[str, str] = {}
    index = 0
    while index < len(text):
        match = re.compile(r"(\w+)\s*=\s*").search(text, index)
        if match is None:
            break
        name = match.group(1).lower()
        value, index = _read_value(text, match.end())
        if name not in fields:
            fields[name] = value
    return MappingProxyType(fields)


def _read_value(text: str, start: int) -> tuple[str, int]:
    """Read one field value beginning at `start`; return it with the next index."""
    if start >= len(text):
        return "", start
    if text[start] == "{" and (inner := _read_balanced(text, start)) is not None:
        return inner.strip(), start + len(inner) + 2
    if text[start] == '"':
        end = text.find('"', start + 1)
        if end != -1:
            return text[start + 1 : end].strip(), end + 1
    end = text.find(",", start)
    end = len(text) if end == -1 else end
    return text[start:end].strip(), end


def get_field(entry: Entry, name: str) -> str:
    """Return `name` from `entry`, accepting any recognized biblatex alias."""
    for candidate in ALIASES.get(name, (name,)):
        value = entry.fields.get(candidate, "").strip()
        if value:
            return value
    return ""


def normalize(value: str) -> str:
    """Reduce a LaTeX-flavored string to comparable lowercase words without accents."""
    value = re.sub(r"\\(?:[\"'`^~=.]|[Hbcdkruv](?![a-zA-Z]))\s*", "", value)
    value = re.sub(r"\\(?:aa|AA)(?![a-zA-Z])\s*", "a", value)
    value = re.sub(
        r"\\(ss|ae|oe|[ijlo])(?![a-zA-Z])\s*", r"\1", value, flags=re.IGNORECASE
    )
    value = re.sub(r"\\[a-zA-Z]+\s*", " ", value)
    value = re.sub(r"[{}\\$]", "", value)
    value = unicodedata.normalize("NFKD", value.casefold().translate(PLAIN_LETTERS))
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^\w\s]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def first_surname(authors: str) -> str:
    """Return the normalized surname of the first author in a BibTeX author list."""
    first = re.split(r"\s+and\s+", authors.strip(), maxsplit=1)[0]
    surname = first.split(",")[0] if "," in first else first.split()[-1:] or [""]
    return normalize(surname if isinstance(surname, str) else surname[0])


def check_structure(
    entries: tuple[Entry, ...], *, require_doi: bool
) -> Iterator[Problem]:
    """Apply the offline checks that need no network access."""
    seen: dict[str, Entry] = {}
    for entry in entries:
        if entry.key in seen:
            yield _error(
                entry,
                f"duplicate citation key, first defined at {seen[entry.key].path}",
            )
        else:
            seen[entry.key] = entry

        for name in IDENTIFYING_FIELDS:
            if not get_field(entry, name):
                yield _error(entry, f"missing required field `{name}`")
        if not get_field(entry, "author"):
            yield _error(entry, "missing both `author` and `editor`")

        venue = VENUE_BY_TYPE.get(entry.entry_type)
        if venue and not get_field(entry, venue):
            yield _warning(entry, f"`@{entry.entry_type}` without `{venue}`")

        if not entry.fields.get("doi"):
            message = "no DOI, so the citation cannot be verified automatically"
            if require_doi and not entry.fields.get("url"):
                yield _error(entry, message)
            else:
                yield _warning(entry, message)


def fetch_crossref(doi: str, mailto: str | None, timeout: float) -> Record | None:
    """Return CrossRef's record for `doi`, None if unknown, raising on network error."""
    url = CROSSREF + urllib.parse.quote(doi, safe="")
    agent = "verify_bibliography/1.0"
    if mailto:
        agent += f" (mailto:{mailto})"
    request = urllib.request.Request(url, headers={"User-Agent": agent})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return json.loads(response.read()).get("message")
    except urllib.error.HTTPError as error:
        if error.code == HTTP_NOT_FOUND:
            return None
        raise


def compare_metadata(entry: Entry, record: Record) -> Iterator[Problem]:
    """Compare a CrossRef record against what the entry claims."""
    titles = record.get("title") or []
    claimed_title = get_field(entry, "title")
    if titles and claimed_title and not _titles_agree(claimed_title, titles[0]):
        yield _error(
            entry,
            f"DOI {entry.fields['doi']} is a different work: "
            f"entry says {claimed_title!r}, CrossRef says {titles[0]!r}",
        )

    actual_year = _crossref_year(record)
    claimed_year = re.search(r"\d{4}", get_field(entry, "year"))
    if actual_year and claimed_year:
        claimed = int(claimed_year.group())
        revised_preprint = (
            REVISED_PREPRINT_DOI in entry.fields["doi"].lower()
            and claimed > actual_year
        )
        if abs(claimed - actual_year) > YEAR_SLACK and not revised_preprint:
            yield _error(
                entry,
                f"year {claimed_year.group()} contradicts CrossRef's {actual_year}",
            )

    authors = record.get("author") or []
    claimed_author = get_field(entry, "author")
    if authors and claimed_author:
        actual_surname = normalize(authors[0].get("family", ""))
        claimed_surname = first_surname(claimed_author)
        if (
            actual_surname
            and claimed_surname
            # `Eva von Example` gives `example`: the particle is not part of the match.
            and not f" {actual_surname}".endswith(f" {claimed_surname}")
        ):
            yield _warning(
                entry,
                f"first author {claimed_surname!r} does not match "
                f"CrossRef's {actual_surname!r}",
            )


def _titles_agree(claimed: str, actual: str) -> bool:
    """Judge whether two titles denote the same work.

    Registries routinely store a work under its main title alone while the
    bibliography carries the full `Main Title: Subtitle`. Containment therefore
    counts as agreement — otherwise every subtitled work reports as a mismatch,
    which is the single largest source of false positives on a real library.
    """
    left, right = normalize(claimed), normalize(actual)
    if not left or not right:
        return True
    if left in right or right in left:
        return True
    return SequenceMatcher(None, left, right).ratio() >= TITLE_SIMILARITY_FLOOR


def _crossref_year(record: Record) -> int | None:
    """Extract a publication year, preferring the print date over the online one."""
    for key in ("published-print", "issued", "published-online", "created"):
        parts = (record.get(key) or {}).get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            return int(parts[0][0])
    return None


def check_online(
    entries: tuple[Entry, ...], options: argparse.Namespace
) -> Iterator[Problem]:
    """Verify every entry that carries a DOI against CrossRef."""
    cache = dict(_load_cache(options.cache))
    checked = 0
    for entry in entries:
        doi = entry.fields.get("doi", "").strip()
        if not doi:
            continue
        doi = re.sub(r"^(https?://(dx\.)?doi\.org/)", "", doi, flags=re.IGNORECASE)
        if doi in cache:
            record = cache[doi]
        else:
            try:
                record = fetch_crossref(doi, options.mailto, options.timeout)
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                yield _warning(entry, f"could not reach CrossRef for {doi}: {error}")
                continue
            except json.JSONDecodeError:
                yield _warning(entry, f"CrossRef returned unreadable JSON for {doi}")
                continue
            cache[doi] = record
            checked += 1
            time.sleep(options.delay)
        if record is None:
            yield _error(entry, f"DOI {doi} is not registered with CrossRef")
        else:
            yield from compare_metadata(entry, record)
    _save_cache(options.cache, MappingProxyType(cache))
    print(f"Verified {checked} DOI(s) against CrossRef ({len(cache)} cached).")


def _load_cache(path: Path | None) -> MappingProxyType[str, Record | None]:
    """Read the DOI metadata cache, tolerating absence or corruption."""
    if path is None or not path.is_file():
        return MappingProxyType({})
    try:
        return MappingProxyType(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return MappingProxyType({})


def _save_cache(path: Path | None, cache: MappingProxyType[str, Record | None]) -> None:
    """Persist the DOI metadata cache; a failed write must not fail the check."""
    if path is None:
        return
    with contextlib.suppress(OSError):
        text = json.dumps(dict(cache), indent=1, sort_keys=True)
        path.write_text(text, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    """Construct the command-line interface."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("files", nargs="+", type=Path, help="`.bib` files to check")
    parser.add_argument(
        "--online", action="store_true", help="verify DOIs against CrossRef"
    )
    parser.add_argument("--mailto", help="contact address for CrossRef's polite pool")
    parser.add_argument(
        "--require-doi",
        action="store_true",
        help="treat an entry with neither DOI nor URL as an error",
    )
    parser.add_argument("--cache", type=Path, help="path to a DOI metadata cache")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument(
        "--delay", type=float, default=0.1, help="seconds between CrossRef requests"
    )
    parser.add_argument(
        "--warnings-as-errors", action="store_true", help="also fail on warnings"
    )
    return parser


def _read(path: Path) -> Iterator[Entry | Problem]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        yield Problem(f"{path}: could not read: {error}")
    else:
        yield from parse_bibtex(text, path)


def main(argv: tuple[str, ...] | None = None) -> int:
    """Check every requested bibliography; return 1 if anything failed."""
    options = build_parser().parse_args(argv)
    parsed = tuple(part for path in options.files for part in _read(path))
    entries = tuple(part for part in parsed if isinstance(part, Entry))
    problems = (
        *(part for part in parsed if isinstance(part, Problem)),
        *check_structure(entries, require_doi=options.require_doi),
        *(check_online(entries, options) if options.online else ()),
    )
    errors = tuple(problem for problem in problems if problem.is_error)
    warnings = tuple(problem for problem in problems if not problem.is_error)

    for warning in warnings:
        print(f"warning: {warning.message}")
    for error in errors:
        print(f"error: {error.message}")
    print(
        f"\n{len(entries)} entries checked; "
        f"{len(errors)} error(s), {len(warnings)} warning(s)."
    )

    if errors:
        return 1
    return 1 if options.warnings_as_errors and warnings else 0


if __name__ == "__main__":
    sys.exit(main())
