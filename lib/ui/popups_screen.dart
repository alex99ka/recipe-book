import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/i18n.dart';
import '../recipes/api.dart';
import 'recipe_widgets.dart';
import 'skeleton.dart';

/// The admin's pop-ups: messages both apps show at open between two dates
/// (a holiday greeting, a server shutdown). The server lets only the admin write them.
class PopupsScreen extends StatefulWidget {
  const PopupsScreen({super.key});

  @override
  State<PopupsScreen> createState() => _PopupsScreenState();
}

String _day(DateTime d) => '${d.day}/${d.month}/${d.year}';

String _apps(Popup p) => switch (p.apps.toSet()) {
      final s when s.length > 1 => t('בשתי האפליקציות'),
      final s when s.contains('todo') => t('רק במשימות'),
      _ => t('רק בספר המתכונים'),
    };

class _PopupsScreenState extends State<PopupsScreen> {
  List<Popup>? _popups;
  Object? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final p = await Api.allPopups();
      if (mounted) setState(() { _popups = p; _error = null; });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _edit([Popup? p]) async {
    final saved = await Navigator.push<bool>(
      context,
      MaterialPageRoute(builder: (_) => _PopupEditor(p)),
    );
    if (saved == true) await _load();
  }

  Future<void> _delete(Popup p) async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await Api.deletePopup(p.id);
      await _load();
      messenger.showSnackBar(SnackBar(
        content: Text(t('ההודעה נמחקה')),
        action: SnackBarAction(
          label: t('ביטול'),
          onPressed: () async {
            try {
              await Api.addPopup(p.title, p.body, p.apps.toSet(), p.start, p.end);
              await _load();
            } catch (e) {
              showError(messenger, e, t('ההודעה לא שוחזרה'));
            }
          },
        ),
      ));
    } catch (e) {
      showError(messenger, e, t('ההודעה לא נמחקה'));
    }
  }

  @override
  Widget build(BuildContext context) {
    final popups = _popups;
    final muted = TextStyle(color: Theme.of(context).colorScheme.onSurfaceVariant);
    final today = DateUtils.dateOnly(DateTime.now());
    return Scaffold(
      appBar: AppBar(title: Text(t('הודעות קופצות'))),
      floatingActionButton: FloatingActionButton.extended(
        icon: const Icon(Icons.add),
        label: Text(t('הודעה חדשה')),
        onPressed: () => _edit(),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: _error != null && popups == null
            ? ListView(children: [LoadError(_error!, retry: _load)])
            : popups == null
                ? const SkeletonList(rows: 3, leading: false)
                : ListView(padding: const EdgeInsets.only(bottom: 88), children: [
                    Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text(
                        t('כל הודעה מופיעה כשפותחים את האפליקציה, מתאריך ההתחלה עד סוף תאריך הסיום. כמה הודעות מופיעות אחת אחרי השנייה.'),
                        style: muted,
                      ),
                    ),
                    for (final p in popups)
                      ListTile(
                        leading: Icon(
                          p.end.isBefore(today)
                              ? Icons.history
                              : p.start.isAfter(today)
                                  ? Icons.schedule
                                  : Icons.campaign_outlined,
                        ),
                        title: Text(p.title.isEmpty ? p.body : p.title, maxLines: 2, overflow: TextOverflow.ellipsis),
                        subtitle: Text(
                          '${_day(p.start)} – ${_day(p.end)} · ${_apps(p)}',
                          style: muted,
                        ),
                        onTap: () => _edit(p),
                        trailing: IconButton(
                          tooltip: t('מחיקת ההודעה'),
                          icon: const Icon(Icons.delete_outline),
                          onPressed: () => _delete(p),
                        ),
                      ),
                    if (popups.isEmpty) Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text(t('עוד אין הודעות.'), style: muted),
                    ),
                  ]),
      ),
    );
  }
}

/// A new pop-up, or [popup] to change.
class _PopupEditor extends StatefulWidget {
  const _PopupEditor(this.popup);
  final Popup? popup;

  @override
  State<_PopupEditor> createState() => _PopupEditorState();
}

class _PopupEditorState extends State<_PopupEditor> {
  late final _title = TextEditingController(text: widget.popup?.title ?? '');
  late final _body = TextEditingController(text: widget.popup?.body ?? '');
  late Set<String> _apps = widget.popup?.apps.toSet() ?? {'recipe', 'todo'};
  late DateTimeRange _range = widget.popup == null
      ? DateTimeRange(start: DateUtils.dateOnly(DateTime.now()), end: DateUtils.dateOnly(DateTime.now()))
      : DateTimeRange(start: widget.popup!.start, end: widget.popup!.end);
  bool _saving = false;

  @override
  void dispose() {
    _title.dispose();
    _body.dispose();
    super.dispose();
  }

  Future<void> _pickDates() async {
    final now = DateUtils.dateOnly(DateTime.now());
    final r = await showDateRangePicker(
      context: context,
      initialDateRange: _range,
      firstDate: _range.start.isBefore(now) ? _range.start : now,
      lastDate: now.add(const Duration(days: 730)),
    );
    if (r != null) setState(() => _range = r);
  }

  Future<void> _save() async {
    final messenger = ScaffoldMessenger.of(context);
    final nav = Navigator.of(context);
    setState(() => _saving = true);
    try {
      final (title, body) = (_title.text.trim(), _body.text.trim());
      final p = widget.popup;
      if (p == null) {
        await Api.addPopup(title, body, _apps, _range.start, _range.end);
      } else {
        await Api.editPopup(p.id, title, body, _apps, _range.start, _range.end);
      }
      nav.pop(true);
    } catch (e) {
      showError(messenger, e, t('ההודעה לא נשמרה'));
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ready = _body.text.trim().isNotEmpty && _apps.isNotEmpty && !_saving;
    Widget app(String key, String label) => CheckboxListTile(
          title: Text(label),
          value: _apps.contains(key),
          onChanged: (on) => setState(() => _apps = on == true ? {..._apps, key} : ({..._apps}..remove(key))),
        );
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.popup == null ? t('הודעה חדשה') : t('עריכת הודעה')),
        actions: [
          TextButton(onPressed: ready ? _save : null, child: Text(t('שמירה'))),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          TextField(
            controller: _title,
            maxLength: 100,
            decoration: InputDecoration(labelText: t('כותרת (לא חובה)')),
          ),
          TextField(
            controller: _body,
            maxLength: 2000,
            minLines: 3,
            maxLines: 10,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(labelText: t('הטקסט')),
          ),
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.date_range),
            title: Text('${_day(_range.start)} – ${_day(_range.end)}'),
            subtitle: Text(t('מתי היא מופיעה (כולל שני התאריכים)')),
            onTap: _pickDates,
          ),
          app('recipe', t('ספר המתכונים')),
          app('todo', t('המשימות')),
          if (_apps.isEmpty)
            Text(t('בחרו לפחות אפליקציה אחת.'), style: TextStyle(color: Theme.of(context).colorScheme.error)),
        ],
      ),
    );
  }
}
