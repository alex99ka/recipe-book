import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/i18n.dart';
import '../recipes/api.dart';
import 'avatar.dart';
import 'recipe_widgets.dart';

/// Asks for a name, makes the shared book and opens it. True when made.
Future<bool> newSharedBook(BuildContext context) async {
  final messenger = ScaffoldMessenger.of(context);
  final title = await askTitle(
    context,
    t('ספר משותף חדש'),
    hint: t('למשל: המתכונים של המשפחה'),
  );
  if (title == null) return false;
  try {
    await Api.createSharedBook(title);
    messenger.showSnackBar(
      SnackBar(
        content: Text(
          t('הספר „{0}” נפתח. מזמינים אליו מהשורה שלמעלה.', [title]),
        ),
      ),
    );
    return true;
  } catch (e) {
    showError(messenger, e, t('הספר לא נוצר'));
    return false;
  }
}

/// The book switcher: every book I'm in, and a new shared one. True when it changed.
Future<bool> switchBook(BuildContext context) async {
  final messenger = ScaffoldMessenger.of(context);
  final pick = await showModalBottomSheet<String>(
    context: context,
    builder: (c) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final b in Api.books)
            ListTile(
              leading: Icon(
                b.shared ? Icons.group_outlined : Icons.home_outlined,
              ),
              title: Text(Api.label(b.title)),
              subtitle: b.shared
                  ? Text(b.members.map((m) => m.name).join(', '))
                  : null,
              trailing: b.key == Api.book ? const Icon(Icons.check) : null,
              onTap: () => Navigator.pop(c, b.key),
            ),
          ListTile(
            leading: const Icon(Icons.group_add_outlined),
            title: Text(t('ספר משותף חדש')),
            onTap: () => Navigator.pop(c, ''),
          ),
        ],
      ),
    ),
  );
  if (pick == null || !context.mounted) return false;
  if (pick.isEmpty) return newSharedBook(context);
  if (pick == Api.book) return false;
  try {
    await Api.setBook(pick);
    return true;
  } catch (e) {
    showError(messenger, e, t('החלפת הספר נכשלה'));
    return false;
  }
}

/// A copy of [r] in another of my books, picked from a list.
Future<void> copyToBook(BuildContext context, Summary r) async {
  final messenger = ScaffoldMessenger.of(context);
  final others = Api.books.where((b) => b.key != Api.book).toList();
  final pick = await showModalBottomSheet<Book>(
    context: context,
    builder: (c) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Padding(
            padding: const EdgeInsets.all(16),
            child: Text(
              t('העתקה לספר אחר'),
              style: Theme.of(c).textTheme.titleMedium,
            ),
          ),
          for (final b in others)
            ListTile(
              leading: Icon(
                b.shared ? Icons.group_outlined : Icons.home_outlined,
              ),
              title: Text(Api.label(b.title)),
              onTap: () => Navigator.pop(c, b),
            ),
        ],
      ),
    ),
  );
  if (pick == null) return;
  try {
    await Api.copyTo(r.id, pick.key);
    messenger.showSnackBar(
      SnackBar(
        content: Text(
          t('„{0}” הועתק אל „{1}”', [r.title, Api.label(pick.title)]),
        ),
      ),
    );
  } catch (e) {
    showError(messenger, e, t('המתכון לא הועתק'));
  }
}

/// Above a shared book's recipes: who is in it (tap one to see only what they
/// added), inviting someone, renaming and leaving.
class SharedBookBar extends StatelessWidget {
  const SharedBookBar(
    this.book, {
    super.key,
    required this.addedBy,
    required this.onFilter,
    required this.changed,
  });
  final Book book;

  /// Whose recipes are shown; null for everyone's.
  final String? addedBy;
  final ValueChanged<String?> onFilter;

  /// After the book itself changed (people, name, left it).
  final VoidCallback changed;

  Future<void> _invite(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    final List<Friend> people;
    try {
      final inside = {for (final m in book.members) m.uid};
      people = [
        for (final f in await Api.friends(mates: true))
          if (!inside.contains(f.uid)) f,
      ];
    } catch (e) {
      showError(messenger, e, t('הרשימה לא נטענה'));
      return;
    }
    if (!context.mounted) return;
    final pick = await showModalBottomSheet<Friend>(
      context: context,
      builder: (c) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          children: [
            Padding(
              padding: const EdgeInsets.all(16),
              child: Text(
                t('הזמנה לספר'),
                style: Theme.of(c).textTheme.titleMedium,
              ),
            ),
            if (people.isEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                child: Text(
                  t('כל החברים כבר בספר. חברים חדשים מוסיפים בהגדרות › חברים.'),
                ),
              ),
            for (final f in people)
              ListTile(
                leading: PersonAvatar(f.uid, f.avatar, name: f.name),
                title: Text(f.name),
                onTap: () => Navigator.pop(c, f),
              ),
          ],
        ),
      ),
    );
    if (pick == null || !context.mounted) return;
    // No undo for either: nobody can take someone else out, or let themselves back in.
    if (!await _sure(context, t('להוסיף את {0} לספר?', [pick.name]),
        t('כל המתכונים שבספר ייפתחו גם שם. אי אפשר להוציא חבר מהספר, אפשר רק לצאת ממנו לבד.'), t('הוספה'))) {
      return;
    }
    try {
      await Api.addMember(book.key, pick.uid);
      messenger.showSnackBar(
        SnackBar(content: Text(t('{0} נוסף/ה לספר', [pick.name]))),
      );
      changed();
    } catch (e) {
      showError(messenger, e, t('ההזמנה נכשלה'));
    }
  }

  Future<bool> _sure(BuildContext context, String title, String body, String ok) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: Text(title),
          content: Text(body),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: Text(t('ביטול'))),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(ok)),
          ],
        ),
      ) ??
      false;

  Future<void> _menu(BuildContext context) async {
    final messenger = ScaffoldMessenger.of(context);
    final pick = await showItemMenu(context, Api.label(book.title), [
      (Icons.edit_outlined, t('שינוי שם')),
      (Icons.logout, t('יציאה מהספר')),
    ]);
    if (!context.mounted) return;
    try {
      switch (pick) {
        case 0:
          final title = await askTitle(
            context,
            t('שם הספר'),
            initial: book.title,
            ok: t('שמירה'),
          );
          if (title == null || title == book.title) return;
          await Api.renameBook(book.key, title, was: book.title);
        case 1:
          if (!await _sure(context, t('לצאת מ„{0}”?', [Api.label(book.title)]),
              t('כדי לחזור יצטרכו להזמין אתכם שוב.'), t('יציאה'))) {
            return;
          }
          await Api.leaveBook(book.key);
          messenger.showSnackBar(
            SnackBar(
              content: Text(
                t('יצאת מ„{0}”. המתכונים נשארו בו לשאר החברים.', [book.title]),
              ),
            ),
          );
        default:
          return;
      }
      changed();
    } catch (e) {
      showError(messenger, e, t('הפעולה נכשלה'));
    }
  }

  @override
  Widget build(BuildContext context) => SizedBox(
    height: 56,
    child: ListView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4),
          child: FilterChip(
            label: Text(t('כולם')),
            selected: addedBy == null,
            onSelected: (_) => onFilter(null),
          ),
        ),
        for (final m in book.members)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 4),
            child: FilterChip(
              avatar: PersonAvatar(m.uid, m.avatar),
              label: Text(m.uid == Api.uid ? t('אני') : m.name),
              tooltip: t('רק מה ש{0} הוסיף/ה', [m.name]),
              selected: addedBy == m.uid,
              onSelected: (on) => onFilter(on ? m.uid : null),
            ),
          ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4),
          child: ActionChip(
            avatar: const Icon(Icons.person_add_alt_1_outlined, size: 18),
            label: Text(t('הזמנה')),
            onPressed: () => _invite(context),
          ),
        ),
        IconButton(
          tooltip: t('עוד'),
          icon: const Icon(Icons.more_horiz),
          onPressed: () => _menu(context),
        ),
      ],
    ),
  );
}
