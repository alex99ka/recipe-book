import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../recipes/api.dart';
import 'recipe_widgets.dart';
import '../core/i18n.dart';

/// At the bottom of a recipe: suggestions for it, then comments (the book's
/// own, and on an original, one conversation per friend it was sent to).
class RecipeComments extends StatefulWidget {
  const RecipeComments(this.recipeId, {super.key});
  final String recipeId;

  @override
  State<RecipeComments> createState() => RecipeCommentsState();
}

class RecipeCommentsState extends State<RecipeComments> {
  Comments? _data;

  /// Deleted, waiting out the undo toast.
  final _hidden = <int>{};

  /// Unsent text per conversation: '' is the recipe's own, otherwise a copy id.
  final _drafts = <String, TextEditingController>{};

  final _suggestion = TextEditingController();

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    _suggestion.dispose();
    for (final c in _drafts.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> load() async {
    try {
      final d = await Api.comments(widget.recipeId);
      if (mounted) setState(() => _data = d);
    } catch (_) {
      // Comments are extra: the recipe still reads fine without them.
    }
  }

  TextEditingController _draft(String key) => _drafts.putIfAbsent(key, TextEditingController.new);

  Future<void> _post(String key) async {
    final body = _draft(key).text.trim();
    if (body.isEmpty) return;
    final messenger = ScaffoldMessenger.of(context);
    try {
      await Api.addComment(widget.recipeId, body, thread: key.isEmpty ? null : key);
      _draft(key).clear();
      await load();
    } catch (e) {
      showError(messenger, e, t('התגובה לא נשלחה'));
    }
  }

  Future<void> _suggest() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await Api.addComment(widget.recipeId, _suggestion.text.trim(), kind: 'suggestion');
      _suggestion.clear();
      await load();
    } catch (e) {
      showError(messenger, e, t('ההצעה לא נשלחה'));
    }
  }

  Future<void> _remove(Comment c) async {
    void shown(bool hidden) {
      if (mounted) setState(() => hidden ? _hidden.add(c.id) : _hidden.remove(c.id));
    }

    await deleteWithUndo(ScaffoldMessenger.of(context),
        said: c.isSuggestion ? t('ההצעה נמחקה') : t('התגובה נמחקה'),
        hide: () => shown(true),
        restore: () => shown(false),
        delete: () => Api.deleteComment(c.id),
        failed: c.isSuggestion ? t('ההצעה לא נמחקה') : t('התגובה לא נמחקה'));
  }

  @override
  Widget build(BuildContext context) {
    final d = _data;
    if (d == null) return const SizedBox.shrink();
    final muted = TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant);
    List<Comment> plain(List<Comment> all) => [for (final c in all) if (!c.isSuggestion) c];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      _header(context, t('הצעות לשיפור')),
      ..._list(suggestionsOf(d), t('אין עדיין הצעות. יש רעיון שישפר את המתכון?'), muted),
      _composer(_suggestion, t('הצעה, למשל: יותר טוב עם אטריות זכוכית'), _suggest),
      _header(context, t('תגובות')),
      if (d.sentBy != null)
        _hint(t('המתכון הגיע מ{0}, שרואה גם את התגובות כאן.', [d.sentBy]), muted),
      ..._list(plain(d.comments), t('אין עדיין תגובות. בישלתם? ספרו איך יצא.'), muted),
      _composer(_draft(''), t('תגובה'), () => _post('')),
      for (final th in d.threads) ...[
        _header(context, t('שיחה עם {0}', [th.friend.isEmpty ? t('חבר') : th.friend])),
        ..._list(plain(th.comments), t('עוד לא כתבתם זה לזה על המתכון.'), muted),
        _composer(_draft(th.copyId), t('תשובה ל{0}', [th.friend.isEmpty ? t('חבר') : th.friend]),
            () => _post(th.copyId)),
      ],
    ]);
  }

  Widget _header(BuildContext context, String text) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 24, 16, 4),
        child: Text(text, style: Theme.of(context).textTheme.titleMedium),
      );

  Widget _hint(String text, TextStyle style) =>
      Padding(padding: const EdgeInsets.symmetric(horizontal: 16), child: Text(text, style: style));

  List<Widget> _list(List<Comment> comments, String empty, TextStyle muted) => comments.isEmpty
      ? [_hint(empty, muted)]
      : [
          for (final c in comments)
            if (!_hidden.contains(c.id))
            ListTile(
              title: Text('${c.author} · ${_when(c.createdAt)}', style: muted),
              subtitle: Text(c.body),
              trailing: c.mine
                  ? IconButton(
                      tooltip: c.isSuggestion ? t('מחיקת ההצעה') : t('מחיקת התגובה'),
                      icon: const Icon(Icons.delete_outline),
                      onPressed: () => _remove(c))
                  : null,
            ),
        ];

  Widget _composer(TextEditingController draft, String hint, VoidCallback send) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 0, 8, 8),
        child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Expanded(
            child: TextField(
              controller: draft,
              minLines: 1,
              maxLines: 5,
              maxLength: 1000,
              decoration: InputDecoration(hintText: hint, counterText: ''),
            ),
          ),
          ListenableBuilder(
            listenable: draft,
            builder: (context, _) => IconButton(
              tooltip: t('שליחה'),
              icon: const Icon(Icons.send),
              onPressed: draft.text.trim().isEmpty ? null : send,
            ),
          ),
        ]),
      );
}

/// Every suggestion the reader may see, a friend's from their copy too, newest first.
List<Comment> suggestionsOf(Comments d) => [
      for (final c in [...d.comments, for (final th in d.threads) ...th.comments])
        if (c.isSuggestion) c,
    ]..sort((a, b) => b.id.compareTo(a.id));

/// "15/10 21:04", like the Ionic app's d/M HH:mm.
String _when(DateTime? t) => t == null
    ? ''
    : '${t.day}/${t.month} ${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';
