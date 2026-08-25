import pytest

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.pagespec import describe_spec_help, parse_page_spec


@pytest.mark.parametrize("spec,total,expected", [
    ("all", 5, [1, 2, 3, 4, 5]),
    ("*", 3, [1, 2, 3]),
    ("1-3,7,last", 8, [1, 2, 3, 7, 8]),
    ("last-1", 3, [3, 2, 1]),
    ("odd", 6, [1, 3, 5]),
    ("even", 6, [2, 4, 6]),
    ("all,!2,!4-5", 6, [1, 3, 6]),
    ("3-1", 5, [3, 2, 1]),
    ("last", 9, [9]),
    ("end", 9, [9]),
    ("2,2,2", 5, [2, 2, 2]),
    ("1 - 3", 5, [1, 2, 3]),          # spaces tolerated
    ("odd,!1", 5, [3, 5]),
    ("all,!odd", 6, [2, 4, 6]),
    ("2-last", 4, [2, 3, 4]),
    ("last-2", 4, [4, 3, 2]),
])
def test_valid_specs(spec, total, expected):
    assert parse_page_spec(spec, total) == expected


@pytest.mark.parametrize("spec", ["", "  ", "0", "99", "abc", "!all", "1-", "-3",
                                  "all,!all", "1..3", "1;3"])
def test_invalid_specs(spec):
    with pytest.raises(WorkbenchError):
        parse_page_spec(spec, 5)


def test_help_mentions_total():
    assert "12 pages" in describe_spec_help(12)
