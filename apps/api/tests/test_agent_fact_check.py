"""The fact check's code rules: units, and what overrules the model."""

from api.agent.fact_check import (
    CheckReply,
    UnitVerdict,
    Verdict,
    apply_rules,
    split_units,
)

CV = """Android Developer, BIBA, 11/2023 - present
- Raised test coverage from ~10% to ~80% with JUnit and Espresso.
- Led the migration of the app to Jetpack Compose.
B.Sc. Electrical and Electronics Engineering, 2018"""


def test_a_letter_splits_into_sentences_with_exact_offsets() -> None:
    letter = (
        "Guten Tag,\n\n"
        "ich habe einen B.Sc. in Electrical Engineering. Bei BIBA nutze ich z. B. Kotlin!\n"
        "Mit freundlichen Grüßen"
    )
    units = split_units(letter, "letter")

    assert [u.text for u in units] == [
        "Guten Tag,",
        "ich habe einen B.Sc. in Electrical Engineering.",
        "Bei BIBA nutze ich z. B. Kotlin!",
        "Mit freundlichen Grüßen",
    ]
    assert all(letter[u.start : u.end] == u.text for u in units)


def test_a_cv_splits_into_lines_without_markdown_marks() -> None:
    cv = "# Sam Doe\n\n## Experience\n- **Raised** coverage to 80%.\n"
    units = split_units(cv, "cv")

    assert [u.text for u in units] == ["Sam Doe", "Experience", "Raised** coverage to 80%."]
    assert all(cv[u.start : u.end] == u.text for u in units)


def verdicts(*answers: tuple[int, Verdict, list[str]]) -> CheckReply:
    return CheckReply(
        units=[UnitVerdict(unit=i, verdict=v, cv_quotes=q, reason="") for i, v, q in answers]
    )


def check(draft: list[str], reply: CheckReply) -> list[tuple[Verdict, str]]:
    units = split_units("\n".join(draft), "cv")
    return [(u.verdict, u.reason) for u in apply_rules(units, reply, CV)]


def test_a_real_quote_with_the_numbers_is_supported() -> None:
    result = check(
        ["Erhöhte die Testabdeckung von 10 auf 80 Prozent."],
        verdicts((0, Verdict.SUPPORTED, ["Raised test coverage from ~10% to ~80%"])),
    )
    assert result == [(Verdict.SUPPORTED, "")]


def test_a_unit_without_a_verdict_is_unsupported() -> None:
    result = check(["Guten Tag,", "Sechs Jahre Kotlin."], verdicts((0, Verdict.NO_CLAIM, [])))
    assert result[1] == (Verdict.UNSUPPORTED, "the checker gave no verdict")


def test_invented_evidence_is_unsupported() -> None:
    result = check(
        ["Leitete ein Team von fünf Entwicklern."],
        verdicts((0, Verdict.SUPPORTED, ["Led a team of five developers"])),
    )
    assert result[0][0] is Verdict.UNSUPPORTED
    assert "isn't in the CV" in result[0][1]


def test_a_number_missing_from_the_quotes_is_unsupported() -> None:
    result = check(
        ["Erhöhte die Testabdeckung auf 90 Prozent."],
        verdicts((0, Verdict.SUPPORTED, ["Raised test coverage from ~10% to ~80%"])),
    )
    assert result == [(Verdict.UNSUPPORTED, "90 isn't in the CV text it cites")]


def test_a_number_can_not_hide_in_a_no_claim() -> None:
    result = check(["Seit 6 Jahren entwickle ich Apps."], verdicts((0, Verdict.NO_CLAIM, [])))
    assert result == [(Verdict.UNSUPPORTED, "it has a number, but no CV evidence")]


def test_supported_needs_some_evidence() -> None:
    result = check(["Ich kenne Jetpack Compose."], verdicts((0, Verdict.SUPPORTED, [])))
    assert result == [(Verdict.UNSUPPORTED, "no CV evidence given")]
