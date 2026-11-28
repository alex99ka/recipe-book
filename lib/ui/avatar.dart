import 'package:flutter/material.dart';

import 'package:shared_preferences/shared_preferences.dart';

import '../core/errors.dart';
import '../core/i18n.dart';
import '../recipes/api.dart';

/// How many avatars ship in assets/avatars: twelve foods (drawn by
/// tool/make_avatars.py), then seven pictures Alex supplied (12-18).
const avatarCount = 19;

/// The avatar of someone who never picked one, from their uid: one of the
/// twelve foods. The to-do app works it out the same way, so a person looks
/// the same in both.
int defaultAvatar(String uid) =>
    uid.codeUnits.fold(0, (a, c) => (a * 31 + c) % 1000003) % 12;

/// A person's small round picture: the one they picked, else their default.
class PersonAvatar extends StatelessWidget {
  const PersonAvatar(
    this.uid,
    this.avatar, {
    super.key,
    this.radius = 14,
    this.name,
  });
  final String uid;
  final int? avatar;
  final double radius;

  /// Read out by screen readers.
  final String? name;

  @override
  Widget build(BuildContext context) => Semantics(
    label: name,
    image: true,
    child: CircleAvatar(
      radius: radius,
      backgroundImage: AssetImage(
        'assets/avatars/${avatar ?? defaultAvatar(uid)}.png',
      ),
    ),
  );
}

/// After the update that brought avatars: once, to someone who has none yet.
/// Either app's pick counts, since both read the same one.
Future<void> askAvatarOnce(BuildContext context) async {
  final prefs = await SharedPreferences.getInstance();
  if (Api.avatar != null ||
      (prefs.getBool('avatar.asked') ?? false) ||
      !context.mounted) {
    return;
  }
  await prefs.setBool('avatar.asked', true);
  if (!context.mounted) return;
  final messenger = ScaffoldMessenger.of(context);
  final pick = await pickAvatar(
    context,
    Api.uid,
    null,
    intro: t(
      'בחרו דמות, כדי שיזהו אתכם בספרים המשותפים ובמשימות. אפשר להחליף בכל רגע בהגדרות.',
    ),
  );
  if (pick == null || pick < 0) return;
  try {
    await Api.setAvatar(pick);
  } catch (e) {
    showError(messenger, e, t('הדמות לא נשמרה'));
  }
}

/// Pick one of the avatars; -1 is "the default", null cancelled.
Future<int?> pickAvatar(
  BuildContext context,
  String uid,
  int? current, {
  String? intro,
}) => showDialog<int>(
  context: context,
  builder: (c) => AlertDialog(
    title: Text(t('הדמות שלי')),
    content: SizedBox(
      width: 320,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (intro != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Text(intro),
            ),
          Flexible(
            child: GridView.count(
              crossAxisCount: 4,
              shrinkWrap: true,
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              children: [
                for (var i = 0; i < avatarCount; i++)
                  InkWell(
                    customBorder: const CircleBorder(),
                    onTap: () => Navigator.pop(c, i),
                    child: Container(
                      decoration: (current ?? defaultAvatar(uid)) == i
                          ? BoxDecoration(
                              shape: BoxShape.circle,
                              border: Border.all(
                                color: Theme.of(c).colorScheme.primary,
                                width: 3,
                              ),
                            )
                          : null,
                      child: PersonAvatar(
                        uid,
                        i,
                        radius: 30,
                        name: t('דמות {0}', [i + 1]),
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    ),
    actions: [
      if (current != null)
        TextButton(
          onPressed: () => Navigator.pop(c, -1),
          child: Text(t('ברירת המחדל')),
        ),
      TextButton(onPressed: () => Navigator.pop(c), child: Text(t('ביטול'))),
    ],
  ),
);
