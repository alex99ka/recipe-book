import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../core/app_info.dart';
import '../core/auth.dart';
import '../core/diagnostics.dart';
import '../core/errors.dart';
import '../core/remote_config.dart';
import '../core/settings_store.dart';
import '../core/undo.dart';
import '../core/update.dart';
import '../core/web_update.dart';
import '../recipes/invite.dart';
import 'home_screen.dart';
import 'popup_dialog.dart';
import 'sign_in_screen.dart';
import 'skeleton.dart';
import '../core/i18n.dart';

/// What the user sees, in order: too old → update; signed out → sign in;
/// blocked → no access; server unreachable on a device never let in → what
/// broke; otherwise the app.
class Gates extends StatefulWidget {
  const Gates({super.key});

  @override
  State<Gates> createState() => _GatesState();
}

class _GatesState extends State<Gates> {
  // Kept, not made per build: a new stream on every rebuild shows the skeleton,
  // rebuilds the access gate, calls /me, notifies, rebuilds… forever.
  final _authChanges = FirebaseAuth.instance.authStateChanges();

  @override
  void initState() {
    super.initState();
    showPopupsAtOpen(context); // before sign-in too
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: RemoteConfig.instance,
        builder: (context, _) {
          if (RemoteConfig.instance.tooOld) return const UpdateRequiredScreen();
          return StreamBuilder<User?>(
            stream: _authChanges,
            builder: (context, snap) {
              if (snap.connectionState == ConnectionState.waiting) {
                return const Scaffold(body: SkeletonList());
              }
              final user = snap.data;
              if (user == null) return const SignInScreen();
              return _AccessGate(key: ValueKey(user.uid), email: user.email);
            },
          );
        },
      );
}

class _AccessGate extends StatefulWidget {
  const _AccessGate({super.key, required this.email});
  final String? email;

  @override
  State<_AccessGate> createState() => _AccessGateState();
}

class _AccessGateState extends State<_AccessGate> {
  late Future<Widget> _allowed = _check();

  @override
  void initState() {
    super.initState();
    AppUndo.instance.clear(); // another account
    pendingInvite.addListener(_onInvite);
    pendingPanelCode.addListener(_onPanel);
  }

  @override
  void dispose() {
    pendingInvite.removeListener(_onInvite);
    pendingPanelCode.removeListener(_onPanel);
    super.dispose();
  }

  /// A link opened while the app runs: accept it, then ask /me again (it
  /// may be what lets this account in).
  void _onInvite() {
    if (pendingInvite.value != null) setState(() => _allowed = _check());
  }

  /// A kitchen screen's QR scanned while the app runs.
  Future<void> _onPanel() async => _say(await linkPendingPanel());

  void _say(String? said) {
    if (said != null && mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(duration: const Duration(seconds: 8), content: Text(said)));
    }
  }

  void _retry() => setState(() => _allowed = _check());

  Future<Widget> _check() async {
    // First: an invite is what lets a newcomer in.
    _say(await acceptPendingInvite());
    Object error;
    try {
      return await _shown(await _ask());
    } on ServerException catch (e) {
      error = e;
      // Signed in once is signed in for good: a refused token gets a fresh one,
      // never the sign-in screen. Only the user's own "יציאה" signs out.
      if (e.status == 401) {
        try {
          await FirebaseAuth.instance.currentUser?.getIdToken(true);
          return await _shown(await _ask());
        } catch (e2) {
          error = e2;
        }
      }
    } catch (e) {
      error = e;
    }
    // Offline: whoever was let in before stays in.
    if (await lastKnownAccess() == true) return const HomeScreen();
    // Never let in here and no answer: not "no access" but which link broke.
    final links = await diagnoseAccess();
    final code = accessCode(links) ?? classify(error);
    recordError(code.code, accessReport(links, error));
    return _UnreachableScreen(code: code, links: links, report: accessReport(links, error), onRetry: _retry);
  }

  Future<Widget> _shown(bool ok) async {
    if (!ok) return const _NoAccessScreen();
    _say(await linkPendingPanel()); // the QR that opened the app
    return const HomeScreen();
  }

  Future<bool> _ask() async {
    final ok = await RemoteConfig.instance.checkAccess(widget.email);
    await rememberAccess(ok);
    AppUpdater.instance?.early =
        RemoteConfig.instance.earlyUser && SettingsStore.instance.beta;
    return ok;
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<Widget>(
        future: _allowed,
        builder: (context, snap) => snap.data ?? const Scaffold(body: SkeletonList()),
      );
}

class _NoAccessScreen extends StatelessWidget {
  const _NoAccessScreen();

  @override
  Widget build(BuildContext context) => Scaffold(
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              const Icon(Icons.lock_outline, size: 48),
              const SizedBox(height: 16),
              Text(t('החשבון {0} חסום באפליקציה הזו (קוד A1).', [FirebaseAuth.instance.currentUser?.email ?? '']),
                  textAlign: TextAlign.center),
              const SizedBox(height: 8),
              Text(t('אם זו טעות, מבקשים מהמנהל לפתוח אותו.'),
                  textAlign: TextAlign.center),
              const SizedBox(height: 24),
              OutlinedButton(
                onPressed: Auth.switchAccount,
                child: Text(t('כניסה עם חשבון אחר')),
              ),
            ]),
          ),
        ),
      );
}

/// The server didn't answer and this device was never let in: each link from
/// here to the server, ✓ or ✗, and the copy that tells Alex exactly which.
class _UnreachableScreen extends StatelessWidget {
  const _UnreachableScreen(
      {required this.code, required this.links, required this.report, required this.onRetry});
  final AppError code;
  final List<(Check, Object?)> links;
  final String report;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                const Icon(Icons.cloud_off, size: 48),
                const SizedBox(height: 16),
                Text(t('{0} (קוד {1})', [t(code.why), code.code]),
                    style: Theme.of(context).textTheme.titleMedium, textAlign: TextAlign.center),
                const SizedBox(height: 8),
                Text(t(code.todo), textAlign: TextAlign.center),
                const SizedBox(height: 16),
                for (final (c, error) in links)
                  ListTile(
                    dense: true,
                    leading: Icon(error == null ? Icons.check_circle : Icons.cancel,
                        color: error == null ? Theme.of(context).colorScheme.primary : Theme.of(context).colorScheme.error),
                    title: Text(c.label),
                    subtitle: error == null ? null : Text(c.value, maxLines: 3, overflow: TextOverflow.ellipsis),
                  ),
                const SizedBox(height: 16),
                Wrap(spacing: 8, runSpacing: 8, alignment: WrapAlignment.center, children: [
                  FilledButton(onPressed: onRetry, child: Text(t('נסו שוב'))),
                  OutlinedButton.icon(
                    icon: const Icon(Icons.copy),
                    label: Text(t('העתקת הפרטים למנהל')),
                    onPressed: () {
                      Clipboard.setData(ClipboardData(text: report));
                      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(t('הועתק. שולחים למנהל בוואטסאפ'))));
                    },
                  ),
                  TextButton(onPressed: Auth.switchAccount, child: Text(t('כניסה עם חשבון אחר'))),
                ]),
              ]),
            ),
          ),
        ),
      );
}

/// Below config/app.minVersion: nothing else works until the update is in.
class UpdateRequiredScreen extends StatelessWidget {
  const UpdateRequiredScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final updater = AppUpdater.instance;
    final message = RemoteConfig.instance.message;
    return Scaffold(
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: ListenableBuilder(
            listenable: Listenable.merge([updater, WebUpdate.instance]),
            builder: (context, _) => Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.system_update, size: 48),
                const SizedBox(height: 16),
                Text(t('צריך לעדכן כדי להמשיך (קוד U4)'),
                    style: Theme.of(context).textTheme.titleLarge),
                const SizedBox(height: 8),
                Text(message.isEmpty
                    ? t('הגרסה {0} ישנה מדי. הנתונים נשמרים.', [AppInfo.version])
                    : message, textAlign: TextAlign.center),
                const SizedBox(height: 24),
                if (updater?.progress != null)
                  LinearProgressIndicator(value: updater!.progress)
                else
                  FilledButton(
                    onPressed: () async {
                      if (updater == null) return WebUpdate.instance.apply();
                      if (updater.available == null) await updater.check();
                      await updater.install();
                    },
                    child: Text(t('עדכון עכשיו')),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
