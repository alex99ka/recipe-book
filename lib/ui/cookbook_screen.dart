import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/undo.dart';
import '../recipes/api.dart';
import 'recipe_widgets.dart';
import 'send_dialog.dart';
import 'skeleton.dart';
import 'undo_buttons.dart';
import '../core/i18n.dart';

/// Opens a cookbook; [after] refreshes the caller's list once it is closed.
Future<void> openCookbook(BuildContext context, Shelf s, {VoidCallback? after}) async {
  await Navigator.push<void>(context, MaterialPageRoute(builder: (_) => CookbookScreen(s)));
  after?.call();
}

/// True when it is gone.
Future<bool> deleteCookbook(ScaffoldMessengerState messenger, Shelf s) async {
  try {
    await Api.deleteCollection(s.id!);
    sayDeleted(messenger, t('הספר „{0}” נמחק. המתכונים שבו נשארו.', [Api.label(s.title)]));
    return true;
  } catch (e) {
    showError(messenger, e, t('הספר לא נמחק'));
    return false;
  }
}

/// One cookbook's recipes: a scanned one in page order, or one of the book's
/// own in the order added, which can be renamed, sent to a friend or deleted.
class CookbookScreen extends StatefulWidget {
  const CookbookScreen(this.shelf, {super.key, this.tag});
  final Shelf shelf;

  /// Instead of a cookbook: every recipe with this tag or category.
  final String? tag;

  @override
  State<CookbookScreen> createState() => _CookbookScreenState();
}

class _CookbookScreenState extends State<CookbookScreen> with ReloadOnUndo {
  List<Summary>? _recipes;
  Object? _error;
  late String _title = widget.shelf.title;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await Api.recipes(
          cookbook: widget.shelf.slug, collection: widget.shelf.id, tag: widget.tag);
      if (mounted) setState(() { _recipes = r; _error = null; });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  /// Its name may be back to the old one, or the cookbook itself gone.
  @override
  Future<void> reloadAfterUndo() async {
    await _load();
    if (widget.shelf.id == null) return;
    try {
      final now = (await Api.collections()).where((c) => c.id == widget.shelf.id).firstOrNull;
      if (!mounted) return;
      if (now != null) {
        setState(() => _title = now.title);
      } else if (ModalRoute.of(context)?.isCurrent ?? false) {
        Navigator.pop(context);
      }
    } catch (_) {} // offline: the old name will do
  }

  ScaffoldMessengerState get _messenger => ScaffoldMessenger.of(context);

  Future<void> _rename() async {
    final title = await askTitle(context, t('שם הספר'), initial: _title, ok: t('שמירה'));
    if (title == null || title == _title) return;
    try {
      await Api.renameCollection(widget.shelf.id!, title, was: _title);
      if (mounted) setState(() => _title = title);
    } catch (e) {
      showError(_messenger, e, t('השם לא נשמר'));
    }
  }

  Future<void> _delete() async {
    if (await deleteCookbook(_messenger, widget.shelf) && mounted) Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) {
    final recipes = _recipes;
    final own = widget.shelf.id != null;
    return Scaffold(
      appBar: AppBar(title: Text(Api.label(_title)), actions: [
        const UndoButtons(),
        if (own)
          PopupMenuButton<VoidCallback>(
            tooltip: t('עוד'),
            onSelected: (f) => f(),
            itemBuilder: (_) => [
              PopupMenuItem(value: _rename, child: Text(t('שינוי שם'))),
              PopupMenuItem(
                value: () => sendToFriend(context,
                    title: Api.label(_title), send: (to, note) => Api.sendCollection(widget.shelf.id!, to, note)),
                child: Text(t('שליחה לחבר')),
              ),
              PopupMenuItem(value: _delete, child: Text(t('מחיקת הספר'))),
            ],
          ),
      ]),
      body: _error != null && recipes == null
          ? Center(child: LoadError(_error!, retry: _load))
          : recipes == null
              ? const SkeletonList()
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView(children: [
                    if (recipes.isEmpty)
                      Padding(
                        padding: EdgeInsets.all(48),
                        child: Text(t('אין עדיין מתכונים בספר הזה. מוסיפים מתוך מתכון: "הוספה לספר".'),
                            textAlign: TextAlign.center),
                      ),
                    for (final r in recipes) RecipeTile(r, onBack: _load),
                  ]),
                ),
    );
  }
}
