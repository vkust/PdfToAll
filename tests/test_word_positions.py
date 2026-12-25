"""Tests for PDF word-box enrichment and restored spaces/superscripts."""

from __future__ import annotations

import pytest

from pdftoall.ingest import _enrich_line_from_chars
from pdftoall.model import TextLine, TextRun


def _char(text: str, x0: float, *, size: float = 12.0, top: float = 100.0, width: float = 6.0):
    return {
        "text": text,
        "x0": x0,
        "x1": x0 + width,
        "top": top,
        "bottom": top + size,
        "size": size,
    }


def test_enrichment_restores_space_from_overlapping_glyph():
    first = "предупреждения"
    second = "об"  # noqa: RUF001
    x = 50.0
    chars = []
    for index, char in enumerate(first):
        chars.append(_char(char, x + index * 6.0))
    end_first = x + len(first) * 6.0
    for index, char in enumerate(second):
        chars.append(_char(char, end_first + index * 6.0))
    # A real space glyph whose advance overlaps the next word (compressed
    # justification); geometric gap alone would merge the two words.
    spaces = [_char(" ", end_first, width=2.0)]
    all_chars = [*chars, *spaces]
    line = TextLine(
        text=first + second,
        bbox=(x, 100.0, end_first + len(second) * 6.0, 112.0),
        baseline=109.6,
        font_size=12.0,
        font_name="Times New Roman",
        runs=[TextRun(text=first + second, font_name="Times New Roman", font_size=12.0)],
    )
    assert _enrich_line_from_chars(line, all_chars, spaces) is True
    assert line.text == f"{first} {second}"
    assert len(line.word_boxes) == 2
    assert line.word_boxes[0] == pytest.approx((x, end_first))
    assert line.word_boxes[1][0] == pytest.approx(end_first)
    assert line.runs[0].text == f"{first} {second}"


def test_enrichment_marks_superscript_run_rise():
    chars = [_char(char, 50.0 + index * 6.0) for index, char in enumerate("xxxx")]
    chars.append(_char("2", 74.0, size=8.0, top=98.0, width=4.0))
    line = TextLine(
        text="xxxx2",
        bbox=(50.0, 98.0, 78.0, 112.0),
        baseline=109.6,
        font_size=12.0,
        font_name="Times New Roman",
        runs=[TextRun(text="xxxx2", font_name="Times New Roman", font_size=12.0)],
    )
    assert _enrich_line_from_chars(line, chars, []) is True
    sup_runs = [run for run in line.runs if run.text == "2"]
    assert len(sup_runs) == 1
    assert sup_runs[0].rise == pytest.approx(5.2, abs=0.25)
