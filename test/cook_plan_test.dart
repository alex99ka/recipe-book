import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/cook_plan.dart';

// Avital's two recipes from the chat that ADHD mode copies.
const _patties = CookRecipe(
  'קציצות טופו',
  [
    '300 גרם טופו חתוך גס',
    'בצל חתוך גס',
    '2-3 שיני שום',
    'חופן עלי פטרוזיליה',
    'חצי כוס קמח חומוס',
    '2 צרורות מנגולד',
    'בצל',
    '2-3 גבעולי סלרי',
    '4 שיני שום',
    '3-4 כפות מיץ לימון',
    'רבע כפית כמון',
  ],
  [
    '1. חממו תנור ל-180 מעלות טורבו. הניחו במעבד מזון את כל רכיבי הקציצות וטחנו.',
    '2. כדררו קציצות. אפו 20 דקות עד שהקציצות מזהיבות.',
    '3. קצצו את הגבעולים דק יחד עם הבצל והסלרי. חממו שמן בסיר.',
    '4. הניחו את כל הקציצות בסיר. כבו האש והגישו.',
    '7. הערות: אפשר להחליף מנגולד בתרד.',
  ],
  totalTime: '30 דקות',
);

const _roast = CookRecipe(
  'צלי סייטן',
  [
    '3 כפות גדושות רסק עגבניות',
    'כפית שום גבישי (לא חובה)',
    'רבע כפית פלפל',
    'בצל גדול',
    '4 שיני שום',
    '2 גזרים',
    '2 תפוחי אדמה',
    '1 בטטה',
  ],
  [
    '1. ערבבו את כל מרכיבי הרוטב בקערה.',
    '2. חתכו את הבצל לחתיכות גדולות והעבירו לסיר.',
    '3. שפכו פנימה את הרוטב. הניחו להתבשל כ-20 דקות.',
    '4. הדליקו תנור ל-180 מעלות. הכניסו לתנור כ-20 דקות.',
  ],
  totalTime: '70 דקות (30 עבודה + 40 בישול)',
);

void main() {
  final plan = cookPlan([_patties, _roast]);
  final all = [for (final s in plan) ...s.steps];

  test('times are read the way recipes write them', () {
    expect(waitIn('אפו 15-20 דקות'), 20);
    expect(minutesOf('1 hour 10 minutes'), 70);
    expect(minutesOf('שעה'), 60);
  });

  test('sets up first and ends with a clean kitchen', () {
    expect(plan.first.title, 'התארגנות');
    expect(plan.last.title, 'ניקיון אחרון');
    expect(plan.first.steps.join(), contains('מעבד מזון'));
  });

  test('each vegetable is cut once and split between the recipes', () {
    final cut = plan[1].steps;
    final onion = cut.singleWhere(
      (s) => s.startsWith('חותכים בצל') && s.contains('קערות נפרדות'),
    );
    expect(onion, contains('קציצות טופו'));
    expect(onion, contains('צלי סייטן'));
    expect(cut.where((s) => s.contains('גזרים')), hasLength(1));
    // paste and powder need no knife; black pepper is a spice
    expect(cut.join(), isNot(contains('רסק')));
    expect(cut.join(), isNot(contains('גבישי')));
    expect(cut.join(), isNot(contains('פלפל')));
    expect(cut.join(), contains('סוחטים'));
  });

  test('the longest dish starts, the other is made while it cooks', () {
    expect(plan[2].title, 'מתחילים: צלי סייטן');
    expect(plan[3].title, startsWith('בזמן ההמתנה לצלי סייטן (20 דק׳)'));
    expect(
      plan.indexWhere((s) => s.title.contains('קציצות')),
      lessThan(plan.lastIndexWhere((s) => s.title.contains('צלי'))),
    );
  });

  test('notes are not steps; cutting again is marked as done already', () {
    expect(all.join(), isNot(contains('הערות')));
    expect(all.where((s) => s.contains('(חתוך, מהקערה)')), isNotEmpty);
    // both heat the oven themselves: no second "preheat"
    expect(all.where((s) => s.contains('לחימום מראש')), isEmpty);
    final bake = cookPlan([
      const CookRecipe(
        'עוגה',
        ['קמח'],
        ['מערבבים הכול.', 'אופים בתנור 180 מעלות 40 דקות.'],
      ),
      _roast,
    ]);
    expect([
      for (final s in bake) ...s.steps,
    ], contains('מדליקים את התנור על 180 מעלות לחימום מראש'));
  });

  test('a Ninja gets its own words and tips', () {
    final n = cookPlan([_patties, _roast], ninja: true);
    final text = [for (final s in n) ...s.steps].join('\n');
    expect(text, isNot(contains('תנור')));
    expect(n.any((s) => s.title == 'דגשים לנינג׳ה'), isTrue);
  });

  test('every recipe step lands in the plan exactly once', () {
    final mine = smallSteps([..._patties.steps, ..._roast.steps]);
    for (final s in mine) {
      expect(all.where((a) => a.startsWith(s)), hasLength(1), reason: s);
    }
  });
}
