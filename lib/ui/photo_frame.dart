import 'dart:typed_data';

import 'package:flutter/material.dart';

import 'theme.dart';

/// The photo inside a screen-shaped frame (800:480): drag and pinch (or the
/// mouse wheel) to choose what shows. Reports the visible part as fractions of
/// the photo, x,y,w,h (past an edge is fine: the panel shows white there), or
/// null when the photo can't be shown here (the server then picks).
/// "x,y,w,h": the frame's view from [topLeft] to [bottomRight] (in the
/// unzoomed frame's coordinates) as fractions of a [photo] drawn contained in it.
String cropOf(Size photo, Size frame, Offset topLeft, Offset bottomRight) {
  final s = (frame.width / photo.width) < (frame.height / photo.height)
      ? frame.width / photo.width
      : frame.height / photo.height;
  final shown = Size(photo.width * s, photo.height * s);
  final at = Offset((frame.width - shown.width) / 2, (frame.height - shown.height) / 2);
  final a = topLeft - at, b = bottomRight - at;
  return [a.dx / shown.width, a.dy / shown.height, (b.dx - a.dx) / shown.width, (b.dy - a.dy) / shown.height]
      .map((v) => v.toStringAsFixed(4))
      .join(',');
}

class PhotoFrame extends StatefulWidget {
  const PhotoFrame({super.key, required this.bytes, required this.onCrop});

  final List<int> bytes;
  final ValueChanged<String?> onCrop;

  @override
  State<PhotoFrame> createState() => _PhotoFrameState();
}

class _PhotoFrameState extends State<PhotoFrame> {
  final _view = TransformationController();
  late final Uint8List _bytes = Uint8List.fromList(widget.bytes);
  Size? _photo;   // pixels, upright
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    decodeImageFromList(_bytes).then((img) {
      if (mounted) setState(() => _photo = Size(img.width.toDouble(), img.height.toDouble()));
    }, onError: (_) {
      if (mounted) setState(() => _failed = true);
    });
  }

  @override
  void dispose() {
    _view.dispose();
    super.dispose();
  }

  void _report(Size frame) => widget.onCrop(
      cropOf(_photo!, frame, _view.toScene(Offset.zero), _view.toScene(Offset(frame.width, frame.height))));

  @override
  Widget build(BuildContext context) {
    if (_failed) return const SizedBox.shrink();
    return AspectRatio(
      aspectRatio: 800 / 480,
      child: _photo == null
          ? const Center(child: CircularProgressIndicator())
          : LayoutBuilder(builder: (context, box) {
              final frame = box.biggest;
              return ClipRect(
                child: ColoredBox(
                  color: AppTokens.lightCard, // the panel's paper, in either theme
                  child: InteractiveViewer(
                    transformationController: _view,
                    maxScale: 10,
                    onInteractionEnd: (_) => _report(frame),
                    child: SizedBox.fromSize(size: frame, child: Image.memory(_bytes, fit: BoxFit.contain)),
                  ),
                ),
              );
            }),
    );
  }
}
