import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/ui/mask_editor.dart';

/// A [w]x[h] PNG of one grey [v].
Future<Uint8List> _png(int w, int h, int v) async {
  final rec = ui.PictureRecorder();
  Canvas(rec).drawRect(Rect.fromLTWH(0, 0, w.toDouble(), h.toDouble()),
      Paint()..color = Color.fromARGB(255, v, v, v));
  final img = await rec.endRecording().toImage(w, h);
  return (await img.toByteData(format: ui.ImageByteFormat.png))!.buffer.asUint8List();
}

void main() {
  testWidgets('painting "keep" over a removed area makes it white in the mask', (tester) async {
    late Uint8List photo, mask;
    await tester.runAsync(() async => (photo, mask) = (await _png(100, 100, 128), await _png(100, 100, 0)));
    Uint8List? fixed;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async => fixed = await Navigator.push<Uint8List>(
              context, MaterialPageRoute(builder: (_) => MaskEditorScreen(photo: photo, mask: mask))),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    for (var i = 0; i < 20 && find.byType(SegmentedButton<bool>).evaluate().isEmpty; i++) {
      await tester.runAsync(() => Future.delayed(const Duration(milliseconds: 100)));   // the mask decodes
      await tester.pump(const Duration(milliseconds: 400));
    }

    final frame = tester.getRect(find.byType(Image));
    await tester.dragFrom(frame.center - const Offset(30, 0), const Offset(60, 0));
    await tester.pump();
    await tester.tap(find.widgetWithIcon(IconButton, Icons.check));
    for (var i = 0; i < 20 && fixed == null; i++) {
      await tester.runAsync(() => Future.delayed(const Duration(milliseconds: 100)));   // the PNG encodes
      await tester.pump(const Duration(milliseconds: 400));
    }

    late ByteData px;
    await tester.runAsync(() async {
      final img = await decodeImageFromList(fixed!);
      px = (await img.toByteData())!;
    });
    int at(int x, int y) => px.getUint8((y * 100 + x) * 4);
    expect(at(50, 50), 255);   // painted: kept
    expect(at(2, 2), 0);       // untouched: still removed
  });
}
