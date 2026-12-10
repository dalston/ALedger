"""Tests for hl_ofx -- OFX/QFX/QIF parsing and CSV conversion."""
from __future__ import annotations

import csv
import os
import textwrap

import pytest

from hl.hl_ofx import (
    _close_ofx_tags,
    _parse_ofx_date,
    _parse_qif_date,
    convert_statement_to_csv,
    convert_to_csv,
    detect_format,
    parse_ofx,
    parse_qif,
)


# ── detect_format ─────────────────────────────────────────────────────


class TestDetectFormat:
    def test_ofx_extension(self):
        assert detect_format("statement.ofx") == "ofx"

    def test_qfx_extension(self):
        assert detect_format("bank.qfx") == "ofx"

    def test_qif_extension(self):
        assert detect_format("export.qif") == "qif"

    def test_csv_extension(self):
        assert detect_format("transactions.csv") == "csv"

    def test_unknown_extension(self):
        assert detect_format("readme.txt") == "unknown"

    def test_no_extension(self):
        assert detect_format("file") == "unknown"

    def test_uppercase_extension(self):
        assert detect_format("Statement.OFX") == "ofx"

    def test_path_with_directory(self):
        assert detect_format("/home/user/downloads/bank.qif") == "qif"


# ── _parse_ofx_date ──────────────────────────────────────────────────


class TestParseOfxDate:
    def test_basic_date(self):
        assert _parse_ofx_date("20260115") == "2026-01-15"

    def test_date_with_time(self):
        assert _parse_ofx_date("20260115120000") == "2026-01-15"

    def test_date_with_whitespace(self):
        assert _parse_ofx_date("  20260301  ") == "2026-03-01"

    def test_date_with_timezone(self):
        assert _parse_ofx_date("20260115120000[-5:EST]") == "2026-01-15"

    def test_invalid_date_returns_raw(self):
        assert _parse_ofx_date("notadate") == "notadate"


# ── _parse_qif_date ──────────────────────────────────────────────────


class TestParseQifDate:
    def test_us_format(self):
        assert _parse_qif_date("01/15/2026") == "2026-01-15"

    def test_iso_format(self):
        assert _parse_qif_date("2026-01-15") == "2026-01-15"

    def test_apostrophe_format(self):
        assert _parse_qif_date("01/15'2026") == "2026-01-15"

    def test_dash_us_format(self):
        assert _parse_qif_date("01-15-2026") == "2026-01-15"

    def test_short_year(self):
        assert _parse_qif_date("01/15/26") == "2026-01-15"

    def test_unparseable_returns_raw(self):
        assert _parse_qif_date("garbage") == "garbage"


# ── _close_ofx_tags ──────────────────────────────────────────────────


class TestCloseOfxTags:
    def test_closes_simple_tags(self):
        sgml = "<TRNAMT>-50.00\n<NAME>Grocery Store"
        result = _close_ofx_tags(sgml)
        assert "<TRNAMT>-50.00</TRNAMT>" in result
        assert "<NAME>Grocery Store</NAME>" in result

    def test_preserves_container_tags(self):
        sgml = "<STMTTRN>\n<TRNAMT>-50.00\n</STMTTRN>"
        result = _close_ofx_tags(sgml)
        assert "<STMTTRN>" in result
        assert "</STMTTRN>" in result

    def test_preserves_already_closed(self):
        xml = "<TRNAMT>-50.00</TRNAMT>"
        result = _close_ofx_tags(xml)
        assert "<TRNAMT>-50.00</TRNAMT>" in result


# ── parse_ofx ─────────────────────────────────────────────────────────


class TestParseOfx:
    def _write(self, tmp_path, name, content):
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_parse_ofx_xml(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <DTPOSTED>20260115</DTPOSTED>
                        <TRNAMT>-42.50</TRNAMT>
                        <FITID>202601150001</FITID>
                        <NAME>Walmart Supercenter</NAME>
                        <MEMO>Purchase at store #1234</MEMO>
                      </STMTTRN>
                      <STMTTRN>
                        <TRNTYPE>CREDIT</TRNTYPE>
                        <DTPOSTED>20260120</DTPOSTED>
                        <TRNAMT>1500.00</TRNAMT>
                        <FITID>202601200002</FITID>
                        <NAME>Direct Deposit Payroll</NAME>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "test.ofx", ofx_content)
        txns = parse_ofx(path)
        assert len(txns) == 2
        assert txns[0]["date"] == "2026-01-15"
        assert txns[0]["amount"] == "-42.50"
        assert txns[0]["description"] == "Walmart Supercenter"
        assert txns[0]["type"] == "DEBIT"
        assert txns[0]["fitid"] == "202601150001"
        assert txns[0]["memo"] == "Purchase at store #1234"
        assert txns[1]["date"] == "2026-01-20"
        assert txns[1]["amount"] == "1500.00"
        assert txns[1]["description"] == "Direct Deposit Payroll"

    def test_parse_ofx_sgml(self, tmp_path):
        sgml_content = textwrap.dedent("""\
            OFXHEADER:100
            DATA:OFXSGML
            VERSION:102
            SECURITY:NONE
            ENCODING:USASCII

            <OFX>
            <BANKMSGSRSV1>
            <STMTTRNRS>
            <STMTRS>
            <BANKTRANLIST>
            <STMTTRN>
            <TRNTYPE>DEBIT
            <DTPOSTED>20260215
            <TRNAMT>-99.99
            <FITID>FID001
            <NAME>Amazon.com Purchase
            </STMTTRN>
            </BANKTRANLIST>
            </STMTRS>
            </STMTTRNRS>
            </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "test_sgml.ofx", sgml_content)
        txns = parse_ofx(path)
        assert len(txns) == 1
        assert txns[0]["date"] == "2026-02-15"
        assert txns[0]["amount"] == "-99.99"
        assert txns[0]["description"] == "Amazon.com Purchase"

    def test_parse_ofx_uses_memo_as_description(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <DTPOSTED>20260301</DTPOSTED>
                        <TRNAMT>-25.00</TRNAMT>
                        <FITID>FID002</FITID>
                        <MEMO>Coffee Shop Downtown</MEMO>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "memo_only.ofx", ofx_content)
        txns = parse_ofx(path)
        assert len(txns) == 1
        assert txns[0]["description"] == "Coffee Shop Downtown"

    def test_parse_ofx_skips_incomplete(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <NAME>No date or amount</NAME>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "incomplete.ofx", ofx_content)
        txns = parse_ofx(path)
        assert len(txns) == 0

    def test_parse_ofx_malformed_returns_empty(self, tmp_path):
        path = self._write(tmp_path, "bad.ofx", "this is not XML at all!!!")
        txns = parse_ofx(path)
        assert txns == []


# ── parse_qif ─────────────────────────────────────────────────────────


class TestParseQif:
    def _write(self, tmp_path, name, content):
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_parse_basic_qif(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/15/2026
            T-42.50
            PWalmart Supercenter
            MWeekly grocery shopping
            LExpenses:Food:Grocery
            ^
            D01/20/2026
            T1500.00
            PDirect Deposit
            ^
        """)
        path = self._write(tmp_path, "test.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 2
        assert txns[0]["date"] == "2026-01-15"
        assert txns[0]["amount"] == "-42.50"
        assert txns[0]["description"] == "Walmart Supercenter"
        assert txns[0]["memo"] == "Weekly grocery shopping"
        assert txns[0]["category"] == "Expenses:Food:Grocery"
        assert txns[1]["date"] == "2026-01-20"
        assert txns[1]["amount"] == "1500.00"
        assert txns[1]["description"] == "Direct Deposit"

    def test_parse_qif_memo_fallback(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/15/2026
            T-10.00
            MCoffee Shop
            ^
        """)
        path = self._write(tmp_path, "memo.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 1
        assert txns[0]["description"] == "Coffee Shop"

    def test_parse_qif_with_check_number(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/15/2026
            T-500.00
            N1234
            PRent Payment
            ^
        """)
        path = self._write(tmp_path, "check.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 1
        assert txns[0]["check_num"] == "1234"
        assert txns[0]["description"] == "Rent Payment"

    def test_parse_qif_skips_incomplete(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            PMissing date and amount
            ^
            D01/15/2026
            T-50.00
            PValid Record
            ^
        """)
        path = self._write(tmp_path, "partial.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 1
        assert txns[0]["description"] == "Valid Record"

    def test_parse_qif_no_trailing_separator(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/15/2026
            T-30.00
            PGas Station
        """)
        path = self._write(tmp_path, "noend.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 1
        assert txns[0]["description"] == "Gas Station"

    def test_parse_qif_comma_in_amount(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/15/2026
            T-1,234.56
            PBig Purchase
            ^
        """)
        path = self._write(tmp_path, "comma.qif", qif_content)
        txns = parse_qif(path)
        assert len(txns) == 1
        assert txns[0]["amount"] == "-1234.56"


# ── convert_to_csv ────────────────────────────────────────────────────


class TestConvertToCsv:
    def test_writes_csv_with_header(self, tmp_path):
        txns = [
            {"date": "2026-01-15", "description": "Store A", "amount": "-42.50"},
            {"date": "2026-01-20", "description": "Payroll", "amount": "1500.00"},
        ]
        out = str(tmp_path / "output.csv")
        result = convert_to_csv(txns, out)
        assert result == out
        with open(out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert rows[0] == ["Date", "Description", "Amount"]
        assert rows[1] == ["2026-01-15", "Store A", "-42.50"]
        assert rows[2] == ["2026-01-20", "Payroll", "1500.00"]
        assert len(rows) == 3

    def test_empty_transactions_writes_header_only(self, tmp_path):
        out = str(tmp_path / "empty.csv")
        result = convert_to_csv([], out)
        assert result == out
        with open(out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert rows == [["Date", "Description", "Amount"]]

    def test_auto_creates_temp_file(self):
        txns = [
            {"date": "2026-01-15", "description": "Test", "amount": "-10.00"},
        ]
        result = convert_to_csv(txns)
        assert os.path.isfile(result)
        assert result.endswith(".csv")
        with open(result) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 2
        os.unlink(result)

    def test_empty_auto_temp_file(self):
        result = convert_to_csv([])
        assert os.path.isfile(result)
        with open(result) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert rows == [["Date", "Description", "Amount"]]
        os.unlink(result)


# ── convert_statement_to_csv ──────────────────────────────────────────


class TestConvertStatementToCsv:
    def _write(self, tmp_path, name, content):
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_ofx_end_to_end(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <DTPOSTED>20260115</DTPOSTED>
                        <TRNAMT>-42.50</TRNAMT>
                        <FITID>FID001</FITID>
                        <NAME>Test Store</NAME>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        ofx_path = self._write(tmp_path, "stmt.ofx", ofx_content)
        csv_out = str(tmp_path / "stmt.csv")
        result = convert_statement_to_csv(ofx_path, csv_out)
        assert result == csv_out
        with open(csv_out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 2
        assert rows[1][0] == "2026-01-15"
        assert rows[1][1] == "Test Store"
        assert rows[1][2] == "-42.50"

    def test_qif_end_to_end(self, tmp_path):
        qif_content = textwrap.dedent("""\
            !Type:Bank
            D01/20/2026
            T-75.00
            PGrocery Mart
            ^
        """)
        qif_path = self._write(tmp_path, "stmt.qif", qif_content)
        csv_out = str(tmp_path / "stmt.csv")
        result = convert_statement_to_csv(qif_path, csv_out)
        assert result == csv_out
        with open(csv_out) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 2
        assert rows[1] == ["2026-01-20", "Grocery Mart", "-75.00"]

    def test_csv_passthrough(self, tmp_path):
        csv_path = self._write(tmp_path, "already.csv", "Date,Amount\n2026-01-01,-10\n")
        result = convert_statement_to_csv(csv_path)
        assert result == csv_path

    def test_unknown_format_raises(self, tmp_path):
        path = self._write(tmp_path, "data.txt", "some text")
        with pytest.raises(ValueError, match="Unknown statement format"):
            convert_statement_to_csv(path)

    def test_empty_ofx_raises(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "empty.ofx", ofx_content)
        with pytest.raises(ValueError, match="No transactions parsed"):
            convert_statement_to_csv(path)


# ── CLI main ──────────────────────────────────────────────────────────


class TestCli:
    def _write(self, tmp_path, name, content):
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_main_file_not_found(self, tmp_path):
        from hl.hl_ofx import main
        rc = main([str(tmp_path / "nonexistent.ofx")])
        assert rc == 1

    def test_main_csv_passthrough(self, tmp_path):
        path = self._write(tmp_path, "data.csv", "a,b\n1,2\n")
        from hl.hl_ofx import main
        rc = main([path])
        assert rc == 0

    def test_main_unknown_format(self, tmp_path):
        path = self._write(tmp_path, "data.txt", "text")
        from hl.hl_ofx import main
        rc = main([path])
        assert rc == 1

    def test_main_dry_run(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <DTPOSTED>20260115</DTPOSTED>
                        <TRNAMT>-42.50</TRNAMT>
                        <FITID>FID001</FITID>
                        <NAME>Test Store</NAME>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "test.ofx", ofx_content)
        from hl.hl_ofx import main
        rc = main([path, "--dry-run"])
        assert rc == 0

    def test_main_convert(self, tmp_path):
        ofx_content = textwrap.dedent("""\
            <?xml version="1.0" encoding="UTF-8"?>
            <OFX>
              <BANKMSGSRSV1>
                <STMTTRNRS>
                  <STMTRS>
                    <BANKTRANLIST>
                      <STMTTRN>
                        <TRNTYPE>DEBIT</TRNTYPE>
                        <DTPOSTED>20260115</DTPOSTED>
                        <TRNAMT>-42.50</TRNAMT>
                        <FITID>FID001</FITID>
                        <NAME>Test Store</NAME>
                      </STMTTRN>
                    </BANKTRANLIST>
                  </STMTRS>
                </STMTTRNRS>
              </BANKMSGSRSV1>
            </OFX>
        """)
        path = self._write(tmp_path, "test.ofx", ofx_content)
        out = str(tmp_path / "result.csv")
        from hl.hl_ofx import main
        rc = main([path, "-o", out])
        assert rc == 0
        assert os.path.isfile(out)
