import 'package:flutter/painting.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/ui/photo_frame.dart';

void main() {
  const frame = Size(500, 300);
  test('unzoomed, a tall photo shows whole with white either side', () {
    // 600x1200 contained in 500x300: drawn 150x300, starting at x=175.
    expect(cropOf(const Size(600, 1200), frame, Offset.zero, const Offset(500, 300)),
        '-1.1667,0.0000,3.3333,1.0000');
  });
  test('zoomed into the top-left quarter of a photo the frame\'s shape', () {
    expect(cropOf(const Size(1000, 600), frame, Offset.zero, const Offset(250, 150)),
        '0.0000,0.0000,0.5000,0.5000');
  });
}
