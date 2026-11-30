import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';

import '../core/i18n.dart';
import 'theme.dart';

/// Fix by hand what the server thinks is the photo's background: the photo
/// with what will be removed tinted red; paint with a finger to keep or to
/// remove. Pops the edited mask (PNG, white = keep, the mask's size), or null.
class MaskEditorScreen extends StatefulWidget {
  const MaskEditorScreen({super.key, required this.photo, required this.mask});

  final Uint8List photo;
  final Uint8List mask;

  @override
  State<MaskEditorScreen> createState() => _MaskEditorScreenState();
}

class _Stroke {
  _Stroke(this.keep, this.radius, Offset at) : points = [at];
  final bool keep;
  final double radius;   // mask pixels
  final List<Offset> points;   // mask pixels
}

class _MaskEditorScreenState extends State<MaskEditorScreen> {
  ui.Image? _mask;
  final _strokes = <_Stroke>[];
  bool _keep = true;
  double _brush = 0.04;   // radius, as a share of the mask's width

  @override
  void initState() {
    super.initState();
    decodeImageFromList(widget.mask).then((img) {
      if (mounted) setState(() => _mask = img);
    });
  }

  Future<void> _done() async {
    final m = _mask!;
    final rec = ui.PictureRecorder();
    _paintMask(Canvas(rec), m, _strokes);
    final img = await rec.endRecording().toImage(m.width, m.height);
    final png = await img.toByteData(format: ui.ImageByteFormat.png);
    if (mounted) Navigator.pop(context, png!.buffer.asUint8List());
  }

  @override
  Widget build(BuildContext context) {
    final m = _mask;
    return Scaffold(
      appBar: AppBar(title: Text(t('תיקון הרקע')), actions: [
        IconButton(
          tooltip: t('ביטול הפעולה האחרונה'),
          icon: const Icon(Icons.undo),
          onPressed: _strokes.isEmpty ? null : () => setState(_strokes.removeLast),
        ),
        IconButton(tooltip: t('סיום'), icon: const Icon(Icons.check), onPressed: m == null ? null : _done),
      ]),
      body: m == null
          ? const Center(child: CircularProgressIndicator())
          : Column(children: [
              Expanded(
                child: Center(
                  child: AspectRatio(
                    aspectRatio: m.width / m.height,
                    child: LayoutBuilder(builder: (context, box) {
                      final k = m.width / box.maxWidth;   // screen px -> mask px
                      return GestureDetector(
                        onPanStart: (d) => setState(
                            () => _strokes.add(_Stroke(_keep, _brush * m.width, d.localPosition * k))),
                        onPanUpdate: (d) => setState(() => _strokes.last.points.add(d.localPosition * k)),
                        child: Stack(fit: StackFit.expand, children: [
                          Image.memory(widget.photo, fit: BoxFit.fill),
                          CustomPaint(painter: _Overlay(m, List.of(_strokes), _strokes.fold(0, (n, s) => n + s.points.length))),
                        ]),
                      );
                    }),
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.all(12),
                child: Column(children: [
                  Text(t('באדום: מה שיימחק. מעבירים אצבע כדי לתקן.'),
                      style: Theme.of(context).textTheme.bodySmall),
                  const SizedBox(height: 8),
                  SegmentedButton<bool>(
                    segments: [
                      ButtonSegment(value: true, icon: const Icon(Icons.brush_outlined), label: Text(t('להשאיר'))),
                      ButtonSegment(value: false, icon: const Icon(Icons.auto_fix_high_outlined), label: Text(t('למחוק'))),
                    ],
                    selected: {_keep},
                    onSelectionChanged: (v) => setState(() => _keep = v.first),
                  ),
                  Row(children: [
                    Text(t('עובי')),
                    Expanded(
                      child: Slider(value: _brush, min: 0.01, max: 0.12, onChanged: (v) => setState(() => _brush = v)),
                    ),
                  ]),
                ]),
              ),
            ]),
    );
  }
}

/// The mask with the strokes on top, in mask pixels.
void _paintMask(Canvas canvas, ui.Image mask, List<_Stroke> strokes) {
  canvas.drawImage(mask, Offset.zero, Paint());
  for (final s in strokes) {
    final paint = Paint()
      ..color = s.keep ? AppTokens.maskKeep : AppTokens.maskDrop
      ..strokeWidth = s.radius * 2
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round
      ..style = PaintingStyle.stroke;
    if (s.points.length == 1) {
      canvas.drawCircle(s.points.first, s.radius, paint..style = PaintingStyle.fill);
    } else {
      canvas.drawPath(Path()..addPolygon(s.points, false), paint);
    }
  }
}

class _Overlay extends CustomPainter {
  _Overlay(this.mask, this.strokes, this.points);
  final ui.Image mask;
  final List<_Stroke> strokes;
  final int points;   // repaint as a stroke grows

  /// Grey mask -> red where it removes (black), clear where it keeps (white).
  static const _tint = ColorFilter.matrix(<double>[
    0, 0, 0, 0, 255, //
    0, 0, 0, 0, 0, //
    0, 0, 0, 0, 0, //
    -0.55, 0, 0, 0, 140,
  ]);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.saveLayer(Offset.zero & size, Paint()..colorFilter = _tint);
    canvas.scale(size.width / mask.width);
    _paintMask(canvas, mask, strokes);
    canvas.restore();
  }

  @override
  bool shouldRepaint(_Overlay old) => old.points != points || old.strokes.length != strokes.length;
}
