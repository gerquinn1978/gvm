"""Citation resolution core for the GVM expert roster (ADR-201…205).

Provides six entry points:
  - ``normalise``          — four-transform bounded normalisation (ADR-201)
  - ``build_index``        — normalised-form index from a parsed roster (ADR-202)
  - ``resolve``            — single citation → typed three-variant Resolution (ADR-202/203)
  - ``detect_collisions``  — the two ADR-204 collision types over a roster (VAL-3/CIT-6)
  - ``scan_prose_corpus``  — extract candidate citations from prose, report the
    unregistered ones (ADR-205 / VAL-8)
  - ``val8_scan_cli``      — on-demand command wrapping the VAL-8 scan

And three named types:
  - ``CitationIndex`` — the index produced by ``build_index`` and consumed by
    ``resolve``; carries per-canonical-name metadata so ``resolve`` can apply
    the ADR-203 disambiguation rules without additional I/O.
  - ``Resolution`` — a frozen dataclass with a closed ``outcome`` literal and a
    ``canonical_name`` (non-empty iff ``outcome == "resolved"``).
  - ``UnregisteredCitation`` — a frozen dataclass record (one per unregistered
    candidate found by ``scan_prose_corpus``); not a ``Violation`` —
    VAL-8 is a non-gated review report (ADR-205).

Python 3 stdlib only (cross-cutting ADR-001).
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

from _format_scaffold import Violation, ViolationKind
from _roster_parser import parse
from _roster_schema import TIER_VALUES, CollisionAdvisory, ExpertEntry

# ---------------------------------------------------------------------------
# Normalisation — ADR-201
# ---------------------------------------------------------------------------

#: Transform 1: strip markdown emphasis markers (**, *, _) — non-greedy,
#: applied repeatedly until stable (double-emphasis ****bold**** needs two
#: passes, but re.sub replaces all non-overlapping occurrences left-to-right,
#: so a greedy global run is sufficient for arbitrary nesting depth as long as
#: we replace the markers, not their contents).
_EMPHASIS_RE = re.compile(r"\*+|_+")

#: Transform 3: match a standalone '&' token or a standalone 'and' token.
#: Word-boundary anchors (\b) ensure that 'and' inside 'Anderson' or 'command'
#: is not matched. The canonical output token is '&'.
#:
#: Judgement call: spec says "canonicalise & ↔ and"; either token is valid as
#: the canonical form. '&' is chosen because the roster data itself uses '&'
#: (e.g. "Hunt & Thomas") — matching the stored form minimises transform work
#: during index lookup. Idempotence holds: after substitution the source token
#: ('and') no longer appears as a standalone word, so a second pass is a no-op.
_AND_TOKEN_RE = re.compile(r"\band\b", re.IGNORECASE)

#: Transform 4: collapse whitespace runs to a single space.
_WHITESPACE_RE = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Apply the four ADR-201 transforms to *text*, in fixed order.

    1. Strip markdown emphasis (``**``, ``*``, ``_`` markers).
    2. Case-fold (lower-case).
    3. Canonicalise ``and`` → ``&`` (token-scoped: ``\\band\\b`` only).
    4. Collapse whitespace runs; trim ends.

    The four transforms compose to an idempotent function:
    ``normalise(normalise(s)) == normalise(s)`` (TC-CIT-4-05).
    No edit-distance, substring, phonetic, or Unicode lookalike folding is
    applied — matching after normalisation is exact equality only (Hunt & Thomas,
    ADR-201).
    """
    # 1. Strip emphasis markers.
    step1 = _EMPHASIS_RE.sub("", text)
    # 2. Case-fold.
    step2 = step1.lower()
    # 3. Canonicalise 'and' token → '&'.
    step3 = _AND_TOKEN_RE.sub("&", step2)
    # 4. Collapse whitespace; trim.
    step4 = _WHITESPACE_RE.sub(" ", step3).strip()
    return step4


# ---------------------------------------------------------------------------
# CitationIndex — ADR-202
# ---------------------------------------------------------------------------

#: Tier precedence map: lower value = higher precedence.
#: Derived from TIER_VALUES ("1", "2a", "2b", "3") so a schema-tier addition
#: is a one-module edit to _roster_schema (DRY — Hunt & Thomas).
_TIER_PRECEDENCE: dict[str, int] = {t: i for i, t in enumerate(TIER_VALUES)}


@dataclass(frozen=True)
class _EntryMeta:
    """Lightweight metadata stored per canonical-name in CitationIndex.

    Carries the two fields ADR-203 disambiguation rules need:
      - ``tier``               — for rule 2 (tier precedence, ADR-203).
      - ``preferred_norm``     — normalised preferred-citation, for rule 1
                                  (preferred-form precedence, ADR-203).
    Frozen so the index is immutable once built (defensive; Parnas encapsulation).
    """

    tier: str
    preferred_norm: str


class CitationIndex:
    """Normalised-form index from a parsed roster (ADR-202).

    Internal structure: ``_forms`` maps a normalised citation form to the
    *de-duplicated* list of canonical names that carry it in their
    ``citation-aliases``; ``_meta`` maps a canonical name to its ``_EntryMeta``.
    A one-element list is a clean resolve; a multi-element list triggers
    ADR-203 disambiguation; a missing key is ``unregistered``.

    Not constructed directly — use :func:`build_index`.
    """

    def __init__(self) -> None:
        # normalised form → [canonical-name, ...] (de-duplicated, insertion order)
        self._forms: dict[str, list[str]] = {}
        # canonical-name → _EntryMeta (tier + normalised preferred-citation)
        self._meta: dict[str, _EntryMeta] = {}

    def _add(self, norm_form: str, canonical_name: str) -> None:
        """Register one normalised form under a canonical name."""
        if norm_form not in self._forms:
            self._forms[norm_form] = []
        if canonical_name not in self._forms[norm_form]:
            self._forms[norm_form].append(canonical_name)

    def _add_meta(self, canonical_name: str, meta: _EntryMeta) -> None:
        """Store (or overwrite with same-value) metadata for a canonical name."""
        self._meta[canonical_name] = meta

    def lookup(self, norm_form: str) -> list[str]:
        """Return the de-duplicated list of canonical names for *norm_form*.

        An empty list means the form is not in the index (``unregistered``);
        a one-element list is a clean resolve; >1 elements is a collision
        requiring ADR-203 disambiguation.
        """
        return list(self._forms.get(norm_form, []))

    def meta(self, canonical_name: str) -> _EntryMeta | None:
        """Return the stored metadata for *canonical_name*, or None."""
        return self._meta.get(canonical_name)


def build_index(entries: tuple[ExpertEntry, ...]) -> CitationIndex:
    """Build a :class:`CitationIndex` from all parsed entries (ADR-202).

    For every entry, every form in ``citation-aliases`` is normalised (ADR-201)
    and mapped to the entry's ``canonical-name``. ``preferred-citation`` is a
    member of ``citation-aliases`` (schema §4.2 guarantee), so indexing the
    alias set already indexes the preferred form; ``preferred-citation`` is NOT
    indexed separately (double-mapping is the spec's explicit prohibition).

    Duplicate canonical names per form (multi-file expert) are de-duplicated:
    the same name appearing twice under one form is a multi-file artefact, not
    a collision (ADR-202, CitationIndex contract).
    """
    index = CitationIndex()
    for entry in entries:
        canonical_name = entry.fields.get("canonical-name")
        if not isinstance(canonical_name, str) or not canonical_name:
            continue  # malformed entry — skip silently (validator's job to flag)

        preferred_raw = entry.fields.get("preferred-citation")
        preferred_norm = (
            normalise(preferred_raw) if isinstance(preferred_raw, str) else ""
        )

        tier_raw = entry.fields.get("tier")
        tier = tier_raw if isinstance(tier_raw, str) else ""

        meta = _EntryMeta(tier=tier, preferred_norm=preferred_norm)
        index._add_meta(canonical_name, meta)

        aliases = entry.fields.get("citation-aliases")
        if not isinstance(aliases, tuple):
            continue  # malformed — skip; validator flags the missing alias set

        for alias in aliases:
            if not isinstance(alias, str):
                continue
            norm = normalise(alias)
            index._add(norm, canonical_name)

    return index


# ---------------------------------------------------------------------------
# Resolution — typed three-variant result (ADR-202/203)
# ---------------------------------------------------------------------------

#: Closed outcome type (McConnell: named, distinguishable results).
OutcomeLiteral = Literal["resolved", "ambiguous", "unregistered"]
_OUTCOME_VALUES: frozenset[str] = frozenset(get_args(OutcomeLiteral))


@dataclass(frozen=True)
class Resolution:
    """Typed three-variant result of a citation resolution (ADR-202).

    ``outcome`` is a closed literal: ``"resolved"``, ``"ambiguous"``, or
    ``"unregistered"``. ``canonical_name`` is non-empty iff
    ``outcome == "resolved"`` — ``__post_init__`` enforces this invariant at
    construction time (mirrors the scaffolding ``ViolationKind`` closed-enum
    pattern from ``_format_scaffold``).

    ``ambiguous`` and ``unregistered`` are explicitly distinguishable named
    results — never a bare ``None`` (McConnell, *Code Complete* 2nd ed.).
    """

    outcome: OutcomeLiteral
    canonical_name: str

    def __post_init__(self) -> None:
        if self.outcome not in _OUTCOME_VALUES:
            raise ValueError(
                f"Resolution.outcome must be one of {sorted(_OUTCOME_VALUES)}, "
                f"got {self.outcome!r}"
            )
        if self.outcome == "resolved" and not self.canonical_name:
            raise ValueError(
                "Resolution.canonical_name must be non-empty when outcome is 'resolved'"
            )
        if self.outcome != "resolved" and self.canonical_name:
            raise ValueError(
                f"Resolution.canonical_name must be empty when outcome is "
                f"'{self.outcome}', got {self.canonical_name!r}"
            )


# ---------------------------------------------------------------------------
# resolve — ADR-202/203
# ---------------------------------------------------------------------------


def resolve(citation: str, index: CitationIndex) -> Resolution:
    """Resolve one citation string to a :class:`Resolution` (ADR-202/203).

    Flow (Fagan: every branch defined):
      1. Normalise *citation* (ADR-201).
      2. Look up the normalised form in *index*.
         - 0 names → ``unregistered``.
         - 1 name  → ``resolved`` (de-duplication means a multi-file expert
           whose primary + secondary share all aliases still lands here).
         - >1 names → apply ADR-203 disambiguation (two ordered rules).

    ADR-203 disambiguation (applied only when >1 distinct canonical names
    map to the same normalised form):
      Rule 1 — preferred-form precedence: if the normalised citation equals the
        normalised ``preferred-citation`` of exactly one colliding entry (and is
        only an alias of the others), resolve to that entry.
      Rule 2 — tier precedence: if the colliding entries lie at different tiers,
        resolve to the single entry at the highest-precedence tier (1 > 2a > 2b > 3).
        If the highest tier is shared by >1 colliding entry, rule 2 does not
        select.
      Neither rule selects → ``ambiguous`` (never a silent pick — McConnell).
    """
    norm = normalise(citation)
    names = index.lookup(norm)

    if not names:
        return Resolution(outcome="unregistered", canonical_name="")

    if len(names) == 1:
        return Resolution(outcome="resolved", canonical_name=names[0])

    # --- ADR-203: two ordered disambiguation rules ---

    # Rule 1: preferred-form precedence.
    preferred_owners = [
        name
        for name in names
        if (m := index.meta(name)) is not None and m.preferred_norm == norm
    ]
    if len(preferred_owners) == 1:
        return Resolution(outcome="resolved", canonical_name=preferred_owners[0])
    # If >1 or 0 preferred owners: rule 1 does not select; fall through to rule 2.

    # Rule 2: tier precedence.
    def _tier_rank(name: str) -> int:
        m = index.meta(name)
        if m is None:
            return len(TIER_VALUES)  # unknown tier — lowest precedence
        return _TIER_PRECEDENCE.get(m.tier, len(TIER_VALUES))

    best_rank = min(_tier_rank(n) for n in names)
    top_tier_names = [n for n in names if _tier_rank(n) == best_rank]
    if len(top_tier_names) == 1:
        return Resolution(outcome="resolved", canonical_name=top_tier_names[0])

    # Neither rule selected a single entry.
    return Resolution(outcome="ambiguous", canonical_name="")


# ---------------------------------------------------------------------------
# Collision detection — ADR-204
# ---------------------------------------------------------------------------


def detect_collisions(
    entries: tuple[ExpertEntry, ...],
) -> tuple[tuple[Violation, ...], tuple[CollisionAdvisory, ...]]:
    """Find the two ADR-204 collision types across all roster *entries*.

    Returns the ADR-304 two-tuple ``(violations, advisories)``:

      * **Preferred-form collision (CIT-6)** — two entries with *distinct*
        canonical names share a normalised ``preferred-citation``. **Blocking**
        — emitted as a scaffolding ``Violation`` with
        ``kind=SCHEMA_VIOLATION``, code ``CIT-6`` (element 0).
      * **Alias collision (VAL-3)** — a normalised *alias* form maps to >1
        *distinct* canonical name. **Non-blocking** — emitted as a roster-owned
        ``CollisionAdvisory`` with code ``VAL-3`` (element 1). VAL-5: alias
        collisions are the named exception to "schema violations block".

    ADR-304 makes only the non-blocking VAL-3 case a ``CollisionAdvisory``;
    the blocking CIT-6 case stays a ``Violation`` so gate-enforcement still
    blocks on it (ADR-303 behaviour-preservation — Round-1 CIT-6 is a blocking
    ``schema_violation``; ADR-304's ``CollisionAdvisory.code`` table listing
    ``CIT-6`` is recorded spec drift, see the P38-C09 handover).

    A ``preferred-citation`` is a member of ``citation-aliases`` (schema §4.2),
    so a preferred-form collision is *also* an alias collision on that form.
    The §4 detection flow is two independent rules, so a shared preferred form
    yields BOTH a VAL-3 advisory and a CIT-6 violation.

    Multi-file experts are NOT collisions: one canonical name legitimately
    repeats across a primary + secondary entry (SCH-7). ``build_index``
    de-duplicates a canonical name per form, and the metadata map is keyed by
    canonical name — so a repeated name collapses to one, and only >1
    *distinct* names is a genuine collision.

    ``ExpertEntry`` carries no file path (only ``display_heading``), and §5
    fixes the input as ``tuple[ExpertEntry]``; a collision is a roster-wide
    property, so an emitted CIT-6 ``Violation`` carries ``file_path=""`` and
    names the colliding canonical names in the message instead.
    """
    index = build_index(entries)
    violations: list[Violation] = []
    advisories: list[CollisionAdvisory] = []

    # --- Alias collision (VAL-3) -------------------------------------------
    # Any normalised form mapping to >1 distinct canonical name. The `_forms`
    # lists are already de-duplicated by canonical name (build_index), so a
    # length >1 means distinct experts, not a multi-file repeat. Sorted by
    # form for a deterministic violation order.
    for norm_form, names in sorted(index._forms.items()):
        if len(names) > 1:
            advisories.append(
                CollisionAdvisory(
                    code="VAL-3",
                    citation_form=norm_form,
                    experts=tuple(names),
                    message=(
                        f"alias collision: normalised citation form "
                        f"'{norm_form}' maps to {len(names)} experts: "
                        f"{', '.join(names)}"
                    ),
                )
            )

    # --- Preferred-form collision (CIT-6) ----------------------------------
    # >1 distinct canonical name sharing a normalised preferred-citation.
    # `_meta` is keyed by canonical name, so this iteration is already
    # de-duplicated across a multi-file expert's repeated entries.
    preferred_owners: dict[str, list[str]] = {}
    for canonical_name, meta in index._meta.items():
        if meta.preferred_norm:
            preferred_owners.setdefault(meta.preferred_norm, []).append(canonical_name)
    for pref_norm, owners in sorted(preferred_owners.items()):
        if len(owners) > 1:
            violations.append(
                Violation(
                    kind=ViolationKind.SCHEMA_VIOLATION,
                    code="CIT-6",
                    file_path="",
                    message=(
                        f"preferred-form collision: normalised "
                        f"preferred-citation '{pref_norm}' is shared by "
                        f"{len(owners)} experts: {', '.join(owners)}"
                    ),
                )
            )

    return tuple(violations), tuple(advisories)


# ---------------------------------------------------------------------------
# Prose-corpus scan — VAL-8 / ADR-205
# ---------------------------------------------------------------------------

#: Candidate-citation extraction (ADR-205). Markdown-emphasised spans are the
#: convention GVM prose uses to cite experts and works. Bold is matched before
#: italic in the alternation so `**Foo**` is captured as one bold span, not two
#: italic ones. `[^*\n]+?` forbids `*` inside a span (so the bold delimiters
#: are not consumed by the italic branch) and forbids newlines (an emphasis
#: span does not cross a line). Triple-or-more emphasis runs are not extracted —
#: an acceptable miss for a review report (ADR-205).
#:
#: Asterisk emphasis only. ADR-205 names the GVM citation convention as
#: `**bold**` / `*italic*`; underscore emphasis (`_x_`, `__x__`) is outside
#: that convention and is intentionally NOT a candidate form. An unregistered
#: citation written with underscore emphasis is an accepted miss — VAL-8 is a
#: non-gated review report, not a complete extractor (test
#: `test_underscore_emphasis_not_extracted` pins this boundary).
_CANDIDATE_RE = re.compile(r"\*\*([^*\n]+?)\*\*|\*([^*\n]+?)\*")


@dataclass(frozen=True)
class UnregisteredCitation:
    """One unregistered candidate citation found by :func:`scan_prose_corpus`.

    An unregistered citation resolves to *zero* roster entries — it is neither
    a collision (">1 expert") nor a schema violation, so it is NOT modelled as
    a ``Violation`` and carries no ``kind``/blocking field. VAL-8 is a
    non-gated review report (ADR-205).

    Fields (§5 contract):
      - ``prose_file``      — the file the candidate was found in.
      - ``span``            — the offending text span *as it appears in prose*
                              (raw, including any surrounding whitespace inside
                              the emphasis markers).
      - ``normalised_form`` — the candidate after ADR-201 normalisation.
    """

    prose_file: str
    span: str
    normalised_form: str


def scan_prose_corpus(
    prose_paths: tuple[str, ...],
    index: CitationIndex,
) -> tuple[UnregisteredCitation, ...]:
    """Scan a prose corpus for unregistered citations (VAL-8 / ADR-205).

    For every file in *prose_paths*, extract candidate citations — the
    markdown-emphasised spans (``**bold**``, ``*italic*``) GVM prose uses to
    cite experts — normalise and :func:`resolve` each against *index*, and emit
    one :class:`UnregisteredCitation` per candidate whose outcome is
    ``unregistered``. ``resolved`` and ``ambiguous`` candidates are NOT
    reported: both are registered (``ambiguous`` resolves to >1 expert), and
    VAL-8 reports only citations the roster has fallen behind on.

    One record per candidate *occurrence*, ordered by *prose_paths* order then
    in-file position — the ``prose_file``/``span`` fields exist so a reviewer
    can see every site; de-duplication is left to the consumer.

    This is a detection report, not a gate (ADR-205): an emphasised span that
    is not in fact a citation is an acceptable false positive.

    A path in *prose_paths* that cannot be read raises — ``OSError`` for a
    missing/unreadable file (the ``validate_file`` ``FileNotFoundError``
    precedent), or ``UnicodeDecodeError`` for a file that is not valid UTF-8.
    ``val8_scan_cli`` catches both at the CLI boundary and turns them into a
    clean error line + exit 2. Whoever calls this owns the corpus file list.
    """
    found: list[UnregisteredCitation] = []
    for prose_path in prose_paths:
        text = Path(prose_path).read_text(encoding="utf-8")
        for match in _CANDIDATE_RE.finditer(text):
            span = match.group(1) if match.group(1) is not None else match.group(2)
            if resolve(span, index).outcome == "unregistered":
                found.append(
                    UnregisteredCitation(
                        prose_file=prose_path,
                        span=span,
                        normalised_form=normalise(span),
                    )
                )
    return tuple(found)


def _build_roster_index(roster_root: Path) -> CitationIndex:
    """Parse every ``*.md`` file under *roster_root* and build a CitationIndex.

    Unparseable files are skipped silently — VAL-8 is a prose-corpus check, not
    a roster validator; flagging roster-file defects is ``validate_roster``'s
    job. A roster with no parseable entries simply yields an empty index, so
    every prose candidate scans as ``unregistered``.
    """
    entries: list[ExpertEntry] = []
    for md_path in sorted(roster_root.rglob("*.md")):
        result = parse(str(md_path))
        if result.ok and result.roster_file is not None:
            entries.extend(result.roster_file.entries)
    if not entries:
        # An empty index makes EVERY prose candidate scan as `unregistered`,
        # flooding the report. The usual cause is a mis-pointed roster_root —
        # warn so the practitioner is not misled by a large noisy report.
        print(
            f"[warning] VAL-8: no roster entries parsed from {roster_root} — "
            "all prose candidates will appear unregistered.",
            file=sys.stderr,
        )
    return build_index(tuple(entries))


def _expand_prose_paths(raw_paths: list[str]) -> list[str]:
    """Expand each CLI prose argument: a directory → its sorted ``*.md`` files,
    a file → itself. Raises ``FileNotFoundError`` for a path that is neither."""
    expanded: list[str] = []
    for raw in raw_paths:
        path = Path(raw)
        if path.is_dir():
            expanded.extend(str(p) for p in sorted(path.rglob("*.md")))
        elif path.is_file():
            expanded.append(str(path))
        else:
            raise FileNotFoundError(raw)
    return expanded


def val8_scan_cli(argv: list[str]) -> int:
    """Run the on-demand VAL-8 prose-corpus scan from the command line.

    Parses the whole roster under ``roster_root``, builds the citation index,
    then scans every prose file for unregistered citations and prints a report.

    Exit code (ADR-205 — VAL-8 is a detection report, *not* a gate): ``0`` on
    any completed scan, whether or not unregistered citations were found;
    ``2`` only on an operational error (a roster root or prose path that does
    not exist, or a prose file that is not valid UTF-8). The findings are the
    report; the exit code is not the gate.
    """
    parser = argparse.ArgumentParser(
        prog="val8-scan",
        description=(
            "Scan a GVM prose corpus for unregistered citations (VAL-8). "
            "A detection report, not a blocking gate."
        ),
    )
    parser.add_argument("roster_root", help="roster directory to build the index from")
    parser.add_argument(
        "prose",
        nargs="+",
        help="prose files or directories to scan (directories expand to *.md)",
    )
    args = parser.parse_args(argv)

    # Error and warning lines go to stderr so the VAL-8 report on stdout stays
    # pipe-clean (Fairbanks — separate the error channel); the report itself is
    # printed to stdout below. This matches the `_build_roster_index` warning.
    roster_root = Path(args.roster_root)
    if not roster_root.is_dir():
        print(
            f"[error] roster root is not a directory: {args.roster_root}",
            file=sys.stderr,
        )
        return 2

    try:
        prose_paths = _expand_prose_paths(args.prose)
    except FileNotFoundError as exc:
        print(f"[error] prose path not found: {exc}", file=sys.stderr)
        return 2

    index = _build_roster_index(roster_root)
    try:
        findings = scan_prose_corpus(tuple(prose_paths), index)
    except (OSError, UnicodeDecodeError) as exc:
        # A prose file that vanished between expansion and read, or one that is
        # not valid UTF-8 — an operational error, not a scan finding (ADR-205).
        print(f"[error] could not read a prose file: {exc}", file=sys.stderr)
        return 2

    if not findings:
        print("VAL-8 scan: no unregistered citations found.")
        return 0

    print(f"VAL-8 scan: {len(findings)} unregistered citation(s) found.")
    for f in findings:
        print(f"  {f.prose_file}: '{f.span}' (normalised: '{f.normalised_form}')")
    return 0


if __name__ == "__main__":
    sys.exit(val8_scan_cli(sys.argv[1:]))
