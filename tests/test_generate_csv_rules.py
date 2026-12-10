"""Tests for hl.hl_rules_gen — hledger CSV rules generation."""

import io
import os
import sys
import textwrap

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))
import hl.hl_rules_gen as mod


# ---------------------------------------------------------------------------
# strip_noise
# ---------------------------------------------------------------------------

class TestStripNoise:
    def test_trailing_card_sequence_numbers(self):
        assert mod.strip_noise('Debit Card - Sig Walmart BENTONVILLE AR #1919 #0') == \
            'Walmart'

    def test_single_trailing_hash(self):
        assert mod.strip_noise('CHICK-FIL-A #01234') == 'CHICK-FIL-A'

    def test_pending_marker(self):
        assert mod.strip_noise('Amazon.com (Pending)') == 'Amazon.com'

    def test_processing_prefix(self):
        assert mod.strip_noise('Processing... ACH Deposit') == 'ACH Deposit'

    def test_long_numeric_ids(self):
        assert mod.strip_noise('Visa Purchase 1234567890123') == 'Visa Purchase'

    def test_state_country_suffix(self):
        assert mod.strip_noise('SHELL OIL TXUS') == 'SHELL OIL'

    def test_collapses_whitespace(self):
        assert mod.strip_noise('Debit   Card  -  Sig   Walmart') == \
            'Walmart'

    def test_combined_noise(self):
        assert mod.strip_noise('Processing... Amazon.com (Pending) #1919 #0') == \
            'Amazon.com'

    def test_clean_description_unchanged(self):
        assert mod.strip_noise('Kroger Store') == 'Kroger Store'

    def test_phone_number_stripped(self):
        assert mod.strip_noise('AIR1 888-937-2471 CA') == 'AIR1'
        assert mod.strip_noise('Zelle To JOHN ALSTON 800-531-1401') == 'Zelle To JOHN ALSTON'
        assert mod.strip_noise('SOME VENDOR +1-800-221-0827') == 'SOME VENDOR'

    def test_phone_plus_one_non_tollfree(self):
        assert mod.strip_noise('SOME VENDOR +1-713-874-1519') == 'SOME VENDOR'
        assert mod.strip_noise('ALLEGRO ORGANIZA +1-214-555-0100') == 'ALLEGRO ORGANIZA'

    def test_phone_no_separators(self):
        assert mod.strip_noise('VENDOR 8178089844') == 'VENDOR'

    def test_transaction_codes_stripped(self):
        assert mod.strip_noise('CAMPUS CRUSADE F DONATION 1-D8WG0XA') == \
            'CAMPUS CRUSADE DONATION'
        assert mod.strip_noise('BLOOMERANG NPO The Kings ST-C1Z0S1M6T0C8') == \
            'BLOOMERANG NPO The Kings'

    def test_order_codes_stripped(self):
        assert mod.strip_noise('AMAZON.COM*067FV') == 'AMAZON.COM'
        assert mod.strip_noise('AMZN Mktp US*2N5') == 'AMZN Mktp'

    def test_ac_codes_stripped(self):
        assert mod.strip_noise('SOME VENDOR AC0000036783271') == 'SOME VENDOR'

    def test_bare_numbers_stripped(self):
        assert mod.strip_noise('TACO BELL 020018') == 'TACO BELL'
        assert mod.strip_noise('STARBUCKS 59521') == 'STARBUCKS'
        assert mod.strip_noise('CAMPUS CRUSADE F DONATION 91000014') == \
            'CAMPUS CRUSADE DONATION'

    def test_account_refs_preserved(self):
        result = mod.strip_noise('XFR TO CHECKG x3124')
        assert 'x3124' in result

    def test_real_words_not_stripped(self):
        assert 'DONATION' in mod.strip_noise('CAMPUS CRUSADE F DONATION')


# ---------------------------------------------------------------------------
# Transaction prefix stripping
# ---------------------------------------------------------------------------

class TestTxnPrefixStripping:
    """Verify that generic card/POS/recurring prefixes are removed."""

    def test_debit_card_sig_stripped(self):
        assert mod.strip_noise('Debit Card - Sig WALMART.COM') == 'WALMART.COM'

    def test_debit_card_sig_with_location(self):
        result = mod.strip_noise('Debit Card - Sig SQ *FOSTER HAIR DALLAS TX #1768 #0')
        assert 'FOSTER HAIR' in result
        assert 'Debit Card' not in result

    def test_pos_purchase_stripped(self):
        assert mod.strip_noise('POS Purchase AUTOZONE') == 'AUTOZONE'

    def test_pos_purchase_rev_stripped(self):
        result = mod.strip_noise('POS Purchase Rev AMAZON.COM SEATTLE WA #1919')
        assert 'POS Purchase' not in result
        assert 'AMAZON.COM' in result

    def test_recurring_payment_stripped(self):
        assert mod.strip_noise('Recurring Payment AMAZON PRIME') == 'AMAZON PRIME'

    def test_recurring_payment_with_noise(self):
        result = mod.strip_noise(
            'Recurring Payment WALMART.COM WALMART.COM AR #1919 #0'
        )
        assert 'Recurring Payment' not in result
        assert 'WALMART.COM' in result

    def test_user_defined_stripped(self):
        result = mod.strip_noise('USER DEFINED Zelle To JOHN ALSTON +1-800-531-1401')
        assert result == 'Zelle To JOHN ALSTON'
        assert 'USER DEFINED' not in result

    def test_tc_zelle_stripped(self):
        result = mod.strip_noise('TC 123 Zelle From JOHN ALSTON +1-800-531-1401')
        assert result == 'Zelle From JOHN ALSTON'
        assert 'TC' not in result

    def test_tc_with_different_number(self):
        result = mod.strip_noise('TC 456 Zelle From MR KEVIN WONG +1-800-531-1401')
        assert result == 'Zelle From MR KEVIN WONG'

    # --- Prefixes that must NOT be stripped ---

    def test_ach_payment_stripped(self):
        result = mod.strip_noise('ACH Payment CAMPUS CRUSADE F DONATION')
        assert 'ACH Payment' not in result
        assert 'CAMPUS CRUSADE DONATION' in result

    def test_ach_deposit_stripped(self):
        result = mod.strip_noise('ACH Deposit AMS DATASERFS IN DIRECT DEP')
        assert 'ACH Deposit' not in result
        assert 'AMS DATASERFS IN DIRECT DEP' in result

    def test_internet_trf_deposit_kept(self):
        result = mod.strip_noise('Internet Trf Deposit INTERNET XFR FRM CHECKG x3124')
        assert result.startswith('Internet Trf Deposit')

    def test_internet_trf_wd_kept(self):
        result = mod.strip_noise('Internet Trf W/D INTERNET XFR TO SAVGS x2994')
        assert result.startswith('Internet Trf W/D')

    def test_check_kept(self):
        result = mod.strip_noise('Check - Bench - Ashley')
        assert result.startswith('Check')

    def test_debit_card_wd_star_kept(self):
        result = mod.strip_noise('Debit Card W/D* AMAZON.COM')
        assert result.startswith('Debit Card W/D*')

    def test_mc_intl_fee_kept(self):
        result = mod.strip_noise('MC Intl Fee THANKBOX - DEAR')
        assert 'Intl Fee' in result
        assert 'THANKBOX' in result

    def test_accr_earning_kept(self):
        result = mod.strip_noise('Accr Earning Pymt Added to Account')
        assert result.startswith('Accr Earning')


# ---------------------------------------------------------------------------
# Batch/trace code stripping (ZZW codes etc.)
# ---------------------------------------------------------------------------

class TestBatchCodeStripping:
    """Verify that bank batch/trace codes are stripped."""

    def test_zzw_batch_code_stripped(self):
        result = mod.strip_noise('ACH Deposit AMS DATASERFS IN DIRECT DEP 939633018153ZZW')
        assert 'ZZW' not in result
        assert 'AMS DATASERFS IN DIRECT DEP' in result

    def test_zzw_payroll_stripped(self):
        result = mod.strip_noise('ACH Deposit AMS DATASERFS IN PAYROLL 300076418676ZZW')
        assert 'ZZW' not in result
        assert 'AMS DATASERFS IN PAYROLL' in result

    def test_zzw_with_trailing_number(self):
        result = mod.strip_noise(
            'ACH Deposit AMS DATASERFS IN PAYROLL 402566800534ZZW 420'
        )
        assert 'ZZW' not in result
        assert 'AMS DATASERFS IN PAYROLL' in result

    def test_generic_batch_code_stripped(self):
        result = mod.strip_noise('ACH Deposit AMS DATASERFS IN DIRECT DEP 295076739192ZZW')
        assert '295076' not in result


# ---------------------------------------------------------------------------
# Preservation of important patterns
# ---------------------------------------------------------------------------

class TestPreservedPatterns:
    """Verify that check numbers and account refs are NOT stripped."""

    def test_check_number_preserved(self):
        result = mod.strip_noise('Check #1234 something')
        assert '#1234' in result

    def test_account_ref_x_preserved(self):
        result = mod.strip_noise('Internet Trf Deposit INTERNET XFR FRM CHECKG x3124')
        assert 'x3124' in result

    def test_account_ref_x_at_end(self):
        result = mod.strip_noise('Internet Trf W/D INTERNET XFR TO SAVGS x2994')
        assert 'x2994' in result

    def test_combined_prefix_and_noise_stripped_but_check_kept(self):
        result = mod.strip_noise('Debit Card - Sig WAL-MART #6078 WYLIE TX #1919')
        assert 'Debit Card' not in result
        assert 'WAL-MART' in result


# ---------------------------------------------------------------------------
# Real-world description tests (end-to-end through strip_noise)
# ---------------------------------------------------------------------------

class TestRealWorldDescriptions:
    """Test with actual descriptions from the journal."""

    def test_allegro_ach_payment(self):
        result = mod.strip_noise(
            'ACH Payment ALLEGRO ORGANIZA ACH 713-874-1519 2420717503 #713-874-1519'
        )
        assert result == 'ALLEGRO ORGANIZA ACH'

    def test_campus_crusade_donation(self):
        result = mod.strip_noise(
            'ACH Payment CAMPUS CRUSADE F DONATION 1-C72VLW6 91000013 #1-C72VLW6'
        )
        assert 'CAMPUS CRUSADE DONATION' in result
        assert 'C72VLW6' not in result

    def test_bloomerang_with_st_code(self):
        result = mod.strip_noise(
            'ACH Payment BLOOMERANG NPO The Kings ST-A0F4O8G9C0U4 910'
        )
        assert 'BLOOMERANG NPO The Kings' in result
        assert 'ST-A0F4' not in result

    def test_amazon_with_order_code(self):
        result = mod.strip_noise(
            'Debit Card - Sig AMAZON.COM*ZP6Q5 SEATTLE WA #1919 #0'
        )
        assert 'Debit Card' not in result
        assert 'AMAZON.COM' in result

    def test_google_youtube(self):
        result = mod.strip_noise(
            'Debit Card - Sig GOOGLE *YouTube MOUNTAIN VIEW CA #1919 #0'
        )
        assert result == 'GOOGLE *YouTube'
        assert 'Debit Card' not in result

    def test_walmart_pos_purchase(self):
        result = mod.strip_noise(
            'POS Purchase WAL-MART #6078 WYLIE TX #1919'
        )
        assert 'POS Purchase' not in result
        assert 'WAL-MART' in result

    def test_zelle_user_defined(self):
        result = mod.strip_noise(
            'USER DEFINED Zelle To THE LAKES CHURCH . +1-800-531-1401'
        )
        assert result == 'Zelle To THE LAKES CHURCH'

    def test_irs_deposit(self):
        result = mod.strip_noise(
            'ACH Deposit IRS  TREAS 310 TAX REF 509969413200918 11173'
        )
        assert 'IRS TREAS' in result
        assert 'ACH Deposit' not in result
        assert '50996' not in result

    def test_state_farm_claim(self):
        result = mod.strip_noise(
            'ACH Deposit STATE FARM CLAIM PYMT  291471022922625'
        )
        assert 'STATE FARM CLAIM PYMT' in result

    def test_anthem_blue(self):
        result = mod.strip_noise(
            'ACH Deposit ANTHEM BLUE IN5C HCCLAIMPMT 3261757461 11100 #3261757461'
        )
        assert 'ANTHEM BLUE' in result
        assert 'ACH Deposit' not in result

    def test_accr_earning(self):
        result = mod.strip_noise('Accr Earning Pymt Added to Account #0')
        assert result == 'Accr Earning Pymt'

    def test_recurring_chewy(self):
        result = mod.strip_noise(
            'Recurring Payment CHEWY.COM 800-672-4399 FL #1768'
        )
        assert 'Recurring' not in result
        assert 'CHEWY.COM' in result

    def test_withdrawal(self):
        result = mod.strip_noise('Withdrawal #0')
        assert result == 'Withdrawal'

    def test_debit_card_wd_star_amazon(self):
        result = mod.strip_noise('Debit Card W/D* AMAZON.COM*WA8PR #9997')
        assert result.startswith('Debit Card W/D*')
        assert 'AMAZON.COM' in result


# ---------------------------------------------------------------------------
# Short word stripping (1-char and 2-letter non-preposition words)
# ---------------------------------------------------------------------------

class TestShortWordStripping:
    """Verify that 1-char words and 2-letter non-preposition words are stripped."""

    def test_single_char_words_stripped(self):
        assert mod._strip_short_words('CAMPUS CRUSADE F DONATION') == 'CAMPUS CRUSADE DONATION'

    def test_single_char_at_end(self):
        assert mod._strip_short_words('BAYLOR-MAYBORN S') == 'BAYLOR-MAYBORN'

    def test_multiple_single_chars(self):
        result = mod._strip_short_words('A B VENDOR C')
        assert 'VENDOR' in result

    def test_two_letter_non_preposition_stripped(self):
        assert mod._strip_short_words('VENDOR TX') == 'VENDOR'
        assert mod._strip_short_words('STORE CA') == 'STORE'

    def test_prepositions_preserved(self):
        assert mod._strip_short_words('Zelle To JOHN') == 'Zelle To JOHN'
        assert mod._strip_short_words('MATHNASIUM of FRISCO') == 'MATHNASIUM of FRISCO'
        assert mod._strip_short_words('CAMP HAYDEN by LAKE') == 'CAMP HAYDEN by LAKE'

    def test_all_preserved_words(self):
        for word in ('to', 'of', 'by', 'in', 'or', 'at', 'on', 'if', 'no', 'so', 'as'):
            result = mod._strip_short_words(f'VENDOR {word} PLACE')
            assert word in result, f'{word!r} should be preserved'

    def test_case_insensitive_preservation(self):
        assert 'To' in mod._strip_short_words('Zelle To CHURCH')
        assert 'OF' in mod._strip_short_words('BANK OF AMERICA')
        assert 'In' in mod._strip_short_words('Check In SERVICE')

    def test_non_alpha_tokens_kept(self):
        assert 'W/D*' in mod._strip_short_words('Debit Card W/D* AMAZON')
        assert '#0' in mod._strip_short_words('Withdrawal #0')
        assert 'x3' in mod._strip_short_words('ACCOUNT x3')

    def test_numeric_short_tokens_kept(self):
        assert '3M' in mod._strip_short_words('3M COMPANY')
        assert 'A1' in mod._strip_short_words('A1 SERVICE')

    def test_strip_noise_integration_single_char(self):
        assert mod.strip_noise('NINJA NATION - M') == 'NINJA NATION'
        assert mod.strip_noise('GOOGLE *Amazon K') == 'GOOGLE *Amazon'

    def test_strip_noise_integration_two_letter(self):
        assert mod.strip_noise('AMZN Mktp US*2N5') == 'AMZN Mktp'
        assert 'Intl Fee' in mod.strip_noise('MC Intl Fee THANKBOX')
        assert 'THANKBOX' in mod.strip_noise('MC Intl Fee THANKBOX')


# ---------------------------------------------------------------------------
# Leading/trailing special character trimming
# ---------------------------------------------------------------------------

class TestSpecialCharTrimming:
    """Verify that conditions never start or end with special characters."""

    def test_trailing_dot_stripped(self):
        assert mod.strip_noise(
            'USER DEFINED Zelle To THE LAKES CHURCH . +1-800-531-1401'
        ) == 'Zelle To THE LAKES CHURCH'

    def test_trailing_hash_stripped(self):
        result = mod.strip_noise('WM SUPERCENTER #')
        assert not result.endswith('#')
        assert 'SUPERCENTER' in result

    def test_trailing_dash_stripped(self):
        result = mod.strip_noise('SMASHBURGER -')
        assert not result.endswith('-')
        assert 'SMASHBURGER' in result

    def test_trailing_underscore_stripped(self):
        result = mod.strip_noise('TEAMHEALTH* PED_')
        assert not result.endswith('_')

    def test_leading_star_stripped(self):
        result = mod.strip_noise('* SOME VENDOR')
        assert not result.startswith('*')
        assert 'SOME VENDOR' in result

    def test_trailing_paren_preserved(self):
        result = mod.strip_noise('BLUNDSTONE (U.S.')
        assert result == 'BLUNDSTONE (U.S'

    def test_clean_string_unchanged(self):
        assert mod.strip_noise('Kroger Store') == 'Kroger Store'

class TestFindMinimalMatch:
    def test_strips_city_state(self):
        result = mod.find_minimal_match('Debit Card - Sig Walmart BENTONVILLE AR')
        assert result == 'Walmart'

    def test_strips_city_state_and_noise(self):
        result = mod.find_minimal_match(
            'Debit Card - Sig Walmart BENTONVILLE AR #1919 #0'
        )
        assert result == 'Walmart'

    def test_seattle_wa_stripped(self):
        result = mod.find_minimal_match(
            'Debit Card - Sig AMZN Mktp US*ZE2UL SEATTLE WA #1919 #0'
        )
        assert 'SEATTLE' not in result
        assert 'AMZN Mktp' in result

    def test_no_location_kept_intact(self):
        result = mod.find_minimal_match('ACH Deposit - ACME CORP Payroll')
        assert 'ACME CORP' in result

    def test_empty_after_strip_falls_back(self):
        result = mod.find_minimal_match('#1919 #0')
        assert result == ''

    def test_short_description(self):
        result = mod.find_minimal_match('Kroger')
        assert result == 'Kroger'


# ---------------------------------------------------------------------------
# build_rules
# ---------------------------------------------------------------------------

class TestBuildRules:
    def test_unambiguous_mapping(self):
        mappings = [
            ('Walmart Store', 'expenses:food:grocery', 5),
            ('SHELL OIL', 'expenses:transportation:fuel', 3),
        ]
        rules, warnings, _ = mod.build_rules(mappings, min_count=1)
        assert len(rules) == 2
        assert len(warnings) == 0
        accounts = {r[1] for r in rules}
        assert 'expenses:food:grocery' in accounts
        assert 'expenses:transportation:fuel' in accounts

    def test_ambiguous_with_dominant_account(self):
        mappings = [
            ('Debit Card - Sig Walmart BENTONVILLE AR #1919 #0', 'expenses:food:grocery', 9),
            ('Debit Card - Sig Walmart DALLAS TX #1919 #0', 'expenses:shopping:general', 1),
        ]
        rules, warnings, _ = mod.build_rules(mappings, min_count=1)
        dominant_rules = [r for r in rules if r[1] == 'expenses:food:grocery']
        assert len(dominant_rules) >= 1
        assert any('Ambiguous' in w or 'using' in w for w in warnings)

    def test_ambiguous_no_dominant_skipped(self):
        mappings = [
            ('Debit Card', 'expenses:food:grocery', 5),
            ('Debit Card', 'expenses:transportation:fuel', 4),
            ('Debit Card', 'expenses:food:dining', 3),
        ]
        rules, warnings, _ = mod.build_rules(mappings, min_count=1)
        match_strings = [r[0] for r in rules]
        assert 'Debit Card' not in match_strings
        assert any('Skipped' in w for w in warnings)

    def test_min_count_filters(self):
        mappings = [
            ('Walmart Store', 'expenses:food:grocery', 5),
            ('Rare Vendor XYZ', 'expenses:shopping:online', 1),
        ]
        rules, warnings, _ = mod.build_rules(mappings, min_count=3)
        match_strings = [r[0] for r in rules]
        assert 'Walmart Store' in match_strings
        assert 'Rare Vendor XYZ' not in match_strings

    def test_empty_mappings(self):
        rules, warnings, _ = mod.build_rules([], min_count=1)
        assert rules == []
        assert warnings == []

    def test_rules_sorted_by_account(self):
        mappings = [
            ('Zelle Transfer', 'transfers:zelle', 2),
            ('Walmart', 'expenses:food:grocery', 3),
            ('SHELL', 'expenses:transportation:fuel', 1),
        ]
        rules, _, _m = mod.build_rules(mappings, min_count=1)
        accounts = [r[1] for r in rules]
        assert accounts == sorted(accounts)


# ---------------------------------------------------------------------------
# dedup_rules
# ---------------------------------------------------------------------------

class TestDedupRules:
    def test_shorter_match_subsumes_longer(self):
        rules = [
            ('WALMART', 'expenses:food:grocery', 10),
            ('WALMART.COM', 'expenses:food:grocery', 5),
            ('WALMART SUPERCENTER', 'expenses:food:grocery', 3),
        ]
        result = mod.dedup_rules(rules)
        match_strings = [r[0] for r in result]
        assert 'WALMART' in match_strings
        assert 'WALMART.COM' not in match_strings
        assert 'WALMART SUPERCENTER' not in match_strings

    def test_different_accounts_both_kept(self):
        rules = [
            ('AMAZON', 'expenses:shopping:online', 10),
            ('AMAZON PRIME', 'expenses:subscriptions:streaming', 5),
        ]
        result = mod.dedup_rules(rules)
        assert len(result) == 2

    def test_case_insensitive_substring(self):
        rules = [
            ('Shell', 'expenses:transportation:fuel', 5),
            ('SHELL OIL', 'expenses:transportation:fuel', 3),
        ]
        result = mod.dedup_rules(rules)
        match_strings = [r[0] for r in result]
        assert 'Shell' in match_strings
        assert 'SHELL OIL' not in match_strings

    def test_no_dedup_needed(self):
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('Kroger', 'expenses:food:grocery', 3),
            ('SHELL', 'expenses:transportation:fuel', 4),
        ]
        result = mod.dedup_rules(rules)
        assert len(result) == 3

    def test_empty_rules(self):
        assert mod.dedup_rules([]) == []


# ---------------------------------------------------------------------------
# parse_template_header
# ---------------------------------------------------------------------------

class TestParseTemplateHeader:
    def test_extracts_header_before_if(self, tmp_path):
        template = tmp_path / 'test.rules.template'
        template.write_text(textwrap.dedent("""\
            skip 1
            fields date, description, amount
            date-format %m/%d/%Y
            currency $
            account1 assets:bank:checking
            account2 expenses:uncategorized

            if Walmart
              account2 expenses:food:grocery
        """))
        header = mod.parse_template_header(str(template))
        assert 'fields date' in header
        assert 'account2 expenses:uncategorized' in header
        assert 'if Walmart' not in header

    def test_full_template_without_if(self, tmp_path):
        template = tmp_path / 'no_rules.template'
        template.write_text(textwrap.dedent("""\
            skip 1
            fields date, description, amount
            date-format %m/%d/%Y
        """))
        header = mod.parse_template_header(str(template))
        assert 'fields date' in header

    def test_missing_file_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            mod.parse_template_header(str(tmp_path / 'missing.template'))

    def test_real_template(self):
        template_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'rules', 'prosperity-checking-x0697.rules.template',
        )
        if not os.path.exists(template_path):
            pytest.skip('prosperity-checking-x0697.rules.template not found')
        header = mod.parse_template_header(template_path)
        assert 'fields' in header
        assert 'account1' in header
        assert 'if ' not in header


# ---------------------------------------------------------------------------
# template_has_category_field
# ---------------------------------------------------------------------------

class TestTemplateHasCategoryField:
    def test_with_category(self):
        header = 'fields date, description, check_number, amount, balance, order, category\n'
        assert mod.template_has_category_field(header) is True

    def test_without_category(self):
        header = 'fields date, description, check_number, amount, _\n'
        assert mod.template_has_category_field(header) is False

    def test_commented_fields_ignored(self):
        header = '# fields date, description, category\nfields date, description, amount\n'
        assert mod.template_has_category_field(header) is False

    def test_empty_header(self):
        assert mod.template_has_category_field('') is False

    def test_multiline_with_category(self):
        header = textwrap.dedent("""\
            skip 1
            fields date, description, amount, category
            date-format %m/%d/%Y
        """)
        assert mod.template_has_category_field(header) is True


# ---------------------------------------------------------------------------
# format_rules_file
# ---------------------------------------------------------------------------

class TestFormatRulesFile:
    def test_basic_structure(self):
        header = 'skip 1\nfields date, description, amount'
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('SHELL', 'expenses:transportation:fuel', 3),
        ]
        output = mod.format_rules_file(header, rules, has_category=False)
        assert 'skip 1' in output
        assert 'AUTO-CATEGORIZATION RULES' in output
        assert 'if Walmart' in output
        assert '  account2 expenses:food:grocery' in output
        assert 'if SHELL' in output
        assert '  account2 expenses:transportation:fuel' in output

    def test_category_override_block(self):
        header = 'fields date, description, amount, category'
        rules = [('Walmart', 'expenses:food:grocery', 5)]
        output = mod.format_rules_file(header, rules, has_category=True)
        assert 'if %category .' in output
        assert 'account2 %category' in output

    def test_no_category_override_without_flag(self):
        header = 'fields date, description, amount'
        rules = [('Walmart', 'expenses:food:grocery', 5)]
        output = mod.format_rules_file(header, rules, has_category=False)
        assert '%category' not in output

    def test_section_headers_by_top_category(self):
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('Kroger', 'expenses:food:dining', 3),
            ('SHELL', 'expenses:transportation:fuel', 2),
        ]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        assert '# --- expenses:food ---' in output
        assert '# --- expenses:transportation ---' in output

    def test_empty_rules(self):
        output = mod.format_rules_file('skip 1', [], has_category=False)
        assert 'AUTO-CATEGORIZATION RULES' in output
        assert 'if ' not in output

    def test_rules_grouped_by_category(self):
        rules = [
            ('Kroger', 'expenses:food:grocery', 5),
            ('Walmart', 'expenses:food:grocery', 3),
            ('SHELL', 'expenses:transportation:fuel', 2),
        ]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        lines = output.splitlines()
        food_idx = next(i for i, l in enumerate(lines) if 'expenses:food' in l and l.startswith('#'))
        trans_idx = next(i for i, l in enumerate(lines) if 'expenses:transportation' in l and l.startswith('#'))
        assert food_idx < trans_idx

    def test_header_has_timestamp(self):
        rules = [('Walmart', 'expenses:food:grocery', 5)]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        assert 'Generated by hl rules-generate on 20' in output

    def test_header_has_rule_and_account_counts(self):
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('SHELL', 'expenses:transportation:fuel', 3),
            ('Kroger', 'expenses:food:dining', 2),
        ]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        assert '3 rules covering 3 accounts' in output

    def test_header_has_account_reference_list(self):
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('SHELL', 'expenses:transportation:fuel', 3),
        ]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        assert '# Accounts referenced in this file:' in output
        assert '#   expenses:food:grocery' in output
        assert '#   expenses:transportation:fuel' in output

    def test_header_accounts_sorted(self):
        rules = [
            ('SHELL', 'expenses:transportation:fuel', 3),
            ('Walmart', 'expenses:food:grocery', 5),
            ('Zelle', 'transfers:zelle', 1),
        ]
        output = mod.format_rules_file('skip 1', rules, has_category=False)
        lines = output.splitlines()
        acct_lines = [l for l in lines if l.startswith('#   ') and ':' in l]
        accounts = [l.strip('#').strip() for l in acct_lines]
        assert accounts == sorted(accounts)

    def test_header_empty_rules(self):
        output = mod.format_rules_file('skip 1', [], has_category=False)
        assert '0 rules covering 0 accounts' in output


# ---------------------------------------------------------------------------
# resolve_journal
# ---------------------------------------------------------------------------

class TestResolveJournal:
    def test_explicit_path_returned(self, tmp_path):
        j = tmp_path / 'test.journal'
        j.write_text('')
        assert mod.resolve_journal(str(j)) == str(j)

    def test_env_var_used(self, tmp_path, monkeypatch):
        j = tmp_path / 'env.journal'
        j.write_text('')
        monkeypatch.setenv('LEDGER_FILE', str(j))
        assert mod.resolve_journal(None) == str(j)

    def test_fallback_main_journal(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.chdir(tmp_path)
        (tmp_path / 'main.journal').write_text('')
        assert mod.resolve_journal(None) == 'main.journal'

    def test_exits_when_nothing_found(self, tmp_path, monkeypatch):
        monkeypatch.delenv('LEDGER_FILE', raising=False)
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit):
            mod.resolve_journal(None)


# ---------------------------------------------------------------------------
# resolve_template
# ---------------------------------------------------------------------------

class TestResolveTemplate:
    def test_explicit_path_returned(self, tmp_path):
        t = tmp_path / 'test.rules.template'
        t.write_text('')
        assert mod.resolve_template(str(t)) == str(t)

    def test_exits_when_no_default(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mod, '__file__', str(tmp_path / 'bin' / 'hledger-csv-rules-generate'))
        with pytest.raises(SystemExit):
            mod.resolve_template(None)


# ---------------------------------------------------------------------------
# extract_mappings (integration - requires hledger)
# ---------------------------------------------------------------------------

class TestExtractMappings:
    def test_basic_extraction(self, sample_journal):
        mappings = mod.extract_mappings(sample_journal)
        assert len(mappings) > 0
        accounts = {m[1] for m in mappings}
        assert 'assets:bank:prosperity:YMaximum-x0697' not in accounts
        assert 'equity:start' not in accounts

    def test_filters_asset_postings(self, sample_journal):
        mappings = mod.extract_mappings(sample_journal)
        for _, acct, _ in mappings:
            assert not acct.startswith('assets:')
            assert not acct.startswith('equity:')

    def test_counts_correct(self, sample_journal):
        mappings = mod.extract_mappings(sample_journal)
        desc_acct = {(m[0], m[1]): m[2] for m in mappings}
        for key, count in desc_acct.items():
            assert count >= 1

    def test_missing_journal_exits(self, tmp_path):
        with pytest.raises(SystemExit):
            mod.extract_mappings(str(tmp_path / 'nonexistent.journal'))


# ---------------------------------------------------------------------------
# end-to-end: build_rules + dedup_rules
# ---------------------------------------------------------------------------

class TestEndToEndPipeline:
    def test_full_pipeline_from_mappings(self):
        mappings = [
            ('Debit Card - Sig Walmart BENTONVILLE AR #1919 #0', 'expenses:food:grocery', 5),
            ('Debit Card - Sig Walmart DALLAS TX #1919 #0', 'expenses:food:grocery', 3),
            ('Debit Card - Sig SHELL OIL HOUSTON TX #1919 #0', 'expenses:transportation:fuel', 4),
            ('Debit Card - CHICK-FIL-A #01234', 'expenses:food:dining', 6),
        ]
        rules, warnings, _ = mod.build_rules(mappings, min_count=1)
        assert len(rules) > 0
        deduped = mod.dedup_rules(rules)
        assert len(deduped) <= len(rules)

        header = 'skip 1\nfields date, description, amount\naccount2 expenses:uncategorized'
        output = mod.format_rules_file(header, deduped, has_category=False)
        assert 'if ' in output
        assert 'account2 expenses:food:grocery' in output
        assert 'account2 expenses:transportation:fuel' in output
        assert 'account2 expenses:food:dining' in output

    def test_pipeline_with_category(self):
        mappings = [
            ('Walmart', 'expenses:food:grocery', 5),
        ]
        rules, _, _m = mod.build_rules(mappings, min_count=1)
        header = 'fields date, description, amount, category'
        output = mod.format_rules_file(header, rules, has_category=True)
        assert 'if %category .' in output
        assert 'if Walmart' in output

    def test_withdrawal_does_not_shadow_merchants(self):
        """Reproduce the root-cause bug: 'Withdrawal' must not become a rule."""
        mappings = [
            ('ATM Withdrawal 3490 FM 544 WYLIE TX #1768', 'expenses:cash', 3),
            ('ATM Withdrawal 820 W BROWN ST WYLIE TX #1768', 'expenses:cash', 2),
            ('ATM Withdrawal 1234 MAIN ST DALLAS TX #1768', 'expenses:cash', 1),
            ('Withdrawal #0', 'expenses:cash', 1),
            ('Point Of Sale Withdrawal WAL-MART #2973 WYLIE TX #1919 #0', 'expenses:food:grocery', 5),
            ('Point Of Sale Withdrawal 112 BRAUMS STOR 306 W FM 544 WYLIE TX #1919 #0', 'expenses:food:grocery', 3),
            ('External Withdrawal FARMER ELECTRIC  - ELEC BILL', 'expenses:utilities:electric', 2),
        ]
        rules, warnings, match_to_descs = mod.build_rules(mappings, min_count=1)
        rules = mod.dedup_rules(rules)
        rules = mod.widen_store_number_patterns(rules, match_to_descs)
        rules = mod._generalize_trailing_numbers(rules, match_to_descs)
        rules = mod._generalize_account_refs(rules)
        rules = mod._suppress_check_rules(rules)
        rules = mod._suppress_generic_rules(rules)

        match_strings = [r[0].lower() for r in rules]
        assert 'withdrawal' not in match_strings
        accounts = {r[1] for r in rules}
        assert 'expenses:food:grocery' in accounts
        assert 'expenses:utilities:electric' in accounts


# ---------------------------------------------------------------------------
# _suppress_generic_rules
# ---------------------------------------------------------------------------

class TestSuppressGenericRules:
    def test_removes_single_word_generic_terms(self):
        rules = [
            ('Withdrawal', 'expenses:cash', 1),
            ('Deposit', 'income:other', 2),
            ('Payment', 'expenses:bills', 3),
            ('Walmart', 'expenses:food:grocery', 5),
        ]
        result = mod._suppress_generic_rules(rules)
        match_strings = [r[0] for r in result]
        assert 'Withdrawal' not in match_strings
        assert 'Deposit' not in match_strings
        assert 'Payment' not in match_strings
        assert 'Walmart' in match_strings

    def test_preserves_multiword_patterns_with_generic_word(self):
        rules = [
            ('ATM Withdrawal', 'expenses:cash', 6),
            ('ACH Payment CAMPUS CRUSADE', 'expenses:giving:campus_crusade', 4),
            ('ACH Deposit AMS DATASERFS', 'income:salary', 10),
            ('Walmart', 'expenses:food:grocery', 5),
        ]
        result = mod._suppress_generic_rules(rules)
        match_strings = [r[0] for r in result]
        assert 'ATM Withdrawal' in match_strings
        assert 'ACH Payment CAMPUS CRUSADE' in match_strings
        assert 'ACH Deposit AMS DATASERFS' in match_strings
        assert 'Walmart' in match_strings

    def test_case_insensitive(self):
        rules = [
            ('WITHDRAWAL', 'expenses:cash', 1),
            ('withdrawal', 'expenses:cash', 1),
            ('Withdrawal', 'expenses:cash', 1),
        ]
        result = mod._suppress_generic_rules(rules)
        assert len(result) == 0

    def test_all_generic_terms_blocked(self):
        for term in mod.GENERIC_BANKING_TERMS:
            rules = [(term.title(), 'expenses:misc', 1)]
            result = mod._suppress_generic_rules(rules)
            assert len(result) == 0, f"{term!r} should be suppressed"

    def test_empty_rules(self):
        assert mod._suppress_generic_rules([]) == []

    def test_no_generics_unchanged(self):
        rules = [
            ('Walmart', 'expenses:food:grocery', 5),
            ('SHELL', 'expenses:transportation:fuel', 3),
            ('Kroger', 'expenses:food:grocery', 4),
        ]
        result = mod._suppress_generic_rules(rules)
        assert len(result) == 3

    def test_preserves_count_and_account(self):
        rules = [
            ('Withdrawal', 'expenses:cash', 1),
            ('Walmart', 'expenses:food:grocery', 5),
        ]
        result = mod._suppress_generic_rules(rules)
        assert len(result) == 1
        assert result[0] == ('Walmart', 'expenses:food:grocery', 5)
