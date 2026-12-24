import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/api.dart';
import 'package:recipe_book/ui/recipe_comments.dart';

void main() {
  test('suggestions: a friend\'s from their copy too, newest first, no comments', () {
    final d = Comments({
      'comments': [
        {'id': 1, 'body': 'a', 'kind': 'suggestion'},
        {'id': 2, 'body': 'b'}, // an older server sends no kind
      ],
      'threads': [
        {
          'copyId': 'c',
          'comments': [
            {'id': 3, 'body': 'c', 'kind': 'suggestion'},
            {'id': 4, 'body': 'd', 'kind': 'comment'},
          ],
        },
      ],
    });
    expect([for (final c in suggestionsOf(d)) c.id], [3, 1]);
  });
}
