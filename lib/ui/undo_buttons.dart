import 'package:flutter/material.dart';

import '../core/i18n.dart';
import '../core/undo.dart';

/// Undo and redo, side by side; each is off when there is nothing for it.
class UndoButtons extends StatelessWidget {
  const UndoButtons({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: AppUndo.instance,
        builder: (context, _) {
          final h = AppUndo.instance;
          return Row(mainAxisSize: MainAxisSize.min, children: [
            IconButton(
              tooltip: h.last == null ? t('אין מה לבטל') : t('ביטול: {0}', [h.last!.label]),
              icon: const Icon(Icons.undo),
              onPressed: h.last == null || h.busy ? null : h.undo,
            ),
            IconButton(
              tooltip: h.next == null ? t('אין מה לבצע שוב') : t('ביצוע חוזר: {0}', [h.next!.label]),
              icon: const Icon(Icons.redo),
              onPressed: h.next == null || h.busy ? null : h.redo,
            ),
          ]);
        },
      );
}

/// At the top of a screen whose app bar has no room for two more buttons.
class UndoBar extends StatelessWidget {
  const UndoBar({super.key});

  @override
  Widget build(BuildContext context) => const Padding(
        padding: EdgeInsets.symmetric(horizontal: 4),
        child: Align(alignment: AlignmentDirectional.centerEnd, child: UndoButtons()),
      );
}

/// After a delete: what was deleted, and 5 seconds to take it back right here.
void sayDeleted(ScaffoldMessengerState messenger, String said) {
  final step = AppUndo.instance.last;
  messenger
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      duration: const Duration(seconds: 5),
      persist: false, // with an action it would otherwise wait for a tap forever
      content: Text(said),
      action: step == null
          ? null
          : SnackBarAction(label: t('ביטול'), onPressed: () => AppUndo.instance.undo(step)),
    ));
}
