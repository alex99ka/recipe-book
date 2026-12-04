/// Scale free-text ingredient lines ("2 כפות חומץ", "כוס חד-פעמית (200 מ"ל) קמח").
///
/// A line is parsed into text and [Amount]s: a value (and a range's top), and
/// the unit or counted thing after it. Scaling multiplies the values and
/// writes each unit in the form its new number needs: כף → 2 כפות, стакан →
/// 2 стакана, cup → 2 cups. The server's scaling.py is the same parser for the
/// screen; test/scaling_test.dart and its test_scale.py share one table of
/// cases, so the app and the screen never disagree on an amount.
library;

// "¹/₂" appears in text lifted from PDFs; normalise to plain digits first.
const _sup = {'⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5', '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9'};
const _sub = {'₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5', '₆': '6', '₇': '7', '₈': '8', '₉': '9'};
const _vulgar = {
  '½': '1/2', '⅓': '1/3', '⅔': '2/3', '¼': '1/4', '¾': '3/4', '⅕': '1/5', '⅖': '2/5',
  '⅗': '3/5', '⅘': '4/5', '⅙': '1/6', '⅚': '5/6', '⅛': '1/8', '⅜': '3/8', '⅝': '5/8', '⅞': '7/8',
};

String _normalise(String text) => text.split('').map((c) => _sup[c] ?? _sub[c] ?? _vulgar[c] ?? c).join();

/// Nearest tidy fraction: 0.75 reads as 3/4, and 0.33 as 1/3.
String pretty(double value) {
  if (!value.isFinite) return '$value';
  final rounded = (value * 1000).round() / 1000;
  if ((rounded - rounded.round()).abs() < 0.001) return '${rounded.round()}';
  final whole = rounded.floor();
  final frac = rounded - whole;
  const options = [[1, 2], [1, 3], [2, 3], [1, 4], [3, 4], [1, 8], [3, 8], [5, 8], [7, 8], [1, 6], [5, 6]];
  List<int>? best;
  var bestErr = 0.045; // tighter than this and 0.3 becomes "0.3"
  for (final o in options) {
    final err = (frac - o[0] / o[1]).abs();
    if (err < bestErr) {
      bestErr = err;
      best = o;
    }
  }
  if (best != null) {
    final f = '${best[0]}/${best[1]}';
    return whole != 0 ? '$whole $f' : f;
  }
  final r = (rounded * 100).round() / 100;
  return r == r.roundToDouble() ? '${r.round()}' : '$r';
}

// ---- the words a number changes ----

enum Lang { he, en, ru }

/// A unit or a counted thing. [forms]: one / many (Hebrew, English), or one /
/// few / many (Russian); a single form never changes (גרם, ml, ст. л.).
class Noun {
  const Noun(this.lang, this.forms, {this.alone = false});
  final Lang lang;
  final List<String> forms;

  /// Written alone it means one: "כף חרדל", "קילו עגבניות".
  final bool alone;

  String formFor(double v) {
    if (forms.length == 1) return forms[0];
    if (lang != Lang.ru) return v <= 1 ? forms[0] : forms[1];
    if (v != v.roundToDouble()) return forms[1]; // 0,5 стакана, 1,5 стакана
    final n = v.round() % 100;
    if (n % 10 == 1 && n != 11) return forms[0];
    if (n % 10 >= 2 && n % 10 <= 4 && (n < 12 || n > 14)) return forms[1];
    return forms[2];
  }
}

const _he = Lang.he, _en = Lang.en, _ru = Lang.ru;

/// Keep in step with nouns in the server's scaling.py.
const nouns = [
  // Hebrew units: alone they mean one
  Noun(_he, ['כף', 'כפות'], alone: true),
  Noun(_he, ['כפית', 'כפיות'], alone: true),
  Noun(_he, ['כוס', 'כוסות'], alone: true),
  Noun(_he, ['קורט', 'קורטים'], alone: true),
  Noun(_he, ['שקית', 'שקיות'], alone: true),
  Noun(_he, ['שקיק', 'שקיקים'], alone: true),
  Noun(_he, ['חבילה', 'חבילות'], alone: true),
  Noun(_he, ['קופסה', 'קופסאות'], alone: true),
  Noun(_he, ['קופסא', 'קופסאות'], alone: true),
  Noun(_he, ['פחית', 'פחיות'], alone: true),
  Noun(_he, ['צנצנת', 'צנצנות'], alone: true),
  Noun(_he, ['גביע', 'גביעים'], alone: true),
  Noun(_he, ['צרור', 'צרורות'], alone: true),
  Noun(_he, ['ענף', 'ענפים'], alone: true),
  Noun(_he, ['חופן', 'חופנים'], alone: true),
  Noun(_he, ['פרוסה', 'פרוסות']), // alone it is "sliced": "– פרוסה דק"
  Noun(_he, ['פרוסת', 'פרוסות'], alone: true), // פרוסת לחם
  Noun(_he, ['מקל', 'מקלות'], alone: true),
  Noun(_he, ['שן', 'שיני'], alone: true), // שן שום → 2 שיני שום
  Noun(_he, ['ראש', 'ראשי'], alone: true),
  // construct forms: "קופסת חלב", "חתיכת ג'ינג'ר"
  Noun(_he, ['קופסת', 'קופסאות'], alone: true),
  Noun(_he, ['חבילת', 'חבילות'], alone: true),
  Noun(_he, ['חתיכת', 'חתיכות'], alone: true),
  Noun(_he, ['כוסית', 'כוסיות'], alone: true),
  Noun(_he, ['קמצוץ', 'קמצוצים'], alone: true),
  Noun(_he, ['ליטר'], alone: true),
  Noun(_he, ['קילו'], alone: true),
  Noun(_he, ['גרם']), Noun(_he, ["גר'"]), Noun(_he, ['גר׳']), Noun(_he, ['מל']),
  Noun(_he, ['מ"ל']), Noun(_he, ['מ״ל']), Noun(_he, ['ק"ג']), Noun(_he, ['ק״ג']), // both quote marks
  // Hebrew things counted by number
  Noun(_he, ['ביצה', 'ביצים']),
  Noun(_he, ['בצל', 'בצלים']),
  Noun(_he, ['גזר', 'גזרים']),
  Noun(_he, ['עגבנייה', 'עגבניות']),
  Noun(_he, ['עגבניה', 'עגבניות']),
  Noun(_he, ['מלפפון', 'מלפפונים']),
  Noun(_he, ['לימון', 'לימונים']),
  Noun(_he, ['תפוח אדמה', 'תפוחי אדמה']),
  Noun(_he, ['תפוח', 'תפוחים']),
  Noun(_he, ['קישוא', 'קישואים']),
  Noun(_he, ['חציל', 'חצילים']),
  Noun(_he, ['פלפל', 'פלפלים']),
  Noun(_he, ['בטטה', 'בטטות']),
  Noun(_he, ['בננה', 'בננות']),
  Noun(_he, ['תפוז', 'תפוזים']),
  Noun(_he, ['חתיכה', 'חתיכות']),
  Noun(_he, ['עלה', 'עלי']), // עלה דפנה → 2 עלי דפנה
  // English
  Noun(_en, ['cup', 'cups']), Noun(_en, ['tablespoon', 'tablespoons']), Noun(_en, ['teaspoon', 'teaspoons']),
  Noun(_en, ['pinch', 'pinches']), Noun(_en, ['clove', 'cloves']), Noun(_en, ['can', 'cans']),
  Noun(_en, ['tin', 'tins']), Noun(_en, ['pack', 'packs']), Noun(_en, ['packet', 'packets']),
  Noun(_en, ['bunch', 'bunches']), Noun(_en, ['sprig', 'sprigs']), Noun(_en, ['slice', 'slices']),
  Noun(_en, ['stick', 'sticks']), Noun(_en, ['handful', 'handfuls']), Noun(_en, ['head', 'heads']),
  Noun(_en, ['piece', 'pieces']), Noun(_en, ['jar', 'jars']), Noun(_en, ['bag', 'bags']),
  Noun(_en, ['egg', 'eggs']), Noun(_en, ['onion', 'onions']), Noun(_en, ['carrot', 'carrots']),
  Noun(_en, ['potato', 'potatoes']), Noun(_en, ['tomato', 'tomatoes']), Noun(_en, ['lemon', 'lemons']),
  Noun(_en, ['banana', 'bananas']), Noun(_en, ['apple', 'apples']),
  Noun(_en, ['tbsp']), Noun(_en, ['tbs']), Noun(_en, ['tsp']), Noun(_en, ['g']), Noun(_en, ['kg']),
  Noun(_en, ['ml']), Noun(_en, ['l']), Noun(_en, ['oz']), Noun(_en, ['lb']), Noun(_en, ['lbs']),
  // Russian
  Noun(_ru, ['стакан', 'стакана', 'стаканов']), Noun(_ru, ['ложка', 'ложки', 'ложек']),
  Noun(_ru, ['щепотка', 'щепотки', 'щепоток']), Noun(_ru, ['пакет', 'пакета', 'пакетов']),
  Noun(_ru, ['пакетик', 'пакетика', 'пакетиков']), Noun(_ru, ['банка', 'банки', 'банок']),
  Noun(_ru, ['пачка', 'пачки', 'пачек']), Noun(_ru, ['зубчик', 'зубчика', 'зубчиков']),
  Noun(_ru, ['головка', 'головки', 'головок']), Noun(_ru, ['штука', 'штуки', 'штук']),
  Noun(_ru, ['яйцо', 'яйца', 'яиц']), Noun(_ru, ['луковица', 'луковицы', 'луковиц']),
  Noun(_ru, ['морковь', 'моркови', 'морковей']), Noun(_ru, ['картофелина', 'картофелины', 'картофелин']),
  Noun(_ru, ['помидор', 'помидора', 'помидоров']), Noun(_ru, ['лимон', 'лимона', 'лимонов']),
  Noun(_ru, ['ст. л.']), Noun(_ru, ['ст.л.']), Noun(_ru, ['ч. л.']), Noun(_ru, ['ч.л.']),
  Noun(_ru, ['г']), Noun(_ru, ['гр']), Noun(_ru, ['кг']), Noun(_ru, ['мл']), Noun(_ru, ['л']),
];

/// Each written form → its noun, and whether it is the "one" form.
final Map<String, (Noun, bool)> _forms = {
  for (final n in nouns)
    for (final (i, f) in n.forms.indexed) f: (n, i == 0),
};

/// The noun of a matched word: matching ignores case ("Cup"), the table is lower case.
(Noun, bool) _formOf(String word) => _forms[word] ?? _forms[word.toLowerCase()]!;

/// Hebrew adjectives after a unit that turns plural: כוס חד-פעמית → 2 כוסות חד-פעמיות.
const _hePlural = {
  'חד-פעמית': 'חד-פעמיות', 'חד פעמית': 'חד פעמיות', 'גדושה': 'גדושות', 'שטוחה': 'שטוחות', 'מלאה': 'מלאות',
  'גדולה': 'גדולות', 'קטנה': 'קטנות', 'בינונית': 'בינוניות', 'אדומה': 'אדומות', 'ירוקה': 'ירוקות',
  'בשלה': 'בשלות', 'טרייה': 'טריות', 'גדול': 'גדולים', 'קטן': 'קטנים', 'בינוני': 'בינוניים',
  'אדום': 'אדומים', 'צהוב': 'צהובים', 'ירוק': 'ירוקים', 'טרי': 'טריים', 'בשל': 'בשלים', 'מלא': 'מלאים',
  'סגול': 'סגולים', 'לבן': 'לבנים', 'ארוך': 'ארוכים', 'קצוץ': 'קצוצים', 'קצוצה': 'קצוצות', 'פרוס': 'פרוסים',
  'חתוך': 'חתוכים', 'חתוכה': 'חתוכות', 'מגורד': 'מגורדים', 'מגוררת': 'מגוררות', 'קלוף': 'קלופים',
  'קלופה': 'קלופות', 'כתוש': 'כתושים', 'כתושה': 'כתושות', 'מבושל': 'מבושלים', 'מבושלת': 'מבושלות', 'שלם': 'שלמים', 'שלמה': 'שלמות',
};

/// Word amounts. Hebrew ones keep a joined ו, מ or כ: "וחצי שקית", "מחצי לימון", "כחצי כוס".
const _heWords = {
  'שלושת רבעי': 0.75, 'שני שלישי': 2 / 3, 'חצי': 0.5, 'רבע': 0.25, 'שליש': 1 / 3, 'שתי': 2.0, 'שני': 2.0, 'שתיים': 2.0,
  'שלוש': 3.0, 'שלושה': 3.0, 'ארבע': 4.0, 'ארבעה': 4.0, 'חמש': 5.0, 'חמישה': 5.0,
};
const _enWords = {'half a': 0.5, 'half an': 0.5, 'a': 1.0, 'an': 1.0, 'one': 1.0, 'two': 2.0, 'three': 3.0};

const _letters = 'א-תa-zA-Zа-яёА-ЯЁ';
String _alt(Iterable<String> words) =>
    (words.toList()..sort((a, b) => b.length.compareTo(a.length))).map(RegExp.escape).join('|');

const _numPat = r'\d+\s+\d+/\d+|\d+/\d+|\d+(?:[.,]\d+)?';
final _token = RegExp(
  '(?<num>(?:$_numPat)(?:\\s*[-–]\\s*(?:$_numPat))?)'
  '|(?<![$_letters])(?<pre>[ומכ]?)(?<he>${_alt(_heWords.keys)})(?![$_letters])'
  '|(?<![$_letters])(?<en>${_alt(_enWords.keys)})(?![$_letters])'
  // полпакета, пол-стакана: half, joined to the unit's "few" form
  '|(?<![$_letters])пол-?(?<pol>${_alt([for (final n in nouns) if (n.lang == _ru && n.forms.length == 3) n.forms[1]])})(?![$_letters])'
  '|(?<![$_letters])(?<noun>${_alt(_forms.keys)})(?![$_letters])',
  caseSensitive: false,
);

/// Between a number and its unit: spaces, and in English an adjective ("2 large eggs").
final _gap = RegExp(r'^\s+(?:(large|small|medium|big|ripe|fresh|whole|heaped|heaping|level)\s+)?$');

/// A Russian adjective between number and unit: "1 одноразовый стакан".
final _ruAdj = RegExp(r'^\s+([а-яё]+(?:ый|ий|ой|ая|яя|ое|ее))\s+$');

/// Numbers that are never amounts: 180 degrees, 1%.
final _notAmount = RegExp('^\\s*(?:מעלות|°|%|degrees?)', caseSensitive: false);

/// Centimetres are a size after a size word ("תבנית 26 ס"מ", "בגודל 2.5 ס"מ"),
/// and an amount otherwise ("10 ס"מ בצל ירוק").
final _cm = RegExp('^\\s*(?:ס["״]מ|סמ|מ["״]מ|cm|mm|см|мм)', caseSensitive: false);
final _sizeWord = RegExp(r'תבנית|בגודל|קוטר|בעובי|באורך|pan|tin|dish|diameter|thick|форм|диаметр', caseSensitive: false);

/// Lines with no amount that stay as they are at any size: salt, oil for frying.
final _toTaste = RegExp(
  r'לפי הטעם|לפי הצורך|לפי הרצון|מלח|לטיגון|לקישוט|קישוט|לעיטור|להברשה|להגשה|למריחה|לשימון|מעט|קצת|'
  r'to taste|for frying|for serving|to garnish|for garnish|a little|'
  r'for greasing|salt|по вкусу|для жарки|для подачи|соль|%',
  caseSensitive: false,
);
final _section = RegExp(r'^[^:\d]{1,30}:\s*'); // "לבלילה: "
final _heAdjective = RegExp('^(\\s+)(${_alt(_hePlural.keys)})(?![$_letters])');

// "תפוח אחד", "ביצה אחת": one, written after the noun.
final _one = RegExp(r'^\s+(?:אחד|אחת)(?![א-ת])');

// "לכל ליטר מים": a rate, not an amount.
final _per = RegExp(r'(?:לכל|per|each|на каждый|на)\s+$', caseSensitive: false);

// "כוס וחצי", "2 כוסות וחצי": the half belongs to the amount before it.
final _andHalf = RegExp(r'^\s+וחצי(?![א-ת])');

// ---- spoons and cups ----
// Scaled amounts in these units are written in measures a kitchen has, so half
// a tablespoon is 1 1/2 teaspoons, not "1/2 tbsp". Counted in teaspoons:
// 1 cup = 16 tbsp = 48 tsp (240 ml, the Israeli and the US cup). A стакан is
// 200 or 250 ml, so Russian converts its spoons only. Same as scaling.py.
const _tsp = {'cup': 48, 'tbsp': 3, 'tsp': 1};
const _volume = {
  'כוס': 'cup', 'כף': 'tbsp', 'כפית': 'tsp', 'cup': 'cup', 'tablespoon': 'tbsp', 'tbsp': 'tbsp', 'tbs': 'tbsp',
  'teaspoon': 'tsp', 'tsp': 'tsp', 'ст. л.': 'tbsp', 'ст.л.': 'tbsp', 'ч. л.': 'tsp', 'ч.л.': 'tsp',
};
const _write = {
  // (language, abbreviated) -> how each measure is written
  (Lang.he, false): {'cup': 'כוס', 'tbsp': 'כף', 'tsp': 'כפית', 'pinch': 'קורט'},
  (Lang.en, false): {'cup': 'cup', 'tbsp': 'tablespoon', 'tsp': 'teaspoon', 'pinch': 'a pinch'},
  (Lang.en, true): {'cup': 'cup', 'tbsp': 'tbsp', 'tsp': 'tsp', 'pinch': 'a pinch'},
  (Lang.ru, false): {'tbsp': 'ст. л.', 'tsp': 'ч. л.', 'pinch': 'щепотка'},
  (Lang.ru, true): {'tbsp': 'ст.л.', 'tsp': 'ч.л.', 'pinch': 'щепотка'},
};
const _and = {Lang.he: ' ו-', Lang.en: ' + ', Lang.ru: ' + '};
const _cups = [0.0, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 3 / 4]; // the cups in a measuring set
const _eps = 0.01;

/// [v] is a whole number plus one of [fracs].
bool _on(double v, List<double> fracs) => fracs.any((f) => (v - (v - f).round() - f).abs() < _eps);

/// Whole tablespoons, then teaspoons.
List<(String, double)> _spoons(double tsp) {
  var tb = (tsp / 3 + _eps).floorToDouble();
  tsp -= tb * 3;
  if (tb > 0 && (tsp - 1.5).abs() < _eps) (tb, tsp) = (tb + 0.5, 0); // 1 1/2 tbsp, not 1 tbsp + 1 1/2 tsp
  return [if (tb > 0) ('tbsp', tb), if (tsp >= 1 / 8 - _eps) ('tsp', tsp)];
}

/// [tsp] teaspoons as (measure, count), largest first: one measure when it
/// comes out even (1/2 cup, 1 1/2 tbsp, 3/4 tsp), else cups, then whole
/// tablespoons, then teaspoons. Under 1/8 teaspoon is a pinch.
List<(String, double)> measures(double tsp, {bool cups = true}) {
  if (tsp < 1 / 8 - _eps) return [('pinch', 0)];
  if (cups && tsp >= 12 - _eps && _on(tsp / 48, _cups)) return [('cup', tsp / 48)];
  final tb = tsp / 3;
  // past 4 tbsp a cup measure is fewer scoops
  if (tsp >= 3 - _eps && _on(tb, [0, 0.5]) && (tb <= 4 + _eps || !cups)) return [('tbsp', tb)];
  if (tsp < 3 - _eps) return [('tsp', tsp)];
  if (!cups || tsp < 12 - _eps) return _spoons(tsp);
  // A cup measure and spoons for the rest (under 1/4 cup): the fewest parts,
  // whole tablespoons over teaspoons, so 3/8 cup is 1/4 cup + 2 tbsp.
  final n = (tsp / 48 + _eps).floor();
  List<(String, double)>? best;
  (int, bool, double)? bestScore;
  for (final c in {for (final w in [n - 1, n]) for (final f in _cups) if (w + f > 0) w + f}) {
    final rest = tsp - c * 48;
    if (rest + _eps < 0 || rest + _eps >= 12) continue;
    final parts = [('cup', c), ..._spoons(rest)];
    final score = (parts.length, parts.any((p) => p.$1 == 'tsp'), -c);
    if (bestScore == null || _less(score, bestScore)) (best, bestScore) = (parts, score);
  }
  return best!;
}

bool _less((int, bool, double) a, (int, bool, double) b) =>
    a.$1 != b.$1 ? a.$1 < b.$1 : (a.$2 != b.$2 ? !a.$2 : a.$3 < b.$3);

/// "½" for a half, else the number: ×½, ×2.
String factorLabel(num factor) => factor == 0.5 ? '½' : pretty(factor.toDouble());

double _parse(String s) {
  s = s.trim();
  final mixed = RegExp(r'^(\d+)\s+(\d+)/(\d+)$').firstMatch(s);
  if (mixed != null) return int.parse(mixed[1]!) + int.parse(mixed[2]!) / int.parse(mixed[3]!);
  final frac = RegExp(r'^(\d+)/(\d+)$').firstMatch(s);
  if (frac != null) return int.parse(frac[1]!) / int.parse(frac[2]!);
  return double.parse(s.replaceAll(',', '.'));
}

/// One amount in a line: its value (and a range's top), and what it counts.
class Amount {
  const Amount(this.value,
      {this.upTo, this.dash = '-', this.noun, this.wasOne = false, this.word, this.prefix = '', this.adjective});
  final double value;
  final double? upTo;
  final String dash; // as the recipe wrote the range: "2-3", "2–3"
  final Noun? noun;

  /// The noun was written in its "one" form.
  final bool wasOne;

  /// Written as a word ("חצי", "a"); empty when not written at all ("כף חרדל").
  final String? word;
  final String prefix; // a joined Hebrew ו / מ / כ
  final String? adjective; // one before the noun: "2 large eggs", "1 одноразовый стакан"

  Amount plusHalf() =>
      Amount(value + 0.5, upTo: upTo, dash: dash, noun: noun, prefix: prefix, adjective: adjective);

  /// Whether the noun goes from its "one" form to another at [factor].
  bool turns(double factor) => wasOne && noun!.formFor((upTo ?? value) * factor) != noun!.forms[0];

  /// The spoons and cups to write instead of this unit, or null to keep it.
  List<(String, double)>? measured(double factor) {
    final kind = upTo == null && adjective == null ? _volume[noun?.forms.first] : null;
    if (kind == null) return null;
    final out = measures(value * factor * _tsp[kind]!, cups: noun!.lang != _ru);
    return out.length == 1 && out.first.$1 == kind ? null : out;
  }

  String render(double factor, {bool convert = true}) {
    final out = convert ? measured(factor) : null;
    if (out != null) {
      final lang = noun!.lang, form = noun!.forms.first;
      final short = (lang == _en && ['tbsp', 'tbs', 'tsp'].contains(form)) || (lang == _ru && !form.contains(' '));
      final write = _write[(lang, short)]!;
      final words = [
        for (final (k, n) in out) k == 'pinch' ? write['pinch']! : '${pretty(n)} ${_forms[write[k]]!.$1.formFor(n)}',
      ];
      return (prefix.isEmpty ? '' : '$prefix-') + words.join(_and[lang]!);
    }
    final v = value * factor, top = upTo == null ? null : upTo! * factor;
    final form = noun?.formFor(top ?? v);
    // ×2 of "חצי שקית" is "שקית", as a cook would write it
    if (word != null && noun?.lang == _he && v == 1) return '$prefix$form';
    final number = top == null ? pretty(v) : '${pretty(v)}$dash${pretty(top)}';
    final joined = prefix.isEmpty ? '' : '$prefix-'; // ו-2 כוסות
    if (form == null) return '$joined$number';
    final adj = adjective == null
        ? ''
        : '${noun!.lang == _ru && turns(factor) ? _ruPlural(adjective!) : adjective} ';
    return '$joined$number $adj$form';
  }
}

String _ruPlural(String adj) {
  final stem = adj.substring(0, adj.length - 2);
  final soft = RegExp(r'(ий|яя|ее)$').hasMatch(adj) || RegExp(r'[кгхжшщч]$').hasMatch(stem);
  return '$stem${soft ? 'их' : 'ых'}';
}

/// A line as text and [Amount]s.
class ParsedIngredient {
  const ParsedIngredient._(this.source, this.parts);
  final String source;

  /// Strings and [Amount]s, in order.
  final List<Object> parts;

  Iterable<Amount> get amounts => parts.whereType<Amount>();

  String scaled(num factor) {
    if (factor == 1) return source;
    if (amounts.isEmpty) {
      if (_toTaste.hasMatch(source) || source.trimRight().endsWith(':')) return source; // "לציר:" is a heading
      // nothing to multiply: a visible ×N beats being silently wrong
      final head = _section.firstMatch(source)?[0] ?? '';
      return '$head×${factorLabel(factor)} ${source.substring(head.length)}';
    }
    final out = StringBuffer();
    Object? before;
    for (final (i, p) in parts.indexed) {
      if (p is Amount) {
        final after = i + 1 < parts.length ? parts[i + 1] : null;
        // "כוס חד-פעמית", "כף גדושה": that cup or spoon, not a measure to convert
        final fixed = after is String && _heAdjective.hasMatch(after);
        out.write(p.render(factor.toDouble(), convert: !fixed));
      } else {
        var text = p as String;
        final m = _heAdjective.firstMatch(text);
        if (m != null && before is Amount && before.noun?.lang == _he && before.turns(factor.toDouble())) {
          text = '${m[1]}${_hePlural[m[2]]}${text.substring(m[0]!.length)}';
        }
        out.write(text);
      }
      before = p;
    }
    return out.toString();
  }
}

ParsedIngredient parseIngredient(String text) {
  final clean = _normalise(text);
  bool notAmount(RegExpMatch m) {
    final after = clean.substring(m.end);
    return _notAmount.hasMatch(after) || (_cm.hasMatch(after) && _sizeWord.hasMatch(clean.substring(0, m.start)));
  }

  final tokens = _token.allMatches(clean).toList();
  final parts = <Object>[];
  var at = 0;

  // Adds [a], the text before it, and a "וחצי" after it.
  void add(int start, int end, Amount a) {
    if (start > at) parts.add(clean.substring(at, start));
    final half = _andHalf.firstMatch(clean.substring(end));
    parts.add(half == null ? a : a.plusHalf());
    at = end + (half?[0]!.length ?? 0);
  }

  // "כפית מלח גדושה 1", "כוס קשיו 1/4": a number with no unit after it is the
  // amount of a unit before it, so no unit on this line is "one" by itself.
  var loneNumber = false;
  for (var i = 0; i < tokens.length; i++) {
    final m = tokens[i], next = i + 1 < tokens.length ? tokens[i + 1] : null;
    if (m.namedGroup('num') == null || notAmount(m)) continue;
    final between = next == null ? '' : clean.substring(m.end, next.start);
    if (next?.namedGroup('noun') == null || (!_gap.hasMatch(between) && !_ruAdj.hasMatch(between))) {
      loneNumber = true;
    }
  }

  for (var i = 0; i < tokens.length; i++) {
    final m = tokens[i];
    if (m.start < at) continue;
    final next = i + 1 < tokens.length ? tokens[i + 1] : null;
    final nextNoun = next?.namedGroup('noun');
    final between = next == null ? '' : clean.substring(m.end, next.start);
    final (Noun, bool)? noun = nextNoun == null ? null : _formOf(nextNoun);
    final gap = noun == null ? null : _gap.firstMatch(between);
    final paired = noun != null && gap != null;
    final ruAdj = noun != null && noun.$1.lang == _ru ? _ruAdj.firstMatch(between) : null;

    final num = m.namedGroup('num'), heWord = m.namedGroup('he'), enWord = m.namedGroup('en');
    final pol = m.namedGroup('pol'), alone = m.namedGroup('noun');
    if (num != null) {
      if (notAmount(m)) continue; // a size, left as written
      final dash = RegExp(r'\s*[-–]\s*').firstMatch(num);
      final value = _parse(dash == null ? num : num.substring(0, dash.start));
      final top = dash == null ? null : _parse(num.substring(dash.end));
      final d = dash?[0] ?? '-';
      if (paired || ruAdj != null) {
        add(m.start, next!.end,
            Amount(value, upTo: top, dash: d, noun: noun!.$1, wasOne: noun.$2, adjective: ruAdj?[1] ?? gap?[1]));
        i++;
      } else {
        add(m.start, m.end, Amount(value, upTo: top, dash: d));
      }
    } else if ((heWord != null || enWord != null) && paired && (heWord != null) == (noun.$1.lang == _he)) {
      final value = heWord != null ? _heWords[heWord]! : _enWords[enWord!.toLowerCase()]!;
      add(m.start, next!.end,
          Amount(value, noun: noun.$1, wasOne: noun.$2, word: heWord ?? enWord, prefix: m.namedGroup('pre') ?? ''));
      i++;
    } else if (pol != null) {
      add(m.start, m.end, Amount(0.5, noun: _formOf(pol).$1, word: 'пол'));
    } else if (alone != null && _one.hasMatch(clean.substring(m.end))) {
      add(m.start, m.end, Amount(1, noun: _formOf(alone).$1, wasOne: true, word: '')); // "תפוח אחד"
      at += _one.firstMatch(clean.substring(m.end))![0]!.length;
    } else if (alone != null &&
        !loneNumber &&
        !_per.hasMatch(clean.substring(0, m.start)) &&
        _formOf(alone).$1.alone &&
        _formOf(alone).$2) {
      add(m.start, m.end, Amount(1, noun: _formOf(alone).$1, wasOne: true, word: '')); // "כף חרדל"
    }
  }
  if (at < clean.length) parts.add(clean.substring(at));
  return ParsedIngredient._(text, parts);
}

/// The line with every amount multiplied by [factor]; units follow their new number.
String scaleIngredient(String text, num factor) => parseIngredient(text).scaled(factor);
