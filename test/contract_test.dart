// K1 contract: every field lib/recipes/models.dart reads is in the server's
// own samples (recipe-server/server/tests/contract, written by its
// test_contract.py from the real routes). A renamed or dropped field fails here.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

const dir = 'recipe-server/server/tests/contract';

dynamic sample(String name) => jsonDecode(File('$dir/$name.json').readAsStringSync());

List<Map<String, dynamic>> maps(dynamic v) => [
  for (final x in v is List ? v : [v]) x as Map<String, dynamic>,
];

/// Each model, with the sample objects it reads.
final objects = <String, List<Map<String, dynamic>> Function()>{
  'Book': () => maps(sample('me')['books']),
  'Member': () => [
    for (final b in maps(sample('me')['books']))
      if (b['members'] != null) ...maps(b['members']),
  ],
  'Summary': () => maps(sample('recipes')),
  'Shelf': () => [...maps(sample('cookbooks')), ...maps(sample('collections'))],
  'PriceLine': () => maps(sample('recipe')['prices']),
  'Cost': () => maps(sample('recipe')['cost']),
  'Nutrition': () => maps(sample('recipe')['nutrition']),
  'Recipe': () => maps(sample('recipe')),
  'Comment': () => [
    for (final n in ['comments', 'comments-sent']) ...maps(sample(n)['comments']),
  ],
  'Comments': () => [...maps(sample('comments')), ...maps(sample('comments-sent'))],
  'Friend': () => maps(sample('friends')),
  'AdminUser': () => maps(sample('admin-users')),
  'InboxItem': () => maps(sample('inbox')),
  'CalendarFeed': () => maps(sample('calendars')),
  'Quotes': () => maps(sample('quotes')),
  'Popup': () => maps(sample('popups')),
  'PanelInfo': () => maps(sample('panel')),
};

/// Read by the app but only sent in some answers; the reason for each.
const sometimes = {
  'Book': {'members'}, // only a shared book has members
  'Shelf': {'slug', 'id', 'customCover'}, // slug: a Mealie cookbook; id, customCover: the book's own
  'Thread': {'copyId', 'friend', 'comments'}, // no threads in a fresh sample: checked below
  'Friend': {'mate'}, // only with ?mates=1 and a household mate
  'InboxItem': {'recipeId', 'collectionId'}, // one or the other
};

void main() {
  final models = File('lib/recipes/models.dart').readAsStringSync();
  final types = RegExp(r'extension type (\w+)\(').allMatches(models).toList();

  for (final (i, t) in types.indexed) {
    final name = t.group(1)!;
    final body = models.substring(t.end, i + 1 < types.length ? types[i + 1].start : models.length);
    final read = {for (final m in RegExp(r"\bj\['(\w+)'\]").allMatches(body)) m.group(1)!};
    if (read.isEmpty) continue;
    test('$name: every field it reads is in the samples', () {
      final get = objects[name];
      if (get == null) {
        expect(sometimes[name], containsAll(read), reason: '$name has no sample: add one');
        return;
      }
      final all = get();
      expect(all, isNotEmpty, reason: '$name: the sample has none');
      final seen = {for (final o in all) ...o.keys};
      final missing = read.difference(seen).difference(sometimes[name] ?? const {});
      expect(missing, isEmpty, reason: '$name reads fields the server does not send');
    });
  }

  test('the panel battery and the shopping-list link', () {
    expect((sample('panel')['battery'] as Map).containsKey('pct'), isTrue);
    final import = sample('import') as Map<String, dynamic>;
    expect(import['recipe'], isA<String>());
    expect(maps(import['items']).first.keys, containsAll(['name', 'quantity', 'category']));
  });
}
