import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

import 'errors.dart';
import 'i18n.dart';

class UndoStep {
  UndoStep(this.label, this.undo, this.redo);

  /// What was done, in a few words: "מחיקת תגובה".
  final String label;
  final Future<void> Function() undo, redo;
}

/// What the user changed since the app opened, to undo and redo in order. The
/// server calls themselves record here (Api), so a screen can't forget to.
class AppUndo extends ChangeNotifier {
  static final instance = AppUndo();
  static const limit = 50;

  final _done = <UndoStep>[], _undone = <UndoStep>[];

  UndoStep? get last => _done.lastOrNull;
  UndoStep? get next => _undone.lastOrNull;

  /// One at a time: the next waits for the server's answer to this one.
  bool busy = false;

  /// Ticks after every undo and redo: the screens load again ([ReloadOnUndo]).
  final replayed = ValueNotifier<int>(0);

  /// Set by the app: shows what was undone, and what couldn't be.
  void Function(String text) say = (_) {};
  void Function(Object error, String what) fail = (_, _) {};

  void record(UndoStep step) {
    if (Zone.current[#undoGroup] case final List<UndoStep> group) return group.add(step);
    _done.add(step);
    if (_done.length > limit) _done.removeAt(0);
    _undone.clear();
    notifyListeners();
  }

  /// Everything [act] records is one step, also when it stops half way.
  Future<T> group<T>(String label, Future<T> Function() act) async {
    final steps = <UndoStep>[];
    try {
      return await runZoned(act, zoneValues: {#undoGroup: steps});
    } finally {
      if (steps.isNotEmpty) {
        // Counted, so trying again after a failure goes on from where it stopped.
        var done = steps.length;
        record(UndoStep(label, () async {
          for (; done > 0; done--) {
            await steps[done - 1].undo();
          }
        }, () async {
          for (; done < steps.length; done++) {
            await steps[done].redo();
          }
        }));
      }
    }
  }

  /// The last step, or [step] (a message's own "ביטול") while it is still there.
  Future<void> undo([UndoStep? step]) => _move(step ?? last, _done, _undone, (s) => s.undo, (l) => t('בוטל: {0}', [l]));
  Future<void> redo() => _move(next, _undone, _done, (s) => s.redo, (l) => t('בוצע שוב: {0}', [l]));

  Future<void> _move(UndoStep? step, List<UndoStep> from, List<UndoStep> to,
      Future<void> Function() Function(UndoStep) write, String Function(String) did) async {
    if (busy || step == null || !from.contains(step)) return;
    busy = true;
    notifyListeners();
    try {
      await write(step)();
      if (from.remove(step)) to.add(step); // not after a sign-out meanwhile
      say(did(step.label));
    } catch (e) {
      // The server refuses for good (gone, changed since); a lost connection may be tried again.
      if (e is ServerException && const {404, 409, 422}.contains(e.status)) from.remove(step);
      fail(e, t('הפעולה „{0}” לא שוחזרה', [step.label]));
    } finally {
      busy = false;
      notifyListeners();
      replayed.value++;
    }
  }

  /// Another account's changes aren't yours to undo.
  void clear() {
    if (_done.isEmpty && _undone.isEmpty) return;
    _done.clear();
    _undone.clear();
    Future.microtask(notifyListeners); // may be called while building
  }

  /// Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z (Cmd on a Mac), by the key's place, so they
  /// work on a Hebrew layout too. In a text field they stay the field's own.
  bool onKey(KeyEvent e) {
    final keys = HardwareKeyboard.instance;
    final z = e.physicalKey == PhysicalKeyboardKey.keyZ;
    if (e is KeyUpEvent ||
        !(z || e.physicalKey == PhysicalKeyboardKey.keyY) ||
        !(keys.isControlPressed || keys.isMetaPressed) ||
        keys.isAltPressed ||
        FocusManager.instance.primaryFocus?.context?.findAncestorStateOfType<EditableTextState>() != null) {
      return false;
    }
    z && !keys.isShiftPressed ? undo() : redo();
    return true;
  }
}

/// A screen that shows server data: loads it again after an undo or a redo.
mixin ReloadOnUndo<T extends StatefulWidget> on State<T> {
  void reloadAfterUndo();

  @override
  void initState() {
    super.initState();
    AppUndo.instance.replayed.addListener(reloadAfterUndo);
  }

  @override
  void dispose() {
    AppUndo.instance.replayed.removeListener(reloadAfterUndo);
    super.dispose();
  }
}
