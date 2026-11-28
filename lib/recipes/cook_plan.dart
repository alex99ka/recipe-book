/// ADHD mode: several recipes merged into one checklist of small steps, the
/// way a ChatGPT chat did it for Avital: set up first, chop every vegetable
/// once for all the recipes and split it, start the longest dish, do the next
/// one while the first simmers or bakes, wash up in the gaps, and end with a
/// clean kitchen. Rules only, no AI call: it reads the recipes' own lines.
library;

import '../core/i18n.dart';

class CookRecipe {
  const CookRecipe(
    this.title,
    this.ingredients,
    this.steps, {
    this.totalTime = '',
  });
  final String title;
  final List<String> ingredients;
  final List<String> steps;

  /// As the recipe says it ("70 דקות", "1 hour"); '' when unknown.
  final String totalTime;
}

class CookStage {
  CookStage(this.title, [List<String>? steps]) : steps = steps ?? [];
  final String title;
  final List<String> steps;
}

/// A vegetable or herb that is washed and cut (or squeezed) in the prep round.
class _Produce {
  const _Produce(
    this.name,
    this.pattern, {
    this.peel = false,
    this.squeeze = false,
  });

  /// Hebrew; shown through t().
  final String name;
  final String pattern;
  final bool peel;
  final bool squeeze;
  RegExp get re => RegExp(pattern, caseSensitive: false);
}

// shortcut: a fixed list of the vegetables Hebrew, Russian and English recipes
// use most; one that is missing is simply cut where its recipe says. Grow it
// when a recipe shows one missing.
const _produce = [
  // \w and \b are ASCII-only in Dart: Hebrew and Russian get explicit letter classes.
  _Produce(
    'בצל ירוק',
    r'בצל ירוק|green onion|scallion|spring onion|зел[её]н[а-яё]* лук',
  ),
  _Produce('בצל', r'בצל(?! ירוק)|\bonions?\b|(?<![а-яё])лук', peel: true),
  _Produce('שום', r'(?<![א-ת])שום|garlic|чеснок', peel: true),
  _Produce('גזר', r'גזר|carrot|морков', peel: true),
  _Produce('בטטה', r'בטט|sweet potato|батат', peel: true),
  _Produce(
    'תפוחי אדמה',
    r'תפו(?:ח|חי|חים) (?:ה)?אדמה|(?<!sweet )potato|картоф',
    peel: true,
  ),
  _Produce('סלרי', r'סלרי|celery|сельдере'),
  _Produce('כרישה', r'כרישה|leek|порей'),
  _Produce('קישוא', r'קישוא|zucchini|courgette|кабач'),
  _Produce('חציל', r'חציל|eggplant|aubergine|баклажан'),
  _Produce(
    'פלפל',
    r'פלפל(?:ים)? (?:אדו|צהו|ירו|כתו|קלוי)|gamba|bell pepper|болгарск',
  ),
  _Produce('עגבניות', r'עגבני|tomato|помидор'),
  _Produce('פטריות', r'פטרי|mushroom|гриб'),
  _Produce('מלפפונים', r'מלפפו|cucumber|огур'),
  _Produce('סלק', r'סלק|\bbeets?\b|beetroot|св[её]кл', peel: true),
  _Produce('ברוקולי', r'ברוקולי|broccoli|брокколи'),
  _Produce('כרובית', r'כרובית|cauliflower|цветн[а-яё]* капуст'),
  _Produce('דלעת', r'דלעת|pumpkin|squash|тыкв', peel: true),
  _Produce('מנגולד', r'מנגולד|chard|мангольд'),
  _Produce('תרד', r'תרד|spinach|шпинат'),
  _Produce('כרוב', r'כרוב(?!ית)|cabbage|капуст'),
  _Produce('ג׳ינג׳ר', r"ג['׳]ינג['׳]ר|ginger|имбир", peel: true),
  _Produce('פטרוזיליה', r'פטרוזיליה|parsley|петрушк'),
  _Produce('כוסברה', r'כוסבר|cilantro|coriander|кинз'),
  _Produce('שמיר', r'שמיר|\bdill\b|укроп'),
  _Produce('לימון', r'לימון|lemon|лимон', squeeze: true),
];

/// Lines that name a vegetable but need no knife: paste, sauce, powder, a can.
final _notFresh = RegExp(
  r'רסק|רוטב|אבקת|גבישי|מיובש|שימורי|קפוא|קופס|paste|sauce|powder|granul|dried|canned|'
  r'\bcans?\b|\btins?\b|frozen|паст|соус|порош|сушен|консерв|банк|заморож',
  caseSensitive: false,
);

// Hebrew verbs with and without their vowel letter: חותכים / חתכו, קוצצים / קצצו.
final _chopVerb = RegExp(
  r'ח[וי]?ת[כך]|ק[וי]?צ[צץ]|כ[וי]?ת[שׁש]|פ[וי]?ר[סש]|ק[וי]?ל[פף]|ג[וי]?ר[רד]|'
  r'chop|dice|slice|mince|\bcut\b|peel|grate|наре[жз]|почист|натр',
  caseSensitive: false,
);

/// Cooking that needs you at the pan, however long it takes: not a time to start something else.
final _active = RegExp(
  r'טג[נן]|מטגנ|הזהיב|מזהיב|צור[בפ]|צרב|מקפיצ|fry|fries|sauté|saute|sear|stir-fry|'
  r'жар|обжар|пасеру',
  caseSensitive: false,
);

const _tools = [
  ('מעבד מזון', r'מעבד מזון|food processor|комбайн'),
  ('בלנדר', r'בלנדר|blender|блендер'),
  ('סיר', r'סיר|\bpot\b|кастрюл'),
  ('מחבת או סוטאז׳', r'מחבת|סוטא|\bpan\b|skillet|сковород|сотейник'),
  (
    'תבנית',
    r'תבנית|מגש|baking (?:sheet|tray|dish)|\btray\b|противень|форм[уа] для',
  ),
  ('קערה גדולה', r'קערה|bowl|миск'),
];

final _oven = RegExp(
  r'([להבמ]?)תנור|\b(?:the )?oven\b|духовк[а-яё]*',
  caseSensitive: false,
);
// מחממים, חממו, חמם; מדליקים, הדליקו.
/// A wait on the stove: simmering, boiling, cooking.
final _onHeat = RegExp(
  r'בשל|בישול|רתיח|רותח|(?<![א-ת])אש|simmer|boil|cook|вар|туш|кип',
  caseSensitive: false,
);

/// A step that puts something in the oven (or bakes, which needs it).
final _ovenUse = RegExp(
  '${_oven.pattern}|אופ|אפי|bake|roast|запек|выпек',
  caseSensitive: false,
);
final _heat = RegExp(
  r'חמ[םמ]|דליק|הדלק|preheat|heat|turn on|разогре|включ',
  caseSensitive: false,
);
final _number = RegExp(r'^\d+[.)]\s*');

/// "לתנור" → "לנינג׳ה", "the oven" → "the Ninja".
String _toNinja(String s) => s.replaceAllMapped(
  _oven,
  (m) => m[1] != null
      ? '${m[1]}${t('נינג׳ה')}'
      : m[0]!.startsWith(RegExp('[а-яё]', caseSensitive: false))
      ? 'Ninja' // "в духовке" → "в Ninja"
      : 'the Ninja',
);
final _degrees = RegExp(
  r'(\d{3})\s*(?:°|מעלות|degrees|градус)',
  caseSensitive: false,
);
final _minutes = RegExp(
  r'(\d+)(?:\s*[-–]\s*(\d+))?\s*(?:דקות|דק׳|דק(?![א-ת])|minutes?|mins?\b|минут)',
  caseSensitive: false,
);
final _hours = RegExp(
  r'(\d+(?:[.,]\d+)?)?\s*(?:שעות|שעה|hours?|час)',
  caseSensitive: false,
);
final _notes = RegExp(
  r'^\s*(?:הערות|הערה|טיפ|notes?|tips?|примечани|совет)\s*[:：]',
  caseSensitive: false,
);
final _sentence = RegExp(r'(?<=[.!?])\s+|;\s*');

/// A step this long or longer is time to start the next recipe.
const waitMinutes = 8;

/// About how long one hands-on step takes, for placing "take it out" reminders.
const stepMinutes = 3;

/// The minutes a step leaves you free (the larger end of "15-20"), or 0: frying
/// for ten minutes keeps you at the pan.
int waitIn(String step) {
  if (_active.hasMatch(step)) return 0;
  if (_hoursIn(step) > 0) return minutesOf(step);
  var most = 0;
  for (final m in _minutes.allMatches(step)) {
    final n = int.parse(m[2] ?? m[1]!);
    if (n > most) most = n;
  }
  return most;
}

/// "70 דקות", "1 hour 10 min", "שעה" → minutes; 0 when there's no time.
int minutesOf(String text) {
  var total = _hoursIn(text);
  final m = _minutes.firstMatch(text);
  if (m != null) total += int.parse(m[1]!);
  return total;
}

/// The hours in [text], as minutes: "שעה", "1.5 hours", "חצי שעה", "שעתיים".
int _hoursIn(String text) {
  if (_quarterHour.hasMatch(text)) return 15;
  if (_halfHour.hasMatch(text)) return 30;
  if (_hourAndHalf.hasMatch(text)) return 90;
  if (_twoHours.hasMatch(text)) return 120;
  final h = _hours.firstMatch(text);
  if (h == null) return 0;
  return ((double.tryParse((h[1] ?? '1').replaceAll(',', '.')) ?? 1) * 60)
      .round();
}

final _quarterHour = RegExp(
  r'רבע שעה|quarter of an hour|четверть час',
  caseSensitive: false,
);
final _halfHour = RegExp(r'חצי שעה|half an hour|полчаса', caseSensitive: false);
final _hourAndHalf = RegExp(
  r'שעה וחצי|an hour and a half|полтора час',
  caseSensitive: false,
);
final _twoHours = RegExp(r'שעתיים', caseSensitive: false);

/// The recipe's steps as small tasks: one sentence each, without its notes.
List<String> smallSteps(List<String> steps) => [
  for (final s in steps.map((s) => s.trim().replaceFirst(_number, '')))
    if (!_notes.hasMatch(s))
      for (final part in s.split(_sentence))
        if (part.trim().isNotEmpty) part.trim(),
];

/// [ninja]: no oven, a Ninja (or another air fryer / multi-cooker) on BAKE.
List<CookStage> cookPlan(List<CookRecipe> recipes, {bool ninja = false}) {
  final oven = ninja ? t('הנינג׳ה על BAKE') : t('התנור');
  final stages = <CookStage>[];

  // ---- what each recipe needs ----
  final needs = <_Produce, List<(String line, String title)>>{};
  for (final r in recipes) {
    for (final line in r.ingredients) {
      if (_notFresh.hasMatch(line)) continue;
      for (final p in _produce) {
        if (p.re.hasMatch(line)) {
          (needs[p] ??= []).add((line, r.title));
          break; // "בצל ירוק" is not also "בצל"
        }
      }
    }
  }
  final allText = [for (final r in recipes) ...r.steps].join('\n');
  final tools = [
    for (final (name, re) in _tools)
      if (RegExp(re, caseSensitive: false).hasMatch(allText)) t(name),
  ];

  // ---- 1. set up ----
  stages.add(
    CookStage(t('התארגנות'), [
      t('מרוקנים את הכיור ואת מתקן הייבוש, שיהיה איפה לשטוף תוך כדי'),
      t('מוציאים את כל המצרכים של: {0}', [
        recipes.map((r) => r.title).join(', '),
      ]),
      t('מוציאים: קרש חיתוך, סכין{0}', [
        tools.isEmpty ? '' : ', ${tools.join(', ')}',
      ]),
      if (needs.isNotEmpty)
        t('שוטפים: {0}', [needs.keys.map((p) => t(p.name)).join(', ')]),
      if (needs.keys.where((p) => p.peel).isNotEmpty)
        t('קולפים: {0}', [
          needs.keys.where((p) => p.peel).map((p) => t(p.name)).join(', '),
        ]),
    ]),
  );

  // ---- 2. one round of cutting for everything ----
  if (needs.isNotEmpty) {
    final cut = CookStage(
      recipes.length > 1
          ? t('חיתוך מרוכז, פעם אחת לכל המתכונים')
          : t('חיתוך מראש'),
    );
    for (final MapEntry(key: p, value: uses) in needs.entries) {
      final verb = p.squeeze ? t('סוחטים') : t('חותכים');
      if (uses.length == 1 || recipes.length == 1) {
        for (final (line, title) in uses) {
          cut.steps.add(t('{0} {1} ל{2}, ושמים בצד', [verb, line, title]));
        }
      } else {
        cut.steps.add(
          t('{0} {1} בבת אחת לכל המתכונים ומחלקים:', [verb, t(p.name)]) +
              uses.map((u) => '\n• ${u.$1} → ${u.$2}').join(),
        );
      }
    }
    cut.steps.add(t('שוטפים את הקרש והסכין ומחזירים למקום'));
    stages.add(cut);
  }

  // ---- 3. cooking: the longest first, the next one in its waits ----
  int length(CookRecipe r) {
    final said = minutesOf(r.totalTime);
    return said > 0 ? said : r.steps.fold(0, (a, s) => a + waitIn(s));
  }

  final order = [...recipes]..sort((a, b) => length(b).compareTo(length(a)));
  final queues = {for (final r in order) r: smallSteps(r.steps)};
  final cutAlready = needs.keys.toList();
  final started = <CookRecipe>{};
  final preheated = <CookRecipe>{};
  var current = order.first;
  (CookRecipe, int)?
  waiting; // the recipe now simmering or baking, and for how long
  // Recipes whose last step is a wait: once the next stage's work is done, a
  // reminder to take them off, so a finished dish is never left on the heat.
  final finishing = <CookRecipe>[];
  // ...and those whose last wait is off the heat (cooling, soaking): nothing to turn off.
  final cold = <CookRecipe>{};
  String doneWhen(CookRecipe r) => cold.contains(r)
      ? t('כשהטיימר של {0} מצלצל: מוכן', [r.title])
      : t('כשהטיימר של {0} מצלצל: בודקים שמוכן, מכבים ומוציאים', [r.title]);

  // A rough clock, so "take it out" lands where the time has passed: a hands-on
  // step is about [stepMinutes]; a wait makes its recipe ready at clock + wait.
  var clock = 0;
  final readyAt = <CookRecipe, int>{};
  // One oven: a dish baking holds it until its timer rings.
  CookRecipe? ovenBy;
  var ovenUntil = 0;
  bool preheatPending(CookRecipe o) {
    final first = queues[o]!.where(_oven.hasMatch).firstOrNull;
    return !preheated.contains(o) && first != null && !_heat.hasMatch(first);
  }

  bool wantsOven(CookRecipe o) =>
      queues[o]!.isNotEmpty && _ovenUse.hasMatch(queues[o]!.first);

  /// When [o] can go on: its own timer, and the oven if it needs it.
  int freeAt(CookRecipe o) {
    var at = readyAt[o] ?? 0;
    if (ovenBy != null && ovenBy != o && wantsOven(o) && ovenUntil > at) {
      at = ovenUntil;
    }
    return at;
  }

  /// The dish that can go on soonest (the longest first among equals).
  CookRecipe? soonest() {
    CookRecipe? best;
    for (final o in order.where((o) => queues[o]!.isNotEmpty)) {
      final at = freeAt(o) < clock ? clock : freeAt(o);
      final bestAt = best == null
          ? 0
          : (freeAt(best) < clock ? clock : freeAt(best));
      if (best == null || at < bestAt) best = o;
    }
    return best;
  }

  void flushDone(CookStage stage) {
    for (final f in [...finishing]) {
      if (readyAt[f]! <= clock) {
        stage.steps.add(doneWhen(f));
        finishing.remove(f);
      }
    }
  }

  while (queues.values.any((q) => q.isNotEmpty)) {
    if (queues[current]!.isEmpty) current = soonest()!;
    final r = current;
    final q = queues[r]!;
    final title = waiting != null && waiting.$1 != r
        ? t('בזמן ההמתנה ל{0} ({1} דק׳): {2}', [
            waiting.$1.title,
            waiting.$2,
            r.title,
          ])
        : started.contains(r)
        ? t('ממשיכים: {0}', [r.title])
        : t('מתחילים: {0}', [r.title]);
    started.add(r);
    final stage = CookStage(title);
    // Back to a recipe still on its timer: say so, rather than leave it implied.
    if ((readyAt[r] ?? 0) > clock) {
      stage.steps.add(t('מחכים שהטיימר של {0} יצלצל', [r.title]));
      clock = readyAt[r]!;
    }
    flushDone(stage);
    // The oven still holds another dish: wait for it and take that one out first.
    void freeOven() {
      final by = ovenBy;
      if (by == null || by == r || ovenUntil <= clock) return;
      stage.steps.add(
        t('{0} עדיין תפוס ב{1}: מחכים שהטיימר שלו יצלצל ומוציאים', [
          oven,
          by.title,
        ]),
      );
      clock = ovenUntil;
      ovenBy = null;
      finishing.remove(by);
      flushDone(stage);
    }

    // Ours only when the recipe doesn't heat it itself before first using it:
    // at the start while the prep goes on, or, with the oven still busy, once it's free.
    void preheat(String from) {
      preheated.add(r);
      final deg = _degrees.firstMatch(from)?[1];
      stage.steps.add(
        deg == null
            ? t('מדליקים את {0} לחימום מראש', [oven])
            : t('מדליקים את {0} על {1} מעלות לחימום מראש', [oven, deg]),
      );
    }

    if (preheatPending(r) &&
        (ovenBy == null || ovenBy == r || ovenUntil <= clock)) {
      preheat(q.join(' '));
    }
    var waited = 0;
    while (q.isNotEmpty) {
      final raw = q.removeAt(0); // the oven checks read the recipe's own words
      var s = ninja ? _toNinja(raw) : raw;
      if (_chopVerb.hasMatch(s) && cutAlready.any((p) => p.re.hasMatch(s))) {
        s = '$s ${t('(כבר חתוך מהחיתוך המרוכז)')}';
      }
      if (_ovenUse.hasMatch(raw)) {
        freeOven();
        if (!preheated.contains(r) &&
            _oven.hasMatch(raw) &&
            !_heat.hasMatch(raw)) {
          preheat([raw, ...q].join(' '));
        }
      }
      // it heats or uses the oven itself from here on
      if (_oven.hasMatch(raw)) preheated.add(r);
      stage.steps.add(s);
      waited = waitIn(s);
      if (waited >= waitMinutes) {
        stage.steps.add(t('מכוונים טיימר ל־{0} דקות', [waited]));
        readyAt[r] = clock + waited;
        if (_ovenUse.hasMatch(raw)) (ovenBy, ovenUntil) = (r, clock + waited);
        if (!_ovenUse.hasMatch(raw) && !_onHeat.hasMatch(raw)) cold.add(r);
        break;
      }
      clock += waited > 0 ? waited : stepMinutes;
      flushDone(stage);
    }
    if (q.isEmpty) {
      stage.steps.add(
        t('שוטפים את מה שהיה בשימוש ב{0} ומחזירים למקום', [r.title]),
      );
    }
    if (q.isEmpty && waited >= waitMinutes) finishing.add(r);
    stages.add(stage);

    if (waited >= waitMinutes) {
      waiting = (r, waited);
      // The dish free soonest gets the gap; if that's this one again, the gap is for washing up.
      final next = soonest();
      if (next == r) {
        stage.steps.add(
          t('בזמן ההמתנה: שוטפים את הכלים שבכיור ומנגבים את השיש'),
        );
        waiting = null;
      } else if (next != null) {
        current = next;
      }
    } else {
      waiting = null;
      if (q.isEmpty) current = soonest() ?? current;
    }
  }

  // ---- 4. a clean kitchen ----
  final ovens = recipes.where((r) => r.steps.any(_oven.hasMatch)).length;
  stages.add(
    CookStage(t('ניקיון אחרון'), [
      ...finishing.map(doneWhen),
      t('מחזירים את התבלינים והמצרכים לארון ולמקרר'),
      t('זורקים קליפות ואריזות'),
      t('שוטפים את כל מה שנשאר בכיור'),
      t('מנגבים את השיש ואת הכיריים'),
      if (ovens > 0) t('כש{0} מתקרר: שוטפים את התבנית או המגש', [oven]),
      t('מגישים ובתיאבון!'),
    ]),
  );

  if (ninja && ovens > 0) {
    stages.insert(
      stages.length - 1,
      CookStage(t('דגשים לנינג׳ה'), [
        t('מסדרים בשכבה אחת. אם לא נכנס, אופים בשני סבבים'),
        t('נייר אפייה נכנס רק יחד עם האוכל, לא בזמן החימום'),
        t('בודקים באמצע הזמן: הנינג׳ה אופה מהר'),
      ]),
    );
  }
  return stages;
}
