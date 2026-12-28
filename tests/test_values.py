import unittest

from specgraphify.graph import validate
from specgraphify.values import quote_state, unquoted

REF = "app/rule.py::LIMIT"


def row(text, check="c", **more):
    return {"id": "SRS-1", "text": text, "check": check, **more}


def state(text, quote, value, check="c", **more):
    item = {"ref": REF, "value": value, "quote": quote, **more}
    return quote_state(row(text, check), item)


class ValueTests(unittest.TestCase):
    def test_quoted_value(self):
        for text, quote, value, expected in (
            ("30日を過ぎた品", "30日", 30, "ok"),
            ("３０日を過ぎた品", "30日", 30, "ok"),
            ("30日を過ぎた品", "３０日", 30.0, "ok"),
            ("上限は30,000円", "30,000円", 30000, "ok"),
            ("日額の1.5倍", "1.5倍", 1.5, "ok"),
            ("氷点下-5度まで", "-5度", -5, "ok"),
            ("1～4名", "4名", 4, "ok"),
            ("14日を過ぎた品", "14日", 30, "mismatch"),
            ("1年以内", "1年", 365, "mismatch"),
            ("14日を過ぎた品", "30日", 30, "missing"),
            ("130日を過ぎた品", "30日", 30, "missing"),
            ("1.5倍とする", "5倍", 5, "missing"),
            ("13,000円とする", "3,000円", 3000, "missing"),
            ("1,2点のとき", "2点", 2, "ok"),
            ("30日保管し、記録も30日残す", "30日", 30, "ambiguous"),
            ("30日保管し、記録も30日残す", "記録も30日", 30, "ok"),
            ("3万円まで", "3万円", 3, "unreadable"),
            ("1万5000円まで", "5000円", 5000, "unreadable"),
            ("10時から21時まで", "10時から21時", 10, "unreadable"),
            ("半額とする", "半額", 50, "unreadable"),
            ("A4で印刷する", "A4", 4, "unreadable"),
            ("1回だけ試す", "1回", True, "unreadable"),
            ("30日を過ぎた品", "30日", "30", "unreadable"),
        ):
            with self.subTest(text=text, quote=quote):
                self.assertEqual(state(text, quote, value), expected)

    def test_condition_is_searched_only_on_request(self):
        here = {"quote_from": "check"}
        self.assertEqual(state("速い", "2秒", 2, "2秒以内", **here), "ok")
        self.assertEqual(state("速い", "2秒", 3, "2秒以内", **here), "mismatch")
        # The text changed, but the condition still shows the old number.
        self.assertEqual(state("3秒以内", "2秒", 2, "2秒で終わる"), "missing")

    def test_conversion_is_explicit_and_still_needs_the_words(self):
        why = {"conversion": "1年 = 365日"}
        self.assertEqual(state("1年以内", "1年", 365, **why), "converted")
        self.assertEqual(state("2年以内", "1年", 365, **why), "missing")

    def test_conversion_must_show_the_numbers_of_the_quote(self):
        why = {"conversion": "1時間を秒に換算（60分×60秒）"}
        self.assertEqual(state("1時間に3回まで", "1時間", 3600, **why), "converted")
        self.assertEqual(state("１時間に3回まで", "１時間", 3600, **why), "converted")
        # The quote followed the text, but the explanation and value did not.
        self.assertEqual(state("2時間に3回まで", "2時間", 3600, **why), "unconverted")
        # 60 in the explanation does not explain a 6, nor 1,000 a 1.
        self.assertEqual(state("6時間に3回まで", "6時間", 3600, **why), "unconverted")
        wide = {"conversion": "1,000 m"}
        self.assertEqual(state("1 km 以内", "1 km", 1000, **wide), "unconverted")
        # Words without digits stay a matter for people.
        self.assertEqual(state("三冊まで", "三冊", 3, conversion="漢数字"), "converted")

    def test_numbers_without_a_quote(self):
        text = "SRS-6 の A4 用紙に、1人7冊まで、１４日間、12/28 から 1,2 点"
        found = unquoted(row(text), [{"ref": REF, "value": 7, "quote": "7冊"}])
        numbers = [x.split("【")[1].split("】")[0] for x in found]
        self.assertEqual(numbers, ["1", "14", "12", "28", "1", "2"])
        # A quote covers one place only, and an unclear one covers none.
        text = "30日保管し、記録も30日残す"
        item = {"ref": REF, "value": 30}
        self.assertEqual(len(unquoted(row(text), [{**item, "quote": "30日"}])), 2)
        self.assertEqual(len(unquoted(row(text), [{**item, "quote": "記録も30日"}])), 1)
        self.assertEqual(len(unquoted(row(text), [item])), 2)

    def test_problems_are_reported_by_check(self):
        def rows(**more):
            chain = [("BRS-1", []), ("StRS-1", ["BRS-1"]), ("SyRS-1", ["StRS-1"])]
            chain.append(("SRS-1", ["SyRS-1"]))
            made = [
                {"id": k, "text": "14日", "parents": p, "source": "L", "check": "c"}
                for k, p in chain
            ]
            made[3]["parameters"] = [{"ref": REF, "value": 14, **more}]
            return made

        self.assertEqual(validate(rows()), [])
        self.assertEqual(validate(rows(quote="14日")), [])
        self.assertEqual(
            validate(rows(quote="30日")), [f"SRS-1: quote_missing ({REF}: 30日)"]
        )
        early = rows(quote="14日")
        del early[3]["parameters"][0]["ref"]
        self.assertEqual(validate(early), [])
        early[3]["parameters"][0]["value"] = 30
        self.assertEqual(validate(early), ["SRS-1: quote_mismatch (no ref: 14日)"])
        early[3]["parameters"] *= 2
        with self.assertRaises(ValueError):
            validate(early)
        early[3]["parameters"] = [{"value": 14}]
        with self.assertRaises(ValueError):
            validate(early)
        for bad in (
            {"quote": ""},
            {"ref": None, "quote": "14日"},
            {"quote": 14},
            {"conversion": "x"},
            {"quote_from": "check"},
            {"quote": "14日", "quote_from": "source"},
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                validate(rows(**bad))


if __name__ == "__main__":
    unittest.main()
