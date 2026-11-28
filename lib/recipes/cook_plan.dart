/// ADHD mode: several recipes merged into one checklist of small steps, the
/// way a ChatGPT chat did it for Avital: set up first, chop every vegetable
/// once for all the recipes and split it, start the longest dish, do the next
/// one while the first simmers or bakes, wash up in the gaps, and end with a
/// clean kitchen. Rules only, no AI call: it reads the recipes' own lines.
library;

import 'dart:math';

import '../core/i18n.dart';
import 'scaling.dart';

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

/// One ingredient line that names a vegetable, and where it goes.
class _Use {
  const _Use(this.line, this.title, this.section);
  final String line;
  final String title;

  /// The recipe's own part, "לרוטב" or "עוף"; '' when it has none.
  final String section;
  String get bowl => section.isEmpty ? title : '$title ($section)';
}

// "לרוטב: 2 צרורות מנגולד", a lone "עוף:", a step's "הרוטב: באותה מחבת…".
final _head = RegExp(r'^((?:[^\s:：\d()]+\s?){1,3})[:：]\s*');

/// "לרוטב" and "הרוטב" are the same part.
String _bare(String section) => section.trim().replaceFirst(RegExp(r'^[הל]'), '');

/// The ingredient lines without their headings, each with the part it belongs to.
List<(String section, String line)> sectioned(List<String> lines) {
  var section = '';
  final out = <(String, String)>[];
  for (final raw in lines) {
    var l = raw.trim();
    if (RegExp(r'^[^\d]+[:：]$').hasMatch(l)) {
      section = l.substring(0, l.length - 1).trim(); // "תוספות לגבינת שום ובצל:", however long
      continue;
    }
    if (_head.firstMatch(l) case final m?) {
      section = m[1]!.trim();
      l = l.substring(m.end).trim();
    }
    if (l.isNotEmpty) out.add((section, l));
  }
  return out;
}

/// How much of a thing a line asks for; "בצל" alone is one onion. Null when it says no amount.
Amount? _amountOf(String line) =>
    parseIngredient(line).amounts.firstOrNull ??
    switch (parseIngredient('1 $line').amounts.firstOrNull) {
      final a? when a.noun != null => a,
      _ => null,
    };

/// The line with its count written out: "בצל" → "1 בצל".
String _counted(String line) =>
    parseIngredient(line).amounts.isEmpty && _amountOf(line) != null ? '1 $line' : line;

/// Amounts of one noun added up; null when they differ or one is missing.
Amount? _total(Iterable<Amount?> amounts) {
  final all = amounts.toList();
  if (all.any((a) => a?.noun == null)) return null;
  if (all.map((a) => a!.noun!.forms.first).toSet().length != 1) return null;
  var low = 0.0, high = 0.0;
  var range = false;
  for (final a in all.cast<Amount>()) {
    low += a.value;
    high += a.upTo ?? a.value;
    range |= a.upTo != null;
  }
  return Amount(low, upTo: range ? high : null, noun: all.first!.noun);
}

/// What to take out for a recipe: every line, the same thing asked twice added up.
List<String> takeOut(List<String> ingredients) {
  final groups = <String, List<ParsedIngredient>>{};
  for (final (_, line) in sectioned(ingredients)) {
    final p = parseIngredient(_counted(line));
    (groups[p.parts.map((x) => x is Amount ? '#' : x).join()] ??= []).add(p);
  }
  return [
    for (final same in groups.values)
      if (same.length == 1 || !_addsUp(same))
        for (final p in same) p.source
      else
        _added(same),
  ];
}

/// Every amount of the lines is in one unit: "כף מלח" and "כפית מלח" are not added up.
bool _addsUp(List<ParsedIngredient> same) => [
  for (var i = 0; i < same.first.amounts.length; i++) i,
].every((i) => _total(same.map((p) => p.amounts.elementAt(i))) != null);

/// Lines alike but for their amounts, as one: two "כפית מלח" are "2 כפיות מלח".
String _added(List<ParsedIngredient> same) {
  var n = 0;
  return same.first.parts.map((x) {
    if (x is! Amount) return x;
    final i = n++;
    return _total(same.map((p) => p.amounts.elementAt(i)))?.render(1) ?? x.render(1);
  }).join();
}

/// One vegetable for every recipe: how much in all, and a bowl for each part that uses it.
String _cutStep(_Produce p, List<_Use> uses) {
  final verb = p.squeeze ? t('סוחטים') : t('חותכים');
  final bowls = <String, List<String>>{};
  for (final u in uses) {
    (bowls[u.bowl] ??= []).add(_counted(u.line));
  }
  if (bowls.length == 1) {
    return t('{0} {1} ל{2}, ושמים בצד בקערה', [verb, bowls.values.single.join(' + '), bowls.keys.single]);
  }
  final sum = _total(uses.map((u) => _amountOf(u.line)))?.render(1);
  final all = sum == null || p.re.hasMatch(sum)
      ? sum
      : '$sum ${p.squeeze ? t('מיץ {0}', [t(p.name)]) : t(p.name)}';
  var i = 0;
  return (all == null
          ? t('{0} {1} ל־{2} קערות נפרדות:', [verb, t(p.name), bowls.length])
          : t('{0} {1}: {2} בסך הכל, ל־{3} קערות נפרדות:', [verb, t(p.name), all, bowls.length])) +
      bowls.entries.map((b) => '\n${t('• קערה {0}, {1}: {2}', [++i, b.key, b.value.join(' + ')])}').join();
}

// Words in an ingredient line that are not the ingredient itself.
const _notNames = {
  'מה', 'שנותר', 'ריסוס', 'קל', 'קלה', 'של', 'או', 'עם', 'לפי', 'הטעם', 'טעם', 'טרי', 'טרייה',
  'טריים', 'טריות', 'גדול', 'גדולה', 'גדולים', 'בינוני', 'בינונית', 'קטן', 'קטנה', 'קטנים',
  'חתוך', 'חתוכה', 'קצוץ', 'קצוצה', 'קצוצים', 'גס', 'דק', 'דקה', 'שימורים', 'אריזת', 'חבילת',
  'קופסת', 'צנצנת', 'חתיכת', 'עלי', 'גבעולי', 'בגודל', 'מגורר', 'מגוררת', 'מגוררות', 'טחון',
  'טחונה', 'כתוש', 'ללא', 'עצם', 'עור', 'לבישול', 'לטיגון', 'לקישוט', 'מעט',
  'of', 'or', 'and', 'fresh', 'large', 'small', 'medium', 'chopped', 'to', 'taste', 'the', 'a',
  'для', 'или', 'по', 'вкусу', 'свежий', 'свежая', 'крупный', 'мелко',
};

/// The ingredient's own words in a line, as a step would name it: "4-5 שיני שום מגוררות" → שום.
List<String> _names(String line) {
  final words = _words(line);
  // "2 ביצים", "1 луковица": the noun is the ingredient
  return words.isNotEmpty ? words : [...?parseIngredient(line).amounts.firstOrNull?.noun?.forms];
}

List<String> _words(String line) => parseIngredient(line).parts
    .map((x) => x is Amount ? ' ' : x)
    .join()
    .replaceAll(RegExp(r'\([^)]*\)?|[^(]*\)'), ' ')
    .split(RegExp(r"[^א-תa-zA-Zа-яёА-ЯЁ'׳]+"))
    .map((w) => w.startsWith('מה') && w.length > 5 ? w.substring(2) : w) // "מהפטרוזיליה"
    .where((w) => w.length > 1 && !_notNames.contains(w.toLowerCase()))
    .take(2)
    .toList();

/// [step] names [word], with a joined Hebrew ה / ו / ב / ל / מ / ש before it and a plural
/// after it, but not inside a longer word: "סוכר" is not "סוכריות". Russian keeps its endings.
bool _mentions(String step, String word) => RegExp(
  '(?<![א-תa-zа-яё])[והבלמשכ]{0,2}${RegExp.escape(word)}'
  '${RegExp(r'[а-яё]', caseSensitive: false).hasMatch(word) ? '' : r'(?:ים|ות|s|es)?(?![א-תa-z])'}',
  caseSensitive: false,
).hasMatch(step);

// "כל רכיבי", "המצרכים", and "הכל" where it is the ingredients: "הכל לבלנדר", "הכל חוץ מהקמח"
final _allOf = RegExp(
  r'רכיבי|מצרכי|(?:^|\s)(?:את )?הכו?ל (?=ל|ב|חוץ|פרט|יחד|למעט)|all (?:the )?ingredients|все ингредиенты|все продукты',
  caseSensitive: false,
);
final _except = RegExp(r'פרט ל|חוץ מ|למעט|\bexcept\b|кроме', caseSensitive: false);

/// [s] with joined Hebrew letters taken off its words: "השום" → "שום", for patterns that
/// want the bare word. The original is matched too, so "בצל" losing its ב does no harm.
String _unjoined(String s) => s.replaceAll(RegExp(r'(?<![א-ת])(?:ו?[הבלמש]|ו)(?=[א-ת]{3})'), '');
final _rest = RegExp(
  r'שאר ה(?:רכיבים|מרכיבים|מצרכים)|(?:the )?rest of the ingredients|remaining ingredients|остальн',
  caseSensitive: false,
);

/// The words a step may call a part by: "בצק נפוליטני" is "הבצק", "משחת קארי מסמאן" is "משחת הקארי".
Iterable<String> _partWords(String section) => section
    .replaceAll(RegExp('["״׳\'()]'), '')
    .split(RegExp(r'\s+'))
    .map(_bare)
    .where((w) => w.length > 2 && !const {'כנת', 'עבור', 'אופציונלי'}.contains(w));

bool _namesPart(String text, String section) => _partWords(section).any((w) => _mentions(text, w));

/// Words that stand for a kind of ingredient, and what that kind is.
final _kinds = [
  (
    RegExp(r'תבלינ|spices|специ', caseSensitive: false),
    RegExp(
      r'מלח|פלפל (?:שחור|לבן|אנגלי)|כמון|כורכום|פפריקה|מסאלה|ראס אל|קינמון|(?<![א-ת])הל(?![א-ת])|בהרט|'
      r'זעתר|אורגנו|טימין|רוזמרין|חילבה|צ.ילי|ציפורן|מוסקט|קארי|סומק|טחונה|טחון|עלי דפנה|קאלה|'
      r'salt|pepper|cumin|turmeric|paprika|cinnamon|oregano|thyme|chili|spice|'
      r'соль|перец|специ|паприк|куркум|корица|тмин',
      caseSensitive: false,
    ),
  ),
  (
    RegExp(r'יבשים|dry ingredients|сухие', caseSensitive: false),
    RegExp(
      r'קמח|סוכר|אבקת|מלח|קקאו|קורנפלור|עמילן|שיבולת|סודה|שמרים|'
      r'flour|sugar|baking|cocoa|salt|starch|oats|мука|сахар|разрыхл|соль|какао|крахмал',
      caseSensitive: false,
    ),
  ),
  (
    RegExp(r'רטובים|נוזלים|wet ingredients|liquids|жидк', caseSensitive: false),
    RegExp(
      r'מים|חלב|שמן|מיץ|ציר|יין|חומץ|סויה|מייפל|סילאן|דבש|תמצית|יוגורט|שמנת|קרם|'
      r'water|milk|oil|juice|stock|broth|vinegar|syrup|honey|вода|молок|масл|сок|бульон|уксус',
      caseSensitive: false,
    ),
  ),
  (
    RegExp(r'(?<![א-ת])ה?ירקות|vegetables|овощ', caseSensitive: false),
    RegExp(_produce.map((p) => p.pattern).join('|'), caseSensitive: false),
  ),
];

// Parts served on the side: what the recipe never places goes to its last step.
final _sideParts = RegExp(r'קישוט|הגשה|תוספ|garnish|serv|topping|укра|подач', caseSensitive: false);

/// For each of [r]'s small steps, the ingredient lines it uses with their amounts, each line
/// once. A step finds a line by its name ("השום"), by its part ("כל רכיבי הבצק", "שאר
/// הרכיבים") or by its kind ("התבלינים", "היבשים"); a line no step finds is set out at the
/// start, or at the end when it is for serving. [cut] are the lines already in a bowl from
/// the cutting round.
// shortcut: names are the ingredient's first words; a step that calls it something else
// ("הירוקים") finds it only through the leftovers note. Grow _notNames and _kinds when a
// recipe shows a wrong match.
List<List<String>> _amountsFor(CookRecipe r, Map<String, _Produce> cut) {
  final pool = sectioned(r.ingredients);
  final parts = pool.map((x) => x.$1).toSet();
  // each sentence with its step's heading ("הרוטב"), the heading itself taken off
  final sentences = <(String?, String)>[
    for (final step in r.steps.map((s) => s.trim().replaceFirst(_number, '')))
      if (!_notes.hasMatch(step))
        for (final s in step.split(_sentence))
          if (s.trim().isNotEmpty) (_head.firstMatch(step)?[1], s.trim().replaceFirst(_head, '')),
  ];
  // a vegetable is found the way the cutting round finds it: "בצל" is not "בצל ירוק"
  int score(String s, String line) => switch (cut[line]) {
    final p? => p.re.hasMatch(s) || p.re.hasMatch(_unjoined(s)) ? 1 : 0,
    null => _names(line).where((w) => _mentions(s, w)).length,
  };
  // "קופסת עגבניות מרוסקות" goes with "העגבניות המרוסקות", not an earlier "רסק העגבניות"
  final best = [for (final (_, line) in pool) sentences.fold(0, (m, x) => max(m, score(x.$2, line)))];
  final used = <int>{};
  final found = <List<int>>[];
  String? current; // the part the last step worked on
  for (final (head, whole) in sentences) {
    // "כל הרכיבים, פרט לריבה": what follows "פרט ל" is left out
    final cut2 = whole.indexOf(_except);
    final s = cut2 < 0 ? whole : whole.substring(0, cut2);
    final but = cut2 < 0 ? '' : whole.substring(cut2);
    bool leftOut(int i) =>
        but.isNotEmpty &&
        (_namesPart(but, pool[i].$1) || _names(pool[i].$2).any((w) => _mentions(but, w)));
    final mine = <int>{};
    final inHead = {if (head != null) ...parts.where((p) => p.isNotEmpty && _namesPart(head, p))};
    // the step's own part when it has one, else the part it is working on
    Iterable<int> preferred(Iterable<int> ids) {
      for (final want in [inHead, {?current}]) {
        final hit = ids.where((i) => want.contains(pool[i].$1));
        if (hit.isNotEmpty) return hit;
      }
      return ids.where((i) => pool[i].$1 == pool[ids.first].$1);
    }

    // "כל רכיבי הבצק", "מערבבים את כל הרכיבים", "שאר הרכיבים"
    if (_allOf.hasMatch(s)) {
      final named = {for (final p in parts) if (p.isNotEmpty && _namesPart(s, p)) p};
      final these = named.isNotEmpty
          ? named
          : inHead.isNotEmpty
          ? inHead
          : _rest.hasMatch(s) && current != null
          ? {current}
          : {for (final p in parts) if (!_sideParts.hasMatch(p)) p}; // all but what is served on the side
      for (final (i, (p, _)) in pool.indexed) {
        if (!used.contains(i) && these.contains(p) && !leftOut(i)) mine.add(i);
      }
    }
    final byName = <String, List<int>>{};
    for (final (i, (_, line)) in pool.indexed) {
      if (used.contains(i) || mine.contains(i)) continue;
      final name = cut[line]?.name ?? _names(line).where((w) => _mentions(s, w)).firstOrNull;
      if (score(s, line) > 0 && score(s, line) == best[i]) (byName[name!] ??= []).add(i);
    }
    // the same thing in two parts (garlic for the chicken and for the sauce): pick one part
    for (final ids in byName.values) {
      mine.addAll(preferred(ids));
    }
    // "התבלינים", "היבשים": lines of that kind that no step names
    for (final (word, kind) in _kinds) {
      if (!word.hasMatch(s)) continue;
      // a recipe with a part called "רטובים" means that part, whatever is in it
      final part = parts.where(word.hasMatch).toSet();
      final ids = [
        for (final (i, (p, line)) in pool.indexed)
          if (!used.contains(i) &&
              !mine.contains(i) &&
              (part.isNotEmpty ? part.contains(p) : best[i] == 0 && kind.hasMatch(line)))
            i,
      ];
      if (ids.isNotEmpty) mine.addAll(preferred(ids));
    }
    used.addAll(mine);
    if (mine.isNotEmpty) current = pool[mine.reduce(max)].$1;
    found.add(mine.toList()..sort());
  }

  String shown(int i) => switch (cut[pool[i].$2]?.squeeze) {
    null => _counted(pool[i].$2),
    true => '${_counted(pool[i].$2)} ${t('(סחוט, מהקערה)')}',
    false => '${_counted(pool[i].$2)} ${t('(חתוך, מהקערה)')}',
  };
  final out = [for (final ids in found) ids.map(shown).toList()];
  if (out.isEmpty) return out;
  final left = [for (var i = 0; i < pool.length; i++) if (!used.contains(i)) i];
  final atStart = left.where((i) => !_sideParts.hasMatch(pool[i].$1)).toList();
  final atEnd = left.where((i) => _sideParts.hasMatch(pool[i].$1)).toList();
  if (atStart.isNotEmpty) {
    out.first.add(t('שמים ליד, ההוראות לא אומרות מתי: {0}', [atStart.map(shown).join(' · ')]));
  }
  if (atEnd.isNotEmpty) {
    out.last.add(t('להגשה: {0}', [atEnd.map(shown).join(' · ')]));
  }
  return out;
}

/// [ninja]: no oven, a Ninja (or another air fryer / multi-cooker) on BAKE.
List<CookStage> cookPlan(List<CookRecipe> recipes, {bool ninja = false}) {
  final oven = ninja ? t('הנינג׳ה על BAKE') : t('התנור');
  final stages = <CookStage>[];

  // ---- what each recipe needs ----
  final needs = <_Produce, List<_Use>>{};
  for (final r in recipes) {
    for (final (section, line) in sectioned(r.ingredients)) {
      if (_notFresh.hasMatch(line)) continue;
      for (final p in _produce) {
        if (p.re.hasMatch(line)) {
          (needs[p] ??= []).add(_Use(line, r.title, section));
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
      for (final r in recipes)
        if (takeOut(r.ingredients) case final lines when lines.isNotEmpty)
          t('מוציאים את המצרכים של {0}:', [r.title]) + lines.map((l) => '\n• $l').join(),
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
      cut.steps.add(_cutStep(p, uses));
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
  final amounts = {
    for (final r in order)
      r: _amountsFor(r, {
        for (final MapEntry(key: p, value: uses) in needs.entries)
          for (final u in uses)
            if (u.title == r.title) u.line: p,
      }),
  };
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
      final uses = amounts[r]!.removeAt(0);
      var s = ninja ? _toNinja(raw) : raw;
      if (_chopVerb.hasMatch(s) && uses.isEmpty && cutAlready.any((p) => p.re.hasMatch(s))) {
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
      waited = waitIn(s);
      stage.steps.add(s + uses.map((l) => '\n• $l').join());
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
