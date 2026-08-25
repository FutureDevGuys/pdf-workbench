"""Interactive menu tests with scripted input."""
import pytest
from conftest import ASSET_PAGE_COUNT
from helpers import npages, page_text

from pdfworkbench import menu
from pdfworkbench.menu import Session


@pytest.fixture(autouse=True)
def no_color(monkeypatch):
    monkeypatch.setattr(menu, "USE_COLOR", False)


def test_quit_immediately(feed_input, capsys):
    feed_input("q")
    menu.run()
    assert "Done." in capsys.readouterr().out


def test_menu_lists_groups_and_items(feed_input, capsys):
    feed_input("q")
    menu.run()
    out = capsys.readouterr().out
    for group in ["Build & combine", "Edit pages", "Convert & extract",
                  "Stamp & decorate", "Secure & inspect", "Maintain"]:
        assert group in out
    assert "Text watermark" in out
    assert "37)" in out


def test_unknown_option_message(feed_input, capsys):
    feed_input("999", "q")
    menu.run()
    assert "Unknown option" in capsys.readouterr().out


def test_keyword_prefix_suggestions(feed_input, capsys):
    feed_input("ext", "q")  # extract / extract-images both match
    menu.run()
    assert "Did you mean" in capsys.readouterr().out


def test_eof_exits_cleanly(feed_input, capsys):
    feed_input()  # empty queue -> EOFError on first prompt
    menu.run()
    assert "Done." in capsys.readouterr().out


def test_cancel_inside_prompt(feed_input, capsys):
    feed_input("8", "q", "q")  # rotate -> cancel at PDF prompt -> quit
    menu.run()
    assert "(cancelled)" in capsys.readouterr().out


def test_combine_flow(assets, tmp_path, feed_input, capsys):
    out = tmp_path / "menu_combined.pdf"
    feed_input(
        "2",            # Combine a folder
        str(assets),    # folder
        "n",            # include subfolders
        "n",            # include previous outputs
        "y",            # combine in this order
        "y",            # standard image settings
        str(out),       # output pdf
        "n",            # no cover sheet
        "n",            # no table of contents
        "n",            # don't open it
        "q",
    )
    menu.run()
    assert out.exists()
    assert npages(out) == ASSET_PAGE_COUNT
    assert "Created:" in capsys.readouterr().out


def test_extract_flow_via_keyword(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_extract.pdf"
    feed_input(
        "extract",          # by keyword instead of number
        str(invoice_pdf),   # input pdf
        "last-1",           # spec
        str(out),           # output
        "n",                # don't open
        "q",
    )
    menu.run()
    assert "INVOICE_P5" in page_text(out, 0)


def test_rotate_flow_bad_then_good_spec(invoice_pdf, tmp_path, feed_input, capsys):
    out = tmp_path / "menu_rotate.pdf"
    feed_input(
        "8", str(invoice_pdf),
        "banana",   # invalid spec -> re-prompt
        "all",      # valid spec
        "90",
        str(out), "n", "q",
    )
    menu.run()
    assert "Problem:" in capsys.readouterr().out
    assert out.exists()


def test_info_flow(invoice_pdf, feed_input, capsys):
    feed_input("27", str(invoice_pdf), "q")
    menu.run()
    assert "Pages:       5" in capsys.readouterr().out


def test_watermark_flow(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_wm.pdf"
    feed_input(
        "20", str(invoice_pdf),
        "REVIEWCOPY",   # text
        "all",          # pages
        "0.3",          # opacity
        "0",            # angle (0 so extraction is reliable)
        str(out), "n", "q",
    )
    menu.run()
    assert "REVIEWCOPY" in page_text(out, 0)


def test_session_remembers_last_pdf(invoice_pdf, tmp_path, feed_input, capsys):
    out1 = tmp_path / "a.pdf"
    out2 = tmp_path / "b.pdf"
    feed_input(
        "6", str(invoice_pdf), "1", str(out1), "n",   # extract once
        "6", "", "2", str(out2), "n",                 # blank accepts remembered pdf
        "q",
    )
    menu.run()
    assert out1.exists() and out2.exists()
    assert "INVOICE_P2" in page_text(out2, 0)


def test_deps_status_via_menu(feed_input, capsys):
    feed_input("35", "n", "q")  # show status, decline install
    menu.run()
    assert "requirements" in capsys.readouterr().out


def test_repair_flow(invoice_pdf, tmp_path, feed_input, capsys):
    out = tmp_path / "menu_repair.pdf"
    feed_input("33", str(invoice_pdf), str(out), "n", "q")
    menu.run()
    assert out.exists()
    assert "Recovered 5 page(s)." in capsys.readouterr().out


def test_menu_survives_operation_error(tmp_path, feed_input, capsys):
    (tmp_path / "empty").mkdir()
    feed_input(
        "2", str(tmp_path / "empty"), "n", "n",   # combine empty folder
        "q",
    )
    menu.run()
    out = capsys.readouterr().out
    assert "No supported files" in out
    assert "Done." in out  # got back to the menu and quit normally


def test_prompt_helpers(monkeypatch):
    answers = iter(["q"])
    monkeypatch.setattr("builtins.input", lambda *_a: next(answers))
    with pytest.raises(menu.Cancelled):
        menu.ask("Anything")


def test_session_dataclass_defaults():
    s = Session()
    assert s.last_pdf is None
    assert s.password_cache == {}
