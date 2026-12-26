import 'package:flutter/material.dart';

import '../core/i18n.dart';
import '../recipes/api.dart';

/// This launch's pop-ups, done once the last one is closed: the walkthrough
/// waits for it, so the two never cover each other.
Future<void>? popupsAtOpen;

/// Once per app start (a language change rebuilds every screen, not this).
/// Nothing is remembered: a closed pop-up is back on the next start.
void showPopupsAtOpen(BuildContext context) => popupsAtOpen ??= _load(context);

Future<void> _load(BuildContext context) async {
  final List<Popup> popups;
  try {
    popups = await Api.popups();
  } catch (_) {
    return; // no server, no pop-ups, and no word about it
  }
  if (context.mounted) await showPopups(context, popups);
}

/// One after another: closing one shows the next.
Future<void> showPopups(BuildContext context, List<Popup> popups) async {
  for (final p in popups) {
    if (!context.mounted) return;
    await showDialog<void>(
      context: context,
      builder: (c) => AlertDialog(
        scrollable: true,
        icon: Align(
          alignment: AlignmentDirectional.centerEnd,
          child: IconButton(
            tooltip: t('סגירה'),
            icon: const Icon(Icons.close),
            onPressed: () => Navigator.pop(c),
          ),
        ),
        iconPadding: const EdgeInsets.fromLTRB(8, 8, 8, 0),
        title: p.title.isEmpty ? null : _text(p.title),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          if (Api.imageUrl(p.image) case final url?)
            Padding(
              padding: const EdgeInsets.only(bottom: 16),
              // Still for whoever turned animations off on the device.
              child: TickerMode(
                enabled: !MediaQuery.disableAnimationsOf(c),
                child: Image.network(url,
                    width: 112, height: 112, excludeFromSemantics: true, errorBuilder: (_, _, _) => const SizedBox.shrink()),
              ),
            ),
          for (final line in p.body.split('\n')) _text(line),
        ]),
      ),
    );
  }
}

/// Written in any language, whatever the app's: each line runs its own way.
Widget _text(String line) => Text(line,
    textAlign: TextAlign.center, textDirection: textDirectionOf(line));

/// By the first letter that has a direction.
TextDirection textDirectionOf(String s) {
  final first = RegExp(r'\p{L}', unicode: true).firstMatch(s)?[0];
  return first != null && !RegExp('[\u0590-\u08FF]').hasMatch(first) ? TextDirection.ltr : TextDirection.rtl;
}
