import 'package:flutter_test/flutter_test.dart';
import 'package:recipe_book/recipes/invite.dart';

void main() {
  test('invite links give their token', () {
    expect(inviteToken('/invite/abc-123_X'), 'abc-123_X');
    expect(inviteToken('/invite/abc/'), 'abc');
    expect(inviteToken('/'), isNull);
    expect(inviteToken('/invite/'), isNull);
    expect(inviteToken('/recipes/invite/abc'), isNull);
  });

  test('recipe links give the recipe id', () {
    expect(recipeId('/recipe/0b1c2d3e-aaaa-4bbb-8ccc-123456789abc'), '0b1c2d3e-aaaa-4bbb-8ccc-123456789abc');
    expect(recipeId('/recipe/r1/'), 'r1');
    expect(recipeId('/recipe/'), isNull);
    expect(recipeId('/recipes/r1'), isNull);
  });

  test("a kitchen screen's QR gives its 6-digit code", () {
    expect(panelCode('/panel/042517'), '042517');
    expect(panelCode('/panel/042517/'), '042517');
    expect(panelCode('/panel/04251'), isNull);
    expect(panelCode('/panel/0425178'), isNull);
    expect(panelCode('/invite/042517'), isNull);
  });
}
