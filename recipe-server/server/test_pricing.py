"""Check which saved price lands on which ingredient line, and the totals.

A wrong match prices the wrong ingredient without anyone noticing, so the
cases are the ways the lines really change: a re-translation rewording them,
and a Mealie edit adding one.

    docker exec recipe-server python test_pricing.py
"""
from pricing import match, parse_price, portions, summary

SAVED = [
    {"line": "2 בצלים", "price": 3.0},
    {"line": "500 גרם בקר טחון", "price": 35.0},
    {"line": "כף מלח", "price": None},
]


def main():
    assert [parse_price(x) for x in ["12.5", "12,5", "₪ 7", "", "abc", "-3", "nan"]] == \
        [12.5, 12.5, 7.0, None, None, None, None]

    # Unchanged lines keep their prices; a blank price stays missing.
    same = match(["2 בצלים", "500 גרם בקר טחון", "כף מלח"], SAVED)
    assert [m["price"] for m in same] == [3.0, 35.0, None]
    assert not any(m["was"] for m in same)

    # Re-translation: same number of lines, one reworded. Its price is kept by
    # position and flagged with the text it was priced against.
    reworded = match(["2 בצלים", "חצי קילו בשר בקר טחון", "כף מלח"], SAVED)
    assert reworded[1] == {"line": "חצי קילו בשר בקר טחון", "price": 35.0,
                           "was": "500 גרם בקר טחון"}

    # Mealie edit inserts a line: exact text still matches wherever it moved,
    # the new line is missing, and nothing borrows a neighbour's price.
    inserted = match(["שמן זית", "2 בצלים", "500 גרם בקר טחון", "כף מלח"], SAVED)
    assert [m["price"] for m in inserted] == [None, 3.0, 35.0, None]
    assert not any(m["was"] for m in inserted)

    s = summary(reworded, "4-6")
    assert s == {"total": 38.0, "servings": 4.0, "per_serving": 9.5,
                 "missing": 1, "stale": 1}
    assert summary(match(["מים"], []), "4") is None
    assert summary(same, "")["per_serving"] is None

    # Servings as these recipes really write them: only a count of portions
    # divides the cost; a pan size, weight or volume must not.
    cases = {"4": 4, "4.0": 4, "4-6": 4, "5-6 מנות": 5, "כ-2 מנות": 2, "6 סועדים": 6,
             "תבנית 20X20": 0, "קוטר 24/26": 0, "כ-500 גרם": 0, 'צנצנת של 500 מ"ל': 0,
             "15 עוגיות": 0, "מנה אחת": 0, "": 0}
    for text, want in cases.items():
        assert portions(text) == want, (text, portions(text))
    print("pricing: all checks passed")


if __name__ == "__main__":
    main()
