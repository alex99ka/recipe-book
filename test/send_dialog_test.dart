import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/api.dart';
import 'package:recipe_book/ui/send_dialog.dart';

void main() {
  testWidgets('sends one copy to each friend ticked, says who failed', (t) async {
    final friends = [
      Friend({'uid': 'a', 'name': 'דנה'}),
      Friend({'uid': 'b', 'name': 'יוסי'}),
      Friend({'uid': 'c', 'name': 'רוני'}),
    ];
    final sentTo = <String>[];
    bool? result;
    await t.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) => TextButton(
            onPressed: () async => result = await sendToFriend(context,
                title: 'שקשוקה',
                load: () async => friends,
                send: (uid, note) async {
                  if (uid == 'c') throw Exception('down');
                  sentTo.add('$uid:$note');
                }),
            child: const Text('go'),
          ),
        ),
      ),
    ));
    await t.tap(find.text('go'));
    await t.pumpAndSettle();
    final send = find.widgetWithText(FilledButton, 'שליחה');
    expect(t.widget<FilledButton>(send).onPressed, isNull); // nobody ticked yet
    await t.tap(find.text('דנה'));
    await t.pump();
    await t.tap(find.text('רוני'));
    await t.pump();
    await t.tap(find.text('יוסי'));
    await t.pump();
    await t.tap(find.text('יוסי')); // untick
    await t.pump();
    await t.enterText(find.byType(TextField), 'נסו');
    await t.pump();
    await t.tap(send);
    await t.pumpAndSettle();
    expect(sentTo, ['a:נסו']);
    expect(result, isTrue);
    expect(find.textContaining('רוני'), findsOneWidget); // the failure names who missed it
  });
}
