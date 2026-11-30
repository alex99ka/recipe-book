import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../core/errors.dart';
import '../recipes/api.dart';
import 'pick.dart';
import 'recipe_widgets.dart';
import 'skeleton.dart';
import '../core/i18n.dart';

/// The kitchen's e-ink screen: link it to this book with the code it shows,
/// see its battery, set how it draws, and pick the calendars its idle page lists.
class PanelScreen extends StatefulWidget {
  const PanelScreen({super.key});

  @override
  State<PanelScreen> createState() => _PanelScreenState();
}

class _PanelScreenState extends State<PanelScreen> {
  PanelInfo? _panel;
  List<CalendarFeed>? _calendars;
  Object? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  ScaffoldMessengerState get _messenger => ScaffoldMessenger.of(context);

  Future<void> _load() async {
    try {
      final panel = await Api.panel();
      final calendars = panel.state == PanelState.mine ? await Api.calendars() : null;
      if (mounted) setState(() { _panel = panel; _calendars = calendars; _error = null; });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  /// One text field in a dialog; null when cancelled or left empty.
  Future<String?> _ask(String title, String ok,
      {String? hint, String? help, String initial = '', TextInputType? type, int? maxLength}) async {
    final c = TextEditingController(text: initial);
    final v = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: TextField(
          controller: c,
          autofocus: true,
          keyboardType: type,
          maxLength: maxLength,
          textDirection: type == TextInputType.url ? TextDirection.ltr : null,
          decoration: InputDecoration(hintText: hint, helperText: help, helperMaxLines: 3),
          onSubmitted: (v) => Navigator.pop(ctx, v),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(t('ביטול'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, c.text), child: Text(ok)),
        ],
      ),
    );
    return v == null || v.trim().isEmpty ? null : v.trim();
  }

  Future<bool> _confirm(String title, String body, String ok) async =>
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
      ) ==
      true;

  Future<void> _link() async {
    final code = await _ask(t('חיבור המסך'), t('חיבור'), hint: t('הקוד שעל המסך'), type: TextInputType.number);
    if (code == null) return;
    try {
      await Api.linkPanel(code);
      _messenger.showSnackBar(SnackBar(content: Text(t('המסך מחובר. בלחיצה הבאה הוא יציג את הספר.'))));
      await _load();
    } catch (e) {
      showError(_messenger, e, t('המסך לא חובר'));
    }
  }

  Future<void> _unlink() async {
    if (!await _confirm(t('לנתק את המסך?'),
        t('עד שיחובר שוב, המסך יציג רק קוד חיבור. היומנים נשמרים אם תחברו אותו שוב לספר הזה.'), t('ניתוק'))) {
      return;
    }
    try {
      await Api.unlinkPanel();
      await _load();
    } catch (e) {
      showError(_messenger, e, t('המסך לא נותק'));
    }
  }

  Future<void> _style({
    String? font,
    String? scale,
    Map<String, String>? display,
  }) async {
    setState(() => _busy = true);
    try {
      final p = await Api.setPanelStyle(
        font: font,
        scale: scale,
        display: display,
      );
      if (mounted) setState(() => _panel = p);
      _messenger.showSnackBar(SnackBar(content: Text(t('התצוגה עודכנה. היא תופיע בלחיצה הבאה על כפתור במסך.'))));
    } catch (e) {
      showError(_messenger, e, t('התצוגה לא עודכנה'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _showIdle() async {
    try {
      await Api.showIdle();
      await _load();
    } catch (e) {
      showError(_messenger, e, t('מסך המנוחה לא הוזמן'));
    }
  }

  /// Text or a photo for a whole number of seconds or minutes, then the panel
  /// goes back to the recipe or calendar it had.
  Future<void> _message() async {
    final text = TextEditingController();
    final amount = TextEditingController(text: '30');
    var minutes = false;
    Picked? photo;
    final send = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) {
          final n = int.tryParse(amount.text) ?? 0;
          final secs = minutes ? n * 60 : n;
          final ok = secs >= 5 && secs <= 86400 && (photo != null || text.text.trim().isNotEmpty);
          return AlertDialog(
            title: Text(t('הודעה במסך')),
            content: SingleChildScrollView(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                if (photo == null)
                  TextField(
                    controller: text,
                    autofocus: true,
                    minLines: 1,
                    maxLines: 4,
                    maxLength: 500,
                    decoration: InputDecoration(hintText: t('מה לכתוב על המסך')),
                    onChanged: (_) => set(() {}),
                  ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.image_outlined),
                  title: Text(photo == null ? t('או תמונה') : photo!.$2),
                  subtitle: Text(t('בשחור-לבן, 800×480; נכנסת שלמה, עם שוליים לבנים')),
                  trailing: photo == null ? null : const Icon(Icons.close),
                  onTap: () async {
                    if (photo != null) return set(() => photo = null);
                    final p = await pickPhoto(ctx);
                    if (p != null) set(() => photo = p);
                  },
                ),
                Row(children: [
                  Expanded(
                    child: TextField(
                      controller: amount,
                      keyboardType: TextInputType.number,
                      inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                      decoration: InputDecoration(labelText: t('למשך')),
                      onChanged: (_) => set(() {}),
                    ),
                  ),
                  const SizedBox(width: 12),
                  DropdownButton<bool>(
                    value: minutes,
                    items: [
                      DropdownMenuItem(value: false, child: Text(t('שניות'))),
                      DropdownMenuItem(value: true, child: Text(t('דקות'))),
                    ],
                    onChanged: (v) => set(() => minutes = v!),
                  ),
                ]),
                if (n > 0 && !(secs >= 5 && secs <= 86400))
                  Text(t('בין 5 שניות ל-24 שעות'), style: TextStyle(color: Theme.of(ctx).colorScheme.error)),
              ]),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: Text(t('ביטול'))),
              FilledButton(onPressed: ok ? () => Navigator.pop(ctx, true) : null, child: Text(t('שליחה'))),
            ],
          );
        },
      ),
    );
    if (send != true) return;
    final n = int.parse(amount.text);
    setState(() => _busy = true);
    try {
      await Api.panelMessage(minutes ? n * 60 : n, text: photo == null ? text.text.trim() : null, photo: photo);
      _messenger.showSnackBar(SnackBar(content: Text(t('ההודעה תופיע כשהמסך יתעורר: בלחיצה על כפתור, או תוך חצי שעה.'))));
      await _load();
    } catch (e) {
      showError(_messenger, e, t('ההודעה לא נשלחה'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cancelMessage() async {
    try {
      await Api.cancelPanelMessage();
      await _load();
    } catch (e) {
      showError(_messenger, e, t('ההודעה לא בוטלה'));
    }
  }

  Future<void> _addCalendar() async {
    final url = await _ask(t('הוספת יומן'), t('הבא'),
        hint: t('כתובת ICS (https://… או webcal://…)'),
        help: t('ביומן Google: הגדרות היומן ← "כתובת סודית בפורמט iCal".'),
        type: TextInputType.url);
    if (url == null || !mounted) return;
    final name = await _ask(t('שם היומן'), t('הוספה'), hint: t('שם קצר, למשל: עבודה'), maxLength: 40) ?? '';
    setState(() => _busy = true);
    try {
      final upcoming = await Api.addCalendar(url, name);
      _messenger.showSnackBar(SnackBar(content: Text(t('היומן נוסף: {0} אירועים בחודש הקרוב', [upcoming]))));
      final list = await Api.calendars();
      if (mounted) setState(() => _calendars = list);
    } catch (e) {
      showError(_messenger, e, t('היומן לא נוסף'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _rename(CalendarFeed c) async {
    final name = await _ask(t('שם היומן'), t('שמירה'), initial: c.name, maxLength: 40);
    if (name == null || name == c.name) return;
    try {
      await Api.renameCalendar(c.index, name);
      await _load();
    } catch (e) {
      showError(_messenger, e, t('השם לא נשמר'));
    }
  }

  Future<void> _remove(CalendarFeed c) async {
    if (!await _confirm(t('להסיר את „{0}”?', [c.name]), t('היומן עצמו לא נמחק, הוא רק לא יופיע במסך.'), t('הסרה'))) {
      return;
    }
    try {
      await Api.deleteCalendar(c.index);
      await _load(); // indexes shift after a removal
    } catch (e) {
      showError(_messenger, e, t('היומן לא הוסר'));
    }
  }

  /// Each screen setting: its name, icon and how each value reads.
  static Map<String, (String, IconData, Map<String, String>)> get _settings => {
    'layout': (
      t('סידור המתכון'),
      Icons.view_column_outlined,
      {'columns': t('מצרכים לצד ההוראות'), 'stacked': t('מצרכים מעל ההוראות')},
    ),
    'spacing': (
      t('מרווח בין השורות'),
      Icons.format_line_spacing,
      {'compact': t('צפוף'), 'normal': t('רגיל'), 'airy': t('מרווח')},
    ),
    'meta': (
      t('שורת מנות וזמן'),
      Icons.timer_outlined,
      {'on': t('מוצגת'), 'off': t('מוסתרת')},
    ),
    'numbers': (
      t('מספור הצעדים'),
      Icons.format_list_numbered,
      {'on': t('צעדים ממוספרים'), 'off': t('נקודות')},
    ),
    'idle_after': (
      t('מעבר למסך המנוחה'),
      Icons.bedtime_outlined,
      {
        '30': t('אחרי חצי שעה'),
        '60': t('אחרי שעה'),
        '90': t('אחרי שעה וחצי'),
        '120': t('אחרי שעתיים'),
        '180': t('אחרי שלוש שעות'),
        'never': t('אף פעם, רק בבקשה'),
      },
    ),
    'days': (
      t('ימים ביומן'),
      Icons.date_range_outlined,
      {
        for (final d in ['1', '2', '3', '4', '5', '6', '7'])
          d: d == '1' ? t('היום בלבד') : t('{0} ימים', [d]),
      },
    ),
    'weather': (
      t('מזג האוויר במסך המנוחה'),
      Icons.wb_sunny_outlined,
      {'on': t('מוצג'), 'off': t('מוסתר')},
    ),
    'battery': (
      t('הסוללה במסך המנוחה'),
      Icons.battery_std_outlined,
      {'on': t('מוצגת'), 'off': t('מוסתרת')},
    ),
  };

  /// The second tab: how the screen draws a recipe and its rest page.
  List<Widget> _displayTab(PanelInfo panel) {
    final sections = [
      (t('המתכון'), ['layout', 'spacing', 'meta', 'numbers']),
      (t('מסך המנוחה'), ['idle_after', 'days', 'weather', 'battery']),
    ];
    final options = panel.displayOptions;
    return [
      ListTile(
        leading: const Icon(Icons.font_download_outlined),
        title: Text(t('גופן')),
        trailing: DropdownButton<String>(
          value: panel.fonts.any((f) => f.key == panel.font)
              ? panel.font
              : null,
          items: [
            for (final f in panel.fonts)
              DropdownMenuItem(value: f.key, child: Text(f.label)),
          ],
          onChanged: _busy ? null : (v) => _style(font: v),
        ),
      ),
      ListTile(
        leading: const Icon(Icons.format_size),
        title: Text(t('גודל הטקסט במסך')),
        trailing: DropdownButton<String>(
          value: panel.scales.any((f) => f.key == panel.scale)
              ? panel.scale
              : null,
          items: [
            for (final f in panel.scales)
              DropdownMenuItem(value: f.key, child: Text(f.label)),
          ],
          onChanged: _busy ? null : (v) => _style(scale: v),
        ),
      ),
      for (final (title, keys) in sections) ...[
        const Divider(),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Text(title, style: Theme.of(context).textTheme.titleMedium),
        ),
        for (final key in keys)
          if (_settings[key] case (final name, final icon, final labels)?
              when options.containsKey(key))
            ListTile(
              leading: Icon(icon),
              title: Text(name),
              trailing: DropdownButton<String>(
                value: panel.display[key],
                items: [
                  for (final v in options[key]!)
                    DropdownMenuItem(value: v, child: Text(labels[v] ?? v)),
                ],
                onChanged: _busy ? null : (v) => _style(display: {key: v!}),
              ),
            ),
      ],
      Padding(
        padding: const EdgeInsets.all(16),
        child: Text(
          t('השינויים מופיעים בלחיצה הבאה על כפתור במסך.'),
          style: TextStyle(
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
      ),
    ];
  }

  @override
  Widget build(BuildContext context) {
    final panel = _panel;
    if (panel != null &&
        panel.state == PanelState.mine &&
        panel.displayOptions.isNotEmpty) {
      return DefaultTabController(
        length: 2,
        child: Scaffold(
          appBar: AppBar(
            title: Text(t('המסך')),
            bottom: TabBar(
              tabs: [
                Tab(text: t('המסך')),
                Tab(text: t('הגדרות תצוגה')),
              ],
            ),
          ),
          body: TabBarView(
            children: [
              _body(panel, withStyle: false),
              RefreshIndicator(
                onRefresh: _load,
                child: ListView(children: _displayTab(panel)),
              ),
            ],
          ),
        ),
      );
    }
    return Scaffold(
      appBar: AppBar(title: Text(t('המסך'))),
      body: _body(panel, withStyle: true),
    );
  }

  /// The first tab (or the whole screen on a server without screen settings).
  Widget _body(PanelInfo? panel, {required bool withStyle}) {
    final muted = TextStyle(
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
    Widget note(String text) => Padding(
      padding: const EdgeInsets.all(16),
      child: Text(text, style: muted),
    );
    return _error != null && panel == null
        ? Center(child: LoadError(_error!, retry: _load))
        : panel == null
        ? const SkeletonList(rows: 3)
        : RefreshIndicator(
            onRefresh: _load,
            child: ListView(
              children: [
                if (panel.state == PanelState.mine) ...[
                  note(
                    t('המסך מחובר לספר הזה. היומנים מופיעים במסך המנוחה שלו.'),
                  ),
                  ListTile(
                    leading: Icon(_batteryIcon(panel.batteryPct)),
                    title: Text(
                      panel.batteryPct == null
                          ? t('סוללה: עוד לא דווחה')
                          : t('סוללה: {0}%', [panel.batteryPct]),
                    ),
                    subtitle: Text(
                      [
                        if (panel.chargedAt case final c?)
                          t('נטען לאחרונה ב-{0}', [_day(c)]),
                        switch ((panel.daysLeft, panel.emptyAt)) {
                          (final d?, final e?) => t(
                            'לטעון בעוד כ-{0} ימים (בסביבות {1})',
                            [d.round(), _day(e)],
                          ),
                          _ => t('עוד אין מספיק קריאות כדי להעריך מתי לטעון'),
                        },
                        if (panel.lastSeen case final l?)
                          t('התעורר לאחרונה ב-{0}', [_when(l)]),
                      ].join('\n'),
                    ),
                    isThreeLine: true,
                  ),
                  if (withStyle) ..._displayTab(panel).take(2),
                  ListTile(
                    leading: const Icon(Icons.event_note_outlined),
                    title: Text(t('להציג את מסך המנוחה')),
                    subtitle: Text(
                      panel.idleQueued
                          ? t('יוצג כשהמסך יתעורר בפעם הבאה')
                          : t('השעה, היומנים ומזג האוויר, במקום המתכון'),
                    ),
                    onTap: panel.idleQueued ? null : _showIdle,
                  ),
                  ListTile(
                    leading: const Icon(Icons.chat_outlined),
                    title: Text(t('הודעה במסך')),
                    subtitle: Text(switch ((panel.messageState, panel.messageUntil)) {
                      ('queued', _) => t('ממתינה: תופיע כשהמסך יתעורר'),
                      ('shown', final u?) => t('על המסך עד {0}, ואז חוזר למה שהיה', [_when(u)]),
                      _ => t('טקסט או תמונה לזמן קצוב, ואז חוזר למה שהיה'),
                    }),
                    trailing: panel.messageState == 'queued'
                        ? IconButton(
                            icon: const Icon(Icons.close),
                            tooltip: t('ביטול ההודעה'),
                            onPressed: _cancelMessage,
                          )
                        : null,
                    onTap: _busy ? null : _message,
                  ),
                  const Divider(),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: Text(
                      t('יומנים'),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  for (final c in _calendars ?? <CalendarFeed>[])
                    ListTile(
                      leading: const Icon(Icons.calendar_month_outlined),
                      title: Text(c.name),
                      subtitle: Text(switch (c.upcoming) {
                        null =>
                          c.error.isEmpty
                              ? t('לא הצלחתי לקרוא את היומן')
                              : c.error,
                        0 => t('אין אירועים בחודש הקרוב · {0}', [c.host]),
                        final n => t('{0} אירועים בחודש הקרוב · {1}', [
                          n,
                          c.host,
                        ]),
                      }),
                      trailing: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          IconButton(
                            tooltip: t('שינוי שם {0}', [c.name]),
                            icon: const Icon(Icons.edit_outlined),
                            onPressed: () => _rename(c),
                          ),
                          IconButton(
                            tooltip: t('הסרת {0}', [c.name]),
                            icon: const Icon(Icons.delete_outline),
                            onPressed: () => _remove(c),
                          ),
                        ],
                      ),
                    ),
                  if (_calendars?.isEmpty ?? false) note(t('עוד אין יומנים.')),
                  ListTile(
                    leading: _busy
                        ? const SizedBox.square(
                            dimension: 20,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.add),
                    title: Text(t('הוספת יומן')),
                    onTap: _busy ? null : _addCalendar,
                  ),
                  Padding(
                    padding: const EdgeInsets.all(16),
                    child: OutlinedButton.icon(
                      icon: const Icon(Icons.link_off),
                      label: Text(t('ניתוק המסך מהספר')),
                      onPressed: _unlink,
                    ),
                  ),
                ] else ...[
                  note(
                    panel.state == PanelState.taken
                        ? t(
                            'המסך מחובר כרגע לספר אחר. כדי לחבר אותו לכאן, לוחצים על הכפתור הראשון במסך 8 שניות: הוא עובר למצב חיבור.',
                          )
                        : t(
                            'המסך במצב חיבור: הוא מציג קוד QR וקוד בן 6 ספרות, שתקפים לחצי שעה. סורקים את הקוד במצלמה, או מקלידים את המספר כאן. מסך מחובר עובר למצב חיבור בלחיצה של 8 שניות על הכפתור הראשון.',
                          ),
                  ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: FilledButton.icon(
                      icon: const Icon(Icons.link),
                      label: Text(t('חיבור מסך עם קוד')),
                      onPressed: _link,
                    ),
                  ),
                ],
              ],
            ),
          );
  }
}

IconData _batteryIcon(int? pct) => switch (pct) {
      null => Icons.battery_unknown_outlined,
      < 15 => Icons.battery_alert,
      < 40 => Icons.battery_2_bar,
      < 75 => Icons.battery_4_bar,
      _ => Icons.battery_full,
    };

String _day(DateTime d) => '${d.day}/${d.month}';
String _when(DateTime d) => '${_day(d)} ${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
