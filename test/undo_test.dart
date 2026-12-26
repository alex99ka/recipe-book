import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:recipe_book/core/errors.dart';
import 'package:recipe_book/core/notifications.dart';
import 'package:recipe_book/core/remote_config.dart';
import 'package:recipe_book/core/server.dart';
import 'package:recipe_book/core/undo.dart';
import 'package:recipe_book/recipes/api.dart';
import 'package:recipe_book/ui/undo_buttons.dart';

void main() {
  final undo = AppUndo.instance;
  final log = <String>[];
  var ids = 0;

  /// "PUT /plan {body} @book", with an answer shaped like the server's.
  Future<dynamic> answer(http.BaseRequest req) async {
    final path = '${req.url}'.split('/api/v1').last;
    final body = req is http.Request ? req.body : '(file)';
    log.add('${req.method} $path${body.isEmpty ? '' : ' $body'}${req.headers['X-Book'] == null ? '' : ' @${req.headers['X-Book']}'}');
    if (req.method == 'GET' || path.startsWith('/undo/')) return null;
    if (path == '/me/notify') return <String, dynamic>{'inbox': false};
    return <String, dynamic>{
      'id': path.startsWith('/recipes') && !path.endsWith('comments') ? 'new' : 7,
      'url': 'u',
      'index': 2,
      'quotes': ['a', 'b', 'c'],
      'state': 'mine',
      'inbox': false,
      'undo': ++ids,
    };
  }

  setUp(() {
    undo.clear();
    log.clear();
    ids = 0;
    serverHeaders.clear();
    fakeServer = answer;
    RemoteConfig.instance.me = {'displayName': 'old', 'avatar': null};
  });
  tearDown(() => fakeServer = null);

  final day = DateTime.utc(2027, 1, 1);
  final popup = Popup({'id': 7, 'title': 't', 'body': 'b', 'apps': ['recipe'], 'start': '2027-01-01', 'end': '2027-01-02'});
  final panel = PanelInfo({'state': 'mine', 'font': 'Alef', 'scale': 'm', 'display': {'layout': 'columns', 'x': 'y'}});
  String popupBody(String title) => jsonEncode(
      {'title': title, 'body': 'b', 'apps': ['recipe'], 'start': '2027-01-01', 'end': '2027-01-02'});

  // Every change: (the call, what undo sends, what redo sends).
  final changes = <String, (Future<void> Function(), String, String)>{
    // new: deleted, then the same one put back
    'recipe': (() => Api.createRecipe(url: 'x'), 'DELETE /recipes/new', 'POST /undo/2'),
    'upload': (() => Api.uploadRecipe(([1], 'a.jpg'), null, []), 'DELETE /recipes/new', 'POST /undo/2'),
    'copy': (() => Api.copyTo('r', 'b'), 'DELETE /recipes/new', 'POST /undo/2'),
    'cookbook': (() => Api.createCollection('w'), 'DELETE /collections/7', 'POST /undo/2'),
    'file': (() => Api.fileRecipe(3, 'r', true), 'DELETE /collections/3/recipes/r', 'POST /undo/2'),
    'comment': (() => Api.addComment('r', 'c'), 'DELETE /comments/7', 'POST /undo/2'),
    'popup': (() => Api.addPopup('t', 'b', {'todo'}, day, day), 'DELETE /popups/7', 'POST /undo/2'),
    'calendar': (() => Api.addCalendar('u', 'n'), 'DELETE /calendars/2', 'POST /undo/2'),
    'quote': (() => Api.addQuote('c'), 'DELETE /quotes/2', 'POST /undo/2'),
    // gone or replaced: put back, then done again
    'delete recipe': (() => Api.deleteRecipe('r'), 'POST /undo/1', 'DELETE /recipes/r'),
    'photo': (() => Api.setPhoto('r', ([1], 'a.jpg')), 'POST /undo/1', 'PUT /recipes/r/photo (file)'),
    'prices': (() => Api.setPrices('r', []), 'POST /undo/1', 'PUT /recipes/r/prices []'),
    'delete cookbook': (() => Api.deleteCollection(3), 'POST /undo/1', 'DELETE /collections/3'),
    'cover': (() => Api.setCollectionCover(3, ([1], 'a.jpg')), 'POST /undo/1', 'PUT /collections/3/cover (file)'),
    'no cover': (() => Api.resetCollectionCover(3), 'POST /undo/1', 'DELETE /collections/3/cover'),
    'unfile': (() => Api.fileRecipe(3, 'r', false), 'POST /undo/1', 'DELETE /collections/3/recipes/r'),
    'delete comment': (() => Api.deleteComment(5), 'POST /undo/1', 'DELETE /comments/5'),
    'delete popup': (() => Api.deletePopup(5), 'POST /undo/1', 'DELETE /popups/5'),
    'inbox': (() => Api.settle(5, keep: false), 'POST /undo/1', 'POST /inbox/5/discard'),
    'delete calendar': (() => Api.deleteCalendar(1), 'POST /undo/1', 'DELETE /calendars/1'),
    'delete quote': (() => Api.deleteQuote(1), 'POST /undo/1', 'DELETE /quotes/1'),
    // a value: the old one, then the new one
    'rating': (() => Api.setRating('r', 4, was: null), 'PUT /recipes/r/rating {"stars":null}', 'PUT /recipes/r/rating {"stars":4.0}'),
    'edit': (() => Api.updateRecipe('r', {'name': 'n'}, was: {'name': 'o'}), 'PATCH /recipes/r {"name":"o"}', 'PATCH /recipes/r {"name":"n"}'),
    'rename cookbook': (() => Api.renameCollection(3, 'n', was: 'o'), 'PATCH /collections/3 {"title":"o"}', 'PATCH /collections/3 {"title":"n"}'),
    'alias': (() => Api.setAlias('f', 'n', was: ''), 'PUT /friends/f/alias {"alias":""}', 'PUT /friends/f/alias {"alias":"n"}'),
    'my name': (() => Api.setDisplayName('n'), 'PATCH /me {"displayName":"old"}', 'PATCH /me {"displayName":"n"}'),
    'avatar': (() => Api.setAvatar(3), 'PATCH /me {"avatar":-1}', 'PATCH /me {"avatar":3}'),
    'block': (() => Api.setBlocked('u', true), 'PUT /admin/users/u/blocked {"blocked":false}', 'PUT /admin/users/u/blocked {"blocked":true}'),
    'notify': (() => setNotificationPref('inbox', false), 'PATCH /me/notify {"inbox":true}', 'PATCH /me/notify {"inbox":false}'),
    'edit popup': (() => Api.editPopup(popup, 'n', 'b', {'recipe'}, day, DateTime.utc(2027, 1, 2)), 'PATCH /popups/7 ${popupBody('t')}', 'PATCH /popups/7 ${popupBody('n')}'),
    'rename calendar': (() => Api.renameCalendar(1, 'n', was: 'o'), 'PATCH /calendars/1 {"name":"o"}', 'PATCH /calendars/1 {"name":"n"}'),
    'edit quote': (() => Api.editQuote(1, 'n', was: 'o'), 'PATCH /quotes/1 {"text":"o"}', 'PATCH /quotes/1 {"text":"n"}'),
    'panel': (() => Api.setPanelStyle(panel, display: {'layout': 'stacked'}), 'PATCH /panel {"display":{"layout":"columns"}}', 'PATCH /panel {"display":{"layout":"stacked"}}'),
    'plan': (() => Api.plan('r', true, was: null), 'DELETE /recipes/r/plan', 'PUT /recipes/r/plan'),
    'made it': (() => Api.plan('r', false, was: day), 'PUT /recipes/r/plan?at=2027-01-01T00%3A00%3A00.000Z', 'DELETE /recipes/r/plan'),
    'shopping': (() => Api.shoppingList('r', [], planned: null), 'DELETE /recipes/r/plan', 'PUT /recipes/r/plan'),
    'on screen': (() => Api.showOnScreen('r', 1, planned: day), 'PUT /recipes/r/plan?at=2027-01-01T00%3A00%3A00.000Z', 'DELETE /recipes/r/plan'),
  };

  for (final MapEntry(key: name, value: (act, undone, redone)) in changes.entries) {
    test('$name: undo and redo, twice, in the book it was done in', () async {
      serverHeaders['X-Book'] = 'mine';
      await act();
      serverHeaders['X-Book'] = 'other'; // another book was opened since
      final book = name == 'notify' ? 'other' : 'mine'; // a setting of the account, not of a book
      expect(undo.last, isNotNull);
      for (final again in [false, true]) {
        log.clear();
        await undo.undo();
        // The server gives every delete its own id: the second round has newer ones.
        if (!again || !undone.contains('/undo/')) expect(log.first, '$undone @$book');
        if (again && undone.contains('/undo/')) expect(log.first, matches(r'^POST /undo/2 '));
        expect(undo.last, isNull);
        expect(undo.next, isNotNull);
        log.clear();
        await undo.redo();
        if (!again || !redone.contains('/undo/')) expect(log.first, '$redone @$book');
        if (again && redone.contains('/undo/')) expect(log.first, matches(r'^POST /undo/3 '));
        expect(undo.last, isNotNull);
        expect(undo.next, isNull);
      }
    });
  }

  test('nothing to undo when showing or shopping changes no list', () async {
    await Api.shoppingList('r', [], planned: day);
    await Api.showOnScreen('r', 1, planned: null);
    expect(undo.last, isNull);
  });

  test('a group is one step, and goes on from where a lost connection stopped it', () async {
    await undo.group('both', () async {
      await Future.wait([Api.deleteComment(1), Api.deleteComment(2)]);
    });
    log.clear();
    var fail = true;
    fakeServer = (req) async {
      if (log.length == 1 && fail) throw Errors.noConnection;
      return answer(req);
    };
    Object? said;
    undo.fail = (e, _) => said = e;
    await undo.undo();
    expect(log, ['POST /undo/2']);
    expect(said, Errors.noConnection);
    fail = false;
    await undo.undo(); // still there to try again
    expect(log, ['POST /undo/2', 'POST /undo/1']);
    expect(undo.last, isNull);
  });

  test('a refusal drops the step; a new change clears redo; 50 are kept', () async {
    await Api.deleteComment(1);
    fakeServer = (_) async => throw const ServerException(404, '');
    await undo.undo();
    expect((undo.last, undo.next), (null, null));
    fakeServer = answer;
    for (var i = 0; i < 60; i++) {
      await Api.deleteComment(i);
    }
    await undo.undo();
    expect(undo.next, isNotNull);
    await Api.deleteComment(99);
    expect(undo.next, isNull);
    var n = 0;
    while (undo.last != null) {
      await undo.undo();
      n++;
    }
    expect(n, 50);
  });

  testWidgets('buttons and keys; a text field keeps its own Ctrl+Z', (t) async {
    HardwareKeyboard.instance.addHandler(undo.onKey);
    addTearDown(() => HardwareKeyboard.instance.removeHandler(undo.onKey));
    await t.pumpWidget(const MaterialApp(home: Scaffold(body: Column(children: [UndoButtons(), TextField()]))));
    IconButton button(IconData i) => t.widget(find.widgetWithIcon(IconButton, i));
    expect(button(Icons.undo).onPressed, isNull);
    await Api.deleteComment(1);
    await t.pump();
    expect(button(Icons.undo).onPressed, isNotNull);
    Future<void> key(LogicalKeyboardKey k) async {
      await t.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
      await t.sendKeyEvent(k);
      await t.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
      await t.pump();
    }

    await key(LogicalKeyboardKey.keyZ);
    expect(undo.next, isNotNull);
    await key(LogicalKeyboardKey.keyY);
    expect(undo.next, isNull);
    await t.tap(find.byType(TextField));
    await t.pump();
    await key(LogicalKeyboardKey.keyZ);
    expect(undo.last, isNotNull);
  });

  testWidgets('the delete message takes back its own delete', (t) async {
    final key = GlobalKey<ScaffoldMessengerState>();
    await t.pumpWidget(MaterialApp(scaffoldMessengerKey: key, home: const Scaffold()));
    await Api.deleteComment(1);
    sayDeleted(key.currentState!, 'נמחק');
    await t.pumpAndSettle();
    await t.tap(find.text('ביטול'));
    await t.pumpAndSettle();
    expect(log.last, 'POST /undo/1');
  });
}
