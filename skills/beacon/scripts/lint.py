#!/usr/bin/env python3
"""Structure-aware linter for the beacon writing rules.

Modes are derived from document structure alone. A declaration the writer emits
as a markdown comment is recorded on the span but never consulted when scoring,
so a wrong label cannot change how the text is judged.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


DEFAULT_RULES = Path(__file__).resolve().parents[1] / "references" / "rules.json"
DEFAULT_VOCABULARY = Path(".beacon") / "vocabulary.json"

FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
ORDERED = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
UNORDERED = re.compile(r"^(\s*)[-*+]\s+(.*)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
MODE_COMMENT = re.compile(r"^\s*<!--\s*MODE:\s*(.*?)\s*-->\s*$")
FRONTMATTER = re.compile(r"^---\s*$")
TABLE_ROW = re.compile(r"^\s{0,3}\|.*\|\s*$")
ALERT = re.compile(r"^\[!([A-Za-z]+)\]")
LEAD_WORD = re.compile(r"^\*{0,2}([A-Za-z]+)\*{0,2}\s*[:!]")
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-_./]*")
CODE_SPAN = re.compile(r"`[^`\n]*`")
URL = re.compile(r"https?://\S+")
SENTENCE_END = re.compile(r"[.!?]+")
TRAILING_TOKEN = re.compile(r"([A-Za-z][A-Za-z.]*)\.$")
SUBORDINATE_PREFIX = re.compile(
    r"^(if|when|before|after|while|unless|once|until|whenever|where|should"
    r"|although|though|since|in case|in the event)\b",
    re.IGNORECASE,
)

ABBREVIATIONS = {
    "e.g", "i.e", "etc", "vs", "fig", "no", "approx", "cf", "ref", "eq",
    "sec", "min", "max", "inc", "ltd", "co", "vol", "ch", "pp", "al",
    "dr", "mr", "mrs", "ms", "st", "ca",
}
COORDINATORS = {"and", "then", "or"}
FUNCTION_WORDS = {
    "a", "an", "the", "and", "or", "but", "nor", "so", "yet", "for", "of",
    "in", "on", "at", "to", "from", "by", "with", "without", "into", "onto",
    "over", "under", "after", "before", "during", "until", "while", "if",
    "when", "then", "than", "that", "this", "these", "those", "it", "its",
    "they", "them", "their", "he", "she", "his", "her", "you", "your", "we",
    "our", "us", "i", "my", "me", "as", "is", "are", "was", "were", "be",
    "been", "being", "have", "has", "had", "do", "does", "did", "will",
    "would", "shall", "should", "may", "might", "must", "can", "could",
    "not", "no", "all", "any", "each", "every", "some", "such", "only",
    "also", "more", "most", "less", "very", "per", "via", "up", "down",
    "out", "off", "again", "once", "here", "there", "where", "which", "who",
    "whom", "whose", "what", "how", "why", "both", "either", "neither",
}
BE_FORMS = {"be", "am", "is", "are", "was", "were", "been", "being"}
AUX_FORMS = BE_FORMS | {"have", "has", "had", "do", "does", "did", "will"}
SUBJECT_MARKERS = AUX_FORMS | {
    "shall", "should", "may", "might", "must", "ought", "would", "could", "can",
}
IRREGULAR_PARTICIPLES = {
    "done", "made", "set", "given", "taken", "written", "shown", "sent",
    "put", "held", "kept", "built", "found", "known", "seen", "run", "read",
    "brought", "bought", "caught", "chosen", "cut", "drawn", "driven",
    "fallen", "felt", "got", "gotten", "left", "lost", "meant", "met",
    "paid", "said", "sold", "shut", "spoken", "spent", "stood", "told",
    "thought", "understood", "won", "broken", "begun", "become", "come",
    "gone", "heard", "let", "lit", "proven", "risen", "shot", "split",
    "spread", "struck", "worn",
}

DESCRIPTIVE = "descriptive"
PROCEDURAL = "procedural"
LIST_ITEM = "list-item"
WARNING = "warning"

BLOCK_STARTING_KINDS = {None, "blank", "heading", "code", "meta", "table"}
# Params that narrow when a rule applies rather than setting a threshold.
GATE_KEYS = {"imperative_only"}
REQUIRED_KEYS = ("rules", "modes", "warning_markers", "max_nesting_depth")
RULE_CLASSES = {"steerable", "post-hoc"}

# A rule with no checker is inert, never silent: `missing_checkers` reports the
# gap so an empty result cannot be mistaken for a clean document.
CHECKERS: dict[str, object] = {}

# Rules needing more than one span: sibling lists, and depth across the stack.
DOCUMENT_CHECKERS: dict[str, object] = {}


class ConfigError(ValueError):
    """The rule source is missing, malformed, or internally inconsistent."""


@dataclass(order=True)
class Violation:
    path: str
    line: int
    column: int
    rule: str
    detail: str = ""
    approximate: bool = False


@dataclass
class Span:
    modes: tuple[str, ...]
    text: str
    start_line: int
    depth: int
    declared: str | None = None
    # Characters stripped from the front of each source line (list and quote
    # markers, indentation), so a violation can name its true column.
    prefixes: tuple[int, ...] = ()

    @property
    def mode(self) -> str:
        return self.modes[-1]


@dataclass
class LineInfo:
    number: int
    kind: str
    modes: tuple[str, ...]
    depth: int
    content: str
    starts: bool
    declared: str | None = None
    prefix: int = 0


def validate_config(config: object, source: Path) -> dict:
    if not isinstance(config, dict):
        raise ConfigError(f"{source}: rule source must be a JSON object")
    for key in REQUIRED_KEYS:
        if key not in config:
            raise ConfigError(f"{source}: missing required key {key!r}")
    for rule, entry in config["rules"].items():
        if entry.get("class") not in RULE_CLASSES:
            raise ConfigError(
                f"{source}: rule {rule!r} needs a class in {sorted(RULE_CLASSES)}"
            )
    for mode, rules in config["modes"].items():
        for rule in rules:
            if rule not in config["rules"]:
                raise ConfigError(
                    f"{source}: mode {mode!r} references unknown rule {rule!r}"
                )
    return config


def load_config(source: Path | None = None) -> dict:
    path = source or DEFAULT_RULES
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise ConfigError(f"{path}: rule source is missing") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path}: invalid JSON: {error}") from error
    return validate_config(raw, path)


def validate_vocabulary(data: object, source: Path) -> dict:
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: vocabulary register must be a JSON object")
    terms = data.get("terms")
    if not isinstance(terms, list):
        raise ConfigError(f"{source}: 'terms' must be a list")

    claimed: dict[str, str] = {}
    for entry in terms:
        if not isinstance(entry, dict) or not entry.get("term"):
            raise ConfigError(f"{source}: every entry needs a non-empty 'term'")
        approved = entry["term"]
        variants = entry.get("instead_of", [])
        if not isinstance(variants, list):
            raise ConfigError(f"{source}: {approved!r} needs a list for 'instead_of'")
        for variant in variants:
            key = variant.lower()
            if key == approved.lower():
                raise ConfigError(f"{source}: {approved!r} lists itself as a variant")
            if key in claimed and claimed[key] != approved:
                raise ConfigError(
                    f"{source}: {variant!r} is claimed by both "
                    f"{claimed[key]!r} and {approved!r}"
                )
            claimed[key] = approved
    return data


def load_vocabulary(source: Path | None) -> dict:
    """A project's own term list. Absent by default; named explicitly it must exist."""
    path = source or DEFAULT_VOCABULARY
    if source is None and not path.exists():
        return {"terms": []}
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError as error:
        raise ConfigError(f"{path}: vocabulary register is missing") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path}: invalid JSON: {error}") from error
    return validate_vocabulary(raw, path)


def ing_exemptions(config: dict) -> set[str]:
    """Global exemptions plus every word a project declares as its own term."""
    exempt = {word.lower() for word in config.get("ing_exempt", [])}
    for entry in config.get("vocabulary", {}).get("terms", []):
        exempt.update(word.lower() for word in WORD.findall(entry["term"]))
    return exempt


def projection(config: dict, rule_class: str) -> dict[str, dict]:
    """The subset of each mode's rules belonging to one class.

    The steerable projection is what SKILL.md renders; the full set is what this
    linter enforces.
    """
    return {
        mode: {
            rule: params
            for rule, params in rules.items()
            if config["rules"][rule]["class"] == rule_class
        }
        for mode, rules in config["modes"].items()
    }


def render_table(config: dict) -> str:
    """The steerable projection as markdown. SKILL.md embeds this verbatim.

    Post-hoc rules are absent by construction: a rule that cannot be applied
    before the span exists has nothing to say to a writer.
    """
    steerable = projection(config, "steerable")
    rows = ["| mode | sentence | constraints |", "| --- | --- | --- |"]
    for mode, active in steerable.items():
        limit = active.get("sentence-length", {}).get("max_words")
        others = [rule for rule in active if rule != "sentence-length"]
        phrases = [config["rules"][rule].get("steer", rule) for rule in sorted(others)]
        constraints = "; ".join(phrases) or "none"
        if others and all(active[rule].get("imperative_only") for rule in others):
            constraints = f"when written as a command — {constraints}"
        words = f"{limit} words" if limit else "—"
        rows.append(f"| {mode} | {words} | {constraints} |")
    return "\n".join(rows)


def effective_rules(modes: tuple[str, ...], config: dict) -> dict[str, dict]:
    """Combine a mode stack: union of rules, minimum of numeric thresholds.

    A gate narrows a rule, so it survives only when every mode contributing that
    rule asks for it. A warning nested in a bullet is still fully checked.
    """
    collected: dict[str, list[dict]] = {}
    for mode in modes:
        for rule, params in config["modes"].get(mode, {}).items():
            collected.setdefault(rule, []).append(params)

    merged: dict[str, dict] = {}
    for rule, entries in collected.items():
        params: dict = {}
        for entry in entries:
            for key, value in entry.items():
                if key in GATE_KEYS:
                    continue
                previous = params.get(key)
                if isinstance(value, (int, float)) and isinstance(
                    previous, (int, float)
                ):
                    params[key] = min(previous, value)
                else:
                    params[key] = value
        for key in GATE_KEYS:
            if all(entry.get(key) for entry in entries):
                params[key] = True
        merged[rule] = params
    return merged


def is_warning(content: str, markers: set[str]) -> bool:
    alert = ALERT.match(content)
    if alert:
        return alert.group(1).lower() in markers
    lead = LEAD_WORD.match(content)
    return bool(lead and lead.group(1).lower() in markers)


def classify_body(
    raw: str, stack: list[tuple[int, str]], markers: set[str]
) -> tuple[tuple[str, ...], int, str, bool, int]:
    """Place one line in the mode machine. Mutates the enclosing list stack.

    Also returns how many leading characters were consumed, so offsets into the
    stripped content can be mapped back to source columns.
    """
    line = raw
    quote_level = 0
    consumed = 0
    while True:
        quote = QUOTE.match(line)
        if not quote:
            break
        quote_level += 1
        consumed += len(line) - len(quote.group(1))
        line = quote.group(1)

    is_marker = quote_level > 0
    indent = len(raw) - len(raw.lstrip(" "))
    ordered = ORDERED.match(line)
    unordered = UNORDERED.match(line)

    if ordered or unordered:
        is_marker = True
        match = ordered or unordered
        item_indent = indent + len(match.group(1))
        while stack and stack[-1][0] >= item_indent:
            stack.pop()
        stack.append((item_indent, PROCEDURAL if ordered else LIST_ITEM))
        consumed += len(line) - len(match.group(2))
        line = match.group(2)
    elif quote_level == 0 and indent == 0:
        stack.clear()

    consumed += len(line) - len(line.lstrip())
    content = line.strip()

    modes = tuple(mode for _, mode in stack)
    depth = len(stack) + quote_level

    if quote_level and is_warning(content, markers):
        modes = modes + (WARNING,)
    elif not modes:
        modes = (DESCRIPTIVE,)

    return modes, depth, content, is_marker, consumed


def classify_lines(text: str, config: dict) -> list[LineInfo]:
    markers = {marker.lower() for marker in config["warning_markers"]}
    infos: list[LineInfo] = []
    stack: list[tuple[int, str]] = []
    in_fence = False
    in_frontmatter = False
    fence_marker = ""
    pending: str | None = None
    previous_kind: str | None = None

    for number, raw in enumerate(text.splitlines(), start=1):
        # Frontmatter is metadata about the document, never its content.
        if number == 1 and FRONTMATTER.match(raw):
            in_frontmatter = True
        elif in_frontmatter and FRONTMATTER.match(raw):
            in_frontmatter = False
            infos.append(LineInfo(number, "meta", (), 0, raw, False))
            previous_kind = "meta"
            continue
        if in_frontmatter:
            infos.append(LineInfo(number, "meta", (), 0, raw, False))
            previous_kind = "meta"
            continue

        # A table row is a grid of cells, not a sentence. Scoring one as prose
        # reads the whole block as a single run-on.
        if TABLE_ROW.match(raw):
            infos.append(LineInfo(number, "table", (), 0, raw, False))
            previous_kind = "table"
            continue

        fence = FENCE.match(raw)
        if fence:
            marker = fence.group(1)[0]
            if not in_fence:
                in_fence, fence_marker = True, marker
            elif marker == fence_marker:
                in_fence, fence_marker = False, ""
            infos.append(LineInfo(number, "code", (), 0, raw, False))
            previous_kind = "code"
            continue
        if in_fence:
            infos.append(LineInfo(number, "code", (), 0, raw, False))
            previous_kind = "code"
            continue

        comment = MODE_COMMENT.match(raw)
        if comment:
            declaration = comment.group(1).split("·")[0].strip()
            pending = declaration or None
            infos.append(LineInfo(number, "meta", (), 0, raw, False))
            previous_kind = "meta"
            continue

        if not raw.strip():
            infos.append(LineInfo(number, "blank", (), 0, "", False))
            previous_kind = "blank"
            continue

        if HEADING.match(raw):
            stack.clear()
            infos.append(LineInfo(number, "heading", (), 0, raw, True))
            previous_kind = "heading"
            continue

        modes, depth, content, is_marker, prefix = classify_body(raw, stack, markers)
        starts = is_marker or previous_kind in BLOCK_STARTING_KINDS
        declared = pending if starts else None
        infos.append(
            LineInfo(number, "text", modes, depth, content, starts, declared, prefix)
        )
        if starts:
            pending = None
        previous_kind = "text"

    return infos


def group_lines(infos: list[LineInfo]) -> list[Span]:
    spans: list[Span] = []
    buffer: list[str] = []
    prefixes: list[int] = []
    current: LineInfo | None = None

    def flush() -> None:
        nonlocal buffer, prefixes, current
        # Joined without stripping: trimming here would shift every offset out
        # of step with the recorded prefixes.
        body = "\n".join(buffer)
        if current is not None and body.strip():
            spans.append(
                Span(
                    current.modes,
                    body,
                    current.number,
                    current.depth,
                    current.declared,
                    tuple(prefixes),
                )
            )
        buffer = []
        prefixes = []
        current = None

    for info in infos:
        if info.kind != "text":
            flush()
            continue
        if current is None or info.starts or info.modes != current.modes:
            flush()
            current = info
        buffer.append(info.content)
        prefixes.append(info.prefix)
    flush()
    return spans


def segment(text: str, config: dict) -> list[Span]:
    return group_lines(classify_lines(text, config))


def count_words(text: str) -> int:
    return len(WORD.findall(text))


def mask(text: str) -> str:
    """Blank out code spans and URLs, preserving length so offsets stay valid.

    A masked run reads as a single word, which is how an identifier should count
    against a sentence limit.
    """
    masked = URL.sub(lambda match: "x" * len(match.group(0)), text)
    return CODE_SPAN.sub(lambda match: "x" * len(match.group(0)), masked)


def is_abbreviation(text: str, dot_index: int) -> bool:
    match = TRAILING_TOKEN.search(text[: dot_index + 1])
    if not match:
        return False
    token = match.group(1).lower().rstrip(".")
    return token in ABBREVIATIONS or len(token) == 1


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Offsets of each sentence in already-masked text."""
    sentences: list[tuple[int, int]] = []
    start = 0
    for match in SENTENCE_END.finditer(text):
        end = match.end()
        following = text[end : end + 1]
        if following and not following.isspace():
            continue
        if is_abbreviation(text, match.start()):
            continue
        sentences.append((start, end))
        while end < len(text) and text[end].isspace():
            end += 1
        start = end
    if start < len(text) and text[start:].strip():
        sentences.append((start, len(text)))
    return sentences


def iter_tokens(text: str) -> list[tuple[int, str]]:
    return [(match.start(), match.group(0)) for match in WORD.finditer(text)]


def normalize(token: str) -> str:
    return token.lower().strip(".,;:")


def is_participle(token: str) -> bool:
    word = normalize(token)
    if word in IRREGULAR_PARTICIPLES:
        return True
    return word.endswith("ed") and len(word) >= 4 and not word.endswith("eed")


def locate(span: Span, offset: int) -> tuple[int, int]:
    index = span.text.count("\n", 0, offset)
    last_break = span.text.rfind("\n", 0, offset)
    prefix = span.prefixes[index] if index < len(span.prefixes) else 0
    return span.start_line + index, offset - last_break + prefix


def strip_marker(text: str) -> tuple[str, int]:
    """Drop a leading admonition label so the rule sees the sentence itself."""
    for pattern in (ALERT, LEAD_WORD):
        match = pattern.match(text)
        if match:
            rest = text[match.end() :]
            stripped = rest.lstrip()
            return stripped, match.end() + len(rest) - len(stripped)
    return text, 0


def gated_out(span: Span, params: dict) -> bool:
    """An imperative-only rule stays silent on an item not written as a command.

    A bullet list holds either commands or noun phrases, and structure cannot
    tell them apart. The item's own opening word can.
    """
    if not params.get("imperative_only"):
        return False
    return not opens_with_command(iter_tokens(mask(span.text)))


def check_sentence_length(span, params, config, path_label):
    limit = params.get("max_words")
    if not limit:
        return []
    masked = mask(span.text)
    violations = []
    for start, end in split_sentences(masked):
        count = count_words(masked[start:end])
        if count > limit:
            line, column = locate(span, start)
            violations.append(
                Violation(
                    path_label,
                    line,
                    column,
                    "sentence-length",
                    f"{count} words (max {limit})",
                )
            )
    return violations


def check_passive_voice(span, params, config, path_label):
    if gated_out(span, params):
        return []
    masked = mask(span.text)
    tokens = iter_tokens(masked)
    violations = []
    for index, (offset, token) in enumerate(tokens):
        if normalize(token) not in BE_FORMS:
            continue
        for next_offset, next_token in tokens[index + 1 : index + 4]:
            if is_participle(next_token):
                line, column = locate(span, offset)
                phrase = " ".join(
                    span.text[offset : next_offset + len(next_token)].split()
                )
                violations.append(
                    Violation(
                        path_label,
                        line,
                        column,
                        "passive-voice",
                        f'"{phrase}"',
                        True,
                    )
                )
                break
    return violations


def check_ing_form(span, params, config, path_label):
    if gated_out(span, params):
        return []
    exempt = ing_exemptions(config)
    violations = []
    for offset, token in iter_tokens(mask(span.text)):
        word = normalize(token)
        if not word.endswith("ing") or len(word) < 5 or word in exempt:
            continue
        line, column = locate(span, offset)
        violations.append(
            Violation(path_label, line, column, "ing-form", f'"{token}"', True)
        )
    return violations


def check_verb_form(span, params, config, path_label):
    if gated_out(span, params):
        return []
    modals = {word.lower() for word in config.get("modal_verbs", [])}
    tokens = iter_tokens(mask(span.text))
    violations = []
    run_start: tuple[int, str] | None = None
    run_length = 0

    for offset, token in tokens:
        word = normalize(token)
        if word in modals:
            line, column = locate(span, offset)
            violations.append(
                Violation(
                    path_label, line, column, "verb-form", f'modal "{token}"', True
                )
            )
        if word in AUX_FORMS:
            if run_length == 0:
                run_start = (offset, token)
            run_length += 1
            continue
        if run_length >= 2 and run_start:
            line, column = locate(span, run_start[0])
            violations.append(
                Violation(
                    path_label,
                    line,
                    column,
                    "verb-form",
                    "stacked auxiliaries",
                    True,
                )
            )
        run_length = 0

    if run_length >= 2 and run_start:
        line, column = locate(span, run_start[0])
        violations.append(
            Violation(
                path_label, line, column, "verb-form", "stacked auxiliaries", True
            )
        )
    return violations


def check_warning_order(span, params, config, path_label):
    body, shift = strip_marker(mask(span.text))
    sentences = split_sentences(body)
    if not sentences:
        return []
    start, end = sentences[0]
    match = SUBORDINATE_PREFIX.match(body[start:end].lstrip())
    if not match:
        return []
    offset = shift + start + (len(body[start:end]) - len(body[start:end].lstrip()))
    line, column = locate(span, offset)
    return [
        Violation(
            path_label,
            line,
            column,
            "warning-order",
            f'sentence opens with "{match.group(1)}"',
        )
    ]


def looks_imperative(token: str) -> bool:
    """Crude base-verb test: no tagger, so rely on shape and a stoplist."""
    word = normalize(token)
    if not word.isalpha() or len(word) < 2 or word in FUNCTION_WORDS:
        return False
    if word.endswith(("ed", "ing", "ly")):
        return False
    return not (word.endswith("s") and not word.endswith("ss"))


def opens_with_command(tokens: list[tuple[int, str]]) -> bool:
    """Whether a span reads as an instruction rather than a statement.

    Many words are both noun and verb. "Access is granted" opens with one, but
    the finite verb straight after it makes the opener a subject.
    """
    if not tokens or not looks_imperative(tokens[0][1]):
        return False
    return not (len(tokens) > 1 and normalize(tokens[1][1]) in SUBJECT_MARKERS)


def check_paragraph_length(span, params, config, path_label):
    limit = params.get("max_sentences")
    if not limit:
        return []
    count = len(split_sentences(mask(span.text)))
    if count <= limit:
        return []
    line, column = locate(span, 0)
    return [
        Violation(
            path_label,
            line,
            column,
            "paragraph-length",
            f"{count} sentences (max {limit})",
        )
    ]


def check_one_instruction(span, params, config, path_label):
    """Only a coordinator directly joining two commands counts.

    A determiner after the coordinator means a second clause rather than a
    second imperative, and passive-voice already covers that shape.
    """
    if gated_out(span, params):
        return []
    masked = mask(span.text)
    violations = []
    for start, end in split_sentences(masked):
        tokens = iter_tokens(masked[start:end])
        if not opens_with_command(tokens):
            continue
        for index, (offset, token) in enumerate(tokens[1:], start=1):
            if normalize(token) not in COORDINATORS:
                continue
            following = tokens[index + 1 : index + 2]
            if following and looks_imperative(following[0][1]):
                line, column = locate(span, start + offset)
                violations.append(
                    Violation(
                        path_label,
                        line,
                        column,
                        "one-instruction",
                        f'"{token}" joins a second command',
                        True,
                    )
                )
                break
    return violations


def check_noun_cluster(span, params, config, path_label):
    limit = params.get("max_run", 3)
    masked = mask(span.text)
    imperative_mode = span.mode in {PROCEDURAL, WARNING, LIST_ITEM}
    violations = []

    for start, end in split_sentences(masked):
        tokens = iter_tokens(masked[start:end])
        if imperative_mode and opens_with_command(tokens):
            tokens = tokens[1:]
        run: list[tuple[int, str]] = []
        for offset, token in tokens + [(-1, "")]:
            word = normalize(token)
            counts = (
                word.isalpha()
                and word not in FUNCTION_WORDS
                and not word.endswith("ly")
            )
            # A bare -s ending is the only signal available for a finite verb
            # without a tagger. Include the token, then close the run: a head
            # noun may be plural, but a verb cannot continue the cluster.
            closes = counts and word.endswith("s") and not word.endswith("ss")
            if counts:
                run.append((offset, token))
                if not closes:
                    continue
            if len(run) > limit:
                line, column = locate(span, start + run[0][0])
                phrase = " ".join(item[1] for item in run)
                violations.append(
                    Violation(
                        path_label,
                        line,
                        column,
                        "noun-cluster",
                        f'{len(run)} words: "{phrase}"',
                        True,
                    )
                )
            run = []
    return violations


def phrase_pattern(phrase: str) -> "re.Pattern[str]":
    """Match a phrase across a line wrap, at word boundaries."""
    return re.compile(
        r"\b" + r"\s+".join(re.escape(word) for word in phrase.split()) + r"\b",
        re.IGNORECASE,
    )


def check_filler(span, params, config, path_label):
    masked = mask(span.text)
    violations = []
    for phrase in config.get("filler_phrases", []):
        for match in phrase_pattern(phrase).finditer(masked):
            line, column = locate(span, match.start())
            violations.append(
                Violation(path_label, line, column, "filler", f'"{phrase}"')
            )
    return violations


def sibling_groups(spans: list[Span]) -> list[list[Span]]:
    """Runs of consecutive list items sharing a depth."""
    groups: list[list[Span]] = []
    current: list[Span] = []
    for span in spans:
        if span.mode == LIST_ITEM and (not current or span.depth == current[0].depth):
            current.append(span)
            continue
        if len(current) > 1:
            groups.append(current)
        current = [span] if span.mode == LIST_ITEM else []
    if len(current) > 1:
        groups.append(current)
    return groups


def check_list_parallel(spans, config, path_label):
    violations = []
    for group in sibling_groups(spans):
        forms: dict[str, list[Span]] = {}
        for span in group:
            tokens = iter_tokens(mask(span.text))
            form = "imperative" if opens_with_command(tokens) else "other"
            forms.setdefault(form, []).append(span)
        if len(forms) < 2:
            continue
        majority = max(forms, key=lambda key: len(forms[key]))
        for form, members in forms.items():
            if form == majority:
                continue
            for span in members:
                violations.append(
                    Violation(
                        path_label,
                        span.start_line,
                        1,
                        "list-parallel",
                        f"form differs from the {majority} majority",
                        True,
                    )
                )
    return violations


def check_nesting_depth(spans, config, path_label):
    limit = config.get("max_nesting_depth", 2)
    return [
        Violation(
            path_label,
            span.start_line,
            1,
            "nesting-depth",
            f"depth {span.depth} (max {limit})",
        )
        for span in spans
        if span.depth > limit
    ]


def check_mode_mismatch(spans, config, path_label):
    """The declaration is never trusted for scoring; here it is audited.

    A label that disagrees with the structure means the writer applied one set
    of constraints while the document asked for another.
    """
    known = set(config["modes"])
    violations = []
    for span in spans:
        if not span.declared:
            continue
        if span.declared not in known:
            detail = f"unknown mode {span.declared!r}"
        elif span.declared != span.mode:
            detail = f"declared {span.declared!r}, structure gives {span.mode!r}"
        else:
            continue
        violations.append(
            Violation(path_label, span.start_line, 1, "mode-mismatch", detail)
        )
    return violations


def check_term_variant(spans, config, path_label):
    """One term per concept, checkable only for terms a project declares itself.

    The approved-word rule cannot be shipped in general. A project's own
    register is the part of it that can be enforced.
    """
    entries = config.get("vocabulary", {}).get("terms", [])
    violations = []
    for span in spans:
        masked = mask(span.text)
        for entry in entries:
            approved = entry["term"]
            for variant in entry.get("instead_of", []):
                for match in phrase_pattern(variant).finditer(masked):
                    line, column = locate(span, match.start())
                    violations.append(
                        Violation(
                            path_label,
                            line,
                            column,
                            "term-variant",
                            f'"{variant}" should be "{approved}"',
                        )
                    )
    return violations


def strip_declarations(text: str) -> str:
    """Remove mode comments. Idempotent, and the only step that must run."""
    kept = [line for line in text.splitlines() if not MODE_COMMENT.match(line)]
    stripped = "\n".join(kept)
    if text.endswith("\n") and not stripped.endswith("\n"):
        stripped += "\n"
    return stripped


CHECKERS.update(
    {
        "sentence-length": check_sentence_length,
        "passive-voice": check_passive_voice,
        "ing-form": check_ing_form,
        "verb-form": check_verb_form,
        "warning-order": check_warning_order,
        "paragraph-length": check_paragraph_length,
        "one-instruction": check_one_instruction,
        "noun-cluster": check_noun_cluster,
        "filler": check_filler,
    }
)

DOCUMENT_CHECKERS.update(
    {
        "list-parallel": check_list_parallel,
        "nesting-depth": check_nesting_depth,
        "mode-mismatch": check_mode_mismatch,
        "term-variant": check_term_variant,
    }
)


def active_rules(config: dict) -> set[str]:
    referenced = {rule for rules in config["modes"].values() for rule in rules}
    return referenced | set(config.get("document_rules", []))


def missing_checkers(config: dict) -> list[str]:
    implemented = set(CHECKERS) | set(DOCUMENT_CHECKERS)
    return sorted(active_rules(config) - implemented)


def scan(text: str, path_label: str, config: dict) -> tuple[list[Span], list[Violation]]:
    spans = segment(text, config)
    violations: list[Violation] = []
    for span in spans:
        for rule, params in sorted(effective_rules(span.modes, config).items()):
            checker = CHECKERS.get(rule)
            if checker is None:
                continue
            violations.extend(checker(span, params, config, path_label))

    active = active_rules(config)
    for rule, checker in sorted(DOCUMENT_CHECKERS.items()):
        if rule in active:
            violations.extend(checker(spans, config, path_label))
    return spans, sorted(violations)


def density(violations: list[Violation], words: int) -> float:
    if not words:
        return 0.0
    return len(violations) * 100 / words


def summarize(spans: list[Span], violations: list[Violation]) -> dict:
    """Heuristic findings are counted separately so the headline stays exact."""
    words = sum(count_words(span.text) for span in spans)
    exact = [violation for violation in violations if not violation.approximate]
    return {
        "words": words,
        "violations": len(violations),
        "approximate": len(violations) - len(exact),
        "per_100_words": round(density(violations, words), 2),
        "exact_per_100_words": round(density(exact, words), 2),
    }


def format_report(
    spans: list[Span], violations: list[Violation], path_label: str
) -> str:
    stats = summarize(spans, violations)
    lines = [
        f"{violation.path}:{violation.line}:{violation.column}: "
        f"{violation.rule} {violation.detail}".rstrip()
        + ("  ~" if violation.approximate else "")
        for violation in violations
    ]
    lines.append(
        f"{path_label}: {stats['violations']} violations "
        f"({stats['approximate']} approximate) "
        f"· {stats['words']} words scanned "
        f"· {stats['per_100_words']:.1f} per 100 words "
        f"· exact {stats['exact_per_100_words']:.1f}"
    )
    return "\n".join(lines)


def json_report(
    spans: list[Span], violations: list[Violation], path_label: str
) -> str:
    payload = {"path": path_label, **summarize(spans, violations)}
    payload["findings"] = [asdict(violation) for violation in violations]
    return json.dumps(payload, indent=2)


def format_spans(spans: list[Span], path_label: str) -> str:
    rows = []
    for span in spans:
        declared = f" declared={span.declared}" if span.declared else ""
        rows.append(
            f"{path_label}:{span.start_line}: "
            f"{'>'.join(span.modes)} depth={span.depth} "
            f"words={count_words(span.text)}{declared}"
        )
    return "\n".join(rows)


def read_sources(files: list[Path] | None, use_stdin: bool) -> list[tuple[str, str]]:
    if use_stdin:
        return [("<stdin>", sys.stdin.read())]
    return [(str(path), path.read_text()) for path in files or []]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Lint markdown against beacon.")
    parser.add_argument("--rules", type=Path, default=None)
    parser.add_argument(
        "--vocabulary",
        type=Path,
        default=None,
        help=f"project term register (default: {DEFAULT_VOCABULARY} when present)",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("check", "score a document and report violations"),
        ("spans", "show the modes derived from document structure"),
        ("strip", "remove mode declarations and print the result"),
    ):
        subcommand = subcommands.add_parser(name, help=help_text)
        subcommand.add_argument("--file", type=Path, action="append")
        subcommand.add_argument("--stdin", action="store_true")
        if name == "check":
            subcommand.add_argument("--json", action="store_true")

    subcommands.add_parser("table", help="render the steerable mode table")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        config = load_config(args.rules)
        if args.command == "table":
            print(render_table(config))
            return 0
        config["vocabulary"] = load_vocabulary(args.vocabulary)
        sources = read_sources(args.file, args.stdin)
    except (OSError, ConfigError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    terms = config["vocabulary"]["terms"]
    if terms:
        register = args.vocabulary or DEFAULT_VOCABULARY
        note = f"vocabulary register {register} ({len(terms)} terms)"
    else:
        note = "no vocabulary register; term checks are inactive"
    print(f"note: {note}", file=sys.stderr)

    if not sources:
        print("ERROR: pass --file or --stdin", file=sys.stderr)
        return 2

    exit_code = 0
    for label, text in sources:
        if args.command == "spans":
            print(format_spans(segment(text, config), label))
            continue
        if args.command == "strip":
            sys.stdout.write(strip_declarations(text))
            continue
        spans, violations = scan(text, label, config)
        render = json_report if args.json else format_report
        print(render(spans, violations, label))
        if violations:
            exit_code = 1

    pending = missing_checkers(config)
    if pending:
        print(
            f"note: no checker implemented yet for {', '.join(pending)}",
            file=sys.stderr,
        )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
