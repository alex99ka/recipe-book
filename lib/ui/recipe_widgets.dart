import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/photo_cache.dart';
import '../recipes/api.dart';
import 'avatar.dart';
import 'edit_recipe_screen.dart';
import 'recipe_screen.dart';
import 'send_dialog.dart';
import 'shared_book.dart';
import 'theme.dart';
import '../core/i18n.dart';

/// A signed server image, or a quiet placeholder while it loads or when
/// there's none.
class NetImage extends StatelessWidget {
  const NetImage(this.path, {super.key, this.width, this.height, this.icon = Icons.restaurant});

  final String? path;
  final double? width;
  final double? height;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    final url = Api.imageUrl(path);
    final blank = Container(
      width: width,
      height: height,
      color: skeletonColor(context),
      alignment: Alignment.center,
      child: Icon(icon, color: Theme.of(context).colorScheme.onSurfaceVariant),
    );
    if (url == null) return blank;
    return Image(
        image: kIsWeb ? NetworkImage(url) : CachedPhoto(url),
        width: width,
        height: height,
        fit: BoxFit.cover,
        errorBuilder: (_, _, _) => blank,
        frameBuilder: (_, child, frame, sync) => sync || frame != null ? child : blank);
  }
}

class RecipeTile extends StatelessWidget {
  const RecipeTile(this.r, {super.key, this.onBack});
  final Summary r;

  /// After the recipe closes: it may have been edited or deleted.
  final VoidCallback? onBack;

  void _open(BuildContext context) => Navigator.push(
          context, MaterialPageRoute<void>(builder: (_) => RecipeScreen(r.id, title: r.title)))
      .then((_) => onBack?.call());

  Future<void> _edit(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      final full = await Api.recipe(r.id);
      if (!context.mounted) return;
      await Navigator.push<Object?>(
          context, MaterialPageRoute(builder: (_) => EditRecipeScreen(full)));
      onBack?.call();
    } catch (e) {
      showError(messenger, e, t('המתכון לא נטען'));
    }
  }

  /// Long-press: the usual things without opening the recipe first.
  Future<void> _menu(BuildContext context) async {
    final pick = await showItemMenu(context, r.title, [
      (Icons.open_in_new, t('פתיחה')),
      (Icons.edit_outlined, t('עריכה')),
      (Icons.send_outlined, t('שליחה לחבר')),
      if (Api.books.length > 1) (Icons.copy_all_outlined, t('העתקה לספר אחר')),
    ]);
    if (!context.mounted) return;
    switch (pick) {
      case 0:
        _open(context);
      case 1:
        await _edit(context);
      case 2:
        await sendToFriend(
          context,
          title: r.title,
          send: (to, note) => Api.send(r.id, to, note),
        );
      case 3:
        await copyToBook(context, r);
    }
  }

  @override
  Widget build(BuildContext context) => ListTile(
    onLongPress: () => _menu(context),
    leading: ClipRRect(
      borderRadius: BorderRadius.circular(6),
      child: NetImage(r.image, width: 56, height: 56),
    ),
    title: Text(r.title),
    subtitle: r.tags.isEmpty ? null : Text(r.tags.map(Api.label).join(' · ')),
    trailing: _trailing(),
    onTap: () => _open(context),
  );

  /// The rating, and in a shared book who added it.
  Widget? _trailing() {
    final book = Api.openBook;
    final by = book != null && book.shared && r.addedBy != null
        ? book.members.where((m) => m.uid == r.addedBy).firstOrNull
        : null;
    final stars = r.rating == null ? null : Text('★ ${pretty1(r.rating!)}');
    if (by == null) return stars;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        ?stars,
        const SizedBox(width: 8),
        Tooltip(
          message: t('נוסף ע״י {0}', [by.name]),
          child: PersonAvatar(
            by.uid,
            by.avatar,
            radius: 12,
            name: t('נוסף ע״י {0}', [by.name]),
          ),
        ),
      ],
    );
  }
}

/// A long-press menu: a sheet titled [title] with these actions; the index
/// picked, or null. Every action is also reachable by tapping through.
Future<int?> showItemMenu(BuildContext context, String title, List<(IconData, String)> items) =>
    showModalBottomSheet<int>(
      context: context,
      builder: (c) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
            child: Text(title,
                maxLines: 1, overflow: TextOverflow.ellipsis, style: Theme.of(c).textTheme.titleMedium),
          ),
          for (final (i, (icon, label)) in items.indexed)
            ListTile(leading: Icon(icon), title: Text(label), onTap: () => Navigator.pop(c, i)),
        ]),
      ),
    );

/// 4.0 reads as 4, 3.5 stays 3.5.
String pretty1(double x) => x == x.roundToDouble() ? '${x.round()}' : '$x';

/// What a list says when it failed to load: what, why, what to do, the code.
class LoadError extends StatelessWidget {
  const LoadError(this.error, {super.key, required this.retry});
  final Object error;
  final VoidCallback retry;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(32),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(errorText(error, t('לא נטען')), textAlign: TextAlign.center),
          const SizedBox(height: 16),
          OutlinedButton(onPressed: retry, child: Text(t('לנסות שוב'))),
        ]),
      );
}

/// A cookbook's title ("ספר מתכונים חדש", or renaming one), or null when cancelled.
Future<String?> askTitle(BuildContext context, String header,
    {String initial = '', String? ok, String? hint, bool allowEmpty = false}) async {
  final c = TextEditingController(text: initial);
  final title = await showDialog<String>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text(header),
      content: TextField(
        controller: c,
        autofocus: true,
        maxLength: allowEmpty ? 40 : 80,
        decoration: InputDecoration(hintText: hint ?? t('למשל: ארוחות שישי')),
        onSubmitted: (v) => Navigator.pop(ctx, v),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: Text(t('ביטול'))),
        FilledButton(onPressed: () => Navigator.pop(ctx, c.text), child: Text(ok ?? t('יצירה'))),
      ],
    ),
  );
  if (title == null) return null;
  // A name can be cleared on purpose ('' = back to the default); a book title can't.
  return title.trim().isEmpty && !allowEmpty ? null : title.trim();
}

/// A delete that can be taken back: [hide] at once, a 5-second toast with
/// "ביטול", and [delete] on the server only when the toast goes unanswered.
/// shortcut: an app killed within those 5 seconds keeps the item; fine for comments and cookbooks.
Future<void> deleteWithUndo(
  ScaffoldMessengerState messenger, {
  required String said,
  required VoidCallback hide,
  required VoidCallback restore,
  required Future<void> Function() delete,
  required String failed,
}) async {
  hide();
  messenger.hideCurrentSnackBar();
  final closed = await messenger
      .showSnackBar(SnackBar(
        duration: const Duration(seconds: 5),
        persist: false, // with an action it would otherwise wait for a tap forever
        content: Text(said),
        action: SnackBarAction(label: t('ביטול'), onPressed: () {}),
      ))
      .closed;
  if (closed == SnackBarClosedReason.action) return restore();
  try {
    await delete();
  } catch (e) {
    restore();
    showError(messenger, e, failed);
  }
}
