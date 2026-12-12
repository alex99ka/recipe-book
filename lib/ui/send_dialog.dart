import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../recipes/api.dart';
import 'friends_screen.dart';
import '../core/i18n.dart';

/// Picks one or more friends and a note, then [send]s a copy of a recipe or a
/// whole cookbook to each. True once any went; with no friends yet it offers an invite.
Future<bool> sendToFriend(
  BuildContext context, {
  required String title,
  required Future<void> Function(String uid, String note) send,
  Future<List<Friend>> Function() load = Api.friends, // tests pass their own
}) async {
  final messenger = ScaffoldMessenger.of(context);
  final List<Friend> friends;
  try {
    friends = await load();
  } catch (e) {
    showError(messenger, e, t('החברים לא נטענו'));
    return false;
  }
  if (!context.mounted) return false;
  if (friends.isEmpty) {
    final invite = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(t('עוד אין לכם חברים')),
        content: Text(t('מזמינים חבר בקישור, ואז אפשר לשלוח לו מתכונים וספרים.')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: Text(t('ביטול'))),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(t('הזמנת חבר'))),
        ],
      ),
    );
    if (invite == true && context.mounted) {
      await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => const FriendsScreen()));
    }
    return false;
  }
  final to = <String>{if (friends.length == 1) friends.first.uid};
  final note = TextEditingController();
  final go = await showDialog<bool>(
    context: context,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, set) => AlertDialog(
        title: Text(t('לשלוח את „{0}”', [title])),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(t('החבר יקבל עותק משלו. שינויים שתעשו אחר כך לא יעברו אליו.')),
            for (final f in friends)
              CheckboxListTile(
                title: Text(f.name),
                value: to.contains(f.uid),
                onChanged: (v) => set(() => v == true ? to.add(f.uid) : to.remove(f.uid)),
              ),
            TextField(
              controller: note,
              maxLength: 1000,
              maxLines: 3,
              minLines: 1,
              decoration: InputDecoration(
                  labelText: t('הערה (לא חובה)'),
                  hintText: t('למשל: נסו עם כבש'),
                  helperText: t('כששולחים מתכון, ההערה פותחת שיחה ששניכם רואים בתוך המתכון'),
                  helperMaxLines: 2),
            ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(t('ביטול'))),
          FilledButton(
              onPressed: to.isEmpty ? null : () => Navigator.pop(ctx, true), child: Text(t('שליחה'))),
        ],
      ),
    ),
  );
  if (go != true) return false;
  final sent = <String>[];
  Object? error;
  final failed = <String>[];
  for (final f in friends.where((f) => to.contains(f.uid))) {
    try {
      await send(f.uid, note.text.trim());
      sent.add(f.name);
    } catch (e) {
      error ??= e;
      failed.add(f.name);
    }
  }
  if (error != null) {
    showError(messenger, error, t('לא נשלח ל{0}', [failed.join(', ')]));
  } else {
    messenger.showSnackBar(SnackBar(content: Text(t('נשלח ל{0}', [sent.join(', ')]))));
  }
  return sent.isNotEmpty;
}
