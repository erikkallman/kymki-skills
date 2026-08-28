"""Tests for the beacon linter: mode inference, steerable rules, post-hoc rules."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
LINT_PATH = SKILL_ROOT / "scripts" / "lint.py"

spec = importlib.util.spec_from_file_location("beacon_lint", LINT_PATH)
lint = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lint
spec.loader.exec_module(lint)

CONFIG = lint.load_config()


def modes_of(text: str) -> list[tuple[str, ...]]:
    return [span.modes for span in lint.segment(text, CONFIG)]


class ModeInference(unittest.TestCase):
    def test_paragraph_is_descriptive(self):
        self.assertEqual(modes_of("The key signs relay requests."), [("descriptive",)])

    def test_ordered_item_is_procedural(self):
        self.assertEqual(modes_of("1. Back up the key."), [("procedural",)])

    def test_unordered_item_is_list_item(self):
        self.assertEqual(modes_of("- Vault access."), [("list-item",)])

    def test_marked_blockquote_is_warning(self):
        self.assertEqual(modes_of("> Warning: do not skip this."), [("warning",)])

    def test_github_alert_is_warning(self):
        self.assertEqual(modes_of("> [!CAUTION] Stop the relay first."), [("warning",)])

    def test_unmarked_blockquote_is_not_warning(self):
        self.assertEqual(modes_of("> The relay signs each request."), [("descriptive",)])

    def test_warning_nested_in_step_stacks_modes(self):
        document = "1. Rotate the key.\n\n   > Warning: confirm the window first.\n"
        spans = lint.segment(document, CONFIG)
        self.assertEqual(spans[1].modes, ("procedural", "warning"))
        self.assertEqual(spans[1].depth, 2)

    def test_heading_is_excluded(self):
        spans = lint.segment("## Rotate the key\n\nThe relay signs requests.\n", CONFIG)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0].text, "The relay signs requests.")

    def test_fenced_code_is_excluded(self):
        document = "Run the tool.\n\n```sh\necho rotate\n```\n\nCheck the output.\n"
        spans = lint.segment(document, CONFIG)
        self.assertEqual([span.text for span in spans], ["Run the tool.", "Check the output."])

    def test_frontmatter_is_excluded(self):
        document = "---\nname: beacon\ndescription: Something long.\n---\n\nThe relay signs.\n"
        spans = lint.segment(document, CONFIG)
        self.assertEqual([span.text for span in spans], ["The relay signs."])

    def test_a_later_horizontal_rule_is_not_frontmatter(self):
        document = "The relay signs.\n\n---\n\nThe vault holds keys.\n"
        spans = lint.segment(document, CONFIG)
        self.assertEqual(len(spans), 3)

    def test_table_rows_are_excluded(self):
        document = "Intro text.\n\n| mode | limit |\n| --- | --- |\n| step | 20 |\n\nAfter.\n"
        spans = lint.segment(document, CONFIG)
        self.assertEqual([span.text for span in spans], ["Intro text.", "After."])

    def test_thing_family_is_not_a_gerund(self):
        self.assertNotIn("ing-form", rules_for("Attention there buys nothing."))

    def test_sibling_items_do_not_merge(self):
        spans = lint.segment("1. Back up the key.\n2. Confirm the window.\n", CONFIG)
        self.assertEqual([span.text for span in spans], ["Back up the key.", "Confirm the window."])


class Declaration(unittest.TestCase):
    def test_comment_is_recorded_on_the_span(self):
        spans = lint.segment("<!-- MODE: procedural -->\n1. Back up the key.\n", CONFIG)
        self.assertEqual(spans[0].declared, "procedural")

    def test_comment_is_not_scored_as_text(self):
        spans = lint.segment("<!-- MODE: descriptive -->\nThe key signs requests.\n", CONFIG)
        self.assertEqual([span.text for span in spans], ["The key signs requests."])

    def test_declaration_does_not_change_derived_mode(self):
        spans = lint.segment("<!-- MODE: warning -->\n1. Back up the key.\n", CONFIG)
        self.assertEqual(spans[0].modes, ("procedural",))
        self.assertEqual(spans[0].declared, "warning")


class RuleCombination(unittest.TestCase):
    def test_nested_modes_take_the_minimum_threshold(self):
        rules = lint.effective_rules(("descriptive", "warning"), CONFIG)
        self.assertEqual(rules["sentence-length"]["max_words"], 20)

    def test_nested_modes_union_their_rules(self):
        rules = lint.effective_rules(("descriptive", "warning"), CONFIG)
        self.assertIn("paragraph-length", rules)
        self.assertIn("warning-order", rules)

    def test_single_mode_keeps_its_own_threshold(self):
        rules = lint.effective_rules(("descriptive",), CONFIG)
        self.assertEqual(rules["sentence-length"]["max_words"], 25)


class RuleSource(unittest.TestCase):
    def test_steerable_projection_excludes_post_hoc_rules(self):
        steerable = lint.projection(CONFIG, "steerable")
        self.assertIn("passive-voice", steerable["procedural"])
        self.assertNotIn("noun-cluster", steerable["procedural"])

    def test_unknown_rule_reference_is_rejected(self):
        broken = {
            "rules": {"a": {"class": "steerable"}},
            "modes": {"procedural": {"b": {}}},
            "warning_markers": [],
            "max_nesting_depth": 2,
        }
        with self.assertRaises(lint.ConfigError):
            lint.validate_config(broken, Path("rules.json"))

    def test_bad_rule_class_is_rejected(self):
        broken = {
            "rules": {"a": {"class": "advisory"}},
            "modes": {},
            "warning_markers": [],
            "max_nesting_depth": 2,
        }
        with self.assertRaises(lint.ConfigError):
            lint.validate_config(broken, Path("rules.json"))


class WordCount(unittest.TestCase):
    def test_hyphenates_and_identifiers_count_once(self):
        self.assertEqual(lint.count_words("Confirm with the on-call engineer."), 5)


def rules_for(text: str) -> list[str]:
    _, violations = lint.scan(text, "doc.md", CONFIG)
    return [violation.rule for violation in violations]


class SentenceSplitting(unittest.TestCase):
    def test_abbreviation_does_not_end_a_sentence(self):
        found = lint.split_sentences("Use approx. 5 keys. Then stop.")
        self.assertEqual(len(found), 2)

    def test_version_number_does_not_end_a_sentence(self):
        found = lint.split_sentences("Install relay 1.2.3 now. Done.")
        self.assertEqual(len(found), 2)

    def test_inline_code_does_not_end_a_sentence(self):
        found = lint.split_sentences(lint.mask("Run `a.b. c` here. Done."))
        self.assertEqual(len(found), 2)

    def test_final_sentence_without_punctuation_is_kept(self):
        self.assertEqual(len(lint.split_sentences("Stop the relay")), 1)

    def test_mask_preserves_length(self):
        text = "Run `relay --rotate` at https://example.com/x now."
        self.assertEqual(len(lint.mask(text)), len(text))


class SentenceLength(unittest.TestCase):
    def test_procedural_limit_is_twenty(self):
        long_step = "1. " + ("alpha " * 22).strip() + "."
        self.assertIn("sentence-length", rules_for(long_step))

    def test_descriptive_limit_is_twenty_five(self):
        paragraph = ("alpha " * 22).strip() + "."
        self.assertNotIn("sentence-length", rules_for(paragraph))

    def test_descriptive_over_twenty_five_reports(self):
        paragraph = ("alpha " * 26).strip() + "."
        self.assertIn("sentence-length", rules_for(paragraph))

    def test_nested_warning_tightens_the_descriptive_limit(self):
        body = ("alpha " * 22).strip() + "."
        self.assertNotIn("sentence-length", rules_for(body))
        self.assertIn("sentence-length", rules_for("> Danger: " + body))


class PassiveVoice(unittest.TestCase):
    def test_passive_construction_reports(self):
        self.assertIn("passive-voice", rules_for("1. The key was rotated."))

    def test_active_construction_is_clean(self):
        self.assertNotIn("passive-voice", rules_for("1. Rotate the key."))

    def test_short_adjective_is_not_a_participle(self):
        self.assertNotIn("passive-voice", rules_for("1. The light is red."))

    def test_intervening_adverb_is_tolerated(self):
        self.assertIn("passive-voice", rules_for("1. The key is not yet rotated."))

    def test_detail_stays_on_one_line_across_a_wrap(self):
        document = "1. The key should be\n   backed up tonight."
        _, violations = lint.scan(document, "doc.md", CONFIG)
        passive = [v for v in violations if v.rule == "passive-voice"]
        self.assertEqual(passive[0].detail, '"be backed"')

    def test_flagged_as_approximate(self):
        _, violations = lint.scan("1. The key was rotated.", "doc.md", CONFIG)
        passive = [v for v in violations if v.rule == "passive-voice"]
        self.assertTrue(passive[0].approximate)


class IngForm(unittest.TestCase):
    def test_gerund_reports(self):
        self.assertIn("ing-form", rules_for("1. Before beginning, stop the relay."))

    def test_exempt_technical_name_is_clean(self):
        self.assertNotIn("ing-form", rules_for("1. Rotate the signing key."))

    def test_short_word_is_not_a_gerund(self):
        self.assertNotIn("ing-form", rules_for("1. Check the ring."))


class VerbForm(unittest.TestCase):
    def test_modal_reports(self):
        self.assertIn("verb-form", rules_for("1. The key should rotate."))

    def test_stacked_auxiliaries_report_once(self):
        rules = rules_for("1. The key has been rotated.")
        self.assertEqual(rules.count("verb-form"), 1)

    def test_simple_tense_is_clean(self):
        self.assertNotIn("verb-form", rules_for("1. Rotate the key."))


class WarningOrder(unittest.TestCase):
    def test_condition_first_reports(self):
        document = "> Warning: If the vault is unreachable, do not proceed."
        self.assertIn("warning-order", rules_for(document))

    def test_command_first_is_clean(self):
        document = "> Warning: Do not proceed if the vault is unreachable."
        self.assertNotIn("warning-order", rules_for(document))

    def test_rule_is_inactive_outside_warnings(self):
        self.assertNotIn("warning-order", rules_for("If the vault fails, stop."))


class ParagraphLength(unittest.TestCase):
    def test_over_six_sentences_reports(self):
        paragraph = " ".join(["Alpha holds."] * 7)
        self.assertIn("paragraph-length", rules_for(paragraph))

    def test_six_sentences_is_clean(self):
        paragraph = " ".join(["Alpha holds."] * 6)
        self.assertNotIn("paragraph-length", rules_for(paragraph))

    def test_rule_is_inactive_in_procedural_mode(self):
        steps = "1. " + " ".join(["Alpha holds."] * 9)
        self.assertNotIn("paragraph-length", rules_for(steps))


class OneInstruction(unittest.TestCase):
    def test_coordinated_commands_report(self):
        document = "1. Back up the key and confirm the window."
        self.assertIn("one-instruction", rules_for(document))

    def test_coordinated_objects_are_clean(self):
        document = "1. Back up the key and the window."
        self.assertNotIn("one-instruction", rules_for(document))

    def test_non_imperative_opening_is_clean(self):
        document = "1. The key rotates and the window closes."
        self.assertNotIn("one-instruction", rules_for(document))


class NounCluster(unittest.TestCase):
    def test_long_run_reports(self):
        document = "The production database migration script fails."
        self.assertIn("noun-cluster", rules_for(document))

    def test_run_of_three_is_clean(self):
        document = "The migration script fails."
        self.assertNotIn("noun-cluster", rules_for(document))

    def test_leading_imperative_does_not_extend_a_run(self):
        document = "1. Confirm rotation window settings."
        self.assertNotIn("noun-cluster", rules_for(document))

    def test_finite_verb_closes_a_run(self):
        document = "The signing key authenticates requests."
        self.assertNotIn("noun-cluster", rules_for(document))

    def test_plural_head_noun_still_counts(self):
        document = "The vault access control lists expire."
        self.assertIn("noun-cluster", rules_for(document))


class Filler(unittest.TestCase):
    def test_filler_phrase_reports(self):
        self.assertIn("filler", rules_for("Prior to launch the relay signs."))

    def test_clean_text_is_clean(self):
        self.assertNotIn("filler", rules_for("Before launch the relay signs."))

    def test_phrase_matches_across_a_line_wrap(self):
        self.assertIn("filler", rules_for("The relay fails due to\nthe fact that keys expire."))


class ListParallel(unittest.TestCase):
    def test_mixed_forms_report_the_minority(self):
        document = "- Rotate the key.\n- Confirm the window.\n- Rotating the vault.\n"
        _, violations = lint.scan(document, "doc.md", CONFIG)
        parallel = [v for v in violations if v.rule == "list-parallel"]
        self.assertEqual(len(parallel), 1)
        self.assertEqual(parallel[0].line, 3)

    def test_uniform_forms_are_clean(self):
        document = "- Rotate the key.\n- Confirm the window.\n- Check the log.\n"
        self.assertNotIn("list-parallel", rules_for(document))

    def test_single_item_is_clean(self):
        self.assertNotIn("list-parallel", rules_for("- Rotating the vault.\n"))


class NestingDepth(unittest.TestCase):
    def test_depth_beyond_the_cap_reports(self):
        document = "1. Outer.\n\n   - Inner item.\n\n     > Warning: deep.\n"
        self.assertIn("nesting-depth", rules_for(document))

    def test_two_levels_are_clean(self):
        document = "1. Outer.\n\n   > Warning: confirm first.\n"
        self.assertNotIn("nesting-depth", rules_for(document))


class ImperativeGate(unittest.TestCase):
    def test_warning_now_checks_gerunds(self):
        self.assertIn("ing-form", rules_for("> Warning: Stop beginning the run."))

    def test_command_bullet_is_checked(self):
        self.assertIn("ing-form", rules_for("- Get the existing key."))

    def test_noun_phrase_bullet_is_left_alone(self):
        self.assertNotIn("ing-form", rules_for("- Existing key backup."))

    def test_statement_bullet_escapes_passive_voice(self):
        self.assertNotIn("passive-voice", rules_for("- Access is granted."))

    def test_command_bullet_does_not_escape_passive_voice(self):
        self.assertIn("passive-voice", rules_for("- Confirm the key was rotated."))

    def test_noun_verb_opener_followed_by_a_finite_verb_is_a_statement(self):
        tokens = lint.iter_tokens("Access is granted.")
        self.assertFalse(lint.opens_with_command(tokens))

    def test_same_opener_followed_by_an_object_is_a_command(self):
        tokens = lint.iter_tokens("Access the vault.")
        self.assertTrue(lint.opens_with_command(tokens))

    def test_gate_is_recorded_in_the_rule_source(self):
        rules = lint.effective_rules(("list-item",), CONFIG)
        self.assertTrue(rules["ing-form"]["imperative_only"])

    def test_gate_does_not_survive_a_union_with_an_ungated_mode(self):
        rules = lint.effective_rules(("list-item", "warning"), CONFIG)
        self.assertFalse(rules["ing-form"].get("imperative_only"))

    def test_warning_nested_in_a_bullet_is_fully_checked(self):
        document = "- Existing key backup.\n\n  > Warning: Stop beginning the run.\n"
        self.assertIn("ing-form", rules_for(document))


class SourceColumns(unittest.TestCase):
    def test_column_accounts_for_a_list_marker(self):
        document = "1. Before beginning, stop the relay."
        _, violations = lint.scan(document, "doc.md", CONFIG)
        gerund = [v for v in violations if v.rule == "ing-form"][0]
        self.assertEqual(document[gerund.column - 1 :].split(",")[0], "beginning")

    def test_column_accounts_for_a_continuation_indent(self):
        document = "1. Stop the relay.\n   Before beginning, wait."
        _, violations = lint.scan(document, "doc.md", CONFIG)
        gerund = [v for v in violations if v.rule == "ing-form"][0]
        source = document.splitlines()[gerund.line - 1]
        self.assertEqual(source[gerund.column - 1 :].split(",")[0], "beginning")

    def test_column_accounts_for_a_quote_marker(self):
        document = "> Warning: The relay should stop."
        _, violations = lint.scan(document, "doc.md", CONFIG)
        modal = [v for v in violations if v.rule == "verb-form"][0]
        self.assertEqual(document[modal.column - 1 :].split(" ")[0], "should")


class StripDeclarations(unittest.TestCase):
    def test_mode_comments_are_removed(self):
        document = "<!-- MODE: procedural -->\n1. Stop the relay.\n"
        self.assertEqual(lint.strip_declarations(document), "1. Stop the relay.\n")

    def test_no_residue_remains(self):
        document = "<!-- MODE: procedural -->\n1. Stop.\n\n<!-- MODE: descriptive -->\nText.\n"
        self.assertNotIn("MODE:", lint.strip_declarations(document))

    def test_strip_is_idempotent(self):
        document = "<!-- MODE: procedural -->\n1. Stop the relay.\n"
        once = lint.strip_declarations(document)
        self.assertEqual(lint.strip_declarations(once), once)

    def test_trailing_newline_is_preserved(self):
        self.assertTrue(lint.strip_declarations("Text.\n").endswith("\n"))

    def test_content_is_otherwise_untouched(self):
        document = "# Title\n\nText here.\n\n- Item.\n"
        self.assertEqual(lint.strip_declarations(document), document)


class ModeMismatch(unittest.TestCase):
    def test_disagreement_reports(self):
        document = "<!-- MODE: warning -->\n1. Stop the relay.\n"
        _, violations = lint.scan(document, "doc.md", CONFIG)
        mismatch = [v for v in violations if v.rule == "mode-mismatch"]
        self.assertEqual(len(mismatch), 1)
        self.assertIn("procedural", mismatch[0].detail)

    def test_agreement_is_clean(self):
        document = "<!-- MODE: procedural -->\n1. Stop the relay.\n"
        self.assertNotIn("mode-mismatch", rules_for(document))

    def test_unknown_mode_reports(self):
        document = "<!-- MODE: prose -->\n1. Stop the relay.\n"
        _, violations = lint.scan(document, "doc.md", CONFIG)
        mismatch = [v for v in violations if v.rule == "mode-mismatch"]
        self.assertIn("unknown mode", mismatch[0].detail)

    def test_absent_declaration_is_clean(self):
        self.assertNotIn("mode-mismatch", rules_for("1. Stop the relay."))


class Reporting(unittest.TestCase):
    def test_approximate_findings_are_counted_apart(self):
        document = "1. The key was rotated."
        spans, violations = lint.scan(document, "doc.md", CONFIG)
        stats = lint.summarize(spans, violations)
        self.assertEqual(stats["approximate"], stats["violations"])
        self.assertEqual(stats["exact_per_100_words"], 0.0)

    def test_clean_document_scores_zero(self):
        spans, violations = lint.scan("Rotate the key.", "doc.md", CONFIG)
        self.assertEqual(lint.summarize(spans, violations)["per_100_words"], 0.0)

    def test_json_report_is_valid(self):
        spans, violations = lint.scan("1. The key was rotated.", "doc.md", CONFIG)
        payload = json.loads(lint.json_report(spans, violations, "doc.md"))
        self.assertEqual(payload["path"], "doc.md")
        self.assertEqual(len(payload["findings"]), payload["violations"])


EXAMPLE_REGISTER = SKILL_ROOT / "references" / "vocabulary.example.json"


def with_register(text: str, register: dict) -> list[str]:
    config = dict(CONFIG)
    config["vocabulary"] = register
    _, violations = lint.scan(text, "doc.md", config)
    return [violation.rule for violation in violations]


class VocabularyRegister(unittest.TestCase):
    def test_shipped_example_is_valid(self):
        register = lint.load_vocabulary(EXAMPLE_REGISTER)
        self.assertTrue(register["terms"])

    def test_absent_default_yields_an_empty_register(self):
        self.assertEqual(lint.load_vocabulary(None)["terms"], [])

    def test_named_but_missing_register_is_an_error(self):
        with self.assertRaises(lint.ConfigError):
            lint.load_vocabulary(SKILL_ROOT / "references" / "absent.json")

    def test_term_listing_itself_as_a_variant_is_rejected(self):
        broken = {"terms": [{"term": "vault", "instead_of": ["Vault"]}]}
        with self.assertRaises(lint.ConfigError):
            lint.validate_vocabulary(broken, Path("v.json"))

    def test_variant_claimed_by_two_terms_is_rejected(self):
        broken = {
            "terms": [
                {"term": "vault", "instead_of": ["store"]},
                {"term": "cache", "instead_of": ["store"]},
            ]
        }
        with self.assertRaises(lint.ConfigError):
            lint.validate_vocabulary(broken, Path("v.json"))

    def test_entry_without_a_term_is_rejected(self):
        with self.assertRaises(lint.ConfigError):
            lint.validate_vocabulary({"terms": [{"instead_of": ["x"]}]}, Path("v.json"))


class TermVariant(unittest.TestCase):
    def test_variant_reports_the_approved_term(self):
        register = {"terms": [{"term": "vault", "instead_of": ["secret store"]}]}
        config = dict(CONFIG)
        config["vocabulary"] = register
        _, violations = lint.scan("Write it to the secret store.", "doc.md", config)
        variant = [v for v in violations if v.rule == "term-variant"][0]
        self.assertIn('should be "vault"', variant.detail)

    def test_approved_term_is_clean(self):
        register = {"terms": [{"term": "vault", "instead_of": ["secret store"]}]}
        self.assertNotIn("term-variant", with_register("Write it to the vault.", register))

    def test_variant_matches_across_a_line_wrap(self):
        register = {"terms": [{"term": "vault", "instead_of": ["secret store"]}]}
        rules = with_register("Write it to the secret\nstore now.", register)
        self.assertIn("term-variant", rules)

    def test_empty_register_reports_nothing(self):
        self.assertNotIn(
            "term-variant", with_register("Write it to the secret store.", {"terms": []})
        )


class RegisterExemptions(unittest.TestCase):
    def test_project_term_exempts_its_gerund(self):
        register = {"terms": [{"term": "staging relay"}]}
        self.assertNotIn("ing-form", with_register("1. Restart the staging relay.", register))

    def test_undeclared_gerund_still_reports(self):
        self.assertIn("ing-form", with_register("1. Restart the staging relay.", {"terms": []}))


class GeneratedTable(unittest.TestCase):
    def embedded_table(self) -> str:
        body = (SKILL_ROOT / "SKILL.md").read_text()
        opening = "<!-- table:start -->"
        start = body.index(opening) + len(opening)
        return body[start : body.index("<!-- table:end -->")].strip()

    def test_skill_body_matches_the_rule_source(self):
        self.assertEqual(self.embedded_table(), lint.render_table(CONFIG))

    def test_no_post_hoc_rule_reaches_the_body(self):
        table = lint.render_table(CONFIG)
        for rule, entry in CONFIG["rules"].items():
            if entry["class"] == "post-hoc":
                self.assertNotIn(rule, table)

    def test_every_mode_appears(self):
        table = lint.render_table(CONFIG)
        for mode in CONFIG["modes"]:
            self.assertIn(mode, table)

    def test_body_stays_under_a_hundred_lines(self):
        body = (SKILL_ROOT / "SKILL.md").read_text()
        self.assertLess(len(body.splitlines()), 100)


class CheckerRegistry(unittest.TestCase):
    def test_every_steerable_rule_has_a_checker(self):
        steerable = {
            rule
            for rule, entry in CONFIG["rules"].items()
            if entry["class"] == "steerable"
        }
        self.assertTrue(steerable.issubset(set(lint.CHECKERS)))

    def test_every_active_rule_has_a_checker(self):
        self.assertEqual(lint.missing_checkers(CONFIG), [])

    def test_document_rules_are_declared_in_the_source(self):
        for rule in CONFIG["document_rules"]:
            self.assertIn(rule, CONFIG["rules"])
            self.assertIn(rule, lint.DOCUMENT_CHECKERS)


if __name__ == "__main__":
    unittest.main()
