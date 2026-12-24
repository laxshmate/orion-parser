"""Tests for automatic encoding detection."""

from __future__ import annotations

from pathlib import Path

import pytest

from orionparser.core.encoding import read_file


class TestReadFile:
    def test_utf8(self, tmp_path):
        p = tmp_path / "utf8.py"
        p.write_text("# UTF-8\nx = 'hello'\n", encoding="utf-8")
        result = read_file(p)
        assert "hello" in result

    def test_utf8_bom(self, tmp_path):
        p = tmp_path / "bom.py"
        p.write_bytes(b"\xef\xbb\xbf# BOM\nx = 1\n")
        result = read_file(p)
        assert "x = 1" in result

    def test_shift_jis(self, tmp_path):
        p = tmp_path / "sjis.py"
        content = "# Shift_JIS テスト\nx = 'こんにちは'\n"
        p.write_bytes(content.encode("shift_jis"))
        result = read_file(p)
        assert "こんにちは" in result

    def test_euc_jp(self, tmp_path):
        p = tmp_path / "eucjp.py"
        content = "# EUC-JP テスト\nx = 'テスト'\n"
        p.write_bytes(content.encode("euc-jp"))
        result = read_file(p)
        assert "テスト" in result

    def test_latin1(self, tmp_path):
        p = tmp_path / "latin1.py"
        content = "# café\nx = 1\n"
        p.write_bytes(content.encode("latin-1"))
        result = read_file(p)
        assert "x = 1" in result

    def test_empty_file(self, tmp_path):
        p = tmp_path / "empty.py"
        p.write_bytes(b"")
        result = read_file(p)
        assert result == ""

    def test_ascii(self, tmp_path):
        p = tmp_path / "ascii.py"
        p.write_bytes(b"x = 1\n")
        result = read_file(p)
        assert "x = 1" in result


# (a C `.i` is read as UTF-8 with the bytes that are not UTF-8 kept one character each, as Clang's lexer sees them —
# spec 12.21 R15, audit8; a C++ `.ii` still falls back to the detected legacy charset)
@pytest.mark.parametrize("suffix, legacy", [(".i", 'const char *unit = "\udcb5s";\n'),
                                            (".ii", 'const char *unit = "\u00b5s";\n')])
def test_preprocessed_file_prefers_utf8_with_legacy_fallback(tmp_path, monkeypatch, suffix, legacy):
    from orionparser.registry import get_pipeline

    path = tmp_path / ("literal" + suffix)
    pipeline = get_pipeline(path)
    monkeypatch.setattr("chardet.detect", lambda raw: {"encoding": "ISO-8859-1"})
    text = 'const char *unit = "µs";\n'
    path.write_bytes(text.encode("utf-8-sig"))
    assert pipeline.preprocess_file(path) == text
    path.write_bytes(text.encode("latin-1"))
    assert pipeline.preprocess_file(path) == legacy


# Source that is valid UTF-8 (ASCII included) is read as it is: chardet took each of these for another charset
# (UTF-7, HZ-GB-2312, ISO-2022, the charset a text inside it declares) and changed the text.
@pytest.mark.parametrize("raw", [
    b"x = 1+AOk;\n",
    b"var s = \"+AOk-\";\nx = a+-1;\n",
    b"int x = a+AOk;\nint y = +-z;\n",
    b"x+AOk|0",
    b"/* +ZeZnLIqe */\n",
    b"r = /~{ab~}/;\n",
    b"x = \"~{<:Ky~}\";\n",
    b"s = \"\x1b$B$3$s\x1b(B\";\n",
    b"s = \"\x1b$)C\x0e!!\x0f\";\n",
    b"s = \"\x1b(I1\x1b(B\";\n",
    b"h = '<meta charset=\"cp037\">';\n",
    b"h = '<meta charset=\"cp864\">'; x = y % 2;\n",
    b"h = '<meta charset=\"utf-7\">+AOk';\n",
    b"# coding: cp500\nx = 1\n",
    "s = \"\u00e9+AOk\"; // \u65e5\u672c\n".encode(),
])
def test_utf8_source_is_not_reread_as_another_charset(tmp_path, raw):
    path = tmp_path / "source.js"
    path.write_bytes(raw)
    assert read_file(path) == raw.decode("utf-8")
    path.write_bytes(b"\xef\xbb\xbf" + raw)
    assert read_file(path) == raw.decode("utf-8")


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"])
def test_byte_order_mark_of_utf16_and_utf32(tmp_path, codec):
    text = "const s = 'a+AOk \u65e5';\n"
    path = tmp_path / "wide.ts"
    path.write_bytes(("\ufeff" + text).encode(codec))
    assert read_file(path).removeprefix("\ufeff") == text


@pytest.mark.parametrize("codec, text", [
    ("latin-1", ("// Cette fonction v\u00e9rifie les donn\u00e9es re\u00e7ues avant de les enregistrer.\n"
                "// Apr\u00e8s l'op\u00e9ration, le r\u00e9sultat est renvoy\u00e9 \u00e0 l'appelant d\u00e9j\u00e0 pr\u00eat.\n"
                "x = a+-1;\n")),
    ("shift_jis", "// \u65e5\u672c\u8a9e\u306e\u30b3\u30e1\u30f3\u30c8\u3067\u3059\nx = '\u3053\u3093\u306b\u3061\u306f' + a+-1;\n"),
])
def test_legacy_charsets_are_still_detected(tmp_path, codec, text):
    path = tmp_path / "legacy.js"
    path.write_bytes(text.encode(codec))
    assert read_file(path) == text


# A source that is not UTF-8 is not turned into another text by a charset whose ASCII bytes mean something else.
@pytest.mark.parametrize("estimate", ["cp037", "cp864", "utf-7", "hz"])
def test_estimate_that_rereads_ascii_is_not_used(tmp_path, monkeypatch, estimate):
    path = tmp_path / "legacy.js"
    path.write_bytes(b"x = a+-1; // ~ % \xe9\n")
    monkeypatch.setattr("chardet.detect", lambda raw: {"encoding": estimate})
    assert read_file(path) == "x = a+-1; // ~ % \ufffd\n"
