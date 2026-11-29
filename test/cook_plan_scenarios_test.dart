// ADHD mode across many recipe mixes: each bug found by reading real plans,
// then rules every plan must keep, checked over every pair and triple.
import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/cook_plan.dart';

import 'cook_plan_more_recipes.dart';

const soup = CookRecipe(
  'מרק עדשים',
  [
    '2 בצלים',
    '3 שיני שום כתושות',
    '2 גזרים',
    '2 כוסות עדשים כתומות',
    'פלפל שחור',
    'מיץ מחצי לימון',
  ],
  [
    'קוצצים את הבצל והשום ומטגנים בסיר 5 דקות.',
    'מוסיפים גזר קצוץ ועדשים, מכסים במים ומבשלים 35 דקות.',
    'טוחנים בבלנדר מוט ומתבלים במיץ לימון.',
  ],
  totalTime: '45 דקות',
);

const salad = CookRecipe(
  'סלט ירקות',
  [
    '3 עגבניות',
    '2 מלפפונים',
    'בצל סגול',
    'חופן פטרוזיליה',
    'פלפל אדום',
    'מיץ מלימון שלם',
  ],
  [
    'חותכים את העגבניות, המלפפונים, הבצל והפלפל לקוביות קטנות.',
    'קוצצים פטרוזיליה, מערבבים ומתבלים בלימון ומלח.',
  ],
);

const cake = CookRecipe(
  'עוגת שוקולד',
  ['2 ביצים', 'כוס סוכר', 'כוס קמח'],
  [
    'מחממים תנור ל-170 מעלות.',
    'מערבבים בקערה ביצים וסוכר, מוסיפים קמח.',
    'יוצקים לתבנית ואופים 35-40 דקות.',
  ],
  totalTime: 'שעה',
);

const chili = CookRecipe(
  'Chili',
  [
    '1 onion, diced',
    '2 cloves garlic',
    '1 red bell pepper',
    '1 can chopped tomatoes',
    '1 tsp black pepper',
  ],
  [
    'Dice the onion and garlic. Fry in a pot for 5 minutes.',
    'Add the pepper and tomatoes and simmer for 30 minutes.',
    'Notes: freezes well.',
  ],
  totalTime: '40 minutes',
);

const potatoes = CookRecipe(
  'Roast potatoes',
  ['1 kg potatoes', '4 cloves garlic', '2 tbsp olive oil'],
  [
    'Preheat the oven to 200 degrees.',
    'Cut the potatoes into wedges and toss with oil and garlic on a baking tray.',
    'Roast for 40 minutes, turning halfway.',
  ],
  totalTime: '1 hour',
);

const borsch = CookRecipe(
  'Борщ',
  ['2 свёклы', '1 луковица', '1 морковь', '3 картофелины', 'зелёный лук'],
  [
    'Нарежьте лук и морковь, обжарьте 10 минут.',
    'Добавьте картофель и варите 25 минут.',
  ],
  totalTime: '1 час',
);

const toast = CookRecipe(
  'טוסט',
  ['2 פרוסות לחם', 'גבינה'],
  ['מניחים גבינה על הלחם.', 'קולים 3 דקות.'],
);

const rice = CookRecipe(
  'אורז',
  ['כוס אורז', 'כוס וחצי מים'],
  [
    'שוטפים את האורז.',
    'מביאים לרתיחה, מנמיכים ומבשלים 18 דקות.',
    'מכבים ומשאירים מכוסה 10 דקות.',
  ],
);

const roastVeg = CookRecipe(
  'ירקות בתנור',
  ['2 קישואים', 'חציל', 'בטטה', '2 בצלים'],
  [
    'חותכים את הירקות לקוביות ומניחים בתבנית.',
    'אופים בתנור 220 מעלות 30 דקות.',
  ],
);

const pool = [
  soup,
  salad,
  cake,
  chili,
  potatoes,
  borsch,
  toast,
  rice,
  roastVeg,
  ...morePool,
];

List<String> stepsOf(List<CookStage> plan) => [
  for (final s in plan) ...s.steps,
];

/// Every pair (both orders), every triple and every fourth four-recipe mix of [pool].
Iterable<List<CookRecipe>> mixes() sync* {
  for (final a in pool) {
    yield [a]; // ADHD mode on a single recipe
  }
  for (final a in pool) {
    for (final b in pool) {
      if (a != b) yield [a, b];
    }
  }
  for (var i = 0; i < pool.length; i++) {
    for (var j = i + 1; j < pool.length; j++) {
      for (var k = j + 1; k < pool.length; k++) {
        yield [pool[i], pool[j], pool[k]];
      }
    }
  }
  var n = 0;
  for (var i = 0; i < pool.length; i++) {
    for (var j = i + 1; j < pool.length; j++) {
      for (var k = j + 1; k < pool.length; k++) {
        for (var l = k + 1; l < pool.length; l++) {
          if (n++ % 4 == 0) yield [pool[i], pool[j], pool[k], pool[l]];
        }
      }
    }
  }
}

final _ovenWord = RegExp(
  r'תנור|oven|духовк|אופ|אפי|bake|roast|запек|выпек',
  caseSensitive: false,
);

/// Which recipe a plan line is a step of, if any.
CookRecipe? ownerOf(String line, List<CookRecipe> mix) {
  for (final r in mix) {
    final step = line.split('\n').first; // without the amounts it lists
    if (smallSteps(r.steps).any((s) => step == s || step.startsWith('$s '))) {
      return r;
    }
  }
  return null;
}

void main() {
  group('bugs found by reading plans', () {
    test('a recipe that heats its own oven gets no second preheat', () {
      final all = stepsOf(cookPlan([cake, salad]));
      expect(all.where((s) => s.contains('לחימום מראש')), isEmpty);
      expect(all.where((s) => s.contains('מחממים תנור')), hasLength(1));
    });

    test('one that never says to heat it gets ours, with its temperature, before the oven step', () {
      final all = stepsOf(cookPlan([roastVeg, salad]));
      final pre = all.indexOf('מדליקים את התנור על 220 מעלות לחימום מראש');
      expect(pre, isNot(-1));
      expect(pre, lessThan(all.indexWhere((s) => s.startsWith('אופים בתנור'))));
    });

    test(
      'Hebrew cutting verbs with and without their vav are "already chopped"',
      () {
        final all = stepsOf(cookPlan([soup, salad]));
        expect(
          all.firstWhere((s) => s.startsWith('חותכים את העגבניות')),
          contains('מהקערה'),
        );
        expect(
          all.firstWhere((s) => s.startsWith('קוצצים את הבצל')),
          contains('מהקערה'),
        );
        expect(
          all.firstWhere(
            (s) => s.startsWith('מערבבים בקערה') || s.startsWith('טוחנים'),
          ),
          isNot(contains('כבר חתוך')), // no cutting verb: only its amounts, no "already cut" note
        );
      },
    );

    test('frying for ten minutes keeps you at the pan; simmering frees you', () {
      expect(waitIn('Нарежьте лук и морковь, обжарьте 10 минут.'), 0);
      expect(waitIn('מטגנים 10 דקות עד שמזהיב'), 0);
      expect(waitIn('Добавьте картофель и варите 25 минут.'), 25);
      final plan = cookPlan([borsch, soup]);
      expect(plan[2].title, 'מתחילים: Борщ');
      expect(plan[2].steps.take(2), [
        'Нарежьте лук и морковь, обжарьте 10 минут.\n'
            '• 1 луковица (חתוך, מהקערה)\n'
            '• 1 морковь (חתוך, מהקערה)\n'
            // the steps never name them: set out from the start
            '• שמים ליד, ההוראות לא אומרות מתי: 2 свёклы (חתוך, מהקערה) · зелёный лук (חתוך, מהקערה)',
        'Добавьте картофель и варите 25 минут.\n'
            '• 3 картофелины (חתוך, מהקערה)',
      ]);
    });

    test(
      'a dish that ends in the oven is taken out, after its time, not before',
      () {
        final plan = cookPlan([cake, soup, salad]);
        final all = stepsOf(plan);
        final out = all.indexWhere(
          (s) => s.startsWith('כשהטיימר של עוגת שוקולד'),
        );
        expect(
          all.where((s) => s.startsWith('כשהטיימר של עוגת שוקולד')),
          hasLength(1),
        );
        // the soup goes on and the salad is made before the cake's 40 minutes are up
        expect(
          out,
          greaterThan(all.indexWhere((s) => s.startsWith('קוצצים פטרוזיליה'))),
        );
      },
    );

    test(
      'cucumber and beets are vegetables; Russian green onion is not lost',
      () {
        final first = cookPlan([salad, borsch]).first.steps.join('\n');
        expect(first, contains('מלפפונים'));
        expect(first, contains('סלק'));
        expect(first, contains('בצל ירוק'));
      },
    );

    test('a can of tomatoes, black pepper and lentils are not cut', () {
      final cut = cookPlan([chili, soup])[1].steps.join('\n');
      expect(cut, isNot(contains('can')));
      expect(cut, isNot(contains('black pepper')));
      expect(cut, isNot(contains('פלפל שחור')));
      expect(cut, isNot(contains('עדשים כתומות')));
      expect(cut, contains('red bell pepper'));
    });

    test('a timer is set after every wait, for its minutes', () {
      final all = stepsOf(cookPlan([rice, chili]));
      for (final (i, s) in all.indexed) {
        final w = waitIn(s);
        if (w >= waitMinutes && !s.startsWith('מכוונים')) {
          expect(all[i + 1], 'מכוונים טיימר ל־$w דקות', reason: s);
        }
      }
    });

    test('going back to a dish still on its timer says to wait for it', () {
      final plan = cookPlan([soup]);
      expect(
        plan.firstWhere((s) => s.title == 'ממשיכים: מרק עדשים').steps.first,
        'מחכים שהטיימר של מרק עדשים יצלצל',
      );
    });

    test('one recipe is cut "ahead", not "for all the recipes"', () {
      expect(cookPlan([soup])[1].title, 'חיתוך מראש');
    });

    test('nothing to cut: no cutting stage, and no empty stage anywhere', () {
      final plan = cookPlan([toast, cake]);
      expect(plan.map((s) => s.title), isNot(contains(startsWith('חיתוך'))));
    });

    test('the next dish is the one free soonest, not the longest one', () {
      final plan = cookPlan([shakshuka, couscous, mash]);
      // the shakshuka simmers 15, the couscous 40: the mash goes on, then back to the shakshuka
      expect(plan[4].title, 'בזמן ההמתנה לשקשוקה (15 דק׳): פירה');
      expect(plan[5].title, 'בזמן ההמתנה לפירה (20 דק׳): שקשוקה');
    });

    test('a dish waits for the oven, but does its prep meanwhile', () {
      final all = stepsOf(cookPlan([salmon, bananaBread, ratatouille]));
      final busy = all.indexWhere(
        (s) => s.startsWith('התנור עדיין תפוס בBanana bread'),
      );
      expect(
        busy,
        greaterThan(all.indexOf('פורסים את כל הירקות לפרוסות דקות.')),
      );
      expect(busy, lessThan(all.indexOf('אופים בתנור 190 מעלות כשעה.')));
    });

    test('with a Ninja the second dish still gets its preheat, once the Ninja is free', () {
      final all = stepsOf(cookPlan([salmon, bananaBread], ninja: true));
      final busy = all.indexWhere((s) => s.contains('עדיין תפוס'));
      final pre = all.indexOf(
        'מדליקים את הנינג׳ה על BAKE על 200 מעלות לחימום מראש',
      );
      expect(busy, isNot(-1));
      expect(pre, greaterThan(busy));
    });

    test('a Russian oven becomes a Ninja, whole word', () {
      const r = CookRecipe('Запеканка', [], ['Запекайте в духовке 30 минут.']);
      expect(
        stepsOf(cookPlan([r], ninja: true)),
        contains('Запекайте в Ninja 30 минут.'),
      );
    });

    test('a dish that ends cooling is ready, not "turned off"', () {
      expect(
        stepsOf(cookPlan([bananaBread, pancakes])),
        contains('כשהטיימר של Banana bread מצלצל: מוכן'),
      );
    });

    test('"תפוחי האדמה" with its ה is the potato already cut', () {
      final all = stepsOf(cookPlan([mash, soup]));
      expect(
        all.firstWhere((s) => s.startsWith('קולפים את תפוחי האדמה')),
        contains('מהקערה'),
      );
    });

    test('times in hours, ranges and words', () {
      expect(minutesOf('שעה'), 60);
      expect(minutesOf('1 час'), 60);
      expect(minutesOf('1.5 hours'), 90);
      expect(minutesOf('1 hour 10 minutes'), 70);
      expect(waitIn('אופים 35-40 דקות'), 40);
      expect(waitIn('Bake 25–30 mins'), 30);
      expect(waitIn('Bake until golden'), 0);
      expect(waitIn('אופים בתנור 190 מעלות כשעה.'), 60);
      expect(waitIn('מבשלים חצי שעה'), 30);
      expect(waitIn('מקררים רבע שעה'), 15);
      expect(waitIn('אופים שעה וחצי'), 90);
      expect(waitIn('מתפיחים שעתיים'), 120);
      expect(waitIn('Тушите полчаса'), 30);
      expect(minutesOf('1,5 часа'), 90);
    });
  });

  group('rules every plan keeps, over ${mixes().length} mixes', () {
    for (final ninja in [false, true]) {
      test(ninja ? 'with a Ninja' : 'with an oven', () {
        for (final mix in mixes()) {
          final names = mix.map((r) => r.title).join(' + ');
          final plan = cookPlan(mix, ninja: ninja);
          final all = stepsOf(plan);

          // set up first, clean up last, no empty stage
          expect(plan.first.title, 'התארגנות', reason: names);
          expect(plan.last.title, 'ניקיון אחרון', reason: names);
          expect(plan.where((s) => s.steps.isEmpty), isEmpty, reason: names);

          // every step of every recipe exactly once, and each recipe's in its own order
          for (final r in mix) {
            final mine = smallSteps(r.steps);
            var at = -1;
            for (final s in mine) {
              final found = [
                for (final (i, a) in all.indexed)
                  if (a == s ||
                      a.startsWith('$s ') ||
                      a.startsWith('$s\n') || // with the amounts it uses
                      // with a Ninja the oven word is swapped, so match on the opening verb
                      (ninja &&
                          (a.contains('Ninja') || a.contains('נינג׳ה')) &&
                          a.split(' ').first == s.split(' ').first))
                    i,
              ];
              expect(found, isNotEmpty, reason: '$names: "$s" missing');
              // two Ninja steps can share an opening verb: take the first one after the last match
              final next = found.where((i) => i > at).firstOrNull;
              expect(next, isNotNull, reason: '$names: "$s" out of order');
              at = next!;
            }
            // no notes became steps
            expect(
              all.where((a) => a.startsWith('Notes')),
              isEmpty,
              reason: names,
            );
          }

          // each dish that ends on a wait is taken out exactly once
          for (final r in mix) {
            final last = smallSteps(r.steps).lastOrNull;
            final reminders = all
                .where(
                  (s) =>
                      s.startsWith('כשהטיימר של ${r.title} ') ||
                      s.contains('עדיין תפוס ב${r.title}:'),
                )
                .length;
            // a dish baking mid-recipe may be taken out early for the next one in the oven
            expect(
              reminders,
              // one for the end; one more if the oven was freed for the next dish before it
              last != null && waitIn(last) >= waitMinutes
                  ? inInclusiveRange(1, 2)
                  : lessThanOrEqualTo(1),
              reason: '$names: ${r.title}',
            );
          }

          // each dish is washed up after once
          for (final r in mix) {
            expect(
              all.where(
                (s) =>
                    s == 'שוטפים את מה שהיה בשימוש ב${r.title} ומחזירים למקום',
              ),
              hasLength(1),
              reason: names,
            );
          }

          // the oven holds one dish at a time: once a dish bakes, no other dish
          // uses it until it is taken out or goes on to its next step
          if (!ninja) {
            CookRecipe? holder;
            for (final (i, a) in all.indexed) {
              final who = ownerOf(a, mix);
              final h = holder;
              if (h != null &&
                  (who == h ||
                      a.contains('עדיין תפוס ב${h.title}:') ||
                      a.startsWith('כשהטיימר של ${h.title} '))) {
                holder = null;
              }
              if (who != null && who != holder && _ovenWord.hasMatch(a)) {
                expect(
                  holder,
                  isNull,
                  reason: '$names: "$a" while ${holder?.title} bakes',
                );
              }
              if (who != null &&
                  _ovenWord.hasMatch(a) &&
                  i + 1 < all.length &&
                  all[i + 1].startsWith('מכוונים טיימר')) {
                holder = who;
              }
            }
          }

          // no vegetable is cut twice in the cutting round
          if (plan.length > 1 && plan[1].title.startsWith('חיתוך')) {
            final cut = plan[1].steps;
            expect(cut.toSet().length, cut.length, reason: names);
          }

          // with a Ninja the word "oven" is gone
          if (ninja) {
            // recipe names are the user's words ("ירקות בתנור") and stay as they are
            var text = all.join('\n');
            for (final r in mix) {
              text = text.replaceAll(r.title, '');
            }
            expect(text, isNot(contains('תנור')), reason: names);
            expect(text.toLowerCase(), isNot(contains('oven')), reason: names);
          }
        }
      });
    }
  });
}
