import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/api.dart';
import 'package:recipe_book/ui/popup_dialog.dart';

void main() {
  testWidgets('pop-ups show one after another, each closed by its X', (t) async {
    late BuildContext context;
    await t.pumpWidget(MaterialApp(home: Builder(builder: (c) {
      context = c;
      return const Scaffold();
    })));
    var done = false;
    showPopups(context, [
      Popup({'id': 1, 'title': 'С Новым годом!', 'body': 'Счастья!\nשנה טובה!', 'image': '/api/v1/popups/1/image?v=a'}),
      Popup({'id': 2, 'title': '', 'body': 'השרת למטה מחר'}),
    ]).then((_) => done = true);
    await t.pumpAndSettle();
    expect(find.text('С Новым годом!'), findsOneWidget);
    expect((t.widget<Image>(find.byType(Image)).image as NetworkImage).url, endsWith('/api/v1/popups/1/image?v=a'));
    expect(find.text('השרת למטה מחר'), findsNothing);
    await t.tap(find.byIcon(Icons.close));
    await t.pumpAndSettle();
    expect(find.text('С Новым годом!'), findsNothing);
    expect(find.text('השרת למטה מחר'), findsOneWidget);
    expect(done, isFalse);
    await t.tap(find.byIcon(Icons.close));
    await t.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(done, isTrue);
  });

  test('direction follows the text', () {
    expect(textDirectionOf('🎄 Счастья'), TextDirection.ltr);
    expect(textDirectionOf('2027 שנה טובה'), TextDirection.rtl);
  });
}
