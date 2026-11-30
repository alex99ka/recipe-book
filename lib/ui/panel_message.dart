
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../core/errors.dart';
import '../core/i18n.dart';
import '../recipes/api.dart';
import 'mask_editor.dart';
import 'photo_frame.dart';
import 'pick.dart';

/// Text (font, size, bold) or a photo for the kitchen panel, with a preview of
/// exactly what it will draw, for a whole number of seconds or minutes.
/// Pops true once sent.
class PanelMessageScreen extends StatefulWidget {
  const PanelMessageScreen({super.key, required this.panel});

  final PanelInfo panel;

  @override
  State<PanelMessageScreen> createState() => _PanelMessageScreenState();
}

/// Largest size in px; the text shrinks below it when it doesn't fit. 0 = as large as fits.
const _sizes = [0, 40, 60, 80, 100, 130];

class _PanelMessageScreenState extends State<PanelMessageScreen> {
  final _text = TextEditingController();
  final _amount = TextEditingController(text: '30');
  late String _font = widget.panel.font;
  int _size = 0;
  bool _bold = true;
  String? _crop;
  bool _nobg = false;
  Uint8List? _mask;   // fixed by hand; null: the server's guess
  bool _minutes = false;
  (List<int>, String)? _photo;
  Uint8List? _preview;
  bool _busy = false;

  PanelText get _msg => PanelText(text: _text.text, photo: _photo, font: _font, size: _size, bold: _bold, crop: _crop, nobg: _nobg, mask: _nobg ? _mask : null);
  int get _seconds => (int.tryParse(_amount.text) ?? 0) * (_minutes ? 60 : 1);
  bool get _durationOk => _seconds >= 5 && _seconds <= 86400;

  /// Any change makes the preview stale.
  void _changed(VoidCallback f) => setState(() {
        f();
        _preview = null;
      });

  String _sizeLabel(int px) => switch (px) {
        0 => t('אוטומטי: הכי גדול שנכנס'),
        40 => t('קטן'),
        60 => t('בינוני'),
        80 => t('גדול'),
        100 => t('גדול מאוד'),
        _ => t('ענק'),
      };

  Future<void> _run(Future<void> Function() f, String failed) async {
    setState(() => _busy = true);
    try {
      await f();
    } catch (e) {
      if (mounted) showError(ScaffoldMessenger.of(context), e, failed);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _showPreview() => _run(() async {
        final png = await Api.previewPanelMessage(_msg);
        if (mounted) setState(() => _preview = png);
      }, t('התצוגה המקדימה נכשלה'));

  /// The server's guess (or the last fix) to paint on; the result replaces it.
  Future<void> _editMask() => _run(() async {
        final photo = _photo!;
        final mask = _mask ?? await Api.panelPhotoMask(photo);
        if (!mounted) return;
        final fixed = await Navigator.push<Uint8List>(context,
            MaterialPageRoute(builder: (_) => MaskEditorScreen(photo: Uint8List.fromList(photo.$1), mask: mask)));
        if (fixed != null && mounted) _changed(() => _mask = fixed);
      }, t('לא הצלחתי להכין את הרקע'));

  Future<void> _send() => _run(() async {
        await Api.panelMessage(_seconds, _msg);
        if (mounted) Navigator.pop(context, true);
      }, t('ההודעה לא נשלחה'));

  @override
  Widget build(BuildContext context) {
    final fonts = widget.panel.fonts;
    final ready = !_msg.isEmpty && _durationOk && !_busy;
    return Scaffold(
      appBar: AppBar(title: Text(t('הודעה במסך'))),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          AspectRatio(
            aspectRatio: 800 / 480,
            child: DecoratedBox(
              decoration: BoxDecoration(border: Border.all(color: Theme.of(context).dividerColor)),
              child: _preview != null
                  ? Image.memory(_preview!, fit: BoxFit.contain, filterQuality: FilterQuality.none)
                  : Center(
                      child: _busy
                          ? const CircularProgressIndicator()
                          : TextButton.icon(
                              icon: const Icon(Icons.visibility_outlined),
                              label: Text(t('תצוגה מקדימה')),
                              onPressed: _msg.isEmpty ? null : _showPreview,
                            ),
                    ),
            ),
          ),
          const SizedBox(height: 16),
          if (_photo == null) ...[
            TextField(
              controller: _text,
              minLines: 2,
              maxLines: 5,
              maxLength: 500,
              decoration: InputDecoration(labelText: t('מה לכתוב על המסך'), border: const OutlineInputBorder()),
              onChanged: (_) => _changed(() {}),
            ),
            if (fonts.isNotEmpty)
              DropdownButtonFormField<String>(
                initialValue: fonts.any((f) => f.key == _font) ? _font : fonts.first.key,
                decoration: InputDecoration(labelText: t('גופן')),
                items: [for (final f in fonts) DropdownMenuItem(value: f.key, child: Text(f.label))],
                onChanged: (v) => _changed(() => _font = v!),
              ),
            DropdownButtonFormField<int>(
              initialValue: _size,
              decoration: InputDecoration(
                labelText: t('גודל'),
                helperText: t('טקסט ארוך מוקטן עד שהוא נכנס'),
              ),
              items: [for (final s in _sizes) DropdownMenuItem(value: s, child: Text(_sizeLabel(s)))],
              onChanged: (v) => _changed(() => _size = v!),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(t('מודגש')),
              value: _bold,
              onChanged: (v) => _changed(() => _bold = v),
            ),
          ],
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.image_outlined),
            title: Text(_photo == null ? t('או תמונה במקום טקסט') : _photo!.$2),
            subtitle: Text(t('כל תמונה, בשחור-לבן, 800×480')),
            trailing: _photo == null ? null : const Icon(Icons.close),
            onTap: () async {
              if (_photo != null) {
                return _changed(() {
                  _photo = null;
                  _crop = null;
                  _mask = null;
                });
              }
              final p = await pickPhoto(context);
              if (p != null) {
                _changed(() {
                  _photo = p;
                  _crop = null;
                  _mask = null;
                });
              }
            },
          ),
          if (_photo != null) ...[
            Text(t('מה יופיע במסך: הזיזו והגדילו בשתי אצבעות'), style: Theme.of(context).textTheme.bodySmall),
            const SizedBox(height: 4),
            // Keyed by the photo: a new one starts unzoomed.
            PhotoFrame(key: ObjectKey(_photo), bytes: _photo!.$1, onCrop: (c) => _changed(() => _crop = c)),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(t('להסיר את הרקע')),
              subtitle: Text(t('הרקע נהיה לבן; לוקח כמה שניות')),
              value: _nobg,
              onChanged: (v) => _changed(() => _nobg = v),
            ),
            if (_nobg)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.brush_outlined),
                title: Text(t('לתקן מה נמחק')),
                subtitle: Text(t(_mask == null ? 'לצבוע באצבע מה להשאיר ומה למחוק' : 'תוקן ביד')),
                enabled: !_busy,
                onTap: _editMask,
              ),
          ],
          Row(children: [
            Expanded(
              child: TextField(
                controller: _amount,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                decoration: InputDecoration(
                  labelText: t('למשך'),
                  errorText: _amount.text.isEmpty || _durationOk ? null : t('בין 5 שניות ל-24 שעות'),
                ),
                onChanged: (_) => setState(() {}),
              ),
            ),
            const SizedBox(width: 12),
            DropdownButton<bool>(
              value: _minutes,
              items: [
                DropdownMenuItem(value: false, child: Text(t('שניות'))),
                DropdownMenuItem(value: true, child: Text(t('דקות'))),
              ],
              onChanged: (v) => setState(() => _minutes = v!),
            ),
          ]),
          const SizedBox(height: 8),
          Text(t('מופיעה כשהמסך מתעורר: בלחיצה על כפתור, או תוך חצי שעה. אחר כך הוא חוזר למה שהיה.'),
              style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 16),
          FilledButton.icon(
            icon: const Icon(Icons.send_outlined),
            label: Text(t('שליחה למסך')),
            onPressed: ready ? _send : null,
          ),
        ],
      ),
    );
  }
}
