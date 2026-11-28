/// How a step finds what it uses when it does not name it: by its part, its kind,
/// or not at all. Each case is a pattern read in the family's book.
library;

import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/cook_plan.dart';

String step(List<CookRecipe> rs, String start) =>
    [for (final s in cookPlan(rs)) ...s.steps].firstWhere((s) => s.startsWith(start));

void main() {
  test('"כל רכיבי הבצק" is the part named "בצק נפוליטני"; "פרט ל" leaves out', () {
    const pizza = CookRecipe('פיצה', [
      'בצק נפוליטני:', '1 קילו קמח', '20 גרם מלח', 'רוטב:', 'קופסת עגבניות מרוסקות', 'מלח לפי הטעם',
    ], ['מניחים את כל רכיבי הבצק במיקסר ולשים 5 דקות', 'הכנת הרוטב: מערבבים את הרכיבים ומניחים בצד']);
    expect(step([pizza], 'מניחים את כל'), allOf(contains('1 קילו קמח'), isNot(contains('עגבניות'))));
    expect(step([pizza], 'הכנת הרוטב'), allOf(contains('עגבניות'), contains('מלח לפי הטעם')));

    const donuts = CookRecipe('סופגניות', ['3 כוסות קמח', '1 כוס חלב', 'למילוי:', 'ריבה'],
        ['מכניסים לקערה את כל הרכיבים, פרט לריבה.', 'ממלאים בריבה.']);
    expect(step([donuts], 'מכניסים'), allOf(contains('3 כוסות קמח'), isNot(contains('ריבה\n'))));
    expect(step([donuts], 'ממלאים'), contains('• ריבה'));
  });

  test('"התבלינים", "הרטובים": a kind, or the part of that name', () {
    const soup = CookRecipe('מרק', ['1 בצל', 'כפית כמון', 'רבע כפית כורכום', '2 כוסות מים'],
        ['מטגנים את הבצל.', 'מוסיפים את התבלינים ואת המים ומבשלים.']);
    expect(step([soup], 'מוסיפים את התבלינים'), allOf(contains('כפית כמון'), contains('רבע כפית כורכום'), contains('2 כוסות מים')));

    const cake = CookRecipe('עוגה', ['יבשים:', '2 כוסות קמח', 'רטובים:', '1 כוס סוכר', '1 כוס חלב'],
        ['מערבבים את היבשים.', 'מוסיפים את הרטובים.']);
    expect(step([cake], 'מוסיפים את הרטובים'), allOf(contains('1 כוס סוכר'), contains('1 כוס חלב')));
  });

  test('a name is a whole word, with a joined ה and a plural', () {
    const r = CookRecipe('עוגה', ['1 כוס סוכר', '2 שיני שום', '1 כוס קמח'],
        ['מוסיפים את השום.', 'מקשטים בסוכריות.', 'מוסיפים את הקמח והסוכר.']);
    expect(step([r], 'מוסיפים את השום'), contains('2 שיני שום'));
    expect(step([r], 'מקשטים'), isNot(contains('1 כוס סוכר')));
    expect(step([r], 'מוסיפים את הקמח'), contains('1 כוס סוכר'));
  });

  test('a long heading is a heading, not something to take out', () {
    const r = CookRecipe('גבינה', ['כוס קשיו', 'תוספות לגבינת שום ובצל:', '1 כפית אבקת שום'],
        ['טוחנים את הקשיו.', 'מוסיפים את התוספות.']);
    final out = step([r], 'מוציאים את המצרכים');
    expect(out, isNot(contains('תוספות')));
  });

  test('what no step names is set out at the start, or kept for serving', () {
    const r = CookRecipe('סלט', ['2 עגבניות', 'כף סומסום', 'להגשה:', 'פיתות'],
        ['חותכים את העגבניות.', 'מערבבים.']);
    expect(step([r], 'חותכים את העגבניות'), contains('שמים ליד, ההוראות לא אומרות מתי: כף סומסום'));
    expect(step([r], 'מערבבים'), contains('להגשה: פיתות'));
  });
}
