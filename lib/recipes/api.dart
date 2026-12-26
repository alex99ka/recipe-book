import 'dart:typed_data';

import 'package:shared_preferences/shared_preferences.dart';

import '../config.dart';
import '../core/i18n.dart';
import '../core/remote_config.dart';
import '../core/server.dart';
import '../core/undo.dart';
import 'models.dart';
import 'offline.dart';

export 'models.dart';

/// HTTP operations for the recipe server's /api/v1 endpoints.
String _q(String s) => Uri.encodeComponent(s);

abstract final class Api {
  // ---- undo: every change below records how to take it back ----

  static void _record(String label, Future<void> Function() undo, Future<void> Function() redo) {
    final headers = {...serverHeaders}; // the book it was done in
    AppUndo.instance.record(
        UndoStep(label, () => withHeaders(headers, undo), () => withHeaders(headers, redo)));
  }

  static int? _undoId(dynamic answer) => answer is Map ? answer['undo'] as int? : null;
  static Future<void> _putBack(int? id) => server('POST', '/undo/$id');

  /// A delete or a replacement: the server keeps what was there.
  static Future<dynamic> _taken(String label, Future<dynamic> Function() write) async {
    final answer = await write();
    var id = _undoId(answer);
    if (id != null) _record(label, () => _putBack(id), () async => id = _undoId(await write()));
    return answer;
  }

  /// Something new: undone by deleting it, redone by putting the same one back.
  static void _made(String label, Future<dynamic> Function() delete) {
    int? id;
    _record(label, () async => id = _undoId(await delete()), () => _putBack(id));
  }

  /// A value: undone by writing the old one.
  static Future<void> _set<V>(String label, V now, V was, Future<dynamic> Function(V) write) async {
    await write(now);
    _record(label, () => write(was), () => write(now));
  }

  // ---- the chosen book (a member of several households switches in Settings) ----

  static const _bookKey = 'recipes.book';

  /// Before the first call: the book chosen on this device, if any.
  static Future<void> loadBook() async {
    final key = (await SharedPreferences.getInstance()).getString(_bookKey);
    if (key != null && key.isNotEmpty) serverHeaders['X-Book'] = key;
  }

  static Future<void> setBook(String key) async {
    await (await SharedPreferences.getInstance()).setString(_bookKey, key);
    serverHeaders['X-Book'] = key;
    await RemoteConfig.instance.checkAccess(null); // /me again: the open book
  }

  static List<Book> get books => [
        for (final b in RemoteConfig.instance.me?['books'] as List? ?? const [])
          Book(b as Map<String, dynamic>)
      ];
  static String? get book => RemoteConfig.instance.me?['book'] as String?;

  /// The open book, as /me last said.
  static Book? get openBook => books.where((b) => b.key == book).firstOrNull;
  static String get uid => RemoteConfig.instance.me?['uid'] as String? ?? '';
  static int? get avatar => RemoteConfig.instance.me?['avatar'] as int?;

  /// [avatar] -1 goes back to the default.
  static Future<void> setAvatar(int avatar) =>
      _set(t('החלפת דמות'), avatar, Api.avatar ?? -1, (v) => _patchMe({'avatar': v}));

  static Future<void> _patchMe(Map<String, Object> patch) async =>
      RemoteConfig.instance.me = await server('PATCH', '/me', patch) as Map<String, dynamic>;

  // ---- shared books ----

  /// A new shared book with just me in it; opens it.
  static Future<void> createSharedBook(String title) async => setBook(
    (await server('POST', '/books', {'title': title}) as Map)['key'] as String,
  );

  static Future<void> renameBook(String key, String title, {required String was}) =>
      _set(t('שינוי שם'), title, was, (v) async {
        await server('PATCH', '/books/${_q(key)}', {'title': v});
        await RemoteConfig.instance.checkAccess(null);
      });

  static Future<void> addMember(String key, String uid) async {
    await server('POST', '/books/${_q(key)}/members', {'uid': uid});
    await RemoteConfig.instance.checkAccess(null);
  }

  /// Leaves a shared book and goes back to the first one.
  static Future<void> leaveBook(String key) async {
    await server('DELETE', '/books/${_q(key)}/members/me');
    await setBook(books.first.key);
  }

  /// A copy of a recipe in another of my books (a shared one, or back).
  static Future<void> copyTo(String id, String book) async {
    final copy = (await server('POST', '/recipes/${_q(id)}/copy', {'book': book}) as Map)['id'] as String;
    _made(t('העתקת מתכון'), () => _deleteRecipe(copy));
  }

  /// Waiting inbox items, from the last /me.
  static int get inboxCount => RemoteConfig.instance.me?['inbox'] as int? ?? 0;

  /// Images and covers come as signed paths under the server (`/api/v1/...`).
  static String? imageUrl(String? path) =>
      path == null ? null : Uri.parse(AppConfig.serverUrl).resolve(path).toString();

  // ---- the app's language ----

  /// Tags, categories and book names in the app's language, by the original.
  /// The originals stay what is filtered by and edited; only the screen shows these.
  static Map<String, String> labels = {};

  static String label(String original) => labels[original] ?? original;

  static Future<void> loadLabels() async {
    try {
      labels = {
        for (final e in (await cached('labels', () => server('GET', '/labels')) as Map).entries)
          '${e.key}': '${e.value}'
      };
    } catch (_) {} // the originals will do
  }

  /// This version's release notes in the app's language; the Hebrew when that fails.
  static Future<String> releaseNotes() async {
    final notes = AppConfig.releaseNotes;
    if (notes.isEmpty || serverHeaders['X-Lang'] == null) return notes;
    try {
      final j = await server('POST', '/translate', {'texts': [notes]}) as Map;
      return '${j[notes] ?? notes}';
    } catch (_) {
      return notes;
    }
  }

  // ---- names ----

  /// The name friends see; '' goes back to the Google name.
  static Future<void> setDisplayName(String name) =>
      _set(t('שינוי שם'), name, displayName, (v) => _patchMe({'displayName': v}));

  static String get displayName => RemoteConfig.instance.me?['displayName'] as String? ?? '';

  /// A name for a friend only I see; '' takes it away.
  static Future<void> setAlias(String uid, String alias, {required String was}) =>
      _set(t('שינוי כינוי'), alias, was, (v) => server('PUT', '/friends/${_q(uid)}/alias', {'alias': v}));

  // ---- reading ----

  static Future<List<Summary>> recipes(
      {String q = '', String? cookbook, int? collection, String? tag}) async {
    final query = {
      if (q.isNotEmpty) 'q': q,
      'tag': ?tag,
      'cookbook': ?cookbook,
      'collection': ?collection?.toString(),
    };
    final path = Uri(path: '/recipes', queryParameters: query.isEmpty ? null : query).toString();
    // The full list is what the home screen shows: kept for the kitchen offline.
    final list = (query.isEmpty
        ? await cached('recipes', () => server('GET', path))
        : await server('GET', path)) as List;
    return [for (final r in list) Summary(r as Map<String, dynamic>)];
  }

  /// The book's tags and categories, together and sorted, for picking one.
  static Future<List<String>> tags() async {
    final j = await server('GET', '/tags') as Map;
    final tags = (j['tags'] as List? ?? const []).map((value) => '$value');
    final categories = (j['categories'] as List? ?? const []).map((value) => '$value');
    return {...tags, ...categories}.toList()..sort();
  }

  static Future<List<Shelf>> cookbooks() async =>
      [for (final c in await cached('cookbooks', () => server('GET', '/cookbooks')) as List) Shelf(c as Map<String, dynamic>)];

  static Future<List<Shelf>> collections() async =>
      [for (final c in await cached('collections', () => server('GET', '/collections')) as List) Shelf(c as Map<String, dynamic>)];

  static Future<Recipe> recipe(String id) async =>
      Recipe(await cached('recipe.$id', () => server('GET', '/recipes/${_q(id)}'), recipe: true)
          as Map<String, dynamic>);

  /// The recipe in [lang], uncached (the export's language); `translating` while the server makes it.
  static Future<Recipe> recipeIn(String id, String lang) async =>
      Recipe(await serverIn(lang, '/recipes/${_q(id)}') as Map<String, dynamic>);

  static Future<Comments> comments(String id) async =>
      Comments(await server('GET', '/recipes/${_q(id)}/comments') as Map<String, dynamic>);

  /// [mates]: the household too, as in the to-do app (same people in both).
  static Future<List<Friend>> friends({bool mates = false}) async => [
        for (final f in await server('GET', mates ? '/friends?mates=1' : '/friends') as List)
          Friend(f as Map<String, dynamic>)
      ];

  // ---- small writes from the recipe screen ----

  /// 0.5 to 5 in half steps, or null to clear.
  static Future<void> setRating(String id, double? stars, {required double? was}) =>
      _set(t('דירוג'), stars, was, (v) => server('PUT', '/recipes/${_q(id)}/rating', {'stars': v}));

  static Future<Shelf> createCollection(String title) async {
    final made = Shelf(await server('POST', '/collections', {'title': title}) as Map<String, dynamic>);
    _made(t('ספר חדש'), () => server('DELETE', '/collections/${made.id}'));
    return made;
  }

  /// Puts the recipe in the cookbook ([inIt]) or takes it out.
  static Future<void> fileRecipe(int collection, String id, bool inIt) async {
    final path = '/collections/$collection/recipes/${_q(id)}';
    if (!inIt) return _taken(t('הוצאה מספר'), () => server('DELETE', path));
    await server('PUT', path);
    _made(t('הוספה לספר'), () => server('DELETE', path));
  }

  /// A link to the to-do app's import screen with these lines (as shown, so
  /// doubled amounts stay doubled). [planned]: on this week's list already;
  /// the server puts it there.
  static Future<String> shoppingList(String id, List<String> lines, {required DateTime? planned}) async {
    final j = await server('POST', '/recipes/${_q(id)}/shopping-list', {'lines': lines}) as Map;
    if (planned == null) _recordPlan(id, true, null);
    return j['url'] as String;
  }

  /// Want to make it this week, or (false) made it. [was]: marked since when.
  static Future<void> plan(String id, bool on, {required DateTime? was}) async {
    await _plan(id, on);
    _recordPlan(id, on, was);
  }

  static Future<void> _plan(String id, bool on, [DateTime? since]) => server(on ? 'PUT' : 'DELETE',
      '/recipes/${_q(id)}/plan${since == null ? '' : '?at=${_q(since.toUtc().toIso8601String())}'}');

  static void _recordPlan(String id, bool on, DateTime? was) =>
      _record(t('רשימת השבוע'), () => _plan(id, was != null, was), () => _plan(id, on));

  /// On the kitchen screen at the next button press; 409 when this book has no
  /// screen linked. The server takes it off this week's list ([planned]).
  static Future<void> showOnScreen(String id, double scale, {required DateTime? planned}) async {
    await server('POST', '/recipes/${_q(id)}/show', {'scale': scale});
    if (planned != null) _recordPlan(id, false, planned);
  }

  /// A copy into the friend's book; the note opens a conversation in it.
  static Future<void> send(String id, String to, String note) =>
      server('POST', '/recipes/${_q(id)}/send', {'to': to, 'note': note});

  /// [thread]: a copy of this recipe, to answer in the conversation with that friend.
  static Future<void> addComment(String id, String body, {String? thread, String? kind}) async {
    final c = Comment(await server('POST', '/recipes/${_q(id)}/comments',
        {'body': body, 'thread': ?thread, 'kind': ?kind}) as Map<String, dynamic>);
    _made(c.isSuggestion ? t('הצעה') : t('תגובה'), () => server('DELETE', '/comments/${c.id}'));
  }

  static Future<void> deleteComment(int id) =>
      _taken(t('מחיקת תגובה'), () => server('DELETE', '/comments/$id'));

  // ---- adding and editing ----

  /// From a link (a recipe site or a cooking video) or pasted text. The
  /// Hebrew follows in the background. Returns the new recipe's id.
  static Future<String> createRecipe({String? url, String? text, List<int> collections = const []}) async =>
      _newRecipe(await server('POST', '/recipes', {'url': ?url, 'text': ?text, 'collections': collections}, slowCall));

  static String _newRecipe(dynamic answer) {
    final id = (answer as Map)['id'] as String;
    _made(t('מתכון חדש'), () => _deleteRecipe(id));
    return id;
  }

  /// From a photo or PDF of a recipe, with an optional photo of the dish.
  static Future<String> uploadRecipe((List<int>, String) source, (List<int>, String)? dish,
          List<int> collections) async =>
      _newRecipe(await serverUpload('POST', '/recipes/upload',
          files: {'source': source, 'photo': ?dish}, fields: {'collections': collections.join(',')}));

  /// Only the fields that changed: name, tags, categories, sourceUrl, ingredients,
  /// steps. [was]: the same fields before.
  static Future<void> updateRecipe(String id, Map<String, Object> patch, {required Map<String, Object> was}) =>
      _set(t('עריכת מתכון'), patch, was, (v) => server('PATCH', '/recipes/${_q(id)}', v));

  static Future<dynamic> _deleteRecipe(String id) => server('DELETE', '/recipes/${_q(id)}');
  static Future<void> deleteRecipe(String id) => _taken(t('מחיקת מתכון'), () => _deleteRecipe(id));

  /// Returns the new photo's signed path.
  static Future<String?> setPhoto(String id, (List<int>, String) photo) async =>
      (await _taken(t('החלפת התמונה'),
          () => serverUpload('PUT', '/recipes/${_q(id)}/photo', files: {'photo': photo})) as Map)['image'] as String?;

  /// Prices as typed ("12.90", "" for none); the server parses them.
  static Future<void> setPrices(String id, List<({String line, String price})> lines) =>
      _taken(t('מחירים'), () => server('PUT', '/recipes/${_q(id)}/prices', [
        for (final l in lines) {'line': l.line, 'price': l.price}
      ]));

  // ---- the book's own cookbooks ----

  static Future<void> renameCollection(int id, String title, {required String was}) =>
      _set(t('שינוי שם'), title, was, (v) => server('PATCH', '/collections/$id', {'title': v}));

  static Future<void> setCollectionCover(int id, (List<int>, String) photo) => _taken(
      t('תמונת שער'), () => serverUpload('PUT', '/collections/$id/cover', files: {'photo': photo}));

  /// Back to the newest recipe's photo.
  static Future<void> resetCollectionCover(int id) =>
      _taken(t('תמונת שער'), () => server('DELETE', '/collections/$id/cover'));

  /// The cookbook only; its recipes stay in the book.
  static Future<void> deleteCollection(int id) =>
      _taken(t('מחיקת הספר'), () => server('DELETE', '/collections/$id'));

  /// A copy of the whole cookbook into the friend's book.
  /// Copies every recipe while you wait: up to 100, so the slow deadline.
  static Future<void> sendCollection(int id, String to, String note) =>
      server('POST', '/collections/$id/send', {'to': to, 'note': note}, slowCall);

  // ---- friends and the inbox ----

  /// A single-use link, valid for a week.
  static Future<String> createInvite() async =>
      (await server('POST', '/friends/invites') as Map)['url'] as String;

  /// Works before this account is let in: accepting is what lets it in.
  static Future<Friend> acceptInvite(String token) async =>
      Friend(await server('POST', '/friends/invites/${_q(token)}/accept') as Map<String, dynamic>);

  static Future<void> removeFriend(String uid) => server('DELETE', '/friends/${_q(uid)}');

  // ---- admin ----

  static bool get isAdmin => RemoteConfig.instance.me?['admin'] == true;

  static Future<List<AdminUser>> adminUsers() async =>
      [for (final u in await server('GET', '/admin/users') as List) AdminUser(u as Map<String, dynamic>)];

  static Future<void> setBlocked(String uid, bool blocked) => _set(t('חסימת משתמש'), blocked, !blocked,
      (v) => server('PUT', '/admin/users/${_q(uid)}/blocked', {'blocked': v}));

  /// The pop-ups active today, oldest start first; answered before sign-in too.
  static Future<List<Popup>> popups() async => [
        for (final p in await server('GET', '/popups?app=recipe', null, const Duration(seconds: 10)) as List)
          Popup(p as Map<String, dynamic>)
      ];

  /// Every pop-up, past and future too, newest start first.
  static Future<List<Popup>> allPopups() async =>
      [for (final p in await server('GET', '/admin/popups') as List) Popup(p as Map<String, dynamic>)];

  static Map<String, dynamic> _popup(String title, String body, Set<String> apps, DateTime start, DateTime end) => {
        'title': title,
        'body': body,
        'apps': apps.toList(),
        'start': _day(start),
        'end': _day(end),
      };

  static String _day(DateTime d) =>
      '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  static Future<void> addPopup(String title, String body, Set<String> apps, DateTime start, DateTime end) async {
    final id = (await server('POST', '/popups', _popup(title, body, apps, start, end)) as Map)['id'];
    _made(t('הודעה חדשה'), () => server('DELETE', '/popups/$id'));
  }

  static Future<void> editPopup(
          Popup was, String title, String body, Set<String> apps, DateTime start, DateTime end) =>
      _set(t('עריכת הודעה'), _popup(title, body, apps, start, end),
          _popup(was.title, was.body, was.apps.toSet(), was.start, was.end),
          (v) => server('PATCH', '/popups/${was.id}', v));

  static Future<void> deletePopup(int id) =>
      _taken(t('מחיקת ההודעה'), () => server('DELETE', '/popups/$id'));

  static Future<List<InboxItem>> inbox() async =>
      [for (final i in await server('GET', '/inbox') as List) InboxItem(i as Map<String, dynamic>)];

  /// [keep] leaves the copies in the book; otherwise they are deleted.
  static Future<void> settle(int id, {required bool keep}) => _taken(
      keep ? t('שמירה בספר') : t('מחיקת מתכון'), () => server('POST', '/inbox/$id/${keep ? 'keep' : 'discard'}'));

  // ---- the kitchen screen ----

  static Future<PanelInfo> panel() async => PanelInfo(await server('GET', '/panel') as Map<String, dynamic>);

  /// The font or size of what the screen draws, from its next wake.
  /// [display]: only the screen settings that change ({'layout': 'stacked'}).
  static Future<PanelInfo> setPanelStyle(
    PanelInfo was, {
    String? font,
    String? scale,
    Map<String, String>? display,
  }) async {
    late PanelInfo now;
    await _set<Map<String, Object>>(t('תצוגת המסך'), {
      'font': ?font,
      'scale': ?scale,
      'display': ?display,
    }, {
      if (font != null) 'font': was.font,
      if (scale != null) 'scale': was.scale,
      if (display != null) 'display': {for (final k in display.keys) k: ?was.display[k]},
    }, (v) async => now = PanelInfo(await server('PATCH', '/panel', v) as Map<String, dynamic>));
    return now;
  }

  /// The idle screen (calendars) on the screen's next wake.
  static Future<void> showIdle() => server('POST', '/panel/idle');

  /// Text or a photo on the panel for [seconds] from its next wake, then back to what it showed.
  /// Text: [font] a key from [PanelInfo.fonts], [size] px (0: as large as fits).
  static Future<void> panelMessage(int seconds, PanelText msg) =>
      serverUpload('POST', '/panel/message', files: msg.files, fields: {'seconds': '$seconds', ...msg.fields});

  /// What the panel would show for [msg]: an 800x480 black-and-white PNG.
  static Future<Uint8List> previewPanelMessage(PanelText msg) async =>
      await serverUpload('POST', '/panel/message/preview', files: msg.files, fields: msg.fields)
          as Uint8List;

  /// The server's guess at what to keep in [photo]: a grey PNG, white = keep, to fix by hand.
  static Future<Uint8List> panelPhotoMask((List<int>, String) photo) async =>
      await serverUpload('POST', '/panel/message/mask', files: {'photo': photo}) as Uint8List;

  /// Takes back a message the panel hasn't shown yet.
  static Future<void> cancelPanelMessage() => server('DELETE', '/panel/message');

  /// With the code the unlinked screen shows.
  static Future<PanelState> linkPanel(String code) async =>
      _panel(await server('POST', '/panel/link', {'code': code}));

  static PanelState _panel(dynamic j) => PanelState.values.byName((j as Map)['state'] as String);

  static Future<void> unlinkPanel() => server('DELETE', '/panel');

  static Future<List<CalendarFeed>> calendars() async =>
      [for (final c in await server('GET', '/calendars') as List) CalendarFeed(c as Map<String, dynamic>)];

  /// Returns how many events it has in the next month.
  static Future<int> addCalendar(String url, String name) async {
    final j = await server('POST', '/calendars', {'url': url, 'name': name}) as Map;
    _made(t('הוספת יומן'), () => server('DELETE', '/calendars/${j['index']}'));
    return j['upcoming'] as int? ?? 0;
  }

  static Future<void> renameCalendar(int index, String name, {required String was}) =>
      _set(t('שינוי שם'), name, was, (v) => server('PATCH', '/calendars/$index', {'name': v}));

  static Future<void> deleteCalendar(int index) =>
      _taken(t('הסרת יומן'), () => server('DELETE', '/calendars/$index'));

  static Future<Quotes> quotes() async => Quotes(await server('GET', '/quotes') as Map<String, dynamic>);

  static Future<Quotes> addQuote(String text) async {
    final q = Quotes(await server('POST', '/quotes', {'text': text}) as Map<String, dynamic>);
    final index = q.quotes.length - 1;
    _made(t('ציטוט חדש'), () => server('DELETE', '/quotes/$index'));
    return q;
  }

  static Future<Quotes> editQuote(int index, String text, {required String was}) async {
    late Quotes q;
    await _set(t('עריכת ציטוט'), text, was, (v) async =>
        q = Quotes(await server('PATCH', '/quotes/$index', {'text': v}) as Map<String, dynamic>));
    return q;
  }

  static Future<Quotes> deleteQuote(int index) async => Quotes(
      await _taken(t('מחיקת ציטוט'), () => server('DELETE', '/quotes/$index')) as Map<String, dynamic>);

  /// Another quote now; a rest screen already up is redrawn on the panel's next wake.
  static Future<Quotes> nextQuote() async =>
      Quotes(await server('POST', '/quotes/next') as Map<String, dynamic>);
}

/// A message for the panel: [text] in [font] at [size] px (0: as large as fits), or a [photo] ([crop], [nobg]).
class PanelText {
  const PanelText({this.text = '', this.photo, this.font = '', this.size = 0, this.bold = true, this.crop, this.nobg = false, this.mask});
  final String text;
  final (List<int>, String)? photo;
  final String font;
  final int size;
  final bool bold;
  /// The part of the photo to show, "x,y,w,h" as fractions (PhotoFrame); null: the server picks.
  final String? crop;
  /// Photo background made white (cut out on the server).
  final bool nobg;
  /// What to keep (PNG, white), fixed by hand; replaces the server's guess.
  final List<int>? mask;

  Map<String, (List<int>, String)> get files => {'photo': ?photo, if (mask != null) 'mask': (mask!, 'mask.png')};

  bool get isEmpty => photo == null && text.trim().isEmpty;
  Map<String, String> get fields =>
      photo != null ? {'crop': crop ?? '', 'nobg': '$nobg'} : {'text': text.trim(), 'font': font, 'size': '$size', 'bold': '$bold'};
}
