import 'dart:io';

import 'package:recipe_book/core/app_info.dart';
import 'package:recipe_book/core/diagnostics.dart';
import 'package:recipe_book/core/errors.dart';
import 'package:recipe_book/core/tour.dart';
import 'package:recipe_book/core/update.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> rel(String tag, {bool pre = false, bool draft = false}) =>
    {'tag_name': tag, 'prerelease': pre, 'draft': draft};

void main() {
  group('errors', () {
    test('every code is unique and letter-first', () {
      final codes = Errors.all.map((e) => e.code).toList();
      expect(codes.toSet().length, codes.length);
      for (final c in codes) {
        expect(c, matches(RegExp(r'^[A-Z][0-9]+$')), reason: c);
      }
    });

    test('text says what failed, why, what to do, and the code', () {
      expect(errorText(Errors.noConnection, 'השמירה נכשלה'),
          'השמירה נכשלה: אין חיבור לאינטרנט. בודקים את החיבור ומנסים שוב. (קוד N1)');
    });

    test('server statuses map to codes', () {
      expect(classify(const ServerException(503, '')).code, 'S1');
      expect(classify(const ServerException(403, '')).code, 'A1');
      expect(classify(const ServerException(401, '')).code, 'A2');
      expect(classify(const ServerException(404, '')).code, 'S3');
      // The recipe server's Hebrew reason is shown as is.
      final bad = classify(const ServerException(422, 'דירוג לא תקין.'));
      expect((bad.code, bad.why), ('S5', 'דירוג לא תקין'));
      expect(classify(const ServerException(422, '')).code, 'S2');
      expect(classify(Exception('boom')).code, 'X1');
    });

    test('the first broken link names the code', () {
      List<(Check, Object?)> links(List<Object?> errors) =>
          [for (final e in errors) (Check('', '', ok: e == null), e)];
      String? code(List<Object?> errors) => accessCode(links(errors))?.code;
      expect(code([null, null, null, null]), isNull);
      expect(code([Exception('x'), Exception('x'), Exception('x'), null]), 'N1');
      expect(code([null, null, Exception('Failed to fetch'), Exception('x')]), 'N3');
      expect(code([null, Errors.signedOut, null, null]), 'A2');
      expect(code([null, null, null, const ServerException(403, '')]), 'A1');
      expect(code([null, null, null, const ServerException(500, '')]), 'S2');
    });
  });

  group('versions', () {
    test('isNewer', () {
      expect(isNewer('1.10.0', '1.9.9'), isTrue);
      expect(isNewer('v2.0.0', '1.99.99'), isTrue);
      expect(isNewer('1.2.3+7', '1.2.3'), isFalse);
      expect(isNewer('1.2.3', '1.2.3'), isFalse);
    });

    test('previousVersion isolates this version in whatsNew', () {
      AppInfo.version = '1.4.0';
      expect(AppInfo.previousVersion(), '1.3.999');
      AppInfo.version = '1.4.2';
      expect(AppInfo.previousVersion(), '1.4.1');
      AppInfo.version = '2.0.0';
      expect(AppInfo.previousVersion(), '1.999.999');
    });
  });

  group('updates', () {
    final releases = [
      rel('1.3.0', pre: true),
      rel('1.2.0'),
      rel('1.4.0', draft: true),
      rel('1.1.0'),
    ];

    test('everyone gets the newest full release', () {
      expect(pickRelease(releases, early: false)!['tag_name'], '1.2.0');
    });

    test('early users (patient zero) get the prerelease first', () {
      expect(pickRelease(releases, early: true)!['tag_name'], '1.3.0');
    });

    test('the running version shows as a beta only while it is a prerelease', () {
      expect(isPrerelease(releases, '1.3.0'), isTrue);
      expect(isPrerelease(releases, '1.2.0'), isFalse);
      expect(isPrerelease(releases, '0.9.0'), isNull);
    });

    test('drafts are never offered', () {
      expect(pickRelease([rel('9.0.0', draft: true)], early: true), isNull);
    });

    test('SHA256SUMS lines are matched by exact asset name', () {
      const sums = 'abc123  app-1.2.0.apk\nDEF456 *app-setup-1.2.0.exe\n';
      expect(digestFromSums(sums, 'app-1.2.0.apk'), 'abc123');
      expect(digestFromSums(sums, 'app-setup-1.2.0.exe'), 'def456');
      expect(digestFromSums(sums, 'app-1.2.0.ap'), isNull);
    });

    test('the right asset per platform', () {
      expect(assetFor('android', 'app-1.0.0.apk'), isTrue);
      expect(assetFor('windows', 'app-setup-1.0.0.exe'), isTrue);
      expect(assetFor('windows', 'app-1.0.0.apk'), isFalse);
    });
  });

  // Source checks: cheap guards for rules a reviewer would otherwise police.
  final sources = Directory('lib')
      .listSync(recursive: true)
      .whereType<File>()
      .where((f) => f.path.endsWith('.dart'))
      .toList();

  test('colours are written only in the token file', () {
    for (final f in sources) {
      if (f.path.replaceAll('\\', '/').endsWith('ui/theme.dart')) continue;
      expect(f.readAsStringSync().contains(RegExp(r'Color\(0x|Colors\.')), isFalse,
          reason: '${f.path}: use AppTokens or Theme.of(context)');
    }
  });

  test('every walkthrough step points at a TourTarget that exists', () {
    final ids = <String>{
      for (final f in sources)
        ...RegExp(r"TourTarget\(\s*'([^']+)'")
            .allMatches(f.readAsStringSync())
            .map((m) => m.group(1)!),
    };
    for (final step in fullTour) {
      if (step.target != null) {
        expect(ids, contains(step.target), reason: step.title);
      }
    }
  });
}
