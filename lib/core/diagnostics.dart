import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../config.dart';
import 'app_info.dart';
import 'errors.dart';
import 'server.dart';
import 'i18n.dart';

/// One line of Settings › "מצב המערכת". [ok] null = not applicable.
class Check {
  const Check(this.label, this.value, {this.ok});
  final String label;
  final String value;
  final bool? ok;

  @override
  String toString() => '$label: $value';
}

/// Every check names what it looked at, so "something is wrong" becomes
/// "the server's backup is two days old" (the budget app's lesson: a vague
/// "offline" hid three different faults).
Future<List<Check>> runDiagnostics() async {
  final user = FirebaseAuth.instance.currentUser;
  final prefs = await SharedPreferences.getInstance();
  final lastUpdate = prefs.getString('update_last_check')?.split('|');
  final checks = <Check>[
    Check(t('גרסה'), '${AppInfo.versionLabel} · ${AppInfo.platform}'),
    Check(t('חשבון'), user?.email ?? t('לא מחובר'), ok: user != null),
    Check(
      t('בדיקת עדכונים אחרונה'),
      lastUpdate == null
          ? t('עוד לא נבדק')
          : '${lastUpdate.first.substring(0, 16).replaceFirst('T', ' ')} · ${lastUpdate.last}',
    ),
  ];

  if (hasServer) {
    try {
      final h = await server('GET', '/health');
      checks.add(Check(t('השרת בבית'), t('עונה'), ok: true));
      final backup = h['last_backup'] as String?;
      // The Pi's nightly Drive backup (backup.py) records it; null on an older server.
      if (backup != null) {
        final fresh = DateTime.now().difference(DateTime.parse(backup)).inHours < 36;
        checks.add(Check(t('גיבוי אחרון'), backup.substring(0, 16), ok: fresh));
      }
    } catch (e) {
      final error = classify(e);
      checks.add(Check(t('השרת בבית'), t('{0} (קוד {1})', [t(error.why), error.code]), ok: false));
    }
  }

  final errors = await recentErrors();
  checks.add(Check(t('שגיאות אחרונות'),
      errors.isEmpty ? t('אין') : t('{0}, האחרונה: {1}', [errors.length, errors.first]),
      ok: errors.isEmpty ? true : null));
  return checks;
}

/// When /me fails on a device that was never let in: each link between here
/// and the server, tried in order, so the screen names the one that broke.
/// On the web the browser hides why a request failed ("Failed to fetch" for a
/// blocked address, no DNS or a refused origin alike); the order tells.
/// [error] holds the failure itself, for [accessCode].
Future<List<(Check, Object?)>> diagnoseAccess() async {
  Future<(Check, Object?)> link(String label, Future<void> Function() run) async {
    try {
      await run().timeout(const Duration(seconds: 15));
      return (Check(label, t('תקין'), ok: true), null);
    } catch (e) {
      return (Check(label, '$e', ok: false), e);
    }
  }

  // Plain http, not server(): that turns every network failure into N1 and loses the cause.
  Future<void> get(Uri uri, [Map<String, String> headers = const {}]) async {
    final res = await http.get(uri, headers: headers);
    if (res.statusCode >= 400) throw ServerException(res.statusCode, 'HTTP ${res.statusCode}');
  }

  final stamp = DateTime.now().millisecondsSinceEpoch;
  String? token;
  return [
    // The web app's own site answers whenever there is internet (no CORS).
    await link(t('אינטרנט'), () => get(kIsWeb
        ? Uri.base.resolve('version.json?t=$stamp')
        : Uri.parse('https://clients3.google.com/generate_204'))),
    await link(t('כניסה עם Google'), () async {
      token = await FirebaseAuth.instance.currentUser?.getIdToken(true);
      if (token == null) throw Errors.signedOut;
    }),
    // Public, no headers: fails only when this device can't reach the Pi at all.
    await link(t('השרת בבית'), () => get(Uri.parse('${AppConfig.serverUrl}/app-config?t=$stamp'))),
    await link(t('החשבון בשרת'), () => get(Uri.parse('${AppConfig.serverUrl}/me'),
        {if (token != null) 'Authorization': 'Bearer $token'})),
  ];
}

/// The first broken link as the app's error code; null when every link works.
AppError? accessCode(List<(Check, Object?)> links) {
  for (final (i, (_, error)) in links.indexed) {
    if (error == null) continue;
    return switch (i) {
      0 => Errors.noConnection,
      2 => Errors.serverUnreachable,
      _ => classify(error),
    };
  }
  return null;
}

/// What "העתקה" copies for Alex: every link, the address, the device and the time.
String accessReport(List<(Check, Object?)> links, Object firstError) => [
      t('קוד {0} · גרסה {1} · {2}', [
        (accessCode(links) ?? classify(firstError)).code,
        '${AppInfo.versionLabel} · ${AppInfo.platform}',
        DateTime.now().toString().substring(0, 16),
      ]),
      FirebaseAuth.instance.currentUser?.email ?? '',
      if (kIsWeb) Uri.base.origin,
      AppConfig.serverUrl,
      t('ניסיון ראשון: {0}', [firstError]),
      for (final (c, error) in links) '${error == null ? '✓' : '✗'} $c',
    ].where((l) => l.isNotEmpty).join('\n');
